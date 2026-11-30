"""Split the rules PDFs into numbered sections and embed them for retrieval.

The Core Rules use a consistent layout: a 20pt bold heading (e.g. "VISIBILITY")
immediately followed by a small section number (e.g. "06.01"). Each such heading
starts a new section; long sections are split into overlapping parts.
The rules-updates PDF has no section numbers, so it is split on its bold headings.

Run:  python -m wh40k.build_rules
"""
import json
import re

import numpy as np
import ollama
import pymupdf

from .config import DEMO, EMBED_MODEL, OLLAMA_HOST, RULE_FONTS, RULE_SOURCES, RULES_CHUNKS, RULES_EMBEDDINGS

SECTION_NO = re.compile(r"^\d{2}\.\d{2}$")
MAX_CHARS = 1800      # target chunk size; nomic-embed-text handles ~8k tokens but smaller is sharper
OVERLAP = 250
HEADING_SIZE = 19.0   # section headings are 20pt
CHAPTER_SIZE = 40.0   # chapter titles are 48pt, chapter numbers 40pt


_TEXT_ONLY = pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES  # skip decoding page images (very slow)


def _span_iter(page):
    """Yield (size, font, text, is_bold) per span, plus None markers at line ends."""
    for block in page.get_text("dict", flags=_TEXT_ONLY)["blocks"]:
        if block["type"] != 0:
            continue
        for line in block["lines"]:
            for s in line["spans"]:
                yield s["size"], s["font"], s["text"], bool(s["flags"] & 16) or "Bold" in s["font"]
            yield None


def _clean(text: str) -> str:
    text = text.replace("‑", "-").replace("\t", " ").replace("▪", "\n- ").replace("▫", "\n  - ")
    text = re.sub(r"[-]", "\n- ", text)  # private-use bullet glyphs from the PDF fonts
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)  # icon glyphs that extract as control characters
    text = re.sub(r"[ ]{2,}", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


# Some table values in the Core Rules are drawn as dice-face graphics, not text, so text extraction
# loses them. These summaries of the mechanics (our own wording, not the rulebook's) are appended to the
# affected sections so the assistant still has the numbers.
TABLE_SUPPLEMENTS = {
    "05.01": "Summary of the hit roll diagram (p.18): a roll of 1 before modifiers always misses and a 6 before "
             "modifiers is a critical hit. Otherwise the attack hits if the roll is at least the attack's BS (ranged) "
             "or WS (melee) characteristic, and misses on anything lower.",
    "05.02": "Summary of the wound roll diagram (p.18): a roll of 1 before modifiers always fails and a 6 before "
             "modifiers is a critical wound. Otherwise compare the attack's Strength (S) with the target's "
             "Toughness (T) to find the roll needed:\n"
             "- S at least double T: 2+\n"
             "- S higher than T: 3+\n"
             "- S same as T: 4+\n"
             "- S lower than T: 5+\n"
             "- S half of T or less: 6+",
    "05.04": "Summary of the saving throw diagram (p.19): a roll of 1 before modifiers always means the attack "
             "inflicts damage. The attack is stopped if the roll is at least the models' invulnerable save (InSv), "
             "if they have one, or if the roll, after applying the attack's AP, is at least their Save (Sv) "
             "characteristic. Any other result inflicts damage.",
}


def _split(text: str):
    if len(text) <= MAX_CHARS:
        return [text]
    parts, start = [], 0
    while start < len(text):
        end = min(start + MAX_CHARS, len(text))
        if end < len(text):  # break at a sentence/paragraph boundary when possible
            cut = max(text.rfind("\n", start + MAX_CHARS // 2, end), text.rfind(". ", start + MAX_CHARS // 2, end))
            if cut > start:
                end = cut + 1
        parts.append(text[start:end].strip())
        if end >= len(text):
            break
        start = max(end - OVERLAP, start + 1)
    return parts


def _is_heading(size: float, font: str, fonts: dict) -> bool:
    """Heading styles that can carry a section number: 20pt / 12pt bold heading font, 10pt mono-bold boxes."""
    return (size >= 11.5 and fonts["heading"] in font and "Bold" in font) or \
           (size >= 9.5 and fonts["mono"] in font and "Bold" in font)


def _title(s: str) -> str:
    """Title-case without the str.title() apostrophe bug ("Stratagem’S")."""
    return " ".join(w[:1].upper() + w[1:].lower() for w in s.split())


SUPPORT_CHAPTER = "Digital Support (definitions & FAQs)"


def _is_box_heading(size: float, font: str, fonts: dict) -> bool:
    """14pt headings of the boxed definition/FAQ entries on the 'Continued in the app' pages."""
    return 13.5 <= size <= 15.5 and fonts["heading"] in font and "Bold" in font


def extract_core(source: str, path, fonts: dict = RULE_FONTS, supplements: dict | None = None) -> list[dict]:
    """Split a document with numbered sections. `fonts` names its typography (see RULE_FONTS in config);
    `supplements` maps section numbers to extra text chunks (default: TABLE_SUPPLEMENTS for the real PDF)."""
    supplements = TABLE_SUPPLEMENTS if supplements is None else supplements
    doc = pymupdf.open(path)
    pages = [list(_span_iter(p)) for p in doc]
    # Pages after the last numbered section are the "Continued in the app" support pages: their boxed entries
    # (Starting Strength, Destroyed, Revived, FAQs...) have no section numbers and must not be folded into
    # the last numbered section.
    last_numbered = max((pno for pno, items in enumerate(pages, start=1)
                         for s in items if s and fonts["heading"] in s[1] and SECTION_NO.match(s[2].strip())), default=0)
    sections = []
    cur = {"section": "", "title": "Introduction", "chapter": "", "page": 1, "text": []}
    heading = []        # consecutive (text, size, font) heading spans not yet claimed by a section number

    def flush_heading(pno):
        nonlocal cur
        if not heading:
            return
        box = [t for t, size, font in heading if _is_box_heading(size, font, fonts)]
        if pno > last_numbered and box:
            sections.append(cur)
            cur = {"section": "", "title": _title(" ".join(box)), "chapter": SUPPORT_CHAPTER, "page": pno,
                   "text": []}
            rest = [t for t, size, font in heading if not _is_box_heading(size, font, fonts)]
            if rest:
                cur["text"].append("\n" + " ".join(rest) + ":\n")
        else:
            cur["text"].append("\n" + " ".join(t for t, *_ in heading) + ":\n")
        heading.clear()

    for pno, items in enumerate(pages, start=1):
        chapter = " ".join(s[2].strip() for s in items if s and s[0] >= 45 and s[2].strip())
        line = []
        for item in items:
            if item is None:
                if line:
                    cur["text"].append("".join(line))
                    line = []
                continue
            size, font, text, bold = item
            t = text.strip()
            if not t:
                line.append(text)
                continue
            # Skip page furniture: chapter titles/numbers, page numbers, flavour mottos.
            if size >= CHAPTER_SIZE or (fonts["page_no"] in font and t.isdigit()) or (t.startswith("++") and t.endswith("++")):
                continue
            if _is_heading(size, font, fonts):
                if line:
                    cur["text"].append("".join(line))
                    line = []
                heading.append((t, size, font))
                continue
            if heading and SECTION_NO.match(t) and fonts["heading"] in font:
                if line:
                    cur["text"].append("".join(line))
                    line = []
                sections.append(cur)
                cur = {"section": t, "title": _title(" ".join(h[0] for h in heading)),
                       "chapter": chapter or cur["chapter"], "page": pno, "text": []}
                heading.clear()
                continue
            flush_heading(pno)
            line.append(text)
        if line:
            cur["text"].append("".join(line))
    flush_heading(len(pages))
    sections.append(cur)

    # A section number can appear twice (e.g. a move type summarised on p13 and defined on p65).
    # Keep both, but label the later/longer one as the definition by merging same-number sections.
    merged: dict[str, dict] = {}
    ordered = []
    for s in sections:
        key = s["section"] or f"_{len(ordered)}"
        if key in merged:
            merged[key]["text"] += ["\n"] + s["text"]
        else:
            merged[key] = s
            ordered.append(s)
    sections = ordered

    chunks = []
    for s in sections:
        body = _clean(" ".join(s["text"]).replace(" \n", "\n"))
        if len(body) < 15 and not s["section"]:
            continue
        parts = _split(body)
        if s["section"] in supplements:  # keep the table as its own chunk so it is retrieved whole
            parts.append(supplements[s["section"]])
        for i, part in enumerate(parts):
            chunks.append({
                "source": source, "section": s["section"], "title": s["title"],
                "chapter": s["chapter"], "page": s["page"], "part": i + 1, "text": part,
            })
    return chunks


def extract_updates(source: str, path) -> list[dict]:
    """Split a rules-updates document on its bold all-caps headings."""
    doc = pymupdf.open(path)
    sections, cur = [], {"title": "Preamble", "page": 1, "text": []}
    for pno, page in enumerate(doc, start=1):
        line_buf, line_heading = [], []
        for item in _span_iter(page):
            if item is None:
                heading = "".join(line_heading).strip()
                body = "".join(line_buf).strip()
                if heading and not body:
                    # consecutive heading lines (wrapped headings) merge into one
                    if cur["text"] or cur["title"] == "Preamble":
                        sections.append(cur)
                        cur = {"title": heading.title(), "page": pno, "text": []}
                    else:
                        cur["title"] += " " + heading.title()
                else:
                    cur["text"].append("".join(line_heading) + "".join(line_buf))
                line_buf, line_heading = [], []
                continue
            size, font, text, bold = item
            t = text.strip()
            is_heading = bold and t and t.upper() == t and size >= 9.5 and not line_buf
            (line_heading if is_heading else line_buf).append(text)
        sections.append(cur)

    chunks = []
    for s in sections:
        body = _clean("\n".join(s["text"]))
        if len(body) < 40:
            continue
        for i, part in enumerate(_split(body)):
            chunks.append({"source": source, "section": "", "title": s["title"], "chapter": "Rules Updates",
                           "page": s["page"], "part": i + 1, "text": part})
    return chunks


def chunk_header(c: dict) -> str:
    sec = f"{c['section']} " if c["section"] else ""
    return f"[{c['source']}, p.{c['page']}] {sec}{c['title']}"


def build() -> None:
    chunks = []
    for source, path, layout in RULE_SOURCES:
        # The demo rulebook prints its tables as text, so it needs no supplements.
        if layout == "numbered":
            part = extract_core(source, path, supplements={} if DEMO else None)
        else:
            part = extract_updates(source, path)
        print(f"  {source}: {len(part)} chunks")
        chunks.extend(part)
    for i, c in enumerate(chunks):
        c["id"] = i

    client = ollama.Client(host=OLLAMA_HOST)
    docs = [f"search_document: {chunk_header(c)}\n{c['text']}" for c in chunks]
    vectors = []
    for i in range(0, len(docs), 32):
        vectors.extend(client.embed(model=EMBED_MODEL, input=docs[i:i + 32]).embeddings)
        print(f"  embedded {min(i + 32, len(docs))}/{len(docs)}", end="\r")
    print()
    mat = np.asarray(vectors, dtype=np.float32)
    mat /= np.linalg.norm(mat, axis=1, keepdims=True)

    RULES_CHUNKS.parent.mkdir(parents=True, exist_ok=True)
    RULES_CHUNKS.write_text(json.dumps(chunks, ensure_ascii=False, indent=1), encoding="utf-8")
    np.save(RULES_EMBEDDINGS, mat)
    print(f"Wrote {len(chunks)} chunks to {RULES_CHUNKS.name} and {RULES_EMBEDDINGS.name}")


if __name__ == "__main__":
    build()
