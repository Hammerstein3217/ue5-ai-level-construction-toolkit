"""Publish reviewed snapshots through ALCT's existing commit and reload workflow."""

import os

from alct.blockout import GEOMETRY_MAP, BlockoutError, change_summary, digest, object_write_batches
from alct.editor import read_path, write_json
from alct.evaluator import ENGINE_VERSION
from alct.geometry import compiled
from alct.reconcile import apply_overrides, extract_cluster_sources, merge_overrides
from alct.workspace import GeometryWorkspace

from .city_planner import snapshot_key
from .design import combine_review
from .model import compile_layout, identifier
from .review import check
from .ue_cluster import cluster


class Builder:
    def __init__(self, editor, metrics=None, profile=None):
        self.editor = editor
        self.metrics = metrics
        self.profile = profile

    def audit_path(self, source_hash):
        return self.editor.saved / "paper_layout" / "audits" / f"{source_hash}.json"

    def record_audit(self, report):
        layout = report["layout"]
        path = self.audit_path(digest(layout))
        path.parent.mkdir(parents=True, exist_ok=True)
        write_json(path, report["review"]["design_review"])
        if "city_plan" in report["review"]:
            self.record_city_plan(layout, report["review"]["city_plan"])

    def city_plan_path(self, source_hash):
        return self.editor.saved / "paper_layout" / "city_plans" / f"{source_hash}.json"

    def record_city_plan(self, layout, report):
        path = self.city_plan_path(snapshot_key(layout))
        path.parent.mkdir(parents=True, exist_ok=True)
        write_json(path, report)

    def review(self, layout):
        result = check(layout, self.metrics, self.profile)
        source_hash = result["source_sha256"]
        path = self.audit_path(source_hash)
        plan = self.city_plan_path(snapshot_key(layout))
        if plan.is_file():
            result["city_plan"] = read_path(plan)
        return combine_review(result, read_path(path) if path.is_file() else None)

    def build_profile(self, layout):
        explicit = layout.get("ue_build_profile")
        if explicit is not None:
            return explicit
        path = self.editor.saved / "paper_layout" / "build_profiles.json"
        if not path.is_file():
            return "auto"
        profiles = read_path(path)
        if not isinstance(profiles, dict):
            raise BlockoutError("INVALID_BUILD_PROFILE", "Paper Layout 构建配置必须按布局 ID 映射。")
        profile = profiles.get(layout["id"], "auto")
        if profile not in ("auto", "individual", "clustered"):
            raise BlockoutError("INVALID_BUILD_PROFILE", "Paper Layout 构建配置不受支持。")
        return profile

    def preview(self, layout, package, mode):
        return self.prepare(layout, package, mode)[0]

    def prepare(self, layout, package, mode):
        if mode not in {"shared", "new", "existing", "replace"} or (mode == "shared") != (package == GEOMETRY_MAP):
            raise BlockoutError("INVALID_TARGET", "请选择与目标路径对应的共用、新建、更新或覆盖模式。")
        replacing = mode == "replace"
        # UE package paths are case-insensitive even on case-sensitive developer machines.
        if package.lower() == GEOMETRY_MAP.lower() and package != GEOMETRY_MAP:
            raise BlockoutError("INVALID_TARGET", "共用 Level 路径使用固定拼写。")
        custom = package != GEOMETRY_MAP
        parent = self.editor.saved / "paper_layout" / "levels" / digest(package.lower())[:24] if custom else None
        workspace = GeometryWorkspace(self.editor, package, parent)
        document = "paper_" + layout["id"]
        pending = read_path(workspace.journal) if workspace.journal.is_file() else None
        if pending:
            pending_replacing = bool((pending["batch"].get("reconcile") or {}).get("replace"))
            if (pending["document"] != document or pending["batch"].get("layout_sha256") != digest(layout)
                    or replacing != pending_replacing):
                raise BlockoutError("PENDING_COMMIT", "请使用之前确认的布局重试未完成的提交。")
        state = workspace.state()
        if mode == "new" and state["package_sha256"] is not None:
            raise BlockoutError("MAP_EXISTS", "目标关卡已存在。请选择现有关卡模式或使用新路径。")
        if ((mode == "existing" and state["package_sha256"] is None)
                or (replacing and not workspace.package.is_file())):
            raise BlockoutError("MAP_NOT_FOUND", "目标关卡不存在。")
        if replacing and not state["documents"]:
            raise BlockoutError("INVALID_TARGET", "覆盖模式用于有 Paper Layout 构建记录的关卡。")
        record = state["documents"].get("geo_" + document)
        revision = record["revision"] if record else 0
        directory = workspace.index.parent / document
        head = read_path(directory / f"revision_{revision:03d}.json") if revision else None
        previous = compiled(document, revision, head["content"]) if head else None
        if head and digest(previous) != record["plan_sha256"]:
            raise BlockoutError("STALE_STATE", "布局几何源与关卡索引不一致。")
        if replacing and head is None:
            history = sorted(directory.glob("revision_[0-9][0-9][0-9].json"))
            if history:
                head = read_path(history[-1])
                revision = head["revision"]
        if revision >= 999:
            raise BlockoutError("BUDGET_EXCEEDED", "当前布局已达到修订上限。")
        rebase = pending["batch"].get("reconcile") if pending else None
        terrain_edits = pending["batch"].get("terrain_edits") if pending else None
        current_hash = workspace.package_hash()
        proposed_heightfield = layout.get("heightfield")
        previous_heightfield = (previous or {}).get("heightfield", {})
        layered = "heightmap_r16" in previous_heightfield
        if replacing:
            rebase = rebase or {"base_sha256": current_hash, "replace": True}
            previous = None
        elif not pending and current_hash != state["package_sha256"]:
            if not (custom and mode == "existing" and previous and current_hash):
                if mode == "existing" and current_hash and state["documents"] and previous is None:
                    raise BlockoutError("LAYOUT_MISMATCH", "当前草案与目标关卡的施工记录不同。需要整关替换时，请选择「覆盖已有 Level」。")
                workspace.assert_current(state)
            inspection = self.editor.run(
                "inspect_paper_changes", map=package, plan=previous, base_sha256=current_hash,
                workspace={name: row["plan_sha256"] for name, row in state["documents"].items()},
                **({"native_plugin": True, "terrain_proposed": proposed_heightfield} if layered else {}),
            )
            if workspace.package_hash() != current_hash:
                raise BlockoutError("STALE_STATE", "关卡在读取手工修改时变化，请重新预览。")
            rebase = {"base_sha256": current_hash, "inspection": inspection}
            terrain_edits = inspection.get("terrain_edits")
        elif not pending and layered and current_hash and proposed_heightfield != previous_heightfield:
            terrain_edits = workspace.inspect_heightfield(state, previous, proposed_heightfield, current_hash)
        observed = rebase["inspection"]["overrides"] if rebase and not replacing else {}
        overrides = {} if replacing else merge_overrides(head.get("manual_edits", {}) if head else {}, observed)
        if observed:
            actual_source = apply_overrides(head["content"], observed)
            previous = compiled(document, revision, actual_source)
        content, plan = compile_layout(layout, revision+1)
        source_count = len(content["objects"])
        if overrides:
            content = extract_cluster_sources(content, head["content"], overrides)
        performance = None
        baked, packed = {}, []
        if any(s.get("single_actor") for s in layout["structures"]):
            from alct.assets.paper import compact
            content, plan, baked, packed = compact(layout,content,revision+1,overrides)
        profile = self.build_profile(layout)
        box_batches = profile == "clustered" or (profile == "auto" and len(plan["objects"]) >= 500)
        if box_batches or (profile != "individual" and layout.get("ue_actor_groups")):
            clustered_content, clustered_plan, estimate = cluster(layout, content, revision+1, overrides,
                                                                  combine_boxes=box_batches)
            if estimate["actor_reduction"] or estimate.get("actor_groups"):
                content, plan, performance = clustered_content, clustered_plan, estimate
                performance["source_actors"] = source_count
        if overrides:
            content = apply_overrides(content, overrides, previous=head["content"])
            plan = compiled(document, revision+1, content)
            if performance:
                performance["ue_actors"] = len(plan["objects"])
                performance["actor_reduction"] = performance["source_actors"] - len(plan["objects"])
        if packed:
            performance = performance or {"geometry_clusters":0}
            performance.update(source_actors=source_count,ue_actors=len(plan["objects"]),
                               actor_reduction=source_count-len(plan["objects"]),packed=packed,
                               unique_packed_meshes=len(baked))
        if not replacing:
            workspace.check_heightfield(plan, state)
        changes = change_summary(previous, plan)
        # Compilation and target-state checks above determine buildability. An optional
        # review (including a damaged on-disk audit) must not prevent a valid build.
        try:
            review = self.review(layout)
        except (BlockoutError, ValueError, TypeError, KeyError, OSError):
            review = {"score": None}
        preview = {"map": package, "mode": mode, "revision": revision+1, "layout_sha256": digest(layout),
                   "base_sha256": rebase["base_sha256"] if rebase else state["package_sha256"], "score": review["score"],
                   "changes": {key: len(value) for key, value in changes.items()}}
        if replacing:
            preview["replacement"] = {"previous_layouts": sorted(n.removeprefix("geo_paper_") for n in state["documents"]),
                                      "backup_directory": str(workspace.index.parent / "replacement_backups")}
        elif rebase:
            preview["manual_edits"] = {
                "moved": sum(row is not None for row in observed.values()),
                "deleted": sum(row is None for row in observed.values()),
                "duplicates": len(rebase["inspection"]["duplicates"]),
                "external_preserved": rebase["inspection"]["external_actors"],
            }
            preview["reconciliation_sha256"] = digest(rebase["inspection"])
        if "heightfield" in plan or (previous and "heightfield" in previous):
            preview["heightfield_changed"] = plan.get("heightfield") != (previous or {}).get("heightfield")
        if terrain_edits is not None:
            preview["terrain_edits"] = terrain_edits
        if "design_review" in review:
            preview["design_review_sha256"] = digest(review["design_review"])
        if performance:
            preview["performance"] = performance
            preview["optimized_plan_sha256"] = digest(plan)
        preview["approval"] = digest({k:v for k,v in preview.items() if k not in {"score","design_review_sha256"}})
        preview["write_batches"] = [len(batch) for batch in object_write_batches(plan, changes)]
        return preview, (workspace, state, document, directory, head, content, previous, plan, rebase, overrides, baked)

    def commit(self, layout, package, mode, confirmation, *, progress=lambda phase: None):
        progress("prepare")
        with self.editor.apply_lock():
            preview, data = self.prepare(layout, package, mode)
            workspace, state, document, directory, head, content, previous, plan, rebase, overrides, baked = data
            if confirmation != preview["approval"]:
                raise BlockoutError("STALE_APPROVAL", "布局或磁盘关卡已变化，请重新预览和确认。")
            if preview.get("terrain_edits", {}).get("overlap_vertices"):
                raise BlockoutError("TERRAIN_MANUAL_OVERLAP", "更新与手工雕刻区重叠。缩小或移动修改范围以保留原标高。")
            if preview.get("terrain_edits",{}).get("stale_manual_snapshot"):
                raise BlockoutError("TERRAIN_MANUAL_SNAPSHOT_CHANGED", "关卡中的手工地形和草案快照不同。请先重新读取该关卡。")
            workspace.recover_completed()
            if state != workspace.state():
                raise BlockoutError("STALE_APPROVAL", "已恢复上次提交，请重新预览。")
            if workspace.package.exists():
                self.check_editor(package)
            directory.mkdir(parents=True, exist_ok=True)
            revision = preview["revision"]
            result = {"request_id": "paper-" + confirmation[:20], "revision": revision, "map": package,
                      "source_sha256": digest(content), "changes": preview["changes"], "score": preview["score"]}
            batch = {"layout_sha256": preview["layout_sha256"], "approval": confirmation}
            if rebase:
                batch["reconcile"] = rebase
                if mode == "replace":
                    result["replacement"] = preview["replacement"]
                else:
                    result["manual_edits"] = preview["manual_edits"]
            if "terrain_edits" in preview:
                batch["terrain_edits"] = result["terrain_edits"] = preview["terrain_edits"]
            sources = (head["source_revisions"][:head["cursor"]+1] if head else [0]) + [revision]
            entry = {**result, "request_sha256": digest(batch), "content": content, "cursor": len(sources)-1,
                     "source_revisions": sources, "generator_version": ENGINE_VERSION, "result": result,
                     "layout": layout, "manual_edits": overrides}
            if baked:
                self.editor.run("bake_assemblies", meshes=baked)
            return workspace.commit(document, entry, plan, previous, state, batch, None, progress=progress, rebase=rebase)

    def check_editor(self, package):
        # The foreground editor writes AGLS.log. Background ALCT jobs use private logs.
        log = self.editor.project.parent / "Saved" / "Logs" / (self.editor.project.stem + ".log")
        if os.name != "nt" or not log.is_file():
            return
        with log.open("rb") as stream:
            stream.seek(max(0, log.stat().st_size - 2_000_000))
            lines = stream.read().decode("utf-8", errors="replace").splitlines()
        if any("Log file closed" in line for line in lines[-12:]):
            return
        current = next((line for line in reversed(lines) if "Cmd: MAP LOAD FILE=" in line), "")
        filename = self.editor.level_file(package).as_posix().lower()
        if filename in current.replace("\\", "/").lower():
            raise BlockoutError("MAP_IN_USE", "该关卡仍在 UE 编辑器中打开。请保存并切走后重新预览。")

    def save(self, layout):
        compile_layout(layout)
        target = self.draft_path(layout["id"])
        target.parent.mkdir(parents=True, exist_ok=True)
        write_json(target, layout)
        return str(target)

    def draft_path(self, ident):
        if not identifier(ident):
            raise BlockoutError("INVALID_DRAFT_ID", "草案 ID 无效。")
        return self.editor.saved / "paper_layout" / "drafts" / f"{ident}.json"

    def load_draft(self, ident):
        path = self.draft_path(ident)
        if not path.is_file() or path.is_symlink() or path.resolve().parent != path.parent.resolve():
            raise BlockoutError("DRAFT_NOT_FOUND", "找不到已保存的草案。")
        try:
            layout = read_path(path)
        except FileNotFoundError as error:
            raise BlockoutError("DRAFT_NOT_FOUND", "找不到已保存的草案。") from error
        except (OSError, ValueError) as error:
            raise BlockoutError("INVALID_DRAFT", "无法读取草案 JSON。") from error
        if (not isinstance(layout, dict) or layout.get("id") != ident or layout.get("schema_version") != "1.0"
                or not isinstance(layout.get("title"), str) or not layout["title"].strip()
                or not all(isinstance(layout.get(key), list) for key in ("regions", "connections", "routes", "structures"))):
            raise BlockoutError("INVALID_DRAFT", "该文件不是已保存的 Paper Layout 草案。")
        return layout

    def list_drafts(self):
        directory = self.editor.saved / "paper_layout" / "drafts"
        drafts = []
        for path in directory.glob("*.json"):
            try:
                layout = self.load_draft(path.stem)
                modified = path.stat().st_mtime
            except (BlockoutError, OSError):
                continue
            drafts.append({"id": layout["id"], "title": layout["title"], "modified": modified})
        return sorted(drafts, key=lambda row: (-row["modified"], row["id"]))
