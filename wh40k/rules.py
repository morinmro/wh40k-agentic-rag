"""Hybrid (embedding + keyword) search over the rules chunks built by build_rules."""
import json
import re
from functools import lru_cache

import numpy as np
import ollama

from .config import EMBED_MODEL, OLLAMA_HOST, RULES_CHUNKS, RULES_EMBEDDINGS

SECTION_REF = re.compile(r"\b(\d{2}\.\d{2})\b")
_WORD = re.compile(r"[a-z0-9]+")
_STOP = set("a an the of to in on for is are can do does my your i if and or with what how when which unit units "
            "model models be it that this from at by as rule rules".split())


@lru_cache(maxsize=1)
def _index():
    if not RULES_CHUNKS.exists():
        raise FileNotFoundError(f"{RULES_CHUNKS} not found - run `python build.py` first.")
    chunks = json.loads(RULES_CHUNKS.read_text(encoding="utf-8"))
    mat = np.load(RULES_EMBEDDINGS)
    tokens = [set(_WORD.findall((c["title"] + " " + c["text"]).lower())) - _STOP for c in chunks]
    titles = [set(_WORD.findall(c["title"].lower())) - _STOP for c in chunks]
    return chunks, mat, tokens, titles


@lru_cache(maxsize=256)
def _embed_query(q: str) -> np.ndarray:
    v = np.asarray(ollama.Client(host=OLLAMA_HOST).embed(model=EMBED_MODEL, input=f"search_query: {q}").embeddings[0],
                   dtype=np.float32)
    return v / np.linalg.norm(v)


def format_chunk(c: dict) -> str:
    sec = f"{c['section']} " if c["section"] else ""
    part = f" (part {c['part']})" if c["part"] > 1 else ""
    chap = f" – {c['chapter']}" if c["chapter"].startswith("Digital") else \
        (f" – {c['chapter'].title()}" if c["chapter"] else "")
    return f"### [{c['source']}, p.{c['page']}] {sec}{c['title']}{part}{chap}\n{c['text']}"


SEARCH_MODES = ("hybrid", "dense", "keyword")


def search_rules(query: str, k: int = 5, mode: str = "hybrid") -> list[dict]:
    """Top-k rules chunks for a query. mode="hybrid" (used by the assistant) adds keyword/title overlap,
    explicit section references and a Rules Updates nudge to the embedding similarity; "dense" and "keyword"
    use one signal only and exist so bench/retrieval.py can measure what each part contributes."""
    if mode not in SEARCH_MODES:
        raise ValueError(f"mode must be one of {SEARCH_MODES}")
    chunks, mat, tokens, titles = _index()
    q_words = set(_WORD.findall(query.lower())) - _STOP
    scores = mat @ _embed_query(query) if mode != "keyword" else np.zeros(len(chunks), dtype=np.float32)
    if mode == "dense":
        order = np.argsort(-scores)[:k]
        return [dict(chunks[i], score=float(scores[i])) for i in order]
    if q_words:
        for i in range(len(chunks)):
            overlap = len(q_words & tokens[i]) / len(q_words)
            title_hit = len(q_words & titles[i]) / len(q_words)
            scores[i] += 0.12 * overlap + 0.15 * title_hit
    # Explicit section references ("06.02") pull that section in directly.
    for ref in SECTION_REF.findall(query):
        for i, c in enumerate(chunks):
            if c["section"] == ref:
                scores[i] += 1.0
    # Rules updates override the core rules, so give them a nudge when relevant.
    for i, c in enumerate(chunks):
        if c["chapter"] == "Rules Updates":
            scores[i] += 0.03
    order = np.argsort(-scores)[:k]
    return [dict(chunks[i], score=float(scores[i])) for i in order]


def get_section(section: str) -> str:
    """Return every chunk for a numbered section (e.g. '06.02'), or for sections whose title matches."""
    chunks, *_ = _index()
    s = section.strip()
    hits = [c for c in chunks if c["section"] == s]
    if not hits and not SECTION_REF.fullmatch(s):
        hits = [c for c in chunks if s.lower() in c["title"].lower()]
    if not hits:
        return f"No section '{section}' found."
    return "\n\n".join(format_chunk(c) for c in hits[:8])


def rules_context(query: str, k: int = 5) -> str:
    return "\n\n".join(format_chunk(c) for c in search_rules(query, k))


def cited_sources(answer: str) -> list[dict]:
    """Rules sections an answer cites, for a "sources" panel: numbered sections like "06.02" that exist in the
    index, plus Rules Updates headings quoted by name. The appended calculator output is ignored (its numbers,
    e.g. "11.08 of 20", can look like section numbers)."""
    chunks, *_ = _index()
    text = answer.split("Calculator output (exact figures)")[0].split("**Breakdown (written by the calculator)**")[0]
    known = {c["section"] for c in chunks if c["section"]}
    out, seen = [], set()
    for ref in SECTION_REF.findall(text):
        if ref in known and ref not in seen:
            seen.add(ref)
            parts = [c for c in chunks if c["section"] == ref]
            out.append({"ref": f"{ref} {parts[0]['title']}", "source": parts[0]["source"], "page": parts[0]["page"],
                        "text": "\n\n".join(c["text"] for c in parts)})
    low = text.lower()
    for c in chunks:
        if c["chapter"] == "Rules Updates" and c["title"] != "Preamble" and c["title"].lower() in low \
                and c["title"] not in seen:
            seen.add(c["title"])
            out.append({"ref": c["title"], "source": c["source"], "page": c["page"], "text": c["text"]})
    return out


# ------------------------------------------------------------------ glossary of defined rules terms
# Terms the rules define precisely and that a model tends to paraphrase wrongly (e.g. reading "below Starting
# Strength" as "below half-strength"). When a question or a tool result uses one, the defining rule is attached.
# Each entry: (pattern, section numbers / exact titles that define it). Order = priority.
GLOSSARY = [
    (r"starting strength|half-strength|half strength", ["Starting Strength And Half-strength"]),
    (r"\breviv|\bresurrect|\breturn\w*\s+(?:up to\s+)?(?:\w+\s+){0,2}destroyed", ["Revived"]),
    (r"attached unit|\bleader unit|\bbodyguard|while this model is leading|\bcan lead\b|\bled by\b",
     ["19.01", "19.02"]),
    (r"mortal wound", ["06.02"]),
    (r"feel no pain", ["24.12"]),
    (r"benefit of cover", ["13.08"]),
    (r"critical (?:hit|wound)", ["05.01", "05.02"]),
    (r"hazard roll|\[hazardous\]", ["06.03"]),
    (r"battle-?shock", ["01.07"]),
    (r"mixed keywords|has all of the keywords", ["Mixed Keywords In Units"]),
]
_GLOSSARY_RE = [(re.compile(p, re.I), refs) for p, refs in GLOSSARY]
MAX_DEFINITIONS = 3


def _chunks_for(ref: str) -> list[dict]:
    chunks, *_ = _index()
    if SECTION_REF.fullmatch(ref):
        return [c for c in chunks if c["section"] == ref]
    norm = ref.lower().replace("‑", "-")
    return [c for c in chunks if c["title"].lower().replace("‑", "-") == norm]


def weapon_ability_rules(names: list[str], already: set[str] | None = None, limit: int = 4) -> str:
    """Rules text of weapon abilities ("blast", "anti-infantry"), skipping sections in `already` (updated).
    Worked examples are left out: the model copies their numbers ([BLAST 2]'s "four additional dice" for plain [BLAST])."""
    already = already if already is not None else set()
    out = []
    for name in names:
        title = "[anti]" if name.startswith("anti-") else f"[{name}]"
        for c in _chunks_for(title):
            if c["section"] not in already and len(out) < limit:
                already.add(c["section"])
                out.append(format_chunk({**c, "text": re.sub(r"\s*\bExamples?:.*", "", c["text"], flags=re.S)}))
    return "\n\n".join(out)


def definitions_for(text: str, already: set[str] | None = None, limit: int = MAX_DEFINITIONS) -> str:
    """Rules text defining the terms used in `text`, skipping refs in `already` (which is updated)."""
    already = already if already is not None else set()
    out = []
    for rx, refs in _GLOSSARY_RE:
        if len(out) >= limit:
            break
        if not rx.search(text):
            continue
        for ref in refs:
            if ref in already:
                continue
            already.add(ref)
            out += [format_chunk(c) for c in _chunks_for(ref)]
    return "\n\n".join(out)
