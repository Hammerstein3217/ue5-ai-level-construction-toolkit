"""Layout checks with evidence that can be used as AI revision input."""

from itertools import pairwise
import math

from alct.blockout import BlockoutError, digest
from alct.geometry import stable_id
from alct.quality import evaluate_checks, heights_at
from alct.assets.decision import notice
from alct.outliner import readable
from .detail import report as detail_report
from .model import compile_layout, component_alias, geometry, inside, inverse


WEIGHTS = {"scale": 25, "clearance": 25, "openness": 15, "structure": 20, "flow": 15}
PASS_SCORE = 80


def interpolate(a, b, t):
    return tuple(x + t*(y-x) for x, y in zip(a, b))


def polygon_contains(p, polygon):
    x, y = p[:2]
    return sum(
        (a[1] > y) != (b[1] > y) and x < a[0] + (b[0]-a[0])*(y-a[1])/(b[1]-a[1])
        for a, b in zip(polygon, polygon[1:] + polygon[:1])
    ) % 2 == 1


def contains(point, component):
    local = inverse(point, component["basis"], component["position"])
    lo, hi = component["bounds"]
    if not all(a + .01 < v < b - .01 for v, a, b in zip(local, lo, hi)):
        return False
    shape = component["shape"]
    if shape["kind"] == "extrusion":
        if not polygon_contains(local, shape["outline_cm"]) or any(
            polygon_contains(local, h) for h in shape.get("holes_cm", [])
        ):
            return False
        top = shape["height_cm"]
        return not any(polygon_contains(local, h["outline_cm"])
                       and (local[2] <= h["depth_cm"] if h["side"] == "start" else local[2] >= top-h["depth_cm"])
                       for h in shape.get("recesses", []))
    if shape["kind"] in {"revolve", "section_frame"}:
        x, y, z = local
        if shape["kind"] == "section_frame":
            w, h = shape["size_cm"]
            offset = min(w/2-abs(x), h/2-abs(y))
        else:
            turn = math.tau / shape.get("sides", 48)
            offset = math.hypot(x,y)*math.cos(math.atan2(y,x) % turn - turn/2)/math.cos(turn/2)
        return polygon_contains((offset,z), shape["profile_cm"])
    if shape["kind"] == "sphere":
        return math.hypot(*local) < shape["radius_cm"]
    if shape["kind"] == "torus":
        x, y, z = local
        return (math.hypot(x, y)-shape["major_radius_cm"])**2 + z*z < shape["minor_radius_cm"]**2
    if shape["kind"] not in {"box", "stairs", "asset"}:
        return polygon_contains(point, component["polygon"])
    return True


def supported(point, floors, step, terrain=None, exact=False):
    for floor in floors:
        if floor["kind"] in {"section_frame", "revolve"}:
            if floor["z"][0]-step <= point[2] <= floor["z"][1]+step:
                if "_faces" not in floor:
                    from alct.evaluator import evaluate
                    from .model import transform
                    mesh = evaluate(floor["shape"])
                    vertices = [transform(v, floor["basis"], floor["position"]) for v in mesh["vertices_cm"]]
                    floor["_faces"] = [[vertices[i] for i in tri] for tri in mesh["triangles"]]
                hits = heights_at(floor["_faces"], *point[:2])
                if hits and abs(hits[-1]-point[2]) <= step:
                    return True
            continue
        if (exact and floor["kind"] in {"extrusion", "box", "stairs"}) or (
            floor["kind"] == "extrusion" and floor["shape"].get("holes_cm")
        ):
            if not floor["z"][0]-step <= point[2] <= floor["z"][1]+step:
                continue
            lx, ly, lz = inverse(point, floor["basis"], floor["position"])
            lo, hi = floor["bounds"]
            if floor["kind"] == "stairs":
                if lo[0]-.02 <= lx <= hi[0]+.02 and lo[1]-.02 <= ly <= hi[1]+.02:
                    count = floor["shape"]["steps"]
                    progress = (lx-lo[0])/(hi[0]-lo[0])
                    tread = max(1, min(count, math.floor(progress*count)+1))*hi[2]/count
                    if abs(lz-tread) <= step:
                        return True
                continue
            normal = floor["basis"][2][2]
            if normal < .10:
                continue
            dz = (hi[2]-lz)/normal
            if abs(dz) > step:
                continue
            x = lx + dz*floor["basis"][0][2]
            y = ly + dz*floor["basis"][1][2]
            if floor["kind"] == "box":
                if lo[0]-.02 <= x <= hi[0]+.02 and lo[1]-.02 <= y <= hi[1]+.02:
                    return True
                continue
            shape = floor["shape"]
            probes = [(x,y),(x-.02,y),(x+.02,y),(x,y-.02),(x,y+.02)]
            if any(polygon_contains(p,shape["outline_cm"]) and not any(polygon_contains(p,h) for h in shape.get("holes_cm",[]))
                   for p in probes):
                return True
            continue
        if floor["role"] in {"stairs", "ramp"}:
            if floor["z"][0] - step <= point[2] <= floor["z"][1] + step and polygon_contains(point, floor["polygon"]):
                return True
        elif abs(floor["z"][1] - point[2]) <= step and polygon_contains(point, floor["polygon"]):
            return True
    return terrain is not None and abs(terrain - point[2]) <= step


def unframed_percentage(region, features, width, depth, min_width):
    """Count floor samples far from any meaningful interior footprint."""
    x0, y0 = region["bounds_cm"][:2]
    footprints = []
    for feature in features:
        if len(feature["polygon"]) < 3 or feature["z"][1] - region["floor_z_cm"] < 65:
            continue
        x, y = zip(*feature["polygon"])
        box = min(x), min(y), max(x), max(y)
        if (box[2]-box[0])*(box[3]-box[1]) >= (min_width*.85)**2:
            footprints.append(box)
    if not footprints:
        return 100
    limit = min(480, min(width, depth)*.48)
    return sum(all(math.hypot(max(a-x, 0, x-c), max(b-y, 0, y-d)) > limit for a, b, c, d in footprints)
               for x in (x0+(i+.5)*width/10 for i in range(10))
               for y in (y0+(i+.5)*depth/10 for i in range(10)))


def check(layout, reference_metrics=None, profile=None):
    geometry_layout = layout
    joint_error = None
    try:
        content, plan = compile_layout(layout)
    except BlockoutError as error:
        if error.details["code"] != "INVALID_WALL_JUNCTION":
            raise
        # Review the source wall boxes so an invalid edit can still be diagnosed
        # and submitted for revision. Construction always requires the fitted plan.
        joint_error = error.details
        geometry_layout = {**layout, "connections":[
            {key:value for key,value in link.items() if key != "wall_junctions"}
            for link in layout["connections"]]}
        content, plan = compile_layout(geometry_layout)
    junctions = []
    parts = geometry(geometry_layout, plan, junction_report=junctions)
    from .graybox import ground_sampler
    terrain_at = ground_sampler(content.get("heightfield"))
    exact_ground = bool(layout.get("heightfield") or layout.get("building_access"))
    metric = layout["metrics"]
    min_width = metric["capsule_diameter_cm"] + metric.get("width_margin_cm", 40)
    min_height = metric["capsule_height_cm"] + metric.get("height_margin_cm", 20)
    by_id = {r["id"]: r for r in layout["regions"]}
    links = {c["id"]: c for c in layout["connections"]}
    issues = []
    routes = []

    def report(group, code, ident, message, measured, required, severity="error"):
        issues.append({"category": group, "code": code, "id": ident, "message": message,
                       "actual": measured, "expected": required, "severity": severity})

    if joint_error:
        report("structure", joint_error["code"], joint_error["object_id"], joint_error["message"],
               "墙端未能完成收口，当前检查使用源墙段", "两侧共面接触且通行净空充足")

    if reference_metrics:
        for key in ("capsule_diameter_cm", "capsule_height_cm", "step_cm", "slope_deg"):
            if abs(metric[key] - reference_metrics[key]) > .1:
                report("scale", "PROJECT_METRIC", "metrics", f"{key} 与项目记录不符。", metric[key], reference_metrics[key])
    if layout.get("assumptions"):
        report("scale", "ASSUMPTIONS", "metrics", "交付说明需要保留待确认的设计假设。", len(layout["assumptions"]), 0, "info")

    floors = [p for p in parts if p["role"] in {"floor", "stairs", "ramp"} and p["kind"] != "anchor"]
    blockers = [p for p in parts if p["role"] not in {"floor", "socket", "ramp", "stairs"} and p["kind"] != "anchor"]
    def footprint_bounds(rows):
        result = []
        for part in rows:
            if part["polygon"]:
                xs, ys = zip(*part["polygon"])
                result.append((part, min(xs), min(ys), max(xs), max(ys)))
        return result

    solid_bounds = footprint_bounds(blockers)
    support_bounds = footprint_bounds(floors)
    for structure in layout["structures"]:
        attached = [p for p in parts if p["structure"] == structure["id"] and p["kind"] != "anchor"]
        if not attached and structure["role"] != "socket":
            report("structure", "UNMODELED_STRUCTURE", structure["id"], "结构缺少可生成的实体构件。", 0, 1)
        if profile and structure["role"] == "stairs":
            recommend = [profile["stairs"]["rise_cm"], profile["stairs"]["tread_cm"]]
            for part in attached:
                shape = part["shape"]
                if part["kind"] == "stairs":
                    depth, _, height = shape["size_cm"]
                    rise, tread = height/shape["steps"], depth/shape["steps"]
                    if rise > metric["step_cm"]:
                        report("scale", "STEP_HEIGHT_LIMIT", structure["id"], "踏步超过角色自动上台阶能力。",
                               round(rise, 1), metric["step_cm"])
                    elif not all(lo <= n <= hi for n, (lo, hi) in zip((rise, tread), recommend)):
                        report("scale", "PROJECT_STAIR_RECOMMENDATION", structure["id"], "踏步高或踏面深偏离 AGLS 常规建议。",
                               [round(rise, 1), round(tread, 1)], recommend, "warning")
        if structure["role"] not in {"landmark", "furniture"} or not attached:
            continue
        base = min(attached, key=lambda p: p["z"][0])
        foot = [*base["position"][:2], base["z"][0]]
        if not supported(foot, floors, 5):
            report("structure", "FLOATING_STRUCTURE", structure["id"], "落地布置缺少对应承托面。",
                   [round(v, 1) for v in foot], "基座接地或改为明确的墙面、悬挂结构")
    adjacency = {key: set() for key in by_id}
    for key, link in links.items():
        points = link["points_cm"]
        start, end = by_id[link["from"]], by_id[link["to"]]
        adjacency[link["from"]].add(link["to"])
        if link["kind"] != "one_way":
            adjacency[link["to"]].add(link["from"])
        for point, region in ((points[0], start), (points[-1], end)):
            on_level = abs(point[2]-region["floor_z_cm"]) <= metric["step_cm"]
            if not on_level and region["type"] == "vertical":
                on_level = supported(point, [f for f in floors if f["region"] == region["id"]], metric["step_cm"])
            if not inside(point, region["bounds_cm"], 1) or not on_level:
                report("flow", "ENDPOINT", key, f"端点应落在 {region['label']} 的轮廓和地面附近。",
                       list(point), {"bounds_cm": region["bounds_cm"], "floor_z_cm": region["floor_z_cm"]})
        spacing = (profile or {}).get("clearance", {}).get(link.get("clearance_profile"))
        declared = [link["width_cm"], link["height_cm"]]
        required = [min_width, min_height]
        if spacing:
            required = [max(unit, capsule + 1) for unit, capsule in zip(
                spacing["minimum"], (metric["capsule_diameter_cm"], metric["capsule_height_cm"]))]
        if any(value < limit for value, limit in zip(declared, required)):
            report("clearance", "PROJECT_CLEARANCE" if spacing else "PORTAL_SIZE", key,
                   "连接净空低于对应通行标准。", declared, required)
        elif spacing and any(value < limits[0] for value, limits in zip(declared, spacing["recommended"])):
            report("clearance", "PROJECT_CLEARANCE_RECOMMENDATION", key, "已够最低净空，低于 AGLS 常规推荐。",
                   declared, spacing["recommended"], "warning")
        missing_floor = collision = None
        width, headroom = (max(a, b) for a, b in zip(declared, required))
        ramp_slope = 0
        for a, b in pairwise(points):
            dx, dy, dz = (v-u for u, v in zip(a, b))
            span = math.hypot(dx, dy)
            slope = math.degrees(math.atan2(abs(dz), span))
            ramp_slope = max(ramp_slope, slope)
            if abs(dz) > metric["step_cm"] and slope > metric["slope_deg"] and (
                link["kind"] != "vertical" or link.get("clearance_profile") == "ramp"
            ):
                report("scale", "ROUTE_SLOPE", key, "普通动线超过可行走坡度。", round(slope, 1), metric["slope_deg"])
            if not span:
                if abs(dz) > metric["step_cm"]:
                    report("flow", "VERTICAL_GAP", key, "垂直位移需要可表达的通行结构与连续路径。",
                           round(abs(dz), 1), metric["step_cm"])
                continue
            xoff, yoff = -dy/span, dx/span
            samples = max(1, min(180, math.ceil(span/42)))
            broad = [min(a[0], b[0])-width, min(a[1], b[1])-width,
                     max(a[0], b[0])+width, max(a[1], b[1])+width]
            left,bottom,right,top = broad
            low,high = sorted((a[2],b[2]))
            nearby = [p for p,x0,y0,x1,y1 in solid_bounds
                      if x0<=right and x1>=left and y0<=top and y1>=bottom
                      and p["z"][0]<high+headroom and p["z"][1]>low]
            local_floors = [p for p,x0,y0,x1,y1 in support_bounds
                            if x0<=right and x1>=left and y0<=top and y1>=bottom
                            and p["z"][0]-metric["step_cm"]<=high and p["z"][1]+metric["step_cm"]>=low]
            for i in range(samples+1):
                p = interpolate(a, b, i/samples)
                terrain = terrain_at(p)
                if missing_floor is None and not supported(p, local_floors, max(2, metric["step_cm"]), terrain, exact_ground):
                    missing_floor = [round(v, 1) for v in p]
                if collision:
                    continue
                if terrain is not None and p[2]+metric["step_cm"] < terrain < p[2]+headroom:
                    collision = {"point_cm": [round(v, 1) for v in p], "structure": "landscape", "component": "heightfield"}
                    continue
                # Check the designed corridor, allowing for the review threshold on narrow links.
                for offset in (-width/2 + 2, 0, width/2 - 2):
                    for height in (5, headroom/2, headroom-2):
                        test = (p[0]+xoff*offset, p[1]+yoff*offset, p[2]+height)
                        hit = next((part for part in nearby if part["z"][0] < test[2] < part["z"][1]
                                    and contains(test, part)), None)
                        if hit:
                            collision = {"point_cm": [round(v, 1) for v in test],
                                         "structure": hit["structure"], "component": hit["component"]}
                            break
                    if collision:
                        break
        if missing_floor:
            report("structure", "ROUTE_SUPPORT", key, "抽查动线路点缺少地面、坡道或楼梯承托。", missing_floor, "连续承托")
        if collision:
            report("clearance", "ROUTE_OBSTRUCTION", key, "组件侵入规划净空。", collision, width)
        if (profile and link.get("clearance_profile") == "ramp"
                and profile["ramp_recommended_max_deg"] < ramp_slope <= metric["slope_deg"]):
            report("scale", "PROJECT_RAMP_RECOMMENDATION", key, "坡道高于 AGLS 常规推荐坡度。",
                   round(ramp_slope, 1), profile["ramp_recommended_max_deg"], "warning")

    start_node = next((r["id"] for r in by_id.values() if r["type"] == "entry"), layout["regions"][0]["id"])
    visited, frontier = {start_node}, [start_node]
    while frontier:
        for other in adjacency[frontier.pop()] - visited:
            visited.add(other)
            frontier.append(other)
    for key in sorted(set(by_id)-visited):
        report("flow", "REGION_UNREACHABLE", key, "从入口无法到达区域。", "未连通", "有向可达")

    for region in layout["regions"]:
        key = region["id"]
        x0, y0, x1, y1 = region["bounds_cm"]
        width, depth = x1-x0, y1-y0
        outline = region.get("outline_cm")
        area = (abs(sum(a[0]*b[1]-a[1]*b[0] for a,b in zip(outline,outline[1:]+outline[:1])))/2
                if outline else width*depth) / 10000
        elevation = region["floor_z_cm"]
        if min(width, depth) < min_width:
            report("scale", "REGION_NARROW", key, "区域短边小于角色舒适净宽。", min(width, depth), min_width)
        implied_ground = region["type"] in {"entry", "outdoor", "transition"} and terrain_at(((x0+x1)/2, (y0+y1)/2)) is not None
        if not implied_ground and not any(f["region"] == key for f in floors):
            report("structure", "REGION_WITHOUT_FLOOR", key, "区域缺少可落地的 ALCT 地面构件。", 0, 1)
        local = [p for p in blockers if p["region"] == key]
        architectural = [p for p in local if p["role"] in {"wall", "structure", "landmark"}]
        if not architectural and region["type"] not in {"entry", "outdoor", "transition"}:
            report("structure", "UNDEFINED_REGION", key, "应有墙、结构边界或地标来说明这是怎样的空间。",
                   0, 1)
        if region["type"] in {"hub", "landmark"} and not (
            region.get("landmark") and any(p["role"] == "landmark" and p["z"][1]-elevation >= 100 for p in local)
        ):
            report("structure", "LANDMARK_REQUIRED", key, "枢纽或地标区需要可观察的实体地标和识别说明。", 0, 1)
        interior = [p for p in local if p["role"] in {"structure", "furniture", "landmark"}]
        covered = sum(any(contains((x0+(i+.5)*width/10, y0+(j+.5)*depth/10, elevation+50), p)
                          for p in interior) for i in range(10) for j in range(10))
        broad = min(width, depth) >= max(600, metric["capsule_diameter_cm"]*8) and area >= 75
        if broad:
            free = unframed_percentage(region, interior, width, depth, min_width)
            deliberate = region.get("open_space_reason") and any(
                p["role"] == "landmark" and p["z"][1]-elevation >= 100 for p in interior
            )
            ceiling = 75 if deliberate else 36
            if free > ceiling:
                report("openness", "EMPTY_SPAN", key,
                       "开敞区缺少能划分空间或引导行进的实体。请用功能体量组织空间，或缩减区域。",
                       {"area_m2": round(area), "unframed_pct": free, "occupied_pct": covered},
                       {"max_unframed_pct": ceiling})
        if covered > 62:
            report("openness", "CROWDED_REGION", key, "室内构件占据过多区域，复查转向余量。",
                   covered, 62, "warning")

    main_edges = {s.removeprefix("-") for s in layout["routes"][0]["connections"]}
    for route in layout["routes"]:
        distance = 0
        previous = None
        paths = []
        for link_id in route["connections"]:
            reverse = link_id.startswith("-")
            link = links[link_id.removeprefix("-")]
            a, b = (link["to"], link["from"]) if reverse else (link["from"], link["to"])
            if reverse and link["kind"] == "one_way" or previous is not None and previous != a:
                report("flow", "DISCONTINUOUS_ROUTE", route["id"], "路线跨越不相接的区域或逆行单向连接。",
                       [previous, link_id], "按连续且允许的方向连接")
            pts = link["points_cm"][::-1] if reverse else link["points_cm"]
            if paths:
                gap = math.dist(paths[-1][-1], pts[0])
                if gap > .01:
                    if previous == a:
                        report("flow", "ROUTE_SEGMENT_GAP", route["id"], "两段路线在区域内缺少连续的实际路径。",
                               round(gap, 1), "共享接点或显式补足中间路段")
                    distance += gap
            paths.append(pts)
            distance += sum(math.dist(x, y) for x, y in pairwise(pts))
            previous = b
        seconds = distance / metric["speed_cm_s"] + route["dwell_seconds"]
        routes.append({"id": route["id"], "distance_m": round(distance/100, 2),
                       "seconds": round(seconds, 1), "travel_seconds": round(seconds-route["dwell_seconds"], 1)})
        if route is not layout["routes"][0] and not {
            s.removeprefix("-") for s in route["connections"]
        } - main_edges:
            report("flow", "REPEATED_ROUTE", route["id"], "这条补充路线复用了主线的所有经过处。",
                   route["connections"], "独立通道、不同的观察点，或明确标为回程", "warning")
    if layout.get("target_seconds"):
        target = layout["target_seconds"]
        if abs(routes[0]["seconds"] - target) > max(10, target * .25):
            report("flow", "TIME_TARGET", routes[0]["id"], "主线估时偏离目标。",
                   routes[0]["seconds"], target, "warning")

    quality = None
    if "quality_checks" in layout:
        def resolve(reference):
            return stable_id("paper_"+layout["id"], component_alias(*reference.split("/")))

        quality = evaluate_checks(plan, layout["quality_checks"], resolve=resolve)
        for row in quality["checks"]:
            if not row["passed"]:
                failed = [sample for sample in row["samples"] if not sample["passed"]]
                report("structure", "QUALITY_CHECK_FAILED", row["id"], "实体接地、水平面或净空检查失败。",
                       failed[0], row["kind"])

    scores = {key: max(0, weight - sum(8 if row["severity"] == "error" else 3 if row["severity"] == "warning" else 0
                                       for row in issues if row["category"] == key))
              for key, weight in WEIGHTS.items()}
    score = sum(scores.values())
    display = [{key: value for key, value in part.items() if key not in {"shape", "basis", "bounds", "z", "_faces"}}
               for part in parts]
    return {"passed": score >= PASS_SCORE and all(row["severity"] != "error" for row in issues), "score": score,
            "threshold": PASS_SCORE, "scores": scores, "weights": WEIGHTS, "issues": issues, "routes": routes,
            "outline": {"structures": {s["id"]: content["objects"]["s_"+s["id"]]["outliner"]
                                       for s in layout["structures"]},
                        "regions": {r["id"]: readable(r["label"], r["id"]) for r in layout["regions"]}},
            **({"mode_notice": notice(layout["design_choice"])} if "design_choice" in layout else {}),
            "detail": detail_report(layout), "parts": display, "source_sha256": digest(layout), "object_count": len(content["objects"]),
            **({"quality": quality} if quality else {}),
            **({"wall_junctions": junctions} if junctions else {}),
            "runtime": {"状态": "未验证", "说明": "纸面轮廓和净空使用几何抽样。引擎里的实际角色跑图须单独验证。"}}
