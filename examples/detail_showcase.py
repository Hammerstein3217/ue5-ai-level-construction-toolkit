"""An original transit weather station. Run python -m examples.detail_showcase."""
import argparse
import json
import math
from pathlib import Path

from alct_layout.review import check

IVORY, DARK, RUST = "#EDDEC5", "#28474D", "#CB5335"
SLATE, GLASS, BRASS = "#577479", "#163A46", "#F1AB55"


def host(key, label, region, role, category, origin, intent):
    return dict(id=key, label=label, region=region, role=role, category=category,
                location_cm=origin, intent=intent, components=[])


def piece(row, key, group, label, xyz, shape, color, roll=0):
    if isinstance(shape, list):
        shape = dict(kind="box", size_cm=shape)
    row["components"].append(dict(id=key, part=group, label=label, location_cm=xyz, shape=shape,
                                  color_hex=color, **({"roll_deg": roll} if roll else {})))


def lathe(*points):
    return dict(kind="revolve", profile_cm=[list(p) for p in points])


def frame(width, height, scale):
    section = [[0,0],[10,0],[10,3],[7,3],[7,7],[5,9],[0,9]]
    return dict(kind="section_frame", size_cm=[width,height],
                profile_cm=[[a*scale,b*scale] for a,b in section])


def clipped(width, depth, cut, height):
    x,y = width/2,depth/2
    return dict(kind="extrusion", height_cm=height, outline_cm=[
        [-x+cut,-y],[x-cut,-y],[x,-y+cut],[x,y-cut],
        [x-cut,y],[-x+cut,y],[-x,y-cut],[-x,-y+cut]])


def instrument(detailed):
    row = host("meter", "潮位记录仪", "deck", "landmark", "观测设备", [95,-5,0],
               "表盘在站立视线上，记录纸从防雨罩下方抽出。宽脚座与柜身之间收窄，给人留出脚尖位置。")
    def add(*args):
        piece(row, *args)
    if not detailed:
        add("pedestal","支承","脚座",[0,0,8],[76,60,16],DARK)
        add("body","外壳","机柜",[0,0,97],[70,54,162],IVORY)
        add("face","读数","读数区",[0,-28,133],[56,2,67],GLASS)
        return row
    add("pedestal","支承","压铸底盘",[0,0,0],clipped(80,66,9,8),DARK)
    add("neck","支承","收腰立座",[0,0,8],lathe((0,0),(28,0),(28,4),(20,10),(20,32),(27,38),(27,42),(0,42)),SLATE)
    add("collar","支承","防水圈",[0,0,21],lathe((20,0),(22,0),(22,4),(20,4)),BRASS)
    add("body","外壳","切角柜身",[0,0,50],clipped(82,60,9,127),IVORY)
    add("cap","外壳","滴水檐",[0,-3,177],clipped(90,70,8,6),RUST)
    add("back","读数","凹入衬板",[0,-31,135],[62,2,71],GLASS)
    add("surround","读数","压边框",[0,-30,135],frame(70,79,.55),SLATE,-90)
    add("bezel","读数","表盘锁圈",[0,-32,139],
        lathe((23,0),(29,0),(29,3),(27,6),(25,6),(23,4)),BRASS,-90)
    add("face","读数","刻度底盘",[0,-32,139],lathe((0,0),(23,0),(23,1),(0,1)),IVORY,-90)
    for i in range(13):
        angle = math.radians(120-i*20)
        add(f"tick_{i:02}","读数",f"刻度 {i+1:02}",[19*math.sin(angle),-33.5,139+19*math.cos(angle)],
            [1.4,1,4 if i%3 == 0 else 2],RUST if i>=10 else DARK)
        row["components"][-1]["pitch_deg"] = -math.degrees(angle)
    add("hand","指示机构","指针",[4,-34.5,145.928],[1.6,1,21],RUST)
    row["components"][-1]["pitch_deg"] = -30
    add("pin","指示机构","轴帽",[0,-35,139],lathe((0,0),(3,0),(3,2),(2,3),(0,3)),DARK,-90)
    add("slot","记录纸盒","纸槽阴影",[0,-31,76],[58,2,26],DARK)
    add("door","记录纸盒","检修盖",[0,-33,73],[52,2,16],SLATE)
    add("handle","记录纸盒","拉手",[0,-36,76],[22,4,3],BRASS)
    add("lip","记录纸盒","上挡雨板",[0,-36,88],[60,8,3],RUST)
    for side in (-1,1):
        prefix, name = ("l","左") if side<0 else ("r","右")
        for i in range(7):
            add(f"{prefix}_fin_{i}", name+"散热口",f"百叶 {i+1}", [side*42,0,80+i*7],[2,30,3],SLATE)
    return row


def shelter(detailed):
    row = host("gallery","值守廊","walk","structure","站房",[-125,140,0],
               "西段靠密排遮阳片挡低角度日晒，东段开出连续观察窗。向前伸出的雨棚把等待区和过路区分开。")
    def add(*args):
        piece(row,*args)
    if not detailed:
        add("wall","外围护","值守间",[0,0,150],[770,140,300],IVORY)
        add("roof","顶盖","雨棚",[0,-63,313],[816,282,26],RUST)
        add("window","观察窗","窗口",[0,-71,170],[674,2,152],GLASS)
        return row
    add("foot","基础","防潮台",[0,0,0],clipped(782,146,16,26),DARK)
    add("sill","外围护","窗下墙",[0,0,57],[770,140,62],IVORY)
    add("wall","外围护","后墙",[0,62,194],[770,16,212],IVORY)
    add("beam","外围护","过梁",[0,-8,272],[770,124,56],IVORY)
    add("rail","观察窗","排水窗台",[0,-71,88],[772,25,4],RUST)
    for i,x in enumerate([-367,-184,0,184,367]):
        add(f"post_{i}","承重构架",f"窗间柱 {i+1}",[x,-8,167],[36,124,154],IVORY)
        add(f"shoe_{i}","承重构架",f"柱脚 {i+1}",[x,-83,13],[45,21,26],SLATE)
        add(f"blade_{i}","承重构架",f"肋柱 {i+1}",[x,-83,139],[24,18,226],SLATE)
        add(f"knee_{i}","承重构架",f"悬挑斜托 {i+1}",[x+12,-74,252],
            dict(kind="extrusion",outline_cm=[[0,0],[48,0],[48,-108],[36,-108],[0,-18]],height_cm=24),SLATE)
        row["components"][-1].update(pitch_deg=90, yaw_deg=0)
    for i,x in enumerate([-275.5,-92,92,275.5]):
        group=f"观察窗 {i+1}"
        w=147 if i in (0,3) else 148
        add(f"pane_{i}",group,"内层窗面",[x,-49,167],[w,6,154],GLASS)
        add(f"trim_{i}",group,"阶梯式窗套",[x,-52,167],frame(w,154,1.4),SLATE,-90)
        add(f"cross_{i}",group,"横档",[x,-55,202],[w-28,6,5],IVORY)
        add(f"mid_{i}",group,"竖梃",[x,-55,140],[5,6,99],IVORY)
        if i<2:
            for j in range(7):
                add(f"shade_{i}_{j}","西侧遮阳",f"{i+1} 号窗遮阳板 {j+1}",[x-60+20*j,-76,166],
                    [5,29,152],BRASS)
                row["components"][-1]["yaw_deg"]=22
    add("roof","顶盖","切角挑檐",[0,-63,300],clipped(816,282,43,18),DARK)
    add("rim","顶盖","金属包边",[0,-63,318],clipped(822,288,44,8),RUST)
    add("raised","顶盖","内退屋面",[0,-10,326],clipped(748,144,24,12),IVORY)
    return row


def tower(detailed):
    row = host("tower","风向标塔","deck","landmark","气象设施",[370,86,0],
               "由粗到细的塔身把视线引向悬臂风标。暗色检修带与明亮的标顶从雨棚上方露出。")
    def add(*args):
        piece(row,*args)
    if not detailed:
        add("shaft","塔身","立柱",[0,0,196],[174,174,392],IVORY)
        add("top","标顶","标顶",[0,0,422],[182,182,60],RUST)
        return row
    add("shaft","塔身","收分筒壁",[0,0,0],lathe((0,0),(98,0),(98,18),(88,30),(88,68),(60,338),(60,356),(0,356)),IVORY)
    add("ring","塔身","防潮包脚",[0,0,32],lathe((88,0),(91,0),(91,26),(88,26)),SLATE)
    add("gasket","检修层","托架",[0,0,356],lathe((0,0),(61,0),(92,24),(92,34),(0,34)),DARK)
    add("deck","检修层","外沿",[0,0,390],lathe((0,0),(98,0),(98,7),(0,7)),BRASS)
    add("glass","观察层","环窗",[0,0,397],lathe((0,0),(70,0),(70,54),(0,54)),GLASS)
    for i in range(12):
        phi=math.tau*i/12
        add(f"bar_{i}","观察层",f"窗梃 {i+1}",[72*math.sin(phi),72*math.cos(phi),424],[6,6,54],IVORY)
    add("top","标顶","锥形顶",[0,0,451],lathe((0,0),(83,0),(83,8),(26,34),(0,34)),RUST)
    add("spindle","风向标","支轴",[0,0,485],lathe((0,0),(13,0),(13,8),(5,17),(5,87),(0,87)),DARK)
    add("vane","风向标","风标横梁",[0,0,550],[160,11,5],BRASS)
    add("fin","风向标","尾翼",[0,4,550],
        dict(kind="extrusion",outline_cm=[[-80,-19],[-25,-3],[-25,3],[-80,19]],height_cm=8),RUST,-90)
    return row


def sample(detailed=True):
    metrics = json.loads(Path(__file__).with_name("paper_layout.json").read_text(encoding="utf-8"))["metrics"]
    regions, hosts = [], []
    for key,label,x in (("walk","西侧步道",-300), ("deck","观测平台",300)):
        regions.append(dict(id=key, label=label, type="entry" if x<0 else "outdoor",
                            bounds_cm=[x-300,-320,x+300,220], floor_z_cm=0,
                            function="沿雨棚行走，经过观察窗，到达记录仪。"))
        deck = host(key,label,key,"floor","铺装",[x,-50,0],"提供连续的同高步行面。")
        piece(deck,"slab","承台","平台板",[0,0,-14],[600,540,28],"#98ACAD")
        if detailed:
            piece(deck,"lip","边缘","包边",[0,-271,-14],[600,2,24],DARK)
            piece(deck,"line","导向","边界标线",[0,-246,.5],[600,6,1],BRASS)
        hosts.append(deck)
    checks = [
        dict(id="foot",kind="contact",subject="meter/pedestal",support="deck/slab",points_cm=[[75,-15],[95,5],[115,-15]]),
        dict(id="walk",kind="level",subject="walk/slab",elevation_cm=0,points_cm=[[-500,-155],[-260,-155],[-50,-155]])]
    if detailed:
        checks.extend([
            dict(id="readout",kind="clearance",subject="meter/bezel",points_cm=[[85,-40,139],[95,-40,139],[105,-40,139]]),
            dict(id="window",kind="clearance",subject="gallery/trim_2",points_cm=[[-70,80,151],[-40,80,157],[-15,80,173]]),
            dict(id="tower",kind="contact",subject="tower/shaft",support="deck/slab",points_cm=[[350,76],[370,96],[390,76]])])
    return dict(schema_version="1.0",id="tide_station" if detailed else "tide_study",
                title="潮汐观测站",intent="沿连廊先看见塔标，再从窗边靠近潮位记录仪。",
                source="原创构造对照样例，角色尺度沿用仓库水闸检修站示例。",metrics=metrics,regions=regions,
                connections=[dict(id="path",**{"from":"walk","to":"deck"},kind="open",width_cm=180,height_cm=240,
                                  points_cm=[[-500,-155,0],[95,-155,0],[490,-155,0]])],
                routes=[dict(id="main",label="观测线",intent="从西端步道到读数点，再向东离开。",
                             connections=["path"],dwell_seconds=8)],
                structures=hosts+[shelter(detailed),instrument(detailed),tower(detailed)],quality_checks=checks)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output",type=Path,default=Path("tide-station.json"))
    parser.add_argument("--study",action="store_true")
    args = parser.parse_args()
    layout = sample(not args.study)
    review = check(layout)
    if not review["passed"]:
        raise SystemExit(review["issues"])
    args.output.write_text(json.dumps(layout,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    print(f"{len(review['parts'])} components, {len(review['quality']['checks'])} checks. {args.output}")
