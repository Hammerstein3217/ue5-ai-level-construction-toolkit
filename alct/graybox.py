"""Source review receipts. A successful build must use the exact reviewed geometry."""
from pathlib import Path
import re
import tempfile

from . import hero
from .blockout import digest
from .design import measure
from .editor import file_hash, read_path, write_json
from .game_asset import require


def evaluate(directory, job, exe):
    source = directory / "source.json"
    cfg = {"size": max(512, job["hero"]["review_size"]), "focus": {
        name: group["objects"] for name, group in job.get("design", {}).get("groups", {}).items()
        if group.get("focus")}}
    output = directory / "graybox"
    output.mkdir()
    request = output / "request.json"
    write_json(request, cfg)
    before = file_hash(source)
    hero.run_worker(exe, Path(__file__).with_name("graybox_worker.py"), request)
    require((output / "views.json").is_file(), "Missing source views.", "HERO_REVIEW")
    views = read_path(output / "views.json")
    required = ["side", "end", "top", "oblique"] + [f"focus_{n}" for n in range(len(cfg["focus"]))]
    require([v["name"] for v in views] == required, "Incomplete graybox views.", "HERO_REVIEW")
    for view in views:
        frame = output / (view["name"] + ".png")
        hero._png(frame, cfg["size"])
        view.update(file=frame.name, sha256=file_hash(frame))
    require(before == file_hash(source), "Source changed during graybox rendering.", "STALE_STATE")
    parts = read_path(source)["parts"]
    require(len(parts) == len(job["slots"]) and {p["label"] for p in parts} == job["slots"].keys(),
            "Graybox source differs from planned parts.", "HERO_REVIEW")
    checks = measure(job.get("design", {}), parts)
    failed = sorted({c["group"] for c in checks if not c["passed"]})
    bad = [v["name"] for v in views if not v["passed"]]
    report = dict(signature=job["signature"], source_sha256=before, run=directory.name,
                  views=views, checks=checks, passed=not failed and not bad)
    extra = {}
    if "reference_context" in job:
        from .reference import evaluate as compare, enforce
        comparison = compare(job, parts, output, "graybox")
        report["reference"] = comparison
        report["passed"] &= comparison["passed"]
        extra["reference"] = str(output / "reference.json")
    path = output / "report.json"
    write_json(path, report)
    if extra:
        enforce(comparison, output)
    require(report["passed"], f"Sections out of tolerance: {failed}. Invalid views: {bad}. See {path}",
            "GRAYBOX_FAILED")
    return dict(report=str(path), source_sha256=before, reviewed=False, checks=len(checks),
                views=[str(output / v["file"]) for v in views], token=digest(report), **extra)


def preview(editor, stage, job, rows):
    root = editor.saved / "graybox"
    root.mkdir(exist_ok=True, parents=True)
    directory = Path(tempfile.mkdtemp(prefix=job["signature"][:12] + "_", dir=root))
    source = directory / "source.json"
    exe = hero.blender_executable()
    stage.run("asset_source", objects=rows, hero_source=str(source), **job)
    result = evaluate(directory, job, exe)
    write_json(root / (result["token"] + ".json"), {"run": directory.name})
    return result


def verify(editor, job, source, token, note):
    root = editor.saved / "graybox"
    require(isinstance(token, str) and re.fullmatch("[a-f0-9]{64}", token)
            and isinstance(note, str) and note.strip(), "Missing graybox token or notes.", "GRAYBOX_REQUIRED")
    index = root / (token + ".json")
    require(index.is_file(), "Unknown graybox review. Run asset graybox.", "GRAYBOX_REQUIRED")
    directory = (root / read_path(index)["run"]).resolve()
    require(directory.parent == root.resolve(), "Invalid review path.", "STALE_STATE")
    path = directory / "graybox" / "report.json"
    require(path.is_file(), "Missing graybox report.", "STALE_STATE")
    report = read_path(path)
    require(digest(report) == token and report["run"] == directory.name and report["passed"]
            and report["signature"] == job["signature"] and file_hash(source) == report["source_sha256"],
            "Design, geometry or review changed. Run asset graybox again.", "STALE_STATE")
    extra = {}
    if "reference_context" in job:
        from .reference import verify_result
        verify_result(path.parent, report.get("reference"), job, "graybox")
        extra["reference"] = str(path.parent / "reference.json")
    frames = []
    for view in report["views"]:
        frame = path.parent / view["file"]
        require(frame.is_file() and file_hash(frame) == view["sha256"],
                "Graybox view missing or changed.", "STALE_STATE")
        frames.append(str(frame))
    return dict(report=str(path), source_sha256=report["source_sha256"], reviewed=True, review_note=note,
                checks=len(report["checks"]), views=frames, token=token, **extra)
