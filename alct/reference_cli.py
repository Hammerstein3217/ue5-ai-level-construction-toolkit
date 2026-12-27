"""Small offline-first reference tools. Only discover --online can contact an index."""

import os
from pathlib import Path


def register(commands):
    group = commands.add_parser("reference", help="Identify, measure and compare visual reference evidence")
    actions = group.add_subparsers(dest="action", required=True)
    discover = actions.add_parser("discover", help="Plan identity and component research")
    discover.add_argument("file", type=Path, help="Study JSON or a brief with subject and optional parts/gaps")
    discover.add_argument(
        "--online", action="store_true", help="Query Commons for candidate images using public terms"
    )
    discover.add_argument("--limit", type=int, default=6)
    extract = actions.add_parser("extract", help="Measure the foreground of an image or crop")
    extract.add_argument("file", type=Path)
    extract.add_argument("--channel", choices=("dark", "light", "alpha"), default="dark")
    extract.add_argument("--roi", nargs=4, type=int, metavar=("LEFT", "TOP", "RIGHT", "BOTTOM"))
    extract.add_argument("--threshold", type=int)
    extract.add_argument("--min-area", type=int, default=1)
    extract.add_argument("--mask", type=Path, help="Save a new foreground inspection PNG")
    analyze = actions.add_parser("analyze", help="Measure images, derive decisions and freeze targets")
    analyze.add_argument("file", type=Path)
    check = actions.add_parser("check", help="Recheck a UE source.json or Hero mesh.json without rendering")
    check.add_argument("file", type=Path, help="Game asset recipe with design.reference")
    check.add_argument("--project", default=os.environ.get("ALCT_PROJECT"))
    check.add_argument("--mesh", required=True, type=Path)
    check.add_argument("--output", required=True, type=Path, help="New folder for reference.json and overlays")


def run(args, project):
    from . import reference
    from .editor import Editor, read_path

    if args.action == "discover":
        return reference.discover(read_path(args.file), online=args.online, limit=args.limit)
    if args.action == "extract":
        from .reference_image import extract, write_png

        params = {k: v for k, v in vars(args).items() if k in reference.SAMPLE and v is not None}
        w, h, mask, features = extract(args.file, params)
        if args.mask:
            reference.require(not args.mask.exists() and not args.mask.is_symlink(), "Choose a new mask path.")
            pixels = bytes(mask).translate(bytes([0, 255] + [0] * 254))
            rgb = bytearray(w * h * 3)
            for i in range(3):
                rgb[i::3] = pixels
            write_png(args.mask, w, h, rgb)
        return {"width": w, "height": h, "features": features}
    if args.action == "analyze":
        return reference.analyze(args.file)
    from .game_asset import prepare

    job, _, _ = prepare(Editor(args.project or project, None), args.file.resolve())
    reference.require("reference_context" in job, "A studied recipe with design.reference is required.")
    parts = read_path(args.mesh)["parts"]
    args.output.mkdir(parents=True, exist_ok=False)
    report = reference.evaluate(job, parts, args.output, "recheck")
    return dict(**report, report=str(args.output.resolve() / "reference.json"))
