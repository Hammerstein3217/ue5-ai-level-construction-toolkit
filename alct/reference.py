"""Reference studies. Keep identification, image evidence and geometry targets separate."""

import math
from pathlib import Path
from urllib.parse import urlsplit

from .blockout import BlockoutError, bounded, digest, fields
from .design import FORMS, nonempty
from .editor import file_hash, read_path, write_json

VERSION = 1
# Highest specificity first, independent of input order. A silhouette alone cannot
# distinguish a solid from a shell or determine its cross-section in depth.
RULES = (
    ("assembly", "assembly", None),
    ("hollow", "shell", "profile_sweep"),
    ("curved_path", "sweep", "profile_sweep"),
    ("double_curvature", "surface", "bezier_patch"),
    ("variable_section", "varying", "profile_loft"),
    ("constant_section", "constant", "extrusion"),
    ("primitive", "primitive", "box"),
)
TRAITS = {r[0] for r in RULES} | {"opening", "repeated", "recess"}
SAMPLE = {"roi", "channel", "threshold", "min_area"}
METRICS = {"projection", "visibility", "min_iou", "max_edge_px", "max_hole_delta", "lines"}
PART_KEYS = {"feature", "aliases", "angle", "detail", "traits", "uncertainty", "method", "reason", "confidence"}
SOURCE_KEYS = {"url", "variant", "match"}


def require(ok, msg, code="INVALID_REFERENCE"):
    if not ok:
        raise BlockoutError(code, msg)


def _mapping(data, key, limit=64):
    value = data.get(key, {})
    require(
        isinstance(value, dict) and len(value) <= limit and all(nonempty(k) for k in value),
        f"Expected a mapping of up to {limit} named {key}.",
    )
    return value


def _basis(data):
    require(fields(data, {"subject"}, {"parts", "gaps", "views", "findings"}), "Invalid study fields.")
    parts = _mapping(data, "parts", 512)
    for name, part in parts.items():
        require(
            name != "*" and fields(part, {"part"}, PART_KEYS) and nonempty(part["part"]),
            f"Give {name} a semantic part name.",
        )
        require(
            all(nonempty(part[k]) for k in part.keys() - {"traits", "aliases"}), f"{name}: expected non-empty text."
        )
        require(
            part.get("confidence", "unknown") in ("confirmed", "tentative", "unknown"),
            f"{name}: invalid identification confidence.",
        )
        traits = part.get("traits", [])
        require(
            isinstance(traits, list)
            and all(nonempty(t) and t in TRAITS for t in traits)
            and len(set(traits)) == len(traits)
            and not {"constant_section", "variable_section"} <= set(traits),
            f"{name}: invalid or contradictory traits.",
        )
        require(
            isinstance(part.get("aliases", []), list) and all(nonempty(k) for k in part.get("aliases", [])),
            f"{name}: invalid feature aliases.",
        )
    gaps = data.get("gaps", [])
    require(isinstance(gaps, list) and len(gaps) <= 64, "Expected up to 64 additional reference gaps.")
    return parts


def _gap(group, part, reason):
    gap = {k: part[k] for k in ("part", "feature", "angle", "aliases") if k in part}
    if reason == "end view":
        gap["angle"] = reason
    return dict(group=group, detail=part.get("detail", reason), **gap)


def discover(data, *, online=False, limit=6):
    """Early research can start with just a public object description and component names."""
    from .reference_search import plan, search

    parts = _basis(data)
    gaps = list(data.get("gaps", []))
    gaps.extend(_gap(k, v, "detail") for k, v in sorted(parts.items()))
    return search(data["subject"], gaps, limit=limit) if online else plan(data["subject"], gaps)


def _provenance(item, subject, name):
    origin = item["origin"]
    require(origin in ("provided", "instance", "structure"), f"{name}: unknown origin.")
    if origin == "provided":
        require(not item.keys() & SOURCE_KEYS, f"{name}: separate supplied images from outside sources.")
        return
    require(subject.get("search") != "provided_only", "Outside evidence is disabled for this study.")
    require(
        nonempty(item.get("url")) and nonempty(item.get("match")), f"{name}: cite the source and identity evidence."
    )
    url = urlsplit(item["url"])
    require(
        url.scheme in ("https", "http")
        and url.hostname
        and not url.username
        and not url.password
        and not any(ch.isspace() for ch in item["url"]),
        f"{name}: use a source page URL.",
    )
    if origin == "instance":
        require(
            subject["kind"] in ("real", "fictional") and item.get("variant", "") == subject.get("variant", ""),
            f"{name}: verify subject identity and exact variant before using a matched view.",
        )
    else:
        require("projection" not in item, f"{name}: an analogy cannot set target geometry.")


def _validate_view(view, name, groups, subject):
    from .reference_fit import validate_projection

    require(
        fields(view, {"file", "group", "origin"}, SAMPLE | METRICS | SOURCE_KEYS)
        and nonempty(view["file"])
        and nonempty(view["group"])
        and (view["group"] == "*" or view["group"] in groups),
        f"{name}: unknown view field, file or part.",
    )
    _provenance(view, subject, name)
    if "projection" not in view:
        require(not METRICS.intersection(view), f"{name}: quantitative checks require a calibrated projection.")
        return
    validate_projection(view["projection"])
    require(
        view.get("visibility", "visible") in ("isolated", "visible")
        and bounded(view.get("min_iou"), 1e-8, 1)
        and bounded(view.get("max_edge_px"), 0, 16384),
        f"{name}: set min_iou and max_edge_px before modeling.",
    )
    if "max_hole_delta" in view:
        n = view["max_hole_delta"]
        require(type(n) is int and n >= 0, f"{name}: invalid hole tolerance.")
    lines = view.get("lines", [])
    require(isinstance(lines, list) and len(lines) <= 128, f"{name}: invalid lines.")
    for line in lines:
        require(
            fields(line, {"axis", "at", "tolerance_px"})
            and line["axis"] in ("x", "y")
            and type(line["at"]) is int
            and bounded(line["tolerance_px"], 0, 16384),
            f"{name}: invalid inspection line.",
        )


def _extract(path, view):
    from .reference_image import extract, local_image

    p = local_image(path.parent / view["file"])
    original = file_hash(p)
    result = extract(p, {k: view[k] for k in view.keys() & SAMPLE})
    require(file_hash(p) == original, "Image changed during extraction.", "STALE_STATE")
    return original, result


def _candidate(features):
    """Choose the middle sample of a sustained repeated pattern, avoiding isolated noisy rows."""
    candidates = []
    for axis, rows in features["profiles"].items():
        start = 0
        for i, row in enumerate(rows):
            if row["runs"] != rows[start]["runs"]:
                start = i
            if row["runs"] >= 3 and i > start:
                candidates.append((i - start, row["runs"], axis, rows[(start + i) // 2]["at"]))
    if candidates:
        _, runs, axis, at = max(candidates)
        return {"axis": axis, "at": at, "runs": runs}


def _direction(matrix):
    if len(matrix) == 3:
        n = matrix[2][:3]
    else:
        a, b = matrix
        n = [a[i] * b[j] - a[j] * b[i] for i, j in ((1, 2), (2, 0), (0, 1))]
    size = math.hypot(*n)
    return [v / size for v in n] if size else None


def _decision(key, part, views, observations):
    # Favor primary images while retaining independent checks on every matched camera.
    targets = sorted(k for k, v in views.items() if v["group"] == key and "projection" in v)
    traits = set(part.get("traits", []))
    known = [(form, method, trait) for trait, form, method in RULES if trait in traits]
    holes = [k for k in targets if observations[k]["features"]["holes"]]
    repeats = [k for k in targets if any(row["count"] >= 3 for row in observations[k]["sections"])]
    if not known:
        return {
            "form": None,
            "method": None,
            "rule": "unresolved",
            "targets": targets,
            "holes": holes,
            "repeats": repeats,
        }
    form, preferred, rule = known[0]
    if "opening" in traits and form == "primitive":
        form, preferred, rule = "constant", "extrusion", "opening"
    if form == "shell" and "curved_path" not in traits:
        preferred = "profile_loft" if "variable_section" in traits else "extrusion"
    if "double_curvature" in traits and form in ("shell", "sweep"):
        preferred = "mesh"
    if "recess" in traits or "opening" in traits:
        if form == "surface":
            preferred = "mesh"
        elif form == "primitive":
            form, preferred, rule = "constant", "extrusion", "recess"
    method = part.get("method", preferred)
    if method != preferred:
        require(
            nonempty(part.get("reason")) and form != "assembly" and method in FORMS[form],
            f"{key}: explain and select a compatible alternative method.",
        )
    if form != "assembly" and ("opening" in traits or "recess" in traits):
        require(
            method in ("mesh", "extrusion", "profile_loft", "profile_sweep", "sdf"),
            f"{key}: choose a method supporting the observed cut.",
        )
    directions = [_direction(views[k]["projection"]) for k in targets]
    depth = any(a and b and abs(sum(x * y for x, y in zip(a, b))) < 0.96 for a in directions for b in directions)
    return {
        "form": form,
        "method": method,
        "rule": rule,
        "targets": targets,
        "holes": holes,
        "repeats": repeats,
        "independent_angles": depth,
        "traits": sorted(traits),
        "uncertainty": part.get("uncertainty"),
        "rationale": part.get("reason"),
    }


def analyze(path):
    """Freeze reproducible input observations without opening a geometry file or invoking the network."""
    from .reference_fit import line_runs
    from .reference_search import plan

    path = Path(path).resolve()
    data = read_path(path)
    parts = _basis(data)
    views = _mapping(data, "views")
    subject = data["subject"]
    # Validate public terms before accepting a study. A later failed check may
    # need to propose a local follow-up query even for an initially complete view.
    discover(data)
    findings = data.get("findings", [])
    require(isinstance(findings, list) and len(findings) <= 256, "Expected a list of source notes.")
    for item in findings:
        require(
            fields(item, {"group", "origin", "url", "match", "note"}, {"variant"})
            and nonempty(item["note"])
            and nonempty(item["group"])
            and item["group"] in parts,
            "Identify the part and finding.",
        )
        _provenance(item, subject, item["group"])
    observations = {}
    for key, view in sorted(views.items()):
        _validate_view(view, key, parts, subject)
        sha, (w, h, mask, features) = _extract(path, view)
        rows = []
        suggested = _candidate(features)
        lines = view.get("lines", [])
        if (
            "projection" in view
            and not lines
            and suggested
            and "repeated" in parts.get(view["group"], {}).get("traits", [])
        ):
            lines = [{"axis": suggested["axis"], "at": suggested["at"], "tolerance_px": view["max_edge_px"]}]
        for line in lines:
            runs = line_runs(mask, w, features["roi"], line["axis"], line["at"])
            require(runs, f"{key}: the chosen inspection line misses the target.")
            rows.append(dict(**line, count=len(runs), intervals=runs))
        observations[key] = {
            "sha256": sha,
            "width": w,
            "height": h,
            "features": features,
            "sections": rows,
            "suggested_line": suggested,
            "quantitative": "projection" in view,
        }
    decisions = {k: _decision(k, p, views, observations) for k, p in sorted(parts.items())}
    limits, incomplete, gaps = [], [], list(data.get("gaps", []))
    for k, decision in decisions.items():
        p = parts[k]
        if p.get("confidence", "unknown") != "confirmed":
            limits.append(f"{k}: part identification still needs confirmation.")
        if not decision["form"]:
            incomplete.append(f"{k}: identify the 3D form from evidence and record traits.")
        if p.get("confidence", "unknown") != "confirmed" and not p.get("uncertainty"):
            incomplete.append(f"{k}: verify the part identification or record its uncertainty.")
        if not decision.get("independent_angles"):
            limits.append(f"{k}: insufficient independent angles to judge depth.")
            gaps.append(_gap(k, p, "end view" if decision["targets"] else "detail"))
            if not p.get("uncertainty"):
                incomplete.append(f"{k}: document unresolved dimensions or add a second calibrated direction.")
        elif p.get("confidence", "unknown") != "confirmed":
            gaps.append(_gap(k, p, "identification"))
        if (
            "repeated" in p.get("traits", [])
            and decision["targets"]
            and not any(observations[n]["sections"] for n in decision["targets"])
        ):
            incomplete.append(f"{k}: provide a line across the repeated feature.")
        if decision["holes"] and not ("opening" in p.get("traits", []) or "hollow" in p.get("traits", [])):
            limits.append(
                f"{k}: inspect apparent holes before deciding between a through opening and a dark region."
            )
    if not any(o["quantitative"] for o in observations.values()):
        incomplete.append("No calibrated view. Uncalibrated images are qualitative evidence only.")
    if not parts:
        incomplete.append("Identify the target parts.")
    lock = digest({"version": VERSION, "study": data, "observations": observations, "decisions": decisions})
    return {
        "lock": lock,
        "study_hash": digest(data),
        "ready": not incomplete,
        "incomplete": incomplete,
        "limitations": limits,
        "observations": observations,
        "decisions": decisions,
        "research": plan(subject, gaps),
        "binding": {"file": path.name, "lock": lock},
    }


def bind(design, base, source_shapes):
    ref = design["reference"]
    require(fields(ref, {"file", "lock"}) and nonempty(ref["file"]), "Expected design.reference {file,lock}.")
    path = (base / ref["file"]).resolve()
    report = analyze(path)
    require(
        report["lock"] == ref["lock"],
        "Reference evidence or decisions changed. Review the study again.",
        "STALE_STATE",
    )
    require(report["ready"], " ".join(report["incomplete"]))
    groups = design.get("groups", {})
    require(groups.keys() == report["decisions"].keys(), "Study parts must match design groups.")
    for key, rule in report["decisions"].items():
        group = groups[key]
        require(group["form"] == rule["form"], f"{key}: decision requires {rule['form']}.")
        if rule["method"]:
            require(
                all(source_shapes[label]["kind"] == rule["method"] for label in group["objects"]),
                f"{key}: expected {rule['method']}. Record a reasoned method change in the study.",
            )
            if rule["method"] in ("extrusion", "profile_loft"):
                for trait, field in (("opening", "holes_cm"), ("recess", "recesses")):
                    if trait in rule["traits"]:
                        require(
                            any(source_shapes[label].get(field) for label in group["objects"]),
                            f"{key}: declared {trait} needs {field}.",
                        )
    return {
        "path": str(path),
        "study_hash": report["study_hash"],
        "images": {k: v["sha256"] for k, v in report["observations"].items()},
        "lines": {
            k: [{a: row[a] for a in ("at", "axis", "tolerance_px")} for row in v["sections"]]
            for k, v in report["observations"].items()
        },
        "summary": {k: report[k] for k in ("lock", "decisions", "limitations")},
    }


def evaluate(job, parts, output, stage):
    """Project actual assembled triangles. Never fit a camera or a threshold to the output."""
    from .reference_fit import compare

    context = job["reference_context"]
    path = Path(context["path"])
    design = job["design"]
    data = read_path(path)
    require(digest(data) == context["study_hash"], "Study changed during review.", "STALE_STATE")
    groups = design["groups"]
    require(
        isinstance(parts, list) and all(isinstance(p, dict) and nonempty(p.get("label")) for p in parts),
        "Expected an array of labeled source parts.",
    )
    labels = {p["label"] for p in parts}
    require(labels == set(job["slots"]) and len(parts) == len(labels), "Unexpected mesh aliases.")
    result = {}
    for key, v in sorted(data["views"].items()):
        if "projection" not in v:
            continue
        selected = labels if v["group"] == "*" else set(groups[v["group"]]["objects"])
        sha, target = _extract(path, v)
        require(sha == context["images"][key], f"{key}: changed reference image.", "STALE_STATE")
        filename = f"reference_{len(result):03}.png"
        dest = output / filename
        args = {k: v[k] for k in v.keys() & (METRICS | {"roi", "min_area"})}
        args["lines"] = context["lines"][key]
        args.setdefault("visibility", "visible")
        args.setdefault("max_hole_delta", 0)
        row = compare(parts, selected, args, target, dest)
        if not row["passed"]:
            # A second projection is diagnostic only. Never substitute the better score.
            if args["visibility"] == "visible" and selected != labels:
                isolated = compare(parts, selected, {**args, "visibility": "isolated"}, target)
                row["isolated"] = {k: isolated[k] for k in ("passed", "iou", "missing_px", "excess_px")}
            if stage == "game_mesh":
                row["inspect"] = "finish"
                row["issues"].append("Approved source differed after finishing. Inspect local bevel and reduction.")
            elif row.get("isolated", {}).get("passed"):
                row["inspect"] = "occlusion"
                row["issues"].append("This part passes in isolation. Inspect overlapping neighbors and depth.")
            else:
                row["inspect"] = "shape"
                row["issues"].append("Check the part profile and reference alignment before changing the geometry.")
        result[key] = {**row, "group": v["group"], "overlay": filename, "sha256": file_hash(dest)}
        del target
    report = {
        "stage": stage,
        "lock": design["reference"]["lock"],
        "views": result,
        "passed": bool(result) and all(row["passed"] for row in result.values()),
    }
    if not report["passed"] and stage != "game_mesh":
        from .reference_search import plan

        failed = sorted({row["group"] for row in result.values() if not row["passed"]})
        report["research"] = plan(
            data["subject"], [_gap(key, data["parts"][key], "detail") for key in failed if key != "*"]
        )
    write_json(output / "reference.json", report)
    return report


def verify_result(output, report, job, stage):
    """Include all comparison artifacts in the reviewed receipt, not just its pass flag."""
    require(
        report
        and report.get("lock") == job["design"]["reference"]["lock"]
        and report.get("stage") == stage
        and report.get("passed")
        and report.get("views")
        and (output / "reference.json").is_file()
        and read_path(output / "reference.json") == report,
        "Missing or stale reference report.",
        "STALE_STATE",
    )
    for row in report["views"].values():
        file = (output / row["overlay"]).resolve()
        require(
            row["passed"]
            and file.parent == output.resolve()
            and file.is_file()
            and file_hash(file) == row["sha256"],
            "Reference overlay changed.",
            "STALE_STATE",
        )


def enforce(report, output):
    if report["passed"]:
        return
    issues = [
        {
            "view": k,
            "group": v["group"],
            "inspect": v["inspect"],
            "issues": v["issues"],
            "iou": v["iou"],
            "overlay": str(output / v["overlay"]),
        }
        for k, v in report["views"].items()
        if not v["passed"]
    ]
    error = BlockoutError("REFERENCE_MISMATCH", f"{report['stage']}: revise the failed regions and recheck.")
    error.details.update(failed=issues, report=str(output / "reference.json"))
    raise error


def standard(editor, stage, job, rows):
    """Standard assets have no Blender phase. Check UE's actual geometry before publishing."""
    import tempfile

    root = editor.saved / "reference"
    root.mkdir(exist_ok=True, parents=True)
    output = Path(tempfile.mkdtemp(prefix=job["signature"][:12] + "_", dir=root))
    source = output / "source.json"
    stage.run("asset_source", objects=rows, hero_source=str(source), **job)
    result = evaluate(job, read_path(source)["parts"], output, "source")
    enforce(result, output)
    return {"report": str(output / "reference.json"), "passed": True}
