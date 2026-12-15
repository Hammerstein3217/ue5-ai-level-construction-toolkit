"""Portable glTF 2.0 export. Identity is in the sidecar, not hundreds of glTF nodes."""
import json
import struct

from .bundle import bounds, linear


def encode(bundle):
    binary = bytearray()
    doc = {"asset":{"version":"2.0","generator":"ALCT"},"scene":0,"scenes":[{"nodes":[0]}],
           "nodes":[],"meshes":[],"materials":[],"accessors":[],"bufferViews":[]}

    def accessor(rows, kind, code, target):
        size = len(rows[0])
        fmt = struct.Struct("<"+str(size)+code)
        start = len(binary)
        for row in rows:
            binary.extend(fmt.pack(*row))
        doc["bufferViews"].append(dict(buffer=0,byteOffset=start,byteLength=len(binary)-start,target=target))
        binary.extend(bytes(-len(binary)%4))
        data = dict(bufferView=len(doc["bufferViews"])-1,count=len(rows)*(size if code!="f" else 1),
                    componentType={"f":5126,"I":5125,"H":5123}[code],type=kind)
        if kind=="VEC3":
            data["min"], data["max"] = bounds(rows)
        doc["accessors"].append(data)
        return len(doc["accessors"])-1

    materials, mesh_ids = {}, {}
    for key,mesh in bundle["meshes"].items():
        primitives = []
        for name,section in mesh["sections"].items():
            mat = mesh["materials"][name]
            if name not in materials:
                color = linear(mat["color"])
                props = dict(name=name,pbrMetallicRoughness=dict(baseColorFactor=color+[1.],
                             metallicFactor=mat["metal"],roughnessFactor=mat["rough"]))
                if mat["coat"]:
                    doc["extensionsUsed"] = ["KHR_materials_clearcoat"]
                    props["extensions"] = {"KHR_materials_clearcoat":{"clearcoatFactor":mat["coat"],
                                                                       "clearcoatRoughnessFactor":.115}}
                if mat["emission"]:
                    props["emissiveFactor"] = [x*mat["emission"] for x in color]
                if mat["path"]:
                    props["extras"] = {"ue_material":mat["path"]}
                materials[name] = len(doc["materials"])
                doc["materials"].append(props)
            points = section["vertices"]
            # Right-handed Z-up -> right-handed Y-up. Local pivot remains at each node origin.
            attrs = dict(POSITION=accessor([(p[0]/100,p[2]/100,-p[1]/100) for p in points],"VEC3","f",34962),
                         NORMAL=accessor([(p[3],p[5],-p[4]) for p in points],"VEC3","f",34962),
                         TEXCOORD_0=accessor([p[6:] for p in points],"VEC2","f",34962))
            ix = accessor(section["faces"],"SCALAR","H" if len(points)<65536 else "I",34963)
            primitives.append(dict(attributes=attrs,indices=ix,material=materials[name]))
        mesh_ids[key] = len(doc["meshes"])
        doc["meshes"].append(dict(name="SM_"+key[:12],primitives=primitives))
    for node in bundle["nodes"]:
        x,y,z = node["location_cm"]
        doc["nodes"].append(dict(mesh=mesh_ids[node["mesh"]],name=node["id"],translation=[x/100,z/100,-y/100]))
    if len(doc["nodes"])>1:
        doc["nodes"][0]["children"] = list(range(1,len(doc["nodes"])))
    doc["buffers"] = [{"byteLength":len(binary)}]
    header = json.dumps(doc,separators=(",",":"),allow_nan=False).encode()
    header += b" "*(-len(header)%4)
    return (struct.pack("<4sIII4s",b"glTF",2,28+len(header)+len(binary),len(header),b"JSON") +
            header + struct.pack("<I4s",len(binary),b"BIN\0")+binary)
