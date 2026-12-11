"""Attachement and décompte calculations (docs/spec_paiement.md §2). Pure functions, every
amount recorded as a CalcStep (module « PAI »).

Décompte N (cumulative, as every Tunisian décompte):
    Q_i      = Q_prec,i + Q_mois,i                       (Q_prec = cumulative of N - 1)
    M_i      = Q_i × PU_i                                 travaux terminés
    MA_i     = A_i × PU_i × appro                         approvisionnements (state at the date)
    HT       = Σ M_i + Σ MA_i + R                         R = cumulative price revision
    TVA      = HT × t ;  TTC = HT + TVA
    RG       = rg × TTC (or HT)                           retenue de garantie (0 with a caution)
    AV       = avance repaid (linear between two % of the marché)
    P        = min(p × jours × marché TTC, plafond × marché TTC)
    N_cum    = TTC − RG − AV − P                          net dû à la date
    acompte  = N_cum − Σ acomptes antérieurs
    RAS      = ras × acompte ;  RTVA = acompte × t / (1 + t) × r_tva    (if acompte >= seuil)
    net      = acompte − RAS − RTVA                       net à virer
Every amount is rounded to the millime (ROUND_HALF_UP) where it is stated, as on paper.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from hydra_etudes.paiement.lettres import montant_en_lettres
from hydra_etudes.paiement.model import Attachement, LigneMetre, Marche, cfg
from hydra_etudes.trace import CalcStep, Check, pretty_ops

MOD = "PAI"


def dt(x: float) -> float:
    """Round an amount to the millime (ROUND_HALF_UP), as written on a décompte."""
    q = Decimal(str(cfg()["millime"]))
    return float(Decimal(repr(float(x))).quantize(q, rounding=ROUND_HALF_UP))


def qty(x: float) -> float:
    """Quantities are kept to 1e-6 to avoid float noise in sums (0.1 + 0.2)."""
    return round(float(x), 6)


def num(v: Any) -> str:
    """Numbers of a décompte are shown in full (12 significant figures, no trailing zero)."""
    if isinstance(v, bool) or not isinstance(v, int | float):
        return str(v)
    s = format(float(v), ".12g")
    return f"({s})" if s.startswith("-") else s


def _subst(formula: str, values: Mapping[str, Any]) -> str:
    if not values:
        return formula
    names = sorted(values, key=len, reverse=True)
    pat = re.compile(r"(?<![\w.])(" + "|".join(map(re.escape, names)) + r")(?![\w,])")
    return pretty_ops(pat.sub(lambda mm: num(values[mm.group(1)]), formula))


def step(id: str, title: str, formula: str, vars: Mapping[str, Any], func: Callable[..., Any],
         unit: str, reference: str, *, section: str = "", note: str = "") -> CalcStep:  # fmt: skip
    """trace.step with full-precision numbers in the substituted formula (money)."""
    value = func(**vars)
    return CalcStep(id=id, section=section, title=title, formula=formula,
                    substituted=f"{_subst(formula, vars)} = {num(value)}", inputs=dict(vars),
                    value=value, unit=unit, reference=reference, note=note)  # fmt: skip


def check(id: str, title: str, criterion: str, lhs: float, rhs: float, unit: str,
          reference: str, *, sense: str = "<=", section: str = "", note: str = "") -> CalcStep:  # fmt: skip
    ok = {"<=": lhs <= rhs + 1e-9, ">=": lhs >= rhs - 1e-9}[sense]
    margin = ((rhs - lhs) if sense == "<=" else (lhs - rhs)) / abs(rhs) * 100.0 if rhs else None
    return CalcStep(
        id=id, section=section, title=title, formula=criterion,
        substituted=pretty_ops(f"{num(lhs)} {sense} {num(rhs)}"), inputs={}, value=lhs,
        unit=unit, reference=reference, note=note,
        check=Check(criterion=criterion, lhs=lhs, rhs=rhs, unit=unit, ok=ok, margin_pct=margin),
    )  # fmt: skip


def _ref() -> str:
    return cfg()["words"]["reference"]


# --------------------------------------------------------------------------- métré
def kg_par_m(diametre_mm: float) -> float:
    rho = float(cfg()["acier"]["masse_volumique_kg_m3"])
    return rho * math.pi * (diametre_mm / 1000.0) ** 2 / 4.0


def ligne_metre(line: LigneMetre) -> tuple[float, str, dict[str, float]]:
    """Quantity of one métré line, its formula and its inputs."""
    s = float(line.signe)
    if line.type == "quantite":
        return s * float(line.quantite or 0.0), "q = s × q_saisie", {
            "s": s, "q_saisie": float(line.quantite or 0.0)}  # fmt: skip
    if line.type == "acier":
        m = kg_par_m(float(line.diametre_mm or 0.0))
        return (
            s * line.nombre * float(line.longueur or 0.0) * m,
            "q = s × n × L × ρ π d² / 4",
            {"s": s, "n": line.nombre, "L": float(line.longueur or 0.0),
             "d": float(line.diametre_mm or 0.0) / 1000.0,
             "ρ": float(cfg()["acier"]["masse_volumique_kg_m3"])},
        )  # fmt: skip
    dims = {k: v for k, v in (("L", line.longueur), ("l", line.largeur), ("h", line.hauteur))
            if v is not None}  # fmt: skip
    q = s * line.nombre
    for v in dims.values():
        q *= float(v)
    formula = "q = s × n × " + " × ".join(dims)
    return q, formula, {"s": s, "n": line.nombre, **{k: float(v) for k, v in dims.items()}}


def metre(marche: Marche, att: Attachement) -> tuple[dict[str, float], list[CalcStep]]:
    """Quantities of the month from the métré lines of the attachement, by article."""
    steps: list[CalcStep] = []
    tot: dict[str, float] = {}
    for k, line in enumerate(att.metres, start=1):
        a = marche.article(line.article)
        q, formula, inputs = ligne_metre(line)
        steps.append(step(
            f"{MOD}.A{att.numero}.METRE.{k}", f"Métré {a.code} – {line.libelle or a.designation}",
            formula, inputs, lambda q=q, **_: qty(q), a.unite or "-", "Métré contradictoire",
            section=f"Attachement N°{att.numero}",
        ))  # fmt: skip
        tot[a.code] = qty(tot.get(a.code, 0.0) + q)
    return tot, steps


# --------------------------------------------------------------------------- attachement
@dataclass
class LigneAttachement:
    code: str
    designation: str
    unite: str
    qte_marche: float
    pu_ht: float
    precedente: float
    mois: float
    cumul: float
    appro: float = 0.0

    @property
    def depassement(self) -> bool:
        return self.cumul > self.qte_marche + 1e-9


@dataclass
class EtatAttachement:
    numero: int
    lignes: list[LigneAttachement]
    steps: list[CalcStep] = field(default_factory=list)

    def cumul(self) -> dict[str, float]:
        return {ln.code: ln.cumul for ln in self.lignes}


def attachement(
    marche: Marche, att: Attachement, precedent: dict[str, float] | None
) -> EtatAttachement:
    """Previous, month and cumulative quantity of every article of the marché."""
    unknown = (set(att.quantites) | set(att.approvisionnements) | set(att.precedent_impose)
               | {m.article for m in att.metres}) - set(marche.codes())  # fmt: skip
    if unknown:
        raise KeyError(
            f"attachement N°{att.numero} : article(s) absent(s) du marché : "
            + ", ".join(sorted(unknown))
        )
    from_metre, steps = metre(marche, att)
    both = sorted(set(from_metre) & set(att.quantites))
    for code in both:
        if abs(from_metre[code] - att.quantites[code]) > 1e-6:
            raise ValueError(
                f"attachement N°{att.numero}, article {code} : quantité saisie "
                f"{att.quantites[code]} ≠ métré {from_metre[code]:.6g}"
            )
    if precedent is None:
        precedent = att.precedent_impose
    elif att.precedent_impose:
        raise ValueError(
            f"attachement N°{att.numero} : les quantités précédentes ne se saisissent que sur le "
            "premier attachement (ensuite elles viennent de l'attachement précédent)"
        )
    lignes = []
    for a in marche.articles:
        prec = qty(precedent.get(a.code, 0.0))
        mois = qty(att.quantites.get(a.code, from_metre.get(a.code, 0.0)))
        lignes.append(LigneAttachement(
            a.code, a.designation, a.unite, a.qte_marche, a.pu_ht, prec, mois, qty(prec + mois),
            qty(att.approvisionnements.get(a.code, 0.0)),
        ))  # fmt: skip
        if mois:
            steps.append(step(
                f"{MOD}.A{att.numero}.Q.{a.code}", f"Quantité cumulée {a.code}",
                "Q = Q_prec + Q_mois", {"Q_prec": prec, "Q_mois": mois},
                lambda Q_prec, Q_mois: qty(Q_prec + Q_mois), a.unite or "-", "Attachement",
                section=f"Attachement N°{att.numero}",
            ))  # fmt: skip
    return EtatAttachement(att.numero, lignes, steps)


def etats(marche: Marche, atts: list[Attachement]) -> list[EtatAttachement]:
    """All attachements in order; each one starts from the cumulative of the previous one."""
    numbers = [a.numero for a in atts]
    if numbers != list(range(1, len(atts) + 1)):
        raise ValueError(f"attachements attendus N°1 à N°{len(atts)} dans l'ordre, reçus {numbers}")
    out: list[EtatAttachement] = []
    prev: dict[str, float] | None = None
    for a in atts:
        e = attachement(marche, a, prev)
        out.append(e)
        prev = e.cumul()
    return out


# --------------------------------------------------------------------------- décompte
@dataclass
class Decompte:
    numero: int
    type: str
    etat: EtatAttachement
    montants: dict[str, float]  # every named amount (DT)
    lettres: str
    steps: list[CalcStep]

    @property
    def checks(self) -> list[CalcStep]:
        return [s for s in self.steps if s.check is not None]

    @property
    def failed(self) -> list[CalcStep]:
        return [s for s in self.checks if s.check is not None and not s.check.ok]

    def to_json(self) -> dict[str, Any]:
        return {
            "numero": self.numero,
            "type": self.type,
            "montants": self.montants,
            "lettres": self.lettres,
            "lignes": [ln.__dict__ for ln in self.etat.lignes],
            "steps": [s.model_dump() for s in self.steps],
        }


def marche_ht(marche: Marche) -> float:
    return dt(sum(a.qte_marche * a.pu_ht for a in marche.articles))


def coefficient_revision(marche: Marche, indices: dict[str, float]) -> tuple[float, str, dict]:
    rev = marche.revision
    missing = [t.nom for t in rev.termes if t.nom not in indices]
    if missing:
        raise ValueError(f"indices de révision manquants : {', '.join(missing)}")
    k = rev.a + sum(t.b * indices[t.nom] / t.i0 for t in rev.termes)
    formula = "K = a + " + " + ".join(f"b_{t.nom} × I_{t.nom} / I0_{t.nom}" for t in rev.termes)
    inputs: dict[str, float] = {"a": rev.a}
    for t in rev.termes:
        inputs.update({f"b_{t.nom}": t.b, f"I_{t.nom}": indices[t.nom], f"I0_{t.nom}": t.i0})
    return k, formula, inputs


def decompte(
    marche: Marche,
    etat: EtatAttachement,
    att: Attachement,
    precedent: Decompte | None,
) -> Decompte:
    """Décompte of one attachement, from the décompte before it (None for the first)."""
    n, d, p = etat.numero, att.decompte, marche.param
    sec = f"{cfg()['words']['types'][d.type]} N°{n}"
    pre = f"{MOD}.D{n}"
    ref = _ref()
    steps: list[CalcStep] = []
    m: dict[str, float] = {}

    def add(key: str, title: str, formula: str, inputs: dict[str, float], value: float,
            reference: str = ref, unit: str = "DT") -> float:  # fmt: skip
        steps.append(step(f"{pre}.{key}", title, formula, inputs, lambda **_: value, unit,
                          reference, section=sec))  # fmt: skip
        m[key] = value
        return value

    def chk(key: str, title: str, criterion: str, lhs: float, rhs: float, unit: str,
            sense: str = "<=", reference: str = ref, note: str = "") -> None:  # fmt: skip
        steps.append(
            check(
                f"{pre}.{key}",
                title,
                criterion,
                lhs,
                rhs,
                unit,
                reference,
                sense=sense,
                section=sec,
                note=note,
            )
        )

    # -- parameters of the marché, stated once
    tva = float(p("tva_pct")) / 100.0
    rg_pct = float(p("retenue_garantie_pct")) / 100.0
    appro = float(p("appro_pct")) / 100.0
    mht = add("MARCHE.HT", "Montant du marché HT", "M_HT = Σ Q_marché × PU", {}, marche_ht(marche),
              "Bordereau des prix du marché")  # fmt: skip
    mttc = add("MARCHE.TTC", "Montant du marché TTC", "M_TTC = M_HT × (1 + t)",
               {"M_HT": mht, "t": tva}, dt(mht * (1 + tva)), marche.param_source("tva_pct"))  # fmt: skip

    # -- lines
    trav = 0.0
    trav_mois = 0.0
    app = 0.0
    for ln in etat.lignes:
        if ln.cumul:
            mt = ln.cumul * ln.pu_ht
            steps.append(step(
                f"{pre}.ART.{ln.code}", f"{ln.code} – {ln.designation[:80]}", "M = Q × PU",
                {"Q": ln.cumul, "PU": ln.pu_ht}, lambda Q, PU: Q * PU, "DT", "Attachement × BPU",
                section=sec,
            ))  # fmt: skip
            pct = f"{ln.cumul / ln.qte_marche * 100:.0f} %" if ln.qte_marche else "sans quantité"
            chk(f"QTE.{ln.code}", f"Quantité cumulée {ln.code} dans la quantité du marché",
                "Q_cumul <= Q_marché", ln.cumul, ln.qte_marche, ln.unite or "-",
                note=f"Cumul = {pct} de la quantité du marché. Dépassement : ordre de service / "
                "avenant avant paiement.")  # fmt: skip
            trav += mt
            trav_mois += ln.mois * ln.pu_ht
        if ln.appro:
            ma = ln.appro * ln.pu_ht * appro
            steps.append(step(
                f"{pre}.APPRO.{ln.code}", f"Approvisionnement {ln.code}", "MA = A × PU × c",
                {"A": ln.appro, "PU": ln.pu_ht, "c": appro}, lambda A, PU, c: A * PU * c, "DT",
                marche.param_source("appro_pct"), section=sec,
            ))  # fmt: skip
            app += ma
    trav = add("HT.TRAVAUX", "Travaux terminés HT (cumul)", "HT_t = Σ Q_i × PU_i", {}, dt(trav))
    app = add("HT.APPRO", "Approvisionnements HT", "HT_a = Σ A_i × PU_i × c", {"c": appro},
              dt(app), marche.param_source("appro_pct"))  # fmt: skip

    # -- price revision on the work of the period
    rev_prev = precedent.montants["REVISION.CUMUL"] if precedent else 0.0
    trav_prev = precedent.montants["HT.TRAVAUX"] if precedent else 0.0
    rv = 0.0
    if marche.revision.active:
        k, formula, inputs = coefficient_revision(marche, d.indices)
        steps.append(step(f"{pre}.REVISION.K", "Coefficient de révision", formula, inputs,
                          lambda **_: k, "-", "CCAP (formule de révision)", section=sec))  # fmt: skip
        s_ab = marche.revision.a + sum(t.b for t in marche.revision.termes)
        chk("REVISION.SOMME", "Somme des coefficients de la formule = 1", "a + Σ b = 1",
            abs(s_ab - 1.0), 1e-6, "-", reference="CCAP (formule de révision)")  # fmt: skip
        seuil = float(p("revision_seuil_pct")) / 100.0
        k_eff = k if abs(k - 1.0) >= seuil else 1.0
        rv = add("REVISION.MOIS", "Révision des prix de la période",
                 "R_n = (K − 1) × (HT_t − HT_t,prec)",
                 {"K": k_eff, "HT_t": trav, "HT_t,prec": trav_prev},
                 dt((k_eff - 1.0) * (trav - trav_prev)), "CCAP (formule de révision)")  # fmt: skip
    rev = add("REVISION.CUMUL", "Révision des prix cumulée", "R = R_prec + R_n",
              {"R_prec": rev_prev, "R_n": rv}, dt(rev_prev + rv))  # fmt: skip

    ht = add("HT", "Total HT", "HT = HT_t + HT_a + R", {"HT_t": trav, "HT_a": app, "R": rev},
             dt(trav + app + rev))  # fmt: skip
    vat = add("TVA", "Montant de la TVA", "TVA = HT × t", {"HT": ht, "t": tva}, dt(ht * tva),
              marche.param_source("tva_pct"))  # fmt: skip
    ttc = add("TTC", "Total TTC (dépenses faites)", "TTC = HT + TVA", {"HT": ht, "TVA": vat},
              dt(ht + vat))  # fmt: skip

    add("AVANCEMENT", "Avancement financier (travaux terminés / marché)",
        "τ = HT_t / M_HT × 100", {"HT_t": trav, "M_HT": mht},
        round(trav / mht * 100.0, 2) if mht else 0.0, unit="%")  # fmt: skip

    # -- masse des travaux (avenant)
    s_av = float(p("seuil_avenant_pct"))
    chk("MASSE", "Masse des travaux dans le seuil de l'avenant", "HT_t <= M_HT × (1 + s)",
        trav, mht * (1 + s_av / 100.0), "DT", reference=marche.param_source("seuil_avenant_pct"),
        note=f"Au-delà de {s_av:g} % du marché : avenant.")  # fmt: skip

    # -- guarantee retention
    caution = bool(p("retenue_garantie_caution"))
    base_key = str(p("retenue_garantie_base"))
    base = ttc if base_key == "ttc" else ht
    if caution or d.liberer_retenue:
        rg = add("RG", "Retenue de garantie", "RG = 0 (" + (
            "remplacée par une caution" if caution else "libérée après réception définitive") + ")",
            {}, 0.0, marche.param_source("retenue_garantie_caution"))  # fmt: skip
    else:
        rg = add("RG", "Retenue de garantie", f"RG = rg × {base_key.upper()}",
                 {"rg": rg_pct, base_key.upper(): base}, dt(rg_pct * base),
                 marche.param_source("retenue_garantie_pct"))  # fmt: skip

    # -- avance
    av_pct = float(p("avance_pct")) / 100.0
    av_rep = 0.0
    if av_pct > 0:
        a_tot = dt(av_pct * mttc)
        d0, d1 = float(p("avance_debut_pct")) / 100.0, float(p("avance_fin_pct")) / 100.0
        if d1 <= d0:
            raise ValueError("avance : avance_fin_pct doit dépasser avance_debut_pct")
        x = min(max((trav / mht - d0) / (d1 - d0), 0.0), 1.0) if mht else 1.0
        if d.type == "definitif":
            x = 1.0
        av_rep = add("AVANCE", "Remboursement cumulé de l'avance",
                     "AV = A × min(max((HT_t / M_HT − d0) / (d1 − d0), 0), 1)",
                     {"A": a_tot, "HT_t": trav, "M_HT": mht, "d0": d0, "d1": d1},
                     dt(a_tot * x), marche.param_source("avance_pct"))  # fmt: skip

    # -- penalties of delay
    pen = 0.0
    if d.jours_retard:
        rate = float(p("penalite_par_jour_pour_mille")) / 1000.0
        cap = float(p("penalite_plafond_pct")) / 100.0
        pen = add("PENALITES", "Pénalités de retard", "P = min(p × j × M_TTC, c × M_TTC)",
                  {"p": rate, "j": float(d.jours_retard), "M_TTC": mttc, "c": cap},
                  dt(min(rate * d.jours_retard * mttc, cap * mttc)),
                  marche.param_source("penalite_par_jour_pour_mille"))  # fmt: skip

    net_cum = add("NET.CUMUL", "Reste à payer à la date (cumul)", "N = TTC − RG − AV − P",
                  {"TTC": ttc, "RG": rg, "AV": av_rep, "P": pen},
                  dt(ttc - rg - av_rep - pen))  # fmt: skip
    if d.acomptes_payes is not None:
        anterieurs = dt(d.acomptes_payes)
        src = "acomptes payés saisis"
    else:
        anterieurs = precedent.montants["NET.CUMUL"] if precedent else 0.0
        src = "décompte précédent"
    ant = add("ANTERIEURS", "Acomptes antérieurs", "Σ acomptes = N_prec", {"N_prec": anterieurs},
              anterieurs, src)  # fmt: skip
    acompte = add("ACOMPTE", "Montant de l'acompte à délivrer", "a = N − Σ acomptes",
                  {"N": net_cum, "Σ acomptes": ant}, dt(net_cum - ant))  # fmt: skip
    chk("ACOMPTE.POSITIF", "Acompte positif ou nul", "a >= 0", acompte, 0.0, "DT", sense=">=",
        note="Un acompte négatif = trop-perçu : vérifier les quantités ou les acomptes payés.")  # fmt: skip

    # -- withholdings of the State on the payment
    seuil = float(p("seuil_retenues_dt"))
    ras_pct = float(p("ras_pct")) / 100.0
    rtva_pct = float(p("ras_tva_pct")) / 100.0
    applies = acompte >= seuil
    ras = add("RAS", "Retenue à la source", "RAS = r × a" if applies else f"RAS = 0 (a < {seuil:g})",
              {"r": ras_pct, "a": acompte}, dt(ras_pct * acompte) if applies else 0.0,
              marche.param_source("ras_pct"))  # fmt: skip
    rtva = add("RAS.TVA", "Retenue sur la TVA", "RTVA = a × t / (1 + t) × r_t" if applies
               else f"RTVA = 0 (a < {seuil:g})", {"a": acompte, "t": tva, "r_t": rtva_pct},
               dt(acompte * tva / (1 + tva) * rtva_pct) if applies else 0.0,
               marche.param_source("ras_tva_pct"))  # fmt: skip
    add("NET", "Net à virer à l'entreprise", "net = a − RAS − RTVA",
              {"a": acompte, "RAS": ras, "RTVA": rtva}, dt(acompte - ras - rtva))  # fmt: skip

    # -- recap (report des mois antérieurs / du mois), as on the Récapitulatif sheet
    for key, now in (("TTC", ttc), ("RG", rg), ("NET.CUMUL", net_cum)):
        before = precedent.montants[key] if precedent else 0.0
        m[f"RECAP.PREC.{key}"] = before
        m[f"RECAP.MOIS.{key}"] = dt(now - before)
    m["HT.MOIS"] = dt(trav_mois)
    return Decompte(n, d.type, etat, m, montant_en_lettres(acompte), etat.steps + steps)


def decomptes(marche: Marche, atts: list[Attachement]) -> list[Decompte]:
    """Every décompte of the marché up to the last attachement given."""
    out: list[Decompte] = []
    for e, a in zip(etats(marche, atts), atts, strict=True):
        if a.decompte.type == "definitif" and a is not atts[-1]:
            raise ValueError(f"le décompte définitif (N°{a.numero}) doit être le dernier")
        out.append(decompte(marche, e, a, out[-1] if out else None))
    return out
