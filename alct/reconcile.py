"""Reconcile manual changes to a saved Paper target without changing its source."""

from copy import deepcopy

from .blockout import BlockoutError


def raise_conflict(message):
    raise BlockoutError("MANUAL_EDIT_CONFLICT", message)


def merge_overrides(previous, observed):
    combined = {**previous}
    for ident, pose in observed.items():
        if pose is None:
            combined[ident] = None
        else:
            combined[ident] = {**(combined.get(ident) or {}), **pose}
    return combined


def extract_cluster_sources(source, previous, overrides):
    """Keep the original members of a manually edited cluster out of future batches."""
    excluded = {member for row in previous["objects"].values() if row["uuid"] in overrides
                for member in row.get("cluster_sources", ())}
    if not excluded:
        return source
    return {**source, "objects": {key: row for key, row in source["objects"].items()
                                  if row["uuid"] not in excluded}}


def apply_overrides(source, overrides, *, previous=None):
    if not overrides:
        return source
    result = deepcopy(source)
    objects = result["objects"]
    by_id = {row["uuid"]: name for name, row in objects.items()}
    old_objects = {row["uuid"]: (key, row) for key, row in (previous or source)["objects"].items()}
    for ident, pose in sorted(overrides.items()):
        name = by_id.get(ident)
        if pose is None:
            if name is not None:
                del objects[name]
            continue
        if name is None and ident in old_objects:
            name, old = old_objects[ident]
            if name in objects:
                raise_conflict(f"Generated and manually retained objects share alias {name}.")
            definition = old["definition"]
            result["definitions"][definition] = previous["definitions"][definition]
            objects[name] = deepcopy(old)
        if name is not None:
            fields = dict(pose)
            if "parent_uuid" in fields:
                parent = fields.pop("parent_uuid")
                if parent is None:
                    objects[name].pop("parent", None)
                else:
                    resolved = by_id.get(parent)
                    if resolved is None and parent in old_objects:
                        resolved = old_objects[parent][0]
                    if resolved is None:
                        raise_conflict(f"Manual attachment points to unresolved actor {parent}.")
                    objects[name]["parent"] = resolved
            objects[name].update(fields)
    # Respect a deleted assembly even when the new source adds children beneath it.
    while missing := [key for key, row in objects.items() if row.get("parent") and row["parent"] not in objects]:
        for key in missing:
            if objects[key]["uuid"] in overrides and overrides[objects[key]["uuid"]] is not None:
                raise_conflict(f"Retained actor {key} has a missing parent.")
            del objects[key]
    return result
