"""Reference extractor for Covadis 'profil en long' PDFs (format of PL-07 Zaghdoud).

Usage:  python -I tools/parse_pl_pdf_reference.py <file.pdf> <out.csv>
Reads every sheet ("Planche"), the bottom bands (point numbers, TN, projet,
partial distances, cumulative distances, depths) and the points printed
separately (equipment/ouvrage points), merges them, sorts by PK and checks
consistency. Suspicious PKs are corrected with prev PK + partial distance and
FLAGGED in the 'source_note' column (never silently).
This is a starting point for m10_reseau.pdf_import (Claude Code will turn it
into a tested module).
"""
from __future__ import annotations

import csv
import re
import sys

import pypdf

NUM = re.compile(r"\d+(?:\.\d+)?")
QUAD = re.compile(r"(\d{3}\.\d{2})\s?(\d{3}\.\d{2})\s?(\d{1,4}\.\d{2})\s?(\d\.\d{2})")


def parse_sheet(text: str) -> tuple[list[dict], list[dict]]:
    i = text.find("PL-")
    if i < 0:
        return [], []
    seg = text[i:]
    seg = seg[seg.find("\n") + 1:]
    m = re.search(r"(PENTE|RAMPE)", seg)
    if not m:
        return [], []
    block, after = seg[: m.start()], seg[m.start():]
    toks = NUM.findall(block)
    k = 0
    while k < len(toks) and "." not in toks[k]:
        k += 1
    labels = [int(t) for t in toks[:k]]
    vals = [float(t) for t in toks[k:]]
    # depths = trailing values < 3 m ; n = their count
    n = 0
    while n < len(vals) and vals[-1 - n] < 3.0:
        n += 1
    tn, pj = vals[:n], vals[n: 2 * n]
    cum = vals[-2 * n: -n]
    dep = vals[-n:]
    labels = labels[:n]  # extra labels (e.g. next sheet's first point) are dropped
    main = [dict(point=p, pk_m=c, tn=a, projet=b, depth=d, note="")
            for p, a, b, c, d in zip(labels, tn, pj, cum, dep)]
    # separately printed points (after the main block)
    extra = []
    flat = after.replace("\n", "|")
    for q in QUAD.finditer(flat):
        before = flat[: q.start()].rstrip("| ").split("|")[-1].strip().split(" ")[-1]
        rest = flat[q.end():].lstrip("| ").split("|")
        nxt = rest[0].strip().split(" ")[0] if rest else ""
        nxt2 = rest[1].strip().split(" ")[0] if len(rest) > 1 else ""
        if before.isdigit():
            label, partial = int(before), nxt
        elif nxt.isdigit():
            label, partial = int(nxt), nxt2
        else:
            continue
        try:
            partial_v = float(partial)
        except ValueError:
            partial_v = None
        a, b, c, d = (float(x) for x in q.groups())
        extra.append(dict(point=label, pk_m=c, tn=a, projet=b, depth=d,
                          partial=partial_v, note="point intercalé (équipement/ouvrage)"))
    return main, extra


def parse_pdf(path: str) -> list[dict]:
    reader = pypdf.PdfReader(path)
    pts: dict[int, dict] = {}
    extras: list[dict] = []
    for page in reader.pages:
        main, extra = parse_sheet(page.extract_text() or "")
        for p in main:
            pts.setdefault(p["point"], p)
        extras += extra
    for e in extras:
        if e["point"] in pts:
            continue
        pts[e["point"]] = e
    rows = sorted(pts.values(), key=lambda r: r["point"])
    # PK order check: points are numbered along the pipe
    for prev, cur in zip(rows, rows[1:]):
        if cur["pk_m"] <= prev["pk_m"] and cur.get("partial"):
            fixed = prev["pk_m"] + cur["partial"]
            cur["note"] = (f"{cur['note']}; PK imprimé {cur['pk_m']:.0f} incohérent, "
                           f"corrigé {fixed:.0f} = point {prev['point']} + {cur['partial']:.0f} m")
            cur["pk_m"] = fixed
    for r in rows:
        if abs(r["tn"] - r["projet"] - r["depth"]) > 0.06:
            r["note"] = (r["note"] + "; ATTENTION profondeur incohérente").strip("; ")
    return sorted(rows, key=lambda r: (r["pk_m"], r["point"]))


def main() -> None:
    rows = parse_pdf(sys.argv[1])
    with open(sys.argv[2], "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["point", "pk_m", "tn_m_ngt", "projet_m_ngt", "profondeur_m", "source_note"])
        for r in rows:
            w.writerow([r["point"], f"{r['pk_m']:.2f}", f"{r['tn']:.2f}", f"{r['projet']:.2f}",
                        f"{r['depth']:.2f}", r["note"]])
    print(f"{len(rows)} points -> {sys.argv[2]}")


if __name__ == "__main__":
    main()
