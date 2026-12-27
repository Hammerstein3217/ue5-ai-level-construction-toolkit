"""Publish a Paper Layout or select a saved draft in the running desktop studio."""

import argparse
import json
from pathlib import Path
import time
import uuid
from urllib.request import ProxyHandler, Request, build_opener
from urllib.error import HTTPError

from alct.editor import read_path, write_json
from alct.game_asset import ACTIONS as ASSET_ACTIONS
from .desktop import workbench_url
from .model import identifier


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("publish").add_argument("layout", type=Path)
    actions.add_parser("show").add_argument("draft")
    actions.add_parser("status")
    actions.add_parser("asset-publish", help="发布可复用的 ALCT 构件资产").add_argument("spec", type=Path)
    actions.add_parser("asset-add", help="加入工程静态网格").add_argument("path")
    actions.add_parser("asset-list", help="列出工程资产库")
    asset = actions.add_parser("asset", help="发布和验证可打包的 PBR 静态网格")
    asset.add_argument("step", choices=ASSET_ACTIONS)
    asset.add_argument("recipe", type=Path)
    asset.add_argument("--quality", choices=("standard", "hero"), help="高精度 hero 档使用 Blender 后台精修和烘焙")
    asset.add_argument("--reviewed", help="本轮灰模验收返回的令牌")
    asset.add_argument("--review-note", help="核对灰模后的观察结果与局限")
    args = parser.parse_args()
    cfg = read_path(args.config)
    project = Path(cfg["project"])
    if args.action == "asset":
        from alct.blockout import BlockoutError
        from alct.editor import Editor
        from alct.game_asset import publish

        try:
            data = publish(Editor(project, cfg["editor"]), args.recipe.resolve(), args.step,
                           quality=args.quality, reviewed=args.reviewed, review_note=args.review_note)
        except (BlockoutError, OSError, ValueError, TypeError, KeyError) as exc:
            parser.exit(1, str(exc) + "\n")
        print(json.dumps(data, ensure_ascii=False))
        return
    folder = project.parent / "Saved/ALCT/Desktop"
    if args.action == "status":
        path = folder / "session.json"
        state = read_path(path) if path.is_file() else {}
        print(json.dumps({**state, "online": path.is_file() and time.time()-path.stat().st_mtime < 15}, ensure_ascii=False))
        return
    origin = workbench_url(project, Path(cfg["editor"]), cfg["port"]).rstrip("/")
    client = build_opener(ProxyHandler({}))
    with client.open(origin + "/api/start") as response:
        headers = {"X-ALCT-Key": json.load(response)["key"], "Origin": origin, "Content-Type": "application/json"}
    if args.action.startswith("asset-"):
        def call(path, body=None):
            data = None if body is None else json.dumps(body, allow_nan=False).encode()
            with client.open(Request(origin + path, data=data, headers=headers)) as response:
                return json.load(response)
        try:
            if args.action == "asset-publish":
                result = call("/api/library/publish", {"asset": read_path(args.spec)})
            elif args.action == "asset-add":
                result = call("/api/library/project", {"path": args.path})
                while True:
                    job = call("/api/job/" + result["job"])
                    if job["status"] == "done":
                        result = job["result"]
                        break
                    if job["status"] == "failed":
                        parser.exit(1, job["error"]["message"] + "\n")
                    time.sleep(.5)
            else:
                result = call("/api/library/list", {})
        except HTTPError as exc:
            parser.exit(1, exc.read().decode("utf8") + "\n")
        print(json.dumps(result, ensure_ascii=False))
        return
    if args.action == "publish":
        layout = read_path(args.layout)
        data = json.dumps({"layout": layout}, ensure_ascii=False, allow_nan=False).encode()
        request = Request(origin + "/api/save", data=data, headers=headers)
        draft = layout["id"]
    else:
        draft = args.draft
        if not identifier(draft):
            parser.error("无效的草案 ID")
        request = Request(origin + "/api/drafts/" + draft, headers=headers)
    try:
        with client.open(request) as response:
            json.load(response)
    except HTTPError as exc:
        parser.exit(1, exc.read().decode("utf-8", errors="replace")+"\n")
    write_json(folder / "display.json", {"draft": draft, "request": uuid.uuid4().hex})
    print(json.dumps({"action": args.action, "draft": draft}, ensure_ascii=False))


if __name__ == "__main__":
    main()
