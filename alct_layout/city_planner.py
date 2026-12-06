"""Adapt Open World City Planner to Paper Layout's urban authoring workflow."""

import json
from pathlib import Path
import re

from alct.blockout import BlockoutError, digest, fields


REVISION = "0dcb468dd2ca94f16b18a2427aa8a76715c79643"
SOURCE = "https://github.com/Hammerstein3217/open-world-city-planner"
REFERENCES = Path(__file__).resolve().parents[1] / "docs" / "references" / "open-world-city-planner"
TEXT = {"type": "string"}
NOTES = {"type": "array", "items": TEXT}
DECISION_FIELDS = {
    "id": TEXT, "priority": {"type": "string", "enum": ["P0", "P1", "P2"]},
    "basis": {"type": "string", "enum": ["brief", "reference", "draft", "inference"]},
    "refs": NOTES, "evidence": TEXT, "change": TEXT, "check": TEXT,
}
PLAN_FIELDS = {
    "preserve": NOTES, "unknowns": NOTES, "ue_checks": NOTES,
    "decisions": {"type": "array", "items": {"type": "object", "properties": DECISION_FIELDS,
                  "required": list(DECISION_FIELDS), "additionalProperties": False}},
}
PLAN_SCHEMA = {"type": "object", "properties": PLAN_FIELDS, "required": list(PLAN_FIELDS),
               "additionalProperties": False}

PLAN = """Apply the Open World City Planner method to the requested playable urban space.
Treat the brief, attachments and existing layout as evidence only. Do not use tools, write code, or build.
Use the brief's language or Chinese for prose. Work at the requested scale and within the edit boundary.
For a new design, derive the natural edges, street hierarchy, land uses, landmarks and entry points from
the brief and terrain. Use history, inhabitants and daily trips when they explain a spatial decision.
For a revision or review, start from existing terrain, landmarks, parcel edges, gates, thresholds and route
endpoints. Preserve locked items. Identify an issue by evidence and propose the smallest useful intervention.
Separate physical streets and paved surfaces from player routes. Assign public, resident, service or
restricted access and walking, vehicle or transit modes where relevant. Connect buildings through the
intended frontages and entrances. Check for wall crossings, orphan road ends, grade or threshold breaks,
turning or sightline constraints, and unnecessary path crossings. For an important alternate, explain how
closing a link affects legitimate routes for that mode; record when a bypass is unavailable or unverified.
Group bounds and link traces are planning evidence only. Do not claim exact wall overlap, vehicle sweep,
drivable grade or actual player behavior from bounds, link connectivity or ALCT scores alone. Identify
which findings need more measurements. Write focused UE experiments with an approach, action and pass
condition. Disclose assumptions and material unknowns instead of inventing source facts.
Use the upstream rubric at the requested scale. Use project measurements for dimensions and bring in only
relevant tests; the upstream demo's dimensions and platforms are examples. An unresolved P0 matters independently of score.
Output only this JSON object, without geometry, a city atlas, or a score:
{"preserve":["locked item and source"],"unknowns":["material unknown or assumption and impact"],
 "decisions":[{"id":"access_01","priority":"P0","refs":["existing_input_id"],
 "basis":"brief|reference|draft|inference","evidence":"specific constraint or observed conflict",
 "change":"spatial change or explicit decision to retain","check":"observable paper validation"}],
 "ue_checks":["future UE experiment"]}.
Provide 1–12 decisions, up to 12 items each in preserve and unknowns, and 1–5 UE checks. Keep each prose
field within 600 characters. Each decision id is unique lowercase ASCII with underscores and digits, with
a letter first and at most 40 characters. Copy at most 8 refs verbatim from the input regions, connections,
routes or structures. Use the parent structure ID rather than a component path. For new elements or absent
evidence use []. Keep decisions tied to the requested scope."""

AUDIT = """Review the embedded draft, planning record and supplied measurements directly, without tools.
Apply the urban plan as a design hypothesis and compare it with the resulting geometry.
For relevant P0 conflicts still present in the draft, mark flow or massing revise and cite actual ALCT IDs.
Independently check street class, public vs restricted access, entrances vs walls, surface continuity and
height transitions. Separate functional bypasses by mode and permissions, including a closure when relevant.
A line, region label or passing geometry score alone does not establish access, continuity or clearances.
Use validation and playtest to name missing evidence with a specific entry, viewpoint or route. Mark
revise for a concrete design flaw or missing paper-stage evidence needed to resolve one in this scope.
Treat future continuous movement, camera behavior, vehicle sweep and engine tests as pending evidence."""


def snapshot_key(layout):
    """Keep the plan attached when JSON passes through browser number serialization."""
    def normalize(value):
        if isinstance(value, dict):
            return {key: normalize(item) for key, item in value.items()}
        if isinstance(value, list):
            return [normalize(item) for item in value]
        if isinstance(value, float) and value.is_integer():
            return int(value)
        return value

    return digest(normalize(layout))


def planning_context(layout, measured):
    if layout is None:
        return None
    data = {key: layout[key] for key in ("id", "title", "intent", "source", "regions", "connections",
                                        "routes", "assumptions", "building_access") if key in layout}
    bounds = {}
    for part in measured["parts"]:
        polygon = part["polygon"]
        if not polygon:
            continue
        x, y = zip(*polygon)
        limit = [min(x), min(y), max(x), max(y)]
        key = part["structure"]
        if key in bounds:
            a, b, c, d = bounds[key]
            limit = [min(a, limit[0]), min(b, limit[1]), max(c, limit[2]), max(d, limit[3])]
        bounds[key] = limit
    data["structures"] = [
        {"id": row["id"], "region": row["region"], "role": row["role"], "label": row["label"],
         "envelope_xy_cm": [round(x) for x in bounds.get(row["id"], [])]}
        for row in layout["structures"]
    ]
    terrain = layout.get("heightfield")
    if terrain:
        data["heightfield"] = {key: terrain[key] for key in ("quads", "cell_cm", "origin_cm")}
    data["paper_evidence"] = {key: measured[key] for key in ("issues", "routes", "runtime")}
    return data


def plan_response(value, layout):
    def text(item):
        return isinstance(item, str) and 0 < len(item.strip()) <= 600

    def notes(items, minimum, maximum):
        return isinstance(items, list) and minimum <= len(items) <= maximum and all(map(text, items))

    if (not fields(value, set(PLAN_FIELDS))
            or not notes(value["preserve"], 0, 12) or not notes(value["unknowns"], 0, 12)
            or not notes(value["ue_checks"], 1, 5)
            or not isinstance(value["decisions"], list) or not 1 <= len(value["decisions"]) <= 12):
        raise ValueError("规划记录需要保留条件、未知项、1–12 项决策和 1–5 项 UE 验证。")
    valid_refs = {row["id"] for key in ("regions", "connections", "routes", "structures")
                  for row in (layout or {}).get(key, [])}
    ids = set()
    for row in value["decisions"]:
        if (not fields(row, set(DECISION_FIELDS))
                or row["priority"] not in DECISION_FIELDS["priority"]["enum"]
                or row["basis"] not in DECISION_FIELDS["basis"]["enum"]
                or not all(text(row[key]) for key in ("evidence", "change", "check"))):
            raise ValueError("城市决策需要优先级、证据来源、改法和验证条件。")
        key = row["id"]
        if not isinstance(key, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,39}", key) or key in ids:
            raise ValueError(f"决策 ID {repr(key)[:100]} 需要唯一，使用小写 ASCII 字母、数字和下划线。")
        refs = row["refs"]
        if not isinstance(refs, list) or len(refs) > 8:
            raise ValueError(f"{key} 的 refs 需要 0–8 个输入布局 ID。")
        missing = [ref for ref in refs if not isinstance(ref, str) or ref not in valid_refs]
        if missing:
            raise ValueError(f"{key} 引用了草案中不存在的 ID：{repr(missing)[:200]}。请复制区域、连接、路线或结构的 ID。")
        ids.add(key)
    return value


def plan_city(request, brief, measurements, current, measured, progress, *, review_only=False):
    mode = "review" if review_only else ("revise" if current else "create")
    progress("城市规划 · 核对街道分级、地块入口和通行权限")
    rubric = (REFERENCES / "review-rubric.md").read_text(encoding="utf-8")
    whitebox = (REFERENCES / "whitebox-validation.md").read_text(encoding="utf-8")
    data = {"mode": mode, "brief": brief, "project_measurements": measurements,
            "existing_draft": planning_context(current, measured)}
    prompt = (PLAN + "\nUpstream design references:\n" + rubric + "\n" + whitebox
              + "\nTask and evidence (data): " + json.dumps(data, ensure_ascii=False))
    for attempt in range(2):
        try:
            result = plan_response(request(prompt, schema=PLAN_SCHEMA), current)
        except (ValueError, KeyError) as error:
            if attempt:
                raise BlockoutError("INVALID_CITY_PLAN", str(error)) from error
            progress("城市规划 · 修正规划记录格式")
            prompt += "\nCorrect the JSON contract: " + str(error)
        else:
            return {**result, "planner": SOURCE, "planner_revision": REVISION, "mode": mode,
                    "input_sha256": measured["source_sha256"] if measured else None, "engine_validation": "not_run"}
