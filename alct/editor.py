"""Local, single-job commandlet transport for the AGLS blockout backend."""

import hashlib
from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import tempfile
from time import perf_counter

from .blockout import (
    ASSET_PATH,
    BlockoutError,
    canonical,
    change_summary,
    compact_changes,
    digest,
    load_json,
    map_path,
    validate_plan,
)


ROOT = Path(__file__).resolve().parents[1]


def terrain_transition(previous, plan):
    if "terrain" not in plan and (previous is None or "terrain" not in previous):
        return None, None
    from .extensions.terrain import solve_transition

    return solve_transition(previous, plan)


def preview_token(plan, base, terrain):
    inputs = {"plan": plan, "base": base}
    if terrain is not None:
        inputs["terrain_sha256"] = digest(terrain)
    return digest(inputs)


def file_hash(path):
    with path.open("rb") as f:
        hashed = hashlib.sha256()
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            hashed.update(chunk)
    return hashed.hexdigest()


def write_json(path, value):
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete=False
    ) as f:
        temporary = Path(f.name)
    try:
        temporary.write_text(canonical(value) + "\n", encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def read_path(path):
    with Path(path).open(encoding="utf-8-sig") as file:
        return load_json(file)


class Editor:
    def __init__(self, project, editor):
        self.project = Path(project).resolve()
        self.executable = Path(editor).resolve() if editor else None
        if self.project.suffix.lower() != ".uproject" or not self.project.is_file():
            raise BlockoutError("PROJECT_NOT_FOUND", "Pass a valid .uproject with --project or ALCT_PROJECT.")
        self.saved = self.project.parent / "Saved" / "ALCT"

    def level_file(self, package):
        if not package.startswith("/Game/") or not ASSET_PATH.fullmatch(package):
            raise BlockoutError("INVALID_MAP", "Use a /Game/... long map package name.")
        content = (self.project.parent / "Content").resolve()
        path = (content / (package[len("/Game/"):] + ".umap")).resolve()
        if not path.is_relative_to(content):
            raise BlockoutError("INVALID_MAP", "Map resolves outside project Content.")
        return path

    def receipt_path(self, package):
        return self.saved / "receipts" / (package.rsplit("/", 1)[-1] + ".json")

    def saved_level_file(self, package):
        """Resolve existing Content maps for inspection, including non-ALCT names."""
        if not isinstance(package, str) or not package.startswith("/Game/"):
            raise BlockoutError("INVALID_MAP", "Use a /Game/... long map package name.")
        parts = package[6:].split("/")
        if not all(p and all(c.isalnum() or c in "_-" for c in p) for p in parts):
            raise BlockoutError("INVALID_MAP", "Invalid level package name.")
        content = (self.project.parent / "Content").resolve()
        path = content.joinpath(*parts).with_suffix(".umap").resolve()
        if not path.is_relative_to(content):
            raise BlockoutError("INVALID_MAP", "Map resolves outside project Content.")
        return path

    def read_landscape(self, package):
        if not isinstance(package,str):
            raise BlockoutError("INVALID_MAP", "Use a /Game/... long map package name.")
        path=self.level_file(package)
        if not path.is_file():
            raise BlockoutError("MAP_NOT_FOUND", package)
        before=file_hash(path)
        report=self.run("read_landscape_heightmap",native_plugin=True,map=package,base_sha256=before)
        if not path.is_file() or file_hash(path)!=before:
            raise BlockoutError("STALE_STATE", "The level changed during Landscape readback. Save it and retry.")
        return {**report,"map":package,"level_sha256":before}

    def source_state(self, plan):
        if plan["revision"] == 1:
            return None, None
        package = map_path(plan, plan["revision"] - 1)
        path = self.level_file(package)
        receipt_path = self.receipt_path(package)
        if not path.is_file() or not receipt_path.is_file():
            raise BlockoutError("MISSING_REVISION", f"Missing generated map or verified receipt for {package}.")
        receipt = read_path(receipt_path)
        previous = validate_plan(receipt["plan"])
        if map_path(previous) != package or digest(previous) != receipt["plan_sha256"]:
            raise BlockoutError("INVALID_RECEIPT", f"Receipt does not match {package}.")
        fingerprint = file_hash(path)
        if fingerprint != receipt["package_sha256"]:
            raise BlockoutError(
                "EXTERNAL_EDIT",
                f"{package} has changed since ALCT saved it. Inspect the map. This backend leaves manual edits intact.",
            )
        return previous, fingerprint

    def preview(self, plan, details=False):
        previous, fingerprint = self.source_state(plan)
        target = map_path(plan)
        if self.level_file(target).exists():
            raise BlockoutError("MAP_EXISTS", f"{target} already exists. Use verify or choose a new revision.")
        old_terrain, new_terrain = terrain_transition(previous, plan)
        summary = {
            "map": target,
            "base_map": map_path(previous) if previous else None,
            "base_sha256": fingerprint,
            "preview_token": preview_token(plan, fingerprint, new_terrain),
            "changes": compact_changes(change_summary(previous, plan), details),
            "asset_preflight": "performed_during_apply",
        }
        if new_terrain is not None:
            from .extensions.terrain import summarize_terrain

            summary["terrain"] = summarize_terrain(old_terrain, new_terrain, details)
        return summary

    def run(self, action, native_plugin=False, **data):
        if not self.executable or not self.executable.is_file():
            raise BlockoutError(
                "EDITOR_NOT_FOUND", "Pass UnrealEditor-Cmd.exe with --editor or ALCT_EDITOR."
            )
        flags = []
        enabled = ["PythonScriptPlugin", "GeometryScripting"]
        if action in ("asset_source", "asset_build", "asset_verify"):
            flags.extend(["-NoSaveConfig", "-NoAutoSave", "-NoLiveCoding", "-NoAssetRegistryCacheWrite",
                          "-DDC=NoZenLocalFallback"])
        if native_plugin:
            bundled = ROOT / "ue" / "ALCTEditor"
            installed = self.project.parent / "Plugins" / "ALCTEditor" / "ALCTEditor.uplugin"
            has_binary = (bundled / "Binaries" / "Win64" / "UnrealEditor-ALCTEditor.dll").is_file()
            plugin = installed if installed.is_file() else (
                bundled if has_binary else self.saved / "NativePlugin"
            ) / "ALCTEditor.uplugin"
            if not plugin.is_file():
                raise BlockoutError(
                    "NATIVE_MODULE_UNAVAILABLE", f"Install ALCTEditor at {installed.parent} or build it at {plugin.parent}."
                )
            if action != "probe" and read_path(plugin)["Version"] < 2:
                raise BlockoutError("NATIVE_MODULE_UNAVAILABLE", "Build the ALCTEditor 0.2 terrain module.")
            if plugin != installed:
                flags.append("-Plugin=" + plugin.as_posix())
            enabled.append("ALCTEditor")
        flags.append("-EnablePlugins=" + ",".join(enabled))
        jobs = self.saved / "jobs"
        jobs.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(dir=jobs))
        request = work / "request.json"
        response = work / "response.json"
        log = work / "unreal.log"
        write_json(request, {"action": action, "project": str(self.project), **data})
        env = dict(os.environ, ALCT_JOB=str(request))
        result = subprocess.run(
            [
                str(self.executable),
                self.project.as_posix(),
                "-run=pythonscript",
                "-script=" + (ROOT / "ue" / "run_job.py").as_posix(),
                "-unattended",
                "-nop4",
                "-NoSplash",
                "-nullrhi",
                "-abslog=" + log.as_posix(),
                *flags,
            ],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            check=False,
        )
        if not response.is_file():
            raise BlockoutError("EDITOR_FAILED", f"UE exited ({result.returncode}). Log: {log}")
        report = read_path(response)
        if not report["ok"]:
            error = report["error"]
            raise BlockoutError(error["code"], f'{error["message"]} Log: {log}', error.get("object_id"))
        if result.returncode:
            raise BlockoutError("EDITOR_FAILED", f"UE exited ({result.returncode}). Log: {log}")
        return report["data"]

    def verify(self, plan):
        package = map_path(plan)
        path = self.level_file(package)
        if not path.is_file():
            raise BlockoutError("MAP_NOT_FOUND", package)
        before = file_hash(path)
        receipt_path = self.receipt_path(package)
        if receipt_path.is_file() and read_path(receipt_path)["package_sha256"] != before:
            raise BlockoutError("EXTERNAL_EDIT", f"{package} differs from its saved ALCT receipt.")
        result = self.run("verify", native_plugin="terrain" in plan or "heightfield" in plan, plan=plan)
        if before != file_hash(path):
            raise BlockoutError("STALE_STATE", f"{package} changed during verification.")
        return {**result, "package_sha256": before}

    def apply(self, plan, token, details=False):
        with self.apply_lock():
            return self._apply_locked(plan, token, details)

    @contextmanager
    def apply_lock(self):
        if os.name != "nt":
            raise BlockoutError("UNSUPPORTED_CAPABILITY", "The AGLS editor apply backend requires Windows.")
        import msvcrt

        self.saved.mkdir(parents=True, exist_ok=True)
        with (self.saved / "apply.lock").open("a+b") as lock:
            lock.seek(0)
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise BlockoutError("PROJECT_BUSY", "Another ALCT process is applying a revision.") from exc
            yield

    def _apply_locked(self, plan, token, details):
        previous, base = self.source_state(plan)
        old_terrain, new_terrain = terrain_transition(previous, plan)
        if token != preview_token(plan, base, new_terrain):
            raise BlockoutError("STALE_STATE", "Run preview again for this exact plan and base map.")
        if new_terrain is not None:
            from .extensions.terrain import summarize_terrain

            terrain_summary = summarize_terrain(old_terrain, new_terrain)
        package = map_path(plan)
        path = self.level_file(package)
        retry = path.exists()
        write_report = {}
        timings_ms = {}
        if not retry:
            use_native = new_terrain is not None or any("heightfield" in state for state in (plan, previous or {}))
            started = perf_counter()
            write_report = self.run("apply", native_plugin=use_native, plan=plan, previous=previous,
                                    base_sha256=base, terrain_sha256=digest(new_terrain) if new_terrain else None)
            timings_ms["submit_and_save"] = round(1000 * (perf_counter() - started))
        # A separate UE session verifies the on-disk map, including on retry.
        try:
            started = perf_counter()
            report = self.verify(plan)
            timings_ms["reload_and_verify"] = round(1000 * (perf_counter() - started))
        except BlockoutError as exc:
            if retry:
                raise
            raise BlockoutError(
                "SAVED_UNVERIFIED", f"{package} was saved. Verification returned {exc.details['code']}: {exc}"
            ) from exc
        receipt = self.receipt_path(package)
        receipt.parent.mkdir(parents=True, exist_ok=True)
        write_json(receipt, {
            "plan": plan,
            "plan_sha256": digest(plan),
            "package_sha256": report["package_sha256"],
        })
        response = {
            **report, "reused_revision": retry,
            "changes": compact_changes(change_summary(previous, plan), details), "timings_ms": timings_ms,
        }
        if new_terrain is not None:
            response["terrain_changes"] = terrain_summary
            response["terrain_write"] = write_report.get("terrain_write")
        if "heightfield_write" in write_report:
            response["heightfield_write"] = write_report["heightfield_write"]
        if "write_batches" in write_report:
            response["write_batches"] = write_report["write_batches"]
        return response
