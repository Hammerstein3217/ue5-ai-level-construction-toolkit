"""Publish reviewed snapshots through ALCT's existing commit and reload workflow."""

import os

from alct.blockout import GEOMETRY_MAP, BlockoutError, change_summary, digest
from alct.editor import read_path, write_json
from alct.evaluator import ENGINE_VERSION
from alct.geometry import compiled
from alct.workspace import GeometryWorkspace

from .design import combine_review
from .model import compile_layout
from .review import check


class Builder:
    def __init__(self, editor, metrics=None, profile=None):
        self.editor = editor
        self.metrics = metrics
        self.profile = profile

    def audit_path(self, source_hash):
        return self.editor.saved / "paper_layout" / "audits" / f"{source_hash}.json"

    def record_audit(self, report):
        path = self.audit_path(digest(report["layout"]))
        path.parent.mkdir(parents=True, exist_ok=True)
        write_json(path, report["review"]["design_review"])

    def review(self, layout):
        result = check(layout, self.metrics, self.profile)
        path = self.audit_path(result["source_sha256"])
        return combine_review(result, read_path(path) if path.is_file() else None)

    def preview(self, layout, package, mode):
        return self.prepare(layout, package, mode)[0]

    def prepare(self, layout, package, mode):
        if mode not in {"shared", "new", "existing"} or (mode == "shared") != (package == GEOMETRY_MAP):
            raise BlockoutError("INVALID_TARGET", "请选择共用、新建或写入已有 Level，并与目标路径对应。")
        # UE package paths are case-insensitive even on case-sensitive developer machines.
        if package.lower() == GEOMETRY_MAP.lower() and package != GEOMETRY_MAP:
            raise BlockoutError("INVALID_TARGET", "共用 Level 路径使用固定拼写。")
        custom = package != GEOMETRY_MAP
        parent = self.editor.saved / "paper_layout" / "levels" / digest(package.lower())[:24] if custom else None
        workspace = GeometryWorkspace(self.editor, package, parent)
        document = "paper_" + layout["id"]
        if workspace.journal.is_file():
            pending = read_path(workspace.journal)
            if pending["document"] != document or pending["batch"].get("layout_sha256") != digest(layout):
                raise BlockoutError("PENDING_COMMIT", "请使用之前确认的布局重试未完成的提交。")
        state = workspace.state()
        if not workspace.journal.is_file():
            workspace.assert_current(state)
        if mode == "new" and state["package_sha256"] is not None:
            raise BlockoutError("MAP_EXISTS", "目标关卡已存在。请选择现有关卡模式或使用新路径。")
        if mode == "existing" and state["package_sha256"] is None:
            raise BlockoutError("MAP_NOT_FOUND", "目标关卡不存在。")
        review = self.review(layout)
        if not review["passed"]:
            raise BlockoutError("REVIEW_FAILED", "布局需通过纸面审查才可施工。")
        record = state["documents"].get("geo_" + document)
        revision = record["revision"] if record else 0
        directory = workspace.index.parent / document
        head = read_path(directory / f"revision_{revision:03d}.json") if revision else None
        previous = compiled(document, revision, head["content"]) if head else None
        if head and digest(previous) != record["plan_sha256"]:
            raise BlockoutError("STALE_STATE", "布局几何源与关卡索引不一致。")
        if revision >= 999:
            raise BlockoutError("BUDGET_EXCEEDED", "当前布局已达到修订上限。")
        content, plan = compile_layout(layout, revision+1)
        changes = change_summary(previous, plan)
        preview = {"map": package, "mode": mode, "revision": revision+1, "layout_sha256": digest(layout),
                   "base_sha256": state["package_sha256"], "score": review["score"],
                   "changes": {key: len(value) for key, value in changes.items()}}
        if "design_review" in review:
            preview["design_review_sha256"] = digest(review["design_review"])
        preview["approval"] = digest(preview)
        return preview, (workspace, state, document, directory, head, content, previous, plan)

    def commit(self, layout, package, mode, confirmation, *, progress=lambda phase: None):
        progress("prepare")
        with self.editor.apply_lock():
            preview, data = self.prepare(layout, package, mode)
            workspace, state, document, directory, head, content, previous, plan = data
            if confirmation != preview["approval"]:
                raise BlockoutError("STALE_APPROVAL", "布局或磁盘关卡已变化，请重新预览和确认。")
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
            sources = (head["source_revisions"][:head["cursor"]+1] if head else [0]) + [revision]
            entry = {**result, "request_sha256": digest(batch), "content": content, "cursor": len(sources)-1,
                     "source_revisions": sources, "generator_version": ENGINE_VERSION, "result": result,
                     "layout": layout}
            return workspace.commit(document, entry, plan, previous, state, batch, None, progress=progress)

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
        target = self.editor.saved / "paper_layout" / "drafts" / f"{layout['id']}.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        write_json(target, layout)
        return str(target)
