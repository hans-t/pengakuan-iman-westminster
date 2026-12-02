"""Translate WCF chapters using ai-studio-runner (Chrome Beta, gemini-4-neon Medium)
with deterministic validation, account rotation, and per-chapter checkpoints."""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import config

from ai_studio import _PortLock, _close_cdp_tab, _list_cdp_tabs, unwrap_ai_json

MARKER_RE = re.compile(r"\^([A-Za-z0-9]+)\^")


def _norm_ws(s):
    return re.sub(r"\s+", " ", (s or "")).strip()


def _strip_markers(s):
    # Remove ^key^ markers and normalize spacing before punctuation/quotes
    cleaned = MARKER_RE.sub("", s or "")
    return _norm_ws(cleaned)


def _digits_list(s):
    return re.findall(r"\d+", s or "")


def _parse_chapter_arg(arg):
    out = set()
    for part in arg.split(","):
        part = part.strip()
        if "-" in part:
            a, b = part.split("-", 1)
            out.update(range(int(a), int(b) + 1))
        elif part:
            out.add(int(part))
    return sorted(out)


def build_prompt(raw_ch, refs_ch, glossary, system_prompt, retry_feedback=None):
    payload = {
        "chapter_num": raw_ch["chapter_num"],
        "title_en": raw_ch["title_en"],
        "part": raw_ch["part"],
        "canonical_glossary": glossary["terms"],
        "bible_abbreviations_lai": glossary["bible_abbreviations_lai"],
        "forbidden_archaic_words": glossary["forbidden_archaic_words"],
        "indonesian_references_for_terminology_inspiration": {
            "mississauga": (refs_ch.get("mississauga") or "")[:9000],
            "wikisource": (refs_ch.get("wikisource") or "")[:9000],
            "sarapanpagi": (refs_ch.get("sarapanpagi") or "")[:9000],
        },
        "sections_to_translate": [
            {
                "section_id": s["section_id"],
                "modern_text": s["modern_text"],
                "source_marked_text": s["source_marked_text"],
                "proofs": s["proofs"],
                **({"modern_before_list": s["modern_before_list"],
                    "book_list": s["book_list"],
                    "modern_after_list": s["modern_after_list"]} if "book_list" in s else {}),
            }
            for s in raw_ch["sections"]
        ],
    }
    msg = (
        f"{system_prompt}\n\n"
        f"Translate Westminster Confession of Faith Chapter {raw_ch['chapter_num']} "
        f"({raw_ch['title_en']}) according to the rules above.\n"
        f"CRITICAL REMINDERS:\n"
        f"- In `english_modern_annotated`, copy `modern_text` WORD-FOR-WORD VERBATIM and ONLY insert `^key^` markers.\n"
        f"- Every proof key in `proofs` MUST appear once in `english_modern_annotated`, once in `indonesian_annotated`, and once in `scripture_proofs_id`.\n"
        f"- For section 1.2 (if present), also populate `english_modern_before_list`, `english_modern_after_list`, `indonesian_before_list`, `indonesian_after_list`, and `book_list_id` (39 OT + 27 NT LAI Indonesian book names).\n"
    )
    if retry_feedback:
        msg += f"\nPREVIOUS ATTEMPT VALIDATION ERRORS TO FIX:\n{retry_feedback}\n"
    msg += f"\nINPUT DATA:\n```json\n{json.dumps(payload, ensure_ascii=False, indent=2)}\n```"
    return msg


def validate_chapter_translation(raw_ch, trans_ch):
    errors = []
    if trans_ch.get("chapter_num") != raw_ch["chapter_num"]:
        errors.append(f"chapter_num mismatch: {trans_ch.get('chapter_num')} != {raw_ch['chapter_num']}")

    raw_secs = {s["section_id"]: s for s in raw_ch["sections"]}
    trans_secs = trans_ch.get("sections") or []
    if [s.get("section_id") for s in trans_secs] != [s["section_id"] for s in raw_ch["sections"]]:
        errors.append(f"section_id list mismatch: {[s.get('section_id') for s in trans_secs]}")
        return errors

    for s_tr in trans_secs:
        sid = s_tr["section_id"]
        s_raw = raw_secs[sid]

        # 1. Exact English Modern Version conservation
        got_en_plain = _strip_markers(s_tr.get("english_modern_annotated", ""))
        exp_en_plain = _norm_ws(s_raw["modern_text"])
        if got_en_plain != exp_en_plain:
            errors.append(
                f"{sid}: english_modern_annotated altered source text!\n"
                f"  EXP: {exp_en_plain[:180]}\n  GOT: {got_en_plain[:180]}"
            )

        # 2. Proof marker parity across EN, ID, and Dixhoorn proofs
        exp_keys = [p["key"] for p in s_raw["proofs"]]
        exp_key_set = set(exp_keys)
        en_markers = MARKER_RE.findall(s_tr.get("english_modern_annotated", ""))
        id_all_markers = MARKER_RE.findall(s_tr.get("indonesian_annotated", ""))

        # Separate proof markers from numeric footnote markers when proofs are letters
        if all(k.isalpha() for k in exp_keys):
            id_proof_markers = [m for m in id_all_markers if m.isalpha()]
            id_fn_markers = [m for m in id_all_markers if m.isdigit()]
        else:
            id_proof_markers = [m for m in id_all_markers if m in exp_key_set]
            id_fn_markers = [m for m in id_all_markers if m not in exp_key_set]

        if set(en_markers) != exp_key_set:
            errors.append(f"{sid}: EN proof markers {en_markers} != expected {exp_keys}")
        if set(id_proof_markers) != exp_key_set:
            errors.append(f"{sid}: ID proof markers {id_proof_markers} != expected {exp_keys}")

        # 3. scripture_proofs_id keys and verse-number parity
        sp_id = s_tr.get("scripture_proofs_id") or []
        if [p.get("key") for p in sp_id] != exp_keys:
            errors.append(f"{sid}: scripture_proofs_id keys {[p.get('key') for p in sp_id]} != {exp_keys}")
        else:
            for p_raw, p_id in zip(s_raw["proofs"], sp_id):
                if _digits_list(p_raw["ref_en"]) != _digits_list(p_id.get("ref_id", "")):
                    errors.append(
                        f"{sid} proof ^{p_raw['key']}^ digit mismatch: EN={p_raw['ref_en']!r} vs ID={p_id.get('ref_id')!r}"
                    )

        # 4. Footnote 1:1 parity and superscript ordering (proof marker before footnote marker)
        fn_nums = [str(fn["num"]) for fn in (s_tr.get("footnotes") or [])]
        if set(id_fn_markers) != set(fn_nums):
            errors.append(f"{sid}: footnote markers {id_fn_markers} != footnotes {fn_nums}")
        if all(k.isalpha() for k in exp_keys):
            bad_ord = re.search(r"\^\d+\^\s*\^[a-z]+\^", s_tr.get("indonesian_annotated", ""))
            if bad_ord:
                errors.append(f"{sid}: footnote marker precedes proof marker ({bad_ord.group(0)!r}); put proof marker first.")

        # 5. Special 1.2 book list checks
        if sid == "1.2":
            bl = s_tr.get("book_list_id") or {}
            if len(bl.get("old_testament") or []) != 39 or len(bl.get("new_testament") or []) != 27:
                errors.append(f"1.2: book_list_id counts OT={len(bl.get('old_testament') or [])}, NT={len(bl.get('new_testament') or [])}")
            if not s_tr.get("indonesian_before_list") or not s_tr.get("indonesian_after_list"):
                errors.append("1.2: missing indonesian_before_list or indonesian_after_list")
            en_b = _strip_markers(s_tr.get("english_modern_before_list", ""))
            en_a = _strip_markers(s_tr.get("english_modern_after_list", ""))
            if _norm_ws(en_b + " " + en_a) != exp_en_plain:
                errors.append("1.2: english_modern_before_list + after_list != modern_text")

    return errors


def invoke_neon(email, prompt_text, out_path, schema_path, timeout=360):
    cli_js = os.path.expandvars(r"%APPDATA%\npm\node_modules\ai-studio-runner\bin\cli.js")
    fd_log, tmp_log = tempfile.mkstemp(suffix=".log", prefix="wcf_runner_")
    os.close(fd_log)
    fd_json, tmp_json = tempfile.mkstemp(suffix=".json", prefix="wcf_input_")
    os.close(fd_json)
    tmp_out = f"{out_path}.tmp.{os.getpid()}"
    if os.path.exists(tmp_out):
        os.remove(tmp_out)

    try:
        with open(tmp_json, "w", encoding="utf-8") as jf:
            json.dump({"query": prompt_text}, jf, ensure_ascii=False)

        args = [
            "node", cli_js,
            "--chrome", config.AI_STUDIO_CHROME,
            "--port", str(config.AI_STUDIO_PORT),
            "--email", email,
            "--model", config.AI_STUDIO_MODEL,
            "--thinking", config.AI_STUDIO_THINKING,
            "--timeout", str(timeout),
            "--schema", schema_path,
            "--input-json", tmp_json,
            "--output", tmp_out,
            "--close-tab",
            "--json",
        ]

        with _PortLock(config.AI_STUDIO_PORT):
            before_ids = {t["id"] for t in _list_cdp_tabs(config.AI_STUDIO_PORT) if "id" in t}
            with open(tmp_log, "w", encoding="utf-8") as logf:
                proc = subprocess.Popen(
                    args,
                    stdin=subprocess.DEVNULL,
                    stdout=logf,
                    stderr=subprocess.STDOUT,
                )
                try:
                    rc = proc.wait(timeout=timeout + 30)
                except subprocess.TimeoutExpired:
                    subprocess.run(
                        ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                    for tab in _list_cdp_tabs(config.AI_STUDIO_PORT):
                        tid = tab.get("id")
                        url = (tab.get("url") or "").lower()
                        if tid and tid not in before_ids and "aistudio.google.com" in url:
                            _close_cdp_tab(config.AI_STUDIO_PORT, tid)
                    return 124, "timeout"

        if rc == 0 and os.path.exists(tmp_out) and os.path.getsize(tmp_out) > 0:
            os.replace(tmp_out, out_path)
        else:
            rc = rc or 1

        with open(tmp_log, "r", encoding="utf-8", errors="replace") as logf:
            tail = logf.read()[-2500:]
        return rc, tail
    finally:
        for p in (tmp_log, tmp_json, tmp_out):
            if os.path.exists(p):
                try:
                    os.remove(p)
                except OSError:
                    pass


def translate_chapters(ch_nums, force=False):
    config.ensure_dirs()
    with open(config.WCF_RAW_JSON, "r", encoding="utf-8") as f:
        raw_chapters = {c["chapter_num"]: c for c in json.load(f)["chapters"]}
    with open(config.ID_REFS_JSON, "r", encoding="utf-8") as f:
        refs_all = json.load(f)
    with open(config.GLOSSARY_JSON, "r", encoding="utf-8") as f:
        glossary = json.load(f)
    with open(config.PROMPT_MD, "r", encoding="utf-8") as f:
        sys_prompt = f.read()

    acct_idx = 0
    for ch in ch_nums:
        out_file = os.path.join(config.TRANS_DIR, f"ch_{ch:02d}.json")
        if os.path.exists(out_file) and not force:
            print(f"Ch {ch:02d}: cached at {out_file}, skipping (pass --force to re-run).")
            continue

        raw_ch = raw_chapters[ch]
        refs_ch = refs_all.get(str(ch), {})
        retry_feedback = None
        success = False

        for attempt in range(1, 4):
            prompt_text = build_prompt(raw_ch, refs_ch, glossary, sys_prompt, retry_feedback=retry_feedback)
            raw_out = out_file + ".raw.json"
            email = config.ACCOUNTS[acct_idx % len(config.ACCOUNTS)]
            print(f"Ch {ch:02d} attempt {attempt} via {email} ({config.AI_STUDIO_MODEL} {config.AI_STUDIO_THINKING})...")
            rc, log_tail = invoke_neon(email, prompt_text, raw_out, config.SCHEMA_JSON)
            if rc != 0:
                print(f"  runner rc={rc}; tail:\n{log_tail[-800:]}")
                acct_idx += 1
                continue

            try:
                parsed = unwrap_ai_json(raw_out)
            except Exception as e:
                print(f"  JSON unwrap failed: {e}")
                acct_idx += 1
                continue

            errs = validate_chapter_translation(raw_ch, parsed)
            if not errs:
                # Attach raw metadata (part, historic proofs if any, rcf_year) for downstream PDF builder
                parsed["part"] = raw_ch["part"]
                raw_sec_map = {s["section_id"]: s for s in raw_ch["sections"]}
                for s_tr in parsed["sections"]:
                    sr = raw_sec_map[s_tr["section_id"]]
                    s_tr["proofs_en"] = sr["proofs"]
                    s_tr["is_rcf_revised"] = sr["is_rcf_revised"]
                    s_tr["rcf_year"] = sr["rcf_year"]
                    if "book_list" in sr:
                        s_tr["book_list_en"] = sr["book_list"]
                with open(out_file, "w", encoding="utf-8") as f:
                    json.dump(parsed, f, ensure_ascii=False, indent=2)
                if os.path.exists(raw_out):
                    os.remove(raw_out)
                print(f"Ch {ch:02d}: OK saved ({len(parsed['sections'])} sections).")
                success = True
                break

            print(f"  Validation errors ({len(errs)}):")
            for e in errs[:6]:
                print("   -", e)
            retry_feedback = "\n".join(errs)

        if not success:
            raise RuntimeError(f"Failed to translate and validate Chapter {ch} after 3 attempts.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--chapters", default="1", help="Chapter numbers/ranges, e.g. '1' or '2-33'")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    translate_chapters(_parse_chapter_arg(args.chapters), force=args.force)
