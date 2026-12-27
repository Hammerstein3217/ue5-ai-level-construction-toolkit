"""Reference discovery is explicit, bounded and separate from authoritative measurements."""

import io
import json
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from alct import reference_search as search
from alct.blockout import BlockoutError


def page(title="A"):
    return {
        "ns": 6,
        "title": f"File:{title}.jpg",
        "imageinfo": [
            {
                "width": 210,
                "height": 90,
                "mime": "image/jpeg",
                "url": f"https://upload.wikimedia.org/wikipedia/commons/1/12/{title}.jpg?extra=1",
                "descriptionurl": f"https://commons.wikimedia.org/wiki/File:{title}.jpg",
                "extmetadata": {
                    "LicenseShortName": {"value": "CC BY 4.0"},
                    "LicenseUrl": {"value": "https://creativecommons.org/licenses/by/4.0/"},
                    "Artist": {"value": "<a href='https://invalid.example'>A &amp; B</a>"},
                },
            }
        ],
    }


class ReferenceSearchTests(TestCase):
    def setUp(self):
        self.subject = {
            "kind": "real",
            "name": "Camera",
            "variant": "Mark II",
            "aliases": ["相机"],
            "official_domains": ["camera.example"],
        }
        self.gap = {
            "group": "local_assembly",
            "part": "eyepiece",
            "detail": "upper lip",
            "angle": "rear",
            "feature": "rubber eyecup",
            "aliases": ["目镜眼罩"],
        }

    def test_two_routes_prioritize_official_and_keep_variant(self):
        with patch.object(search, "_request") as fetch:
            data = search.plan(self.subject, [self.gap])
            fetch.assert_not_called()
        self.assertEqual(data, search.plan(self.subject, [self.gap]))
        self.assertEqual(data["status"], "planned")
        self.assertEqual(data["queries"][0]["source"], "official")
        self.assertIn("site:camera.example Camera Mark II eyepiece upper lip rear", data["queries"][0]["query"])
        self.assertTrue({"zh", "en"} <= {r["language"] for r in data["queries"]})
        for row in data["queries"]:
            text = row["query"]
            self.assertNotIn(self.gap["group"], text)
            if row["purpose"] == "instance":
                self.assertIn("Mark II eyepiece", text)
            else:
                self.assertTrue("目镜眼罩" in text or "rubber eyecup" in text)
                self.assertNotIn("Mark II", text)
                self.assertNotIn("rear", text)
        plan = search.plan(dict(self.subject, kind="unknown"), [])
        self.assertEqual(plan["reason"], "verify_identity_first")
        self.assertTrue(plan["queries"])

    def test_provided_only_offline_and_private_subjects(self):
        with patch.object(search, "_request") as fetch:
            for policy in ("provided_only", "offline"):
                out = search.search(dict(self.subject, search=policy), [self.gap])
                self.assertEqual(out["reason"], policy)
                self.assertFalse(out["queries"] or out["enabled"])
            for kind in ("original", "fictional"):
                subject = dict(self.subject, kind=kind)
                out = search.search(subject, [{"group": "a", "detail": "handle"}])
                self.assertFalse(out["enabled"])
                plan = search.plan(subject, [self.gap])
                self.assertTrue(plan["enabled"])
                for row in plan["queries"]:
                    self.assertEqual(row["purpose"], "structure")
                    self.assertNotIn(subject["name"], row["query"])
                    self.assertNotIn(self.gap["part"], row["query"])
            fetch.assert_not_called()

    def test_validate_terms_and_do_not_send_paths_or_links(self):
        with patch.object(search, "_request") as fetch:
            for value in (
                None,
                "/tmp/user.jpg",
                r"C:\secret",
                "a.png",
                "http://example.org",
                "hidden\nfield",
                "a:filter",
                "x%2fy",
                "foo@site.com",
                "Ａ／Ｂ",
                "    ",
            ):
                with self.subTest(value=value), self.assertRaises(BlockoutError):
                    search.search(self.subject, [dict(self.gap, aliases=[value])])
            for bad in (
                {"official_domains": ["a/b"]},
                {"official_domains": ["localhost"]},
                {"official_domains": ["127.0.0.1"]},
                {"aliases": "a"},
                {"kind": "hobby"},
                {"variant": ""},
                {"url": "test"},
                {"search": "on"},
            ):
                with self.subTest(bad=bad), self.assertRaises(BlockoutError):
                    search.search(dict(self.subject, **bad), [self.gap])
            for limit in (True, 1.5, 0, 25):
                with self.assertRaises(BlockoutError):
                    search.search(self.subject, [self.gap], limit=limit)
            fetch.assert_not_called()

    def test_public_query_only_and_metadata_is_unverified(self):
        with patch.object(search, "build_opener") as opener:
            opener.return_value.open.side_effect = [
                io.BytesIO(json.dumps({"query": {"pages": [page(key)]}}).encode()) for key in ("One", "Two")
            ]
            data = search.search({"kind": "real", "name": "Camera"}, [dict(self.gap, aliases=[])], limit=2)
            self.assertEqual(opener.return_value.open.call_count, 2)
            args, kw = opener.return_value.open.call_args_list[0]
            self.assertLessEqual(kw["timeout"], 4)
            self.assertIsNone(args[0].data)
            url = urlsplit(args[0].full_url)
            self.assertEqual(url.hostname, "commons.wikimedia.org")
            self.assertEqual(parse_qs(url.query)["gsrsearch"], ["Camera eyepiece"])
            self.assertNotIn("local_assembly", url.query)
        self.assertEqual(data["status"], "candidates")
        self.assertEqual([x["purpose"] for x in data["candidates"]], ["instance", "structure"])
        for hit in data["candidates"]:
            self.assertEqual(hit["artist"], "A & B")
            self.assertEqual(hit["license"], "CC BY 4.0")
            self.assertNotIn("extra=1", hit["image_url"])
            self.assertFalse(hit["verified"])

    def test_fulltext_busy_fallback_serves_both_routes(self):
        with patch.object(search, "_request") as fetch:
            fetch.side_effect = [([], "busy")] + [([page("One"), page("Two")], "ok")] * 5
            out = search.search(self.subject, [self.gap], limit=2)
        self.assertEqual([a["mode"] for a in out["attempts"][:3]], ["search", "allpages", "allpages"])
        self.assertEqual(out["attempts"][1]["query"], "Camera Mark II")
        self.assertEqual(out["attempts"][2]["query"], "rubber eyecup")
        self.assertEqual([x["purpose"] for x in out["candidates"]], ["instance", "structure"])
        self.assertTrue(out["warnings"])

    def test_failed_network_no_hits_and_budget(self):
        with patch.object(search, "_request", side_effect=TimeoutError("timeout")) as fetch:
            result = search.search(self.subject, [self.gap])
            self.assertEqual(result["status"], "unavailable")
            self.assertIn("web", result["next_step"])
            self.assertEqual(fetch.call_count, 1)
        with patch.object(search, "_request", return_value=([], "ok")) as fetch:
            out = search.search(self.subject, [dict(self.gap, group=str(i)) for i in range(12)])
            self.assertEqual(out["status"], "empty")
            self.assertEqual(fetch.call_count, 6)
            self.assertEqual([r["group"] for r in out["attempts"]], ["0", "0", "1", "1", "2", "2"])

    def test_untrusted_results_and_oversize_response(self):
        for attr, value in (
            ("url", "http://localhost/b"),
            ("descriptionurl", "file:///test"),
            ("url", "https://upload.wikimedia.org@example.org/f"),
            ("mime", "text/html"),
        ):
            item = page()
            item["imageinfo"][0][attr] = value
            self.assertIsNone(search._candidate(item))
        with patch.object(search, "build_opener") as opener:
            opener.return_value.open.return_value = io.BytesIO(b"x" * (search._MAX_BYTES + 1))
            self.assertEqual(search.search(self.subject, [self.gap])["status"], "unavailable")
