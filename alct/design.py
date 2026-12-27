"""Resolve intended viewing use and verify authoring decisions on the evaluated UE source."""
from .blockout import BlockoutError, bounded, fields, vector

NEAR = ("closeup", "first_person", "showcase")
USES = NEAR + ("blockout", "background", "standard")
# Check the author's original construction, before all evaluated shapes collapse to meshes.
FORMS = {
    "constant": {"box", "extrusion", "mesh", "profile_sweep", "tube_sweep"},
    "varying": {"profile_loft", "profile_sweep", "bezier_patch", "radial_deform", "sdf", "mesh"},
    "sweep": {"profile_sweep", "tube_sweep", "mesh"},
    "shell": {"mesh", "extrusion", "profile_loft", "tube_sweep", "profile_sweep", "bezier_patch", "sdf"},
    "surface": {"mesh", "bezier_patch", "sdf", "radial_deform"},
    "primitive": {"box", "stairs", "sphere", "torus"},
    "assembly": None,
}


def require(ok, message):
    if not ok:
        raise BlockoutError("INVALID_DESIGN", message)


def nonempty(text):
    return isinstance(text, str) and bool(text.strip())


def quality_for(data):
    design = data.get("design", {})
    if "design" in data:
        require(fields(design, {"use"}, {"groups", "reference"}) and design["use"] in USES, "Unknown design use or keys.")
    return data.get("quality", "hero" if design.get("use") in NEAR else "standard")


def validate(design, rows, hero, source_shapes):
    """Groups retain logical IDs and their object bindings across edits."""
    kinds = {r["label"]: source_shapes[r["label"]]["kind"] for r in rows if r["shape"]["kind"] != "anchor"}
    groups = design.get("groups", {})
    require(isinstance(groups, dict) and (groups or (not hero and "groups" not in design)),
            "A planned Hero needs non-empty design.groups.")
    used = set()
    for name, group in groups.items():
        require(nonempty(name) and fields(group, {"objects", "form", "basis", "evidence", "reason"},
                                         {"focus", "size_cm", "tolerance_cm", "probes"}), f"Invalid group {name}.")
        labels, form = group["objects"], group["form"]
        require(isinstance(labels, list) and labels and all(nonempty(i) and i in kinds for i in labels)
                and len(set(labels)) == len(labels) and not used.intersection(labels),
                f"{name}: bind known solid aliases exactly once.")
        used.update(labels)
        require(nonempty(form) and form in FORMS and group["basis"] in ("observed", "specified", "inferred", "designed")
                and nonempty(group["evidence"]) and nonempty(group["reason"]) and type(group.get("focus", False)) is bool,
                f"{name}: record basis, evidence, and construction reason.")
        if form == "assembly":
            require(len(labels) > 1, f"{name}: a single part needs a specific form.")
        else:
            require(all(kinds[i] in FORMS[form] for i in labels), f"{name}: {form} conflicts with source geometry.")
        if form == "shell":
            for label in labels:
                shape = source_shapes[label]
                if kinds[label] in ("extrusion", "profile_loft"):
                    require(shape.get("holes_cm") or shape.get("recesses"), f"{label}: missing wall or cavity.")
                if kinds[label] == "profile_sweep":
                    require(shape.get("wall_cm"), f"{label}: specify wall_cm for a hollow sweep.")
        probes = group.get("probes", [])
        require(isinstance(probes, list), f"{name}: expected an array of probes.")
        if "size_cm" in group:
            require(vector(group["size_cm"], 3, 1e-8, 1e7), f"{name}: invalid target bounds.")
        if hero or probes or "size_cm" in group or "tolerance_cm" in group:
            require(bounded(group.get("tolerance_cm"), 0, 1e6) and (probes or "size_cm" in group),
                    f"{name}: specify a tolerance and expected size or section probes.")
        for probe in probes:
            require(fields(probe, {"axis", "at_cm", "hits_cm"}) and probe["axis"] in ("x", "y", "z")
                    and vector(probe["at_cm"], 2, -1e7, 1e7), f"{name}: invalid section probe.")
            hits = probe["hits_cm"]
            require(isinstance(hits, list) and vector(hits, len(hits), -1e7, 1e7)
                    and all(a < b for a, b in zip(hits, hits[1:])), f"{name}: order expected hits from low to high.")
        if hero and form in ("varying", "sweep", "shell", "surface"):
            sections = {(p["axis"], *p["at_cm"]) for p in probes if len(p["hits_cm"]) >= 2}
            require(len(sections) >= 2, f"{name}: check at least two distinct non-empty sections.")
        if hero:
            require("size_cm" in group or any(p["hits_cm"] for p in probes), f"{name}: missing positive control.")
    require(not groups or used == kinds.keys(), f"Unplanned objects: {sorted(kinds.keys() - used)[:10]}")


def _hits(parts, probe):
    """Line-triangle intersections in the projected plane. Collapse shared edge duplicates."""
    axis = "xyz".index(probe["axis"])
    i, j = (k for k in range(3) if k != axis)
    x, y = probe["at_cm"]
    hits = []
    for part in parts:
        vs = part["vertices"]
        for face in part["triangles"]:
            a, b, c = (vs[k] for k in face)
            u, v, s, t = b[i] - a[i], b[j] - a[j], c[i] - a[i], c[j] - a[j]
            det = u*t - s*v
            if abs(det) < 1e-14:
                continue
            p = ((x - a[i])*t - (y - a[j])*s) / det
            q = ((y - a[j])*u - (x - a[i])*v) / det
            if min(p, q, 1-p-q) >= -1e-9:
                hits.append(a[axis] + p*(b[axis] - a[axis]) + q*(c[axis] - a[axis]))
    unique = []
    for h in sorted(hits):
        if not unique or h - unique[-1] > 1e-6:
            unique.append(h)
    return unique


def measure(design, parts):
    """Compare pivot-relative, unrefined, final UE triangles to explicit design targets."""
    objects = {p["label"]: p for p in parts}
    results = []
    for name, group in design.get("groups", {}).items():
        selected = [objects[key] for key in group["objects"]]
        tolerance = group["tolerance_cm"]

        def compare(check, expected, actual):
            error = max((abs(a-b) for a, b in zip(expected, actual)), default=0) if len(expected) == len(actual) else None
            results.append(dict(group=name, check=check, expected_cm=expected, actual_cm=actual, max_error_cm=error,
                                tolerance_cm=tolerance, passed=error is not None and error <= tolerance + 1e-8))

        if "size_cm" in group:
            bounds = []
            for axis in range(3):
                coords = [v[axis] for p in selected for v in p["vertices"]]
                bounds.append(max(coords) - min(coords))
            compare("size", group["size_cm"], bounds)
        for probe in group.get("probes", []):
            compare(dict(axis=probe["axis"], at_cm=probe["at_cm"]), probe["hits_cm"], _hits(selected, probe))
            if not probe["hits_cm"]:
                # Missing the whole part would be a false positive for a through opening.
                other = [k for k in range(3) if k != "xyz".index(probe["axis"])]
                for k, coordinate in zip(other, probe["at_cm"]):
                    coords = [v[k] for p in selected for v in p["vertices"]]
                    if not min(coords) < coordinate < max(coords):
                        results[-1].update(passed=False, issue="outside_projected_bounds")
                        break
    return results
