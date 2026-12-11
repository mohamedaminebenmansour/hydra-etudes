"""Justified calculations of the equipment (docs/spec_equipement.md §4). PROTOTYPE.

calculer(nomenclature) -> list[OuvrageResult]: for each ouvrage, CalcSteps « EQP.<ouvrage>.* »
and the questions for the owner. Sections (note chapters, note_template.yaml):
  E4  hydraulics: velocity at every DN of a pressure line, singular and straight losses,
      overflow head needed, drain time, pressure reducers, DN continuity of each line;
  E7  thrust on bends, tees, blind flanges and reducers at the line pressure;
  E12 nomenclature: flanged joints, gaskets and bolts (EN 1092-2), quantities, prices checked
      against the bordereau (q x PU = PT, sum of the series = printed total).
A value the documents do not give is never assumed: the step is not made and a question says
what is missing and why it is needed.
"""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from hydra_etudes.config import load_config
from hydra_etudes.equipement.model import Donnee, Ligne, Nomenclature, Ouvrage, Piece, cfg
from hydra_etudes.m12_reservoir.durability import drain_time
from hydra_etudes.paiement.importer import norm
from hydra_etudes.trace import CalcStep, Recorder

PI = math.pi
BAR_KPA = 100.0


@dataclass
class Question:
    ouvrage: str
    ligne: str
    sujet: str
    question: str
    pourquoi: str


@dataclass
class OuvrageResult:
    ouvrage: Ouvrage
    steps: list[CalcStep]
    questions: list[Question] = field(default_factory=list)
    nomenclature: list[list[Any]] = field(default_factory=list)  # kind, DN, qty, unit, articles
    assemblages: list[list[Any]] = field(default_factory=list)  # DN, brides, joints, boulons

    @property
    def failed(self) -> list[CalcStep]:
        return [s for s in self.steps if s.check is not None and not s.check.ok]


def _safe(s: str) -> str:
    return "".join(ch if ch.isalnum() else "_" for ch in s).strip("_") or "x"


class _Ctx:
    def __init__(self, o: Ouvrage, rec: Recorder) -> None:
        self.o, self.rec, self.c = o, rec, cfg()
        self.hyd = load_config("hydraulics")
        self.dur = load_config("durability")
        self.crit = load_config("project_criteria")
        self.g = float(self.hyd["g_m_s2"])
        self.questions: list[Question] = []

    def ask(self, ligne: str, sujet: str, question: str, pourquoi: str) -> None:
        q = Question(self.o.id, ligne, sujet, question, pourquoi)
        if all((x.ligne, x.sujet) != (ligne, sujet) for x in self.questions):
            self.questions.append(q)

    def donnee(self, ln: Ligne | None, *keys: str) -> Donnee | None:
        for k in keys:
            if ln is not None and k in ln.donnees:
                return ln.donnees[k]
            if k in self.o.donnees:
                return self.o.donnees[k]
        return None


def _q_of(cx: _Ctx, ln: Ligne) -> Donnee | None:
    """Flow of a line: its own, else the ouvrage's for its role; the overflow carries the
    largest inflow (arrivée)."""
    role = {"trop_plein": "arrivee", "by_pass": "depart"}.get(ln.role, ln.role)
    own = ln.donnees.get("Q_l_s")
    if own is not None:
        return own
    for other in cx.o.lignes:
        if other.role == role and "Q_l_s" in other.donnees:
            return other.donnees["Q_l_s"]
    return cx.o.donnees.get(f"Q_{role}_l_s")


def _src(d: Donnee) -> str:
    return f"{d.origin} : {d.source}" if d.source else d.origin


def _dns(p: Piece) -> list[int]:
    return [d for d in (p.dn_mm, p.dn2_mm) if d]


# --------------------------------------------------------------------------- E4 hydraulics
def _continuity(cx: _Ctx, ln: Ligne, tag: str) -> None:
    """DNs of a line joined by its cones and tees: more than one group = a transition piece is
    missing or a piece is in the wrong line."""
    dns = sorted({d for p in ln.pieces for d in _dns(p) if p.kind not in ("tuyau",)})
    if len(dns) <= 1:
        return
    parent = {d: d for d in dns}

    def find(x: int) -> int:
        while parent[x] != x:
            x = parent[x]
        return x

    for p in ln.pieces:
        if p.kind in ("cone", "te") and p.dn_mm and p.dn2_mm:
            parent[find(p.dn_mm)] = find(p.dn2_mm)
        # a cone sold with the piece (« … avec cône à brides 100/80 »)
        m = re.search(r"cone[^0-9]*(\d{2,3})\s*/\s*(\d{2,3})", norm(p.designation))
        if m and p.kind != "cone":
            a, b = int(m[1]), int(m[2])
            for d in (a, b):
                parent.setdefault(d, d)
            parent[find(a)] = find(b)
    groups: dict[int, list[int]] = defaultdict(list)
    for d in sorted(parent):
        groups[find(d)].append(d)
    n = len(groups)
    ok = cx.rec.check(
        f"{tag}.DN_continuite", "E4.1", f"{ln.titre} : continuité des DN (cônes et tés compris)",
        "n_groupes <= 1", n, 1, "-", "n_groupes", "1",
        note="groupes de DN : " + " | ".join("/".join(map(str, g)) for g in groups.values()),
    )  # fmt: skip
    if not ok:
        main = max(groups.values(), key=len)
        alone = [g for g in groups.values() if g is not main]
        arts = [
            p.article for p in ln.pieces for g in alone if p.dn_mm in g
        ]  # pieces of the lonely groups
        cx.ask(ln.id, "DN", f"{cx.o.nom[:60]} – {ln.titre} : pièce(s) DN {', '.join('/'.join(map(str, g)) for g in alone)} "
               f"(art. {', '.join(sorted(set(arts)))}) sans cône écrit vers le DN {'/'.join(map(str, main))} de la ligne. "
               "Comment ces pièces sont-elles raccordées (cône fourni avec la pièce, autre ligne, adaptation de chantier) ?",
               "Hydra ne corrige pas : l'ingénieur valide le raccordement réel (avis E4.1).")  # fmt: skip


def _pressure_line(cx: _Ctx, ln: Ligne, tag: str) -> None:
    q = _q_of(cx, ln)
    if q is None:
        cx.ask(ln.id, "Q", f"{cx.o.nom[:60]} – {ln.titre} : quel est le débit de projet (l/s) ?",
               "Sans débit, ni vitesse ni pertes de charge ne peuvent être justifiées.")  # fmt: skip
        return
    rec = cx.rec
    Q = rec(f"{tag}.Q", "E4.2", f"{ln.titre} : débit de la ligne", "Q = Q_l_s / 1000",
            {"Q_l_s": q.value}, lambda Q_l_s: Q_l_s / 1000, "m3/s", _src(q))  # fmt: skip
    vmax = float(cx.hyd["velocity_max_m_s"])
    by_dn: dict[int, float] = {}
    for dn in sorted({d for p in ln.pieces for d in _dns(p) if p.kind != "tuyau"}):
        D = dn / 1000
        v = rec(f"{tag}.V_DN{dn}", "E4.2", f"{ln.titre} : vitesse dans le DN {dn}",
                "V = 4 * Q / (pi * D^2)", {"Q": Q, "D": D}, lambda Q, D: 4 * Q / (PI * D**2),
                "m/s", "fonte : diamètre intérieur = DN (hydraulics.yaml materials.fonte)")  # fmt: skip
        rec.check(f"{tag}.check_V_DN{dn}", "E4.2", f"{ln.titre} : vitesse maximale DN {dn}",
                  "V <= Vmax", v, vmax, "m/s", "V", "Vmax",
                  reference="hydraulics.yaml velocity_max_m_s (critères communs)")  # fmt: skip
        by_dn[dn] = v
    _losses(cx, ln, tag, by_dn)


def _losses(cx: _Ctx, ln: Ligne, tag: str, v: Mapping[int, float]) -> None:
    rec, ps = cx.rec, cx.c["pertes_singulieres"]
    g = cx.g
    terms: dict[str, float] = {}
    supplier: list[str] = []
    for i, p in enumerate(ln.pieces):
        if p.dn_mm is None or p.dn_mm not in v:
            continue
        if p.kind in ps["fournisseur"]:
            supplier.append(f"{p.article} {cx.c['kinds'][p.kind]['label']} DN {p.dn_mm}")
            continue
        key = p.kind
        if p.kind == "coude":
            if p.angle_deg is None:
                cx.ask(ln.id, f"angle-{p.article}", f"Art. {p.article} « {p.designation[:60]} » : angle du coude ?",
                       "Le coefficient de perte du coude dépend de son angle.")  # fmt: skip
                continue
            key = "coude_90" if p.angle_deg >= 67.5 else "coude_45"
        n = ps["n"].get(key)
        if n is None:
            continue
        fT = _ft(ps["fT"], p.dn_mm)
        if fT is None:
            continue
        V = v[p.dn_mm]
        dh = rec(f"{tag}.dH_{_safe(p.article)}_{i}", "E4.3",
                 f"{ln.titre} : perte singulière art. {p.article} ({cx.c['kinds'][p.kind]['label']} DN {p.dn_mm} × {p.quantite:g})",
                 "dH = N * n * fT * V^2 / (2 * g)", {"N": p.quantite, "n": float(n), "fT": fT, "V": V, "g": g},
                 lambda N, n, fT, V, g: N * n * fT * V**2 / (2 * g), "m", ps["reference"])  # fmt: skip
        terms[f"dH_{len(terms) + 1}"] = dh
    # straight lengths (manchettes, colonnes): Darcy with Swamee-Jain
    mat = cx.hyd["materials"][cx.c["materiau_hydraulique"]]
    sj, nu = cx.hyd["swamee_jain"], float(cx.hyd["kinematic_viscosity_m2_s"])
    lengths: Counter[int] = Counter()
    for p in ln.pieces:
        if p.kind in ("manchette", "colonne") and p.dn_mm in v and p.longueur_m:
            lengths[p.dn_mm] += p.longueur_m * (1 if p.kind == "colonne" else p.quantite)
    for dn, L in sorted(lengths.items()):
        D, V = dn / 1000, v[dn]
        f = rec(f"{tag}.f_DN{dn}", "E4.3", f"{ln.titre} : coefficient de frottement DN {dn}",
                "f = a / log10(eps / (b * D) + c / Re^d)^2 ; Re = V * D / nu",
                {"a": sj["a"], "eps": mat["roughness_m"], "b": sj["b"], "D": D, "c": sj["c"],
                 "V": V, "nu": nu, "d": sj["d"]},
                lambda a, eps, b, D, c, V, nu, d: a / math.log10(eps / (b * D) + c / (V * D / nu) ** d) ** 2,
                "-", "hydraulics.yaml swamee_jain, materials.fonte.roughness_m")  # fmt: skip
        dh = rec(f"{tag}.dH_L_DN{dn}", "E4.3", f"{ln.titre} : perte linéaire des manchettes et colonnes DN {dn}",
                 "dH = f * L / D * V^2 / (2 * g)", {"f": f, "L": L, "D": D, "V": V, "g": g},
                 lambda f, L, D, V, g: f * L / D * V**2 / (2 * g), "m", "Darcy-Weisbach")  # fmt: skip
        terms[f"dH_{len(terms) + 1}"] = dh
    if terms:
        rec(f"{tag}.dH_total", "E4.3", f"{ln.titre} : pertes de charge des pièces normalisées",
            "dH = somme(dH_i)", terms, lambda **t: sum(t.values()), "m",
            note=("hors " + "; ".join(supplier) + " (K du fournisseur)") if supplier else "")  # fmt: skip
    if supplier:
        cx.ask(ln.id, "K", f"{cx.o.nom[:60]} – {ln.titre} : fiches techniques (perte de charge au débit de projet) de : "
               + "; ".join(supplier), "Ces pièces ont une perte propre au fabricant ; elle manque au total.")  # fmt: skip


def _ft(table: Mapping[Any, float], dn: int) -> float | None:
    t = {int(k): float(x) for k, x in table.items()}
    if dn in t:
        return t[dn]
    below = [k for k in t if k <= dn]
    return t[max(below)] if below else None


def _min_dn(ln: Ligne) -> int | None:
    dns = [p.dn_mm for p in ln.pieces if p.dn_mm and p.kind not in ("tuyau",)]
    return ln.dn_mm or (min(dns) if dns else None)


def _overflow(cx: _Ctx, ln: Ligne, tag: str) -> None:
    dn = _min_dn(ln)
    q = _q_of(cx, ln)
    if dn is None:
        return
    if q is None:
        cx.ask(ln.id, "Q", f"{cx.o.nom[:60]} – trop-plein : débit d'arrivée maximal (l/s) ?",
               "Le trop-plein doit évacuer tout le débit d'arrivée (pompes ou adduction).")  # fmt: skip
        return
    ov, rec, g = cx.dur["overflow"], cx.rec, cx.g
    D, Q = dn / 1000, q.value / 1000
    h_o = rec(f"{tag}.h_orifice", "E4.4", f"Trop-plein DN {dn} : charge pour passer Q en orifice",
              "h = (Q / (Cd * pi * D^2 / 4))^2 / (2 * g)", {"Q": Q, "Cd": ov["cd"], "D": D, "g": g},
              lambda Q, Cd, D, g: (Q / (Cd * PI * D**2 / 4)) ** 2 / (2 * g), "m",
              f"durability.yaml overflow.cd ; Q {_src(q)}")  # fmt: skip
    h_w = rec(f"{tag}.h_deversoir", "E4.4", f"Trop-plein DN {dn} : charge pour passer Q en déversoir circulaire",
              "h = (Q / (C * pi * D))^(2/3)", {"Q": Q, "C": ov["weir_c"], "D": D},
              lambda Q, C, D: (Q / (C * PI * D)) ** (2 / 3), "m", "durability.yaml overflow.weir_c (Francis)")  # fmt: skip
    h = rec(f"{tag}.h_requis", "E4.4", f"Trop-plein DN {dn} : charge nécessaire au-dessus de l'entonnoir",
            "h = max(h_o, h_w)", {"h_o": h_o, "h_w": h_w}, lambda h_o, h_w: max(h_o, h_w), "m")  # fmt: skip
    avail = cx.donnee(ln, "h_trop_plein_m")
    if avail is None:
        cx.ask(ln.id, "h", f"{cx.o.nom[:60]} – trop-plein : hauteur libre entre l'entonnoir du trop-plein et le niveau "
               f"le plus haut admissible (sous la couverture / l'arrivée) ? Il faut au moins {h:.3f} m.",
               "Pour vérifier que le trop-plein évacue l'arrivée sans mettre la cuve en charge.")  # fmt: skip
        return
    rec.check(f"{tag}.check_h", "E4.4", f"Trop-plein DN {dn} : charge disponible", "h <= h_dispo",
              h, avail.value, "m", "h", "h_dispo", reference=_src(avail))  # fmt: skip


def _drain(cx: _Ctx, ln: Ligne, tag: str) -> None:
    dn = _min_dn(ln)
    if dn is None:
        return
    S, Hw = cx.donnee(ln, "S_m2"), cx.donnee(ln, "Hw_m")
    if S is None or Hw is None:
        cx.ask(ln.id, "S", f"{cx.o.nom[:60]} – vidange DN {dn} : surface d'eau (m2) et hauteur d'eau Hw (m) de la cuve ?",
               "Pour calculer la durée de vidange et la comparer à la durée admise.")  # fmt: skip
        return
    d, rec, g = cx.dur["drain"], cx.rec, cx.g
    h0d = cx.donnee(ln, "h0_vidange_m")
    h0 = h0d.value if h0d is not None else float(d["outlet_drop_ground_m"])
    if h0d is None:
        cx.ask(ln.id, "h0", f"{cx.o.nom[:60]} – vidange : dénivelé entre le radier et le rejet de la vidange (m) ? "
               f"Le calcul prend {h0:.2f} m (durability.yaml, DEMO).", "Il change la durée de vidange.")  # fmt: skip
    A = PI * (dn / 1000) ** 2 / 4
    t = rec(f"{tag}.t", "E4.5", f"Vidange DN {dn} : durée de vidange",
            "t = 2 * S * (sqrt(Hw + h0) - sqrt(h0)) / (Cd * A * sqrt(2 * g))",
            {"S": S.value, "Hw": Hw.value, "h0": h0, "Cd": d["cd"], "A": A, "g": g},
            lambda S, Hw, h0, Cd, A, g: drain_time(S, A, Cd, Hw, h0, g), "s",
            f"durability.yaml drain (Torricelli) ; S {_src(S)} ; Hw {_src(Hw)}")  # fmt: skip
    rec.check(f"{tag}.check_t", "E4.5", f"Vidange DN {dn} : durée maximale", "t <= N_d * 3600",
              t, float(cx.hyd["drain_hours"]) * 3600, "s", "t", "N_d * 3600",
              reference="hydraulics.yaml drain_hours")  # fmt: skip


def _reducer(cx: _Ctx, ln: Ligne, tag: str) -> None:
    pin, pout = ln.donnees.get("P_entree_bar"), ln.donnees.get("P_sortie_bar")
    if pin is None or pout is None:
        cx.ask(ln.id, "P", f"{ln.titre[:80]} : pressions d'entrée et de sortie du réducteur ?",
               "Pour vérifier la classe PN et la pression de service à l'aval.")  # fmt: skip
        return
    rec = cx.rec
    rec(f"{tag}.ratio", "E4.6", "Réducteur : rapport de détente", "r = P_e / P_s",
        {"P_e": pin.value, "P_s": pout.value}, lambda P_e, P_s: P_e / P_s, "-",
        _src(pin))  # fmt: skip
    pmin_m = float(cx.crit["pressure"]["service_min_m"])
    rec.check(f"{tag}.check_Ps", "E4.6", "Réducteur : pression de service à l'aval",
              "P_s * 100 / (rho_g) >= P_min", pout.value * BAR_KPA / 9.81, pmin_m, "m", "P_s", "P_min",
              reference="project_criteria.yaml pressure.service_min_m", sense=">=")  # fmt: skip
    pn = cx.donnee(ln, "PN_bar")
    if pn is not None:
        rec.check(f"{tag}.check_PN", "E4.6", "Réducteur : pression d'entrée et classe PN des pièces",
                  "P_e <= PN", pin.value, pn.value, "bar", "P_e", "PN", reference=_src(pn))  # fmt: skip
    cx.ask(ln.id, "cav", f"{ln.titre[:80]} : abaque de cavitation du réducteur (rapport {pin.value:g}/{pout.value:g} bar admis ?)",
           "Un rapport de détente élevé peut faire caviter le réducteur ; la limite est donnée par le fabricant.")  # fmt: skip


# --------------------------------------------------------------------------- E7 thrust
def _thrust(cx: _Ctx, ln: Ligne, tag: str) -> None:
    pieces = [p for p in ln.pieces if p.kind in ("coude", "te", "plaque_pleine", "cone") and p.dn_mm]
    if not pieces:
        return
    pn = cx.donnee(ln, "PN_bar")
    if pn is None:
        pns = {pc.pn_bar for li in cx.o.lignes for pc in li.pieces if pc.pn_bar}
        if len(pns) == 1:
            pn = Donnee(value=pns.pop(), unit="bar", origin="bordereau", source="PN écrit dans les désignations")
    if pn is None:
        cx.ask("*", "PN", f"{cx.o.nom[:60]} : classe de pression (PN) des pièces, ou pression d'essai du CPT ?",
               "Pour les poussées sur les coudes, tés, plaques pleines et cônes (butées, ancrages) et le nombre de boulons.")  # fmt: skip
        return
    rec, ref = cx.rec, cx.c["poussee"]["reference"]
    p_kpa = pn.value * BAR_KPA
    for i, pc in enumerate(pieces):
        A = PI * (pc.dn_mm / 1000) ** 2 / 4
        lab = f"{ln.titre} : poussée art. {pc.article} ({cx.c['kinds'][pc.kind]['label']} DN {pc.dn_mm}"
        sid = f"{tag}.F_{_safe(pc.article)}_{i}"
        if pc.kind == "coude":
            if pc.angle_deg is None:
                continue
            rec(sid, "E7.1", lab + f", {pc.angle_deg:g}°)", "F = 2 * p * A * sin(theta / 2)",
                {"p": p_kpa, "A": A, "theta": pc.angle_deg},
                lambda p, A, theta: 2 * p * A * math.sin(math.radians(theta) / 2), "kN", ref)  # fmt: skip
        elif pc.kind in ("te", "plaque_pleine"):
            d = pc.dn2_mm if pc.kind == "te" and pc.dn2_mm else pc.dn_mm
            rec(sid, "E7.1", lab + (f", dérivation DN {d})" if pc.kind == "te" else ")"), "F = p * A",
                {"p": p_kpa, "A": PI * (d / 1000) ** 2 / 4}, lambda p, A: p * A, "kN", ref)  # fmt: skip
        elif pc.kind == "cone" and pc.dn2_mm:
            rec(sid, "E7.1", lab + f"/{pc.dn2_mm})", "F = p * (A1 - A2)",
                {"p": p_kpa, "A1": A, "A2": PI * (pc.dn2_mm / 1000) ** 2 / 4},
                lambda p, A1, A2: p * (A1 - A2), "kN", ref)  # fmt: skip


# --------------------------------------------------------------------------- E12 assemblies, prices
def _flanges(cx: _Ctx, ln: Ligne, tag: str, mult: float) -> list[list[Any]]:
    per_dn: Counter[int] = Counter()
    for p in ln.pieces:
        if p.kind in cx.c["accessoires"] or p.brides == 0:
            continue
        if p.kind == "colonne":
            cx.ask(ln.id, f"col-{p.article}", f"Art. {p.article} « {p.designation[:50]} » ({p.quantite:g} {p.unite}) : "
                   "longueur des éléments bridés de la colonne ?", "Pour compter ses brides, joints et boulons.")  # fmt: skip
            continue
        if p.kind == "te" and p.dn_mm:
            per_dn[p.dn_mm] += int(2 * p.quantite)
            per_dn[p.dn2_mm or p.dn_mm] += int(p.quantite)
        elif p.kind == "cone" and p.dn_mm and p.dn2_mm:
            per_dn[p.dn_mm] += int(p.quantite)
            per_dn[p.dn2_mm] += int(p.quantite)
        elif p.dn_mm:
            per_dn[p.dn_mm] += int(p.brides * p.quantite)
    if not per_dn:
        return []
    pn = cx.donnee(ln, "PN_bar")
    pns = {p.pn_bar for p in ln.pieces if p.pn_bar}
    pn_val = pn.value if pn is not None else (pns.pop() if len(pns) == 1 else None)
    table = cx.c["boulons_en1092"].get(f"PN{int(pn_val)}" if pn_val else "", {})
    rows = []
    for dn, nb in sorted(per_dn.items()):
        rec = cx.rec
        j = rec(f"{tag}.joints_DN{dn}", "E12.1", f"{ln.titre} : joints à brides DN {dn}",
                "J = ceil(n_brides / 2) * N_ouvrages", {"n_brides": nb, "N_ouvrages": mult},
                lambda n_brides, N_ouvrages: math.ceil(n_brides / 2) * N_ouvrages, "-",
                "brides par pièce : equipement.yaml kinds (ou désignation)")  # fmt: skip
        bolts = table.get(dn) or table.get(str(dn))
        nbolt = None
        if bolts:
            nbolt = rec(f"{tag}.boulons_DN{dn}", "E12.1", f"{ln.titre} : boulons M{bolts[1]} DN {dn}",
                        "B = J * n_b", {"J": j, "n_b": bolts[0]}, lambda J, n_b: J * n_b, "-",
                        f"EN 1092-2 PN{int(pn_val)} : {bolts[0]} boulons M{bolts[1]} par bride")  # fmt: skip
        elif pn_val is None:
            cx.ask("*", "PN", f"{cx.o.nom[:60]} : classe de pression (PN) des brides (gabarit de perçage) ?",
                   "Le nombre et le diamètre des boulons en dépendent (EN 1092-2).")  # fmt: skip
        else:
            cx.ask(ln.id, f"boulons-{dn}", f"Brides DN {dn} PN{int(pn_val)} : nombre et diamètre des boulons (catalogue) ?",
                   "Ce DN n'est pas dans le tableau EN 1092-2 du projet (4 ou 8 trous selon l'édition).")  # fmt: skip
        if nb % 2:
            rec.info(f"{tag}.bride_libre_DN{dn}", "E12.1", f"{ln.titre} : bride non appairée DN {dn}",
                     f"{nb} brides DN {dn} : une bride est raccordée à une pièce hors bordereau "
                     "(tuyau, ouvrage existant) ou une pièce manque")  # fmt: skip
        rows.append([ln.titre, dn, nb * mult, j, nbolt if nbolt is not None else "?",
                     f"M{bolts[1]}" if bolts else "?"])  # fmt: skip
    return rows


def _prices(cx: _Ctx, tag: str) -> None:
    rec, o = cx.rec, cx.o
    bad = []
    for ln in o.lignes:
        items = [ln] if ln.pu_ht is not None else []
        for p in ln.pieces:
            if p.pu_ht is not None and p.pt_ht is not None:
                items.append(p)
        for it in items:
            q = it.nombre if isinstance(it, Ligne) else it.quantite
            if it.pt_ht is not None and abs(q * it.pu_ht - it.pt_ht) > 0.0015:
                bad.append((it.article, q, it.pu_ht, it.pt_ht))
    for art, q, pu, pt in bad:
        rec.check(f"{tag}.PT_{_safe(art)}", "E12.2", f"Art. {art} : prix total = quantité × prix unitaire",
                  "|q * PU - PT| <= 0.001", abs(q * pu - pt), 0.001, "DT", "ecart", "0.001",
                  note=f"q = {q:g}, PU = {pu:g}, PT écrit = {pt:g}")  # fmt: skip
    s = o.donnees.get("somme_articles_ht")
    if s is not None and o.total_ht_bordereau is not None:
        rec.check(f"{tag}.total_serie", "E12.2", f"Série {o.serie} : somme des articles = total du bordereau",
                  "|somme - total| <= 0.001", abs(s.value - o.total_ht_bordereau), 0.001, "DT", "ecart", "0.001",
                  note=f"somme lue {s.value:,.3f} ; total imprimé {o.total_ht_bordereau:,.3f}".replace(",", " "))  # fmt: skip
    equip = []
    for ln in o.lignes:
        if ln.pt_ht is not None:
            equip.append(ln.pt_ht)
        else:
            equip += [p.pt_ht for p in ln.pieces if p.pt_ht is not None]
    if equip:
        rec(f"{tag}.montant_equipement", "E12.2", f"Série {o.serie} : montant HT des équipements",
            "M = somme(PT_i)", {f"PT_{i + 1}": x for i, x in enumerate(equip)},
            lambda **t: sum(t.values()), "DT", "bordereau des prix" + (" (pose seule)" if o.pose_seule else ""))  # fmt: skip


def _nomenclature(o: Ouvrage) -> list[list[Any]]:
    c = cfg()
    tot: dict[tuple[str, int | None, int | None, str], list[Any]] = {}
    for ln in o.lignes:
        for p in ln.pieces:
            k = (p.kind, p.dn_mm, p.dn2_mm, p.unite)
            row = tot.setdefault(k, [c["kinds"][p.kind]["label"], p.dn_mm or "", p.dn2_mm or "", 0.0, p.unite, set()])
            row[3] += p.quantite * ln.nombre
            row[5].add(p.article)
    return [r[:5] + [", ".join(sorted(r[5]))] for r in sorted(tot.values(), key=lambda r: (r[0], str(r[1])))]


# --------------------------------------------------------------------------- E12.3 drawing sizes
def _geometry(cx: _Ctx, ln: Ligne, tag: str) -> None:
    """Size of each piece for the 3D schematic (never used by a calculation): face-to-face length
    (EN 558 for gate valves, k x DN otherwise) and flange outer diameter (EN 1092-2)."""
    d = cx.c["dessin"]
    pns = {p.pn_bar for p in ln.pieces if p.pn_bar}
    pn = cx.donnee(ln, "PN_bar")
    pn_key = f"PN{int(pn.value if pn is not None else (pns.pop() if len(pns) == 1 else 10))}"
    flanges = {int(k): v for k, v in d["bride_D_mm"].get(pn_key, d["bride_D_mm"]["PN10"]).items()}
    for i, p in enumerate(ln.pieces):
        if p.kind in cx.c["accessoires"]:
            continue
        dn = p.dn_mm or p.de_mm
        if not dn:
            continue
        if p.kind == "robinet_vanne" and p.dn_mm and _ft({int(k): v for k, v in d["vanne_L_mm"].items()}, p.dn_mm):
            L_mm, ref = _ft({int(k): v for k, v in d["vanne_L_mm"].items()}, p.dn_mm), d["vanne_L_ref"]
            inputs: dict[str, Any] = {"L_EN558": L_mm}
            formula, fn = "L = L_EN558 / 1000", (lambda L_EN558: L_EN558 / 1000)
        elif p.kind in ("tuyau", "manchette", "colonne") and p.longueur_m:
            inputs, formula, ref = {"L_piece": p.longueur_m}, "L = L_piece", "longueur écrite au bordereau"
            fn = lambda L_piece: L_piece  # noqa: E731
        else:
            k = float(d["k_DN"].get(p.kind, 1.0))
            inputs, formula, ref = {"k": k, "DN": float(dn)}, "L = k * DN / 1000", d["k_DN_ref"]
            fn = lambda k, DN: k * DN / 1000  # noqa: E731
        D_b = flanges.get(p.dn_mm) if p.brides and p.dn_mm else None
        note = f"art. {p.article} ; D bride {D_b} mm ({d['bride_D_ref']} {pn_key})" if D_b else f"art. {p.article}"
        cx.rec(f"{tag}.G{i}", "E12.3", f"{ln.titre} : encombrement dessiné art. {p.article} "
               f"({cx.c['kinds'][p.kind]['label']} {'DN' if p.dn_mm else 'DE'} {dn})",
               formula, inputs, fn, "m", ref, note=note)  # fmt: skip


# --------------------------------------------------------------------------- entry points
def calculer_ouvrage(o: Ouvrage) -> OuvrageResult:
    rec = Recorder("EQP", "docs/spec_equipement.md")
    cx = _Ctx(o, rec)
    base = _safe(o.id)
    assemblages: list[list[Any]] = []
    c = cx.c
    if o.pose_seule:
        rec.info(f"{base}.pose", "E12.2", f"Série {o.serie} : pose seule",
                 "les pièces de cette série sont payées en fourniture dans une autre série : "
                 "elles ne sont pas comptées deux fois")  # fmt: skip
    for ln in o.lignes:
        tag = f"{base}.{_safe(ln.id)}"
        if ln.role in c["roles"] and ln.role != "divers":
            _continuity(cx, ln, tag)
        if ln.role in c["lignes_en_charge"]:
            _pressure_line(cx, ln, tag)
        elif ln.role == "trop_plein":
            _overflow(cx, ln, tag)
        elif ln.role == "vidange" and o.type != "reseau":
            _drain(cx, ln, tag)
        elif ln.role == "reducteur":
            _reducer(cx, ln, tag)
        if not o.pose_seule:
            _thrust(cx, ln, tag)
            assemblages += _flanges(cx, ln, tag, ln.nombre)
        if ln.pieces:
            _geometry(cx, ln, tag)
    _prices(cx, base)
    return OuvrageResult(o, rec.steps, cx.questions, _nomenclature(o) if not o.pose_seule else [], assemblages)


def calculer(n: Nomenclature) -> list[OuvrageResult]:
    return [calculer_ouvrage(o) for o in n.ouvrages]
