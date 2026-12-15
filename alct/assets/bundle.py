"""Centimetre-space assembly compiler. Keep rendering groups separate from part identity."""
from collections import defaultdict
from math import isfinite, sqrt
import re

from alct.blockout import ASSET_PATH, BlockoutError, COLOR_HEX, digest, fields, vector


def require(ok, message):
    if not ok:
        raise BlockoutError("INVALID_ASSEMBLY", message)


def unit(a):
    length = sqrt(sum(x*x for x in a))
    require(length > 1e-9, "Degenerate surface normal.")
    return tuple(v/length for v in a)


def normal(a, b, c):
    x,y,z = (j-i for i,j in zip(a,b))
    u,v,w = (j-i for i,j in zip(a,c))
    return unit((y*w-z*v, z*u-x*w, x*v-y*u))


def material(color, metal=0., rough=.48, coat=0., emission=0., path=None):
    require(isinstance(color,str) and COLOR_HEX.fullmatch(color), "Expected #RRGGBB base color.")
    require(all(type(v) in (float,int) and 0 <= v <= 1 for v in (metal,rough,coat,emission)),
            "Material parameters must be finite values in [0,1].")
    require(path is None or isinstance(path,str) and ASSET_PATH.fullmatch(path), "Invalid material path.")
    return dict(color=color.upper(),metal=metal,rough=rough,coat=coat,emission=emission,path=path)


def linear(color):
    values = (x/255 for x in bytes.fromhex(color[1:]))
    return [x/12.92 if x<=.04045 else ((x+.055)/1.055)**2.4 for x in values]


def validate_mesh(mesh):
    require(fields(mesh, {"sections", "materials"}) and isinstance(mesh["sections"],dict)
            and isinstance(mesh["materials"],dict) and 0<len(mesh["sections"])<=64
            and mesh["materials"].keys()==mesh["sections"].keys(), "Expected 1 to 64 material sections.")
    vertices = faces = 0
    for name, section in mesh["sections"].items():
        require(isinstance(name,str) and re.fullmatch(r"[a-zA-Z0-9_]{1,48}",name), "Invalid material identifier.")
        mat = mesh["materials"][name]
        require(fields(mat, {"color","metal","rough","coat","emission","path"}), "Invalid PBR material.")
        material(**mat)
        require(fields(section, {"vertices","faces"}), "Invalid mesh section.")
        points, indices = section["vertices"], section["faces"]
        require(isinstance(points,list) and isinstance(indices,list) and points and indices, "Empty mesh.")
        vertices += len(points)
        faces += len(indices)
        require(vertices <= 1000000 and faces <= 1500000, "Mesh exceeds assembly budget.")
        for p in points:
            require(isinstance(p,(list,tuple)) and len(p)==8 and all(
                    type(v) in (float,int) and isfinite(v) and abs(v)<=100000 for v in p)
                    and abs(sum(t*t for t in p[3:6])-1)<.001, "Invalid position, normal or UV.")
        for tri in indices:
            require(isinstance(tri,(list,tuple)) and len(tri)==3
                    and all(type(i) is int and 0<=i<len(points) for i in tri), "Invalid triangle index.")
            normal(*(points[i][:3] for i in tri))
    return vertices, faces


def bounds(points):
    axes = list(zip(*(p[:3] for p in points)))
    return [[fn(a) for a in axes] for fn in (min,max)]


def asset_path(key):
    return "/Game/ALCT/Generated/Assemblies/SM_" + key[:32]


class Assembly:
    """Author in Z-up cm. Vertices are xyz, unit normal xyz, UV0. Faces use outward cross products."""
    def __init__(self, name, label, materials, mobile=False):
        self.name, self.label, self.materials = name, label, materials
        self.mobile = mobile
        self.pivots = {"body": [0,0,0]}
        self.sections = defaultdict(dict)
        self.parts = []

    def pivot(self, name, xyz):
        require(re.fullmatch(r"[a-z][a-z0-9_]{0,23}",name) and name not in self.pivots
                and vector(list(xyz),3,-90000,90000), "Invalid or repeated pivot.")
        self.pivots[name] = list(xyz)

    def add(self, source, mat, vertices, faces, joint="body", label=None):
        require(mat in self.materials and joint in self.pivots and vertices and faces,
                f"Missing geometry, pivot or material for {source}.")
        target = joint if self.mobile else "body"
        offset = self.pivots[target]
        section = self.sections[target].setdefault(mat,{"vertices":[],"faces":[]})
        start, base = len(section["faces"]), len(section["vertices"])
        for point in vertices:
            section["vertices"].append([round(x-y,6) or 0.0 for x,y in zip(point[:3],offset)] +
                                       [round(x,7) or 0.0 for x in point[3:]])
        section["faces"].extend([[base+i for i in tri] for tri in faces])
        self.parts.append(dict(id=source if joint=="body" else joint+"/"+source,
                               label=label or source,source_joint=joint,node=target,
                               material=mat,first_triangle=start,triangles=len(faces)))

    def pack(self):
        require("body" in self.sections and len(self.sections)<=33, "Need a fixed body and at most 32 moving nodes.")
        meshes, nodes = {}, []
        total_tri = total_sections = unique_tri = unique_vertices = 0
        for name in ["body"]+sorted(k for k in self.sections if k!="body"):
            sections = self.sections[name]
            mesh = dict(sections=sections,materials={k:self.materials[k] for k in sections})
            count, n = validate_mesh(mesh)
            key = digest(["assembly-v1",mesh])
            if key not in meshes:
                unique_tri += n
                unique_vertices += count
                meshes[key] = mesh
            nodes.append(dict(id=name,mesh=key,location_cm=self.pivots[name]))
            total_tri += n
            total_sections += len(sections)
        bbox = bounds(([v[i]+node["location_cm"][i] for i in range(3)] for node in nodes
                       for sec in meshes[node["mesh"]]["sections"].values() for v in sec["vertices"]))
        stats = dict(actor_count=1,mesh_components=len(nodes),unique_meshes=len(meshes),
                     unique_vertices=unique_vertices,unique_triangles=unique_tri,triangles=total_tri,
                     material_sections=total_sections,source_parts=len({p["id"] for p in self.parts}))
        return dict(name=self.name,label=self.label,nodes=nodes,meshes=meshes,parts=self.parts,
                    pivots_cm=self.pivots,bounds_cm=bbox,stats=stats)


def shape_for(bundle):
    root, *members = bundle["nodes"]
    shape = {"kind":"asset","path":asset_path(root["mesh"])}
    if members:
        shape["pieces"] = [{"id":m["id"],"path":asset_path(m["mesh"]),"location_cm":m["location_cm"]}
                           for m in members]
    return shape


def preview_key(shape):
    # Two variants may share the root Static Mesh but have different attached pieces.
    return shape["path"] + ("@" + digest(shape["pieces"]) if shape.get("pieces") else "")


def geometry_batch(bundle):
    shape = shape_for(bundle)
    return {"schema_version":"2.0","request_id":"place-"+digest(shape)[:16],"expected_revision":0,
            "ops":[{"op":"shape.define","id":"packed","shape":shape},
                   {"op":"object.create","id":bundle["name"],"definition":"packed","location_cm":[0,0,0],
                    "outliner":{"label":bundle["label"][:80].strip(),"folders":["组合资产"]}}]}
