"""Loopback web workbench. Run with python -m alct_layout."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import secrets
import subprocess
from threading import Lock
from urllib.parse import urlsplit

from alct.blockout import GEOMETRY_MAP, BlockoutError, canonical, load_json
from alct.editor import Editor, read_path
from alct.heightfield import GRID_SIZES, MAX_CELL_CM, MIN_CELL_CM, encode_heightmap, terrain_source, visible_heights

from .author import author, refine_selected, review_city
from alct.assets.decision import LEGACY, MODES, STYLES
from .build import Builder
from .design import AGLS
from .graybox import layout_terrain, read_level_terrain
from .model import compile_layout
from .scene import scene
from .library import AssetLibrary
from .task_profiles import DEFAULT_TASK_PROFILE, get_task_profile, task_profile_options


ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "alct_layout" / "ui"
ASSETS = {"/assets": ("assets.html","text/html"), "/assets.js": ("assets.js","text/javascript"), "/assets.css": ("assets.css","text/css"), "/": ("index.html", "text/html"), "/style.css": ("style.css", "text/css"),
          "/transform.js": ("transform.js", "text/javascript"), "/app.js": ("app.js", "text/javascript"), "/viewport.js": ("viewport.js", "text/javascript")}
AGLS_PAWN = "/Game/AdvancedLocomotionV4/Blueprints/CharacterLogic/ALS_AnimMan_CharacterBP"
BUILD_STAGES = {
    "prepare": (1, "正在核对已确认的布局与目标 Level"),
    "apply": (2, "正在启动 UE、生成构件并保存关卡"),
    "verify": (3, "正在重新载入关卡并核对构件"),
    "finalize": (4, "正在保存 ALCT 的可编辑布局数据"),
}


def project_metrics(editor):
    root = editor.project.parent
    before = root / "Blockout" / "preflight_result.json"
    timing = root / "Saved" / "ForestChurch" / "r002_pie_east.json"
    if not before.is_file() or not timing.is_file():
        return None
    environment, run = read_path(before), read_path(timing)
    if (Path(environment.get("project", "")).resolve() != editor.project
            or environment.get("status") != "passed" or run.get("status") != "reached_destination"):
        return None
    player = environment["default_pawn"]
    return {"source": "AGLS 角色蓝图检查与森林 R002 东线 PIE",
            "capsule_diameter_cm": player["capsule_radius_cm"]*2, "capsule_height_cm": player["capsule_half_height_cm"]*2,
            "step_cm": player["max_step_height_cm"], "slope_deg": player["walkable_floor_angle_degrees"],
            "speed_cm_s": run["median_moving_speed_cm_s"], "width_margin_cm": 90, "height_margin_cm": 45}


class OfflineWorkspace:
    """Only a folder for local drafts, audits and the generated asset library."""
    project = executable = None

    def __init__(self, root):
        self.saved = Path(root).expanduser().resolve()


class Workbench(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port, editor):
        super().__init__(("127.0.0.1", port), Handler)
        self.editor = editor
        self.demo = read_path(ROOT / "examples/paper_layout.json")
        self.library = AssetLibrary(editor, self.demo)
        self.offline = isinstance(editor, OfflineWorkspace)
        self.metrics = None if self.offline else project_metrics(editor)
        self.profile = AGLS if self.metrics and (editor.project.parent / "AGLS_关卡Layout标准尺寸.md").is_file() else None
        self.builder = Builder(editor, self.metrics, self.profile)
        self.key = secrets.token_urlsafe(32)
        self.origin = f"http://127.0.0.1:{self.server_port}"
        self.jobs = {}
        self.job_lock = Lock()
        self.pool = ThreadPoolExecutor(max_workers=2)

    def enqueue(self, action, *, message="开始处理", steps=None):
        token = secrets.token_urlsafe(16)
        with self.job_lock:
            if sum(x["status"] == "running" for x in self.jobs.values()) >= 2:
                raise BlockoutError("BUSY", "已有两个任务在运行，请等待完成。")
            for key, job in list(self.jobs.items())[:-14]:
                if job["status"] != "running":
                    del self.jobs[key]
            state = {"status": "running", "message": message}
            if steps is not None:
                state.update(step=1, steps=steps)
            self.jobs[token] = state

        def update(**values):
            with self.job_lock:
                self.jobs[token].update(values)

        def execute():
            try:
                result = action(lambda message, **values: update(message=message, **values))
            except (BlockoutError, ValueError, TypeError, KeyError, OSError, subprocess.SubprocessError) as error:
                detail = error.details if isinstance(error, BlockoutError) else {"code": "FAILED", "message": str(error)}
                update(status="failed", error=detail)
            except Exception:
                update(status="failed", error={"code": "INTERNAL", "message": "工作台执行失败。请检查运行日志。"})
                raise
            else:
                update(status="done", result=result)

        self.pool.submit(execute)
        return {"job": token}


class Handler(BaseHTTPRequestHandler):
    def send(self, code, payload, kind="application/json"):
        body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8") if kind == "application/json" else payload
        self.send_response(code)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(body)

    def local(self):
        return self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"

    def do_GET(self):
        if not self.local():
            self.send(403, {"error": "Use the workbench's 127.0.0.1 address."})
            return
        path = urlsplit(self.path).path
        if path in ASSETS:
            name, mime = ASSETS[path]
            self.send(200, (UI / name).read_bytes(), mime)
        elif path.startswith("/api/library/card/"):
            if self.headers.get("Sec-Fetch-Site") not in {"same-origin", "none"} and self.headers.get("X-ALCT-Key") != self.server.key:
                self.send(403, {"error":"请从本地资产库打开。"})
                return
            try:
                self.send(200,self.server.library.card(path.removeprefix("/api/library/card/")),"image/png")
            except (BlockoutError, OSError):
                self.send(404, {"error":"找不到资产缩略图。"})
        elif path == "/api/workbench":
            from alct.detail_kits import catalogue

            with self.server.job_lock:
                jobs = sum(job["status"] == "running" for job in self.server.jobs.values())
            self.send(200, {"active_jobs": jobs, "offline": self.server.offline, "graybox": True, "manual_reconcile": not self.server.offline, "quality_checks": True,
                            "wall_junctions": True, "desktop_instance": {"project": str(self.server.editor.project),
                                "source": str(ROOT), "editor": str(self.server.editor.executable)},
                            **task_profile_options(),
                            "detail_kits": catalogue(), "heightmap": {"format": "r16", "height_step_cm": 1,
                                "max_vertices_per_axis": GRID_SIZES[-1] + 1,
                                "horizontal_spacing_cm": [MIN_CELL_CM, MAX_CELL_CM], "manual_edit_layer": "ALCT_Manual",
                                "level_readback": not self.server.offline}})
        elif path == "/api/start":
            self.send(200, {"key": self.server.key, "offline": self.server.offline,
                            "project": "本地草案" if self.server.offline else self.server.editor.project.stem,
                            "example": self.server.demo, "metrics": self.server.metrics,
                            **task_profile_options(),
                            "pawn_path": AGLS_PAWN if not self.server.offline and (self.server.editor.project.parent / "Content"
                                                     / (AGLS_PAWN.removeprefix("/Game/") + ".uasset")).is_file()
                            else "", "shared": GEOMETRY_MAP})
        elif path == "/api/drafts" or path.startswith("/api/drafts/"):
            if self.headers.get("X-ALCT-Key") != self.server.key:
                self.send(403, {"error": {"message": "请从本地工作台打开草案。"}})
                return
            builder = self.server.builder
            try:
                result = ({"drafts": builder.list_drafts()} if path == "/api/drafts"
                          else {"layout": builder.load_draft(path.removeprefix("/api/drafts/"))})
            except BlockoutError as error:
                code = 404 if error.details["code"] == "DRAFT_NOT_FOUND" else 400
                self.send(code, {"error": error.details})
            else:
                self.send(200, result)
        elif path.startswith("/api/job/") and self.headers.get("X-ALCT-Key") == self.server.key:
            with self.server.job_lock:
                state = dict(self.server.jobs.get(path.removeprefix("/api/job/"), {}))
            self.send(200 if state else 404, state)
        elif path == "/favicon.ico":
            self.send(204, b"", "image/x-icon")
        else:
            self.send(404, {"error": {"message": "入口不存在。"}})

    def do_POST(self):
        if not self.local() or self.headers.get("Origin") != self.server.origin or self.headers.get("X-ALCT-Key") != self.server.key:
            self.send(403, {"error": {"message": "请从本地工作台发起操作。"}})
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 15_000_000:
                raise BlockoutError("INPUT_LIMIT", "输入数据超出工作台大小限制。")
            if self.headers.get_content_type() != "application/json":
                raise BlockoutError("INPUT_TYPE", "请输入 JSON。")
            data = load_json(io.BytesIO(self.rfile.read(size)))
            if not isinstance(data, dict):
                raise BlockoutError("INVALID_INPUT", "请求需要 JSON 对象。")
            result = self.action(urlsplit(self.path).path, data)
        except (BlockoutError, ValueError, TypeError, KeyError, OSError) as exc:
            detail = exc.details if isinstance(exc, BlockoutError) else {"code": "INVALID_INPUT", "message": str(exc)}
            self.send(400, {"error": detail})
        else:
            self.send(200, result)

    def action(self, path, data):
        builder = self.server.builder
        library = self.server.library
        if self.server.offline and path in {"/api/library/window", "/api/library/project", "/api/levels",
                "/api/levels/read", "/api/terrain/read-level", "/api/preview", "/api/metrics", "/api/build"}:
            raise BlockoutError("OFFLINE_MODE", "离线模式仅处理草案，请连接 UE 工程后再操作。")
        if path == "/api/library/window":
            import subprocess
            exe = self.server.editor.saved / "Desktop" / "ALCTAssets.exe"
            if not exe.is_file():
                raise BlockoutError("MISSING_ASSET_WINDOW","请运行工作台安装脚本，以安装独立资产库窗口。")
            subprocess.Popen([str(exe)],cwd=exe.parent)
            return {"opened":True}
        if path == "/api/library/list":
            return {"assets": library.catalogue()}
        if path == "/api/library/project":
            return self.server.enqueue(lambda progress: library.project_mesh(data["path"]), message="正在读取 UE 静态网格")
        if path == "/api/library/publish":
            return library.generated(data["asset"])
        if path == "/api/library/place-instance":
            return library.place_instance(data["asset"], data["region"], data["position"], data.get("known_meshes", []))
        if path == "/api/library/place":
            return library.place(data["layout"], data["asset"], data["region"], data["position"])
        if path == "/api/levels":
            from .level_io import list_levels
            return {"levels": list_levels(self.server.editor)}
        if path == "/api/levels/read":
            from .level_io import read_level
            return self.server.enqueue(lambda progress: read_level(self.server.editor, data["map"], data.get("document")),
                                       message="正在读取所选关卡")
        if path == "/api/review":
            return builder.review(data["layout"])
        if path == "/api/scene":
            return scene(data["layout"], library)
        if path == "/api/detail-kits":
            from alct.detail_kits import expand_detail_kits

            layout = expand_detail_kits(data["layout"], data["detail_kits"])
            compile_layout(layout)
            return {"layout": layout}
        if path == "/api/terrain":
            layout = layout_terrain(data["layout"], recipe=data.get("recipe"), source=data.get("source"),
                                    patches=data.get("patches"))
            compile_layout(layout)
            source = layout["heightfield"]
            return {"layout": layout, "grid": {key: source[key] for key in ("quads", "cell_cm", "origin_cm")}}
        if path == "/api/terrain/read-level":
            def read_saved_terrain(progress):
                progress("读取已保存关卡的 Landscape 与雕刻层")
                result=self.server.editor.read_landscape(data["map"])
                layout=read_level_terrain(data["layout"],result.pop("heightfield"))
                compile_layout(layout)
                return {**result,"layout":layout}
            return self.server.enqueue(read_saved_terrain,message="准备读取关卡地形")
        if path == "/api/terrain/compose":
            source=terrain_source(data["heightfield"])
            return {"heightmap_r16":encode_heightmap(visible_heights(canonical(source)))}
        if path == "/api/save":
            layout = data["layout"]
            return {"path": builder.save(layout), "url": "/?draft=" + layout["id"]}
        if path == "/api/building-patch":
            from .graybox import merge_building
            layout = merge_building(data["layout"], data["patch"])
            return {"layout": layout, "review": builder.review(layout)}
        if path == "/api/preview":
            return builder.preview(data["layout"], data["map"], data["mode"])
        if path == "/api/export-prop":
            from alct.assets.cli import download
            from alct.assets.paper import pack_structure
            layout = data["layout"]
            content,_ = compile_layout(layout)
            row = next((s for s in layout["structures"] if s["id"]==data["structure"]),None)
            if not row:
                raise BlockoutError("INVALID_LAYOUT","找不到要导出的结构。")
            return download(pack_structure(row,content),layout.get("design_choice"),row)
        if path in {"/api/author", "/api/city-plan", "/api/refine", "/api/design-prop"}:
            if "detail_kits" in data:
                raise BlockoutError("EXPLICIT_DETAIL_REQUIRED", "请通过 /api/detail-kits 主动添加已选构件。")
            task_profile = data.get("task_profile")
            if "task_profile" in data:
                get_task_profile(task_profile)
            metric = data.get("metrics") or self.server.metrics
            if metric and self.server.metrics:
                for key in ("capsule_diameter_cm", "capsule_height_cm", "step_cm", "slope_deg"):
                    if abs(metric[key] - self.server.metrics[key]) > .1:
                        raise BlockoutError("PROJECT_METRIC", f"{key} 与现有 AGLS 角色尺度不符。")
            scene_style = data.get("scene_style","auto")
            detail_level = data.get("detail_level","auto")
            if (not isinstance(detail_level,str) or detail_level not in {*MODES,*LEGACY,"auto"} or
                    not isinstance(scene_style,str) or scene_style not in {*STYLES,"auto"}):
                raise BlockoutError("INVALID_DETAIL_LEVEL","场景风格或生成模式无效。")
            if path == "/api/design-prop":
                from alct.assets.cli import download, generated
                def design_prop(progress):
                    return download(*generated(data.get("brief",""),data.get("style_context"),
                        detail_level,scene_style,reference=data.get("attachment"),progress=progress))
                return self.server.enqueue(design_prop,message="评估场景风格和单件资产精度")
            if path == "/api/refine":
                return self.server.enqueue(lambda progress: refine_selected(
                    data.get("brief", ""), data.get("attachment"), data.get("current"), data.get("structure"),
                    metric, progress, profile=self.server.profile, scene_style=scene_style))
            if path == "/api/city-plan":
                current = data["current"]
                if not isinstance(current, dict):
                    raise BlockoutError("INVALID_LAYOUT", "请选择要审查的城市草案。")
                task = get_task_profile(task_profile or current.get("task_profile", DEFAULT_TASK_PROFILE))
                if not task.get("city_planning"):
                    raise BlockoutError("INVALID_TASK_PROFILE", "规划审查需要城市街区任务配置。")

                def plan(progress):
                    report = review_city(data.get("brief", ""), data.get("attachment"),
                                         metric or current.get("metrics"), current, progress, profile=self.server.profile)
                    builder.record_city_plan(current, report)
                    return {"city_plan": report}

                return self.server.enqueue(plan, message="准备城市规划审查")


            def generate(progress):
                result = author(data["brief"], data.get("attachment"), metric, data.get("current"),
                                progress, profile=self.server.profile, task_profile=task_profile,
                                detail_level=detail_level,scene_style=scene_style,style_context=data.get("style_context"))
                builder.record_audit(result)
                return result
            return self.server.enqueue(generate)
        if path == "/api/metrics":
            return self.server.enqueue(lambda progress: self.server.editor.run("paper_metrics", pawn_path=data["pawn_path"]))
        if path == "/api/build":
            def commit(update):
                def report(phase):
                    step, message = BUILD_STAGES[phase]
                    update(message, step=step)
                return builder.commit(data["layout"], data["map"], data["mode"], data["approval"], progress=report)
            return self.server.enqueue(commit, message=BUILD_STAGES["prepare"][1], steps=len(BUILD_STAGES))
        raise BlockoutError("UNKNOWN_ACTION", "工作台入口不存在。")


def main():
    parser = argparse.ArgumentParser(description="ALCT Paper Layout workbench")
    parser.add_argument("--project", default=os.environ.get("ALCT_PROJECT") or ROOT.parents[1] / "AGLS.uproject")
    parser.add_argument("--editor", default=os.environ.get("ALCT_EDITOR"))
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--offline", action="store_true", help="Preview and edit without UE or a project")
    parser.add_argument("--drafts-root", default="~/.alct/offline", help="Offline workspace directory")
    args = parser.parse_args()
    workspace = OfflineWorkspace(args.drafts_root) if args.offline else Editor(args.project, args.editor)
    app = Workbench(args.port, workspace)
    print(app.origin, flush=True)
    try:
        app.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.server_close()
        app.pool.shutdown()


if __name__ == "__main__":
    main()
