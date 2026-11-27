import pymupdf

doc = pymupdf.open("data/raw/rules/warhammer40k_11th_core_rules.pdf")
print("Datasheet pages:", [i + 1 for i, p in enumerate(doc) if "UNIT COMPOSITION" in p.get_text()])
print("Near-empty pages:", [i + 1 for i, p in enumerate(doc) if len(p.get_text().strip()) < 50])