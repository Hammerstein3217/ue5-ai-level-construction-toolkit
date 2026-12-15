"""Review structural legibility separately from traversability and game metrics."""
from collections import Counter
from copy import deepcopy

from alct.blockout import BlockoutError, fields
from .model import require, rows

LEVELS = {
    "study": "体块推敲。保留通行、尺度、主要轮廓与可独立修改的部件。允许概括小型结构。",
    "structured": "结构细化。按玩家沿路线接近时的远中近视距分配精度。远处靠轮廓和高差辨认场所，"
                  "中景说明重量由谁承接、开口如何收边、材料或功能在哪里交接，近处让操作面和手能接触的部件有真实进深。",
    "hero": "近景精制。先满足结构细化，再重点设计玩家会停留或交互的位置。用剖面、面板内退、支座、"
            "转折、真实间隙或分缝表现装配关系。选一处能从使用历史或场地约束推导的独特构造。"
            "保留视线、通行净空和操作距离，控制远景开销。"
}
FOCUS = {"landmark", "furniture", "structure"}


def guidance(level):
    if not isinstance(level, str) or level not in LEVELS:
        raise BlockoutError("INVALID_DETAIL_LEVEL", "请选择体块推敲、结构细化或近景精制。")
    return LEVELS[level]


def eligible(row):
    return (row["role"] in FOCUS
            and all(c["shape"]["kind"] not in {"anchor", "asset"} for c in row["components"]))


def report(layout):
    """Hints for reviewers. A simple bench or monolith may be correct by design."""
    result = []
    for row in layout["structures"]:
        if not eligible(row):
            continue
        parts = row["components"]
        kinds = Counter(c["shape"]["kind"] for c in parts)
        groups = {c["part"] for c in parts if c.get("part")}
        notes = []
        if len(parts) == 1 and "box" in kinds:
            notes.append("只有一个方盒。核对轮廓、支撑与操作位置是否真的可由单体表达。")
        elif len(parts) > 1 and len(kinds) == 1 and "box" in kinds:
            notes.append("全部由方盒组成。沿玩家视线检查退台、穿透开口和连接方式，保留有意的直角构造。")
        if len(parts) > 1 and not all(c.get("part") for c in parts):
            notes.append("存在未归组构件。按可独立移动或替换的装配部位标记 part。")
        if len({c["label"] for c in parts}) < len(parts):
            notes.append("有重名构件。用朝向或所接部位区分需要单独编辑的对象。")
        result.append({"id": row["id"], "role": row["role"], "parts": sorted(groups),
                       "instance": bool(row.get("library_id")),
                       "shapes": dict(kinds), "notes": notes})
    return result


def focus_ids(review):
    priority = {"landmark": 0, "furniture": 1, "structure": 2}
    ranked = sorted((r for r in review["detail"] if not r["instance"]),
                    key=lambda r: (priority[r["role"]], -len(r["notes"])))
    return [r["id"] for r in ranked[:6]]


def refine(layout, proposal, allowed):
    """Apply only named component lists. Never accept a new level, route or host transform."""
    require(fields(proposal, {"refinements"}), "近景修改只能提供 refinements。")
    changes = rows(proposal["refinements"])
    result = deepcopy(layout)
    hosts = rows(result["structures"])
    for key, change in changes.items():
        require(key in allowed and key in hosts and eligible(hosts[key]), "请只细化指定的结构。", key)
        require(fields(change, {"id", "components"}, {"category","single_actor","pivots_cm"}),
                "近景仅可修改构件、分类和组装参数。", key)
        before = rows(hosts[key]["components"])
        after = rows(change["components"])
        require(before.keys() <= after.keys(), "必须保留原构件 ID，以维持引用。", key)
        require(all(c.get("part") and isinstance(c.get("shape"), dict)
                    and c["shape"].get("kind") not in {"asset", "anchor"} for c in after.values()),
                "近景组件需要明确部位和可编辑几何。", key)
        require(any(k not in before or any(c.get(f) != before[k].get(f)
                    for f in ("shape", "location_cm", "roll_deg", "pitch_deg", "yaw_deg"))
                    for k, c in after.items()), "近景修改缺少可见构造变化。", key)
        hosts[key].update(deepcopy(change))
        if (hosts[key]["role"]=="furniture" or hosts[key].get("pivots_cm")
                or any(c.get("pbr") for c in after.values())):
            hosts[key]["single_actor"]=True
    return result
