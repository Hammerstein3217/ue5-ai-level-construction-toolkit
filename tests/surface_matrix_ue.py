"""Cold-load raycast and surface regressions in a new disposable UE project."""
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from alct.game_asset import Editor, stage_project


def run(editor):
    isolated = stage_project(editor)
    demo = ROOT / "examples/surface_construction.json"
    print(isolated.project, flush=True)

    def cli(*args):
        process = subprocess.run([sys.executable, "-m", "alct", "geometry", *args], cwd=ROOT,
                                 env={**os.environ, "ALCT_PROJECT": str(isolated.project)},
                                 encoding="utf-8", capture_output=True)
        assert process.returncode == 0, (process.stdout, process.stderr)
        return json.loads(process.stdout)["data"]

    cli("execute", "surfaces", str(demo))
    rays = [[x, y, 55, x, y, 10] for x, y in ((-12, 0), (12, 0), (0, 0), (60, 0), (60, 7))]
    rays.append([-60, 12, 25, -60, 0, 25])
    path = isolated.saved / "rays.json"
    path.write_text(json.dumps(rays), encoding="utf-8")
    for run_id in range(2):
        result = cli("raycast", "surfaces", "--file", str(path))
        (isolated.saved / f"cold-{run_id}.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(result, flush=True)
        hits = result["hits"]
        assert result["prepared_meshes"] == 3 and hits[0] is None and hits[3] is None
        for index, name, axis, target in ((1, "curved_panel", 2, 22.94), (2, "curved_panel", 2, 24.5),
                                          (4, "rounded_cover", 2, 44), (5, "curved_duct", 1, 5)):
            assert hits[index]["alias"] == name and abs(hits[index]["position_cm"][axis] - target) < .05


if __name__ == "__main__":
    run(Editor(os.environ["ALCT_PROJECT"], os.environ["ALCT_EDITOR"]))
