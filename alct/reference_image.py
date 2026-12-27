"""Deterministic, ROI-local silhouette features, in full-image pixel coordinates.

The built-in path decodes static non-interlaced PNGs up to 8 bits per sample.
JPEG, WebP and BMP use Pillow when available. No network or external decoders.
"""

import struct
import tempfile
import zlib
from collections import Counter, deque
from heapq import heappush, heappushpop
from io import BytesIO
from pathlib import Path

from .blockout import BlockoutError, fields

_PNG = b"\x89PNG\r\n\x1a\n"
_MAX_BYTES = 64 * 1024**2
_MAX_PIXELS = 4096**2
_MAX_REGIONS = 128
_CONVERT = "Export a non-interlaced 8-bit RGB or RGBA PNG."


def _check(condition, detail):
    if not condition:
        raise BlockoutError("INVALID_REFERENCE_IMAGE", detail)


def _size(w, h):
    _check(
        type(w) is int and type(h) is int and 0 < w <= 16384 and 0 < h <= 16384 and w * h <= _MAX_PIXELS,
        "Invalid image size. Limit each side to 16384 and the image to 16,777,216 pixels.",
    )


def _local(path):
    _check(isinstance(path, (Path, str)), "Expected a local reference image path.")
    name = str(path).replace("\\", "/")
    result = Path(path)
    _check(
        "\0" not in name
        and not name.startswith("//")
        and ":" not in name[len(result.drive) :]
        and not (result.drive and not result.root)
        and not result.is_reserved(),
        "Only local image files are supported.",
    )
    return result


def local_image(path):
    """Check a local source before hashing or opening it. Folder policy belongs to the caller."""
    path = _local(path)
    try:
        _check(
            path.is_file() and 0 < path.stat().st_size <= _MAX_BYTES,
            f"Expected a local image up to 64 MiB: {path.name}",
        )
    except OSError as exc:
        raise BlockoutError("INVALID_REFERENCE_IMAGE", f"Cannot access {path.name}.") from exc
    return path


def _unfilter(line, previous, mode, step):
    if mode == 0:
        return
    _check(1 <= mode <= 4, "Unknown PNG row filter.")
    for i, value in enumerate(line):
        a = line[i - step] if i >= step else 0
        b = previous[i]
        if mode == 1:
            predictor = a
        elif mode == 2:
            predictor = b
        elif mode == 3:
            predictor = (a + b) // 2
        else:  # Paeth
            c = previous[i - step] if i >= step else 0
            da, db, dc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
            predictor = a if da <= db and da <= dc else b if db <= dc else c
        line[i] = (value + predictor) & 255


def _png(data):
    """Check CRCs before use. Bound compressed bytes, inflated length and pixel count."""
    pos, count, previous = len(_PNG), 0, None
    palette = trans = None
    payload = bytearray()
    while True:
        count += 1
        _check(pos + 12 <= len(data) and count <= 65536, "Missing PNG data or too many chunks.")
        n, kind = struct.unpack_from(">I4s", data, pos)
        end = pos + 8 + n
        _check(
            end + 4 <= len(data) and zlib.crc32(data[pos + 4 : end]) == struct.unpack_from(">I", data, end)[0],
            "Corrupt PNG chunk or checksum.",
        )
        block = data[pos + 8 : end]
        pos = end + 4
        if count == 1:
            _check(kind == b"IHDR" and n == 13, "Missing PNG header.")
            w, h, depth, mode, compression, filtering, interlace = struct.unpack(">IIBBBBB", block)
            _size(w, h)
            channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(mode)
            _check(
                channels
                and not (compression or filtering or interlace)
                and (depth == 8 or depth in (1, 2, 4) and mode in (0, 3)),
                _CONVERT,
            )
        elif kind == b"PLTE":
            _check(
                palette is None
                and not payload
                and trans is None
                and mode not in (0, 4)
                and 0 < n <= 768
                and n % 3 == 0
                and (mode != 3 or n // 3 <= 1 << depth),
                "Invalid PNG palette.",
            )
            palette = block
        elif kind == b"tRNS":
            _check(
                trans is None
                and not payload
                and (
                    mode == 3
                    and palette
                    and 0 < n <= len(palette) // 3
                    or mode == 0
                    and n == 2
                    or mode == 2
                    and n == 6
                ),
                "Invalid PNG transparency.",
            )
            trans = block
        elif kind == b"IDAT":
            _check(not payload or previous == kind, "Split PNG data stream.")
            payload.extend(block)
        elif kind == b"IEND":
            _check(not n and pos == len(data) and payload, "Incomplete PNG or trailing data.")
            break
        else:
            _check(
                kind.isalpha() and kind[0] & 32 and kind not in (b"acTL", b"fcTL", b"fdAT"),
                "Unsupported PNG chunk or animation. " + _CONVERT,
            )
        previous = kind

    stride = (w * channels * depth + 7) // 8
    expected = (stride + 1) * h
    decoder = zlib.decompressobj()
    raw = decoder.decompress(payload, expected + 1)
    _check(len(raw) == expected and decoder.eof and not decoder.unused_data, "Invalid PNG inflated size or stream.")
    pixels = bytearray()
    previous = bytearray(stride)
    max_val = (1 << depth) - 1
    for start in range(0, expected, stride + 1):
        row = bytearray(raw[start + 1 : start + 1 + stride])
        _unfilter(row, previous, raw[start], channels)
        if depth == 8:
            pixels.extend(row)
        else:
            pixels.extend((row[x * depth // 8] >> (8 - depth - x * depth % 8)) & max_val for x in range(w))
        previous = row
    del raw, payload
    if mode == 3:
        _check(palette and max(pixels) < len(palette) // 3, "Missing palette or invalid PNG colour index.")
        return tuple(pixels.translate(palette[i::3].ljust(256, b"\0")) for i in range(3)) + (
            pixels.translate(trans.ljust(256, b"\xff")) if trans else None,
            w,
            h,
        )
    if mode in (0, 4):
        r = g = b = pixels[::channels]
    else:
        r, g, b = (pixels[i::channels] for i in range(3))
    alpha = pixels[channels - 1 :: channels] if mode in (4, 6) else None
    if trans:
        key = struct.unpack(">" + "H" * channels, trans)
        _check(max(key) <= max_val, "Transparency key outside sample range.")
        if channels == 1:
            alpha = r.translate(bytes(0 if i == key[0] else 255 for i in range(256)))
        else:
            alpha = bytearray(0 if p == key else 255 for p in zip(r, g, b))
    if depth < 8:
        r = g = b = r.translate(bytes(i * 255 // max_val for i in range(max_val + 1)).ljust(256, b"\0"))
    return r, g, b, alpha, w, h


def _read(path):
    path = local_image(path)
    try:
        with path.open("rb") as stream:
            data = stream.read(_MAX_BYTES + 1)
        _check(0 < len(data) <= _MAX_BYTES, "Missing image or file larger than 64 MiB.")
        if data.startswith(_PNG):
            return _png(data)
        try:
            from PIL import Image, ImageOps
        except ImportError as exc:
            raise BlockoutError("INVALID_REFERENCE_IMAGE", "No Pillow available. " + _CONVERT) from exc
        try:
            with Image.open(BytesIO(data), formats=["JPEG", "WEBP", "BMP"]) as image:
                _size(*image.size)
                _check(getattr(image, "n_frames", 1) == 1, "Use a static reference image.")
                im = ImageOps.exif_transpose(image)
                rgba = im.convert("RGBA" if "A" in im.getbands() or "transparency" in im.info else "RGB")
                r, g, b, *a = (band.tobytes() for band in rgba.split())
                return r, g, b, a[0] if a else None, *im.size
        except Image.DecompressionBombError as exc:
            raise BlockoutError("INVALID_REFERENCE_IMAGE", "Reference image exceeds safe size.") from exc
    except BlockoutError:
        raise
    except (OSError, ValueError, zlib.error, struct.error, SyntaxError, EOFError, OverflowError) as exc:
        raise BlockoutError("INVALID_REFERENCE_IMAGE", f"Cannot decode {path.name}. {_CONVERT}") from exc


def write_png(path, width, height, rgb):
    """Write an RGB feedback image to a local PNG without following an output symlink."""
    _size(width, height)
    path = _local(path)
    _check(
        path.suffix.lower() == ".png" and isinstance(rgb, (bytes, bytearray)) and len(rgb) == width * height * 3,
        "Expected a .png output and 8-bit RGB pixels.",
    )

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    stride = 3 * width
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    rows = b"".join(b"\0" + rgb[i : i + stride] for i in range(0, len(rgb), stride))
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
            temp = Path(out.name)
            out.write(_PNG + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows, 5)) + chunk(b"IEND", b""))
        temp.replace(path)
    except OSError as exc:
        raise BlockoutError("INVALID_REFERENCE_IMAGE", f"Cannot save PNG {path.name}.") from exc
    finally:
        if temp:
            temp.unlink(missing_ok=True)


def _region(w, h, roi, min_area):
    if roi is None:
        roi = [0, 0, w, h]
    _check(
        isinstance(roi, list)
        and len(roi) == 4
        and all(type(v) is int for v in roi)
        and 0 <= roi[0] < roi[2] <= w
        and 0 <= roi[1] < roi[3] <= h,
        "Expected an in-bounds [left, top, right, bottom] pixel ROI, right/bottom exclusive.",
    )
    _check(type(min_area) is int and 1 <= min_area <= _MAX_PIXELS, "min_area must be a positive pixel count.")
    return roi


def _regions(rows, value, x0, y0):
    """Flood contiguous row spans, using 8-connected foreground and 4-connected background."""
    w, h = len(rows[0]), len(rows)
    clear = bytes([1 - value]) * w
    todo = deque()

    def cover(x, y):
        row = rows[y]
        left, right = row.rfind(1 - value, 0, x) + 1, row.find(1 - value, x)
        if right == -1:
            right = w
        row[left:right] = clear[: right - left]
        todo.append((y, left, right))
        return right

    for j, row in enumerate(rows):
        i = 0
        while (i := row.find(value, i)) != -1:
            i = cover(i, j)
            x1, y1, x2, y2 = w, h, 0, 0
            area = sx = sy = 0
            while todo:
                y, left, right = todo.popleft()
                x1, y1 = min(x1, left), min(y1, y)
                x2, y2 = max(x2, right), max(y2, y + 1)
                area += right - left
                sx += (left + right) * (right - left)
                sy += (2 * y + 1) * (right - left)
                for other in (y - 1, y + 1):
                    if 0 <= other < h:
                        start = max(0, left - value)
                        while (x := rows[other].find(value, start, right + value)) != -1:
                            start = cover(x, other)
            if value or (x1 > 0 and y1 > 0 and x2 < w and y2 < h):
                yield area, (x0 + x1, y0 + y1, x0 + x2, y0 + y2), sx + 2 * x0 * area, sy + 2 * y0 * area


def _summarize(rows, value, x0, y0, min_area):
    count, largest = 0, []
    left, top, right, bottom = x0 + len(rows[0]), y0 + len(rows), x0, y0
    total = sum_x = sum_y = 0
    for area, box, sx, sy in _regions([bytearray(row) for row in rows], value, x0, y0):
        total += area
        sum_x += sx
        sum_y += sy
        left, top = min(left, box[0]), min(top, box[1])
        right, bottom = max(right, box[2]), max(bottom, box[3])
        if area >= min_area:
            count += 1
            item = (area, box, (sx / (2 * area), sy / (2 * area)))
            if len(largest) < _MAX_REGIONS:
                heappush(largest, item)
            else:
                heappushpop(largest, item)
    regions = [{"area": n, "bbox": list(b), "centroid": list(c)} for n, b, c in sorted(largest, reverse=True)]
    if not value:
        return {"holes": count, "hole_regions": regions}
    return {
        "components": count,
        "component_regions": regions,
        "area": total,
        "bbox": [left, top, right, bottom] if total else None,
        "centroid": [sum_x / (2 * total), sum_y / (2 * total)] if total else None,
        "touches_border": bool(
            total and (left == x0 or right == x0 + len(rows[0]) or top == y0 or bottom == y0 + len(rows))
        ),
    }


def _section(line, at, origin):
    first, last = line.find(1), line.rfind(1)
    return {
        "at": at,
        "span": None if first == -1 else [origin + first, origin + last + 1],
        "runs": line.count(b"\1\0") + line[-1],
        "filled": line.count(1),
    }


def _samples(n):
    if n <= 33:
        return range(n)
    return [round((n - 1) * i / 32) for i in range(33)]


def describe(width, height, mask, roi=None, min_area=1):
    """Measure a 0/1 mask. min_area only filters region records and counts, never the mask itself."""
    _size(width, height)
    _check(
        isinstance(mask, (bytes, bytearray))
        and len(mask) == width * height
        and mask.count(0) + mask.count(1) == len(mask),
        "Expected one 0/1 byte per image pixel.",
    )
    roi = _region(width, height, roi, min_area)
    x0, y0, x1, y1 = roi
    rows = [mask[y * width + x0 : y * width + x1] for y in range(y0, y1)]
    _check(
        sum(row.count(b"\1\0") + row[-1] for row in rows) <= 1_000_000,
        "Mask too fragmented. Use a smaller ROI or a cleaner segmentation.",
    )

    # Axis names describe the direction of travel. "x" fixes y=at and measures horizontal spans.
    profiles = {
        "x": [_section(rows[i], y0 + i, x0) for i in _samples(y1 - y0)],
        "y": [
            _section(mask[y0 * width + x : y1 * width + x : width], x, y0)
            for x in (x0 + i for i in _samples(x1 - x0))
        ],
    }
    return dict(
        roi=roi,
        min_area=min_area,
        profiles=profiles,
        **_summarize(rows, 1, x0, y0, min_area),
        **_summarize(rows, 0, x0, y0, min_area),
    )


def _otsu(values):
    """Inclusive top of the dark class, selecting the first maximum deterministically."""
    hist = Counter(values)
    count = len(values)
    total = sum(v * n for v, n in hist.items())
    dark = moment = 0
    best, limit = -1, 127
    for v in sorted(hist)[:-1]:
        dark += hist[v]
        moment += hist[v] * v
        variance = (moment * count - dark * total) ** 2 / (dark * (count - dark))
        if variance > best:
            best, limit = variance, v
    return limit


def extract(path, spec):
    """Return original dimensions, full-size binary mask and reference features.

    Foreground comparisons are inclusive. Transparent samples never contribute.
    Otsu uses only the requested crop, and never examines a candidate model.
    """
    _check(fields(spec, set(), {"roi", "min_area", "channel", "threshold"}), "Invalid reference mask options.")
    channel, minimum = spec.get("channel", "dark"), spec.get("min_area", 1)
    _check(channel in ("dark", "light", "alpha"), "channel must be dark, light or alpha.")
    if "threshold" in spec:
        _check(
            type(spec["threshold"]) is int and 0 <= spec["threshold"] <= 255,
            "Expected an integer threshold from 0 to 255.",
        )
    _check("roi" not in spec or spec["roi"] is not None, "A supplied ROI must be a pixel rectangle.")
    r, g, b, alpha, w, h = _read(path)
    roi = _region(w, h, spec.get("roi"), minimum)
    left, top, right, bottom = roi
    offsets = range(top * w + left, bottom * w + left, w)
    span = right - left

    def crop(band):
        if span == w:
            return band[top * w : bottom * w]
        return b"".join(band[i : i + span] for i in offsets)

    a = crop(alpha) if alpha is not None else None
    if channel == "alpha":
        _check(a is not None, "Alpha extraction requires transparency data.")
        values = a
    else:
        if r is g is b:
            values = crop(r)
        else:
            values = bytearray((77 * x + 150 * y + 29 * z + 128) >> 8 for x, y, z in zip(crop(r), crop(g), crop(b)))
        if a is not None:
            bg = 255 if channel == "dark" else 0
            values = bytearray((p * t + bg * (255 - t) + 127) // 255 for p, t in zip(values, a))
    if "threshold" in spec:
        threshold = spec["threshold"]
    else:
        threshold = 128 if channel == "alpha" else _otsu(values) + (channel == "light")
    table = bytes((i <= threshold if channel == "dark" else i >= threshold) for i in range(256))
    foreground = values.translate(table)
    if a is not None:
        foreground = bytearray(p if opacity else 0 for p, opacity in zip(foreground, a))
    _check(1 in foreground, "No foreground in reference ROI. Check channel, threshold or crop.")
    mask = bytearray(w * h)
    for y, offset in enumerate(offsets):
        mask[offset : offset + span] = foreground[y * span : (y + 1) * span]
    features = describe(w, h, mask, roi, minimum)
    features.update(channel=channel, threshold=threshold)
    return w, h, mask, features
