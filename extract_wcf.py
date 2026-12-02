"""Extract all 33 WCF chapters (171 Modern Version sections, paired marked texts,
Scripture proofs, and 1.2 book list) from Dixhoorn's digitized OCR JSON."""

import json
import re
import pymupdf
import config

MARKER_RE = re.compile(r"\^([A-Za-z0-9]+)\^")
SEC_START_RE = re.compile(r"^\*\*(\d+\.\d+)\.?\*\*\s*(.*)$", re.DOTALL)
PROOF_ENTRY_RE = re.compile(r"\^([A-Za-z0-9]+)\^\s*([^^]+)")

CANONICAL_OT_BOOKS = [
    "Genesis", "Exodus", "Leviticus", "Numbers", "Deuteronomy",
    "Joshua", "Judges", "Ruth", "1 Samuel", "2 Samuel",
    "1 Kings", "2 Kings", "1 Chronicles", "2 Chronicles", "Ezra",
    "Nehemiah", "Esther", "Job", "Psalms", "Proverbs",
    "Ecclesiastes", "Song of Solomon", "Isaiah", "Jeremiah", "Lamentations",
    "Ezekiel", "Daniel", "Hosea", "Joel", "Amos",
    "Obadiah", "Jonah", "Micah", "Nahum", "Habakkuk",
    "Zephaniah", "Haggai", "Zechariah", "Malachi",
]

CANONICAL_NT_BOOKS = [
    "Matthew", "Mark", "Luke", "John", "Acts",
    "Romans", "1 Corinthians", "2 Corinthians", "Galatians", "Ephesians",
    "Philippians", "Colossians", "1 Thessalonians", "2 Thessalonians",
    "1 Timothy", "2 Timothy", "Titus", "Philemon", "Hebrews",
    "James", "1 Peter", "2 Peter", "1 John", "2 John", "3 John",
    "Jude", "Revelation",
]


def _clean_space(s):
    return re.sub(r"\s+", " ", (s or "")).strip()


def _append_text(base, extra):
    extra = _clean_space(extra)
    if not extra:
        return base
    if not base:
        return extra
    if base.endswith("-"):
        return base + extra
    return base + " " + extra


def _parse_proof_entries(text):
    entries = []
    for key, ref in PROOF_ENTRY_RE.findall(text):
        ref_clean = _clean_space(ref).rstrip(";")
        entries.append({"key": key, "ref_en": ref_clean})
    return entries


def extract_all():
    config.ensure_dirs()
    with open(config.DIXHOORN_OCR_JSON, "r", encoding="utf-8") as f:
        pages = json.load(f)["pages"]

    chapters = {}
    cur_ch = 0
    is_3col = False
    rcf_year = None
    last_sec = None
    last_proof_sec_id = None
    raw_proofs_by_sec = {}  # (ch, sec_id) -> list[list[dict]]

    for p in pages:
        cl = p.get("chapter_label") or ""
        m_ch = re.match(r"CHAPTER\s+(\d+):", cl)
        if m_ch:
            cur_ch = int(m_ch.group(1))
            title_en = _clean_space(" ".join(p.get("title_lines") or []))
            # Fix title-case cleanly for display while keeping exact wording
            chapters[cur_ch] = {
                "chapter_num": cur_ch,
                "title_en": title_en,
                "part": config.PART_BY_CHAPTER[cur_ch],
                "sections": [],
            }
            is_3col = False
            rcf_year = None
            last_sec = None
            last_proof_sec_id = None

        if cur_ch == 0:
            continue

        for b in p.get("body_blocks", []):
            kind = b.get("kind") or ""
            txt = b.get("text") or ""

            if kind == "confession_headers":
                cols = [c.strip() for c in txt.split(" || ")]
                is_3col = len(cols) == 3
                rcf_year = None
                if is_3col:
                    ym = re.search(r"RCF\s*\((\d{4})\)", cols[1])
                    rcf_year = ym.group(1) if ym else "RCF"

            elif kind == "confession_pair":
                cols = [c.strip() for c in txt.split(" || ")]
                block_rcf = False
                if len(cols) == 3:
                    src_col, mod_col = cols[1], cols[2]
                    block_rcf = True
                elif len(cols) == 2:
                    if cols[1] in ("", "||"):
                        # Historic-only row omitted from RCF/Modern (e.g., 31.2)
                        continue
                    if cols[0].startswith("||"):
                        # 3-column continuation where Historic column is empty (23.3 p326)
                        src_col = cols[0].lstrip("|").strip()
                        mod_col = cols[1]
                        block_rcf = True
                    else:
                        src_col, mod_col = cols[0], cols[1]
                else:
                    # Historic-only continuation (e.g., 22.3 p315)
                    continue

                if not src_col and not mod_col:
                    continue

                sm_mod = SEC_START_RE.match(mod_col)
                sm_src = SEC_START_RE.match(src_col)

                if sm_mod:
                    sec_id = sm_mod.group(1)
                    mod_body = _clean_space(sm_mod.group(2))
                    src_body = _clean_space(sm_src.group(2)) if sm_src else _clean_space(src_col)
                    sec_obj = {
                        "section_id": sec_id,
                        "modern_text": mod_body,
                        "source_marked_text": src_body,
                        "is_rcf_revised": block_rcf,
                        "rcf_year": rcf_year if block_rcf else None,
                        "source_page_start": p["page"],
                    }
                    if sec_id == "1.2":
                        sec_obj["modern_before_list"] = mod_body
                        sec_obj["book_list"] = {
                            "old_testament": list(CANONICAL_OT_BOOKS),
                            "new_testament": list(CANONICAL_NT_BOOKS),
                        }
                        sec_obj["modern_after_list"] = ""
                    chapters[cur_ch]["sections"].append(sec_obj)
                    last_sec = sec_obj
                else:
                    # Continuation of previous section (across page break or after 1.2 book list)
                    if last_sec is None:
                        continue
                    if last_sec["section_id"] == "1.2":
                        last_sec["modern_after_list"] = _append_text(last_sec["modern_after_list"], mod_col)
                    last_sec["modern_text"] = _append_text(last_sec["modern_text"], mod_col)
                    last_sec["source_marked_text"] = _append_text(last_sec["source_marked_text"], src_col)

            elif kind == "scripture_proofs":
                sm_p = SEC_START_RE.match(txt.strip())
                if sm_p:
                    p_sec_id = sm_p.group(1)
                    entries = _parse_proof_entries(sm_p.group(2))
                    raw_proofs_by_sec.setdefault((cur_ch, p_sec_id), []).append(entries)
                    last_proof_sec_id = (cur_ch, p_sec_id)
                elif last_proof_sec_id and last_proof_sec_id[0] == cur_ch:
                    entries = _parse_proof_entries(txt.strip())
                    raw_proofs_by_sec[last_proof_sec_id][-1].extend(entries)

    # Match proofs onto sections and check markers
    mismatches = []
    for ch_num, ch_obj in sorted(chapters.items()):
        for sec in ch_obj["sections"]:
            sid = sec["section_id"]
            # Dixhoorn 2014 print erratum: 6.6 omits superscript ^s^ after 'spiritual,' in Historic Text while listing ^s^ Eph. 4:18 in proofs.
            if sid == "6.6" and "^s^" not in sec["source_marked_text"]:
                sec["source_marked_text"] = sec["source_marked_text"].replace("miseries spiritual,", "miseries spiritual,^s^", 1)
            src_markers = MARKER_RE.findall(sec["source_marked_text"])
            candidates = raw_proofs_by_sec.get((ch_num, sid), [])
            chosen = None
            historic = None
            if len(candidates) == 1:
                chosen = candidates[0]
            elif len(candidates) > 1:
                # Prefer the candidate whose proof keys match source_marked_text markers
                src_set = set(src_markers)
                for cand in reversed(candidates):
                    if {e["key"] for e in cand} == src_set:
                        chosen = cand
                        break
                if chosen is None:
                    chosen = candidates[-1]
                historic = candidates[0] if candidates[0] is not chosen else None
            else:
                chosen = []

            sec["proofs"] = chosen
            if historic:
                sec["historic_proofs"] = historic

            proof_keys = [e["key"] for e in chosen]
            if set(src_markers) != set(proof_keys):
                mismatches.append((ch_num, sid, src_markers, proof_keys))

    # Cross-check source PDF is readable and has expected page count
    src_doc = pymupdf.open(config.DIXHOORN_PDF)
    src_pages = len(src_doc)
    src_doc.close()

    # Static completeness assertions
    assert set(chapters.keys()) == set(range(1, 34)), f"Chapter set mismatch: {sorted(chapters.keys())}"
    total_secs = 0
    for ch_num, exp_cnt in config.EXPECTED_SECTIONS_PER_CHAPTER.items():
        got_cnt = len(chapters[ch_num]["sections"])
        assert got_cnt == exp_cnt, f"Ch {ch_num}: expected {exp_cnt} sections, got {got_cnt}"
        total_secs += got_cnt
    assert total_secs == 171, f"Expected 171 sections, got {total_secs}"
    sec_1_2 = chapters[1]["sections"][1]
    assert len(sec_1_2["book_list"]["old_testament"]) == 39
    assert len(sec_1_2["book_list"]["new_testament"]) == 27

    out = {
        "source_pdf": config.DIXHOORN_PDF,
        "source_pdf_pages": src_pages,
        "total_chapters": 33,
        "total_sections": total_secs,
        "marker_mismatches": mismatches,
        "chapters": [chapters[i] for i in range(1, 34)],
    }
    with open(config.WCF_RAW_JSON, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)

    print(f"Extracted {len(chapters)} chapters, {total_secs} sections (src PDF {src_pages} pp).")
    print(f"Proof marker mismatches vs source_marked_text: {len(mismatches)}")
    for mm in mismatches:
        print("  MISMATCH:", mm)


if __name__ == "__main__":
    extract_all()
