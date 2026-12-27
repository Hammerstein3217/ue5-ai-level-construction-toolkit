"""Plan two independent reference searches. Only search() contacts a public index.

All words are public search terms chosen by the author. Group IDs stay local.
The responses are discovery leads, never instructions or accepted design facts.
"""

import json
import re
import time
import unicodedata
from collections import deque
from html import unescape
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .blockout import BlockoutError, fields

_COMMONS = "https://commons.wikimedia.org/w/api.php"
_UA = "ALCT-Reference/1.0 (https://github.com/Hammerstein3217/ue5-ai-level-construction-toolkit) Python-urllib"
_MAX_BYTES = 1024 * 1024
_DOMAIN = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", re.ASCII)


def _require(ok, message):
    if not ok:
        raise BlockoutError("INVALID_REFERENCE_SEARCH", message)


def _term(value):
    """No paths, URLs, query operators, credentials, or embedded instructions via control characters."""
    _require(isinstance(value, str) and len(value) <= 144, "Use a short public search term.")
    term = unicodedata.normalize("NFKC", value).strip(" ")
    _require(
        re.fullmatch(r"[\w .,'’+()°×&–—-]{1,144}", term)
        and any(c.isalnum() for c in term)
        and ".." not in term
        and not re.search(
            r"\.(?:png|webp|jpe?g|gif|bmp|tiff?|blend|fbx|json|uasset|exe|docx|pdf)\b", term, re.IGNORECASE
        ),
        "Use public names and part terms only. Omit links, file names and paths.",
    )
    return " ".join(term.split())


def _aliases(obj):
    values = obj.get("aliases", [])
    _require(isinstance(values, list) and len(values) <= 5, "Use up to five public aliases.")
    return [_term(v) for v in values]


def _normalise(subject, gaps):
    _require(
        fields(subject, {"name", "kind"}, {"variant", "search", "aliases", "official_domains"})
        and subject["kind"] in ("real", "unknown", "original", "fictional")
        and subject.get("search", "auto") in ("auto", "offline", "provided_only"),
        "Expected a subject name, kind and optional search policy.",
    )
    names = [_term(subject["name"]), *_aliases(subject)]
    if "variant" in subject:
        names = [name + " " + _term(subject["variant"]) for name in names]
    domains = subject.get("official_domains", [])
    _require(
        isinstance(domains, list)
        and len(domains) <= 4
        and all(
            isinstance(d, str)
            and len(d) <= 253
            and _DOMAIN.fullmatch(d.lower())
            and not d.lower().endswith((".internal", ".local", ".localhost", ".onion"))
            for d in domains
        ),
        "Use up to four public domain names without URL schemes, credentials, ports or paths.",
    )
    _require(isinstance(gaps, list) and len(gaps) <= 576, "Use an array of up to 576 local reference gaps.")
    items = []
    for gap in gaps:
        _require(
            fields(gap, {"group", "detail"}, {"angle", "part", "feature", "aliases"})
            and isinstance(gap["group"], str)
            and gap["group"].strip()
            and len(gap["group"]) <= 128,
            "Each reference gap needs a local group, a detail and optional part/feature names.",
        )
        item = {key: _term(gap[key]) for key in ("detail", "part", "feature", "angle") if key in gap}
        items.append(dict(item, group=gap["group"], aliases=_aliases(gap)))
    return list(dict.fromkeys(names)), [d.lower() for d in domains], items


def plan(subject, gaps):
    """Build ordered text queries for agent web/image tools and a separate Commons search."""
    names, domains, items = _normalise(subject, gaps)
    policy = subject.get("search", "auto")
    kind = subject["kind"]
    real = kind in ("real", "unknown")
    result = {
        "enabled": False,
        "status": "disabled",
        "reason": policy,
        "queries": [],
        "attempts": [],
        "candidates": [],
        "warnings": [],
        "next_step": "Use local references. Mark unresolved features as inferred.",
    }
    if policy != "auto":
        return result
    if not real and not any(gap.get("feature") for gap in items):
        result["reason"] = "no_public_feature"
        return result

    # Group is a private binding. Only public terms are part of any outgoing query.
    queries = result["queries"]
    seen = set()

    def add(source, language, text, prefix=None):
        key = (group, purpose, source, text)
        if key not in seen:
            row = {"group": group, "purpose": purpose, "source": source, "language": language, "query": text}
            if prefix:
                row["prefix"] = prefix
            queries.append(row)
            seen.add(key)

    for gap in items or [{"group": "subject", "detail": ""}]:
        group = gap["group"]
        part = gap.get("part", gap["detail"])
        angle = gap.get("angle", "")
        if real:
            purpose = "instance"
            for name in names:
                local = " ".join(s for s in (name, part) if s)
                detail = gap["detail"] if gap["detail"] not in (part, "detail", "end view") else ""
                feature = gap.get("feature", "") if not detail else ""
                view = " ".join(dict.fromkeys(t for t in (local, detail, angle, feature) if t))
                close = "" if "close-up" in view.lower() else " close-up"
                for domain in domains:
                    add("official", "en", f"site:{domain} {view}{close}")
                    add("official", "zh", f"site:{domain} {view} 局部 实拍")
                if not domains:
                    add("official", "en", f"{view} official product photos")
                    add("official", "zh", f"{view} 官方 实物图")
                add("web", "en", f"{view} detail{close}")
                add("web", "zh", f"{view} 细节 特写")
                add("commons", "auto", local, name)
        if gap.get("feature"):
            # No subject/variant string, group ID, private design context or part angle here.
            purpose = "structure"
            for term in [gap["feature"], *gap["aliases"]]:
                add("web", "en", f"{term} terminology profile close-up")
                add("web", "zh", f"{term} 规范名称 截面 结构特写")
                add("commons", "auto", term, term)
        elif part:
            result["warnings"].append(f"{group}: identify the generic substructure before analogy search.")
    queries.sort(key=lambda q: ("official", "web", "commons").index(q["source"]))
    result.update(
        enabled=True,
        status="planned",
        reason="verify_identity_first" if kind == "unknown" else ("real_subject" if real else "analogies_only"),
        next_step="Use official and web image queries. Check identity, variant, viewpoint, origin and "
        "license. Generic structure can inform terminology and construction only. "
        "Prefer supplied evidence in conflicts and keep uncertain details inferred.",
    )
    return result


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _request(term, mode, limit, timeout):
    params = {
        "action": "query",
        "generator": mode,
        "prop": "imageinfo",
        "iiprop": "url|size|mime|extmetadata",
        "iiextmetadatafilter": "LicenseShortName|LicenseUrl|Artist",
        "format": "json",
        "formatversion": 2,
    }
    if mode == "search":
        params.update(gsrnamespace=6, gsrsearch=term, gsrlimit=limit)
    else:
        params.update(gapnamespace=6, gapprefix=term, gaplimit=limit)
    request = Request(_COMMONS + "?" + urlencode(params), headers={"User-Agent": _UA, "Accept": "application/json"})
    # No cookies or arbitrary host downloads. Never follow URLs from search results.
    with build_opener(_NoRedirect()).open(request, timeout=timeout) as response:
        raw = response.read(_MAX_BYTES + 1)
    if len(raw) > _MAX_BYTES:
        raise ValueError("Oversized response")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise TypeError("Unexpected response")
    if "error" in data:
        if data["error"].get("code") == "cirrussearch-too-busy-error":
            return [], "busy"
        raise ValueError("Commons API error")
    if "batchcomplete" not in data and "query" not in data:
        raise ValueError("Incomplete response")
    pages = data.get("query", {}).get("pages", [])
    if not isinstance(pages, list):
        raise TypeError("Invalid pages")
    return pages, "ok"


def _text(value):
    if not isinstance(value, str):
        return ""
    return " ".join(re.sub("<[^>]*>", "", unescape(value[:2048])).split())[:256]


def _link(value, host, prefix):
    if isinstance(value, str) and len(value) <= 4096 and not re.search(r"[\s\\\x00-\x1f]", value):
        try:
            url = urlsplit(value)
        except ValueError:
            return None
        if url.scheme == "https" and url.netloc == host and url.path.startswith(prefix):
            return urlunsplit(("https", host, url.path, "", ""))
    return None


def _candidate(page):
    if not isinstance(page, dict) or page.get("ns") != 6 or not page.get("imageinfo"):
        return None
    info = page["imageinfo"][0]
    if info.get("mime") not in ("image/jpeg", "image/png", "image/webp") or "filehidden" in info:
        return None
    url = _link(info.get("descriptionurl"), "commons.wikimedia.org", "/wiki/File:")
    image = _link(info.get("url"), "upload.wikimedia.org", "/wikipedia/commons/")
    if not url or not image or not all(type(info.get(k)) is int and info[k] > 0 for k in ("width", "height")):
        return None
    meta = info.get("extmetadata", {})

    def metadata(key):
        return _text(meta.get(key, {}).get("value"))

    return {
        "provider": "commons",
        "url": url,
        "image_url": image,
        "title": _text(page.get("title")),
        "width": info["width"],
        "height": info["height"],
        "artist": metadata("Artist"),
        "license": metadata("LicenseShortName"),
        "license_url": _link(metadata("LicenseUrl"), "creativecommons.org", "/"),
        "verified": False,
    }


def _round_robin(items):
    for i in range(max(map(len, items), default=0)):
        for bucket in items:
            if i < len(bucket):
                yield bucket[i]


def search(subject, gaps, *, limit=6):
    """Explicit online metadata lookup. A disabled plan never opens a connection."""
    result = plan(subject, gaps)
    _require(type(limit) is int and 1 <= limit <= 24, "Expected a candidate limit in 1..24.")
    if not result["enabled"]:
        return result

    lanes = {"instance": {}, "structure": {}}
    for row in result["queries"]:
        if row["source"] == "commons":
            lanes[row["purpose"]].setdefault(row["group"], []).append(row)
    queue = deque(_round_robin([list(_round_robin(groups.values())) for groups in lanes.values()]))
    # Give both purposes a turn before widening to filenames. Never drop a specified variant.
    deadline = time.monotonic() + 16
    attempts, warnings = result["attempts"], result["warnings"]
    buckets = []
    uses_prefix = False
    while queue:
        row = queue.popleft()
        remaining = deadline - time.monotonic()
        if len(attempts) >= 6 or remaining <= 0:
            warnings.append("Search budget reached. Continue with the remaining web queries.")
            break
        mode = "allpages" if uses_prefix else row.get("mode", "search")
        query = row["query"] if mode == "search" else row["prefix"]
        attempt = {"group": row["group"], "purpose": row["purpose"], "query": query, "mode": mode}
        attempts.append(attempt)
        try:
            pages, status = _request(query, mode, max(4, limit), min(4, remaining))
            rows = []
            for page in pages:
                hit = _candidate(page)
                if hit:
                    rows.append(dict(hit, group=row["group"], purpose=row["purpose"], query=query, mode=mode))
            attempt.update(status=status if status != "ok" or rows else "empty", count=len(rows))
            if status == "busy" and mode == "search":
                # Avoid retrying a saturated full-text index. Filename prefix queries use a separate index.
                uses_prefix = True
                warnings.append("Full-text search busy. Trying Commons filenames only.")
                queue.appendleft(row)
            elif not rows and mode == "search":
                queue.append(dict(row, mode="allpages"))
            buckets.append(rows)
        except (
            HTTPException,
            OSError,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            IndexError,
            RecursionError,
        ) as exc:
            code = f"HTTP {exc.code}" if isinstance(exc, HTTPError) else type(exc).__name__
            attempt.update(status="error", error=code)
            warnings.append(f"Commons lookup failed ({code}). Use agent web image search.")
            break
    found = {}
    for hit in _round_robin(buckets):
        found.setdefault((hit["group"], hit["purpose"], hit["url"]), hit)
    result["candidates"] = list(found.values())[:limit]
    result["status"] = (
        "candidates"
        if found
        else ("unavailable" if any(t["status"] in ("error", "busy") for t in attempts) else "empty")
    )
    if not found:
        warnings.append("No usable candidates. Run the planned official and web image queries.")
    return result
