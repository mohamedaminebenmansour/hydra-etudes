"""Bearing capacity of a shallow foundation by three published methods (geofound, MIT)."""

from __future__ import annotations

import math

from hydra_etudes.outils.base import Entree, Outil, OutilError, Resultat, Tableau, register
from hydra_etudes.trace import CalcStep, check, make_step, step

SECTION = "Portance"


@register
class Portance(Outil):
    id = "portance"

    def run(self, e: Entree) -> Resultat:
        v, ref = e.values, self.reference
        B, D = v["B_m"], v["D_m"]
        steps: list[CalcStep] = []
        if v["forme"] == "circulaire":
            s = step("OUT.POR.B_eq", "Côté du carré de même surface que le radier circulaire",
                     "B_eq = B * sqrt(pi) / 2", {"B": B}, lambda B: B * math.sqrt(math.pi) / 2,
                     "m", "égalité des surfaces", section=SECTION)  # fmt: skip
            steps.append(s)
            b = length = float(s.value)
        else:
            b, length = sorted((B, v.get("L_m") or B))
        soil = {"phi": v["phi_deg"], "c": v["c_kpa"], "gamma": v["gamma_kn_m3"],
                "B": b, "L": length, "D": D}  # fmt: skip
        rows, limits = [], {}
        for key, m in self.settings["methods"].items():
            q = make_step(f"OUT.POR.{key}.q_ult", f"Contrainte de rupture, {m['label']}",
                          "q_ult = c Nc sc dc + gamma D Nq sq dq + 0.5 gamma B Ng sg dg", soil,
                          self._capacity(m["function"], soil), "kPa", f"{m['label']} ; {ref}",
                          section=SECTION)  # fmt: skip
            a = step(f"OUT.POR.{key}.q_adm", f"Contrainte admissible, {m['label']}",
                     "q_a = q_ult / FS", {"q_ult": float(q.value), "FS": v["FS"]},
                     lambda q_ult, FS: q_ult / FS, "kPa", "coefficient de sécurité global",
                     section=SECTION)  # fmt: skip
            steps += [q, a]
            limits[m["label"]] = float(a.value)
            rows.append([m["label"], round(float(q.value), 1), round(float(a.value), 1)])
        worst = min(limits, key=lambda k: limits[k])
        q_ret = v.get("q_adm_kpa") or e.ouvrage.get("q_adm_kpa") or e.ouvrage.get("soil_q_adm_kpa")
        low = limits[worst]
        text = f"La plus faible contrainte admissible est {low:.0f} kPa ({worst})"
        if q_ret is None:
            resume = [text + ". Donner la contrainte retenue pour la comparer."]
        else:
            q_ret = float(q_ret)
            c = check("OUT.POR.check_q_adm", "Contrainte retenue contre la plus faible des méthodes",
                      "q_ret <= q_a", q_ret, low, "kPa", ref, lhs_symbol="q_ret",
                      rhs_symbol="q_a", section=SECTION)  # fmt: skip
            steps.append(c)
            ok = c.check is not None and c.check.ok
            resume = [f"{text} : la contrainte retenue, {q_ret:.0f} kPa, est "
                      + ("couverte." if ok else "trop forte pour ce sol.")]  # fmt: skip
        return Resultat(self.id, self.conf["label"], resume, steps,
                        [Tableau("Trois méthodes", ["Méthode", "q rupture (kPa)", "q admissible (kPa)"], rows)],
                        [self.settings["note"]])  # fmt: skip

    @staticmethod
    def _capacity(function: str, s: dict[str, float]) -> float:
        import warnings

        with warnings.catch_warnings():  # the library's docstrings give SyntaxWarnings
            warnings.simplefilter("ignore")
            import geofound
            from geofound import capacity

            fd = geofound.create_foundation(s["L"], s["B"], s["D"])
            soil = geofound.create_soil(s["phi"], s["c"], s["gamma"])
            q = float(getattr(capacity, function)(soil, fd))
        if not math.isfinite(q) or q <= 0:
            raise OutilError(f"{function} : pas de résultat pour ces valeurs")
        return q
