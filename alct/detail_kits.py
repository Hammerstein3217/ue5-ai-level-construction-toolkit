"""Dimension-driven, editable graybox assemblies shared by ALCT and Paper Layout."""

import math
import re

from .blockout import BlockoutError, bounded, digest, fields, vector


def part(id, label, position, shape, color, **pose):
    return {"id": id, "label": label, "location_cm": list(position), "shape": shape,
            "color_hex": color, **pose}


def box(id, label, position, size, color, **pose):
    return part(id, label, position, {"kind": "box", "size_cm": list(size)}, color, **pose)


def rect(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def extrusion(id, label, position, outline, depth, color, *, holes=(), **pose):
    shape = {"kind": "extrusion", "outline_cm": outline, "height_cm": depth}
    if holes:
        shape["holes_cm"] = list(holes)
    return part(id, label, position, shape, color, **pose)


def circle(radius, sides):
    return [[radius * math.cos(i * math.tau / sides), radius * math.sin(i * math.tau / sides)]
            for i in range(sides)]


def loft(id, label, position, rings, color, **pose):
    start = rings[0][0]
    x, y, z = position
    shape = {"kind": "profile_loft", "sections": [
        {"z_cm": height - start, "outline_cm": outline} for height, outline in rings]}
    return part(id, label, (x, y, z + start), shape, color, **pose)


def chamfer_rect(x0, x1, half_width, corner):
    return [[x0 + corner, -half_width], [x1 - corner, -half_width], [x1, -half_width + corner],
            [x1, half_width - corner], [x1 - corner, half_width], [x0 + corner, half_width],
            [x0, half_width - corner], [x0, -half_width + corner]]


def road_wheel(id, x, y, radius, side):
    rubber = [(0, .86), (2.1, .98), (3.9, 1), (17.3, 1), (19.1, .989), (21.2, .86)]
    hub = [(0, .58), (1.2, .64), (2.4, .61)]
    return [
        loft(id + "_tire", "独立轮胎", (x, y - 10.6 * side, radius),
             [(z, circle(radius * f, 20)) for z, f in rubber], "#2B302F", roll_deg=90 * side),
        loft(id + "_hub", "轮圈和轮毂", (x, y + 9.4 * side, radius),
             [(z, circle(radius * f, 14)) for z, f in hub], "#9EA29A", roll_deg=90 * side),
    ]


def road_car(length_cm, width_cm, body_style, paint):
    x, y = length_cm / 2, width_cm / 2
    roof, r, rear, rake = {"sedan": (139, 32.5, .255, 42.7), "wagon": (148, 33.5, .408, 36),
                           "utility": (158, 35.2, .365, 32.5)}[body_style]
    belt = 2 * r + 7.9
    sill = 91.4 if body_style == "utility" else 85.5
    axle, wheel_y, front_glass = x - 77, y - 12, length_cm * .225
    rear_glass = -rear * length_cm
    dark, glass, light = "#303735", "#527884", "#E9DDC0"

    def body(id, label, stations, color):
        return loft(id, label, (0, 0, 0), [(z, chamfer_rect(a, b, w, c)) for z, a, b, w, c in stations], color)

    parts = [
        body("upper_body", "前舱、肩线与后厢钣金", [
            (belt, -x+10.5, x-10.9, y-1.2, 15), (sill-3, -x+10, x-12.8, y, 16),
            (sill, -x+20, x-25.8, y-7.2, 17)], paint),
        body("chassis", "内缩底板与轴间框架", [
            (21.5, -x+29, x-29, y-25.5, 16), (40.5, -x+26, x-27, y-25.7, 16),
            (belt+2.5, -x+15, x-15.9, y-22.2, 16)], dark),
        body("glazing", "倾斜风挡与收分侧窗", [
            (sill-.5, rear_glass, front_glass, y-10.4, 14),
            (roof-5.5, rear_glass+(36 if body_style == "sedan" else 10.5), front_glass-rake, y-24, 13)], glass),
        body("roof", "收边车顶", [
            (roof-6.9, rear_glass+(34 if body_style == "sedan" else 9.5), front_glass-rake+2.6, y-22.4, 12),
            (roof+.5, rear_glass+(40 if body_style == "sedan" else 15), front_glass-rake-4.4, y-26, 15)], paint),
        box("grille", "前格栅", (x-11.2, 0, 64.4), (11.3, width_cm*.49, 14), dark),
        box("plate", "前牌照底板", (x-3.9, 0, 49.5), (2.7, 29, 9.7), light),
    ]
    for sign, end in ((-1, "rear"), (1, "front")):
        center = sign * (x - 7.7)
        parts.extend([
            body(end+"_bumper", "带倒角的保险杠", [
                (32, center-7.4, center+7.4, y-13, 6), (43, center-8.1, center+8.1, y-8.1, 5.7),
                (49, center-5.5, center+5.5, y-10.1, 4.8)], dark),
            body(end+"_fascia", "前后围下半部", [
                (25, center-19, center-1, y-11, 6), (belt+.5, center-18, center-2, y-8.7, 5.5)]
                 if sign > 0 else [(25, center+1, center+19, y-11, 6),
                                    (belt+.5, center+2, center+18, y-8.7, 5.5)], paint),
            box(end+"_axle", "通向轮心的独立车轴", (sign*axle, 0, r), (8, 2*wheel_y, 8), dark),
        ])
        for side, name in ((-1, "r"), (1, "l")):
            id = end + "_" + name
            parts.extend(road_wheel(id, sign*axle, side*wheel_y, r, side))
            parts.append(box(id+"_lamp", "前照灯" if sign > 0 else "尾灯",
                             (sign*(x-9.6), side*(y-24.5), 69.3), (11.7, 28.8, 10.9),
                             light if sign > 0 else "#A95640"))

    low, high, arch_radius = 20, belt + 2.3, r + 5
    profile = [[-x+13.5, 0]]
    for center in (-axle, axle):
        arc = [[center + arch_radius*math.cos(math.pi-i*math.pi/12),
                r + arch_radius*math.sin(math.pi-i*math.pi/12) - low] for i in range(13)]
        profile.extend([[arc[0][0], 0], *arc, [arc[-1][0], 0]])
    profile.extend([[x-14.3, 0], [x-14.3, high-low], [-x+13.5, high-low]])
    for side, name in ((-1, "r"), (1, "l")):
        parts.extend([
            extrusion(name+"_wheel_arch", "带两处真实弧形轮拱的翼子板", (0, side*(y-3.5)+3.4, low),
                      profile, 6.8, paint, roll_deg=-90),
            box(name+"_skirt", "门槛侧裙", (0, side*(y-3.2), 25.7), (2*(axle-arch_radius)-5, 7.2, 11.3), paint),
            box(name+"_mirror", "外部后视镜", (front_glass-26.2, side*(y+.3), sill+17.7), (17.8, 13.2, 9.6), paint),
            box(name+"_mirror_mount", "后视镜安装座", (front_glass-27.6, side*(y-8.6), sill+14.5), (7.3, 21.2, 5.9), dark),
            box(name+"_handle", "门把手", (-14.4, side*(y-3.9), sill-8.3), (16.6, 2.5, 2.4), "#A4AAA6"),
            box(name+"_pillar", "随侧窗收分的 B 柱", (-6.5, side*(y-16.8), sill+(roof-sill)*.46),
                (7.1, 4.3, math.hypot(roof-sill-4.1, 13.6)), dark,
                roll_deg=-side*math.degrees(math.atan2(13.6, roof-sill-4.1))),
        ])
    return parts


def wall_panel(id, y, length, height, paint, door=0, holes=()):
    h = length / 2
    head = 230
    outline = ([[-h, 0], [-door/2, 0], [-door/2, head], [door/2, head], [door/2, 0],
                [h, 0], [h, height], [-h, height]] if door else rect(-h, 0, h, height))
    return extrusion(id, "实体墙板与贯通洞口", (0, y, 0), outline, 20, paint, holes=holes, roll_deg=-90)


def apartment_story(length_cm, depth_cm, height_cm, entry, roof, facade, stair_opening):
    x, y = length_cm / 2, depth_cm / 2
    hall = 111
    plaster, frame, interior, stone = facade, "#DEDCD1", "#E6E0D3", "#A4A59B"
    opening = []
    if stair_opening != "none":
        sx = (x-175) * (1 if stair_opening == "right" else -1)
        opening = [rect(sx-150, -80, sx+150, 80)]
    parts = [extrusion("slab_hall", "走廊楼板", (0, 0, -20), rect(-x, -hall, x, hall), 20, stone, holes=opening)]
    partition = 65 if entry else 0
    slabs = [("fl", -x, -y, -partition, -hall), ("fr", partition, -y, x, -hall),
             ("rl", -x, hall, 0, y), ("rr", 0, hall, x, y)]
    if entry:
        slabs.append(("ent", -65, -y, 65, -hall))
    for id, a, b, c, d in slabs:
        parts.append(box("slab_"+id, "独立楼板", ((a+c)/2, (b+d)/2, -10), (c-a, d-b, 20), stone))
    for sign, side in ((-1, "front"), (1, "rear")):
        centers = [x*f for f in (-.72, -.27, .27, .72)]
        panes = [rect(c-65, 92, c+65, 218) for c in centers]
        wall_y = -y+20 if sign < 0 else y
        parts.append(wall_panel(side+"_wall", wall_y, length_cm, height_cm, plaster,
                                130 if sign < 0 and entry else 0, panes))
        face_y = sign * (y - 10)
        for i, c in enumerate(centers):
            name = f"{side}_w{i+1}"
            parts.extend([
                box(name+"_glass", "窗框内退玻璃", (c, face_y, 155), (130, 3, 126), "#7196A1"),
                box(name+"_sill", "独立外挑窗台", (c, sign*(y+1), 91), (145, 29, 5), stone),
                box(name+"_head", "窗上框", (c, face_y, 215), (130, 8, 6), frame),
                box(name+"_base", "窗下框", (c, face_y, 95), (130, 8, 6), frame),
                box(name+"_left", "窗侧框", (c-62, face_y, 155), (6, 8, 114), frame),
                box(name+"_right", "窗侧框", (c+62, face_y, 155), (6, 8, 114), frame),
                box(name+"_mullion", "窗中梃", (c, face_y, 155), (5, 8, 114), frame),
            ])
        # A visible open passage joins the hall and every room on both sides.
        hall_y = sign * hall
        walk_through = sign < 0 and entry
        doors = [(-x/2, 62, 230), (x/2, 62, 230)]
        if walk_through:
            doors.insert(1, (0, 65, 230))
        perimeter = [[-x+20, 0]]
        for c, w, h in doors:
            perimeter.extend([[c-w, 0], [c-w, h], [c+w, h], [c+w, 0]])
        perimeter.extend([[x-20, 0], [x-20, height_cm], [-x+20, height_cm]])
        parts.append(extrusion(side+"_hall_wall", "带两扇真实房门的楼层走廊隔墙", (0, hall_y+6, 0),
                               perimeter, 12, interior, roll_deg=-90))
        if walk_through:
            for dx, jamb in ((-68, "l"), (68, "r")):
                parts.append(box("entry_jamb_"+jamb, "入口门套立边", (dx, -y, 115), (6, 24, 230), frame))
            parts.extend([
                box("entry_head", "入口门套上梁", (0, -y, 233), (142, 24, 6), frame),
                box("entry_canopy", "独立入口雨棚", (0, -y-45, 247), (194, 94, 12), stone),
            ])
        depth = y - hall - 26
        offsets = (-71, 71) if walk_through else (0,)
        for i, dx in enumerate(offsets):
            parts.append(box(side+f"_party_{i}", "公寓间分隔墙", (dx, sign*(y+hall-14)/2, height_cm/2),
                             (12, depth, height_cm), interior))
    for sign, side in ((-1, "left"), (1, "right")):
        parts.append(box(side+"_wall", "楼梯间端墙", (sign*(x-10), 0, height_cm/2), (20, depth_cm-40, height_cm), plaster))
    if roof:
        parts.append(box("roof_slab", "独立屋面楼板", (0, 0, height_cm+9), (length_cm+8, depth_cm+8, 18), stone))
        for sign, side in ((-1, "front"), (1, "rear")):
            parts.append(box("roof_"+side, "屋顶女儿墙", (0, sign*(y-5), height_cm+37), (length_cm, 10, 38), plaster))
        for sign, side in ((-1, "left"), (1, "right")):
            parts.append(box("roof_"+side, "屋顶女儿墙", (sign*(x-5), 0, height_cm+37), (10, depth_cm-20, 38), plaster))
    return parts


def room_fitout(length_cm, depth_cm, use):
    x, y = length_cm / 2, depth_cm / 2
    wood, steel, textile = "#A89069", "#656D69", "#929D91"
    parts = []

    def furniture(id, cx, cy, width, depth, height, color):
        parts.append(box(id+"_top", "桌面或工作台", (cx, cy, height-2.5), (width, depth, 5), color))
        for i, sx in enumerate((-1, 1)):
            for j, sy in enumerate((-1, 1)):
                parts.append(box(id+f"_leg{i}{j}", "独立桌脚", (cx+sx*(width/2-5), cy+sy*(depth/2-5), (height-5)/2),
                                 (5, 5, height-5), steel))

    def rack(id, cx, cy, width, depth, height):
        for i, z in enumerate((12, height*.35, height*.65, height-3)):
            parts.append(box(id+f"_shelf{i}", "可见开架层板", (cx, cy, z), (width, depth, 4), wood))
        for i, sign in enumerate((-1, 1)):
            parts.append(box(id+f"_side{i}", "货架侧框", (cx+sign*(width/2-2), cy, height/2),
                             (4, depth, height), steel))

    def seat(id, cx, cy):
        furniture(id, cx, cy, 47, 45, 45, textile)
        parts.append(box(id+"_back", "独立椅背", (cx-21, cy, 66), (5, 45, 42), textile))

    rack("rack", x-61, y-25, 100, 38, 183)
    if use == "apartment":
        bed_x, bed_y = -x+76, y-111
        parts.extend([
            box("bed_frame", "床架", (bed_x, bed_y, 21), (148, 198, 29), wood),
            box("mattress", "床垫", (bed_x, bed_y, 45), (140, 191, 20), textile),
            box("headboard", "床头板", (bed_x, y-10, 48), (148, 12, 96), wood),
            box("pillow", "枕垫", (bed_x, y-31, 59), (83, 34, 8), "#D7D1C0"),
        ])
        furniture("table", x-56, -y+47, 86, 62, 76, wood)
    elif use == "office":
        furniture("desk", -x+74, y-79, 136, 70, 76, wood)
        seat("chair", -x+75, y-140)
        parts.extend([
            box("drawers", "办公桌下带抽屉的独立柜", (-x+109, y-79, 33), (37, 49, 66), steel),
            box("screen", "桌面显示器", (-x+60, y-62, 105), (49, 5, 29), steel),
            box("screen_stand", "显示器底座", (-x+60, y-62, 84), (9, 15, 16), steel),
        ])
    elif use == "reception":
        parts.extend([
            box("counter", "大厅接待台下柜", (0, y-109, 50), (225, 58, 100), wood),
            box("counter_top", "接待台面", (0, y-109, 103), (238, 66, 6), "#C5B9A5"),
            box("screen_frame", "窗口挡板上框", (0, y-123, 187), (226, 10, 7), steel),
            box("transaction_tray", "取件窗口下方托盘", (0, y-139, 107), (55, 27, 2), steel),
        ])
        for i, sign in enumerate((-1, 1)):
            parts.extend([
                box(f"counter_glass{i}", "接待台两侧窗板，中央留空", (sign*73, y-123, 145), (80, 5, 80), "#77969A"),
                box(f"counter_post{i}", "服务窗口立框", (sign*30, y-123, 145), (6, 9, 80), steel),
            ])
        seat("wait_a", -x+37, -y+40)
        seat("wait_b", -x+37, -y+92)
    elif use == "holding":
        # The barred partition terminates at a true opening, with the gate leaf swung inward.
        cy = y-110
        for i, offset in enumerate(range(23, 182, 18)):
            parts.append(box(f"bar{i}", "隔断竖栏杆", (-x+offset, cy, 112), (4, 4, 224), steel))
        for i, z in enumerate((12, 214)):
            parts.append(box(f"bar_rail{i}", "栏杆横梁", (-x+106, cy, z), (177, 6, 7), steel))
        for i, offset in enumerate((19, 195)):
            parts.append(box(f"bar_post{i}", "实体栏杆端柱", (-x+offset, cy, 112), (7, 7, 224), steel))
        for i, offset in enumerate((8, 24, 40, 56, 72, 88)):
            parts.append(box(f"open_gate_bar{i}", "开启状态的栏门格栅", (-x+195, cy+offset, 106), (4, 4, 212), steel))
        parts.extend([
            box("gate_top", "开启栏门上框", (-x+195, cy+49, 213), (6, 104, 7), steel),
            box("gate_bottom", "开启栏门下框", (-x+195, cy+49, 7), (6, 104, 7), steel),
            box("cell_bench", "拘留区独立壁凳板", (-x+86, y-30, 48), (133, 40, 8), wood),
            box("cell_bench_base", "壁凳承托", (-x+86, y-30, 22), (106, 23, 44), steel),
        ])
    elif use == "showroom":
        furniture("sales_table", -x+66, y-57, 110, 75, 76, wood)
        seat("sales_seat", -x+70, y-128)
        parts.extend([
            box("stand_column", "车型铭牌座柱", (x-49, -y+41, 47), (12, 12, 84), steel),
            box("stand_plate", "独立倾斜车型展示板", (x-49, -y+41, 93), (45, 37, 5), "#D3C9AE", pitch_deg=-24),
            box("stand_base", "铭牌座脚", (x-49, -y+41, 4), (36, 36, 8), steel),
        ])
    else:
        furniture("bench", -x+79, y-53, 146, 81, 93, steel)
        parts.extend([
            box("vise_base", "台钳底座", (-x+54, y-67, 97), (27, 24, 8), steel),
            box("vise_jaw_a", "台钳固定钳口", (-x+60, y-67, 108), (9, 22, 14), wood),
            box("vise_jaw_b", "台钳活动钳口", (-x+48, y-67, 108), (9, 22, 14), wood),
            box("stock_low", "待加工板材，下层", (x-72, -y+62, 4), (117, 86, 8), "#A2ABAA"),
            box("stock_high", "待加工板材，上层", (x-84, -y+69, 10), (103, 70, 4), "#BCC0B6"),
        ])
    return parts


def street_segment(length_cm, carriageway_cm, sidewalk_cm, tram_tracks):
    x, y = length_cm/2, carriageway_cm/2
    paving, asphalt, curb = "#BBB8A9", "#686F6D", "#D1CEC0"
    gauge = 71.75
    if tram_tracks:
        parts = [box("road_base", "轨道与行车道路床", (0, 0, -12), (length_cm, carriageway_cm, 12), asphalt)]
        for id, a, b in (("south_asphalt", -y, -gauge-5), ("asphalt", -gauge+10, gauge-10),
                         ("north_asphalt", gauge+5, y)):
            parts.append(box(id, "留出贯通轨槽的车道路面", (0, (a+b)/2, -3), (length_cm, b-a, 6), asphalt))
    else:
        parts = [box("asphalt", "连续机动车道面层", (0, 0, -9), (length_cm, carriageway_cm, 18), asphalt)]
    for sign, side in ((-1, "south"), (1, "north")):
        parts.extend([
            box(side+"_walk", "独立人行道及基层", (0, sign*(y+12+sidewalk_cm/2), 1.5),
                (length_cm, sidewalk_cm, 27), paving),
            extrusion(side+"_curb", "带倒角的独立路缘石", (-x, 0, 0),
                      [[sign*p+y*sign, z] for p, z in ((0,-11), (12,-11), (12,15), (3,15), (0,12))],
                      length_cm, curb, roll_deg=-90, yaw_deg=90),
            box(side+"_edge_line", "道路边界线", (0, sign*(y-16), -.2), (length_cm, 9, 1), "#E4DFBE"),
        ])
    marks = (-150, 150) if tram_tracks else (0,)
    for lane, offset in enumerate(marks):
        count = max(1, int(length_cm / 565))
        for i in range(count):
            p = (i+.5)*length_cm/count - x
            parts.append(box(f"dash{lane}_{i}", "车道中断标线", (p, offset, -.2),
                             (160, 10, 1), "#E4DFBE"))
    if tram_tracks:
        for i, sign in enumerate((-1, 1)):
            parts.append(box(f"rail{i}_bed", "下沉轨槽底部", (0, sign*(gauge-2.5), -5.5),
                             (length_cm, 15, 1), "#373D3D"))
            parts.append(box(f"rail{i}_head", "与路面齐平的独立轨头", (0, sign*gauge, -3),
                             (length_cm, 5, 6), "#B3BBB5"))
    return parts


def park_furnishings(radius_cm):
    basin, trim, water = "#A9AAA0", "#C1C1B5", "#729D9E"
    r = radius_cm
    parts = [
        extrusion("basin_floor", "喷泉池底", (0, 0, 0), circle(r, 24), 18, basin),
        extrusion("basin_wall", "中空喷泉池壁", (0, 0, 18), circle(r, 24), 34, basin, holes=[circle(r-18, 24)]),
        extrusion("basin_coping", "池沿压顶", (0, 0, 52), circle(r+3, 24), 7, trim, holes=[circle(r-21, 24)]),
        extrusion("water", "下沉水面", (0, 0, 35), circle(r-18, 24), 1, water),
        loft("nozzle", "中央喷嘴及立柱", (0, 0, 18), [(0, circle(22, 12)), (52, circle(11, 12)),
                                                        (72, circle(7, 12))], trim),
    ]
    for sign, side in ((-1, "left"), (1, "right")):
        x = sign*(r+205)
        for i, offset in enumerate((-27, 27)):
            parts.append(box(f"{side}_support{i}", "条椅支座", (x, offset, 21), (49, 15, 42), basin))
        for i, offset in enumerate((-14, 0, 14)):
            parts.append(box(f"{side}_seat{i}", "长椅座板", (x+offset, 0, 46), (13, 144, 8), "#9E8158"))
        parts.append(box(side+"_back", "长椅靠背", (x+sign*21, 0, 72), (8, 144, 25), "#9E8158"))
        position = (x, r+100, 0)
        parts.extend([
            extrusion(side+"_planter", "中空树池侧壁", position, rect(-60, -60, 60, 60), 38, basin,
                      holes=[rect(-51, -51, 51, 51)]),
            box(side+"_soil", "下沉种植土", (x, r+100, 18), (102, 102, 20), "#737C5D"),
            loft(side+"_trunk", "独立树干", (x, r+100, 28), [(0, circle(11, 8)), (218, circle(6, 8))], "#7F7050"),
            loft(side+"_crown", "有层次的树冠体积", (x, r+100, 28), [(151, circle(44, 9)), (190, circle(111, 9)),
                 (261, circle(128, 9)), (331, circle(91, 9)), (362, circle(32, 9))], "#839261"),
        ])
        bloom_x, bloom_y = sign*111, -r-136
        parts.extend([
            extrusion(side+"_flowerbed", "花坛挡边", (bloom_x, bloom_y, 0), rect(-95, -44, 95, 44),
                      31, trim, holes=[rect(-86, -35, 86, 35)]),
            box(side+"_flower_soil", "下沉花坛种植层", (bloom_x, bloom_y, 13), (172, 70, 18), "#716C52"),
        ])
        for i, dx in enumerate((-64, -32, 0, 32, 64)):
            parts.append(loft(side+f"_flowers{i}", "低矮花丛", (bloom_x+dx, bloom_y, 22),
                              [(0, circle(9, 7)), (8, circle(14, 7)), (18, circle(10, 7))],
                              ("#B89475", "#A4776A")[i % 2]))
    return parts


def street_tram(length_cm, width_cm, paint):
    x, y = length_cm/2, width_cm/2
    steel, dark, glass, door = "#8E9893", "#303939", "#50727F", "#B6C5B9"
    body = chamfer_rect(-x, x, y, 34)
    parts = [
        extrusion("underframe", "收进车体的底架", (0, 0, 78), chamfer_rect(-x+19, x-19, y-13, 28), 21, dark),
        extrusion("lower_body", "带切角的电车下围", (0, 0, 99), body, 79, paint),
        loft("roof", "收圆电车顶与顶沿", (0, 0, 0), [(304, body), (323, chamfer_rect(-x+14, x-14, y-13, 29)),
             (335, chamfer_rect(-x+20, x-20, y-28, 24))], paint),
    ]
    for sign, end in ((-1, "rear"), (1, "front")):
        parts.extend([
            box(end+"_cab_glass", "司机室端部风挡", (sign*(x-6), 0, 242), (7, width_cm-76, 118), glass),
            box(end+"_post", "端部风挡中柱", (sign*(x-2), 0, 242), (5, 6, 118), paint),
            box(end+"_coupler", "独立连挂器", (sign*(x+10), 0, 70), (33, 40, 23), dark),
            box(end+"_bogie", "转向架构架", (sign*x*.64, 0, 65), (224, 159, 38), dark),
        ])
        for i, a in enumerate((-78, 78)):
            wheel_x = sign*x*.64+a
            parts.append(box(end+f"_axle{i}", "转向架轮轴", (wheel_x, 0, 31), (9, 144, 9), steel))
            for side, label in ((-1, "r"), (1, "l")):
                parts.append(loft(end+f"_wheel{i}"+label, "带轮缘的钢制电车轮", (wheel_x, side*63, 31),
                                  [(0, circle(34, 20)), (3, circle(34, 20)), (5, circle(31, 20)),
                                   (17.5, circle(31, 20))], steel, roll_deg=90*side))
        for side, name in ((-1, "r"), (1, "l")):
            parts.append(box(end+"_lamp_"+name, "电车端部灯", (sign*(x+1), side*(y-64), 133), (6, 27, 24),
                             "#EADFB3" if sign > 0 else "#A95241"))
    bays = 9
    step = (length_cm-70)/bays
    for sign, side in ((-1, "r"), (1, "l")):
        for i in range(bays):
            cx = -x+35+(i+.5)*step
            is_door = i in (1, 4, 7) and sign == -1
            parts.extend([
                box(f"{side}_post{i}", "侧窗立柱", (cx-step/2+3.5, sign*(y-3), 241), (7, 9, 126), paint),
                box(f"{side}_glass{i}", "侧面分格玻璃", (cx+3.5, sign*(y-4), 246), (step-7, 4, 89), glass),
                box(f"{side}_kick{i}", "门下板" if is_door else "窗下侧板", (cx+3.5, sign*(y-2), 190),
                    (step-7, 8, 24), door if is_door else paint),
            ])
            if is_door:
                parts.extend([
                    box(f"door_joint{i}", "双扇车门中缝", (cx, -y-2, 200), (5, 6, 186), dark),
                    box(f"door_step{i}", "上车踏板", (cx, -y-12, 96), (step-13, 26, 12), steel),
                ])
        parts.append(box(side+"_upper_trim", "侧窗上部连续横梁", (0, sign*(y-5), 299), (length_cm-65, 12, 16), paint))
    parts.extend([
        box("pantograph_base", "受电弓底座", (0, 0, 343), (110, 82, 16), dark),
        box("pantograph_cross", "受电弓接触横梁", (0, 0, 477), (12, 156, 10), dark),
    ])
    for side, name in ((-1, "r"), (1, "l")):
        for i, (cx, height, pitch) in enumerate(((30, 381, 56), (30, 445, -56), (-30, 381, -56), (-30, 445, 56))):
            parts.append(box(f"pantograph_{name}{i}", "受电弓交接连杆", (cx, side*28, height),
                             (97, 8, 8), steel, pitch_deg=pitch))
    return parts


# Each field is a default and a range (cm), enumerated values, or a scalar type.
KITS = {
    "road_car": (road_car, "structure", "道路车辆", {
        "length_cm": (445, (390, 535)), "width_cm": (178, (160, 220)),
        "body_style": ("sedan", ("sedan", "wagon", "utility")), "paint": ("#B7B8A0", str)}),
    "street_tram": (street_tram, "landmark", "单节有轨电车", {
        "length_cm": (1550, (1300, 2250)), "width_cm": (248, (223, 270)), "paint": ("#A45F48", str)}),
    "apartment_story": (apartment_story, "structure", "公寓楼层", {
        "length_cm": (1260, (1040, 2000)), "depth_cm": (1000, (830, 1250)), "height_cm": (286, (260, 340)),
        "entry": (True, bool), "roof": (False, bool), "facade": ("#BFB29A", str),
        "stair_opening": ("none", ("none", "left", "right"))}),
    "room_fitout": (room_fitout, "furniture", "室内陈设", {
        "length_cm": (440, (430, 900)), "depth_cm": (320, (270, 800)),
        "use": ("apartment", ("apartment", "office", "reception", "holding", "showroom", "workshop"))}),
    "street_segment": (street_segment, "floor", "直线街道断面", {
        "length_cm": (2500, (450, 6000)), "carriageway_cm": (700, (550, 1700)),
        "sidewalk_cm": (195, (135, 480)), "tram_tracks": (False, bool)}),
    "park_furnishings": (park_furnishings, "furniture", "喷泉、条椅和树池", {"radius_cm": (157, (95, 300))}),
}


def catalogue(kinds=None):
    result = {}
    for kind in KITS if kinds is None else kinds:
        _, _, label, params = KITS[kind]
        result[kind] = {"label": label, "params": {
            key: {"default": default, **({"type": "boolean"} if rule is bool else
                                        {"type": "#RRGGBB"} if rule is str else
                                        {"range_cm": rule} if isinstance(default, int) else {"choices": rule})}
            for key, (default, rule) in params.items()}}
    return result


def validate_detail_spec(spec, require_region):
    if not fields(spec, {"id", "kind", "location_cm"} | ({"region"} if require_region else set()),
                  {"label", "yaw_deg", "params"} | ({"room_regions"} if require_region else set())):
        raise BlockoutError("INVALID_DETAIL", "Specify id, kind and location_cm, plus region for Paper Layout.")
    id, kind = spec["id"], spec["kind"]
    if not isinstance(id, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,23}", id):
        raise BlockoutError("INVALID_DETAIL", "Use a lowercase ASCII kit ID of up to 24 characters.")
    if not isinstance(kind, str) or kind not in KITS:
        raise BlockoutError("INVALID_DETAIL", "Unknown detail kit. See alct detail list.", id)
    build, role, default_label, rules = KITS[kind]
    label = spec.get("label", default_label)
    if (not vector(spec["location_cm"], 3, -90000, 90000) or not bounded(spec.get("yaw_deg", 0), -360, 360)
            or not isinstance(label, str) or not 0 < len(label.strip()) <= 120):
        raise BlockoutError("INVALID_DETAIL", "Invalid kit location, yaw or label.", id)
    given = spec.get("params", {})
    if not isinstance(given, dict) or given.keys() - rules.keys():
        raise BlockoutError("INVALID_DETAIL", "Unknown detail kit parameter. See alct detail list.", id)
    params = {}
    for name, (default, rule) in rules.items():
        value = given.get(name, default)
        if rule is bool:
            valid = isinstance(value, bool)
        elif rule is str:
            valid = isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value)
        elif isinstance(default, int):
            valid = bounded(value, *rule)
        else:
            valid = value in rule
        if not valid:
            raise BlockoutError("INVALID_DETAIL", f"Invalid {name} for {kind}. See alct detail list.", id)
        params[name] = value
    return build, role, label, params


def structure(spec, *, paper=True):
    build, role, label, params = validate_detail_spec(spec, paper)
    result = {"id": spec["id"], "label": label, "role": role, "intent": KITS[spec["kind"]][2],
              "location_cm": spec["location_cm"], "yaw_deg": spec.get("yaw_deg", 0), "components": build(**params)}
    if paper:
        result["region"] = spec["region"]
    return result


def paper_structures(spec):
    group = structure(spec)
    id = group["id"]
    kind = spec["kind"]
    regions = spec.get("room_regions", {})
    if kind != "apartment_story":
        if "room_regions" in spec:
            raise BlockoutError("INVALID_DETAIL", "Only apartment_story can assign named floor regions.", id)
        return [group]
    if len(id) > 19 or not isinstance(regions, dict):
        raise BlockoutError("INVALID_DETAIL", "Use an apartment kit ID up to 19 characters and a room_regions object.", id)
    parts = group.pop("components")
    floors = {p["id"].removeprefix("slab_"): p for p in parts if p["id"].startswith("slab_")}
    roof = [p for p in parts if p["id"].startswith("roof_")]
    walls = [p for p in parts if not p["id"].startswith(("slab_", "roof_"))]
    if regions.keys() - floors.keys():
        raise BlockoutError("INVALID_DETAIL", "room_regions refers to an unavailable floor.", id)
    output = [{**group, "role": "wall", "components": walls}]
    output.extend({**group, "id": id+"_"+key, "region": regions.get(key, group["region"]), "role": "floor",
                   "label": part["label"], "components": [part]} for key, part in floors.items())
    if roof:
        output.append({**group, "id": id+"_roof", "role": "roof", "components": roof})
    return output


def expand_detail_kits(layout, specs):
    if not isinstance(specs, list):
        raise BlockoutError("INVALID_DETAIL", "detail_kits 必须是布置记录数组。")
    authored = layout.get("structures", [])
    if not isinstance(authored, list):
        raise BlockoutError("INVALID_DETAIL", "structures 必须是结构数组。")
    return {**layout, "structures": [*authored, *(row for spec in specs for row in paper_structures(spec))]}


def operation_batch(specs, revision, request_id):
    """Produce geometry.execute operations without touching a project or map."""
    from .geometry import validate_request

    if not isinstance(specs, list) or not specs:
        raise BlockoutError("INVALID_DETAIL", "Supply a nonempty array of detail kit specifications.")
    definitions, objects = {}, []
    ids = set()

    def create(id, shape, pose):
        name = "d_" + digest([request_id, shape])[:24]
        definitions[name] = {"op": "shape.define", "id": name, "shape": shape}
        objects.append({"op": "object.create", "id": id, "definition": name, **pose})

    for spec in specs:
        group = structure(spec, paper=False)
        id = group["id"]
        if id in ids:
            raise BlockoutError("INVALID_DETAIL", "Detail kit ID is repeated.", id)
        ids.add(id)
        anchor = "kit_" + id
        create(anchor, {"kind": "anchor"}, {k: group[k] for k in ("location_cm", "yaw_deg")})
        for row in group["components"]:
            # Names remain readable in geometry.query, with a suffix for truncated pairs.
            part_id = row["id"]
            name = f"d_{id[:13]}_{part_id[:18]}_{digest([id, part_id])[:6]}"
            create(name, row["shape"], {"parent": anchor, **{k: row[k] for k in row if k not in {"id", "shape", "label"}}})
    result = {"schema_version": "2.0", "request_id": request_id, "expected_revision": revision,
              "ops": [*definitions.values(), *objects]}
    validate_request(result)
    return result
