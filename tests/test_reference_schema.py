"""Keep the public study schema in sync with the dependency-free CLI."""

import unittest
from pathlib import Path

from alct import design, reference
from alct.blockout import load_json

SCHEMA = Path(__file__).resolve().parents[1] / "schema" / "reference-1.0.json"


class ReferenceSchemaTests(unittest.TestCase):
    def setUp(self):
        with SCHEMA.open(encoding="utf-8") as file:
            self.schema = load_json(file)
        self.defs = self.schema["$defs"]

    def test_strict_keys_and_internal_links(self):
        def visit(node):
            if isinstance(node, dict):
                if "$ref" in node:
                    self.assertIn(node["$ref"], {"#/$defs/" + k for k in self.defs})
                if node.get("type") == "object" and "properties" in node:
                    self.assertIs(node["additionalProperties"], False)
                    self.assertLessEqual(set(node.get("required", [])), node["properties"].keys())
                for value in node.values():
                    visit(value)
            elif isinstance(node, list):
                for value in node:
                    visit(value)

        visit(self.schema)
        self.assertEqual(self.schema["required"], ["subject"])
        self.assertEqual(set(self.schema["properties"]), {"subject", "parts", "views", "gaps", "findings"})
        self.assertEqual(self.schema["properties"]["gaps"]["maxItems"], 64)
        part = self.defs["part"]["properties"]
        self.assertEqual(set(part), reference.PART_KEYS | {"part"})
        self.assertEqual(set(part["traits"]["items"]["enum"]), reference.TRAITS)
        self.assertEqual(set(part["method"]["enum"]), set().union(*(s for s in design.FORMS.values() if s)))
        self.assertEqual(
            set(self.defs["view"]["properties"]),
            {"file", "group", "origin"} | reference.SAMPLE | reference.METRICS | reference.SOURCE_KEYS,
        )

    def test_draft202012(self):
        try:
            from jsonschema import Draft202012Validator
        except ImportError:
            self.skipTest("Optional jsonschema validator is not installed")
        Draft202012Validator.check_schema(self.schema)
        validator = Draft202012Validator(self.schema)
        draft = {"subject": {"name": "Camera", "kind": "real", "variant": "Mark II"}}
        validator.validate(draft)
        source = {
            "group": "body",
            "origin": "instance",
            "variant": "Mark II",
            "url": "https://camera.example/reference",
            "match": "matching case and version",
        }
        view = {
            "group": "body",
            "origin": "provided",
            "file": "camera.png",
            "min_iou": 0.95,
            "max_edge_px": 2,
            "lines": [{"axis": "x", "at": 7, "tolerance_px": 2}],
            "projection": [[1, 0, 0, 1], [0, 0, -1, 2]],
        }
        study = dict(
            draft,
            parts={
                "body": {
                    "part": "Housing",
                    "feature": "vent",
                    "aliases": ["louver"],
                    "confidence": "confirmed",
                    "traits": ["constant_section", "opening"],
                }
            },
            gaps=[{"group": "body", "detail": "rear panel", "angle": "three quarter"}],
            findings=[dict(source, note="Reviewed rear vents")],
            views={"front": view, "rear": {**view, **source}},
        )
        validator.validate(study)
        for invalid in (
            dict(study, parts={"body": {"part": "Housing", "traits": ["variable_section", "constant_section"]}}),
            dict(study, gaps=study["gaps"] * 65),
            dict(study, views={"a": dict(view, url=source["url"])}),
            dict(study, views={"a": {**view, **source, "origin": "structure"}}),
            dict(study, views={"a": dict(view, projection=[[1, 0, 2], [1, 2, 0]])}),
            dict(study, views={"a": {"group": "*", "file": "a.png", "origin": "provided", "min_iou": 0.5}}),
        ):
            with self.subTest(invalid=invalid):
                self.assertFalse(validator.is_valid(invalid))
