import pymupdf  # if this import fails on an older install, use: import fitz as pymupdf

doc = pymupdf.open("data/raw/rules/warhammer40k_11th_core_rules.pdf")
print("Pages:", len(doc))

for i in (0, 5, 10):
    if i < len(doc):
        text = doc[i].get_text()
        print(f"\n--- Page {i + 1} ({len(text)} characters) ---")
        print(text[:500])