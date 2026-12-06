"""Commit geometry documents into one project map under the project apply lock."""

import os
from pathlib import Path
import shutil
import tempfile
from time import perf_counter

from .blockout import GEOMETRY_MAP, BlockoutError, change_summary, compact_changes, digest
from .editor import file_hash, read_path, write_json


class GeometryWorkspace:
    def __init__(self, editor, package=GEOMETRY_MAP, root=None):
        self.editor = editor
        root = root if root is not None else editor.saved / "geometry"
        self.map = package
        self.index = root / "workspace.json"
        self.journal = root / "workspace-pending.json"
        self.backup = root / "workspace-before.bin"
        self.package = editor.level_file(package)

    def state(self):
        if self.index.is_file():
            return read_path(self.index)
        if self.map != GEOMETRY_MAP and self.journal.is_file():
            return read_path(self.journal)["before"]
        base = self.package_hash() if self.map != GEOMETRY_MAP else None
        return {"package_sha256": base, "documents": {}}

    def package_hash(self):
        return file_hash(self.package) if self.package.is_file() else None

    def assert_current(self, state):
        if self.package_hash() != state["package_sha256"]:
            raise BlockoutError("EXTERNAL_EDIT", f"{self.map} changed or is missing. Inspect it before editing.")

    def check_heightfield(self, plan, state):
        if "heightfield" in plan and any(info["heightfield"] for name, info in state["documents"].items()
                                         if name != plan["plan_id"]):
            raise BlockoutError("UNSUPPORTED_CAPABILITY", "The shared level supports one ALCT Landscape.")

    def inspect_heightfield(self, state, previous, proposed, current_hash):
        others = []
        if self.map == GEOMETRY_MAP and current_hash != state["package_sha256"]:
            from .geometry import compiled

            for name, row in state["documents"].items():
                if name == previous["plan_id"]:
                    continue
                document = name.removeprefix("geo_")
                revision = row["revision"]
                snapshot = read_path(self.index.parent / document / f"revision_{revision:03d}.json")
                plan = compiled(document, revision, snapshot["content"])
                if digest(plan) != row["plan_sha256"]:
                    raise BlockoutError("STALE_STATE", f"The source revision for {document} differs from the shared map index.")
                others.append(plan)
        return self.editor.run(
            "inspect_heightfield_changes", native_plugin=True, map=self.map, plan=previous,
            terrain_proposed=proposed, base_sha256=current_hash,
            workspace={name: row["plan_sha256"] for name, row in state["documents"].items()},
            other_plans=others,
        )

    def recover_completed(self):
        if self.journal.is_file():
            pending = read_path(self.journal)
            if "entry" in pending:
                self.finish(pending)

    def finish(self, pending):
        entry = pending["entry"]
        if self.package_hash() != entry["package_sha256"]:
            raise BlockoutError("EXTERNAL_EDIT", "The shared map changed while finalizing a verified commit.")
        stored = self.state()
        if stored not in (pending["before"], pending["after"]):
            raise BlockoutError("STALE_STATE", "The shared map index changed during commit.")
        directory = self.index.parent / pending["document"]
        path = directory / f'revision_{entry["revision"]:03d}.json'
        if path.is_file() and read_path(path) != entry:
            raise BlockoutError("STALE_STATE", "The source revision changed during commit.")
        write_json(path, entry)
        write_json(self.index, pending["after"])
        self.clean()

    def clean(self):
        self.journal.unlink(missing_ok=True)
        self.backup.unlink(missing_ok=True)

    def restore(self, pending):
        old = pending.get("base_sha256", pending["before"]["package_sha256"])
        current = self.package_hash()
        if current == old:
            self.clean()
        elif current is not None and current == pending.get("written_sha256"):
            if old is None:
                self.package.unlink()
            else:
                if not self.backup.is_file() or file_hash(self.backup) != old:
                    raise BlockoutError("RECOVERY_REQUIRED", "The backup of the shared map failed its fingerprint check.")
                with tempfile.NamedTemporaryFile(dir=self.package.parent, suffix=".tmp", delete=False) as handle:
                    temporary = Path(handle.name)
                try:
                    shutil.copyfile(self.backup, temporary)
                    if self.package_hash() != current:
                        raise BlockoutError("EXTERNAL_EDIT", "The shared map changed while rolling back.")
                    os.replace(temporary, self.package)
                finally:
                    temporary.unlink(missing_ok=True)
            self.clean()

    def commit(self, document, entry, plan, previous, state, batch, navigate, *, progress=lambda phase: None,
               rebase=None):
        records = state["documents"]
        members = {name: info["plan_sha256"] for name, info in records.items()}
        owner = plan["plan_id"]
        replacing = bool(rebase and rebase.get("replace"))
        before = rebase["base_sha256"] if rebase else state["package_sha256"]
        pending = read_path(self.journal) if self.journal.is_file() else None
        if pending and (pending["document"], pending["request_sha256"], pending["before"]) != (
            document, entry["request_sha256"], state
        ):
            raise BlockoutError("PENDING_COMMIT", "Retry the unfinished geometry request before editing the shared map.")
        if replacing:
            directory = self.index.parent / "replacement_backups" / entry["request_sha256"][:24]
            saved_package = directory / self.package.name
            entry["result"]["replacement"]["backup_package"] = str(saved_package)
        if not pending:
            if self.package_hash() != before:
                raise BlockoutError("EXTERNAL_EDIT", f"{self.map} changed or is missing. Inspect it before editing.")
            if before is not None:
                shutil.copyfile(self.package, self.backup)
                if file_hash(self.backup) != before:
                    raise BlockoutError("STALE_STATE", "The shared map changed while backing it up.")
            if replacing:
                directory.mkdir(parents=True, exist_ok=True)
                if not saved_package.is_file():
                    staged_package = saved_package.with_suffix(".tmp")
                    shutil.copyfile(self.backup, staged_package)
                    os.replace(staged_package, saved_package)
                if file_hash(saved_package) != before:
                    raise BlockoutError("RECOVERY_REQUIRED", "覆盖前的关卡备份与预览版本不同。")
                write_json(directory / "workspace.json", state)
            pending = {"document": document, "request_sha256": entry["request_sha256"], "before": state,
                       "batch": batch, "navigate": navigate}
            if rebase:
                pending["base_sha256"] = before
            write_json(self.journal, pending)

        if replacing and (not saved_package.is_file() or file_hash(saved_package) != before):
            raise BlockoutError("RECOVERY_REQUIRED", "覆盖前的关卡备份缺失或与预览版本不同。")
        actual = self.package_hash()
        retry = actual != before
        if retry and (actual is None or actual != pending.get("written_sha256")):
            raise BlockoutError("EXTERNAL_EDIT", "The shared map changed during an unfinished commit.")
        timings = {}
        undo_plan = previous if owner in records and not replacing else None
        native = "heightfield" in plan or (undo_plan is not None and "heightfield" in undo_plan)
        target = {"workspace_map": self.map} if self.map != GEOMETRY_MAP else {}
        try:
            if not retry:
                progress("apply")
                started = perf_counter()
                write_result = self.editor.run(
                    "apply", native_plugin=native, plan=plan, previous=undo_plan, base_sha256=before,
                    workspace=members, **target,
                    **({"reconcile": rebase["inspection"]} if rebase and "inspection" in rebase else {}),
                    **({"replace_paper": True} if replacing else {}),
                )
                pending["written_sha256"] = write_result.pop("package_sha256")
                pending["write_report"] = write_result
                write_json(self.journal, pending)
                timings["submit_and_save"] = round(1000 * (perf_counter() - started))
            sha = pending.get("written_sha256", actual)
            if not sha or self.package_hash() != sha:
                raise BlockoutError("EXTERNAL_EDIT", "The shared map changed before verification.")
            progress("verify")
            started = perf_counter()
            members = {owner: digest(plan)} if replacing else {**members, owner: digest(plan)}
            verification = self.editor.run("verify", native_plugin=native, plan=plan, workspace=members, **target)
            accepted = verification.get("heightfield", {}).get("manual_sha1")
            imported=pending.get("write_report",{}).get("heightfield_write",{})
            expected=(pending["batch"].get("terrain_edits",{}).get("manual_sha1") or
                      (imported.get("manual_sha1") if imported.get("mode")=="native_r16_import" else None))
            if expected:
                if accepted != expected:
                    raise BlockoutError("TERRAIN_MANUAL_LAYER_CHANGED", "Saved UE manual height samples differ from preview.")
            if self.package_hash() != sha:
                raise BlockoutError("EXTERNAL_EDIT", "The shared map changed during verification.")
            timings["reload_and_verify"] = round(1000 * (perf_counter() - started))
        except Exception:
            self.restore(pending)
            raise

        progress("finalize")
        verification.update(package_sha256=sha, reused_revision=retry, timings_ms=timings,
                            changes=compact_changes(change_summary(undo_plan, plan)))
        write_report = pending.get("write_report", {})
        verification.update({key: write_report[key] for key in ("heightfield_write", "write_batches") if key in write_report})
        entry = {**entry, "package_sha256": sha}
        entry["result"]["verification"] = verification
        entry["verification"] = verification
        new_record = {"revision": plan["revision"], "plan_sha256": members[owner], "heightfield": "heightfield" in plan}
        after = {"package_sha256": sha, "documents": {owner: new_record} if replacing else {**records, owner: new_record}}
        pending.update(entry=entry, after=after)
        write_json(self.journal, pending)
        self.finish(pending)
        return entry["result"]
