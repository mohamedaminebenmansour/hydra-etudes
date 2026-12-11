"""What a site event changes, recalculated (docs/spec_terrain.md §3). PROTOTYPE.

Steps « TER.<event>.* » (note: T4 hydraulics -> chapter 4, T7 thrust -> 7, T12 quantities -> 12):
  deviation  dL = L_variante - L_projet ; J (Darcy, Swamee-Jain) ; dH_lin = J dL
  coudes     dH_coudes = sum(N n fT V^2 / 2g) (Crane) ; thrust F = 2 p A sin(theta/2) at PN
             pressure check P_aval - dH_lin - dH_coudes >= P_min (when P_aval is given)
  couverture couverture >= couverture_min
  profil     high / low points of the variant profile -> air valve / drain to provide (avis)
  quantites  dM = dL x prix_ml ; all events: sum(dM) / marché <= avenant threshold
  delai      stopped days
Hydra recalculates and flags; it never picks the solution: every event is « à valider ».
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from hydra_etudes.config import load_config
from hydra_etudes.terrain.model import Evenement, Registre
from hydra_etudes.trace import CalcStep, Recorder

PI = math.pi


def cfg() -> dict[str, Any]:
    return load_config("terrain")


@dataclass
class EvenementResult:
    evenement: Evenement
    steps: list[CalcStep]
    manques: list[str] = field(default_factory=list)  # values missing for a check
    avis: list[str] = field(default_factory=list)  # hints for the engineer (never a fix)

    @property
    def failed(self) -> list[CalcStep]:
        return [s for s in self.steps if s.check is not None and not s.check.ok]


def _safe(s: str) -> str:
    return "".join(ch if ch.isalnum() else "_" for ch in s).strip("_") or "x"


def _d_int(material: str, dn: int) -> float | None:
    hyd = load_config("hydraulics")
    for row in hyd["materials"].get(material, {}).get("dn_list", []):
        if int(row["dn_mm"]) == int(dn):
            return float(row["d_int_m"])
    return None


def _ft(dn_mm: float) -> float | None:
    t = {int(k): float(v) for k, v in load_config("equipement")["pertes_singulieres"]["fT"].items()}
    below = [k for k in t if k <= dn_mm]
    return t[max(below)] if below else None


def calculer_evenement(e: Evenement, c: Mapping[str, Any] | None = None) -> EvenementResult:
    c = c or cfg()
    cal = c["calcul"]
    t = c["types"].get(e.type)
    if t is None:
        raise ValueError(f"événement {e.id} : type {e.type!r} inconnu (terrain.yaml types)")
    rec = Recorder("TER", "docs/spec_terrain.md")
    r = EvenementResult(e, rec.steps)
    tag = _safe(e.id)
    todo = set(t["verifier"])
    hyd = load_config("hydraulics")
    g = float(hyd["g_m_s2"])
    src = f"registre de chantier ({e.origine})"

    dL = None
    if "deviation" in todo:
        if e.L_projet_m is not None and e.L_variante_m is not None:
            dL = rec(f"{tag}.dL", "T4.1", f"{e.id} : allongement de la conduite", "dL = L_var - L_proj",
                     {"L_var": e.L_variante_m, "L_proj": e.L_projet_m}, lambda L_var, L_proj: L_var - L_proj,
                     "m", src)  # fmt: skip
        else:
            r.manques.append("longueurs du projet et de la variante (L_projet_m, L_variante_m)")

    # hydraulics of the line: needs Q, material and DN
    mat = cal["materiaux"].get(e.conduite.materiau.lower().replace(" ", ""), "") if e.conduite.materiau else ""
    D = _d_int(mat, e.conduite.dn_mm) if mat and e.conduite.dn_mm else None
    V = None
    need_h = ("deviation" in todo and dL is not None) or ("coudes" in todo and e.coudes)
    if need_h:
        if e.Q_l_s is None or D is None:
            r.manques.append("débit Q_l_s et conduite (matériau, DN/DE du tableau hydraulics.yaml)")
        else:
            V = rec(f"{tag}.V", "T4.1", f"{e.id} : vitesse dans la conduite", "V = 4 * Q / (pi * D^2)",
                    {"Q": e.Q_l_s / 1000, "D": D}, lambda Q, D: 4 * Q / (PI * D**2), "m/s",
                    f"D intérieur : hydraulics.yaml materials.{mat}")  # fmt: skip
    dh_terms: dict[str, float] = {}
    if V is not None and dL is not None:
        sj, rough = hyd["swamee_jain"], float(hyd["materials"][mat]["roughness_m"])
        nu = float(hyd["kinematic_viscosity_m2_s"])
        f = rec(f"{tag}.f", "T4.1", f"{e.id} : coefficient de frottement",
                "f = a / log10(eps / (b * D) + c / Re^d)^2 ; Re = V * D / nu",
                {"a": sj["a"], "eps": rough, "b": sj["b"], "D": D, "c": sj["c"], "V": V, "nu": nu, "d": sj["d"]},
                lambda a, eps, b, D, c, V, nu, d: a / math.log10(eps / (b * D) + c / (V * D / nu) ** d) ** 2,
                "-", "hydraulics.yaml swamee_jain")  # fmt: skip
        J = rec(f"{tag}.J", "T4.1", f"{e.id} : perte de charge linéaire", "J = f / D * V^2 / (2 * g)",
                {"f": f, "D": D, "V": V, "g": g}, lambda f, D, V, g: f / D * V**2 / (2 * g), "m/m",
                "Darcy-Weisbach")  # fmt: skip
        dh_terms["dH_lin"] = rec(f"{tag}.dH_lin", "T4.1", f"{e.id} : perte de charge due à l'allongement",
                                 "dH_lin = J * dL", {"J": J, "dL": dL}, lambda J, dL: J * dL, "m")  # fmt: skip
    if "coudes" in todo and e.coudes:
        ps = load_config("equipement")["pertes_singulieres"]
        fT = _ft((D or 0) * 1000) if D else None
        pn = e.conduite.pn_bar
        for k, cd in enumerate(e.coudes):
            n = ps["n"]["coude_90" if cd.angle_deg >= 67.5 else "coude_45"]
            if V is not None and fT is not None:
                dh_terms[f"dH_c{k + 1}"] = rec(
                    f"{tag}.dH_coude{k + 1}", "T4.2", f"{e.id} : perte des {cd.nombre} coude(s) à {cd.angle_deg:g}°",
                    "dH = N * n * fT * V^2 / (2 * g)", {"N": cd.nombre, "n": float(n), "fT": fT, "V": V, "g": g},
                    lambda N, n, fT, V, g: N * n * fT * V**2 / (2 * g), "m", cal["reference_coudes"])  # fmt: skip
            if pn is not None and e.conduite.dn_mm:
                A = PI * (e.conduite.dn_mm / 1000) ** 2 / 4
                rec(f"{tag}.F_coude{k + 1}", "T7.1", f"{e.id} : poussée sur un coude à {cd.angle_deg:g}° (butée à prévoir)",
                    "F = 2 * p * A * sin(theta / 2)", {"p": pn * 100.0, "A": A, "theta": cd.angle_deg},
                    lambda p, A, theta: 2 * p * A * math.sin(math.radians(theta) / 2), "kN",
                    cal["reference_poussee"] + " ; p = PN ; A = section nominale")  # fmt: skip
            elif k == 0:
                r.manques.append("PN et DN de la conduite (poussées des nouveaux coudes)")
        r.avis.append("Nouveaux coudes : butées béton à dimensionner (poussée ci-dessus, contrainte admissible du sol à confirmer).")
    if dh_terms:
        dH = rec(f"{tag}.dH", "T4.2", f"{e.id} : perte de charge ajoutée par la modification",
                 "dH = somme(dH_i)", dh_terms, lambda **x: sum(x.values()), "m")  # fmt: skip
        if e.P_aval_m is not None:
            P = rec(f"{tag}.P_aval_mod", "T4.3", f"{e.id} : pression au point aval après modification",
                    "P' = P_aval - dH", {"P_aval": e.P_aval_m, "dH": dH}, lambda P_aval, dH: P_aval - dH, "m", src)  # fmt: skip
            rec.check(f"{tag}.check_P", "T4.3", f"{e.id} : pression de service au point aval", "P' >= P_min",
                      P, float(cal["pression_min_m"]), "m", "P'", "P_min",
                      reference="project_criteria.yaml pressure.service_min_m", sense=">=")  # fmt: skip
        else:
            r.manques.append("pression au point aval avant modification (P_aval_m)")
    if "couverture" in todo:
        if e.couverture_m is not None:
            ok = rec.check(f"{tag}.check_couverture", "T4.4", f"{e.id} : couverture de la conduite",
                           "h >= h_min", e.couverture_m, float(cal["couverture_min_m"]), "m", "h", "h_min",
                           reference="profile_rules.yaml depth.depth_min_m", sense=">=")  # fmt: skip
            if not ok:
                r.avis.append("Couverture faible : protection (dalle, fourreau, enrobage) ou approfondissement à valider ; "
                              "acceptable seulement si justifiée (charges roulantes, gel, chocs).")  # fmt: skip
        else:
            r.manques.append("couverture de la variante (couverture_m)")
    if "profil" in todo and len(e.profil) >= 3:
        pts = sorted(e.profil)
        for i in range(1, len(pts) - 1):
            (pk0, z0), (pk, z), (pk1, z1) = pts[i - 1], pts[i], pts[i + 1]
            if z > z0 and z > z1:
                rec.info(f"{tag}.point_haut_{i}", "T4.5", f"{e.id} : point haut au PK {pk:g}",
                         f"z = {z:g} m > voisins ({z0:g}, {z1:g}) : ventouse à prévoir ou à justifier")  # fmt: skip
                r.avis.append(f"Point haut nouveau au PK {pk:g} : ventouse à prévoir (ou pente continue à justifier).")
            if z < z0 and z < z1:
                rec.info(f"{tag}.point_bas_{i}", "T4.5", f"{e.id} : point bas au PK {pk:g}",
                         f"z = {z:g} m < voisins ({z0:g}, {z1:g}) : vidange à prévoir ou à justifier")  # fmt: skip
                r.avis.append(f"Point bas nouveau au PK {pk:g} : vidange à prévoir (ou à justifier).")
    if "quantites" in todo and dL is not None:
        if e.prix_ml_ht is not None:
            rec(f"{tag}.dM", "T12.1", f"{e.id} : montant HT de l'allongement", "dM = dL * PU",
                {"dL": dL, "PU": e.prix_ml_ht}, lambda dL, PU: dL * PU, "DT",
                f"prix du bordereau{(' art. ' + e.article) if e.article else ''}")  # fmt: skip
        else:
            r.manques.append("prix au mètre linéaire de la conduite posée (prix_ml_ht)")
    if "delai" in todo and e.jours_arret is not None:
        rec(f"{tag}.jours", "T12.2", f"{e.id} : jours d'arrêt du chantier", "j = jours_arret",
            {"jours_arret": e.jours_arret}, lambda jours_arret: jours_arret, "j", src)  # fmt: skip
        r.avis.append("Jours d'arrêt : ordre de service d'arrêt et de reprise pour ne pas compter de pénalités.")
    return r


def calculer(reg: Registre) -> tuple[list[EvenementResult], list[CalcStep]]:
    """Each event, then the register total (amount vs marché, stopped days)."""
    c = cfg()
    results = [calculer_evenement(e, c) for e in reg.evenements]
    rec = Recorder("TER", "docs/spec_terrain.md")
    amounts = {f"dM_{i + 1}": float(s.value) for i, s in enumerate(
        s for r in results for s in r.steps if s.id.endswith(".dM"))}  # fmt: skip
    if amounts:
        tot = rec("TOTAL.dM", "T12.3", "Registre : montant HT des modifications", "M = somme(dM_i)",
                  amounts, lambda **x: sum(x.values()), "DT")  # fmt: skip
        if reg.marche_ht:
            pct = rec("TOTAL.pct", "T12.3", "Registre : augmentation de la masse des travaux",
                      "a = M / M_marche * 100", {"M": tot, "M_marche": reg.marche_ht},
                      lambda M, M_marche: M / M_marche * 100, "%", "marché HT du registre")  # fmt: skip
            rec.check("TOTAL.check_avenant", "T12.3", "Registre : seuil d'avenant", "a <= seuil",
                      pct, float(c["calcul"]["seuil_avenant_pct"]), "%", "a", "seuil",
                      reference="paiement.yaml defaults.seuil_avenant_pct (CCAP à confirmer)")  # fmt: skip
    days = {f"j_{i + 1}": float(s.value) for i, s in enumerate(
        s for r in results for s in r.steps if s.id.endswith(".jours"))}  # fmt: skip
    if days:
        rec("TOTAL.jours", "T12.3", "Registre : jours d'arrêt cumulés", "J = somme(j_i)", days,
            lambda **x: sum(x.values()), "j")  # fmt: skip
    return results, rec.steps
