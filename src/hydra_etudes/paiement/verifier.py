"""Check a real décompte workbook against the engine (docs/spec_paiement.md §5).

The workbook is read (importer), its quantities and prices are recalculated by the engine, and
every printed amount is compared: totals HT / TVA / TTC, récapitulatif (report, totaux, acompte),
retenues and net of the certificat, and the cumulative quantity of every article. It also lists
what a reviewer would flag: a TTC row called « HT », a sheet whose title carries another number,
amounts typed instead of calculated, small constants added to a formula.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from openpyxl.utils import column_index_from_string, get_column_letter

from hydra_etudes.paiement.calcul import Decompte, decomptes
from hydra_etudes.paiement.importer import Classeur, Feuille, lire_classeur, marche_depuis, norm
from hydra_etudes.paiement.model import Attachement, Marche, cfg

FUDGE_RE = re.compile(r"[+-]\s*0[.,]00\d+\b")
COORD_RE = re.compile(r"^([A-Z]+)(\d+)$")


@dataclass
class Ecart:
    numero: int
    poste: str
    classeur: float | None
    hydra: float | None
    ok: bool
    note: str = ""

    @property
    def ecart(self) -> float | None:
        if self.classeur is None or self.hydra is None:
            return None
        return round(self.classeur - self.hydra, 6)


@dataclass
class Rapport:
    fichier: str
    marche: Marche
    attachements: list[Attachement]
    decomptes: list[Decompte]
    ecarts: list[Ecart] = field(default_factory=list)
    remarques: list[str] = field(default_factory=list)
    lecture: list[str] = field(default_factory=list)  # warnings of the import

    @property
    def ok(self) -> bool:
        return all(e.ok for e in self.ecarts) and not self.remarques

    def to_json(self) -> dict[str, Any]:
        return {
            "fichier": self.fichier,
            "ok": self.ok,
            "ecarts": [{**e.__dict__, "ecart": e.ecart} for e in self.ecarts],
            "remarques": self.remarques,
            "lecture": self.lecture,
            "decomptes": [
                {"numero": d.numero, "montants": d.montants, "lettres": d.lettres}
                for d in self.decomptes
            ],  # fmt: skip
        }


def _row_value(f: Feuille, words: list[str], cols: list[str]) -> tuple[float | None, str]:
    """First number in `cols` of the row whose label (any column left of them) starts with
    one of `words`. Returns (value, coordinate)."""
    rows: dict[int, str] = {}
    for coord, text in f.labels.items():
        m = COORD_RE.match(coord)
        if m and any(norm(text).startswith(norm(w)) for w in words):
            rows.setdefault(int(m[2]), coord)
    for r in sorted(rows):
        for col in cols:
            v = f.cells.get(f"{col}{r}")
            if isinstance(v, int | float) and not isinstance(v, bool):
                return float(v), f"{col}{r}"
    return None, ""


def _compare(rep: Rapport, n: int, poste: str, got: float | None, want: float, tol: float,
             note: str = "") -> None:  # fmt: skip
    if got is None:
        return
    rep.ecarts.append(Ecart(n, poste, got, want, abs(got - want) <= tol, note))


def verifier(path: Path, parametres: dict[str, Any] | None = None) -> Rapport:
    path = Path(path)
    c: Classeur = lire_classeur(path)
    marche, atts, warnings = marche_depuis(c, "verification", parametres=parametres or {})
    ds = decomptes(marche, atts)
    rep = Rapport(path.name, marche, atts, ds, lecture=warnings)
    tol = float(cfg()["verification"]["tolerance_dt"])
    by_n = {d.numero: d for d in ds}
    numbers = sorted(
        {f.numero for f in c.feuilles if f.numero and f.kind in ("attachement", "decompte")}
    )
    for k, n_sheet in enumerate(numbers, start=1):
        d = by_n.get(k)
        if d is None:
            continue
        prev = by_n.get(k - 1)
        sheet = c.get("decompte", n_sheet)
        if sheet is not None:
            if sheet.titre:
                m = re.search(r"(\d+)\s*$", sheet.titre.strip())
                if m and int(m[1]) != n_sheet:
                    rep.remarques.append(
                        f"Feuille « {sheet.name} » : le titre dit « {sheet.titre} »"
                    )
            names = ["Total HT", "TVA", "Total TTC"]
            keys = ["HT", "TVA", "TTC"]
            for (label, value), name, key in zip(sheet.totaux[:3], names, keys, strict=False):
                _compare(rep, k, name, value, d.montants[key], tol)
                if key == "TTC" and re.search(r"\bht\b", norm(label)) and "ttc" not in norm(label):
                    rep.remarques.append(
                        f"Feuille « {sheet.name} » : la ligne du total TTC est intitulée « {label} »"
                    )
            cum = {}
            for ln in sheet.lignes:
                cum.setdefault(ln.code, ln)
            for ln in d.etat.lignes:
                s = cum.get(ln.code)
                if s is None or s.cumul is None:
                    continue
                if abs(s.cumul - ln.cumul) > 1e-6:
                    rep.ecarts.append(Ecart(
                        k, f"Quantité cumulée {ln.code}", s.cumul, ln.cumul, False,
                        f"{ln.designation[:60]} ; attachements : {ln.precedente:g} + {ln.mois:g}; "
                        f"écart {(s.cumul - ln.cumul) * ln.pu_ht:.3f} DT HT",
                    ))  # fmt: skip
        att_sheet = c.get("attachement", n_sheet)
        for f in [x for x in (att_sheet, sheet) if x is not None]:
            for ln in f.lignes:
                if None in (ln.cumul, ln.precedente, ln.mois):
                    continue
                if abs((ln.precedente or 0) + (ln.mois or 0) - (ln.cumul or 0)) > 1e-6:
                    rep.remarques.append(
                        f"Feuille « {f.name} », ligne {ln.row}, article {ln.code} : cumulée "
                        f"{ln.cumul:g} ≠ précédente {ln.precedente:g} + du mois {ln.mois:g} "
                        "(valeur dans une mauvaise colonne ?)"
                    )
        recap = c.get("recap", n_sheet)
        if recap is not None:
            pre = prev.montants if prev else {"TTC": 0.0, "RG": 0.0, "NET.CUMUL": 0.0}
            for col, key, name in (("D", "TTC", "dépenses"), ("E", "RG", "retenue de garantie"),
                                   ("F", "NET.CUMUL", "reste à payer")):  # fmt: skip
                v, _ = _row_value(recap, ["report des depenses"], [col])
                _compare(rep, k, f"Récapitulatif : report {name}", v, pre[key], tol)
                v, _ = _row_value(recap, ["totaux"], [col])
                _compare(rep, k, f"Récapitulatif : total {name}", v, d.montants[key], tol)
            v, coord = _row_value(recap, ["montant de l'acompte"], ["F", "E", "D"])
            _compare(rep, k, "Récapitulatif : acompte", v, d.montants["ACOMPTE"], tol)
            v, _ = _row_value(recap, ["1%", "1 %", "retenue a la source"], ["B", "C"])
            _compare(rep, k, "Retenue à la source", v, d.montants["RAS"], tol)
            v, _ = _row_value(recap, ["25%", "25 %"], ["B", "C"])
            _compare(rep, k, "Retenue sur TVA", v, d.montants["RAS.TVA"], tol)
            v, _ = _row_value(recap, ["reste a payer"], ["B"])
            _compare(rep, k, "Net à virer", v, d.montants["NET"], tol)
            typed = sorted(
                coord
                for coord in recap.saisis
                if (m := COORD_RE.match(coord))
                and m[1] in ("D", "E", "F")
                and int(m[2]) >= 6
                and recap.cells.get(coord) != 0
                and any(isinstance(recap.cells.get(f"{x}{m[2]}"), str) for x in ("A",))  # fmt: skip
            )
            if typed:
                rep.remarques.append(
                    f"Feuille « {recap.name} » : montant(s) saisi(s) à la main au lieu d'une "
                    f"formule en {', '.join(typed)}"
                )
            for coord, formula in sorted(recap.formules.items()):
                if FUDGE_RE.search(formula):
                    rep.remarques.append(
                        f"Feuille « {recap.name} », {coord} : correction ajoutée à la main "
                        f"dans la formule {formula}"
                    )
        cert = c.get("certificat", n_sheet)
        if cert is not None:
            v, _ = _row_value(cert, ["montant a payer"], [get_column_letter(i) for i in
                                    range(column_index_from_string("F"), 12)])  # fmt: skip
            _compare(rep, k, "Certificat : montant à payer", v, d.montants["ACOMPTE"], tol)
    return rep
