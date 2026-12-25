"""Full water hammer of a pipe profile (TSNet, method of characteristics) beside Hydra's own
Joukowsky / Michaud result (M10 §6): same pipe, same flow, same limits."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import numpy as np

from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau.hydraulics import axis_levels, to_bar
from hydra_etudes.outils.base import Entree, Outil, OutilError, Resultat, Tableau, register
from hydra_etudes.trace import CalcStep, check, make_step, step

SECTION = "Coup de bélier"


@register
class Transitoire(Outil):
    id = "transitoire"

    def run(self, e: Entree) -> Resultat:
        from hydra_etudes.m10_reseau.profile import ProfileError
        from hydra_etudes.m10_reseau.scenarios import run_profile

        if e.file is None:
            raise OutilError("Choisir une conduite avec son profil en long (CSV)")
        try:
            study, _ = run_profile(e.file, e.override or None, epanet=False)
        except ProfileError as exc:
            raise OutilError(str(exc)) from None
        cfg, ref = self.settings, self.reference
        res, wh, pipe = study.results[0], study.water_hammer[0], study.resolved.pipe
        own = next(c for c in wh.classes if c.adopted)
        pump = study.resolved.kind == "refoulement"
        a = float(e.values.get("a_m_s") or own.celerity_m_s)
        T = float(e.values["T_s"]) if e.values.get("T_s") is not None else wh.closure_time_s
        L, Q, g = wh.L_m, res.scenario.Q_m3_s, load_config("hydraulics")["g_m_s2"]
        tc = 2 * L / a
        tf = T + float(cfg["cycles"]) * tc
        n = int(cfg["reaches"])
        if tf * 2 * n * a / L > cfg["max_steps"]:
            raise OutilError(f"Temps de {T:g} s très long devant l'aller-retour de l'onde ({tc:.1f} s) : "
                             "fermeture lente, la formule de Michaud de Hydra suffit")  # fmt: skip
        z = np.array(axis_levels(study.profile, pipe))
        h_start = res.scenario.H0_m
        h_end = h_start - res.dH_total_m
        loss = float(cfg["valve_loss_m"]) if pump else max(h_end - z[-1], float(cfg["valve_loss_min_m"]))
        o = self._simulate({"L": L, "D": pipe.Di_m, "Q": Q, "a": a, "T": T, "hf": res.dH_total_m,
                            "H_up": h_start, "H_valve": loss, "n": n, "tf": tf, "pump": pump})  # fmt: skip
        i = 0 if pump else -1
        what = "arrêt de la pompe" if pump else "fermeture de la vanne aval"
        steps: list[CalcStep] = []

        def add(s: CalcStep) -> float:
            steps.append(s)
            return float(s.value)

        V = add(step("OUT.TSN.V", "Vitesse avant la manœuvre", "V = 4 * Q / (pi * Di^2)",
                     {"Q": Q, "Di": pipe.Di_m}, lambda Q, Di: 4 * Q / (np.pi * Di**2), "m/s",
                     "continuité", section=SECTION))  # fmt: skip
        data = {"L": L, "a": a, "T": T, "Q": Q, "Di": pipe.Di_m, "H0": h_start, "dH": res.dH_total_m}
        up = add(make_step("OUT.TSN.dH_max", f"Plus grande surpression à l'organe ({what})",
                           "dH_max = max(H(t)) - H(0), méthode des caractéristiques", data,
                           o["Hmax"][i] - o["H0"][i], "m", ref, section=SECTION))  # fmt: skip
        down = add(make_step("OUT.TSN.dH_min", f"Plus grande dépression à l'organe ({what})",
                             "dH_min = H(0) - min(H(t)), méthode des caractéristiques", data,
                             o["H0"][i] - o["Hmin"][i], "m", ref, section=SECTION))  # fmt: skip
        dj = add(step("OUT.TSN.dH_J", "Même manœuvre par Joukowsky", "dH_J = a * V / g",
                      {"a": a, "V": V, "g": g}, lambda a, V, g: a * V / g, "m", "Joukowsky",
                      section=SECTION))  # fmt: skip

        pk = np.array([p.pk_m for p in study.profile.points])
        x = pk - pk[0]
        pmax = np.interp(x, o["x"], o["Hmax"]) - z
        pmin = np.interp(x, o["x"], o["Hmin"]) - z
        gamma = load_config("materials")["water"]["unit_weight_kn_m3"]
        jx, jn = int(pmax.argmax()), int(pmin.argmin())
        names = [str(p.point) for p in study.profile.points]
        P_max = add(step("OUT.TSN.P_max", f"Pression maximale sur la conduite (point {names[jx]}, PK {pk[jx]:.0f} m)",
                         "P_max = gamma_w * (H_max - z) / 100",
                         {"gamma_w": gamma, "H_max": float(pmax[jx] + z[jx]), "z": float(z[jx])},
                         lambda gamma_w, H_max, z: to_bar(H_max - z, gamma_w), "bar", ref, section=SECTION))  # fmt: skip
        P_min = add(step("OUT.TSN.P_min", f"Pression minimale sur la conduite (point {names[jn]}, PK {pk[jn]:.0f} m)",
                         "P_min = H_min - z", {"H_min": float(pmin[jn] + z[jn]), "z": float(z[jn])},
                         lambda H_min, z: H_min - z, "m", ref, section=SECTION))  # fmt: skip
        lim_ref = "config/network_criteria.yaml water_hammer (DEMO – à confirmer)"
        c1 = check("OUT.TSN.check_P_max", "Surpression admise par le tube", "P_max <= P_adm", P_max,
                   own.limit_bar, "bar", lim_ref, lhs_symbol="P_max", rhs_symbol="P_adm", section=SECTION)  # fmt: skip
        c2 = check("OUT.TSN.check_P_min", "Pas de rupture de veine (cavitation)", "P_min >= P_cav", P_min,
                   wh.cavitation_limit_m, "m", lim_ref, sense=">=", lhs_symbol="P_min",
                   rhs_symbol="P_cav", section=SECTION)  # fmt: skip
        steps += [c1, c2]
        good = bool(c1.ok and c2.ok)
        resume = [
            f"{what[0].upper()}{what[1:]} en {T:.1f} s : pression de {P_min:.1f} m à {P_max:.1f} bar "
            f"(tube PN {pipe.PN_bar:g}, limite {own.limit_bar:.1f} bar). "
            + ("Les deux limites sont respectées." if good else
               " ".join(t for ok, t in ((c1.ok, "La surpression dépasse la limite du tube."),
                                        (c2.ok, "La veine d'eau peut se rompre au point haut : protection à étudier."))
                        if not ok)),
            f"Le calcul rapide de Hydra donne {own.P_min_m:.1f} m et {own.P_max_bar:.1f} bar pour {wh.closure_time_s:.1f} s.",
        ]  # fmt: skip
        env = [[names[k], round(float(pk[k]), 1), round(float(z[k]), 2), round(to_bar(float(pmax[k]), gamma), 2),
                round(float(pmin[k]), 2), round(wh.points[k].P_min_m, 2)] for k in range(len(pk))]  # fmt: skip
        tables = [
            Tableau("Hydra (formules) et TSNet (seconde par seconde)", ["Grandeur", "Hydra", "TSNet"], [
                ["Variation à l'organe (m)", round(own.dH_m, 1), f"+{up:.1f} / -{down:.1f}"],
                ["Joukowsky (m)", round(own.dH_joukowsky_m, 1), round(dj, 1)],
                ["Pression maximale (bar)", round(own.P_max_bar, 2), round(P_max, 2)],
                ["Pression minimale (m)", round(own.P_min_m, 2), round(P_min, 2)],
            ]),
            Tableau("Enveloppe le long de la conduite",
                    ["Point", "PK (m)", "Axe (m)", "P max (bar)", "P min (m)", "P min Hydra (m)"], env),
            Tableau("Charge à l'organe", ["t (s)", "H (m)"],
                    [[round(t, 3), round(h, 2)] for t, h in zip(o["t"], o["H_t"], strict=True)]),
        ]  # fmt: skip
        notes = [cfg["note"], *(f"{k} : {v.text}" for k, v in study.resolved.values.items() if v.to_confirm)]
        if P_min < wh.cavitation_limit_m:
            notes.insert(0, "Sous la limite de cavitation, la poche de vapeur puis sa fermeture ne sont pas "
                            "calculées : les pressions suivantes ne sont qu'indicatives.")  # fmt: skip
        return Resultat(self.id, self.conf["label"], resume, steps, tables, notes)

    def _simulate(self, data: dict[str, Any]) -> dict[str, Any]:
        with tempfile.TemporaryDirectory(prefix="hydra_tsnet_", ignore_cleanup_errors=True) as tmp:
            out = Path(tmp) / "out.json"
            worker = Path(__file__).with_name("_tsnet_worker.py")
            try:
                p = subprocess.run([sys.executable, str(worker), str(out)], input=json.dumps(data), text=True,
                                   capture_output=True, cwd=tmp, timeout=self.settings["timeout_s"])  # fmt: skip  # noqa: S603
            except subprocess.TimeoutExpired:
                raise OutilError("TSNet n'a pas fini dans le délai") from None
            if p.returncode or not out.is_file():
                last = (p.stderr.strip().splitlines() or ["sans message"])[-1]
                raise OutilError(f"TSNet a échoué : {last}")
            return json.loads(out.read_text(encoding="utf-8"))
