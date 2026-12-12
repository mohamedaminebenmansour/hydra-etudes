"""Ready-made scenarios of a project (docs/spec_simulation.md §8).

config/simulation.yaml `prets` lists usual questions (« et si le sol est moins bon ? ») with the
value they move and how. `prets(p)` applies them to every ouvrage of the project that has the
value: the result is a list of ordinary `Scenario`s, not saved, that the engineer calculates as
they are or edits first. Pure: no file, no engineering, every moved value has origin « demo ».
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from hydra_etudes.config import load_config
from hydra_etudes.projet.model import Ouvrage, Project
from hydra_etudes.simulation.model import Scenario, check


def genre(o: Ouvrage) -> str:
    """Catalogue type of a `reservoir`, else the kind of the ouvrage."""
    t = o.data.get("type")
    return str(t.value) if o.kind == "reservoir" and t is not None else o.kind


def champs(o: Ouvrage) -> dict[str, dict[str, Any]]:
    """key -> label, choices, min, max, integer, help of the values of `o` (empty when unknown)."""
    from hydra_etudes.catalogue import CatalogueError, form

    if o.kind == "reservoir":
        try:
            return {f.key: {"libelle": f.label, "choix": list(f.choices or []), "min": f.min, "max": f.max,
                            "aide": f.help} for f in form(genre(o))}  # fmt: skip
        except CatalogueError:
            return {}
    if o.kind == "chateau_eau":
        return {k: {"libelle": v, "choix": [], "min": None, "max": None, "aide": ""}
                for k, v in load_config("ui_fr")["fields"].items()}  # fmt: skip
    return {}


def _nombre(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def nouvelle_valeur(base: Any, regle: Mapping[str, Any]) -> Any:
    """The moved value, None when the rule does not apply to `base`."""
    if "suivant" in regle:
        return {str(k): v for k, v in regle["suivant"].items()}.get(str(base))
    if "remplacer" in regle:
        return regle["remplacer"]
    if not _nombre(base) or base == 0:  # 0 = « calculé par Hydra »: nothing to move
        return None
    v = base * regle.get("multiplier", 1.0) + regle.get("ajouter", 0.0)
    v = round(v, regle.get("decimales", 2))
    return int(v) if isinstance(base, int) and float(v).is_integer() else v


def _texte(x: Any) -> str:
    return f"{x:g}".replace(".", ",") if _nombre(x) else str(x)


def prets(p: Project) -> list[Scenario]:
    """Ready-made scenarios of every ouvrage, in the order of the ouvrages then of the config."""
    cfg = load_config("simulation")["prets"]
    out: list[Scenario] = []
    for o in p.ouvrages:
        infos = champs(o)
        for r in cfg["liste"]:
            cle = r["cle"]
            if genre(o) not in r["types"] or cle not in o.data:
                continue
            if any(k in o.data and o.data[k].value for k in r.get("sauf_si", [])):
                continue
            base = o.data[cle]
            v = nouvelle_valeur(base.value, r)
            f = infos.get(cle, {})
            if v is None or v == base.value or (f.get("choix") and v not in f["choix"]):
                continue
            if _nombre(v) and ((f.get("min") is not None and v < f["min"])
                               or (f.get("max") is not None and v > f["max"])):  # fmt: skip
                continue
            mots = {"base": _texte(base.value), "valeur": _texte(v)}
            s = Scenario(id=f"{o.id[:40].rstrip('-')}-{r['id']}", titre=r["titre"].format(**mots),
                         question=r["question"].format(**mots), ouvrage=o.id,
                         changements=[{"cible": f"{o.id}.{cle}",
                                       "valeur": {"value": v, "unit": base.unit, "origin": cfg["origine"],
                                                  "source": cfg["source"]}}])  # fmt: skip
            if not check(p, s):
                out.append(s)
    return out
