#!/usr/bin/env python3
"""
Paper2Paper-Skill Deterministic Code Gate (scripts/code_gate.py)

Cross-domain, lightweight verification utility providing three deterministic gates:
  1. scan-corpus : Inventory local Chinese target-journal & domain CN/EN literature,
                   extract level 1/2/3 headings, table/figure captions, conclusion
                   format, clean body Chinese char counts, and micro style fingerprint.
  2. check-unit  : Pre-submission unit gate checking pure Chinese chars, semicolons,
                   parenthesis density & mixed/overloaded brackets, Word submission
                   punctuation vs printed-PDF leakage, zero-hit term frequency alarm
                   against local Chinese corpus, and method-matched verbatim sentences.
  3. check-docx  : Six-dimension Word (.docx) engineering check (pure stdlib):
                   residual colored/red text, orphan word/media files, image aspect-ratio
                   distortion (0.00% stretch target), native OMML presence, hidden
                   docProps metadata, and old-term residuals (protecting References).
"""

from __future__ import annotations

import argparse
import os
import re
import struct
import sys
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


# ---------------------------------------------------------------------------
# PDF / Text extraction (graceful fallback across available PDF libraries)
# ---------------------------------------------------------------------------

def read_document_text(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in {".txt", ".md", ".csv", ".tsv"}:
        return path.read_text(encoding="utf-8", errors="ignore")
    if ext == ".pdf":
        # Try PyMuPDF (fitz) first
        try:
            import fitz  # type: ignore
            doc = fitz.open(str(path))
            pages = [page.get_text("text") for page in doc]
            doc.close()
            return "\n".join(pages)
        except ImportError:
            pass
        # Fallback to pypdf
        try:
            from pypdf import PdfReader  # type: ignore
            reader = PdfReader(str(path))
            return "\n".join((p.extract_text() or "") for p in reader.pages)
        except ImportError:
            pass
        # Fallback to pdfplumber
        try:
            import pdfplumber  # type: ignore
            with pdfplumber.open(str(path)) as pdf:
                return "\n".join((p.extract_text() or "") for p in pdf.pages)
        except ImportError:
            return ""
    return ""


def load_corpus_texts(directory: Path, exts=(".pdf", ".txt", ".md")) -> dict[str, str]:
    docs: dict[str, str] = {}
    if not directory.exists():
        return docs
    for p in sorted(directory.rglob("*")):
        if p.is_file() and p.suffix.lower() in exts:
            txt = read_document_text(p)
            if txt.strip():
                docs[p.relative_to(directory).as_posix()] = txt
    return docs


def count_chinese_chars(text: str) -> int:
    return len(re.findall(r"[\u4e00-\u9fff]", text))


def strip_captions_and_headers(text: str) -> str:
    """Remove common figure/table caption lines and page headers for cleaner body count."""
    cleaned_lines = []
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        if re.match(r"^(表|图|附表|附图|Table|Fig\.?)\s*[S]?\d+", s):
            continue
        if re.match(r"^\d{1,4}$", s):
            continue
        cleaned_lines.append(s)
    return "\n".join(cleaned_lines)


def split_before_references(text: str) -> tuple[str, str]:
    m = re.search(r"(?:^|\n)\s*(参考文献|References|REFERENCES)\s*(?:\n|$)", text)
    if m:
        return text[: m.start()], text[m.start() :]
    return text, ""


# ---------------------------------------------------------------------------
# Subcommand 1: scan-corpus
# ---------------------------------------------------------------------------

def cmd_scan_corpus(args: argparse.Namespace) -> int:
    target_dir = Path(args.target_dir)
    if not target_dir.exists():
        print(f"[ERROR] Target directory not found: {target_dir}")
        return 1

    all_target_files = [
        p for p in sorted(target_dir.rglob("*"))
        if p.is_file() and p.suffix.lower() in {".pdf", ".txt", ".md"}
    ]
    print(f"=== 1. LOCAL CORPUS INVENTORY ===")
    print(f"Target-journal directory : {target_dir} ({len(all_target_files)} files)")

    if args.domain_dir:
        for d_str in args.domain_dir:
            d = Path(d_str)
            if d.exists():
                d_files = [
                    p for p in sorted(d.rglob("*"))
                    if p.is_file() and p.suffix.lower() in {".pdf", ".txt", ".md"}
                ]
                print(f"Domain CN/EN directory   : {d} ({len(d_files)} files)")
                for f in d_files[:30]:
                    print(f"  - {f.relative_to(d).as_posix()}")
                if len(d_files) > 30:
                    print(f"  ... (+{len(d_files) - 30} more)")
            else:
                print(f"Domain CN/EN directory   : {d} [NOT FOUND]")

    docs = load_corpus_texts(target_dir)
    if not docs:
        print("[WARN] No readable text extracted from target directory. "
              "Ensure pymupdf/pypdf/pdfplumber is installed for PDFs.")
        return 0

    fp_stats = Counter()
    print(f"\n=== 2. TARGET-JOURNAL STRUCTURE, LEVEL 1-3 HEADINGS, TABLES & CONCLUSIONS (n={len(docs)}) ===")

    # Regexes for level 1, 2, 3 headings (allowing spaces between number and Chinese heading)
    h1_re = re.compile(r"^([1-6])\s+([\u4e00-\u9fff][^\n]{1,35})$")
    h2_re = re.compile(r"^([1-6]\.\d+)\s+([\u4e00-\u9fffA-Za-z][^\n]{1,45})$")
    h3_re = re.compile(r"^([1-6]\.\d+\.\d+)\s+([\u4e00-\u9fffA-Za-z][^\n]{1,50})$")
    tab_re = re.compile(r"^(表\s*\d+[^\n]{0,60})$")
    fig_re = re.compile(r"^(图\s*\d+[^\n]{0,60})$")

    for name, raw_text in docs.items():
        body, _ = split_before_references(raw_text)
        lines = [ln.strip() for ln in body.splitlines() if ln.strip()]

        h1s, h2s, h3s, tabs, figs = [], [], [], [], []
        for ln in lines:
            if h3_re.match(ln):
                h3s.append(ln)
            elif h2_re.match(ln):
                h2s.append(ln)
            elif h1_re.match(ln):
                h1s.append(ln)
            elif tab_re.match(ln) and len(ln) <= 65:
                tabs.append(ln)
            elif fig_re.match(ln) and len(ln) <= 65:
                figs.append(ln)

        # Fingerprint checks
        abs_match = re.search(r"摘\s*要[\s:：]*(.{10,1600}?)(?:关键词|Key\s*words)", body, re.S)
        abs_text = abs_match.group(1) if abs_match else body[:1200]
        if "该研究" in abs_text:
            fp_stats["abstract_该研究"] += 1
        if "本研究" in abs_text:
            fp_stats["abstract_本研究"] += 1

        p_low = len(re.findall(r"(?<![A-Za-z])p\s*[<>=≤≥]\s*0?\.\d+", body))
        p_up = len(re.findall(r"(?<![A-Za-z])P\s*[<>=≤≥]\s*0?\.\d+", body))
        if p_low > p_up and p_low > 0:
            fp_stats["p_lowercase"] += 1
        elif p_up > p_low and p_up > 0:
            fp_stats["p_uppercase"] += 1

        if re.search(r"(?<!\d)\d{1,2}\s\d{3}(?!\d)", body):
            fp_stats["thousand_space"] += 1
        if re.search(r"(?<!\d)\d{1,2},\d{3}(?!\d)", body):
            fp_stats["thousand_comma"] += 1

        if re.search(r"图\s*\d+[A-Z]", body):
            fp_stats["subfig_UPPER_A"] += 1
        if re.search(r"图\s*\d+\s*[\(（][a-z][\)）]", body):
            fp_stats["subfig_lower_a"] += 1

        if re.search(r"[\(（][^()（）]{2,40},\s*(?:19|20)\d{2}[\)）]", body):
            fp_stats["cite_author_year"] += 1
        if re.search(r"\[\d+(?:[-–,]\d+)*\]", body):
            fp_stats["cite_sequential"] += 1

        # Printed PDF half-width comma detection
        hw_commas = len(re.findall(r"[\u4e00-\u9fff],\s", body))
        fw_commas = len(re.findall(r"[\u4e00-\u9fff]，", body))
        if hw_commas > fw_commas and hw_commas > 20:
            fp_stats["pdf_typeset_halfwidth_comma"] += 1

        # Conclusion format check
        concl_m = re.search(r"(?:^|\n)\s*[345]\s+结论\s*\n(.*)", body, re.S)
        concl_style = "无独立结论节"
        if concl_m:
            c_txt = strip_captions_and_headers(concl_m.group(1))[:2000]
            c_cn = count_chinese_chars(c_txt)
            has_num = bool(re.search(r"(?:^|\n)\s*(?:\(\d\)|\d[)）.、])", c_txt))
            concl_style = f"独立结论节({'分条' if has_num else '整段'}, ~{c_cn}纯汉字)"
            fp_stats["has_conclusion"] += 1
            fp_stats["conclusion_numbered" if has_num else "conclusion_paragraph"] += 1
            if "本研究" in c_txt:
                fp_stats["conclusion_本研究"] += 1
            if "该研究" in c_txt:
                fp_stats["conclusion_该研究"] += 1

        if h3s:
            fp_stats["uses_level3_headings"] += 1
        if any(re.match(r"^2\.\d+\.\d+", x) for x in h3s):
            fp_stats["results_uses_level3"] += 1

        clean_cn = count_chinese_chars(strip_captions_and_headers(body))
        print(f"\n[{name}] body~{clean_cn}纯汉字 | p_low={p_low}, P_up={p_up} | {concl_style}")
        print(f"  L1: {h1s[:8]}")
        print(f"  L2: {h2s[:15]}")
        if h3s:
            print(f"  L3: {h3s[:12]}")
        if tabs:
            print(f"  Tables ({len(tabs)}): {tabs[:6]}")
        if figs:
            print(f"  Figures ({len(figs)}): {figs[:6]}")

    print(f"\n=== 3. MICRO STYLE FINGERPRINT SUMMARY (n={len(docs)}) ===")
    for k, v in sorted(fp_stats.items()):
        print(f"  {k:<30}: {v} / {len(docs)}")
    if fp_stats["pdf_typeset_halfwidth_comma"] > 0:
        print(
            "  [NOTE] Target-journal published PDFs use half-width ', ' typesetting. "
            "Do NOT blindly copy printed-PDF half-width commas into Chinese Word manuscripts "
            "unless required by the journal's Author Guidelines."
        )
    return 0


# ---------------------------------------------------------------------------
# Subcommand 2: check-unit
# ---------------------------------------------------------------------------

LATIN_BINOMIAL_RE = re.compile(r"^[A-Z][a-z]+(?:\.|\s+[a-z]+)(?:\s+(?:var\.|subsp\.|f\.)\s+[a-z]+)?$")


def extract_parentheses(text: str) -> list[tuple[str, str]]:
    """Return list of (raw_bracket_text, inner_text) for both () and （）."""
    results = []
    for m in re.finditer(r"([\(（])([^\(\)（）]{1,160})([\)）])", text):
        results.append((m.group(0), m.group(2).strip()))
    return results


def is_mixed_overloaded_bracket(inner: str) -> bool:
    """Flag brackets mixing prose values + stats + figure refs or overly packed."""
    has_stat = bool(re.search(r"(?:[pP]\s*[<>=≤≥]|χ²|chi|F\s*=|t\s*=|r\s*=|R²|H\s*=|W\s*=|Holm|Bonferroni)", inner))
    has_fig_or_tab = bool(re.search(r"(?:图|表|Fig|Table)\s*\d+", inner))
    has_chinese_val = bool(re.search(r"\d+(?:\.\d+)?\s*(?:%|种|株|个|次|m|cm|kg|g)", inner))
    # Pure (χ² = 6.20, p = 0.102; 图1A) is acceptable in some journals;
    # Flag if mixing Chinese numeric value/percentage WITH stats or fig ref, or >3 separators
    if has_chinese_val and (has_stat or has_fig_or_tab):
        return True
    if len(re.findall(r"[,，;；]", inner)) >= 3 and len(inner) >= 24:
        return True
    return False


def cmd_check_unit(args: argparse.Namespace) -> int:
    draft_path = Path(args.draft)
    if not draft_path.exists():
        print(f"[ERROR] Draft file not found: {draft_path}")
        return 1

    text = draft_path.read_text(encoding="utf-8", errors="ignore").strip()
    cn_chars = count_chinese_chars(text)
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    semicolons_outside = len(re.findall(r"[；;]", re.sub(r"[\(（][^\(\)（）]*[\)）]", "", text)))

    sentences = [s.strip() for s in re.split(r"[。！？\n]+", text) if count_chinese_chars(s) > 0]
    longest_sent = max(sentences, key=count_chinese_chars) if sentences else ""

    parens = extract_parentheses(text)
    latin_parens = [(r, i) for r, i in parens if LATIN_BINOMIAL_RE.match(i)]
    biz_parens = [(r, i) for r, i in parens if not LATIN_BINOMIAL_RE.match(i)]
    mixed_parens = [(r, i) for r, i in biz_parens if is_mixed_overloaded_bracket(i)]
    density = (len(biz_parens) / cn_chars * 100) if cn_chars else 0.0

    # Check half-width comma/colon in Chinese prose outside parentheses
    prose_no_parens = re.sub(r"[\(（][^\(\)（）]*[\)）]", "", text)
    hw_prose_commas = len(re.findall(r"[\u4e00-\u9fff%\)）],\s*", prose_no_parens))
    fw_prose_commas = len(re.findall(r"[\u4e00-\u9fff%\)）]，", prose_no_parens))

    print("=== 1. UNIT PROSE, BRACKET & PUNCTUATION GATE ===")
    print(f"Pure Chinese chars      : {cn_chars}")
    print(f"Paragraphs              : {len(paragraphs)}")
    print(f"Semicolons (outside ()) : {semicolons_outside}")
    print(f"Longest sentence        : {count_chinese_chars(longest_sent)} Chinese chars")
    print(f"Business brackets       : {len(biz_parens)} ({density:.2f} / 100 chars; Latin binomials={len(latin_parens)})")
    print(f"Bracket list            : {[i for _, i in biz_parens]}")
    if mixed_parens:
        print(f"[RED FLAG] Mixed/overloaded brackets ({len(mixed_parens)}): {[r for r, _ in mixed_parens]}")
    else:
        print("[PASS] Mixed/overloaded brackets: 0")

    if hw_prose_commas > 0 and fw_prose_commas == 0:
        print(f"[WARN] Chinese prose uses half-width commas ({hw_prose_commas} hits, 0 full-width). "
              "Verify Word submission punctuation policy (usually full-width '，' in Chinese prose).")
    elif hw_prose_commas > 0 and fw_prose_commas > 0:
        print(f"[RED FLAG] Mixed half-width ({hw_prose_commas}) and full-width ({fw_prose_commas}) commas in Chinese prose!")
    else:
        print(f"[PASS] Chinese prose commas consistent (full-width={fw_prose_commas}, half-width={hw_prose_commas})")

    # Load local Chinese corpus if provided
    docs: dict[str, str] = {}
    if args.corpus_dir:
        docs = load_corpus_texts(Path(args.corpus_dir))
        print(f"\nLoaded target-journal corpus: {len(docs)} documents")

    # 2. Zero-hit term frequency alarm
    if args.terms:
        terms = [t.strip() for t in re.split(r"[,，;；]+", args.terms) if t.strip()]
        print(f"\n=== 2. ZERO-HIT TERM FREQUENCY ALARM ({len(terms)} terms vs {len(docs)} corpus docs) ===")
        if not docs:
            print("[WARN] --corpus-dir not provided or unreadable; skipped corpus frequency check.")
        else:
            for term in terms:
                total_hits = 0
                doc_hits = 0
                for _, body in docs.items():
                    c = body.count(term)
                    if c > 0:
                        total_hits += c
                        doc_hits += 1
                flag = "[RED FLAG: 0 HITS — verify published source or replace!]" if total_hits == 0 else "[OK]"
                print(f"  {term:<18}: {total_hits:>4} hits in {doc_hits:>2}/{len(docs)} docs  {flag}")

    # 3. Method-matched verbatim sentence retrieval
    if args.methods:
        methods = [m.strip() for m in re.split(r"[,，;；]+", args.methods) if m.strip()]
        print(f"\n=== 3. METHOD-MATCHED VERBATIM SENTENCES (max {args.max_examples} per method) ===")
        if not docs:
            print("[WARN] --corpus-dir not provided or unreadable; skipped method lookup.")
        else:
            for kw in methods:
                print(f"\n--- Method keyword: `{kw}` ---")
                found = 0
                pat = re.compile(re.escape(kw), re.IGNORECASE)
                for name, raw_text in docs.items():
                    body, _ = split_before_references(raw_text)
                    # Strip headings, captions, and keyword lines so sentences stay clean
                    clean_lines = []
                    for ln in body.splitlines():
                        s = ln.strip()
                        if not s:
                            clean_lines.append("")
                            continue
                        if re.match(r"^([1-6](?:\.\d+){0,2}\s+|表\s*\d+|图\s*\d+|摘\s*要|关键词)", s):
                            clean_lines.append("")
                            continue
                        clean_lines.append(s)
                    # Join soft-wrapped lines inside paragraphs, split cleanly on paragraph/sentence boundaries
                    joined = "\n".join(clean_lines)
                    for para in re.split(r"\n{2,}", joined):
                        flat_para = re.sub(r"\s*\n\s*", "", para).strip()
                        for sent in re.split(r"(?<=[。！？])", flat_para):
                            sent = sent.strip()
                            if pat.search(sent) and 12 <= len(sent) <= 260:
                                print(f"  [{name}] {sent}")
                                found += 1
                                if found >= args.max_examples:
                                    break
                        if found >= args.max_examples:
                            break
                    if found >= args.max_examples:
                        break
                if found == 0:
                    print("  [0 hits in local corpus — consider searching additional method-matched Chinese papers]")

    return 0


# ---------------------------------------------------------------------------
# Subcommand 3: check-docx (pure Python stdlib, 0 external deps)
# ---------------------------------------------------------------------------

def get_image_dimensions(data: bytes) -> tuple[int, int] | None:
    """Parse PNG or JPEG pixel width/height using pure stdlib."""
    # PNG
    if data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) >= 24:
        w, h = struct.unpack(">II", data[16:24])
        return (w, h) if w > 0 and h > 0 else None
    # JPEG
    if data.startswith(b"\xff\xd8"):
        i = 2
        n = len(data)
        while i + 9 < n:
            if data[i] != 0xFF:
                i += 1
                continue
            while i < n and data[i] == 0xFF:
                i += 1
            if i >= n:
                break
            marker = data[i]
            i += 1
            if marker in (0xD8, 0xD9, 0x01) or (0xD0 <= marker <= 0xD7):
                continue
            if i + 2 > n:
                break
            seg_len = struct.unpack(">H", data[i : i + 2])[0]
            if marker in (0xC0, 0xC1, 0xC2, 0xC3) and i + 7 < n:
                h, w = struct.unpack(">HH", data[i + 3 : i + 7])
                return (w, h) if w > 0 and h > 0 else None
            i += seg_len
    return None


def cmd_check_docx(args: argparse.Namespace) -> int:
    docx_path = Path(args.docx)
    if not docx_path.exists():
        print(f"[ERROR] DOCX file not found: {docx_path}")
        return 1

    print(f"=== DOCX 6-DIM ENGINEERING GATE: {docx_path.name} ===")
    ns = {
        "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
        "m": "http://schemas.openxmlformats.org/officeDocument/2006/math",
        "wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing",
        "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
        "pic": "http://schemas.openxmlformats.org/drawingml/2006/picture",
        "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    }

    with zipfile.ZipFile(docx_path, "r") as zf:
        names = set(zf.namelist())
        doc_xml = zf.read("word/document.xml")
        root = ET.fromstring(doc_xml)

        # 1. Extract paragraphs (tracking where References start)
        body_texts = []
        ref_texts = []
        in_refs = False
        colored_runs = []

        for p in root.findall(".//w:p", ns):
            p_text = "".join(t.text or "" for t in p.findall(".//w:t", ns))
            stripped = p_text.strip()
            if re.match(r"^(参考文献|References|REFERENCES)\s*$", stripped):
                in_refs = True
            if in_refs:
                ref_texts.append(p_text)
            else:
                body_texts.append(p_text)

            for r in p.findall(".//w:r", ns):
                r_text = "".join(t.text or "" for t in r.findall(".//w:t", ns)).strip()
                if not r_text:
                    continue
                col = r.find(".//w:rPr/w:color", ns)
                if col is not None:
                    val = (col.attrib.get(f"{{{ns['w']}}}val") or "").upper()
                    if val and val not in {"AUTO", "000000"}:
                        colored_runs.append((val, r_text[:40]))

        # 2. Colored / red revision residuals
        print(f"1. Colored/red revision runs : {len(colored_runs)}")
        for val, snippet in colored_runs[:10]:
            print(f"   [RED FLAG] color=#{val}: {snippet}")

        # 3. Native OMML formula count
        omml_count = len(root.findall(".//m:oMath", ns))
        print(f"2. Native OMML math objects  : {omml_count}")

        # 4. Orphan media files
        media_files = {n for n in names if n.startswith("word/media/")}
        referenced_media = set()
        rels_map: dict[str, str] = {}
        for rel_name in names:
            if rel_name.startswith("word/_rels/") and rel_name.endswith(".rels"):
                rel_root = ET.fromstring(zf.read(rel_name))
                for rel in rel_root:
                    target = rel.attrib.get("Target", "")
                    rid = rel.attrib.get("Id", "")
                    if "media/" in target:
                        norm = "word/" + target.lstrip("./").replace("\\", "/")
                        if not norm.startswith("word/media/"):
                            norm = "word/media/" + Path(target).name
                        referenced_media.add(norm)
                        if rel_name == "word/_rels/document.xml.rels":
                            rels_map[rid] = norm
        orphans = sorted(media_files - referenced_media)
        print(f"3. Media files / Orphans     : {len(media_files)} total, {len(orphans)} orphans")
        for o in orphans:
            print(f"   [RED FLAG] orphan media: {o}")

        # 5. Image aspect-ratio distortion check (0.00% target)
        stretch_issues = 0
        checked_imgs = 0
        for drawing in root.findall(".//w:drawing", ns):
            ext_el = drawing.find(".//wp:extent", ns)
            blip_el = drawing.find(".//a:blip", ns)
            if ext_el is None or blip_el is None:
                continue
            cx = int(ext_el.attrib.get("cx", "0"))
            cy = int(ext_el.attrib.get("cy", "0"))
            rid = blip_el.attrib.get(f"{{{ns['r']}}}embed", "")
            media_path = rels_map.get(rid)
            if not media_path or media_path not in names or cx <= 0 or cy <= 0:
                continue
            dims = get_image_dimensions(zf.read(media_path))
            if dims:
                checked_imgs += 1
                w, h = dims
                xml_ratio = cx / cy
                px_ratio = w / h
                diff_pct = abs(xml_ratio / px_ratio - 1.0) * 100.0
                status = "[RED FLAG]" if diff_pct > 0.5 else "[PASS]"
                if diff_pct > 0.5:
                    stretch_issues += 1
                print(f"   Image {Path(media_path).name}: {w}x{h}px | stretch={diff_pct:.2f}% {status}")
        print(f"4. Checked embedded images   : {checked_imgs} (stretch >0.5% issues: {stretch_issues})")

        # 6. Hidden docProps metadata inspection
        print("5. Hidden docProps metadata  :")
        for prop_file in ("docProps/core.xml", "docProps/app.xml"):
            if prop_file in names:
                p_root = ET.fromstring(zf.read(prop_file))
                kvs = []
                for child in p_root:
                    tag = child.tag.split("}")[-1]
                    val = (child.text or "").strip()
                    if val and tag in {"title", "subject", "creator", "lastModifiedBy", "keywords", "Company", "Template"}:
                        kvs.append(f"{tag}={val}")
                print(f"   {prop_file}: {', '.join(kvs) if kvs else '(clean)'}")

        # 7. Old-term residual scan (BODY ONLY — protects References original titles!)
        if args.old_terms:
            body_joined = "\n".join(body_texts)
            ref_joined = "\n".join(ref_texts)
            terms = [t.strip() for t in re.split(r"[,，;；]+", args.old_terms) if t.strip()]
            print(f"6. Old-term residuals (body only; References protected):")
            for t in terms:
                b_cnt = body_joined.count(t)
                r_cnt = ref_joined.count(t)
                status = "[RED FLAG]" if b_cnt > 0 else "[PASS]"
                print(f"   `{t}`: body={b_cnt} {status} (references={r_cnt}, protected)")

    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Paper2Paper-Skill Deterministic Code Gate")
    sub = parser.add_subparsers(dest="command", required=True)

    p1 = sub.add_parser("scan-corpus", help="Stage 1: scan target-journal & domain CN/EN corpus")
    p1.add_argument("--target-dir", required=True, help="Directory of target-journal PDFs/TXTs")
    p1.add_argument("--domain-dir", action="append", help="Optional domain CN/EN literature directories (repeatable)")
    p1.set_defaults(func=cmd_scan_corpus)

    p2 = sub.add_parser("check-unit", help="Stage 2: pre-submission unit gate (brackets, punctuation, 0-hit terms, method sentences)")
    p2.add_argument("--draft", required=True, help="Path to text/markdown file of the unit draft")
    p2.add_argument("--corpus-dir", help="Directory of local Chinese target-journal PDFs/TXTs")
    p2.add_argument("--terms", help="Comma-separated candidate terms/4-char phrases to check for 0-hit alarm")
    p2.add_argument("--methods", help="Comma-separated statistical method keywords for verbatim sentence extraction")
    p2.add_argument("--max-examples", type=int, default=5, help="Max verbatim sentences per method keyword")
    p2.set_defaults(func=cmd_check_unit)

    p3 = sub.add_parser("check-docx", help="Stage 3: 6-dimension Word (.docx) engineering audit")
    p3.add_argument("--docx", required=True, help="Path to the master .docx file")
    p3.add_argument("--old-terms", help="Comma-separated deprecated terms/values to scan in body (skips References)")
    p3.set_defaults(func=cmd_check_docx)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
