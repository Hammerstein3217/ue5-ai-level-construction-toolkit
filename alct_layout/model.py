"""Paper Layout source format and deterministic ALCT snapshot compiler."""

from collections import Counter
from itertools import product
import math
import re

from alct.assets.decision import valid as valid_decision
from alct.blockout import BlockoutError, bounded, digest, fields, vector
from alct.geometry import blank, compiled, stable_id
from alct.quality import validate_checks
from alct.transform import axes, inverse, transform

from .design import CLEARANCE_USES
from .graybox import building_contract, terrain_source
from .naming import component_name, structure_names
from .task_profiles import get_task_profile
from .wall_junctions import fitted_structures

ID = re.compile(r"[a-z][a-z0-9_]{0,23}")
POSE = {"yaw_deg", "pitch_deg", "roll_deg"}
APPEARANCE = {"material_path", "color_hex"}
REGION_TYPES = {"entry", "hub", "room", "transition", "landmark", "optional", "vertical", "outdoor"}
ROLES = {"floor", "wall", "roof", "structure", "furniture", "landmark", "socket", "ramp", "stairs"}
CONNECTION_TYPES = {"open", "gate_candidate", "one_way", "vertical", "shortcut_candidate"}
LIMIT = 90000


def require(ok, message, ident=None):
    if not ok:
        raise BlockoutError("INVALID_LAYOUT", message, ident)


def text(value, maximum=3000):
    return isinstance(value, str) and 0 < len(value.strip()) <= maximum


def identifier(value):
    return isinstance(value, str) and ID.fullmatch(value)


def rows(values, *, allow_empty=False):
    require(isinstance(values, list) and (values or allow_empty), "列表缺少必需记录或格式错误。")
    result = {}
    for row in values:
        require(isinstance(row, dict) and identifier(row.get("id")), "记录需要有效的稳定 ID。")
        key = row["id"]
        require(key not in result, f"ID 重复：{key}。", key)
        result[key] = row
    return result


def pose(row):
    return vector(row.get("location_cm"), 3, -LIMIT, LIMIT) and all(
        bounded(row.get(axis, 0), -360, 360) for axis in POSE
    )


def inside(point, bounds, tolerance=0):
    return all(lo - tolerance <= x <= hi + tolerance for lo, x, hi in zip(bounds[:2], point, bounds[2:]))


def component_alias(structure_id, component_id):
    return "p_" + digest([structure_id, component_id])[:20]


def validate(layout):
    require(fields(layout, {"schema_version", "id", "title", "intent", "source", "metrics",
                            "regions", "connections", "routes", "structures"},
                   {"assumptions", "target_seconds", "building_access", "heightfield", "terrain_recipe",
                    "ue_build_profile", "ue_actor_groups", "quality_checks", "task_profile", "design_choice"}),
            "布局字段不完整或含未知字段。")
    require(layout["schema_version"] == "1.0" and identifier(layout["id"]), "布局需要 schema_version 1.0 和有效 ID。")
    if "design_choice" in layout:
        require(valid_decision(layout["design_choice"]) and not (layout["design_choice"]["style"]=="pbr" and
                layout["design_choice"]["mode"]!="asset"), "场景风格和精度配置不匹配。")
    if "task_profile" in layout:
        get_task_profile(layout["task_profile"])
    require(all(text(layout[key], 4000) for key in ("title", "intent", "source")), "请填写标题、设计意图和资料来源。")
    assumptions = layout.get("assumptions", [])
    require(isinstance(assumptions, list) and len(assumptions) <= 24 and all(text(s) for s in assumptions),
            "假设必须为文本数组。")
    require("target_seconds" not in layout or bounded(layout["target_seconds"], 1, 36000), "目标时间以秒为单位。")
    metric = layout["metrics"]
    require(fields(metric, {"source", "capsule_diameter_cm", "capsule_height_cm", "speed_cm_s",
                            "step_cm", "slope_deg"}, {"width_margin_cm", "height_margin_cm"}),
            "请提供角色尺寸、速度、台阶和坡度。")
    for key, lo, hi in (("capsule_diameter_cm", 10, 1000), ("capsule_height_cm", 20, 2000),
                        ("speed_cm_s", 1, 10000), ("step_cm", 0, 1000), ("slope_deg", 0, 89),
                        ("width_margin_cm", 0, 1000), ("height_margin_cm", 0, 1000)):
        require(bounded(metric.get(key, 0), lo, hi), f"角色参数 {key} 超出范围。")
    require(text(metric["source"]), "需要真实项目测量来源或明确标注的用户尺度。")
    regions = rows(layout["regions"])
    for key, region in regions.items():
        bounds = region.get("bounds_cm")
        require(fields(region, {"id", "label", "function", "type", "bounds_cm", "floor_z_cm"},
                       {"landmark", "open_space_reason", "outline_cm"}) and all(text(region[x], 240) for x in ("label", "function"))
                and region["type"] in REGION_TYPES and vector(bounds, 4, -LIMIT, LIMIT)
                and bounds[0] < bounds[2] and bounds[1] < bounds[3]
                and bounded(region["floor_z_cm"], -LIMIT, LIMIT),
                "区域需要有效功能、类型、矩形范围和地面标高。", key)
        polygon = region.get("outline_cm")
        require(polygon is None or isinstance(polygon, list) and 3<=len(polygon)<=32
                and all(vector(p, 2, -LIMIT, LIMIT) and inside(p,bounds,.01) for p in polygon),
                "空间轮廓须是边界内的实际平面多边形。", key)
        require(all(text(region[x], 500) for x in ("landmark", "open_space_reason") if x in region),
                "地标和开放理由应为文本。", key)
    connections = rows(layout["connections"], allow_empty=True)
    for key, link in connections.items():
        require(fields(link, {"id", "from", "to", "kind", "width_cm", "height_cm", "points_cm"}, {"clearance_profile", "wall_junctions"})
                and link["from"] in regions and link["to"] in regions and link["from"] != link["to"]
                and ("clearance_profile" not in link or link["clearance_profile"] in CLEARANCE_USES)
                and link["kind"] in CONNECTION_TYPES and all(bounded(link[x], 1, 30000) for x in ("width_cm", "height_cm")),
                "连接的区域引用、类型或净空无效。", key)
        points = link["points_cm"]
        require(isinstance(points, list) and len(points) >= 2
                and all(vector(p, 3, -LIMIT, LIMIT) for p in points) and all(a != b for a, b in zip(points, points[1:])),
                "动线需要至少两个有效且不连续重复的 XYZ 路点。", key)
    routes = rows(layout["routes"])
    for key, route in routes.items():
        require(fields(route, {"id", "label", "intent", "connections", "dwell_seconds"})
                and text(route["label"], 120) and text(route["intent"])
                and isinstance(route["connections"], list) and route["connections"]
                and all(isinstance(s, str) and s.removeprefix("-") in connections for s in route["connections"])
                and bounded(route["dwell_seconds"], 0, 36000), "路线需要有效连接列表和停留时长。", key)
    structures = rows(layout["structures"])
    for key, structure in structures.items():
        require(fields(structure, {"id", "region", "label", "intent", "role", "location_cm", "components"}, POSE | {"library_id", "category", "single_actor", "pivots_cm"})
                and ("category" not in structure or text(structure["category"], 60))
                and ("library_id" not in structure or identifier(structure["library_id"]))
                and structure["region"] in regions and text(structure["label"], 120) and text(structure["intent"])
                and structure["role"] in ROLES and pose(structure), "结构需要区域、角色、意图和位姿。", key)
        pivots = structure.get("pivots_cm", {})
        require(type(structure.get("single_actor",False)) is bool and isinstance(pivots,dict)
                and len(pivots)<=32 and all(identifier(k) and k!="body" and vector(v,3,-LIMIT,LIMIT)
                                           for k,v in pivots.items()), "单 Actor 配置或活动部件轴心无效。",key)
        for component_id, component in rows(structure["components"]).items():
            require(fields(component, {"id", "label", "location_cm", "shape"}, POSE | APPEARANCE | {"size_hint_cm", "bounds_hint_cm", "part", "joint", "pbr"})
                    and ("part" not in component or text(component["part"], 48))
                    and text(component["label"], 160) and pose(component)
                    and isinstance(component["shape"], dict) and isinstance(component["shape"].get("kind"), str),
                    "组件需要名称、位姿及 ALCT 形状对象。", f"{key}/{component_id}")
            if "joint" in component:
                require(identifier(component["joint"]) and component["joint"] in pivots,
                        "活动部件必须引用已声明的局部轴心。", component_id)
            if "pbr" in component:
                pbr = component["pbr"]
                require(fields(pbr,set(),{"rough","metal","coat","emission"}) and pbr
                        and all(bounded(v,0,1) for v in pbr.values()) and "material_path" not in component,
                        "PBR 通道需在 0 到 1 之间，不能同时指定工程材质。", component_id)
            if "bounds_hint_cm" in component:
                box = component["bounds_hint_cm"]
                require(component["shape"]["kind"] == "asset" and isinstance(box, list) and len(box) == 2
                        and all(vector(v, 3, -LIMIT, LIMIT) for v in box) and all(a <= b for a,b in zip(*box)),
                        "资产需要有效的局部包围盒。", component_id)
            require("size_hint_cm" not in component or vector(component["size_hint_cm"], 3, 1, LIMIT),
                    "静态资产的预览尺寸无效。", f"{key}/{component_id}")
        if pivots or any(c.get("pbr") for c in structure["components"]):
            require(structure.get("single_actor") and all(c["shape"]["kind"] not in {"asset","anchor"}
                    for c in structure["components"]), "轴心或 PBR 参数需要可打包的单 Actor 几何。",key)
            require(any("joint" not in c for c in structure["components"]),
                    "请保留至少一个固定在主体上的构件。",key)
    building_contract(layout, regions, connections, require)
    require(layout.get("ue_build_profile", "auto") in {"auto", "individual", "clustered"},
            "UE 构建方式必须为 auto、individual 或 clustered。")
    assigned = set()
    for key, group in rows(layout.get("ue_actor_groups", []), allow_empty=True).items():
        require(fields(group, {"id", "structures"}) and isinstance(group["structures"], list)
                and group["structures"] and all(identifier(s) and s in structures for s in group["structures"]),
                "UE Actor 分组需要引用已存在的结构。", key)
        members = set(group["structures"])
        require(len(members) == len(group["structures"]) and not (assigned & members),
                "一个结构只能属于一个 UE Actor 分组。", key)
        assigned.update(members)
    if "quality_checks" in layout:
        refs = {f"{s['id']}/{c['id']}" for s in layout["structures"] for c in s["components"]}
        if "heightfield" in layout:
            refs.add("landscape")
        for row in validate_checks(layout["quality_checks"]):
            require(row["subject"] in refs and row.get("support", row["subject"]) in refs,
                    "质量检查引用必须是 结构ID/构件ID 或 landscape。", row["id"])
    if "heightfield" in layout:
        terrain_source(layout["heightfield"])
    require("terrain_recipe" not in layout or (isinstance(layout["terrain_recipe"], dict)
            and "heightmap_r16" in layout.get("heightfield", {})), "仅 R16 地形可保存生成参数。")
    return regions, connections


def compile_layout(layout, revision=1):
    validate(layout)
    structures, _ = fitted_structures(layout)
    document = "paper_" + layout["id"]
    content = blank()
    definitions, objects = content["definitions"], content["objects"]
    definitions["anchor"] = {"kind": "anchor"}
    for structure, display in structure_names(layout, structures):
        counts = Counter()
        group = "s_" + structure["id"]
        objects[group] = {"uuid": stable_id(document, group), "definition": "anchor", "outliner": display,
                          "location_cm": structure["location_cm"], "yaw_deg": structure.get("yaw_deg", 0),
                          **{k: structure[k] for k in ("pitch_deg", "roll_deg") if k in structure}}
        for part in structure["components"]:
            name = component_alias(structure["id"], part["id"])
            definition = "g_" + digest(part["shape"])[:24]
            definitions[definition] = part["shape"]
            objects[name] = {"uuid": stable_id(document, name), "definition": definition, "parent": group,
                             "outliner": component_name(display, part, counts),
                             **({"part": part["part"]} if "part" in part else {}),
                             **{k: part[k] for k in POSE | APPEARANCE | {"location_cm"} if k in part}}
    if "heightfield" in layout:
        content["heightfield"] = layout["heightfield"]
    return content, compiled(document, revision, content)


def bounds(shape, evaluated, part):
    kind = shape["kind"]
    if kind == "asset":
        if "bounds_hint_cm" in part:
            return part["bounds_hint_cm"]
        size = part.get("size_hint_cm", [50, 50, 50])
        return [[-s/2 for s in size], [s/2 for s in size]]
    if kind in {"box", "stairs"}:
        x, y, z = shape["size_cm"]
        return [[-x/2, -y/2, 0 if kind == "stairs" else -z/2], [x/2, y/2, z if kind == "stairs" else z/2]]
    if kind in {"sphere", "torus"}:
        z = shape["radius_cm"] if kind == "sphere" else shape["minor_radius_cm"]
        radius = z + shape.get("major_radius_cm", 0)
        return [[-radius, -radius, -z], [radius, radius, z]]
    if kind == "anchor":
        return [[0, 0, 0], [0, 0, 0]]
    if kind == "extrusion":
        points = [(x, y, z) for x, y in shape["outline_cm"] for z in (0, shape["height_cm"])]
    elif kind == "profile_loft":
        points = [(x, y, s["z_cm"]) for s in shape["sections"] for x, y in s["outline_cm"]]
    else:
        points = evaluated["vertices_cm"]
    axes = list(zip(*points))
    return [[min(a) for a in axes], [max(a) for a in axes]]


def hull(points):
    def half(vertices):
        chain = []
        for p in vertices:
            while len(chain) > 1:
                a, b = chain[-2:]
                if (b[0]-a[0])*(p[1]-a[1]) > (b[1]-a[1])*(p[0]-a[0]):
                    break
                chain.pop()
            chain.append(p)
        return chain

    vertices = sorted(set((round(p[0], 4), round(p[1], 4)) for p in points))
    return half(vertices)[:-1] + half(reversed(vertices))[:-1] if len(vertices) > 2 else vertices


def formula(shape):
    kind = shape["kind"]
    return {
        "box": lambda: "B(a,b,c) = {(x,y,z) : |x|≤a/2, |y|≤b/2, |z|≤c/2}  a,b,c=" + str(shape["size_cm"]),
        "extrusion": lambda: "E(P,Q,h) = (P ∖ ⋃Qᵢ) × [0,h]" +
        ("；按端面与深度扣除凹槽" if shape.get("recesses") else "") + f"  h={shape['height_cm']} cm",
        "section_frame": lambda: "矩框 · 内缩与进深截面 " + str(shape["profile_cm"]),
        "revolve": lambda: "绕 Z 轴旋转 · 半径与高度截面 " + str(shape["profile_cm"]),
        "profile_loft": lambda: "L = Σ 相邻轮廓环之间的三角面 + 端盖",
        "sphere": lambda: f"x²+y²+z² ≤ {shape['radius_cm']}²",
        "torus": lambda: f"(√(x²+y²)−{shape['major_radius_cm']})²+z² ≤ {shape['minor_radius_cm']}²",
        "stairs": lambda: "Bⱼ = [−d/2+j·d/n, −d/2+(j+1)·d/n] × [−w/2,w/2] × [0,(j+1)h/n]",
        "tube_sweep": lambda: "Vᵢⱼ(ρ) = Cᵢ + ρ(cos(2πj/N)nᵢ + sin(2πj/N)bᵢ)；ρ∈{r内,r外}",
        "sdf": lambda: "S = {(x,y,z) : f(x,y,z)≤0}；f 由场函数树定义",
        "radial_deform": lambda: "P′ = P + Δ(1−(‖P−C‖/r)²)²（影响域内，按控制点顺序）",
        "mesh": lambda: "M = ⋃ {(1−u−v)Vᵢ + uVⱼ + vVₖ : u,v≥0, u+v≤1}",
        "anchor": lambda: "局部坐标系原点 (0,0,0)",
        "asset": lambda: "M(V,F) = " + shape["path"],
    }[kind]()


def geometry(layout, plan, *, junction_report=None):
    display = {row["label"]: row.get("outliner", {}) for row in plan["objects"]}
    evaluated = {row["label"]: row["shape"] for row in plan["objects"]}
    result = []
    structures, checks = fitted_structures(layout)
    if junction_report is not None:
        junction_report.extend(checks)
    for structure in structures:
        parent_axes = axes(structure)
        shift = structure["location_cm"]
        for part in structure["components"]:
            alias = component_alias(structure["id"], part["id"])
            local_axes = axes(part)
            center = transform(part["location_cm"], parent_axes, shift)
            basis = tuple(transform(axis, parent_axes, (0, 0, 0)) for axis in local_axes)
            lo, hi = bounds(part["shape"], evaluated[alias], part)
            world = [transform(p, basis, center) for p in product(*zip(lo, hi))]
            kind = part["shape"]["kind"]
            outline = world
            if kind in {"extrusion", "profile_loft", "mesh", "tube_sweep", "sdf", "radial_deform", "section_frame", "revolve"}:
                shape = part["shape"]
                if kind == "extrusion":
                    local = [(x, y, z) for x, y in shape["outline_cm"] for z in (0, shape["height_cm"])]
                elif kind == "profile_loft":
                    local = [(x, y, s["z_cm"]) for s in shape["sections"] for x, y in s["outline_cm"]]
                else:
                    local = evaluated[alias]["vertices_cm"]
                outline = [transform(p, basis, center) for p in local]
            result.append({"structure": structure["id"], "component": part["id"], "alias": alias,
                           "region": structure["region"], "role": structure["role"], "kind": kind,
                           "polygon": hull(outline), "z": [min(p[2] for p in world), max(p[2] for p in world)],
                           "position": center, "basis": basis, "bounds": [lo, hi], "shape": part["shape"],
                           "outliner": display[alias], "formula": formula(part["shape"]),
                           **{key: part[key] for key in APPEARANCE if key in part}})
    return result
