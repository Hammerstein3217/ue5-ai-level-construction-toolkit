"""Reference-image decoding, binary mask topology, profile coordinates and limits."""

import struct
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

from alct.blockout import BlockoutError
from alct.reference_image import describe, extract, local_image, write_png


def chunk(name, data):
    return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))


def png(w, h, kind, scanlines, depth=8, extra=b"", interlace=0):
    header = struct.pack(">IIBBBBB", w, h, depth, kind, 0, 0, interlace)
    stream = zlib.compress(scanlines)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + extra
        + chunk(b"IDAT", stream[:3])
        + chunk(b"IDAT", stream[3:])
        + chunk(b"IEND", b"")
    )


class ReferenceImageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "reference.png"

    def test_auto_roi_light_and_dark(self):
        # Isolate two dim values in a white field. Whole-image Otsu would choose a different split.
        gray = bytes([255] * 6 + [13, 30, 30, 255, 255, 13, 13, 30, 255])
        write_png(self.path, 5, 3, b"".join(bytes([p]) * 3 for p in gray))
        roi = [1, 1, 4, 3]
        w, h, mask, features = extract(self.path, {"roi": roi})
        self.assertEqual((w, h), (5, 3))
        self.assertEqual(mask, bytes([0] * 6 + [1, 0, 0, 0, 0, 1, 1, 0, 0]))
        self.assertEqual(features["threshold"], 13)
        self.assertEqual(features["area"], 3)
        self.assertEqual(features["bbox"], [1, 1, 3, 3])
        self.assertEqual(features["centroid"], [5.5 / 3, 6.5 / 3])
        self.assertTrue(features["touches_border"])
        self.assertEqual(features["profiles"]["y"][0], {"at": 1, "span": [1, 3], "filled": 2, "runs": 1})
        self.assertEqual(features["profiles"]["x"][0], {"at": 1, "span": [1, 2], "filled": 1, "runs": 1})
        bright = extract(self.path, {"channel": "light", "roi": roi})[2]
        self.assertEqual(bright, bytes([0] * 6 + [0, 1, 1, 0, 0, 0, 0, 1, 0]))
        self.assertEqual(bright, extract(self.path, {"channel": "light", "roi": roi, "threshold": 30})[2])

    def test_png_filters(self):
        # All rows decode to 10, 20, 30. Each predictor is exercised independently.
        lines = bytes([0, 10, 20, 30, 1, 10, 10, 10, 2, 0, 0, 0, 3, 5, 5, 5, 4, 0, 0, 0])
        self.path.write_bytes(png(3, 5, 0, lines))
        self.assertEqual(extract(self.path, {"threshold": 20})[2], bytes([1, 1, 0] * 5))

    def test_indexed_png_and_transparency_keys(self):
        palette = chunk(b"PLTE", bytes([0, 0, 0, 4, 4, 4, 255, 255, 255])) + chunk(b"tRNS", b"\0")
        self.path.write_bytes(png(3, 1, 3, b"\x00\x18", 2, palette))
        self.assertEqual(extract(self.path, {})[2], b"\0\1\0")
        self.assertEqual(extract(self.path, {"channel": "alpha"})[2], b"\0\1\1")
        self.path.write_bytes(png(3, 1, 0, b"\x00\xa0", 1, chunk(b"tRNS", b"\0\1")))
        self.assertEqual(extract(self.path, {"channel": "alpha"})[2], b"\0\1\0")
        self.path.write_bytes(
            png(2, 1, 2, bytes([0, 8, 2, 3, 8, 3, 4]), extra=chunk(b"tRNS", bytes([0, 8, 0, 2, 0, 3])))
        )
        self.assertEqual(extract(self.path, {})[2], b"\0\1")

    def test_alpha_and_flattening(self):
        for kind, step in [(4, 1), (6, 3)]:
            data = b"\0" + b"".join(bytes(step) + bytes([a]) for a in [0, 127, 128, 255])
            self.path.write_bytes(png(4, 1, kind, data))
            self.assertEqual(extract(self.path, {"channel": "alpha"})[2], b"\0\0\1\1")
            self.assertEqual(extract(self.path, {"threshold": 127})[2], b"\0\0\1\1")
            self.assertEqual(extract(self.path, {"threshold": 255})[2], b"\0\1\1\1")

    def test_holes_border_and_noise(self):
        mask = bytearray(int(v) for v in "0000000101111000010010000111100000000000")
        original = mask[:]
        f = describe(8, 5, mask, min_area=2)
        self.assertEqual(mask, original)
        self.assertEqual(f["components"], 1)
        self.assertEqual(f["area"], 11)  # noise filter applies only to counts and region records
        self.assertEqual(f["component_regions"], [{"area": 10, "bbox": [1, 1, 5, 4], "centroid": [3.0, 2.5]}])
        self.assertEqual(f["hole_regions"], [{"area": 2, "bbox": [2, 2, 4, 3], "centroid": [3.0, 2.5]}])
        self.assertEqual(f["profiles"]["x"][2], {"at": 2, "span": [1, 5], "filled": 2, "runs": 2})
        cropped = describe(8, 5, mask, [2, 0, 7, 5])
        self.assertEqual(cropped["holes"], 0)  # open to ROI boundary
        self.assertEqual(cropped["area"], 7)
        self.assertEqual(describe(8, 5, mask)["components"], 2)

    def test_diagonal_and_empty_masks(self):
        f = describe(3, 3, bytes([0, 1, 0, 1, 0, 1, 0, 1, 0]))
        self.assertEqual((f["components"], f["holes"]), (1, 1))
        empty = describe(3, 2, bytes(6))
        self.assertIsNone(empty["bbox"])
        self.assertIsNone(empty["centroid"])
        self.assertFalse(empty["touches_border"])
        many = describe(511, 1, bytes([1, 0] * 255 + [1]))
        self.assertEqual(many["components"], 256)
        self.assertEqual(len(many["component_regions"]), 128)
        self.assertEqual(len(many["profiles"]["y"]), 33)
        self.assertEqual(many["profiles"]["y"][-1]["at"], 510)

    def test_corruption_and_resource_limits(self):
        good = png(1, 1, 0, b"\0\0")
        for bad in [
            good[:-1],
            good + b"x",
            good[:-1] + b"\0",
            png(1, 1, 0, b"\5\0"),
            png(1, 1, 0, bytes(1024**2)),
            png(1, 1, 0, b"\0"),
            png(1, 1, 0, b"\0\0", interlace=1),
            png(1, 1, 3, b"\0\1", extra=chunk(b"PLTE", bytes(3))),
            png(0, 0, 0, b""),
            png(32768, 1, 0, b""),
            png(8192, 8192, 0, b""),
            png(1, 1, 0, b"\0\0", extra=chunk(b"AAAA", b"")),
        ]:
            self.path.write_bytes(bad)
            with self.subTest(payload=bad[:28]), self.assertRaises(BlockoutError):
                extract(self.path, {})

    def test_invalid_args_and_no_foreground(self):
        write_png(self.path, 2, 2, b"\xff" * 12)
        with self.assertRaisesRegex(BlockoutError, "No foreground"):
            extract(self.path, {})
        write_png(self.path, 2, 2, bytes(12))
        for spec in (
            None,
            {"roi": [1, 1, 1, 2]},
            {"roi": [0, 0, 3, 2]},
            {"roi": None},
            {"roi": [0, 0, 2, True]},
            {"channel": "alpha"},
            {"channel": "yellow"},
            {"max_area": 1},
            {"min_area": False},
            {"min_area": 0},
            {"threshold": True},
            {"threshold": 256},
        ):
            with self.subTest(spec=spec), self.assertRaises(BlockoutError):
                extract(self.path, spec)
        for path in (None, "https://example.org/ref.png", "//network/ref.png", self.path.parent, "bad\0.png"):
            with self.assertRaises(BlockoutError):
                extract(path, {})
        with self.assertRaises(BlockoutError):
            write_png(self.path, 1, 1, b"")
        with self.assertRaises(BlockoutError):
            describe(1, 1, b"\xff")

    def test_preflight_and_conversion_hint(self):
        self.path.write_bytes(b"not a PNG")
        self.assertEqual(local_image(self.path), self.path)
        with patch("alct.reference_image._MAX_BYTES", 4), self.assertRaises(BlockoutError):
            local_image(self.path)
        with patch.dict("sys.modules", {"PIL": None}), self.assertRaisesRegex(BlockoutError, "8-bit RGB"):
            extract(self.path, {})

    def test_optional_jpeg_path(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow unavailable. PNG and conversion-hint tests run separately.")
        file = self.path.with_suffix(".jpg")
        image = Image.new("RGB", (18, 12), color=(1, 2, 3))
        exif = image.getexif()
        exif[274] = 6  # EXIF orientation, rotated by 90 degrees
        image.save(file, exif=exif)
        w, h, _, features = extract(file, {})
        self.assertEqual((w, h), (12, 18))
        self.assertEqual(features["bbox"], [0, 0, 12, 18])


if __name__ == "__main__":
    unittest.main()
