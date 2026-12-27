"""Cook only a published mesh and its hard references in a clean Windows project."""

import shutil
import subprocess

from .game_asset import content_path, require


def packages(verified):
    yield verified["mesh"]
    for material in verified["materials"].values():
        yield material["master"]
        yield material["instance"]
        for texture in material["textures"].values():
            yield texture["path"]


def cook(stage, source, folder, verified):
    root = stage.project.parent
    out = root / "Saved" / "Cooked" / "Windows" / stage.project.stem / "Content"
    log = root / "cook.log"
    staged = content_path(stage, folder)
    staged.mkdir(parents=True)
    expected = list(dict.fromkeys(packages(verified)))
    for package in expected:
        require(package.rsplit("/", 1)[0] == folder, f"Unexpected dependency {package}.", "ASSET_COOK")
        stem = package.rsplit("/", 1)[1]
        for ext in (".uasset", ".uexp", ".ubulk", ".uptnl"):
            path = source / (stem + ext)
            if path.is_file():
                shutil.copyfile(path, staged / path.name)
    # Pass only the root mesh. Explicitly cooking every file could hide a missing reference.
    result = subprocess.run(
        [str(stage.executable), stage.project.as_posix(), "-run=Cook", "-TargetPlatform=Windows",
         "-Package=" + verified["mesh"], "-CookSinglePackage", "-CookSkipRequests", "-SkipEditorContent",
         "-SkipZenStore", "-DDC=NoZenLocalFallback", "-unattended", "-nop4", "-NoSplash", "-NoLiveCoding",
         "-NoAutoSave", "-NoSaveConfig", "-NoAssetRegistryCacheWrite", "-abslog=" + log.as_posix()],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False,
    )
    require(result.returncode == 0 and log.is_file(), f"Windows Cook failed ({result.returncode}). Log: {log}",
            "ASSET_COOK")
    with log.open(encoding="utf-8-sig", errors="replace") as stream:
        for line in stream:
            if any(s in line.lower() for s in ("failed to compile material", "default material will be used",
                                               "failed to compile shader", "logmaterial: error:")):
                require(False, f"{line.strip()} Log: {log}", "ASSET_COOK")
    files = [out / (p[6:] + ".uasset") for p in expected]
    missing = [p.name for p in files if not p.is_file() or not p.stat().st_size]
    require(not missing, f"Missing cooked packages {missing}. Log: {log}", "ASSET_COOK")
    return {"platform": "Windows", "packages": expected, "content": str(out), "log": str(log)}
