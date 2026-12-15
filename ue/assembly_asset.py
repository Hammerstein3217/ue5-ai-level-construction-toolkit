"""UE bridge for ALCT baked assets. Only build meshes from checked, content-addressed buffers."""
import unreal as u

from alct.assets.bundle import asset_path, linear, validate_mesh
from alct.blockout import BlockoutError, digest

TAG = "ALCT.Assembly.v1"
PIECE = "ALCT.Piece."
lib = u.EditorAssetLibrary


def check(ok, message):
    if not ok:
        raise BlockoutError("ASSEMBLY_FAILED", message)


def existing(path, kind, signature):
    if not lib.does_asset_exist(path):
        return None
    obj = lib.load_asset(path)
    check(isinstance(obj,kind) and str(lib.get_metadata_tag(obj,TAG))==signature,
          "Refusing to overwrite a different asset at "+path)
    return obj


def save(obj, signature):
    lib.set_metadata_tag(obj,TAG,signature)
    check(lib.save_loaded_asset(obj,False), "Could not save "+obj.get_path_name())
    return obj


def surface(params):
    if params["path"]:
        mat = lib.load_asset(params["path"])
        check(isinstance(mat,u.MaterialInterface), "Invalid UE material "+params["path"])
        return mat
    signature = digest(["surface-v1",params])
    folder, name = "/Game/ALCT/Generated/Assemblies", "M_"+signature[:24]
    mat = existing(folder+"/"+name,u.Material,signature)
    if mat:
        return mat
    mat = u.AssetToolsHelpers.get_asset_tools().create_asset(name,folder,u.Material,u.MaterialFactoryNew())
    check(mat,"Cannot create "+name)
    edit = u.MaterialEditingLibrary
    prop = u.MaterialProperty
    color = linear(params["color"])
    # The portable GLB has a separate clearcoat lobe. In the default UE material we
    # approximate its narrower highlight. A project material can replace this entirely.
    rough = params["rough"]*(1-.25*params["coat"])
    inputs = [(prop.MP_BASE_COLOR,color),(prop.MP_METALLIC,params["metal"]),(prop.MP_ROUGHNESS,rough)]
    if params["emission"]:
        inputs.append((prop.MP_EMISSIVE_COLOR,[c*params["emission"] for c in color]))
    for i,(pin,value) in enumerate(inputs):
        rgb = isinstance(value,list)
        cls = u.MaterialExpressionConstant3Vector if rgb else u.MaterialExpressionConstant
        node = edit.create_material_expression(mat,cls,-360,150*i)
        node.set_editor_property("constant" if rgb else "r",u.LinearColor(*value,1.) if rgb else float(value))
        check(edit.connect_material_property(node,"",pin), "Material input failed for "+name)
    edit.recompile_material(mat)
    return save(mat,signature)


def bake(meshes):
    for key,mesh in meshes.items():
        validate_mesh(mesh)
        check(key==digest(["assembly-v1",mesh]),"Mesh content fingerprint mismatch.")
    built = reused = 0
    for key,mesh in meshes.items():
        path = asset_path(key)
        if existing(path,u.StaticMesh,key):
            reused += 1
            continue
        dynamic = u.new_object(u.DynamicMesh)
        u.GeometryScript_Materials.enable_material_i_ds(dynamic)
        slots = []
        total = 0
        for name,data in sorted(mesh["sections"].items()):
            buffers = u.GeometryScriptSimpleMeshBuffers()
            points = data["vertices"]
            buffers.set_editor_property("vertices",[u.Vector(*v[:3]) for v in points])
            buffers.set_editor_property("normals",[u.Vector(*v[3:6]) for v in points])
            buffers.set_editor_property("uv0",[u.Vector2D(*v[6:]) for v in points])
            buffers.set_editor_property("triangles",[u.IntVector(a,c,b) for a,b,c in data["faces"]])
            dynamic.append_buffers_to_mesh(buffers,material_id=len(slots))
            slots.append(u.StaticMaterial(material_interface=surface(mesh["materials"][name]),material_slot_name=name))
            total += len(data["faces"])
        check(dynamic.get_triangle_count()==total,"Lost triangles while building "+path)
        options = u.GeometryScriptCreateNewStaticMeshAssetOptions()
        options.enable_recompute_normals = False
        options.enable_recompute_tangents = True
        options.enable_collision = True
        options.collision_mode = u.CollisionTraceFlag.CTF_USE_COMPLEX_AS_SIMPLE
        asset,outcome = u.GeometryScript_NewAssetUtils.create_new_static_mesh_asset_from_mesh(dynamic,path,options)
        check(asset and outcome==u.GeometryScriptOutcomePins.SUCCESS,"Mesh bake failed "+path)
        asset.set_editor_property("static_materials",slots)
        check(asset.get_num_sections(0)==len(slots), "Material sections changed for "+path)
        save(asset,key)
        built += 1
    return {"baked":built,"reused":reused}


def pieces(actor):
    found = {}
    for component in actor.get_components_by_class(u.StaticMeshComponent):
        for tag in component.get_editor_property("component_tags"):
            if str(tag).startswith(PIECE):
                ident = str(tag)[len(PIECE):]
                check(ident not in found,"Duplicate moving part "+ident)
                found[ident] = component
    return found


def install(actor, shape, assets):
    active = pieces(actor)
    for spec in shape.get("pieces",[]):
        name = spec["id"]
        component = active.pop(name,None)
        if component is None:
            subsystem = u.get_engine_subsystem(u.SubobjectDataSubsystem)
            parent = subsystem.k2_gather_subobject_data_for_instance(actor)[0]
            handle,reason = subsystem.add_new_subobject(u.AddNewSubobjectParams(
                parent_handle=parent,new_class=u.StaticMeshComponent))
            data = u.SubobjectDataBlueprintFunctionLibrary
            component = data.get_object(data.get_data(handle))
            check(component,str(reason))
            component.set_editor_property("component_tags",[PIECE+name])
        component.modify()
        component.set_mobility(u.ComponentMobility.MOVABLE)
        component.set_static_mesh(assets[spec["path"]])
        component.set_relative_location_and_rotation(u.Vector(*spec["location_cm"]),u.Rotator(),False,True)
        component.set_collision_profile_name("BlockAll")
    for component in active.values():
        component.destroy_component(actor)


def verify(actor, shape):
    actual = pieces(actor)
    check(set(actual)=={p["id"] for p in shape.get("pieces",[])}, "Unexpected list of moving parts.")
    for spec in shape.get("pieces",[]):
        part = actual[spec["id"]]
        pos = part.get_editor_property("relative_location")
        check(part.static_mesh and part.static_mesh.get_path_name().split(".")[0]==spec["path"] and
              part.get_attach_parent()==actor.static_mesh_component and
              part.get_editor_property("mobility")==u.ComponentMobility.MOVABLE and
              all(abs(a-b)<.01 for a,b in zip((pos.x,pos.y,pos.z),spec["location_cm"])),
              "Mesh or pivot mismatch for "+spec["id"])
