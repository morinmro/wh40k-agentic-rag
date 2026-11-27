"""Helpers for cleaning HTML fragments from the datasheet export into plain text."""
import html
import re

_BR = re.compile(r"<br\s*/?>", re.I)
_LI = re.compile(r"<li[^>]*>", re.I)
_H_OPEN = re.compile(r"<h[1-6][^>]*>", re.I)
_H_CLOSE = re.compile(r"</h[1-6]>", re.I)
_BLOCK_END = re.compile(r"</(p|div|li|ul|tr|table)>", re.I)
_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"[ \t]+")
_NL = re.compile(r"\n{3,}")


def strip_html(value: str) -> str:
    if not value:
        return ""
    s = _BR.sub("\n", value)
    s = _H_OPEN.sub("\n", s)
    s = _H_CLOSE.sub(": ", s)  # "<h4>ASSAULT DOCTRINE</h4>When..." -> "ASSAULT DOCTRINE: When..."
    s = _LI.sub("\n- ", s)
    s = _BLOCK_END.sub("\n", s)
    s = _TAG.sub("", s)
    s = html.unescape(s).replace("\xa0", " ")
    s = _WS.sub(" ", s)
    s = "\n".join(line.strip() for line in s.splitlines())
    s = re.sub(r"\n\n+(?=- )", "\n", s)  # tighten bullet lists
    return _NL.sub("\n\n", s).strip()


def normalize_name(value: str) -> str:
    """Lowercase, unify apostrophes/dashes, drop punctuation – used for fuzzy name matching."""
    s = value.lower().replace("’", "'").replace("‘", "'").replace("–", "-").replace("‑", "-")
    s = re.sub(r"[^a-z0-9' -]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()
