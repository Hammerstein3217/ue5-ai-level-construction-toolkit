"""Read-only import of saved UE levels and verified Paper build sources."""

from alct.blockout import ASSET_PATH, GEOMETRY_MAP, BlockoutError, digest
from alct.editor import read_path, file_hash
from alct.workspace import GeometryWorkspace
from .model import identifier


def workspace(editor, package):
    root = None if package == GEOMETRY_MAP else editor.saved / "paper_layout" / "levels" / digest(package.lower())[:24]
    return GeometryWorkspace(editor, package, root)


def documents(space):
    if not space.index.is_file():
        return {}
    return {name.removeprefix("geo_paper_"): row for name, row in space.state()["documents"].items()
            if name.startswith("geo_paper_") and identifier(name.removeprefix("geo_paper_"))}


def list_levels(editor):
    content = editor.project.parent / "Content"
    result = []
    for path in sorted(content.rglob("*.umap")):
        package = "/Game/" + path.relative_to(content).with_suffix("").as_posix()
        try:
            editor.saved_level_file(package)
        except BlockoutError:
            continue
        ids = sorted(documents(workspace(editor, package))) if ASSET_PATH.fullmatch(package) else []
        result.append({"map": package, "documents": ids})
    return result


def read_level(editor, package, document=None):
    path = editor.saved_level_file(package)
    if not path.is_file():
        raise BlockoutError("MAP_NOT_FOUND", "关卡文件不存在。")
    fingerprint = file_hash(path)
    if document is None:
        result = editor.run("inspect", map=package, bounds_cm=None, offset=0, limit=2**31-1)
        result = {"snapshot": {**result, "format": "alct.level-actors.v1", "package_sha256": fingerprint}}
    else:
        space = workspace(editor, package)
        row = documents(space).get(document)
        if not row:
            raise BlockoutError("NO_SOURCE", "所选关卡没有这份 Paper Layout 构建记录。")
        revision = row["revision"]
        record = read_path(space.index.parent / ("paper_" + document) / f"revision_{revision:03d}.json")
        layout = record["layout"]
        if record["map"].lower() != package.lower() or layout["id"] != document or record["revision"] != revision:
            raise BlockoutError("INVALID_SOURCE", "布局构建记录与关卡不匹配。")
        result = {"layout": layout, "revision": revision, "changed": space.state()["package_sha256"] != fingerprint,
                  "manual_edits": bool(record.get("manual_edits"))}
    if not path.is_file() or file_hash(path) != fingerprint:
        raise BlockoutError("STALE_STATE", "读取期间关卡已变化，请重新打开。")
    return result
