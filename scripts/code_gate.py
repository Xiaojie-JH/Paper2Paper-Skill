#!/usr/bin/env python3
"""
Paper2Paper-Skill Deterministic Code Gate (scripts/code_gate.py)

Cross-domain, lightweight verification utility providing three deterministic gates:
  1. scan-corpus : Inventory local Chinese target-journal & domain CN/EN literature,
                   extract level 1/2/3 headings, observational 5-chapter body char profiles
                   (Intro/Methods/Results/Discussion/Conclusion), Results & Discussion
                   leaf-subsection paragraph-count distribution, char-count & chars-per-para
                   medians, table/figure captions, conclusion format, and micro style fingerprint.
  2. check-unit  : Pre-submission unit gate stripping leading headings to measure body
                   pure Chinese chars, per-paragraph thickness & neutral sentence-length
                   mirror (avg/max), neutral [INFO] vs exemplar (non-rigid), semicolons,
                   business-bracket density & mixed/overloaded brackets, AI bookkeeping-prose
                   advisory, calibrated anti-defensive check (with anti-exaggeration note),
                   Word submission punctuation vs printed-PDF leakage, 3-way zero-hit term
                   triage with --locked-terms whitelist, and method-matched verbatim sentences.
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
        # Try PyMuPDF (pymupdf first to avoid FutureWarning on newer PyMuPDF, fallback to fitz)
        try:
            import pymupdf  # type: ignore
            doc = pymupdf.open(str(path))
            pages = [page.get_text("text") for page in doc]
            doc.close()
            return "\n".join(pages)
        except ImportError:
            pass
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


def _percentile(sorted_vals: list[int], q: float) -> int:
    if not sorted_vals:
        return 0
    idx = (len(sorted_vals) - 1) * q
    lo = int(idx)
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = idx - lo
    return round(sorted_vals[lo] * (1 - frac) + sorted_vals[hi] * frac)


RESULTS_HEAD_RE = re.compile(r"^[23]\s+结果(?:与分析|和分析)?(?:\s|$)")
RESULTS_END_RE = re.compile(r"^[345]\s+(?:讨论|分析与讨论|讨论与分析|结论|总结|小结)(?:\s|$)")
RESULTS_LEAF_RE = re.compile(r"^([23]\.\d+(?:\.\d+)?)\s+[\u4e00-\u9fffA-Za-z]")

DISCUSSION_HEAD_RE = re.compile(r"^[34]\s+(?:讨论|分析与讨论|讨论与分析)(?:\s|$)")
DISCUSSION_END_RE = re.compile(
    r"^(?:[456]\s+(?:结论|总结|小结)|致\s*谢|基金项目|作者贡献|利益冲突|参考文献|References|REFERENCES)(?:\s|$)"
)
DISCUSSION_LEAF_RE = re.compile(r"^([34]\.\d+(?:\.\d+)?)\s+[\u4e00-\u9fffA-Za-z]")

_FRONT_META_RE = re.compile(
    r"^(?:收稿日期|修回日期|网络首发|基金项目|第一作者|通信作者|\*?通讯作者|E-?mail|DOI\s*[:：]|"
    r"中图分类号|文献标志码|文章编号|引用格式|Citation|http[s]?://|©|\d{4}\s*年\s*第\s*\d+\s*卷)",
    re.IGNORECASE,
)


def extract_chapter_cn_chars(raw_text: str) -> dict[str, int]:
    """Lightweight observational body Chinese-char estimator for 5 standard Chinese-journal chapters:
    intro / methods / results / discussion / conclusion. Returns only detected chapters.
    """
    body, _ = split_before_references(raw_text)
    cleaned = strip_captions_and_headers(body)
    lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]

    methods_re = re.compile(r"^1\s+(?:材料|研究区|研究方法|研究地|数据|调查|试验)")
    conclusion_re = re.compile(r"^[345]\s+(?:结论|总结|小结)(?:\s|$)")
    end_re = re.compile(r"^(?:致\s*谢|利益冲突|作者贡献|附录|Appendix)(?:\s|$)", re.IGNORECASE)
    intro_head_re = re.compile(r"^(?:0\s+)?引\s*言(?:\s|$)")
    kw_re = re.compile(r"^(?:关键词|Key\s*words?|Keywords?|中图分类号|文献标志码|引用格式|Citation)\b", re.IGNORECASE)

    anchors: list[tuple[int, str]] = []
    seen: set[str] = set()
    for idx, ln in enumerate(lines):
        if "methods" not in seen and methods_re.match(ln):
            anchors.append((idx, "methods"))
            seen.add("methods")
        elif "results" not in seen and RESULTS_HEAD_RE.match(ln):
            anchors.append((idx, "results"))
            seen.add("results")
        elif "discussion" not in seen and DISCUSSION_HEAD_RE.match(ln):
            anchors.append((idx, "discussion"))
            seen.add("discussion")
        elif "conclusion" not in seen and conclusion_re.match(ln):
            anchors.append((idx, "conclusion"))
            seen.add("conclusion")
        elif anchors and end_re.match(ln):
            anchors.append((idx, "_end"))
            break

    out: dict[str, int] = {}
    # Intro: before `methods` (after explicit 引言 heading or last 关键词/Key words block)
    m_pos = next((idx for idx, tag in anchors if tag == "methods"), None)
    if m_pos is not None and m_pos > 0:
        pre = lines[:m_pos]
        start_i = None
        for i, ln in enumerate(pre):
            if intro_head_re.match(ln):
                start_i = i + 1
                break
        if start_i is None:
            last_kw = max((i for i, ln in enumerate(pre) if kw_re.match(ln)), default=-1)
            if last_kw >= 0:
                for i in range(last_kw + 1, len(pre)):
                    if not _FRONT_META_RE.match(pre[i]) and count_chinese_chars(pre[i]) >= 10:
                        start_i = i
                        break
        if start_i is not None and start_i < len(pre):
            intro_lines = [ln for ln in pre[start_i:] if not _FRONT_META_RE.match(ln)]
            intro_cn = count_chinese_chars("\n".join(intro_lines))
            if 80 <= intro_cn <= 12000:
                out["intro"] = intro_cn

    for i, (pos, tag) in enumerate(anchors):
        if tag == "_end":
            continue
        end_pos = anchors[i + 1][0] if i + 1 < len(anchors) else len(lines)
        seg_lines = [ln for ln in lines[pos + 1 : end_pos] if not _FRONT_META_RE.match(ln)]
        cn = count_chinese_chars("\n".join(seg_lines))
        if cn >= 40:
            out[tag] = cn
    return out


def analyze_chapter_leaf_sections(
    path: Path,
    raw_text: str,
    start_re: re.Pattern[str],
    end_re: re.Pattern[str],
    leaf_h_re: re.Pattern[str],
) -> list[tuple[str, int, int]]:
    """Measure (section_num, paragraph_count, body_pure_cn_chars) for leaf subsections of a chapter.
    Layout-adaptive across 1-col / 2-col Chinese journal PDFs (via PyMuPDF line indentation)
    and plain text/markdown files (via blank-line paragraphs).
    """
    body, _ = split_before_references(raw_text)
    caption_re = re.compile(r"^(?:表|图|附表|附图|Table|Fig\.?)\s*[S]?\d+")

    # Path A: PDF layout-adaptive paragraph detection via PyMuPDF
    if path.suffix.lower() == ".pdf":
        pymupdf_mod = None
        try:
            import pymupdf as _pm  # type: ignore
            pymupdf_mod = _pm
        except ImportError:
            try:
                import fitz as _pm  # type: ignore
                pymupdf_mod = _pm
            except ImportError:
                pymupdf_mod = None

        if pymupdf_mod is not None:
            try:
                doc = pymupdf_mod.open(str(path))
                in_sec = False
                done = False
                # Collect ordered line tuples: (col_id, x0, font_size, text)
                ordered_lines: list[tuple[int, float, float, str]] = []
                col_x0_samples: dict[int, list[float]] = {0: [], 1: []}

                for pg in doc:
                    pw = pg.rect.width or 595.0
                    ph = pg.rect.height or 842.0
                    top_cut = ph * 0.08
                    bot_cut = ph * 0.92
                    mid_x = pw * 0.48
                    d = pg.get_text("dict")
                    raw_blocks = []
                    for blk in d.get("blocks", []):
                        if blk.get("type") != 0:
                            continue
                        bx0, by0, bx1, by1 = blk.get("bbox", (0, 0, 0, 0))
                        if by0 < top_cut or by1 > bot_cut:
                            continue
                        # Skip wide figure/table/header spans crossing the column gutter on 2-col layouts
                        if bx0 < mid_x and bx1 > pw * 0.62:
                            btxt = "".join(
                                sp.get("text", "")
                                for ln in blk.get("lines", [])
                                for sp in ln.get("spans", [])
                            ).strip()
                            if not (start_re.match(btxt) or end_re.match(btxt) or leaf_h_re.match(btxt)):
                                continue
                            col_id = 0
                        else:
                            col_id = 0 if bx0 < mid_x else 1
                        raw_blocks.append((col_id, by0, blk))

                    # Determine whether page is actually 2-column
                    has_right = any(c == 1 for c, _, _ in raw_blocks)
                    if not has_right:
                        raw_blocks = [(0, by0, blk) for _, by0, blk in raw_blocks]
                    raw_blocks.sort(key=lambda item: (item[0], item[1]))

                    for col_id, _, blk in raw_blocks:
                        b_lines = []
                        for ln in blk.get("lines", []):
                            ltxt = "".join(sp.get("text", "") for sp in ln.get("spans", [])).strip()
                            if not ltxt:
                                continue
                            lx0 = ln.get("bbox", (0, 0, 0, 0))[0]
                            sizes = [sp.get("size", 9.0) for sp in ln.get("spans", []) if sp.get("text", "").strip()]
                            fsize = max(sizes) if sizes else 9.0
                            b_lines.append((lx0, fsize, ltxt))
                        if not b_lines:
                            continue
                        first_txt = b_lines[0][2]
                        if not in_sec and start_re.match(first_txt):
                            in_sec = True
                            continue
                        if in_sec and end_re.match(first_txt):
                            done = True
                            break
                        if not in_sec:
                            continue
                        if caption_re.match(first_txt):
                            continue
                        for lx0, fsize, ltxt in b_lines:
                            ordered_lines.append((col_id, lx0, fsize, ltxt))
                            if count_chinese_chars(ltxt) >= 12 and not leaf_h_re.match(ltxt):
                                col_x0_samples[col_id].append(lx0)
                    if done:
                        break
                doc.close()

                # Estimate baseline left margin per column (20th percentile ignores indented first lines)
                col_base: dict[int, float] = {}
                for cid, xs in col_x0_samples.items():
                    if xs:
                        sxs = sorted(xs)
                        col_base[cid] = sxs[max(0, int(len(sxs) * 0.2))]

                secs: list[tuple[str, int, int]] = []
                cur_sec: str | None = None
                cur_paras = 0
                cur_cn = 0
                for col_id, lx0, fsize, ltxt in ordered_lines:
                    hm = leaf_h_re.match(ltxt)
                    if hm:
                        if cur_sec is not None:
                            secs.append((cur_sec, cur_paras, cur_cn))
                        cur_sec = hm.group(1)
                        cur_paras = 0
                        cur_cn = 0
                        continue
                    if cur_sec is None or caption_re.match(ltxt):
                        continue
                    cn = count_chinese_chars(ltxt)
                    cur_cn += cn
                    base_x = col_base.get(col_id)
                    if base_x is not None and cn >= 4:
                        indent = lx0 - base_x
                        if 1.1 * fsize <= indent <= 3.5 * fsize:
                            cur_paras += 1
                if cur_sec is not None:
                    secs.append((cur_sec, cur_paras, cur_cn))

                # Keep only leaf subsections (drop parent heading if immediately followed by child heading)
                leaf: list[tuple[str, int, int]] = []
                for i, (sc, pc, cn) in enumerate(secs):
                    if i + 1 < len(secs) and secs[i + 1][0].startswith(sc + "."):
                        continue
                    if cn >= 20:
                        leaf.append((sc, max(1, pc), cn))
                if leaf:
                    return leaf
            except Exception:
                pass

    # Path B: Plain-text / fallback parser (for .txt/.md or PDFs without PyMuPDF)
    m_start = re.search(r"(?m)^\s*" + start_re.pattern.lstrip("^"), body)
    if not m_start:
        return []
    rest = body[m_start.end() :]
    m_end = re.search(r"(?m)^\s*" + end_re.pattern.lstrip("^"), rest)
    sec_block = rest[: m_end.start()] if m_end else rest
    h_matches = list(re.finditer(r"(?m)^\s*" + leaf_h_re.pattern.lstrip("^") + r"[^\n]*$", sec_block))
    if not h_matches:
        return []
    secs = []
    for idx, hm in enumerate(h_matches):
        st = hm.end()
        en = h_matches[idx + 1].start() if idx + 1 < len(h_matches) else len(sec_block)
        chunk = sec_block[st:en].strip()
        raw_paras = [p.strip() for p in re.split(r"\n\s*\n", chunk) if p.strip()]
        valid_paras = []
        for rp in raw_paras:
            cleaned = strip_captions_and_headers(rp)
            if count_chinese_chars(cleaned) >= 10:
                valid_paras.append(cleaned)
        total_cn = sum(count_chinese_chars(p) for p in valid_paras)
        secs.append((hm.group(1), len(valid_paras), total_cn))
    leaf = []
    for i, (sc, pc, cn) in enumerate(secs):
        if i + 1 < len(secs) and secs[i + 1][0].startswith(sc + "."):
            continue
        if cn >= 20:
            leaf.append((sc, max(1, pc), cn))
    return leaf


def analyze_results_leaf_sections(path: Path, raw_text: str) -> list[tuple[str, int, int]]:
    return analyze_chapter_leaf_sections(path, raw_text, RESULTS_HEAD_RE, RESULTS_END_RE, RESULTS_LEAF_RE)


def analyze_discussion_leaf_sections(path: Path, raw_text: str) -> list[tuple[str, int, int]]:
    return analyze_chapter_leaf_sections(path, raw_text, DISCUSSION_HEAD_RE, DISCUSSION_END_RE, DISCUSSION_LEAF_RE)


# ---------------------------------------------------------------------------
# Subcommand 1: scan-corpus
# ---------------------------------------------------------------------------

def cmd_scan_corpus(args: argparse.Namespace) -> int:
    target_dirs = [Path(d) for d in args.target_dir]
    missing_dirs = [d for d in target_dirs if not d.exists()]
    if missing_dirs and len(missing_dirs) == len(target_dirs):
        print(f"[ERROR] Target directory not found: {missing_dirs[0]}")
        return 1

    all_target_files = []
    docs: dict[str, str] = {}
    doc_paths: dict[str, Path] = {}
    print(f"=== 1. LOCAL CORPUS INVENTORY ===")
    for td in target_dirs:
        if not td.exists():
            print(f"Target-journal directory : {td} [NOT FOUND]")
            continue
        t_files = [
            p for p in sorted(td.rglob("*"))
            if p.is_file() and p.suffix.lower() in {".pdf", ".txt", ".md"}
        ]
        all_target_files.extend(t_files)
        print(f"Target-journal directory : {td} ({len(t_files)} files)")
        for p in t_files:
            txt = read_document_text(p)
            if txt.strip():
                rel_name = p.relative_to(td).as_posix()
                key = f"{td.name}/{rel_name}" if len(target_dirs) > 1 else rel_name
                docs[key] = txt
                doc_paths[key] = p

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

    if not docs:
        print("[WARN] No readable text extracted from target directory. "
              "Ensure pymupdf/pypdf/pdfplumber is installed for PDFs.")
        return 0

    fp_stats = Counter()
    res_leaf_paras: list[int] = []
    res_leaf_cns: list[int] = []
    res_leaf_cpp: list[int] = []
    disc_leaf_paras: list[int] = []
    disc_leaf_cns: list[int] = []
    disc_leaf_cpp: list[int] = []
    chapter_cns: dict[str, list[int]] = {
        "intro": [],
        "methods": [],
        "results": [],
        "discussion": [],
        "conclusion": [],
    }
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

        for ch_key, ch_cn in extract_chapter_cn_chars(raw_text).items():
            chapter_cns[ch_key].append(ch_cn)

        leaf_secs = analyze_results_leaf_sections(doc_paths[name], raw_text)
        for _, pc, cn in leaf_secs:
            res_leaf_paras.append(pc)
            res_leaf_cns.append(cn)
            res_leaf_cpp.append(round(cn / max(1, pc)))

        disc_secs = analyze_discussion_leaf_sections(doc_paths[name], raw_text)
        for _, pc, cn in disc_secs:
            disc_leaf_paras.append(pc)
            disc_leaf_cns.append(cn)
            disc_leaf_cpp.append(round(cn / max(1, pc)))

        clean_cn = count_chinese_chars(strip_captions_and_headers(body))
        leaf_tag = f" | Results leaf={len(leaf_secs)} ({', '.join(f'{s}:{p}段/{c}字' for s, p, c in leaf_secs[:6])})" if leaf_secs else ""
        disc_tag = f" | Disc leaf={len(disc_secs)}" if disc_secs else ""
        print(f"\n[{name}] body~{clean_cn}纯汉字 | p_low={p_low}, P_up={p_up} | {concl_style}{leaf_tag}{disc_tag}")
        print(f"  L1: {h1s[:8]}")
        print(f"  L2: {h2s[:15]}")
        if h3s:
            print(f"  L3: {h3s[:12]}")
        if tabs:
            print(f"  Tables ({len(tabs)}): {tabs[:6]}")
        if figs:
            print(f"  Figures ({len(figs)}): {figs[:6]}")

    print(f"\n=== 3. MICRO STYLE FINGERPRINT & OBSERVATIONAL CHAPTER PROFILE (n={len(docs)}) ===")
    for k, v in sorted(fp_stats.items()):
        print(f"  {k:<30}: {v} / {len(docs)}")

    has_ch_profile = any(chapter_cns.values())
    if has_ch_profile:
        print("  --- Observational 5-chapter body pure-Chinese chars (reference only, NOT rigid targets) ---")
        for ch_key, label in (
            ("intro", "chapter_intro_cn"),
            ("methods", "chapter_methods_cn"),
            ("results", "chapter_results_cn"),
            ("discussion", "chapter_discussion_cn"),
            ("conclusion", "chapter_conclusion_cn"),
        ):
            vals = sorted(chapter_cns[ch_key])
            if vals:
                print(
                    f"  {label:<30}: n={len(vals):>2}, median={_percentile(vals, 0.5)} "
                    f"(IQR {_percentile(vals, 0.25)}–{_percentile(vals, 0.75)}, range {vals[0]}–{vals[-1]})"
                )

    for prefix, l_paras, l_cns, l_cpp in (
        ("results_leaf", res_leaf_paras, res_leaf_cns, res_leaf_cpp),
        ("discussion_leaf", disc_leaf_paras, disc_leaf_cns, disc_leaf_cpp),
    ):
        if l_paras:
            n_leaf = len(l_paras)
            p1 = sum(1 for x in l_paras if x == 1)
            p2 = sum(1 for x in l_paras if x == 2)
            p3 = sum(1 for x in l_paras if x >= 3)
            s_cns = sorted(l_cns)
            med = _percentile(s_cns, 0.5)
            q25 = _percentile(s_cns, 0.25)
            q75 = _percentile(s_cns, 0.75)
            s_cpp = sorted(l_cpp)
            print(
                f"  {prefix + '_paragraphs':<30}: n={n_leaf} "
                f"(1-para: {p1} [{p1/n_leaf*100:.1f}%], "
                f"2-para: {p2} [{p2/n_leaf*100:.1f}%], "
                f">=3-para: {p3} [{p3/n_leaf*100:.1f}%])"
            )
            print(
                f"  {prefix + '_cn_chars':<30}: median={med} "
                f"(IQR {q25}–{q75}, range {s_cns[0]}–{s_cns[-1]})"
            )
            print(
                f"  {prefix + '_chars_per_para':<30}: median={_percentile(s_cpp, 0.5)} "
                f"(IQR {_percentile(s_cpp, 0.25)}–{_percentile(s_cpp, 0.75)}, range {s_cpp[0]}–{s_cpp[-1]})"
            )
    if fp_stats["pdf_typeset_halfwidth_comma"] > 0:
        print(
            "  [NOTE] Target-journal published PDFs use half-width ', ' typesetting. "
            "Do NOT blindly copy printed-PDF half-width commas into Chinese Word manuscripts "
            "unless required by the journal's Author Guidelines."
        )

    # 4. Per-module coverage map (prevents misjudging sufficiency by total file count)
    if args.module_keywords:
        print(f"\n=== 4. PER-MODULE LOCAL TARGET-JOURNAL COVERAGE (n={len(docs)}) ===")
        for spec in args.module_keywords:
            if ":" in spec:
                mod_name, kw_str = spec.split(":", 1)
            else:
                mod_name, kw_str = spec, spec
            kws = [k.strip() for k in re.split(r"[|,，]+", kw_str) if k.strip()]
            matched_files = []
            for name, raw_text in docs.items():
                body, _ = split_before_references(raw_text)
                if any(re.search(re.escape(k), body, re.IGNORECASE) for k in kws):
                    matched_files.append(name)
            flag = "[GAP < 2 — fetch matched Chinese papers online BEFORE drafting!]" if len(matched_files) < 2 else "[OK]"
            print(f"  {mod_name.strip():<24}: {len(matched_files):>2}/{len(docs)} docs  {flag}")
            for mf in matched_files[:5]:
                print(f"      - {mf}")
    return 0


# ---------------------------------------------------------------------------
# Subcommand 2: check-unit
# ---------------------------------------------------------------------------

LATIN_BINOMIAL_RE = re.compile(r"^[A-Z][a-z]+(?:\.|\s+[a-z]+)(?:\s+(?:var\.|subsp\.|f\.)\s+[a-z]+)?$")
AUTHOR_YEAR_CITE_RE = re.compile(r"(?:19|20)\d{2}[a-z]?(?:\s*[;；,，]|$)")
FIG_TAB_ANCHOR_RE = re.compile(
    r"^(?:(?:见|如)?\s*(?:图|表|附表|附图|附录|Fig\.?|Table|Appendix)\s*[S]?\d*[A-Za-z]?(?:[–\-—~～][S]?\d*[A-Za-z]?)?)"
    r"(?:\s*[、,，;；和及]\s*(?:(?:图|表|附表|附图|附录|Fig\.?|Table|Appendix)\s*)?[S]?\d*[A-Za-z]?(?:[–\-—~～][S]?\d*[A-Za-z]?)?)*$",
    re.IGNORECASE,
)
OPENER_SHOWS_RE = re.compile(r"^[^，,。；;！？\n]{2,28}(?:表明|显示)[，,]")


def is_latin_binomial(inner: str) -> bool:
    """Match Latin binomials even when wrapped in Markdown italics (*...* or _..._)."""
    cleaned = re.sub(r"[*_]+", "", inner).strip()
    return bool(LATIN_BINOMIAL_RE.match(cleaned))


def count_body_data_numbers(body_text: str) -> int:
    """Count observational inline data values excluding author-year citations and figure/table anchors."""
    s = re.sub(r"[\(（][^\(\)（）]{1,160}?(?:19|20)\d{2}[a-z]?[^\(\)（）]{0,60}?[\)）]", " ", body_text)
    s = re.sub(
        r"(?:et\s+al\.|等)\s*[\(（]\s*(?:19|20)\d{2}[a-z]?(?:\s*[,，;；]\s*(?:19|20)\d{2}[a-z]?)*\s*[\)）]",
        " ",
        s,
    )
    s = re.sub(
        r"(?:附表|附图|附录|图|表|Fig\.?|Table|Appendix)\s*[S]?\d+[A-Za-z]?"
        r"(?:[–\-—~～][S]?\d+[A-Za-z]?)?(?:\s*[、,，]\s*[S]?\d+[A-Za-z]?)*",
        " ",
        s,
        flags=re.IGNORECASE,
    )
    nums = re.findall(
        r"(?<![A-Za-z0-9])(?:\d{1,3}(?:\s\d{3})+|\d+(?:\.\d+)?)(?:[–\-—~～](?:\d{1,3}(?:\s\d{3})+|\d+(?:\.\d+)?))?%?",
        s,
    )
    return len(nums)


def extract_parentheses(text: str) -> list[tuple[str, str]]:
    """Return list of (raw_bracket_text, inner_text) for both () and （）."""
    results = []
    for m in re.finditer(r"([\(（])([^\(\)（）]{1,160})([\)）])", text):
        results.append((m.group(0), m.group(2).strip()))
    return results


def diagnose_overloaded_bracket(inner: str) -> tuple[str, str] | None:
    """Return (severity, reason) if bracket warrants RED FLAG or soft CHECK, else None.
    Calibrated to avoid overcorrection:
      - RED FLAG: numeric values mixed with stats/figs, or numeric data + >=8 Chinese chars
                  explanatory clause, or >=3 separators long packed bracket.
      - CHECK   : >=2 p-values in one bracket (distinguish dual-model cramming vs compact
                  post-hoc grouping like '组A/B均p<0.001, 组C p=0.010'), or pure-text
                  explanatory bracket >=16 Chinese chars.
    """
    # Skip author-year citation brackets like (张三等, 2024; Smith et al., 2025)
    if AUTHOR_YEAR_CITE_RE.search(inner):
        return None
    has_stat = bool(re.search(r"(?:[pP]\s*[<>=≤≥]|χ²|chi|F\s*=|t\s*=|r\s*=|R²|H\s*=|W\s*=|SES\s*=|Holm|Bonferroni)", inner))
    has_fig_or_tab = bool(re.search(r"(?:图|表|Fig|Table)\s*\d+", inner))
    has_chinese_val = bool(re.search(r"\d+(?:\.\d+)?\s*(?:%|种|株|个|次|m|cm|kg|g)", inner))
    has_any_num = bool(re.search(r"\d", inner))
    p_count = len(re.findall(r"(?<![A-Za-z])[pP]\s*[<>=≤≥]", inner))
    cn_len = count_chinese_chars(inner)

    if has_chinese_val and (has_stat or has_fig_or_tab):
        return ("RED FLAG", "数值与统计/图表混塞")
    if cn_len >= 8 and has_any_num:
        return ("RED FLAG", f"括号内含带数字的长汉字解释从句({cn_len}字)")
    if len(re.findall(r"[,，;；]", inner)) >= 3 and len(inner) >= 24:
        return ("RED FLAG", "多段分隔符超载")
    if p_count >= 2:
        return ("CHECK", f"单括号含{p_count}组p值(核查系硬塞多模型还是正常同检验多组简写)")
    if cn_len >= 16:
        return ("CHECK", f"纯文字括号较长({cn_len}字，核查是否宜融入正句)")
    return None


LEADING_HEADING_RE = re.compile(r"^(?:#{1,4}\s+.+|\d+(?:\.\d+){0,2}\s+[^\n]{2,70})$")
BOOKKEEPING_PROSE_RE = re.compile(
    r"(?:呈(?:极)?显著正效应|呈(?:极)?显著负效应|呈(?:极)?显著正向驱动|呈(?:极)?显著负向驱动"
    r"|显著正向驱动|显著负向驱动|进一步直接证实|共同成为显著)"
)


def split_leading_heading(text: str) -> tuple[str | None, str]:
    """Strip a leading section heading line (if present) so body chars and paragraphs are exact."""
    lines = text.splitlines()
    first_idx = next((i for i, ln in enumerate(lines) if ln.strip()), None)
    if first_idx is None:
        return None, ""
    first_line = lines[first_idx].strip()
    if LEADING_HEADING_RE.match(first_line) and not re.search(r"[。！？；;]$", first_line):
        rest = "\n".join(lines[first_idx + 1 :]).strip()
        if rest:
            return first_line, rest
    return None, text.strip()


def cmd_check_unit(args: argparse.Namespace) -> int:
    draft_path = Path(args.draft)
    if not draft_path.exists():
        print(f"[ERROR] Draft file not found: {draft_path}")
        return 1

    full_text = draft_path.read_text(encoding="utf-8", errors="ignore").strip()
    heading_line, body_text = split_leading_heading(full_text)
    total_cn = count_chinese_chars(full_text)
    body_cn = count_chinese_chars(body_text)
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", body_text) if p.strip()]
    para_cns = [count_chinese_chars(p) for p in paragraphs]
    avg_para_cn = (sum(para_cns) / len(para_cns)) if para_cns else 0.0
    semicolons_outside = len(re.findall(r"[；;]", re.sub(r"[\(（][^\(\)（）]*[\)）]", "", body_text)))

    sentences = [s.strip() for s in re.split(r"[。！？\n]+", body_text) if count_chinese_chars(s) > 0]
    sent_cns = [count_chinese_chars(s) for s in sentences]
    avg_sent_cn = (sum(sent_cns) / len(sent_cns)) if sent_cns else 0.0
    max_sent_cn = max(sent_cns) if sent_cns else 0

    parens = extract_parentheses(body_text)
    latin_parens = [(r, i) for r, i in parens if is_latin_binomial(i)]
    cite_parens = [(r, i) for r, i in parens if not is_latin_binomial(i) and AUTHOR_YEAR_CITE_RE.search(i)]
    anchor_parens = [
        (r, i)
        for r, i in parens
        if not is_latin_binomial(i)
        and not AUTHOR_YEAR_CITE_RE.search(i)
        and FIG_TAB_ANCHOR_RE.match(i)
    ]
    biz_parens = [
        (r, i)
        for r, i in parens
        if not is_latin_binomial(i)
        and not AUTHOR_YEAR_CITE_RE.search(i)
        and not FIG_TAB_ANCHOR_RE.match(i)
    ]
    data_num_count = count_body_data_numbers(body_text)
    rep_openers = [m.group(0) for p in paragraphs for m in [OPENER_SHOWS_RE.match(p)] if m]
    red_parens = []
    check_parens = []
    for raw_b, inner_b in biz_parens:
        diag = diagnose_overloaded_bracket(inner_b)
        if diag:
            sev, reason = diag
            if sev == "RED FLAG":
                red_parens.append((raw_b, reason))
            else:
                check_parens.append((raw_b, reason))
    density = (len(biz_parens) / body_cn * 100) if body_cn else 0.0

    # Check half-width comma/colon in Chinese prose outside parentheses
    prose_no_parens = re.sub(r"[\(（][^\(\)（）]*[\)）]", "", body_text)
    hw_prose_commas = len(re.findall(r"[\u4e00-\u9fff%\)）],\s*", prose_no_parens))
    fw_prose_commas = len(re.findall(r"[\u4e00-\u9fff%\)）]，", prose_no_parens))

    print("=== 1. UNIT PROSE, BRACKET, ANTI-DEFENSIVE & PUNCTUATION GATE ===")
    if heading_line:
        print(f"Heading (stripped)      : {heading_line}")
    print(f"Body pure Chinese chars : {body_cn}" + (f" (incl. heading: {total_cn})" if heading_line else ""))
    ratio: float | None = None
    if args.exemplar_chars and args.exemplar_chars > 0:
        ratio = body_cn / args.exemplar_chars
        if ratio > 1.5:
            print(f"[CHECK — LENGTH DRIFT] Body ({body_cn}) is {ratio:.2f}x exemplar ({args.exemplar_chars}). "
                  "Verify whether extra length reflects genuine multi-layer content or table recitation / additive bloat (no rigid cap).")
        else:
            print(f"[INFO] Body length vs exemplar: {body_cn} vs {args.exemplar_chars} ({ratio:.2f}x; "
                  "observational reference only — NOT a bloat allowance ceiling)")
    para_detail = f" (per-para: {para_cns}, avg {round(avg_para_cn)} chars)" if para_cns else ""
    print(f"Body paragraphs         : {len(paragraphs)}{para_detail}")
    if args.exemplar_paras and args.exemplar_paras > 0:
        if len(paragraphs) >= args.exemplar_paras + 2:
            print(
                f"[CHECK — PARAGRAPH DRIFT] Body has {len(paragraphs)} paragraphs vs exemplar's "
                f"{args.exemplar_paras} (+{len(paragraphs) - args.exemplar_paras}). "
                "Verify whether multiple heterogeneous analyses are packed into one subsection (no rigid cap)."
            )
        elif ratio is not None and ratio > 1.5:
            print(
                f"[INFO] Body paragraphs vs exemplar: {len(paragraphs)} vs {args.exemplar_paras} "
                "(total body >1.5x exemplar; do NOT cram extra prose into fewer brick paragraphs to match count)"
            )
        else:
            print(f"[PASS] Body paragraphs vs exemplar: {len(paragraphs)} vs {args.exemplar_paras}")
    if (
        args.exemplar_chars
        and args.exemplar_chars > 0
        and args.exemplar_paras
        and args.exemplar_paras > 0
        and para_cns
    ):
        ex_avg_para = args.exemplar_chars / args.exemplar_paras
        max_para_cn = max(para_cns)
        if max_para_cn > 1.6 * ex_avg_para and max_para_cn >= 350:
            print(
                f"[CHECK — PARAGRAPH THICKNESS] Thickest paragraph ({max_para_cn} chars) is "
                f"{max_para_cn / ex_avg_para:.2f}x exemplar avg ({ex_avg_para:.0f} chars/para). "
                "Verify whether excess prose was crammed into brick paragraphs; consider cutting or splitting naturally (no rigid cap)."
            )
    print(f"Semicolons (outside ()) : {semicolons_outside}")
    print(
        f"Sentence length [INFO]  : avg {avg_sent_cn:.1f} / max {max_sent_cn} Chinese chars "
        f"(n={len(sent_cns)} sentences; neutral mirror — watch for dense multi-clause drift)"
    )
    print(
        f"Body data numbers [INFO]: {data_num_count} (excl. cites & fig/tab labels; "
        f"fig/tab/SI anchors={len(anchor_parens)}; neutral mirror — normal in Results, watch for SI-recitation in Discussion)"
    )
    print(
        f"Data/stat brackets      : {len(biz_parens)} ({density:.2f} / 100 body chars; "
        f"fig/tab anchors={len(anchor_parens)}, Latin binomials={len(latin_parens)}, author-year cites={len(cite_parens)})"
    )
    print(f"Bracket list            : {[i for _, i in biz_parens]}")
    if red_parens:
        print(f"[RED FLAG] Overloaded/explanatory brackets ({len(red_parens)}):")
        for raw_b, reason in red_parens:
            print(f"   - {raw_b}  <- {reason}")
    else:
        print("[PASS] Overloaded/explanatory brackets: 0")
    if check_parens:
        print(f"[CHECK] Multi-p / long brackets for human/exemplar review ({len(check_parens)}):")
        for raw_b, reason in check_parens:
            print(f"   - {raw_b}  <- {reason}")
    if body_cn >= 120 and len(biz_parens) >= 8 and density > 4.0:
        print(
            f"[CHECK — BRACKET DENSITY] High business-bracket density ({density:.2f} / 100 body chars). "
            "Verify whether figure/table details are recited inline (exempt if 1-to-1 method-matched exemplar uses comparable density)."
        )

    # AI statistical bookkeeping-prose soft check (advisory only, never RED FLAG)
    bk_hits = BOOKKEEPING_PROSE_RE.findall(body_text)
    if len(bk_hits) >= 3:
        print(
            f"[CHECK — BOOKKEEPING PROSE] Repeated statistical-report templates ({len(bk_hits)} hits): {bk_hits[:6]}. "
            "Consider rewriting into natural domain prose aligned with your 1-to-1 published exemplar and letting figures/tables carry routine coefficients."
        )
    if len(rep_openers) >= 2:
        print(
            f"[CHECK — OPENER REPETITION] {len(rep_openers)}/{len(paragraphs)} paragraphs open with '...表明/显示，': {rep_openers}. "
            "Consider varying paragraph openers across paragraphs/subsections (advisory only)."
        )

    # Anti-defensive advisory check (applies to Results/Discussion; normal in Methods; includes anti-exaggeration guardrail)
    def_val_hits = re.findall(r"(?:稳健性|反向加入|反向验证|顺序对称|敏感性检验|重抽样|Bootstrap|联合纳入)", body_text, re.IGNORECASE)
    neg_hits = re.findall(r"(?:未达显著|均未达显著|均不显著|亦均不显著|无显著差异|未显著|均未引起|未出现显著|差异不显著)", body_text)
    if def_val_hits:
        print(f"[WARN — ANTI-DEFENSIVE] Secondary validation/robustness terms detected ({len(def_val_hits)}): {sorted(set(def_val_hits))}. "
              "Normal in Methods; if in Results/Discussion, verify against target-journal norms or move details to SI (1-2 sentences in body).")
    if len(neg_hits) >= 4:
        print(
            f"[WARN — ANTI-DEFENSIVE] High non-significant/self-weakening density ({len(neg_hits)} hits): {neg_hits[:8]}. "
            "If this unit genuinely reports a null or local-only empirical finding, keep it calm and restrained (do NOT exaggerate minor effects); "
            "only reframe if strong core findings are buried under apologetic phrasing."
        )
    if not def_val_hits and len(neg_hits) < 4:
        print(f"[PASS] Anti-defensive lexical scan clean (validation_hits=0, non_sig_hits={len(neg_hits)})")

    if hw_prose_commas > 0 and fw_prose_commas == 0:
        print(f"[WARN] Chinese prose uses half-width commas ({hw_prose_commas} hits, 0 full-width). "
              "Verify Word submission punctuation policy (usually full-width '，' in Chinese prose).")
    elif hw_prose_commas > 0 and fw_prose_commas > 0:
        print(f"[RED FLAG] Mixed half-width ({hw_prose_commas}) and full-width ({fw_prose_commas}) commas in Chinese prose!")
    else:
        print(f"[PASS] Chinese prose commas consistent (full-width={fw_prose_commas}, half-width={hw_prose_commas})")

    # Load local Chinese corpus if provided (supports multiple --corpus-dir flags)
    docs: dict[str, str] = {}
    if args.corpus_dir:
        c_dirs = [Path(d) for d in args.corpus_dir]
        for cd in c_dirs:
            for rel_name, body in load_corpus_texts(cd).items():
                key = f"{cd.name}/{rel_name}" if len(c_dirs) > 1 else rel_name
                docs[key] = body
        print(f"\nLoaded target-journal corpus: {len(docs)} documents (from {len(c_dirs)} dir(s))")

    # 2. Zero-hit term frequency check (3-way triage + --locked-terms whitelist)
    locked_set = {
        t.strip()
        for t in re.split(r"[,，;；]+", args.locked_terms or "")
        if t.strip()
    }
    if args.terms:
        terms = [t.strip() for t in re.split(r"[,，;；]+", args.terms) if t.strip()]
        print(f"\n=== 2. ZERO-HIT TERM TRIAGE ({len(terms)} terms vs {len(docs)} corpus docs) ===")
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
                if term in locked_set:
                    flag = "[LOCKED — AUTHORIZED]"
                elif total_hits == 0:
                    flag = "[CHECK: 0 HITS — 3-way triage: authoritative domain term / study-specific operational label (lock once defined) / self-coined jargon (replace)]"
                else:
                    flag = "[OK]"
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
    p1.add_argument("--target-dir", action="append", required=True, help="Directory of target-journal PDFs/TXTs (repeatable)")
    p1.add_argument("--domain-dir", action="append", help="Optional domain CN/EN literature directories (repeatable)")
    p1.add_argument("--module-keywords", action="append", help="Optional per-module coverage check 'ModuleName:kw1|kw2' (repeatable)")
    p1.set_defaults(func=cmd_scan_corpus)

    p2 = sub.add_parser("check-unit", help="Stage 2: pre-submission unit gate (brackets, anti-defensive, punctuation, 0-hit terms, method sentences)")
    p2.add_argument("--draft", required=True, help="Path to text/markdown file of the unit draft")
    p2.add_argument("--corpus-dir", action="append", help="Directory of local Chinese target-journal PDFs/TXTs (repeatable)")
    p2.add_argument("--terms", help="Comma-separated candidate terms/4-char phrases to check for 0-hit triage")
    p2.add_argument("--locked-terms", help="Comma-separated Stage-1A locked authorized terms (marked [LOCKED — AUTHORIZED])")
    p2.add_argument("--methods", help="Comma-separated statistical method keywords for verbatim sentence extraction")
    p2.add_argument("--exemplar-chars", type=int, help="Optional exemplar pure-Chinese body char count for length-drift reflection check (non-rigid)")
    p2.add_argument("--exemplar-paras", type=int, help="Optional exemplar body paragraph count for paragraph-drift reflection check (non-rigid)")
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
