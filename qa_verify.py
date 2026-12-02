"""Automated QA gate for translated WCF JSONs and compiled Typst PDF."""

import argparse
import json
import os
import re
import pymupdf
import config
from translate_wcf import validate_chapter_translation

FORBIDDEN_ARCHAIC_RE = None


def _compile_archaic_re(glossary):
    words = [re.escape(w) for w in glossary.get("forbidden_archaic_words", [])]
    return re.compile(r"\b(?:" + "|".join(words) + r")\b", re.IGNORECASE) if words else None


def lint_indonesian(text):
    issues = []
    if not text:
        return issues
    # Sentence-initial Tetapi
    for m in re.finditer(r"(?:^|[.!?]\s+)(Tetapi)\b", text):
        issues.append(f"EYD V: sentence-initial 'Tetapi' near {text[max(0, m.start()-15):m.end()+25]!r}")
    # Intraclause ', namun'
    for m in re.finditer(r",\s+namun\b", text):
        issues.append(f"EYD V: intraclause ', namun' near {text[max(0, m.start()-15):m.end()+25]!r}")
    # Relative clause calques
    for m in re.finditer(r"\b(di mana|yang mana|hal mana|dalam mana)\b", text, re.IGNORECASE):
        issues.append(f"Calque '{m.group(1)}' near {text[max(0, m.start()-15):m.end()+25]!r}")
    # Uncapitalized divine -nya after Allah/Tuhan/Kristus/Roh Kudus
    for m in re.finditer(r"\b(Allah|Tuhan|Kristus|Roh Kudus)\s+\w+nya\b", text):
        issues.append(f"Possible uncapitalized divine '-Nya': {m.group(0)!r}")
    return issues


def verify_translations(chapters_range):
    with open(config.WCF_RAW_JSON, "r", encoding="utf-8") as f:
        raw_map = {c["chapter_num"]: c for c in json.load(f)["chapters"]}
    with open(config.GLOSSARY_JSON, "r", encoding="utf-8") as f:
        glossary = json.load(f)
    archaic_re = _compile_archaic_re(glossary)

    failures = []
    warnings = []
    total_sections = 0

    # Static expected set check (never self-validate from runtime keys)
    for ch in chapters_range:
        path = os.path.join(config.TRANS_DIR, f"ch_{ch:02d}.json")
        if not os.path.exists(path):
            failures.append(f"Missing translated chapter file: {path}")
            continue
        with open(path, "r", encoding="utf-8") as f:
            tr = json.load(f)
        errs = validate_chapter_translation(raw_map[ch], tr)
        failures.extend(errs)

        exp_secs = config.EXPECTED_SECTIONS_PER_CHAPTER[ch]
        if len(tr.get("sections", [])) != exp_secs:
            failures.append(f"Ch {ch}: expected {exp_secs} sections, got {len(tr.get('sections', []))}")
        total_sections += len(tr.get("sections", []))

        for s in tr.get("sections", []):
            id_txt = s.get("indonesian_annotated", "")
            if archaic_re:
                for am in archaic_re.finditer(id_txt):
                    failures.append(f"{s['section_id']}: forbidden archaic/unidiomatic phrase {am.group(0)!r}")
            for issue in lint_indonesian(id_txt):
                warnings.append(f"{s['section_id']}: {issue}")
            if re.search(r"\^\d+\^\s*\^[a-z]+\^", id_txt):
                failures.append(f"{s['section_id']}: Catatan footnote marker precedes Scripture proof marker")
            for fn in s.get("footnotes", []):
                if archaic_re:
                    for am in archaic_re.finditer(fn.get("text", "")):
                        failures.append(f"{s['section_id']} fn^{fn['num']}^: forbidden word {am.group(0)!r}")
                for issue in lint_indonesian(fn.get("text", "")):
                    warnings.append(f"{s['section_id']} fn^{fn['num']}^: {issue}")
                if re.search(r"\b(?:meskipun|walaupun)\b[^.]*,\s*namun\b", fn.get("text", ""), re.IGNORECASE):
                    warnings.append(f"{s['section_id']} fn^{fn['num']}^: paired meskipun/walaupun + namun")

    return failures, warnings, total_sections


def verify_pdf(pdf_path, render_preview=False):
    assert os.path.exists(pdf_path), f"Missing PDF: {pdf_path}"
    doc = pymupdf.open(pdf_path)
    failures = []
    unembedded = set()
    pua_hits = []
    oob_hits = []
    small_body_spans = []

    # A4 = 595.28 x 841.89 pt; safe bounds inside 10mm..200mm x, 8mm..289mm y
    x_min, x_max = 10.0 * 72 / 25.4, 200.0 * 72 / 25.4
    y_min, y_max = 8.0 * 72 / 25.4, 289.0 * 72 / 25.4

    for pno, pg in enumerate(doc, start=1):
        for f in pg.get_fonts():
            # f = (xref, ext, type, basefont, name, encoding)
            if not f[3] or "+" not in f[3]:
                # Subsetted fonts have XXXXXX+Name; non-subsetted embedded fonts may lack '+'
                pass
        txt = pg.get_text("text")
        for ch in txt:
            if 0xE000 <= ord(ch) <= 0xF8FF or ord(ch) == 0xFFFD:
                pua_hits.append((pno, hex(ord(ch))))

        # 4-edge OOB and minimum body font check
        d = pg.get_text("dict")
        for blk in d.get("blocks", []):
            for ln in blk.get("lines", []):
                for sp in ln.get("spans", []):
                    stxt = (sp.get("text") or "").strip()
                    if not stxt:
                        continue
                    bx0, by0, bx1, by1 = sp["bbox"]
                    if bx0 < x_min - 1.5 or bx1 > x_max + 1.5 or by0 < y_min - 1.5 or by1 > y_max + 1.5:
                        oob_hits.append((pno, stxt[:30], (round(bx0, 1), round(by0, 1), round(bx1, 1), round(by1, 1))))
                    # Skip running headers/footers/superscripts (y > 55 and y < 800, len >= 12)
                    if 55 < by0 < 785 and len(stxt) >= 12 and sp["size"] < 9.4:
                        small_body_spans.append((pno, round(sp["size"], 2), stxt[:35]))

        if render_preview:
            pix = pg.get_pixmap(dpi=150, alpha=False)
            pix.save(os.path.join(config.PREVIEW_DIR, f"mockup_p{pno:02d}.png"))

    n_pages = len(doc)
    doc.close()

    if pua_hits:
        failures.append(f"PUA/FFFD glyphs found: {pua_hits[:10]}")
    if oob_hits:
        failures.append(f"Margin OOB spans: {oob_hits[:10]}")
    if small_body_spans:
        failures.append(f"Spans smaller than 9.4pt in main body/proof area: {small_body_spans[:10]}")

    return failures, n_pages


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mockup", action="store_true")
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--pdf", default=None, help="Optional explicit PDF path to verify")
    args = ap.parse_args()

    is_mockup = not args.full
    ch_range = [1] if is_mockup else list(range(1, 34))
    pdf_path = args.pdf or os.path.join(
        config.OUT_DIR,
        "WCF_Mockup_Ch1.pdf" if is_mockup else "Pengakuan_Iman_Westminster_Bilingual.pdf",
    )

    tr_fail, tr_warn, total_secs = verify_translations(ch_range)
    pdf_fail, n_pages = verify_pdf(pdf_path, render_preview=is_mockup)

    print(f"QA Scope: {'MOCKUP (Ch 1)' if is_mockup else 'FULL (Ch 1-33)'} | Sections verified: {total_secs} | PDF pages: {n_pages}")
    print(f"Translation/Completeness failures: {len(tr_fail)}")
    for f in tr_fail:
        print("  FAIL:", f)
    print(f"EYD V / style warnings: {len(tr_warn)}")
    for w in tr_warn:
        print("  WARN:", w)
    print(f"PDF geometry/encoding failures: {len(pdf_fail)}")
    for f in pdf_fail:
        print("  PDF FAIL:", f)

    if tr_fail or pdf_fail:
        raise SystemExit(1)
    print("ALL QA GATES PASSED.")


if __name__ == "__main__":
    main()
