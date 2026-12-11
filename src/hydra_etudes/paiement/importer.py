"""Read the Excel attachements and décomptes of a marché (docs/spec_paiement.md §4).

Any workbook with the usual columns is read (N° / Désignation / Unité / Qté marché / Précédente /
du mois / cumulée / PU / PT), header found by its words (config/paiement.yaml `import`). A .xls
file is converted to .xlsx by LibreOffice when it is installed (no other library needed).

lire_classeur(path)        -> Classeur: the sheets found, by kind and number
marche_depuis(classeur)    -> Marche (articles from the décompte sheet with prices) + Attachements
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

from hydra_etudes.paiement.model import Article, Attachement, DonneesDecompte, Marche, cfg

NUM_RE = re.compile(r"(\d+)\s*$")


def norm(v: Any) -> str:
    s = unicodedata.normalize("NFKD", str(v or "")).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s.replace("\n", " ")).strip().lower()


def number(v: Any) -> float | None:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, int | float):
        return float(v)
    s = str(v).strip().replace("\xa0", "").replace(" ", "")
    if not s:
        return None
    if "," in s and "." not in s:
        s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


# --------------------------------------------------------------------------- workbook
def to_xlsx(path: Path, work: Path) -> Path:
    """Path of an .xlsx copy of `path` (.xls converted by LibreOffice)."""
    path = Path(path)
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        return path
    if path.suffix.lower() != ".xls":
        raise ValueError(f"{path.name} : classeur .xlsx ou .xls attendu")
    exe = next((e for e in cfg()["import"]["libreoffice"] if shutil.which(e)), None)
    if exe is None:
        raise ValueError(
            f"{path.name} : fichier .xls ; LibreOffice n'est pas installé pour le convertir. "
            "Ouvrez-le dans Excel et enregistrez-le en .xlsx."
        )
    src = work / ("in" + path.suffix.lower())
    shutil.copyfile(path, src)
    subprocess.run(
        [exe, "--headless", "--convert-to", "xlsx", "--outdir", str(work), str(src)],
        check=False, capture_output=True, timeout=cfg()["import"]["convert_timeout_s"],
    )  # fmt: skip
    out = work / "in.xlsx"
    if not out.is_file():
        raise ValueError(f"{path.name} : conversion .xls -> .xlsx impossible")
    return out


@dataclass
class Ligne:
    row: int
    code: str
    designation: str
    unite: str
    qte_marche: float
    precedente: float | None = None
    mois: float | None = None
    cumul: float | None = None
    pu: float | None = None
    pt: float | None = None


@dataclass
class Feuille:
    name: str
    kind: str  # attachement | decompte | recap | certificat
    numero: int | None
    lignes: list[Ligne] = field(default_factory=list)
    totaux: list[tuple[str, float]] = field(default_factory=list)  # (label, PT) after the lines
    cells: dict[str, Any] = field(default_factory=dict)  # recap / certificat: A1-style -> value
    labels: dict[str, str] = field(default_factory=dict)  # coordinate -> text (for the checks)
    saisis: set[str] = field(default_factory=set)  # coordinates of numbers typed (no formula)
    formules: dict[str, str] = field(default_factory=dict)  # coordinate -> formula text
    titre: str = ""  # title written on the sheet (e.g. « Décompte provisoire N°2 »)


@dataclass
class Classeur:
    name: str
    feuilles: list[Feuille]

    def of(self, kind: str) -> list[Feuille]:
        return [f for f in self.feuilles if f.kind == kind]

    def get(self, kind: str, numero: int) -> Feuille | None:
        return next((f for f in self.of(kind) if f.numero == numero), None)


def _kind(name: str) -> str | None:
    n = norm(name)
    for kind, words in cfg()["import"]["sheets"].items():
        if any(n.startswith(w) for w in words):
            return kind
    return None


def _columns(ws: Any) -> tuple[int, dict[str, int]] | None:
    conf = cfg()["import"]
    words = {k: [norm(w) for w in v] for k, v in conf["columns"].items()}
    rows = list(ws.iter_rows(min_row=1, max_row=conf["header_scan_rows"], values_only=True))
    for i, row in enumerate(rows):
        texts = [norm(c) for c in row]
        if "designation" not in " ".join(texts) or not any(t in words["unite"] for t in texts):
            continue
        nxt = [norm(c) for c in rows[i + 1]] if i + 1 < len(rows) else []
        cols: dict[str, int] = {}
        for j in range(max(len(texts), len(nxt))):
            for t in (texts[j] if j < len(texts) else "", nxt[j] if j < len(nxt) else ""):
                for key, ws_words in words.items():
                    if key not in cols and t and (t in ws_words):
                        cols[key] = j
        if {"designation", "unite"} <= set(cols):
            return i + 1, cols
    return None


def _read_lines(ws: Any, header_row: int, cols: dict[str, int]) -> tuple[list[Ligne], list]:
    lines: list[Ligne] = []
    totals: list[tuple[str, float]] = []
    total_words = [norm(w) for w in cfg()["import"]["total_words"]]
    last_code, last_label = "", ""

    def cell(row: tuple, key: str) -> Any:
        j = cols.get(key)
        return row[j] if j is not None and j < len(row) else None

    for r, row in enumerate(ws.iter_rows(min_row=header_row + 2, values_only=True),
                            start=header_row + 2):  # fmt: skip
        code = str(cell(row, "code") or "").strip()
        label = str(cell(row, "designation") or "").strip()
        unit = str(cell(row, "unite") or "").strip()
        qm = number(cell(row, "qte_marche"))
        if label and any(norm(label).startswith(w) for w in total_words):
            pt = number(cell(row, "pt"))
            if pt is not None:
                totals.append((label, pt))
            continue
        if code and not code.lower().startswith("serie"):
            last_code, last_label = code, label
        if not unit or qm is None:
            continue
        if not code:  # « Le mètre cube : … » under the title of the price (BPU layout)
            if not last_code or any(ln.code == last_code for ln in lines):
                continue
            code, label = last_code, last_label
        if code.lower().startswith("serie"):
            continue
        lines.append(Ligne(
            r, code, label, unit, qm, number(cell(row, "precedente")), number(cell(row, "mois")),
            number(cell(row, "cumul")), number(cell(row, "pu")), number(cell(row, "pt")),
        ))  # fmt: skip
    return lines, totals


def lire_classeur(path: Path) -> Classeur:
    path = Path(path)
    with tempfile.TemporaryDirectory() as tmp:
        x = to_xlsx(path, Path(tmp))
        try:
            wb = load_workbook(x, data_only=True)
            wbf = load_workbook(x, data_only=False)
        except Exception as exc:  # noqa: BLE001
            raise ValueError(
                f"{path.name} : classeur illisible ({exc.__class__.__name__})"
            ) from None
        feuilles = []
        for ws in wb.worksheets:
            wsf = wbf[ws.title]
            kind = _kind(ws.title)
            if kind is None:
                continue
            m = NUM_RE.search(ws.title)
            f = Feuille(ws.title, kind, int(m[1]) if m else None)
            for row in ws.iter_rows(min_row=1, max_row=12, values_only=True):
                t = next((str(v).strip() for v in row if isinstance(v, str)
                          and re.search(r"(decompte|attachement)\b.*\bn\s*o?\s*\d", norm(v))), "")  # fmt: skip
                if t:
                    f.titre = t
                    break
            if kind in ("attachement", "decompte"):
                found = _columns(ws)
                if found is None:
                    continue
                f.lignes, f.totaux = _read_lines(ws, *found)
            else:
                for row in ws.iter_rows():
                    for c in row:
                        if c.value not in (None, ""):
                            f.cells[c.coordinate] = c.value
                            if isinstance(c.value, str):
                                f.labels[c.coordinate] = c.value
                            raw = wsf[c.coordinate].value
                            if isinstance(raw, int | float) and not isinstance(raw, bool):
                                f.saisis.add(c.coordinate)
                            elif isinstance(raw, str) and raw.startswith("="):
                                f.formules[c.coordinate] = raw
            feuilles.append(f)
    if not feuilles:
        raise ValueError(f"{path.name} : aucune feuille d'attachement ou de décompte reconnue")
    return Classeur(path.name, feuilles)


# --------------------------------------------------------------------------- marché
def _bpu_sheet(c: Classeur) -> Feuille:
    with_prices = [f for f in c.of("decompte") if any(ln.pu is not None for ln in f.lignes)]
    if with_prices:
        return max(with_prices, key=lambda f: f.numero or 0)
    raise ValueError(f"{c.name} : aucune feuille de décompte avec des prix unitaires (colonne PU)")


def marche_depuis(
    c: Classeur, marche_id: str, **identity: Any
) -> tuple[Marche, list[Attachement], list[str]]:
    """Marché (articles, PU of the latest décompte sheet) + one attachement per sheet number +
    warnings (French). A line whose code is not in the marché is matched by its designation and
    unit (codes renamed between two décomptes); otherwise it is reported and left out."""
    bpu = _bpu_sheet(c)
    articles: list[Article] = []
    seen: set[str] = set()
    warnings: list[str] = []
    for ln in bpu.lignes:
        code = ln.code
        if code in seen:
            code = f"{ln.code}#{ln.row}"
            warnings.append(f"{bpu.name}, ligne {ln.row} : n° {ln.code} en double, lu comme {code}")
        seen.add(code)
        articles.append(Article(code=code, designation=ln.designation or code, unite=ln.unite,
                                qte_marche=ln.qte_marche, pu_ht=ln.pu or 0.0))  # fmt: skip
    marche = Marche(id=marche_id, articles=articles, **identity)
    by_label: dict[tuple[str, str], str] = {}
    for a in articles:
        by_label.setdefault((norm(a.designation), norm(a.unite)), a.code)
    codes = [a.code for a in articles]
    atts: list[Attachement] = []
    numbers = sorted(
        {f.numero for f in c.feuilles if f.numero and f.kind in ("attachement", "decompte")}
    )
    for n in numbers:
        sheet = c.get("attachement", n) or c.get("decompte", n)
        if sheet is None:
            continue
        q: dict[str, float] = {}
        prec: dict[str, float] = {}
        for ln in sheet.lignes:
            code = ln.code
            if code not in seen:
                alias = by_label.get((norm(ln.designation), norm(ln.unite)))
                if alias is None:
                    if ln.mois or ln.precedente or ln.cumul:
                        warnings.append(f"{sheet.name}, ligne {ln.row} : article {code} absent "
                                        "du bordereau du dernier décompte, non lu")  # fmt: skip
                    continue
                warnings.append(f"{sheet.name}, ligne {ln.row} : n° {code} lu comme {alias} "
                                f"(même désignation dans {bpu.name})")  # fmt: skip
                code = alias
            if code in q or code in prec:
                continue
            if ln.mois:
                q[code] = ln.mois
            if not atts and ln.precedente:
                prec[code] = ln.precedente
        atts.append(Attachement(numero=len(atts) + 1, quantites=q, precedent_impose=prec,
                                periode=f"{sheet.name} ({c.name})",
                                decompte=DonneesDecompte()))  # fmt: skip
    del codes
    return marche, atts, warnings
