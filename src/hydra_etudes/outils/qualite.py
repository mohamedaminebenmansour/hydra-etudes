"""Water age and free chlorine in a network (EPANET quality solver, through WNTR)."""

from __future__ import annotations

import warnings
from pathlib import Path
from typing import Any

from hydra_etudes.m1b_epanet import EpanetError, run_epanet_report
from hydra_etudes.outils.base import Entree, Outil, OutilError, Resultat, Tableau, register
from hydra_etudes.trace import CalcStep, check, make_step

SECTION = "Qualité de l'eau"
DAY_S = 86400.0


def load_network(path: Path) -> tuple[Any, list[str]]:
    """WNTR model: an .inp as it is; a drawn network after Hydra's own sizing (24 h case)."""
    import wntr

    if path.suffix.lower() == ".inp":
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                return wntr.network.WaterNetworkModel(str(path)), []
        except Exception as exc:  # any parse error of the library
            raise OutilError(f"Fichier {path.name} illisible par EPANET ({exc})") from None
    from hydra_etudes.m13_reseau import calc
    from hydra_etudes.m13_reseau.outputs import run_chain

    try:
        ch = run_chain(path)
    except (ValueError, FileNotFoundError) as exc:
        raise OutilError(str(exc)) from None
    if ch.stopped or ch.result is None:
        raise OutilError(ch.stopped or "Réseau non dimensionné")
    wn, _, _ = calc.build(ch.result.project, "extended", calc.options())
    return wn, ["Réseau dimensionné par Hydra, consommations du cas « 24 h » répétées chaque jour"]


def fix_unfed_tanks(wn: Any) -> tuple[Any, list[str]]:
    """Without any source, tanks would empty in a run of several days: they become fixed heads."""
    import wntr

    if wn.num_reservoirs or not wn.num_tanks:
        return wn, []
    d = wn.to_dict()
    names = []
    for n in d["nodes"]:
        if n["node_type"] == "Tank":
            names.append(n["name"])
            head, xy = n["elevation"] + n["init_level"], n.get("coordinates")
            name = n["name"]
            n.clear()
            n.update(name=name, node_type="Reservoir", base_head=head, coordinates=xy)
    return wntr.network.from_dict(d), [
        f"Réservoir(s) {', '.join(names)} sans arrivée dans le modèle : niveau tenu constant, le temps "
        "passé dans le réservoir n'est PAS compté dans l'âge"
    ]


@register
class Qualite(Outil):
    id = "qualite"

    def run(self, e: Entree) -> Resultat:
        if e.file is None:
            raise OutilError("Choisir un réseau (fichier EPANET .inp ou réseau dessiné sur la carte)")
        wn, notes = load_network(e.file)
        return self.on_network(wn, e, notes)

    def on_network(self, wn: Any, e: Entree, notes: list[str]) -> Resultat:
        v, cfg, ref = e.values, self.settings, f"EPANET ; {self.reference}"
        wn, more = fix_unfed_tanks(wn)
        notes = [*notes, *more]
        t = wn.options.time
        t.duration = int(v["duree_h"] * 3600)
        t.quality_timestep = int(cfg["quality_step_s"])
        t.report_start = 0
        t.statistic = "NONE"
        q = wn.options.quality
        age = self._quality(wn, "AGE", float(cfg["quality_tolerance"])) / 3600.0
        q.inpfile_units = "mg/L"
        for _, node in wn.nodes():
            node.initial_quality = v["C0_mg_l"] / 1000.0  # kg/m3
        for _, pipe in wn.pipes():
            pipe.bulk_coeff = pipe.wall_coeff = None  # the values asked, not those of the file
        r = wn.options.reaction
        r.bulk_order = r.wall_order = 1
        r.bulk_coeff, r.wall_coeff = -v["kb_per_day"] / DAY_S, -v["kw_m_day"] / DAY_S
        cl = self._quality(wn, "CHEMICAL", float(cfg["quality_tolerance"])) * 1000.0

        end, last = age.index[-1], float(cfg["last_h"]) * 3600
        day = age.index > end - last
        before = (age.index > end - 2 * last) & ~day
        demand = self._demand
        rows: list[list[Any]] = []
        steps: list[CalcStep] = []
        data = {"C0": v["C0_mg_l"], "kb": v["kb_per_day"], "kw": v["kw_m_day"]}
        drift, worst_age, worst_cl = 0.0, ("", -1.0), ("", float("inf"))
        for i, name in enumerate(wn.junction_name_list, start=1):
            a_max, c_min = float(age.loc[day, name].max()), float(cl.loc[day, name].min())
            q_l = float(demand.loc[day, name].mean()) * 1000
            used = q_l > float(cfg["idle_l_s"])
            rows.append([name, round(q_l, 3), round(a_max, 1), round(c_min, 3)])
            if not used:
                continue
            drift = max(drift, abs(float(age.loc[day, name].mean() - age.loc[before, name].mean())))
            steps.append(make_step(f"OUT.QUA.{i}.age", f"Âge maximal de l'eau, nœud {name}",
                                   "d(age)/dt = 1 le long du parcours, mélange aux nœuds", {}, a_max,
                                   "h", ref, section=SECTION))  # fmt: skip
            steps.append(make_step(f"OUT.QUA.{i}.Cl", f"Chlore libre minimal, nœud {name}",
                                   "dC/dt = -(kb + 4 kw / D) C (transfert à la paroi compris)", data, c_min,
                                   "mg/L", ref, section=SECTION))  # fmt: skip
            steps.append(check(f"OUT.QUA.{i}.check_Cl", f"Chlore libre au nœud {name}", "C >= C_min", c_min,
                               v["Cmin_mg_l"], "mg/L", "valeur saisie, config/outils.yaml (DEMO – à confirmer)",
                               sense=">=", lhs_symbol="C", rhs_symbol="C_min", section=SECTION))  # fmt: skip
            worst_age = max(worst_age, (name, a_max), key=lambda x: x[1])
            worst_cl = min(worst_cl, (name, c_min), key=lambda x: x[1])
        if not steps:
            raise OutilError("Aucun nœud ne consomme d'eau dans ce réseau : l'âge n'a pas de sens")
        rows.sort(key=lambda x: -x[2])
        bad = sum(1 for s in steps if s.check is not None and not s.check.ok)
        n = len(steps) // 3
        resume = [
            f"Eau la plus vieille : {worst_age[1]:.0f} h au nœud {worst_age[0]}. "
            f"Chlore le plus bas : {worst_cl[1]:.2f} mg/L au nœud {worst_cl[0]}.",
            f"{bad} nœud(s) sur {n} sous {v['Cmin_mg_l']:g} mg/L." if bad
            else f"Les {n} nœuds gardent au moins {v['Cmin_mg_l']:g} mg/L.",
        ]  # fmt: skip
        if drift > float(cfg["steady_h"]):
            notes.insert(0, f"L'âge change encore de {drift:.1f} h d'un jour à l'autre : augmenter la durée simulée "
                            "(eau presque immobile, ou réservoir qui se renouvelle lentement)")  # fmt: skip
        notes.append("kb, kw et le chlore à la source sont DEMO tant qu'ils ne sont pas mesurés : seul l'âge "
                     "de l'eau dépend uniquement du réseau et des consommations")  # fmt: skip
        idle = [r[0] for r in rows if r[1] <= float(cfg["idle_l_s"])]
        if idle:
            shown = ", ".join(idle[:10]) + (" …" if len(idle) > 10 else "")
            notes.append(f"{len(idle)} nœud(s) sans consommation, montrés mais non vérifiés : {shown}")
        table = Tableau(f"Dernières {cfg['last_h']:g} h", ["Nœud", "Consommation (L/s)", "Âge max (h)", "Chlore min (mg/L)"], rows)
        return Resultat(self.id, self.conf["label"], resume, steps, [table], notes)

    def _quality(self, wn: Any, parameter: str, tolerance: float) -> Any:
        wn.options.quality.parameter = parameter
        wn.options.quality.tolerance = tolerance
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                r, _ = run_epanet_report(wn)
        except EpanetError as exc:
            raise OutilError(f"EPANET n'a pas pu calculer ce réseau ({exc})") from None
        self._demand = r.node["demand"]
        return r.node["quality"]
