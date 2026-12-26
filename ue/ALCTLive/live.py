"""Local command line for the ALCT Live editor plugin. Stdout is always JSON."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import sys
import time
import uuid


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def fresh(directory):
    try:
        s = read(directory / "state.json")
        return s if s["session"] == directory.name and abs(time.time() - s["time"]) <= 12 else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def connect(project, pid):
    home = project / "Saved" / "ALCTLive"
    for attempt in range(5):
        sessions = [(d, state) for d in home.glob(f"{pid or '*'}-*") if (state := fresh(d))]
        if sessions:
            break
        time.sleep(0.04)
    if not sessions:
        raise ValueError("No live editor heartbeat. Open this project with ALCTLive enabled or wait for loading to finish.")
    if len(sessions) != 1:
        raise ValueError("Multiple editors. Select --pid from " + ", ".join(d.name.split("-")[0] for d, _ in sessions))
    return sessions[0]


def check_id(job):
    if not re.fullmatch(r"[0-9a-f]{32}", job):
        raise ValueError("Invalid job ID")
    return job


def request(directory, req, timeout, detach=False, source=None):
    job = uuid.uuid4().hex
    if source:
        staged = directory / (job + ".incoming")
        try:
            shutil.copyfile(source, staged)
            if digest(staged) != req["after"]:
                raise ValueError("Source changed during staging")
        except Exception:
            staged.unlink(missing_ok=True)
            raise
    req = dict(req, session=directory.name, until=math.ceil(time.time() + timeout))
    data = json.dumps(req, ensure_ascii=False, allow_nan=False).encode("utf-8")
    if len(data) > 1024 * 1024:
        raise ValueError("Request exceeds 1 MiB")
    tmp = directory / (job + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, directory / (job + ".request"))
    if detach:
        return {"ok": True, "queued": True, "job": job}
    result = directory / (job + ".result")
    deadline = time.monotonic() + timeout
    try:
        while time.monotonic() < deadline:
            if result.is_file():
                return read(result)
            time.sleep(0.05)
    except KeyboardInterrupt:
        pass
    (directory / (job + ".cancel")).touch()
    return {"ok": False, "job": job, "error": "Cancellation requested. Check result before retrying. Some changes may already be applied."}


def validate(plan):
    if not isinstance(plan, dict) or not isinstance(plan.get("world"), str) or not plan["world"]:
        raise ValueError("Use the world token from list or selected")
    ops = plan.get("ops")
    if not isinstance(ops, list) or not 1 <= len(ops) <= 512:
        raise ValueError("Expected 1..512 operations")
    seen = set()
    for i, op in enumerate(ops):
        if not isinstance(op, dict) or op.get("op") not in ("move", "spawn"):
            raise ValueError(f"ops[{i}] requires move or spawn")
        spawn = op["op"] == "spawn"
        required = {"mesh", "label", "at"} if spawn else {"id", "version"}
        if not required <= op.keys() or op.keys() - required - {"op", "at", "rpy", "scale"}:
            raise ValueError(f"ops[{i}] missing or unknown fields")
        if not spawn:
            if op["id"] in seen:
                raise ValueError("Combine edits to the same actor in one move")
            seen.add(op["id"])
        for k in op.keys() & {"at", "scale", "rpy"}:
            v = op[k]
            if not isinstance(v, list) or len(v) != 3 or any(type(x) not in (int, float) or not math.isfinite(x) for x in v):
                raise ValueError(f"ops[{i}].{k} requires 3 finite numbers")
    return {"world": plan["world"], "ops": ops}


def digest(path):
    if not path.is_file() or not 256 <= path.stat().st_size <= 256 * 1024**2:
        raise ValueError(f"Expected a single mesh package (256 B to 256 MiB): {path}")
    checksum = hashlib.md5(usedforsecurity=False)
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(chunk)
    return checksum.hexdigest()


def mesh_request(project, d, state, args):
    if not state.get("mesh_update"):
        raise ValueError("This editor has the older plugin. Restart UE to enable update-mesh.")
    if args.cmd == "restore-mesh":
        reply = read(d / (args.job + ".result"))
        source = d / (args.job + ".backup")
        if not reply.get("changed") or not reply.get("ok") or digest(source) != reply["before"]:
            raise ValueError("Expected a successful mesh change with intact backup")
        package = reply["package"]
        before, after = reply["after"], reply["before"]
    else:
        package, source = args.package, args.source.resolve()
        if source.suffix.lower() != ".uasset":
            raise ValueError("Expected an editor .uasset file")
        if any(source.with_suffix(ext).exists() for ext in (".ubulk", ".uexp", ".uptnl", ".upayload")):
            raise ValueError("Split packages are unsupported")
        before, after = None, digest(source)
    if not re.fullmatch(r"/Game/(?:[\w-]+/)*[\w-]+", package):
        raise ValueError("Expected /Game/Folder/Mesh without an extension")
    content = (project / "Content").resolve()
    target = (content / (package[6:] + ".uasset")).resolve()
    if not target.is_relative_to(content):
        raise ValueError("Target outside Content")
    current = digest(target)
    if before and before != current:
        raise ValueError("Target has changed since this update. Refusing to overwrite later edits.")
    req = dict(cmd="update-mesh", world=state["world"], package=package, before=current,
               after=after, preview=args.preview, restore_of=getattr(args, "job", None))
    return request(d, req, args.timeout, args.detach, source)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--pid", type=int, help="choose between open editors")
    parser.add_argument("--timeout", type=int, choices=None, default=45)
    parser.add_argument("--detach", action="store_true", help="print job ID immediately")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for cmd in ("status", "pause", "resume", "selected", "history"):
        sub.add_parser(cmd)
    ls = sub.add_parser("list")
    update = sub.add_parser("update-mesh", help="replace one existing mesh from a trusted same-path UE package")
    update.add_argument("package")
    update.add_argument("source", type=Path)
    restore = sub.add_parser("restore-mesh", help="restore the previous mesh from this session")
    restore.add_argument("job", type=check_id)
    for action in (update, restore):
        action.add_argument("--preview", action="store_true")
    ls.add_argument("--filter", default="")
    for cmd in ("undo", "result", "cancel"):
        sub.add_parser(cmd).add_argument("job", type=check_id)
    for cmd in ("apply", "preview"):
        edit = sub.add_parser(cmd)
        edit.add_argument("plan", help="JSON file or - for stdin")
        edit.add_argument("--strict", action="store_true", help="refuse selected or changed actors")
    shot = sub.add_parser("shot")
    shot.add_argument("--eye", nargs=3, type=float, required=True)
    shot.add_argument("--aim", nargs=3, type=float, required=True)
    shot.add_argument("--fov", type=float, default=85)
    shot.add_argument("--unlit", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.timeout <= 600:
        raise ValueError("--timeout must be between 1 and 600 seconds")
    project = args.project.resolve()
    if project.suffix == ".uproject":
        project = project.parent
    d, state = connect(project, args.pid)
    cmd = args.cmd
    if cmd in ("update-mesh", "restore-mesh"):
        return mesh_request(project, d, state, args)
    req = {"cmd": cmd, "world": state["world"]}
    if cmd == "status":
        return state
    if cmd == "history":
        entries = []
        for path in sorted(d.glob("*.running"), key=lambda f: f.stat().st_mtime, reverse=True):
            item = read(path)
            if item["cmd"] not in ("apply", "undo", "update-mesh") or item.get("preview"):
                continue
            reply = path.with_suffix(".result")
            info = read(reply) if reply.exists() else {}
            entries.append(dict(job=path.stem, cmd=item["cmd"], undo_of=item.get("job") or item.get("restore_of"),
                                package=item.get("package"),
                                ok=info.get("ok"), processed=info.get("processed"), error=info.get("error")))
        return {"ok": True, "jobs": entries}
    if cmd in ("list", "selected"):
        req.update(cmd="list", selected=cmd == "selected", filter=getattr(args, "filter", ""))
    elif cmd in ("result", "cancel", "undo"):
        job = d / args.job
        done = job.with_suffix(".result")
        if cmd == "undo":
            if not done.is_file() or read(job.with_suffix(".running"))["cmd"] != "apply":
                raise ValueError("Expected a completed apply job from this session")
            req.update(job=args.job, world=read(done)["world"])
        elif done.is_file():
            info = read(done)
            if "image" in info:
                info["image"] = str(d / info["image"])
            return info
        elif not any(job.with_suffix(s).exists() for s in (".running", ".request")):
            raise ValueError("Job not found in this session")
        else:
            if cmd == "cancel":
                job.with_suffix(".cancel").touch()
            return {"job": args.job, "ok": True, "pending": True, "cancel_requested": cmd == "cancel"}
    elif cmd == "shot":
        req.update(eye=args.eye, aim=args.aim, fov=args.fov, unlit=args.unlit)
    elif cmd in ("preview", "apply"):
        plan = json.loads(sys.stdin.buffer.read().decode("utf-8-sig")) if args.plan == "-" else read(Path(args.plan))
        req.update(validate(plan))
        req["strict"] = args.strict
    reply = request(d, req, args.timeout, args.detach)
    if "image" in reply:
        reply["image"] = str(d / reply["image"])
    return reply


if __name__ == "__main__":
    try:
        response = main()
    except (OSError, ValueError, KeyError, TypeError, OverflowError) as error:
        response = {"ok": False, "error": str(error)}
    print(json.dumps(response, ensure_ascii=False, indent=2))
    sys.exit(0 if response.get("ok") else 1)
