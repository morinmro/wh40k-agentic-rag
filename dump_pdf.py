from pathlib import Path
import pymupdf

doc = pymupdf.open("data/raw/rules/warhammer40k_11th_core_rules.pdf")
out = []
for i, page in enumerate(doc, start=1):
    out.append(f"\n===== PAGE {i} =====\n")
    out.append(page.get_text("text", sort=True))

Path("data/processed/core_rules_dump.txt").write_text("".join(out), encoding="utf-8")
print("Wrote dump for", len(doc), "pages")