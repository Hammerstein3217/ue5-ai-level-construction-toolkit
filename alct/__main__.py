import argparse
import json
import os
from pathlib import Path
import sys

from .blockout import BlockoutError, SHAPES, load_json, map_path, validate_plan, vector
from .core import validate, road_bounds, affected
from .design import NEAR
from .editor import Editor, read_path
from .game_asset import ACTIONS as ASSET_ACTIONS
from .geometry import KINDS, OPS, GeometryDocument, ray_points


def read(path):
    return load_json(sys.stdin.buffer) if path == "-" else read_path(path)


def blockout_parser(subcommands):
    parser = subcommands.add_parser("blockout", help="AGLS parameterized blockout revisions")
    parser.add_argument("--project", default=os.environ.get("ALCT_PROJECT"))
    parser.add_argument("--editor", default=os.environ.get("ALCT_EDITOR"))
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("validate", "preview", "apply", "verify", "quality"):
        command = commands.add_parser(action)
        command.add_argument("file", help="Plan JSON file, or - for stdin")
        command.add_argument("--checks", required=action == "quality", help="Contact, level and clearance samples JSON")
        if action in ("preview", "apply"):
            command.add_argument("--details", action="store_true", help="Include every change ID")
        if action == "apply":
            command.add_argument("--expect", required=True, help="preview_token for the exact plan and base")
    inspect = commands.add_parser("inspect")
    inspect.add_argument("map", help="Saved /Game/... long map package name")
    inspect.add_argument("--offset", type=int, default=0)
    inspect.add_argument("--limit", type=int, default=12)
    inspect.add_argument("--bounds-cm", nargs=6, type=float, metavar="COORD",
                         help="Filter by min X Y Z and max X Y Z")
    commands.add_parser("probe", help="Run the optional compiled C++ probe in a transient world")


def run_blockout(args):
    if args.action == "probe":
        return Editor(args.project or default_project(), args.editor).run("probe", native_plugin=True)
    if args.action == "inspect":
        if not (0 <= args.offset and 1 <= args.limit <= 30):
            raise BlockoutError("INVALID_PAGE", "Offset must be nonnegative and limit between 1 and 30.")
        box = args.bounds_cm
        if box is not None and (
            not vector(box, 6, -1e9, 1e9) or any(lo > hi for lo, hi in zip(box[:3], box[3:]))
        ):
            raise BlockoutError("INVALID_BOUNDS", "Pass finite min X Y Z followed by max X Y Z.")
        editor = Editor(args.project or default_project(), args.editor)
        if not editor.level_file(args.map).is_file():
            raise BlockoutError("MAP_NOT_FOUND", args.map)
        return editor.run("inspect", map=args.map, offset=args.offset, limit=args.limit, bounds_cm=box)
    plan = validate_plan(read(args.file))
    quality = None
    if args.checks:
        from .quality import evaluate_checks

        quality = evaluate_checks(plan, read(args.checks))
        if args.action == "quality":
            return quality
        if not quality["passed"]:
            failed = next(row for row in quality["checks"] if not row["passed"])
            raise BlockoutError("QUALITY_CHECK_FAILED", "Geometry samples failed. Run blockout quality for details.", failed["id"])
    if plan.get("backend") == "geometry" and args.action in {"preview", "apply"}:
        raise BlockoutError("UNSUPPORTED_CAPABILITY", "Write geometry revisions through geometry execute.")
    if args.action == "validate":
        return {"map": map_path(plan), "actor_count": len(plan["objects"]), **({"quality": quality} if quality else {})}
    editor = Editor(args.project or default_project(), args.editor)
    if args.action == "preview":
        return editor.preview(plan, args.details)
    if args.action == "apply":
        return editor.apply(plan, args.expect, args.details)
    return editor.verify(plan)


def default_project():
    return Path(__file__).resolve().parents[3] / "AGLS.uproject"


def geometry_parser(subcommands):
    parser = subcommands.add_parser("geometry", help="Versioned geometry editing in Unreal")
    parser.add_argument("--project", default=os.environ.get("ALCT_PROJECT"))
    parser.add_argument("--editor", default=os.environ.get("ALCT_EDITOR"))
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("execute", "query", "history", "undo", "redo", "migrate", "raycast"):
        command = commands.add_parser(action)
        command.add_argument("document")
        if action == "execute":
            command.add_argument("file", help="Operation batch JSON file or - for stdin")
            command.add_argument("--preview", action="store_true")
        elif action in {"undo", "redo", "migrate"}:
            command.add_argument("--expect-revision", type=int, required=True)
            command.add_argument("--request-id", required=True)
        elif action == "raycast":
            command.add_argument("points", nargs="*", type=float, metavar="CM")
            command.add_argument("--file", help="JSON array of up to 32 rays with six coordinates each")
            command.add_argument("--revision", type=int)
        else:
            command.add_argument("--offset", type=int, default=0)
            command.add_argument("--limit", type=int, default=12)
            if action == "query":
                command.add_argument("--revision", type=int)
                selection = command.add_mutually_exclusive_group()
                selection.add_argument("--id")
                selection.add_argument("--definition")
                selection.add_argument("--terrain", action="store_true")
                selection.add_argument("--terrain-at", nargs=2, type=float, metavar="CM")


def run_geometry(args):
    editor = Editor(args.project or default_project(), args.editor)
    document = GeometryDocument(editor, args.document)
    if args.action == "execute":
        return document.execute(read(args.file), args.preview)
    if args.action in {"undo", "redo", "migrate"}:
        batch = {"schema_version": "2.0", "ops": [{"op": args.action}],
                 "expected_revision": args.expect_revision, "request_id": args.request_id}
        return document.execute(batch, navigate=args.action)
    if args.action == "raycast":
        if args.file and args.points:
            raise BlockoutError("INVALID_GEOMETRY", "Pass a ray file or one set of coordinates.")
        values = read(args.file) if args.file else [args.points]
        if not isinstance(values, list) or not 1 <= len(values) <= 32:
            raise BlockoutError("INVALID_GEOMETRY", "Provide 1 to 32 rays.")
        rays = [dict(zip(("start_cm", "end_cm"), ray_points(points))) for points in values]
        with editor.apply_lock():
            head = document.entry(args.revision)
            document.assert_package(head)
            report = editor.run("geometry_raycast", map=head["map"], rays=rays)
            document.assert_package(head)
        aliases = {obj["uuid"]: name for name, obj in head["content"]["objects"].items()}
        for hit in report["hits"]:
            if hit is not None and hit["object_id"] in aliases:
                hit["alias"] = aliases[hit["object_id"]]
        hits = {"hits": report["hits"]} if args.file else {"hit": report["hits"][0]}
        return {"revision": head["revision"], "source": report["source"],
                "prepared_meshes": report.get("prepared_meshes"), **hits}
    if args.offset < 0 or not 1 <= args.limit <= 30:
        raise BlockoutError("INVALID_PAGE", "Offset must be nonnegative and limit between 1 and 30.")
    if args.action == "history":
        return document.history(args.offset, args.limit)
    return document.query(args.revision, args.id, args.offset, args.limit, args.terrain, args.definition, args.terrain_at)


def main():
    parser = argparse.ArgumentParser(prog="alct")
    subcommands = parser.add_subparsers(dest="command", required=True)
    capabilities = subcommands.add_parser("capabilities")
    capabilities.add_argument("--geometry-only", action="store_true", help="List Geometry 2.0 without optional catalogs")
    from .reference_cli import register
    register(subcommands)
    asset = subcommands.add_parser("asset", help="Publish a standalone PBR Static Mesh from ALCT geometry")
    asset.add_argument("action", choices=ASSET_ACTIONS)
    asset.add_argument("file", type=Path, help="Game asset recipe JSON, paths relative to this file")
    asset.add_argument("--quality", choices=("standard", "hero"), help="Override the recipe's asset quality")
    asset.add_argument("--reviewed", help="Token from asset graybox after inspecting the source views")
    asset.add_argument("--review-note", help="Observed silhouette, depth, openings and remaining uncertainties")
    asset.add_argument("--project", default=os.environ.get("ALCT_PROJECT"))
    asset.add_argument("--editor", default=os.environ.get("ALCT_EDITOR"))
    for command in ("validate", "road-bounds"):
        subcommands.add_parser(command).add_argument("file")
    diff = subcommands.add_parser("diff")
    diff.add_argument("old")
    diff.add_argument("new")
    photo = subcommands.add_parser("photo-prop", help="Experimental paired-side photo prop for Unreal")
    photo.add_argument("brief", help="JSON file describing the two references and game-art scale")
    photo.add_argument("--project", default=os.environ.get("ALCT_PROJECT"))
    photo.add_argument("--editor", default=os.environ.get("ALCT_EDITOR"))
    detail = subcommands.add_parser("detail", help="Generate editable graybox assemblies at centimeter scale")
    detail_commands = detail.add_subparsers(dest="action", required=True)
    detail_commands.add_parser("list", help="List available assemblies and dimension parameters")
    detail_build = detail_commands.add_parser("build", help="Export an operation batch for geometry execute")
    detail_build.add_argument("file", help="JSON array of kit placements, or - for stdin")
    detail_build.add_argument("--expect-revision", type=int, required=True)
    detail_build.add_argument("--request-id", required=True)
    terrain = subcommands.add_parser("heightmap", help="Generate or import a native 16-bit R16 base")
    terrain_commands = terrain.add_subparsers(dest="action", required=True)
    generated = terrain_commands.add_parser("generate", help="Generate an R16 heightfield from control heights")
    generated.add_argument("recipe", help="Terrain recipe JSON file, or - for stdin")
    generated.add_argument("--output", type=Path, help="Also write the little-endian R16 file")
    imported = terrain_commands.add_parser("import", help="Read an existing little-endian R16 file")
    imported.add_argument("file", type=Path)
    imported.add_argument("--quads", type=int, nargs=2, required=True)
    imported.add_argument("--origin-cm", type=float, nargs=3, required=True)
    imported.add_argument("--cell-cm", type=float, required=True)
    level_heightmap = terrain_commands.add_parser("read-level", help="Read the saved native Landscape from a level")
    level_heightmap.add_argument("map", help="Saved /Game/... long map package name")
    level_heightmap.add_argument("--project", default=os.environ.get("ALCT_PROJECT"))
    level_heightmap.add_argument("--editor", default=os.environ.get("ALCT_EDITOR"))
    blockout_parser(subcommands)
    geometry_parser(subcommands)
    args = parser.parse_args()
    result = {"ok": False, "data": {}, "warnings": [], "errors": []}
    try:
        if args.command == "capabilities":
            data = {"geometry": {"schema": "2.0", "commands": ["execute", "query", "history", "undo", "redo", "migrate", "raycast"],
                                 "operations": list(OPS), "shapes": list(SHAPES) + sorted(KINDS),
                                 "persistence": "one shared UE map per project and independent source revisions",
                                 "undo_mode": "revision snapshots",
                                 "collision": "static complex mesh, UE visibility raycast",
                                 "mesh_limits": {"vertices": None, "triangles": None},
                                 "game_asset": {"command": "asset", "actions": ASSET_ACTIONS,
                                                "reference": {"command":"reference",
                                                              "actions":["discover","extract","analyze","check"],
                                                              "guide":"docs/reference-workflow.md",
                                                              "schema":"schema/reference-1.0.json"},
                                                "quality": ["standard", "hero"], "default_quality": "standard",
                                                "inferred_hero_uses": list(NEAR),
                                                "design_guide": "docs/asset-design.md",
                                                "surface_guide": "docs/surface-construction.md",
                                                "graybox": "Review raw UE geometry before planned Hero builds.",
                                                "hero": "Blender retopology, UV check, high-to-low Cycles PBR baking and render review",
                                                "schema": "schema/game-asset-1.0.json", "guide": "docs/game-assets.md"}}}
            if not args.geometry_only:
                from .detail_kits import catalogue

                data.update({
                    "commands": ["capabilities", "geometry", "asset", "reference", "blockout", "validate", "road-bounds", "diff", "photo-prop", "detail", "heightmap"],
                    "detail_kits": catalogue(),
                    "heightmap": {"format": "r16 little-endian", "height_step_cm": 1,
                                  "horizontal_spacing_cm": [25, 1000], "max_vertices_per_axis": 505,
                                  "manual_edit_layer": "ALCT_Manual"},
                    "photo_prop": {"experimental": True, "inputs": "two opposing side photos and game-art scale"},
                    "ue_bridge": True,
                    "apply": True,
                    "blockout": {
                        "commands": ["validate", "preview", "inspect", "apply", "verify", "probe", "quality"],
                        "quality_checks": ["contact", "level", "clearance"],
                        "backend": "UE 5.8 AGLS Windows commandlet",
                        "shapes": list(SHAPES),
                        "object_features": ["three_axis_rotation", "extrusion_holes", "attachments", "material_override",
                                            "profile_loft", "profile_recesses"],
                        "terrain": ["native_landscape", "camp_plateaus", "grade_constrained_roads"],
                        "scope": "new non-partitioned ALCT map per revision",
                    },
                    "level_plan_apply": False,
                })
            result.update(ok=True, data=data)
        elif args.command == "blockout":
            data = run_blockout(args)
            result.update(ok=data["passed"] if args.action == "quality" else True, data=data)
        elif args.command == "geometry":
            result.update(ok=True, data=run_geometry(args))
        elif args.command == "reference":
            from .reference_cli import run
            data = run(args, default_project())
            result.update(ok=data.get("passed", True), data=data)
        elif args.command == "asset":
            from .game_asset import publish

            editor = Editor(args.project or default_project(), args.editor)
            result.update(ok=True, data=publish(editor, args.file.resolve(), args.action, quality=args.quality,
                                               reviewed=args.reviewed, review_note=args.review_note))
        elif args.command == "detail":
            from .detail_kits import catalogue, operation_batch

            data = (catalogue() if args.action == "list" else
                    operation_batch(read(args.file), args.expect_revision, args.request_id))
            result.update(ok=True, data=data)
        elif args.command == "heightmap":
            from .heightfield import GRID_SIZES, generate, import_r16

            report={}
            if args.action == "generate":
                source, raw = generate(read(args.recipe))
                if args.output:
                    with args.output.open("xb") as stream:
                        stream.write(raw)
            elif args.action == "read-level":
                editor=Editor(args.project or default_project(),args.editor)
                report=editor.read_landscape(args.map)
                source=report.pop("heightfield")
            else:
                if any(size not in GRID_SIZES for size in args.quads) or (
                    args.file.stat().st_size != 2 * (args.quads[0]+1) * (args.quads[1]+1)
                ):
                    raise BlockoutError("INVALID_HEIGHTFIELD", "R16 file size does not match the specified ALCT grid.")
                source = import_r16(args.file.read_bytes(), args.quads, args.origin_cm, args.cell_cm)
            result.update(ok=True, data={**report,"heightfield": source, "terrain_create": {
                "op": "terrain.create", **{key: value for key, value in source.items() if key != "patches"}}})
        elif args.command == "photo-prop":
            from .photo_prop import build

            editor = Editor(args.project or default_project(), args.editor)
            result.update(ok=True, data=build(Path(args.brief).resolve(), editor))
        else:
            plans = [read(args.old), read(args.new)] if args.command == "diff" else [read(args.file)]
            errors = [error for plan in plans for error in validate(plan)]
            if errors:
                result["errors"] = errors
            elif args.command == "validate":
                result["ok"] = True
            else:
                data = road_bounds(plans[0]) if args.command == "road-bounds" else affected(*plans)
                result.update(ok=True, data=data)
    except BlockoutError as exc:
        result["errors"] = [exc.details]
    except (OSError, ValueError, TypeError, KeyError) as exc:
        result["errors"] = [{"code": "INPUT_ERROR", "message": str(exc)}]
    payload = json.dumps(result, ensure_ascii=False, allow_nan=False) + "\n"
    sys.stdout.buffer.write(payload.encode("utf-8"))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
