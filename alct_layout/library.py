"""Project-local reusable structures. A placement owns its editable component snapshot."""

from copy import deepcopy
from pathlib import Path
from uuid import uuid4
from threading import RLock

from alct.blockout import ASSET_PATH, BlockoutError, digest, fields, vector
from alct.editor import read_path, write_json
from alct.outliner import readable
from .model import LIMIT, compile_layout, geometry, identifier, require


class AssetLibrary:
    def __init__(self, editor, example):
        self.editor = editor
        self.example = example
        self.root = editor.saved / "paper_layout" / "library"
        self._catalog = {}
        self._lock = RLock()

    def entries(self):
        return [read_path(path) for path in sorted(self.root.glob("*.json"))]

    def catalogue(self):
        items = []
        with self._lock:
            for path in sorted(self.root.glob("*.json")):
                stat = path.stat()
                version = f"z3-{stat.st_mtime_ns:x}-{stat.st_size:x}"
                row = self._catalog.get(path.stem)
                if not row or row["version"] != version:
                    spec = read_path(path)
                    row = {k: spec[k] for k in ("id", "label", "source")}
                    row["label"] = readable(row["label"], spec["id"].replace("_", " "))
                    row.update(category=readable(spec.get("category", ""), "工程网格" if spec["source"]=="project" else "通用道具"),
                               parts=len(spec["components"]), version=version)
                    self._catalog[path.stem] = row
                items.append(row)
        return items

    def card(self, key):
        from .asset_card import thumbnail
        require(identifier(key), "资产 ID 无效。")
        source = self.root / (key+".json")
        target = self.root / "cards" / "v3" / (key+".png")
        with self._lock:
            if target.is_file() and target.stat().st_mtime_ns >= source.stat().st_mtime_ns:
                return target.read_bytes()
            data = thumbnail(self,self.get(key))
            target.parent.mkdir(parents=True,exist_ok=True)
            pending = target.with_suffix("."+uuid4().hex+".tmp")
            pending.write_bytes(data)
            pending.replace(target)
            return data

    def get(self, key):
        require(identifier(key), "资产 ID 无效。")
        path = self.root / (key + ".json")
        if not path.is_file():
            raise BlockoutError("ASSET_NOT_FOUND", "资产列表中没有这个条目。", key)
        return read_path(path)

    def store(self, asset):
        self.root.mkdir(parents=True, exist_ok=True)
        write_json(self.root / (asset["id"] + ".json"), asset)
        return {"id": asset["id"], "label": asset["label"]}

    def preview_layout(self, structure):
        # Only the reusable structure participates in this compilation. Level-wide references
        # (building membership, fitted wall pairs, terrain and quality checks) belong to the host.
        sample = {k:self.example[k] for k in (
            "schema_version", "id", "title", "intent", "source", "metrics", "regions", "routes")}
        sample["connections"] = [{k:v for k,v in link.items() if k != "wall_junctions"}
                                 for link in self.example["connections"]]
        sample["structures"] = [dict(structure, region=sample["regions"][0]["id"])]
        return sample

    def generated(self, spec):
        require(fields(spec, {"id", "label", "components"}, {"intent", "role", "category", "pivots_cm", "single_actor"})
                and ("category" not in spec or isinstance(spec["category"],str) and 0 < len(spec["category"].strip()) <= 60)
                and identifier(spec["id"]) and not spec["id"].startswith("ue_"),
                "ALCT 资产需要 id、label、components；ue_ 前缀用于工程资源。")
        asset = {"role": "furniture", "intent": spec["label"], **spec, "source": "alct"}
        sample = self.preview_layout(self.structure(asset, "sample", self.example["regions"][0]["id"], [0, 0, 0]))
        _, plan = compile_layout(sample)
        asset["base_z_cm"] = min(part["z"][0] for part in geometry(sample, plan))
        return self.store(asset)

    @staticmethod
    def project_id(path):
        return "ue_" + digest(path)[:20]

    def project_mesh(self, reference):
        require(isinstance(reference, str), "请粘贴 UE 静态网格引用。")
        path = reference.strip()
        if "'" in path:
            _, _, tail = path.partition("'")
            require(tail.endswith("'"), "UE 资产引用的引号不完整。")
            path = tail[:-1]
        package, _, name = path.partition(".")
        require(package.startswith("/Game/") and ASSET_PATH.fullmatch(package)
                and (not name or name == package.rsplit("/", 1)[-1]), "需要 /Game/ 下的静态网格包路径或复制的引用。")
        source = self.editor.project.parent / "Content" / (package[6:] + ".uasset")
        require(source.is_file(), "工程中找不到该资产：" + package)
        data = self.editor.run("library_mesh", path=package)
        key = self.project_id(package)
        cache = self.root / "meshes"
        cache.mkdir(parents=True, exist_ok=True)
        write_json(cache / (key + ".json"), data["mesh"])
        label = package.rsplit("/", 1)[-1]
        return self.store({"id": key, "label": label, "role": "furniture", "intent": label,
                           "source": "project", "base_z_cm": data["bounds"][0][2], "path": package, "components": [
                               {"id": "mesh", "label": label, "location_cm": [0, 0, 0],
                                "bounds_hint_cm": data["bounds"], "shape": {"kind": "asset", "path": package}}]})

    def preview_path(self, path):
        return self.root / "meshes" / (self.project_id(path) + ".json")

    def preview(self, path):
        cache = self.preview_path(path)
        return read_path(cache) if cache.is_file() else None

    @staticmethod
    def structure(asset, key, region, position):
        return {"id": key, "region": region, "location_cm": position, "library_id": asset["id"],
                **{k: deepcopy(asset[k]) for k in ("label", "intent", "role", "components", "category", "single_actor", "pivots_cm") if k in asset}}

    def _placement(self, key, region, position):
        require(identifier(region), "请选择放置区域。")
        require(vector(position, 3, -LIMIT, LIMIT), "放置位置超出布局范围。")
        asset = self.get(key)
        position = [*position[:2], position[2] - asset["base_z_cm"]]
        require(vector(position, 3, -LIMIT, LIMIT), "资产原点超出布局范围。")
        return self.structure(asset, "inst_" + uuid4().hex[:18], region, position)

    def place_instance(self, key, region, position, known_meshes):
        from .scene import scene
        require(isinstance(known_meshes, list) and all(isinstance(k, str) and len(k)<=24 for k in known_meshes),
                "视口网格列表无效。")
        row = self._placement(key, region, position)
        # The compiler only needs this independent structure and a valid region to evaluate its geometry.
        sample = self.preview_layout(row)
        delta = scene(sample, self, known_meshes=set(known_meshes))
        for part in delta["instances"]:
            part["region"] = region
        return {"structure": row, "scene": delta}

    def place(self, layout, key, region, position):
        require(any(r["id"] == region for r in layout["regions"]), "请选择放置区域。")
        row = self._placement(key, region, position)
        instance = row["id"]
        layout = deepcopy(layout)
        layout["structures"].append(row)
        for building in layout.get("building_access", []):
            for level in building["levels"]:
                if region in level["regions"]:
                    level["structures"].append(instance)
        layout.setdefault("ue_actor_groups", []).append({"id": instance, "structures": [instance]})
        compile_layout(layout)
        return {"layout": layout, "instance": instance}
