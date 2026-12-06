"""Versioned paper-design guidance and validation of AI review evidence."""

from pathlib import Path

from alct.blockout import fields


HANDBOOK = Path(__file__).resolve().parents[1] / "docs" / "paper-design-rules.md"
DESIGN_CHECKS = ("brief", "flow", "massing", "wayfinding", "pacing", "validation")
AUDIT_FIELDS = {
    "criterion": {"type": "string", "enum": list(DESIGN_CHECKS)},
    "status": {"type": "string", "enum": ["pass", "revise"]},
    "refs": {"type": "array", "items": {"type": "string"}},
    "evidence": {"type": "string"},
    "fix": {"type": "string"},
}
AUDIT_SCHEMA = {
    "type": "object", "required": ["checks", "playtest"], "additionalProperties": False,
    "properties": {
        "checks": {"type": "array", "items": {"type": "object", "properties": AUDIT_FIELDS,
                   "required": list(AUDIT_FIELDS), "additionalProperties": False}},
        "playtest": {"type": "array", "items": {"type": "string"}},
    },
}
CLEARANCE_USES = {"single_door", "double_door", "corridor", "stairs", "ramp"}
AGLS = {
    "source": "AGLS 关卡 Layout 标准尺寸 §§2, 5",
    "clearance": {
        "single_door": {"minimum": [100, 210], "recommended": [[120, 140], [230, 240]]},
        "double_door": {"minimum": [180, 210], "recommended": [[200, 240], [230, 240]]},
        "corridor": {"minimum": [180, 240], "recommended": [[240, 300], [280, 320]]},
        "stairs": {"minimum": [150, 240], "recommended": [[150, 180], [240, 260]]},
    },
    "stairs": {"rise_cm": [15, 18], "tread_cm": [30, 35]},
    "ramp_recommended_max_deg": 30,
    "turn_space_recommended_cm": [300, 300],
    "door_buffer_recommended_cm": 200,
}


def audit_response(value, layout):
    if not fields(value, {"checks", "playtest"}) or not isinstance(value["checks"], list):
        raise ValueError("设计审查需要 checks 和 playtest。")
    valid_ids = {row["id"] for name in ("regions", "connections", "routes", "structures") for row in layout[name]}
    results = {}
    for row in value["checks"]:
        if not fields(row, set(AUDIT_FIELDS)):
            raise ValueError("每项审查需要 criterion、status、refs、evidence 和 fix。")
        key = row["criterion"]
        refs = row["refs"]
        evidence, fix = row["evidence"], row["fix"]
        if (key not in DESIGN_CHECKS or key in results or row["status"] not in ("pass", "revise")
                or not isinstance(refs, list) or len(refs) > 8
                or any(not isinstance(ref, str) or ref not in valid_ids for ref in refs)
                or (key in ("flow", "massing", "wayfinding", "pacing") and not refs)
                or not isinstance(evidence, str) or not evidence.strip() or len(evidence) > 600
                or not isinstance(fix, str) or len(fix) > 600
                or (row["status"] == "revise" and not fix.strip())):
            raise ValueError(f"设计审查项 {key!s} 缺少有效证据、布局 ID 或修改要求。")
        results[key] = row
    tests = value["playtest"]
    if (set(results) != set(DESIGN_CHECKS) or not isinstance(tests, list) or not 1 <= len(tests) <= 5
            or any(not isinstance(line, str) or not line.strip() or len(line) > 600 for line in tests)):
        raise ValueError("设计审查应覆盖六项，并给出 1–5 条可观察的 UE 试玩任务。")
    checks = [results[key] for key in DESIGN_CHECKS]
    return {"status": "needs_revision" if any(x["status"] == "revise" for x in checks) else "passed",
            "checks": checks, "playtest": tests}


def combine_review(geometry_review, design_review):
    if not design_review:
        return geometry_review
    return {**geometry_review, "geometry_passed": geometry_review["passed"], "design_review": design_review,
            "passed": geometry_review["passed"] and design_review["status"] == "passed"}
