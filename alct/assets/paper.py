"""Pack geometry in the host frame, preserving source aliases and the Paper layout."""
from copy import deepcopy
from math import cos, radians

from alct.blockout import digest
from alct.geometry import compiled
from alct.mesh_data import ue_faces
from alct.tessellation import preview_mesh
from alct.transform import axes, transform

from .bundle import Assembly, material, normal, require, shape_for, unit
from .surfaces import dot


def mesh_component(assembly, component, shape, mat, pivot):
    from alct_layout.model import bounds
    kind = shape["kind"]
    require(kind not in {"anchor","asset"}, "Packing needs editable geometry, not a proxy for a UE asset.")
    mesh = preview_mesh(shape, bounds(component["shape"],shape,component))
    frame = axes(component)
    points = [transform(p,frame,component["location_cm"]) for p in mesh["vertices"]]
    faces = mesh["triangles"]
    if kind=="mesh":
        faces = [t[::-1] for t in ue_faces(mesh["vertices"],faces)]
    normals = [normal(*(points[i] for i in f)) for f in faces]
    incident = [[] for _ in points]
    for face,n in zip(faces,normals):
        for i in face:
            incident[i].append(n)
    crease = cos(radians(min(89,shape.get("normal_angle_deg",45 if kind in {"torus","sphere"} else 0))))
    vertices, indices, lut = [], [], {}
    for face,n in zip(faces,normals):
        drop = max(range(3),key=lambda i:abs(n[i]))
        tri = []
        for i in face:
            near = [d for d in incident[i] if dot(n,d)>=crease-1e-7]
            smooth = unit([sum(group) for group in zip(*near)])
            key = (i,drop,smooth)
            if key not in lut:
                lut[key] = len(vertices)
                uv = [v/100 for j,v in enumerate(points[i]) if j!=drop]
                vertices.append((*points[i],*smooth,*uv))
            tri.append(lut[key])
        indices.append(tri)
    assembly.add(component["id"],mat,vertices,indices,pivot,component["label"])


def pack_structure(row, content, moving=True):
    from alct_layout.model import component_alias
    from alct.evaluator import evaluate
    mats = {}
    assembly = Assembly(row["id"],row["label"],mats,moving)
    for name,xyz in row.get("pivots_cm",{}).items():
        assembly.pivot(name,xyz)
    for c in row["components"]:
        obj = content["objects"][component_alias(row["id"],c["id"])]
        shape = evaluate(content["definitions"][obj["definition"]])
        m = material(c.get("color_hex","#B0B5BA"),path=c.get("material_path"),**c.get("pbr",{}))
        key = "m_"+digest(m)[:16]
        mats[key] = m
        mesh_component(assembly,{**c,**obj},shape,key,c.get("joint","body"))
    return assembly.pack()


def compact(layout, source, revision, retained=()):
    """Replace an anchor and children at build time only. Keep its root UUID for revisions."""
    from alct_layout.model import component_alias
    content = deepcopy(source)
    objects, definitions = content["objects"],content["definitions"]
    meshes, records = {}, []
    for row in layout["structures"]:
        if not row.get("single_actor"):
            continue
        group = "s_"+row["id"]
        aliases = [component_alias(row["id"],c["id"]) for c in row["components"]]
        require(all(k in objects and objects[k]["uuid"] not in retained for k in aliases),
                "Resolve manually edited children before switching this structure to one Actor.")
        root = objects[group]
        component = row["components"][0]
        if len(aliases)==1 and component["shape"]["kind"]=="asset":
            obj = objects[aliases[0]]
            require(not any(v for v in obj["location_cm"]) and
                    not any(obj.get(k) for k in ("yaw_deg","pitch_deg","roll_deg")),
                    "A packed UE asset must use its own local origin.")
            shape = component["shape"]
            for key in ("color_hex","material_path"):
                if key in component:
                    root[key] = component[key]
            stats = {"mesh_components":1+len(shape.get("pieces",[])),"actor_count":1}
        else:
            bundle = pack_structure(row,source)
            shape = shape_for(bundle)
            meshes.update(bundle["meshes"])
            stats = bundle["stats"]
        root["source_components"] = {c["id"]:objects[k]["uuid"] for c,k in zip(row["components"],aliases)}
        root["definition"] = "g_"+digest(shape)[:24]
        definitions[root["definition"]] = shape
        for k in aliases:
            del objects[k]
        records.append(dict(id=row["id"],source_actors=len(aliases)+1,**stats))
    live = {o["definition"] for o in objects.values()}
    content["definitions"] = {name:d for name,d in definitions.items() if name in live}
    return content, compiled("paper_"+layout["id"],revision,content), meshes, records
