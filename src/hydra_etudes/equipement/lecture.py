"""Read the equipment of a project from its bordereau des prix (docs/spec_equipement.md §3).

lire_bordereau(path) -> Nomenclature: one Ouvrage per series that holds equipment, its lines
from the headings of the bordereau (« Arrivée DN 150 », « Trop-plein », « Vidange » …), one
Piece per article (designation, DN, length, bend angle, flanges, quantity, unit price, total).
Network structures sold « clé en main » (ouvrage de ventouse, de vidange, de sectionnement, de
réducteur de pression, niche) become one line each, their pieces read from the list in brackets.
Every series also keeps the sum of all its priced articles, to check it against the series total
printed in the bordereau (the reading is right only if the two are equal).

Nothing is guessed: a value that the designation does not give stays empty and the calculation
lists it as a question.
"""

from __future__ import annotations

import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

from hydra_etudes.equipement.model import Donnee, Ligne, Nomenclature, Ouvrage, Piece, cfg
from hydra_etudes.paiement.importer import norm, number, to_xlsx

CODE_RE = re.compile(r"^\d+(\s*\.\s*\d+)*\s*[a-z]?$")
UNITS = {"u", "ml", "m", "kg", "m2", "m3", "ens", "ff", "m²", "m³"}


# --------------------------------------------------------------------------- designation
def _first(patterns: list[str], text: str) -> bool:
    return any(re.search(p, text) for p in patterns)


def _kind(n: str) -> str | None:
    for k, d in cfg()["kinds"].items():
        if _first(d["patterns"], n):
            return k
    return None


def kind_of(text: str) -> str | None:
    """Kind of piece named by a designation: its first clause first (« Tuyaux en PEHD …, y compris
    les manchons » is a pipe), then the whole text; None for works that are not a piece."""
    n = norm(text)
    if _first(cfg()["exclure"], n):
        return None
    head = re.split(r"[,:;(]| y compris| avec | muni", n, maxsplit=1)[0]
    return _kind(head) or _kind(n)


def _num(s: str) -> float:
    return float(s.replace(",", "."))


def piece_from_text(
    article: str,
    text: str,
    *,
    quantite: float = 1.0,
    unite: str = "U",
    pu_ht: float | None = None,
    pt_ht: float | None = None,
) -> Piece | None:
    """One piece from its designation; None when the text names no known piece."""
    c = cfg()
    n = norm(text)
    kind = kind_of(text)
    if kind is None:
        return None
    # numbers of a « a/b(/c) » group, 2-3 digits each (« 1/4 » of a bend is not a DN pair)
    group = re.search(r"(?<![\d.])(\d{2,3})\s*/\s*(\d{2,3})(?:\s*/\s*(\d{2,3}))?(?![\d.])", n)
    dn_m = re.search(r"\bdn\s*=?\s*(\d{2,3})\b", n)
    de_m = re.search(r"\bde\s*=?\s*(\d{2,3})\b", n)
    d_m = re.search(r"\b(?:d|diametre(?: nominal)?(?: de)?)\s*(\d{2,3})\b", n)
    dn = dn2 = de = None
    if kind == "cone" and group:
        a, b = int(group[1]), int(group[2])
        dn, dn2 = max(a, b), min(a, b)
    elif kind == "te" and group:
        dn, dn2 = int(group[1]), int(group[2])
    elif kind == "collet":
        if de_m:
            de = int(de_m[1])
        if dn_m:
            dn = int(dn_m[1])
        if group and (de is None or dn is None):
            a, b = int(group[1]), int(group[2])
            de = de if de is not None else a
            dn = dn if dn is not None else b
    else:
        if dn_m:
            dn = int(dn_m[1])
        elif group:
            dn = int(group[1])
        elif de_m:
            de = int(de_m[1])
        elif d_m:
            dn = int(d_m[1])
    if kind in ("manchon", "bouchon", "tuyau") and dn is not None and de is None and "pehd" in n:
        de, dn = dn, None
    lg = re.search(r"\b(?:l|longueur)\s*=?\s*(\d+(?:[.,]\d+)?)\s*m\b", n)
    longueur = _num(lg[1]) if lg else None
    if kind == "tuyau" and longueur is None:
        m = re.search(r"de\s*(\d+(?:[.,]\d+)?)\s*m\b", n)
        longueur = _num(m[1]) if m else None
    if kind == "colonne" and unite.lower() == "ml":
        longueur = quantite
    angle = None
    if kind == "coude":
        for k, v in c["coude_angles"].items():
            if re.search(r"(?<![\d/])" + re.escape(k) + r"(?![\d/])", n.replace("¼", "1/4")):
                angle = float(v)
                break
        if "¼" in text:
            angle = 90.0
    brides = int(c["kinds"][kind]["brides"])
    if re.search(r"\b(a une|a 1|une) brides?\b", n):
        brides = 1
    elif re.search(r"\b(a deux|a 2|deux|2) brides\b", n):
        brides = 2
    if "pehd" in n and kind in ("te", "cone", "coude", "bouchon", "manchon", "tuyau"):
        brides = 0  # PE pieces are welded (MES / bout à bout), not flanged
    pn = re.search(r"\bpn\s*(\d{1,2})\b", n)
    mat = ""
    for word, label in (("fonte", "fonte"), ("a.g", "acier galvanisé"), ("acier galvanise", "acier galvanisé"),
                        ("inox", "inox"), ("bronze", "bronze"), ("pehd", "PEHD")):  # fmt: skip
        if word in n:
            mat = label
            break
    if not mat and re.search(r"\ben ag\b", n):
        mat = "acier galvanisé"
    return Piece(
        article=article, kind=kind, designation=" ".join(str(text).split()), dn_mm=dn,
        dn2_mm=dn2, de_mm=de, angle_deg=angle, longueur_m=longueur, brides=brides,
        quantite=float(quantite), unite=unite or "U", pu_ht=pu_ht, pt_ht=pt_ht,
        pn_bar=float(pn[1]) if pn else None, materiau=mat,
    )  # fmt: skip


def composite_role(text: str) -> str | None:
    n = norm(text)
    for k, d in cfg()["ouvrages_courants"].items():
        if _first(d["patterns"], n):
            return k
    return None


def composition(article: str, text: str, *, tirets: bool = False) -> list[Piece]:
    """Pieces of one network structure, read from its list (in brackets, or in « - » lines for
    a niche de comptage)."""
    s = str(text)
    i = norm(s).find("pieces speciales")
    start = s.find("(", i) if i >= 0 else -1
    if start >= 0 and not tirets:
        end = s.rfind(")")
        body = s[start + 1 : end if end > start else None]
        frags = re.sub(r"(?<!\d)(\d),(\d{1,2})(?!\d)", r"\1.\2", body).split(",")
    else:  # niche: « - robinet d'arrêt inviolable » lines
        frags = [ln.strip(" -•\t.") for ln in re.split(r"\n|\s{3,}(?=-)", s) if ln.strip().startswith(("-", "•"))]
    items: list[str] = []
    for f in frags:
        f = f.strip()
        if not f or norm(f).startswith(("et toutes", "...", "toutes")):
            continue
        if _kind(norm(re.sub(r"^\s*\d+\s*\*?\s*", "", f))) is None and items:
            items[-1] += ", " + f
        else:
            items.append(f)
    out: list[Piece] = []
    for it in items:
        it = re.sub(r"\.\.\..*$", "", it).strip()
        m = re.match(r"^\s*(\d+)\s*\*?\s*(.*)$", it)
        count, rest = (int(m[1]), m[2]) if m else (1, it)
        for field_, rx in (("dn_mm", r"(\d+)\s*\*\s*dn\s*(\d{2,3})"), ("de_mm", r"(\d+)\s*\*\s*de\s*(\d{2,3})")):
            pairs = re.findall(rx, norm(rest))
            if pairs:
                break
        if pairs:
            for k, d in pairs:
                p = piece_from_text(article, rest, quantite=int(k))
                if p is not None:
                    out.append(p.model_copy(update={field_: int(d)}))
            continue
        p = piece_from_text(article, rest, quantite=count)
        if p is not None:
            out.append(p)
    return out


# --------------------------------------------------------------------------- bordereau
@dataclass
class _Article:
    code: str
    text: str
    row: int
    unite: str = ""
    quantite: float | None = None
    pu: float | None = None
    pt: float | None = None


@dataclass
class _Serie:
    code: str
    titre: str
    articles: list[tuple[_Article, str, int | None]] = field(default_factory=list)
    total: float | None = None


def _header(ws: Any) -> tuple[int, dict[str, int]]:
    rows = list(ws.iter_rows(min_row=1, max_row=30, values_only=True))
    for i, row in enumerate(rows):
        texts = [norm(v) for v in row]
        if any(t.startswith("designation") for t in texts):
            des = next(j for j, t in enumerate(texts) if t.startswith("designation"))
            unit = next((j for j, t in enumerate(texts) if t in ("unite", "ute", "u", "unites")), des + 1)
            qty = next((j for j, t in enumerate(texts) if t.startswith(("qte", "quantite"))), unit + 1)
            above = [norm(v) for v in rows[i - 1]] if i > 0 else []
            pt = None
            for j in range(qty + 1, len(row)):
                t = texts[j] if j < len(texts) else ""
                a = above[j] if j < len(above) else ""
                if t.startswith("pt") or "total" in t or "total" in a:
                    pt = j
                    break
            return i + 1, {"code": max(des - 1, 0), "des": des, "unit": unit, "qty": qty,
                           "pu": qty + 1, "pt": pt if pt is not None else qty + 2}  # fmt: skip
    raise ValueError("ligne d'en-tête « Désignation » introuvable")


def _cell(row: tuple[Any, ...], j: int) -> Any:
    return row[j] if j < len(row) else None


def _ouvrage_type(title: str) -> str | None:
    n = norm(title)
    for k, d in cfg()["ouvrages"].items():
        if _first(d["patterns"], n):
            return k
    return None


def _role(text: str) -> tuple[str, int | None] | None:
    n = norm(text)
    for k, d in cfg()["roles"].items():
        if _first(d["patterns"], n):
            m = re.search(r"\bdn\s*(\d{2,3})\b", n)
            return k, int(m[1]) if m else None
    return None


def _series(path: Path) -> list[_Serie]:
    with tempfile.TemporaryDirectory() as tmp:
        wb = load_workbook(to_xlsx(Path(path), Path(tmp)), data_only=True, read_only=True)
        ws = wb.worksheets[0]
        start, col = _header(ws)
        series: list[_Serie] = []
        cur: _Serie | None = None
        art: _Article | None = None
        role, role_dn = "divers", None
        last_text = ""
        for r, row in enumerate(ws.iter_rows(min_row=start + 1, values_only=True), start + 1):
            code = str(_cell(row, col["code"]) or "").strip()
            des = str(_cell(row, col["des"]) or "").strip()
            texts = [str(v).strip() for v in row if isinstance(v, str) and v.strip()]
            first = norm(texts[0]) if texts else ""
            if first.startswith("serie") and not CODE_RE.match(code):
                cur = _Serie(code=re.sub(r"\D*(\d+).*", r"\1", texts[0]) or str(len(series) + 1),
                             titre=" ".join(" ".join(texts).split()))  # fmt: skip
                series.append(cur)
                art, role, role_dn = None, "divers", None
                continue
            if cur is None:
                continue
            if any(norm(t).startswith("montant") for t in texts):
                nums = [number(v) for v in row if number(v) is not None]
                v = number(_cell(row, col["pt"]))
                if cur.total is None and (v is not None or nums):
                    cur.total = v if v is not None else nums[0]
                art = None
                continue
            if CODE_RE.match(code) and des:
                art = _Article(code=re.sub(r"\s+", "", code), text=des, row=r)
                cur.articles.append((art, role, role_dn))
            elif not code and des:
                if not norm(des).startswith(("l'unite", "le metre", "le kilogramme", "forfait", "l'ensemble")):
                    last_text = des
                empty = all(number(_cell(row, col[k])) is None for k in ("qty", "pu", "pt"))
                hit = _role(des) if empty else None
                if hit:
                    role, role_dn = hit
                    art = None
                    continue
            if art is None:
                continue
            if art.pt is not None and number(_cell(row, col["pt"])) is not None:
                # a second priced row under one number = an article printed without its own
                # number (« Le mètre carré … » of a sub-item): kept, so the series sum is whole
                art = _Article(code=art.code + "+", text=last_text or art.text, row=r)
                cur.articles.append((art, role, role_dn))
            u = str(_cell(row, col["unit"]) or "").strip()
            if u and norm(u) in UNITS and not art.unite:
                art.unite = u
            for attr, key in (("quantite", "qty"), ("pu", "pu"), ("pt", "pt")):
                v = number(_cell(row, col[key]))
                if v is not None and getattr(art, attr) is None:
                    setattr(art, attr, v)
        return series


def nom_court(title: str) -> str:
    """« SERIE 6 : FOURNITURE … ET APPAREILLAGE D'UN RESERVOIR SUR PILIERS … » -> « Réservoir sur
    piliers … » (the ouvrage, not the works)."""
    t = " ".join(str(title).split())
    t = re.sub(r"(?i)^s[ée]rie\s*\d+\s*[:.]*\s*:*\s*", "", t)
    m = re.search(r"(?i)appareillage\s+(?:d'un|d'une|du|de la|des|de)\s+(.*)$", t)
    if m:
        t = m[1]
    t = t.strip(" :,")
    letters = [ch for ch in t if ch.isalpha()]
    shouting = letters and sum(ch.isupper() for ch in letters) > 0.8 * len(letters)
    return (t[:1].upper() + t[1:].lower())[:120] if shouting else t[:120]


def _is_pose_seule(title: str) -> bool:
    ps = cfg()["pose_seule"]
    n = norm(title)
    return _first(ps["pose"], n) and not _first(ps["fourniture"], n)


def lire_bordereau(path: Path, *, projet: str = "") -> Nomenclature:
    c = cfg()
    path = Path(path)
    out = Nomenclature(projet=projet, source=path.name, avertissement=c["mots"]["lecture"])
    for s in _series(path):
        otype = _ouvrage_type(s.titre)
        lignes: dict[tuple[str, int | None], Ligne] = {}
        priced = 0.0
        n_priced = 0
        for a, role, role_dn in s.articles:
            if a.pt is not None:
                priced += a.pt
                n_priced += 1
            q = a.quantite if a.quantite is not None else 1.0
            crole = composite_role(a.text)
            if crole is not None:
                lid = f"{crole}-{a.code}"
                lignes[(lid, None)] = Ligne(
                    id=lid, role=crole, titre=" ".join(a.text.split())[:160], nombre=q,
                    article=a.code, pu_ht=a.pu, pt_ht=a.pt, pieces=composition(a.code, a.text, tirets=crole == "niche"),
                    donnees=_pressions(a.code, a.text),
                )  # fmt: skip
                continue
            p = piece_from_text(a.code, a.text, quantite=q, unite=a.unite or "U", pu_ht=a.pu,
                                pt_ht=a.pt)  # fmt: skip
            if p is None:
                continue
            if p.kind in c["tuyaux"] and role == "divers":
                continue
            key = (role, role_dn) if norm(p.unite) != "kg" else ("divers", None)
            if key not in lignes:
                kr, kd = key
                label = c["roles"][kr]["label"]
                lignes[key] = Ligne(
                    id=f"{kr}" + (f"-dn{kd}" if kd else ""), role=kr,
                    titre=label + (f" DN {kd}" if kd else ""), dn_mm=kd,
                )  # fmt: skip
            lignes[key].pieces.append(p)
            if p.kind == "limiteur_debit":
                m = re.search(r"(\d+(?:[.,]\d+)?)\s*l\s*/\s*s", norm(a.text))
                if m:
                    lignes[key].donnees["Q_l_s"] = Donnee(
                        value=_num(m[1]), unit="l/s", origin="bordereau",
                        source=f"art. {a.code} : {' '.join(a.text.split())}",
                    )  # fmt: skip
        if not lignes:
            continue
        o = Ouvrage(
            id=f"serie-{s.code}", nom=nom_court(s.titre),
            type=otype or "reseau", serie=s.code, pose_seule=_is_pose_seule(s.titre),
            total_ht_bordereau=s.total, lignes=list(lignes.values()),
        )  # fmt: skip
        o.donnees["somme_articles_ht"] = Donnee(
            value=round(priced, 3), unit="DT", origin="bordereau",
            source=f"somme des {n_priced} articles chiffrés de la série {s.code}",
        )
        out.ouvrages.append(o)
    return out


def _pressions(code: str, text: str) -> dict[str, Donnee]:
    """Inlet / outlet pressure of a pressure reducer, as printed (« Pression d'entrée : 9 bars »)."""
    n = norm(text)
    out: dict[str, Donnee] = {}
    for key, word in (("P_entree_bar", "entree"), ("P_sortie_bar", "sortie")):
        m = re.search(r"pression d(?:e |')?\s*" + word + r"\s*:?\s*(\d+(?:[.,]\d+)?)\s*bars?", n)
        if m:
            out[key] = Donnee(value=_num(m[1]), unit="bar", origin="bordereau",
                              source=f"art. {code} : pression d'{word} {m[1]} bar")  # fmt: skip
    return out
