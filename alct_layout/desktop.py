"""Windows desktop entry point for the project-local workbench."""

import argparse
import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import build_opener, ProxyHandler

from .__main__ import ROOT


def workbench_url(project, editor, port):
    origin = f"http://127.0.0.1:{port}"
    opener = build_opener(ProxyHandler({}))

    def running():
        try:
            with opener.open(origin + "/api/workbench", timeout=1) as response:
                data = json.load(response)
        except (URLError, OSError, ValueError):
            return False
        if not isinstance(data, dict) or data.get("desktop_instance") != {
                "project": str(project), "source": str(ROOT), "editor": str(editor)}:
            raise RuntimeError(f"端口 {port} 已由其他工作台或程序使用。")
        return True

    if not running():
        logs = project.parent / "Saved" / "ALCT"
        logs.mkdir(parents=True, exist_ok=True)
        log = logs / f"workbench-{port}.log"
        with log.open("ab") as output:
            child = subprocess.Popen(
                [str(Path(sys.executable).with_name("python.exe")), "-u", "-m", "alct_layout",
                 "--project", str(project), "--editor", str(editor), "--port", str(port)],
                cwd=ROOT, stdin=subprocess.DEVNULL, stdout=output, stderr=output,
                creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP)
        for _ in range(80):
            if running():
                break
            if child.poll() is not None:
                raise RuntimeError(f"启动失败，请查看 {log}")
            time.sleep(.15)
        else:
            raise RuntimeError(f"工作台尚未就绪，请查看 {log}")
    return origin + "/"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--editor", required=True, type=Path)
    parser.add_argument("--port", type=int, default=8768)
    parser.add_argument("--service-only", action="store_true")
    args = parser.parse_args()
    try:
        if args.service_only:
            print(workbench_url(args.project.resolve(), args.editor.resolve(), args.port), flush=True)
            return
        exe = args.project.resolve().parent / "Saved/ALCT/Desktop/ALCTStudio.exe"
        if not exe.is_file():
            raise RuntimeError("请先为此工程运行 Install-WorkbenchShortcut.ps1。")
        subprocess.Popen([str(exe)])
    except Exception as error:
        if args.service_only:
            raise SystemExit(str(error))
        ctypes.windll.user32.MessageBoxW(None, str(error), "ALCT Paper Layout", 0x10)


if __name__ == "__main__":
    main()
