"""Fit explicitly paired room and corridor wall ends in the horizontal plane."""

import math
from typing import NamedTuple

from alct.blockout import BlockoutError, check_outline, fields, vector
from alct.transform import axes, transform

EPS = 1e-5  # World cm; permits round-off in composed rotations.


def require(condition, message, ident):
    if not condition:
        raise BlockoutError("INVALID_WALL_JUNCTION", message, ident)


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1]


def cross(a, b):
    return a[0] * b[1] - a[1] * b[0]


def delta(a, b):
    return (a[0] - b[0], a[1] - b[1])


def offset(point, direction, distance):
    return (point[0] + direction[0] * distance, point[1] + direction[1] * distance)


def left(direction):
    return (-direction[1], direction[0])


def line_hit(point, direction, face, face_axis):
    return cross(delta(face, point), face_axis) / cross(direction, face_axis)


class Wall:
    def __init__(self, owner, part, ref, axis):
        size = part["shape"].get("size_cm")
        require(
            owner["role"] == "wall"
            and part["shape"]["kind"] == "box"
            and fields(part["shape"], {"kind", "size_cm"})
            and vector(size, 3, 1, 100000)
            and not any(row.get(axis) for row in (part, owner) for axis in ("pitch_deg", "roll_deg")),
            "收口需要引用竖直的实体箱形墙段。",
            ref,
        )
        self.part = part
        self.ref = ref
        self.axis = axis
        self.height = size[2]
        self.half_length = size[axis] / 2
        self.half_thickness = size[1 - axis] / 2
        self.center = transform(part["location_cm"], axes(owner), owner["location_cm"])
        yaw = owner.get("yaw_deg", 0) + part.get("yaw_deg", 0) + 90 * axis
        angle = math.radians(yaw)
        self.direction = (math.cos(angle), math.sin(angle))
        # Corners are in an axial frame. Indices 0,3 form the minus end and 1,2 the plus end.
        self.outline = [
            [s * self.half_length, t * self.half_thickness] for s, t in ((-1, -1), (1, -1), (1, 1), (-1, 1))
        ]
        self.used = set()

    def world(self, corner):
        x, y = self.outline[corner]
        return offset(offset(self.center, self.direction, x), left(self.direction), y)

    def cut(self, end, plane_point, plane_axis):
        for i in end:
            self.outline[i][0] += line_hit(self.world(i), self.direction, plane_point, plane_axis)

    def result(self):
        points = self.outline if self.axis == 0 else [[-y, x] for x, y in self.outline]
        require(
            check_outline(points)
            and all(self.outline[j][0] > self.outline[i][0] for i, j in ((0, 1), (3, 2))),
            "两端裁切耗尽了墙段长度。",
            self.ref,
        )
        x, y, z = self.part["location_cm"]
        return {
            **self.part,
            "location_cm": [x, y, z - self.height / 2],
            "shape": {"kind": "extrusion", "outline_cm": points, "height_cm": self.height},
        }


class WallEnd(NamedTuple):
    wall: Wall
    corners: tuple
    direction: tuple
    center: tuple

    def edge(self):
        return [self.wall.world(i) for i in self.corners]


def fit_pair(a, b, clear_width):
    """First wall runs through the corner. Second butts to its outside face."""
    wa, ea, da, pa = a
    wb, eb, db, pb = b
    na, nb = left(da), left(db)
    if abs(cross(da, db)) < 1e-8:
        require(
            dot(da, db) < 0
            and abs(dot(delta(pa, pb), nb)) <= abs(wa.half_thickness - wb.half_thickness) + EPS,
            "平接墙端需要面对面，较薄端面须落在较厚端面上。",
            wa.ref,
        )
        common = offset(pa, da, dot(delta(pb, pa), da) / 2)
        require(
            math.dist(pa, pb) <= 2 * (wa.half_thickness + wb.half_thickness),
            "指定的平接端相距过远。",
            wa.ref,
        )
        wa.cut(ea, common, na)
        wb.cut(eb, common, na)
        return
    # Declared ends must already run to the joint's neighborhood. A distant or
    # reversed reference must not grow a wall across another room.
    # Walls laid out by offsetting a corridor centerline end at the bend station.
    # Their offset axes meet width/2 * tan(turn/2) away from that station.
    turn = math.atan2(abs(cross(da, db)), -dot(da, db))
    allowance = 2 * (wa.half_thickness + wb.half_thickness) + clear_width / 2 * math.tan(turn / 2)
    require(
        max(abs(line_hit(pa, da, pb, db)), abs(line_hit(pb, db, pa, da))) <= allowance,
        "墙端未接近同一交点，请核对端点或延长源墙段。",
        wa.ref,
    )
    through_face = offset(pb, nb, math.copysign(wb.half_thickness, dot(da, nb)))
    butt_face = offset(pa, na, -math.copysign(wa.half_thickness, dot(db, na)))
    wa.cut(ea, through_face, db)
    wb.cut(eb, butt_face, da)


def segment_distance(point, a, b):
    axis = delta(b, a)
    t = max(0, min(1, dot(delta(point, a), axis) / dot(axis, axis)))
    return math.dist(point, offset(a, axis, t))


def check_portal(link, sides):
    centers, walls, gaps = [], [], []
    for a, b in sides:
        wa, wb = a.wall, b.wall
        corners = b.edge()
        # Both ends of the contact segment must lie on one actual finished face,
        # including after a neighboring junction has trimmed the other end.
        if abs(cross(a.direction, b.direction)) < 1e-8:
            smaller, larger = sorted((a, b), key=lambda end: end.wall.half_thickness)
            face = larger.edge()
            gaps.append(max(segment_distance(p, *face) for p in smaller.edge()))
        else:
            faces = [(0, 1), (1, 2), (2, 3), (3, 0)]
            gaps.append(
                min(max(segment_distance(p, wa.world(i), wa.world(j)) for p in corners) for i, j in faces)
            )
        centers.append(tuple((p + q) / 2 for p, q in zip(*corners)))
        walls.extend((wa, wb))
    first, second = [butt.wall for _, butt in sides]
    require(
        abs(cross(first.direction, second.direction)) < 1e-6,
        "同一门口的两道连廊侧墙须平行，请在变宽处明确分段。",
        link["id"],
    )
    span = delta(centers[1], centers[0])
    for (a, b), sign in zip(sides, (1, -1)):
        if abs(cross(a.direction, b.direction)) < 1e-8:
            normal = left(b.direction)
            inward = math.copysign(1, sign * dot(span, normal))
            step = dot(delta(a.wall.center, b.wall.center), normal) + inward * (
                a.wall.half_thickness - b.wall.half_thickness
            )
            require(abs(step) <= EPS, "不同厚度的平接墙应对齐通道内侧面。", link["id"])
    width = abs(cross(span, first.direction)) - first.half_thickness - second.half_thickness
    require(
        width + EPS >= link["width_cm"] and max(gaps) <= EPS,
        f"门侧接缝或净宽校验失败：净宽 {width:.3f} cm，端面偏差 {max(gaps):.6f} cm。",
        link["id"],
    )
    bottom = max(w.center[2] - w.height / 2 for w in walls)
    top = min(w.center[2] + w.height / 2 for w in walls)
    for p, q in zip(link["points_cm"], link["points_cm"][1:]):
        travel = delta(q, p)
        det = cross(travel, span)
        if abs(det) < EPS:
            continue
        rel = delta(centers[0], p)
        t, u = cross(rel, span) / det, cross(rel, travel) / det
        if -EPS <= t <= 1 + EPS and -EPS <= u <= 1 + EPS:
            z = p[2] + t * (q[2] - p[2])
            if bottom <= z + EPS and top + EPS >= z + link["height_cm"]:
                return {
                    "connection": link["id"],
                    "sides": {
                        name: {"walls": [a.wall.ref, b.wall.ref], "seam_cm": round(gap, 7)}
                        for name, (a, b), gap in zip(("left", "right"), sides, gaps)
                    },
                    "width_cm": round(width, 4),
                    "max_seam_cm": round(max(gaps), 7),
                    "height_cm": round(top - z, 4),
                }
    require(False, "两侧墙端须跨在动线上，并从该处地面连续封至通行净高。", link["id"])


def fitted_structures(layout):
    links = [c for c in layout["connections"] if "wall_junctions" in c]
    if not links:
        return layout["structures"], []
    parts = {s["id"] + "/" + c["id"]: (s, c) for s in layout["structures"] for c in s["components"]}
    walls, portals = {}, []

    def endpoint(token, ident):
        require(isinstance(token, str), "墙端引用格式为 结构/构件:x+、x-、y+ 或 y-。", ident)
        ref, _, side = token.rpartition(":")
        require(ref in parts and side in ("x+", "x-", "y+", "y-"), "无效的墙端引用：" + token, ident)
        axis = int(side[0] == "y")
        if ref not in walls:
            walls[ref] = Wall(*parts[ref], ref, axis)
        wall = walls[ref]
        require(axis == wall.axis and side not in wall.used, "一个墙端只能参加一次收口：" + token, ident)
        wall.used.add(side)
        sign = 1 if side[1] == "+" else -1
        direction = tuple(sign * x for x in wall.direction)
        return WallEnd(
            wall,
            ((1, 2) if sign == 1 else (0, 3)),
            direction,
            offset(wall.center, direction, wall.half_length),
        )

    for link in links:
        joints = link["wall_junctions"]
        require(isinstance(joints, list), "wall_junctions 必须是门口数组。", link["id"])
        for joint in joints:
            require(fields(joint, {"left", "right"}), "每处收口须同时指定门口左右两侧。", link["id"])
            sides = []
            for side in ("left", "right"):
                pair = joint[side]
                require(isinstance(pair, list) and len(pair) == 2, "每侧须引用两个墙端。", link["id"])
                a, b = (endpoint(token, link["id"]) for token in pair)
                require(a.wall is not b.wall, "墙段不能连接自身。", link["id"])
                fit_pair(a, b, link["width_cm"])
                sides.append((a, b))
            portals.append((link, sides))
    replacements = {ref: wall.result() for ref, wall in walls.items()}
    checks = [check_portal(link, sides) for link, sides in portals]
    return [
        {**s, "components": [replacements.get(s["id"] + "/" + p["id"], p) for p in s["components"]]}
        for s in layout["structures"]
    ], checks
