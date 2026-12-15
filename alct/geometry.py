"""Versioned geometry operations over the existing UE revision writer."""

from copy import deepcopy
from functools import lru_cache
import json
import re
from time import perf_counter
import uuid

from .blockout import GEOMETRY_MAP, BlockoutError, canonical, change_summary, digest, fields, validate_plan, vector
from .editor import file_hash, read_path
from .evaluator import ENGINE_VERSION, KINDS, evaluate
from .heightfield import edit as edit_heightfield
from .heightfield import sample as sample_heightfield
from .mesh_data import split_face, valid_shell
from .workspace import GeometryWorkspace


ALIAS = re.compile(r"[a-z][a-z0-9_]{0,43}")
REQUEST_ID = re.compile(r"[A-Za-z0-9_.-]{1,80}")
UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
POSE = {"location_cm", "yaw_deg", "pitch_deg", "roll_deg", "parent", "material_path", "color_hex", "outliner"}
OPS = {
    "shape.define": ({"id", "shape"}, set()),
    "shape.patch": ({"target", "scope", "set"}, set()),
    "object.create": ({"id", "definition", "location_cm"}, POSE - {"location_cm"}),
    "object.instance": ({"id", "source", "location_cm"}, POSE - {"location_cm"}),
    "object.transform": ({"target", "set"}, set()),
    "object.delete": ({"target"}, set()),
    "mesh.move_vertices": ({"target", "shape_sha256", "indices", "delta_cm"}, set()),
    "mesh.split_face": ({"target", "shape_sha256", "index"}, set()),
    "terrain.create": ({"origin_cm", "quads", "cell_cm", "base_cm"}, {"material_path", "heightmap_r16", "manual_heightmap_r16"}),
    "terrain.replace_base": ({"heightmap_r16"}, set()),
    "terrain.patch": ({"mode", "bounds", "value_cm"}, {"falloff_cells"}),
}


def fail(message, code="INVALID_GEOMETRY", ident=None):
    raise BlockoutError(code, message, ident)


def alias(value):
    if not isinstance(value, str) or not ALIAS.fullmatch(value):
        fail("Expected a lowercase ASCII alias of up to 44 characters.")
    return value


def lookup(rows, name):
    if alias(name) not in rows:
        fail(f"No source entry for {name}.", "MISSING_REFERENCE", name)
    return rows[name]


def object_alias(objects, reference):
    if isinstance(reference, str) and UUID.fullmatch(reference):
        for name, obj in objects.items():
            if obj["uuid"] == reference:
                return name
        fail(f"No source entry for {reference}.", "MISSING_REFERENCE", reference)
    lookup(objects, reference)
    return reference


def blank():
    return {"definitions": {}, "objects": {}}


def stable_id(document, name):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"alct:geometry:{document}:{name}"))


def validate_request(batch):
    if not fields(batch, {"schema_version", "request_id", "expected_revision", "ops"}):
        fail("Expected schema_version, request_id, expected_revision and ops.")
    if batch["schema_version"] != "2.0":
        fail("Expected geometry operation schema 2.0.", "UNSUPPORTED_SCHEMA")
    if not isinstance(batch["request_id"], str) or not REQUEST_ID.fullmatch(batch["request_id"]):
        fail("Invalid request_id.")
    if type(batch["expected_revision"]) is not int or not 0 <= batch["expected_revision"] < 999:
        fail("expected_revision must be from 0 to 998.")
    if not isinstance(batch["ops"], list) or not batch["ops"]:
        fail("Submit at least one operation.")


def source_shape(value):
    if not isinstance(value, dict) or not isinstance(value.get("kind"), str):
        fail("A shape must be an object with a kind.")
    return deepcopy(value)


def apply_op(content, row, document, sequence):
    if not isinstance(row, dict) or not isinstance(row.get("op"), str):
        fail("Each operation needs an op string.")
    kind = row["op"]
    if kind not in OPS:
        fail(f"Unsupported operation {kind}.", "UNSUPPORTED_CAPABILITY")
    required, optional = OPS[kind]
    if not fields(row, required | {"op"}, optional):
        fail(f"Unexpected fields in {kind}.")

    definitions, objects = content["definitions"], content["objects"]
    if kind.startswith("terrain."):
        edit_heightfield(content, kind, {key: value for key, value in row.items() if key != "op"})
    elif kind == "shape.define":
        name = alias(row["id"])
        if name.startswith("local_"):
            fail("The local_ prefix is reserved for isolated definitions.")
        if name in definitions:
            fail(f"Definition {name} already exists.", "DUPLICATE_ID", name)
        definitions[name] = source_shape(row["shape"])
    elif kind in {"shape.patch", "mesh.move_vertices", "mesh.split_face"}:
        scope = row["scope"] if kind == "shape.patch" else "instance"
        if scope == "definition":
            name = target = alias(row["target"])
        elif scope == "instance":
            target = object_alias(objects, row["target"])
            name = objects[target]["definition"]
        else:
            fail("shape.patch scope must be instance or definition.")
        original = lookup(definitions, name)
        if kind.startswith("mesh."):
            if original.get("kind") != "mesh":
                fail("Topology selections are available on an explicit mesh.", "UNSUPPORTED_CAPABILITY", target)
            if digest(original) != row["shape_sha256"]:
                fail("Query the current mesh before reusing a selection.", "STALE_SELECTION", target)
            vertices, triangles = original.get("vertices_cm"), original.get("triangles")
            if not valid_shell(vertices, triangles):
                fail("The selected mesh must be a valid closed triangle mesh.", ident=target)
            if kind == "mesh.split_face":
                index = row["index"]
                if type(index) is not int or not 0 <= index < len(triangles):
                    fail("Face index is out of range.", ident=target)
                patch = split_face(vertices, triangles, index)
            else:
                indices = row["indices"]
                if not isinstance(indices, list) or not indices or not all(
                    type(i) is int and 0 <= i < len(vertices) for i in indices
                ) or len(set(indices)) != len(indices) or not vector(row["delta_cm"], 3, -100000, 100000):
                    fail("Expected unique vertex indices and a finite delta_cm.", ident=target)
                vertices = deepcopy(vertices)
                for index in indices:
                    vertices[index] = [value + delta for value, delta in zip(vertices[index], row["delta_cm"])]
                patch = {"vertices_cm": vertices}
        else:
            patch = row["set"]
        if not isinstance(patch, dict) or not patch or "kind" in patch:
            fail("Set one or more shape parameters. A patch cannot change the shape kind.")
        if scope == "instance":
            name = "local_" + uuid.uuid5(uuid.NAMESPACE_URL, f"{document}:{target}:{sequence}").hex
            objects[target]["definition"] = name
        definitions[name] = {**original, **deepcopy(patch)}
    elif kind in {"object.create", "object.instance"}:
        name = alias(row["id"])
        if name in objects:
            fail(f"Object {name} already exists.", "DUPLICATE_ID", name)
        parent_def = (objects[object_alias(objects, row["source"])]["definition"]
                      if kind == "object.instance" else row["definition"])
        lookup(definitions, parent_def)
        objects[name] = {"uuid": stable_id(document, f"{name}:{sequence}"), "definition": parent_def,
                         **{key: deepcopy(row[key]) for key in POSE if key in row and row[key] is not None}}
    elif kind == "object.transform":
        obj = objects[object_alias(objects, row["target"])]
        patch = row["set"]
        if not isinstance(patch, dict) or not patch or patch.keys() - POSE:
            fail("Expected a nonempty transform, parent, material, color or outliner patch.")
        for key, value in patch.items():
            if value is None and key != "location_cm":
                obj.pop(key, None)
            else:
                obj[key] = deepcopy(value)
    else:
        del objects[object_alias(objects, row["target"])]


@lru_cache(maxsize=32)
def expanded_shape(payload):
    return evaluate(json.loads(payload))


def compiled(document, revision, content):
    definitions, objects = content["definitions"], content["objects"]
    shapes = {name: expanded_shape(canonical(shape)) if shape["kind"] in KINDS else shape
              for name, shape in definitions.items()}
    for name, shape in shapes.items():
        validate_plan({"schema_version": "1.0", "plan_id": "validate", "revision": 1,
                       "objects": [{"id": stable_id(document, name), "label": name,
                                    "location_cm": [0, 0, 0], "shape": shape}]})
    rows = []
    for name, obj in sorted(objects.items()):
        params = {key: obj[key] for key in POSE - {"parent"} if key in obj}
        if "parent" in obj:
            params["parent_id"] = lookup(objects, obj["parent"])["uuid"]
        rows.append({"id": obj["uuid"], "label": name, "shape": lookup(shapes, obj["definition"]), **params})
    plan = {"schema_version": "1.0", "backend": "geometry", "plan_id": "geo_" + document,
            "revision": revision, "objects": rows}
    if "heightfield" in content:
        plan["heightfield"] = content["heightfield"]
    return validate_plan(plan)


def next_content(document, content, batch):
    validate_request(batch)
    content = deepcopy(content)
    for index, row in enumerate(batch["ops"]):
        try:
            apply_op(content, row, document, f'{batch["request_id"]}:{index}')
        except BlockoutError as exc:
            exc.details["op_index"] = index
            raise
    referenced = {obj["definition"] for obj in content["objects"].values()}
    orphaned = [name for name in content["definitions"] if name.startswith("local_") and name not in referenced]
    for name in orphaned:
        del content["definitions"][name]
    compiled(document, batch["expected_revision"] + 1, content)
    return content


class GeometryDocument:
    def __init__(self, editor, document):
        self.editor = editor
        self.document = alias(document)
        self.directory = editor.saved / "geometry" / self.document
        self.workspace = GeometryWorkspace(editor)

    def entries(self):
        return [read_path(path) for path in sorted(self.directory.glob("revision_[0-9][0-9][0-9].json"))]

    def entry(self, revision=None):
        if revision is None:
            path = max(self.directory.glob("revision_[0-9][0-9][0-9].json"), default=None)
        else:
            path = self.directory / f"revision_{revision:03d}.json"
        if path is None or not path.is_file():
            fail("Requested revision was not found.", "MISSING_REVISION")
        return read_path(path)

    def assert_package(self, entry):
        if entry["map"] == GEOMETRY_MAP:
            state = self.workspace.state()
            deployed = state["documents"].get("geo_" + self.document)
            if not deployed or deployed["revision"] != entry["revision"]:
                fail("This revision is available as source data. Use undo/redo to inspect it in UE.",
                     "HISTORICAL_MAP_UNAVAILABLE")
            self.workspace.assert_current(state)
            return
        path = self.editor.level_file(entry["map"])
        if not path.is_file() or file_hash(path) != entry["package_sha256"]:
            fail("The UE package changed or is missing. Inspect it before editing.",
                 "EXTERNAL_EDIT")

    def query(self, requested_revision=None, target=None, offset=0, limit=12, include_terrain=False,
              definition=None, terrain_xy=None):
        entry = self.entry(requested_revision)
        objects, definitions = (entry["content"][key] for key in ("objects", "definitions"))
        result = {key: entry[key] for key in ("map", "revision", "source_sha256")}
        if include_terrain:
            result["heightfield"] = entry["content"].get("heightfield")
        elif terrain_xy is not None:
            result["sample"] = sample_heightfield(entry["content"].get("heightfield"), terrain_xy)
        elif definition is not None:
            shape = lookup(definitions, definition)
            result.update(definition=definition, shape=shape, shape_sha256=digest(shape))
        elif target:
            target = object_alias(objects, target)
            obj = objects[target]
            shape = definitions[obj["definition"]]
            result.update(object={"id": target, **obj}, shape=shape, shape_sha256=digest(shape))
        else:
            rows = sorted(objects.items())
            result["objects"] = [{"id": key, **obj} for key, obj in rows[offset:offset + limit]]
            result["next_offset"] = offset + limit if offset + limit < len(rows) else None
        if "shape" in result:
            name = definition if definition is not None else result["object"]["definition"]
            result["definition_uuid"] = stable_id(self.document, "definition:" + name)
            result["generator_version"] = entry.get("generator_version", 1)
        return result

    def history(self, offset, limit):
        entries = self.entries()
        return {"head": entries[-1]["revision"] if entries else 0,
                "revisions": [{key: entry[key] for key in ("revision", "map", "request_id", "source_sha256", "cursor")}
                              for entry in entries[offset:offset + limit]],
                "next_offset": offset + limit if offset + limit < len(entries) else None}

    def execute(self, batch, preview=False, navigate=None):
        if preview:
            return self.prepare(batch, self.entries(), navigate, preview=True)
        with self.editor.apply_lock():
            self.workspace.recover_completed()
            self.directory.mkdir(parents=True, exist_ok=True)
            entries = self.entries()
            pending = self.directory / "pending.json"
            if pending.is_file():
                signature = read_path(pending)["request_sha256"]
                if any(entry["request_sha256"] == signature for entry in entries):
                    pending.unlink()
                else:
                    fail("Finish the interrupted legacy geometry commit before migrating this document.", "PENDING_COMMIT")
            return self.prepare(batch, entries, navigate, preview=False)

    def prepare(self, batch, entries, navigate, preview):
        started = perf_counter()
        validate_request(batch)
        signature = digest({"batch": batch, "navigate": navigate})
        state = self.workspace.state()
        deployed = state["documents"].get("geo_" + self.document)
        for entry in entries:
            if entry["request_id"] == batch["request_id"]:
                if entry["request_sha256"] != signature:
                    fail("This request_id is already associated with other operations.", "REQUEST_CONFLICT")
                if entry["map"] == GEOMETRY_MAP:
                    self.workspace.assert_current(state)
                else:
                    self.assert_package(entry)
                return {**entry["result"], "replayed": True}
        head = entries[-1] if entries else None
        current = head["revision"] if head else 0
        if batch["expected_revision"] != current:
            fail(f"Expected revision {batch['expected_revision']} but head is {current}.", "STALE_STATE")
        shared_revision = current if head and head["map"] == GEOMETRY_MAP else None
        if shared_revision != (deployed["revision"] if deployed else None):
            fail("The source document and the shared map index are out of sync.", "STALE_STATE")
        if head:
            if shared_revision is None:
                self.assert_package(head)
            if head.get("generator_version", 1) != ENGINE_VERSION:
                fail("The source generator version has changed. Migrate before editing.", "GENERATOR_MISMATCH")
        prior_content = head["content"] if head else blank()
        source_revisions = list(head["source_revisions"]) if head else [0]
        cursor = head["cursor"] if head else 0
        if navigate == "migrate":
            if not head:
                fail("This document has no revision to migrate.", "MISSING_REVISION")
            if deployed:
                fail("This document is already in the shared map.", "ALREADY_MIGRATED")
            content = prior_content
        elif navigate:
            cursor += -1 if navigate == "undo" else 1
            if not 0 <= cursor < len(source_revisions):
                fail(f"No snapshot available to {navigate}.", "HISTORY_BOUNDARY")
            selected = source_revisions[cursor]
            content = entries[selected - 1]["content"] if selected else blank()
        else:
            content = next_content(self.document, prior_content, batch)
            source_revisions = source_revisions[:cursor + 1] + [current + 1]
            cursor += 1
        plan = compiled(self.document, current + 1, content)
        previous = compiled(self.document, current, prior_content) if current else None
        self.workspace.check_heightfield(plan, state)
        changes = change_summary(previous, plan)
        aliases = {obj["uuid"]: name for state in (prior_content, content) for name, obj in state["objects"].items()}
        result = {"request_id": batch["request_id"], "revision": current + 1, "map": GEOMETRY_MAP,
                  "source_sha256": digest(content), "generator_version": ENGINE_VERSION,
                  "changes": {kind: [aliases[ident] for ident in ids] for kind, ids in changes.items() if kind != "unchanged"},
                  "unchanged_count": len(changes["unchanged"]),
                  "client_preflight_ms": round(1000 * (perf_counter() - started))}
        if "heightfield" in content or "heightfield" in prior_content:
            result["heightfield_changed"] = content.get("heightfield") != prior_content.get("heightfield")
        rebase = None
        current_hash = self.workspace.package_hash()
        prior_heightfield = prior_content.get("heightfield", {})
        proposed_heightfield = content.get("heightfield")
        if shared_revision and current_hash and "heightmap_r16" in prior_heightfield and (
            current_hash != state["package_sha256"] or prior_heightfield != proposed_heightfield
        ) and not self.workspace.journal.is_file():
            terrain_edits = self.workspace.inspect_heightfield(state, previous, proposed_heightfield, current_hash)
            result["terrain_edits"] = terrain_edits
            if current_hash != state["package_sha256"]:
                rebase = {"base_sha256": current_hash}
        if preview:
            if not rebase and not self.workspace.journal.is_file():
                self.workspace.assert_current(state)
            return {**result, "preview": True}

        if result.get("terrain_edits", {}).get("overlap_vertices"):
            fail("The change overlaps manual sculpting. Run the preview and refine the affected bounds.",
                 "TERRAIN_MANUAL_OVERLAP")
        if result.get("terrain_edits",{}).get("stale_manual_snapshot"):
            fail("Read this Level's saved manual sculpt again before rebuilding it.", "TERRAIN_MANUAL_SNAPSHOT_CHANGED")

        entry = {**result, "request_sha256": signature, "content": content, "cursor": cursor,
                 "source_revisions": source_revisions, "result": result}
        pending = read_path(self.workspace.journal) if self.workspace.journal.is_file() else None
        if pending and "base_sha256" in pending:
            rebase = {"base_sha256": pending["base_sha256"]}
        if "terrain_edits" in result:
            batch = {**batch, "terrain_edits": result["terrain_edits"]}
        return self.workspace.commit(self.document, entry, plan, previous, state, batch, navigate, rebase=rebase)


def ray_points(values):
    if not isinstance(values, list) or len(values) != 6:
        fail("A ray needs six world coordinates.")
    start, end = values[:3], values[3:]
    if not vector(start, 3, -1e6, 1e6) or not vector(end, 3, -1e6, 1e6) or start == end:
        fail("A ray needs two distinct finite world points.")
    return start, end
