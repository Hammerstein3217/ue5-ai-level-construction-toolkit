"""Launch a private Blender worker for an explicitly selected hero asset."""
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile

from .blockout import BlockoutError, bounded, fields
from .editor import file_hash, read_path, write_json

VERSION = 7
DEFAULTS = dict(resolution=1024, samples=8, review_size=640, rounds=2, detail=0.35, wear=0.12,
                low_ratio=0.35, max_deviation_cm=0, cage_cm=0)
MAPS = {"base_color": "BaseColor.png", "normal": "Normal.png", "orm": "ORM.png"}


def _check(condition, message, code="HERO_FAILED"):
    if not condition:
        raise BlockoutError(code, message)


def configure(recipe, finish, quality):
    """No executable lookup, temporary directories or UE work during preview."""
    raw = recipe.get("hero", {})
    _check(quality in ("standard", "hero") and fields(raw, set(), {*DEFAULTS, "source_uv_sha256"}),
           "Expected quality standard or hero and valid hero settings.", "INVALID_ASSET")
    _check("hero" not in recipe or recipe.get("quality") == "hero",
           "Hero settings require quality hero in the recipe.", "INVALID_ASSET")
    if quality == "standard" and not raw:
        return {}
    options = {**DEFAULTS, **raw}
    for key, low, high in (("resolution", 128, 4096), ("samples", 1, 128),
                           ("review_size", 256, 2048), ("rounds", 2, 5)):
        value = options[key]
        _check(type(value) is int and low <= value <= high,
               f"hero.{key} must be an integer in [{low}, {high}].", "INVALID_ASSET")
    size = options["resolution"]
    _check(size & (size - 1) == 0, "hero.resolution must be a power of two.", "INVALID_ASSET")
    for key in ("detail", "wear"):
        _check(bounded(options[key], 0, 1), f"hero.{key} must be in [0,1].", "INVALID_ASSET")
    _check(bounded(options["low_ratio"], .05, 1), "hero.low_ratio must be in [0.05,1].", "INVALID_ASSET")
    for key in ("max_deviation_cm", "cage_cm"):
        _check(bounded(options[key], 0, 100000), f"Invalid hero.{key}. Zero selects automatic sizing.", "INVALID_ASSET")
    if "source_uv_sha256" in options:
        token = options["source_uv_sha256"]
        _check(isinstance(token, str) and re.fullmatch("[0-9a-f]{64}", token),
               "Use mesh_uv_sha256 from the source hero review.", "INVALID_ASSET")
    if quality == "standard":
        return {}
    if finish.get("uv_mode") == "unwrap" and "source_uv_sha256" not in options:
        _check(not any(spec.get("textures") for spec in recipe["materials"].values()),
               "Original unwrap textures do not match a new atlas. First build without maps, author maps "
               "on that hero UV layout and set hero.source_uv_sha256 to mesh_uv_sha256 from review.json. "
               "Use finish.uv_mode=box for tiled sources.", "INVALID_ASSET")
    # Unique, packed charts are mandatory for a baked atlas, even if an old recipe
    # had a tiling projection. Never rewrite the recipe or mutate the source mesh.
    finish["uv_mode"] = "unwrap"
    return {"hero": options, "hero_version": VERSION}


def blender_executable():
    override = os.environ.get("ALCT_BLENDER")
    if override:
        exe = Path(override.strip('"')).expanduser()
        _check(exe.is_file(), f"ALCT_BLENDER does not point to a file: {exe}", "BLENDER_NOT_FOUND")
        return exe.resolve()
    found = shutil.which("blender")
    if found:
        return Path(found).resolve()
    if os.name == "nt":
        for key in ("ProgramFiles", "ProgramFiles(x86)"):
            if not os.environ.get(key):
                continue
            root = Path(os.environ[key])
            for exe in sorted((root / "Blender Foundation").glob("Blender */blender.exe"), reverse=True):
                if exe.is_file():
                    return exe
        # The Steam library can be on a different drive from the Steam client.
        for drive in "CDEFGHIJKLMNOPQRSTUVWXYZ":
            for library in ("SteamLibrary", "Program Files (x86)/Steam", "Steam"):
                exe = Path(drive + ":/") / library / "steamapps/common/Blender/blender.exe"
                if exe.is_file():
                    return exe
    raise BlockoutError("BLENDER_NOT_FOUND", "Install Blender 5.x or set ALCT_BLENDER to its executable.")


def _paths(job, directory, low_triangles=None):
    paths = {key: (directory / name).as_posix() for key, name in MAPS.items()}
    # The atlas already includes the input tint, scalar factors, normal strength
    # and UV scaling. UE samples the result with neutral multipliers.
    specs = {key: dict(normal_format="opengl", textures=paths, atlas_name=job["name"] + "_Atlas")
             for key in job["materials"]}
    return {**job, "materials": specs, "hero_mesh": str(directory / "mesh.json"),
            "low_triangles": low_triangles}


def _png(path, size):
    _check(path.is_file() and path.stat().st_size > 32, f"Missing image: {path}")
    with path.open("rb") as stream:
        header = stream.read(24)
    _check(header.startswith(b"\x89PNG\r\n\x1a\n") and struct.unpack(">II", header[16:24]) == (size, size),
           f"Bad PNG dimensions or format: {path}")


def check_published(job, verified):
    size = job["hero"]["resolution"]
    _check(verified.get("hero_corners") and verified["uv0"]["packed"] and verified["uv1"]["packed"],
           "Packed hero UVs are missing.", "ASSET_VERIFY")
    if job.get("low_triangles") is not None:
        _check(verified["triangles"] == job["low_triangles"],
               "UE source triangle count differs from the reviewed low mesh.", "ASSET_VERIFY")
    for slot in job["materials"]:
        maps = verified["materials"][slot]["textures"]
        _check(set(maps) == set(MAPS) and all(t["size"] == [size, size] for t in maps.values()),
               f"Hero atlas resolution or channels changed for {slot}.", "ASSET_VERIFY")


def _check_transfer(info, job):
    retopo = info.get("retopology", {})
    projection = info.get("projection", {})
    parts = retopo.get("parts", {})
    _check(retopo.get("passed") is True and set(parts) == set(job["slots"]) and
           retopo.get("target_ratio") == job["hero"]["low_ratio"] and
           all(p["passed"] is True and 0 < p["low_triangles"] <= p["high_triangles"] and
               p["max_distance_cm"] <= p["limit_cm"] and .92 <= p["volume_ratio"] <= 1.08
               for p in parts.values()) and
           all(sum(p[k] for p in parts.values()) == retopo[k] for k in ("high_triangles", "low_triangles")),
           "Missing or out-of-tolerance runtime mesh.", "HERO_RETOPOLOGY")
    _check(projection.get("passed") is True and projection.get("method") == "selected_to_active"
           and projection["isolated_parts"] is True and projection["probe_margin_px"] == 0
           and projection["uv_pixels"] > 0 and projection["missed_pixels"] == 0
           and set(projection["part_pixels"]) == set(parts) and min(projection["part_pixels"].values()) > 0
           and sum(projection["part_pixels"].values()) == projection["uv_pixels"]
           and 0 < projection["cage_cm"] < projection["max_ray_cm"]
           and set(projection["maps"]) == {"BaseColor", "Normal", "ORM"}
           and projection["maps"]["Normal"]["backfacing_pixels"] == 0,
           "Incomplete or failed high-to-low projection.", "HERO_PROJECTION")


def validate(directory, job):
    path = directory / "review.json"
    _check(path.is_file(), f"Missing Blender review: {path}")
    info = read_path(path)
    _check(info.get("signature") == job["signature"] and info.get("passed") is True,
           f"Blender review did not pass for this recipe: {path}", "HERO_REVIEW")
    cfg = job["hero"]
    _check_transfer(info, job)
    seen = set()
    files = ["mesh.json", "Hero.blend", *MAPS.values()]
    for phase, count, cameras in (("uv", 1, 2), ("beauty", cfg["rounds"], 3)):
        report = info[phase]
        _check(report["passed"] is True and len(report["rounds"]) == count,
               f"Insufficient or failed {phase} checks: {path}", "HERO_REVIEW")
        for index, iteration in enumerate(report["rounds"], 1):
            views = iteration["views"]
            _check(iteration["round"] == index and len(views) == cameras and
                   len({(v["azimuth"], v["elevation"]) for v in views}) == cameras,
                   "Missing or duplicated review angles.", "HERO_REVIEW")
            if index == count:
                _check(iteration["passed"] is True and all(v["passed"] is True and not v["issues"] for v in views),
                       "A final review view failed.", "HERO_REVIEW")
            for view in iteration["views"]:
                frame = (directory / view["file"]).resolve()
                _check(frame.parent == directory.resolve() / "review" and frame not in seen,
                       "Invalid or duplicated review image.", "HERO_REVIEW")
                seen.add(frame)
                files.append(view["file"])
                _png(frame, cfg["review_size"])
    for filename in MAPS.values():
        _png(directory / filename, cfg["resolution"])
        _png(directory / "projection" / filename, cfg["resolution"])
        files.append("projection/" + filename)
    for filename in files:
        _check((directory / filename).is_file() and file_hash(directory / filename) == info["files"].get(filename),
               f"Blender output changed: {filename}", "STALE_STATE")
    return info


def _find_layout(root, token, source, finish):
    """Smart Project can pack the same parts differently. Reuse an exact, local snapshot."""
    for path in root.glob("*/review.json"):
        if not path.resolve().is_relative_to(root.resolve()):
            continue
        try:
            info = read_path(path)
            if not (info.get("passed") and info.get("mesh_uv_sha256") == token
                    and info.get("source_sha256") == file_hash(source) and info.get("finish") == finish):
                continue
            blend = (path.parent / "Hero.blend").resolve()
            if (blend.parent == path.parent.resolve() and blend.is_file()
                    and file_hash(blend) == info["files"].get("Hero.blend")):
                return {"layout": str(blend), "parts": info["parts"], "unwrap": info["unwrap"]}
        except (OSError, ValueError, BlockoutError, AttributeError, KeyError):
            continue
    raise BlockoutError("HERO_LAYOUT", "No matching Hero.blend under Saved/ALCT/hero. Check the original "
                        "geometry, finish and source_uv_sha256, or rebuild without maps before authoring them.")


def run_worker(exe, script, request):
    directory = request.parent
    log = directory / "blender.log"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("BLENDER_USER_", "PYTHONHOME", "PYTHONPATH"))}
    with tempfile.TemporaryDirectory(dir=directory) as scratch, log.open("wb") as stream:
        env.update(TEMP=scratch, TMP=scratch, TMPDIR=scratch, PYTHONNOUSERSITE="1",
                   BLENDER_USER_CONFIG=scratch, BLENDER_USER_SCRIPTS=scratch, BLENDER_USER_EXTENSIONS=scratch)
        try:
            result = subprocess.run(
                [str(exe), "--background", "--factory-startup", "--disable-autoexec", "--offline-mode",
                 "--python-exit-code", "1", "--python", str(script), "--", str(request)],
                stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.STDOUT,
                cwd=directory, env=env, timeout=7200, check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise BlockoutError("BLENDER_FAILED", f"Could not finish Blender: {exc}. Log: {log}") from exc
    if result.returncode:
        reason = "Blender failed"
        if (directory / "error.json").is_file():
            reason = read_path(directory / "error.json").get("message", reason)
        raise BlockoutError("BLENDER_FAILED", f"{reason} (exit {result.returncode}). Log: {log}")


def build(editor, stage, job, rows, *, reviewed=None, review_note=None):
    from . import graybox

    exe = blender_executable()
    root = editor.saved / "hero"
    root.mkdir(exist_ok=True, parents=True)
    directory = Path(tempfile.mkdtemp(prefix=job["signature"][:12] + "_", dir=root))
    source = directory / "source.json"
    stage.run("asset_source", objects=rows, hero_source=str(source), **job)
    _check(source.is_file(), f"UE did not export the source mesh: {source}")
    if reviewed is not None:
        gray = graybox.verify(editor, job, source, reviewed, review_note)
    else:
        _check("design" not in job, "Inspect asset graybox before building a planned Hero.", "GRAYBOX_REQUIRED")
        gray = graybox.evaluate(directory, job, exe)
    request = directory / "request.json"
    payload = {key: job[key] for key in ("signature", "materials", "finish", "hero", "slots")}
    if "source_uv_sha256" in job["hero"]:
        payload.update(_find_layout(root, job["hero"]["source_uv_sha256"], source, job["finish"]))
    write_json(request, payload)
    script = Path(__file__).with_name("hero_worker.py")
    run_worker(exe, script, request)
    info = validate(directory, job)
    _check(info.get("source_sha256") == gray["source_sha256"] == file_hash(source),
           "Source changed after graybox review.", "STALE_STATE")
    retopo, projection = info["retopology"], info["projection"]
    extra = {}
    if "reference_context" in job:
        from .reference import evaluate, enforce
        comparison = evaluate(job, read_path(directory / "mesh.json")["parts"], directory, "game_mesh")
        enforce(comparison, directory)
        extra.update(reference=str(directory / "reference.json"),
                     reference_sha256=file_hash(directory / "reference.json"))
    return _paths(job, directory, retopo["low_triangles"]), {
        **extra,
        "retopology": {k: retopo[k] for k in ("high_triangles", "low_triangles", "target_ratio", "actual_ratio",
                                               "max_distance_cm", "passed")},
        "projection": {k: projection[k] for k in ("method", "missed_pixels", "uv_pixels", "cage_cm", "passed")},
        "review_sha256": file_hash(directory / "review.json"),
        "directory": str(directory), "review": str(directory / "review.json"),
        "blend": str(directory / "Hero.blend"), "mesh_uv_sha256": info["mesh_uv_sha256"],
        "blender": info["blender"], "passed": True, "options": job["hero"], "graybox": gray,
        "beauty_rounds": len(info["beauty"]["rounds"]), "files": info["files"],
    }


def existing(editor, job, receipt):
    # UE packages are standalone: source PNGs need not be present for verify/cook.
    # Their paths are only used by build. Re-verify the saved UE textures instead.
    summary = {"options": job["hero"], "review_available": False}
    root = editor.saved / "hero"
    if receipt.is_file():
        record = read_path(receipt)
        previous = record.get("hero", {})
        if record.get("signature") == job["signature"] and previous.get("directory"):
            candidate = Path(previous["directory"]).resolve()
            if candidate.is_relative_to(root.resolve()) and (candidate / "review.json").is_file():
                root = candidate
                info = validate(root, job)
                if "reference_context" in job:
                    from .reference import verify_result
                    result = root / "reference.json"
                    _check(result.is_file() and file_hash(result) == previous.get("reference_sha256"),
                           "Changed final reference review.", "STALE_STATE")
                    verify_result(root, read_path(result), job, "game_mesh")
                _check(previous.get("files") == info["files"] and previous.get("review_sha256") ==
                       file_hash(root / "review.json"), "Changed review, atlas or mesh.", "STALE_STATE")
                summary = {**previous, "review_available": True}
    return _paths(job, root, summary.get("retopology", {}).get("low_triangles")), summary
