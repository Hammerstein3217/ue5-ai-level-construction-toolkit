"""UE-visible names are independent of logical aliases, UUIDs and asset paths."""
import re
import unicodedata

from .blockout import BlockoutError, fields

_BAD = re.compile(r"[\\/:*?\"<>|]")
_MACHINE = re.compile(r"(?:p|g|m|inst)_[0-9a-f]{12,}")


def readable(value, fallback):
    """Keep the source intact. Only reverse recognizable, lossless UTF-8 misdecoding."""
    text = unicodedata.normalize("NFC", value.strip())
    if "�" in text or "??" in text or "？？" in text or _MACHINE.fullmatch(text):
        return fallback
    if re.search("[ÃÂæçèéåä]", text):
        for codec in ("latin1", "cp1252"):
            try:
                candidate = text.encode(codec).decode("utf-8")
            except UnicodeError:
                continue
            if any("\u4e00" <= ch <= "\u9fff" for ch in candidate):
                text = candidate
                break
    text = "".join(ch for ch in " ".join(text.split()) if ch.isprintable())
    return text or fallback


def title(obj):
    return obj.get("outliner", {}).get("label", obj["label"])


def folder_path(obj, default):
    names = obj.get("outliner", {}).get("folders")
    return "/".join(["ALCT", *names]) if names else default


def segment(value, fallback):
    return _BAD.sub("·", readable(value, fallback))[:48].strip(" .") or fallback


def validate_names(value, ident):
    def valid(text, limit):
        return isinstance(text, str) and 0 < len(text) <= limit and text.strip() == text and text.isprintable()

    if not fields(value, {"label"}, {"folders"}) or not valid(value["label"], 80):
        raise BlockoutError("INVALID_OUTLINER", "Expected a printable display label up to 80 characters.", ident)
    items = value.get("folders", [])
    if (not isinstance(items, list) or len(items) > 6 or
            any(not valid(item, 48) or item != segment(item, "") for item in items)):
        raise BlockoutError("INVALID_OUTLINER", "Use up to six clean folder names, without path separators.", ident)
