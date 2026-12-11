"""Engineer's review of the equipment results (docs/spec_equipement.md §6). PROTOTYPE.

Hydra never corrects a document. A failed check (or a doubtful reading, such as an unpaired
flange) becomes an `Avis`: what was found, how it usually is in practice, possible explanations
(some acceptable on site), and a status that only the engineer changes, in a validations file:

    # validations.yaml (beside the bordereau, or --validations)
    EQP.serie_8.depart_dn150.DN_continuite:
      decision: accepte          # accepte | a_corriger | a_verifier
      motif: "compteur DN 100 posé entre deux cônes, voir plan de récolement"
      par: "Ing. responsable"
      date: 2026-12-11

The check itself stays in the trace as calculated: an accepted avis is shown « accepté par … »
with its reason, it is not turned into a pass.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from hydra_etudes.equipement.calcul import OuvrageResult
from hydra_etudes.equipement.model import cfg
from hydra_etudes.trace import CalcStep, fmt_value

DECISIONS = ("accepte", "a_corriger", "a_verifier")


@dataclass
class Avis:
    id: str  # step id
    serie: str
    ouvrage: str
    sujet: str
    constat: str
    usuel: str
    pistes: list[str]
    statut: str = "a_valider"
    motif: str = ""
    par: str = ""
    date: str = ""
    questions: list[str] = field(default_factory=list)

    @property
    def statut_label(self) -> str:
        return cfg()["avis"]["statuts"][self.statut]

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "serie": self.serie, "ouvrage": self.ouvrage, "sujet": self.sujet,
                "constat": self.constat, "usuel": self.usuel, "pistes": self.pistes,
                "statut": self.statut, "statut_label": self.statut_label, "motif": self.motif,
                "par": self.par, "date": self.date}  # fmt: skip


class ValidationError(ValueError):
    pass


def lire_validations(path: Path | None) -> dict[str, dict[str, Any]]:
    """Read the engineer's decisions; an unknown decision is refused (never guessed)."""
    if path is None or not Path(path).is_file():
        return {}
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    if not isinstance(data, Mapping):
        raise ValidationError(f"{path} : un dictionnaire « id d'étape: décision » est attendu")
    out: dict[str, dict[str, Any]] = {}
    for sid, v in data.items():
        v = {"decision": v} if isinstance(v, str) else dict(v or {})
        dec = str(v.get("decision", "")).strip().lower().replace("à", "a").replace(" ", "_")
        if dec not in DECISIONS:
            raise ValidationError(f"{path} : {sid} : décision {v.get('decision')!r} inconnue "
                                  f"(attendu : {', '.join(DECISIONS)})")  # fmt: skip
        if dec == "accepte" and not str(v.get("motif", "")).strip():
            raise ValidationError(f"{path} : {sid} : une acceptation doit donner son motif")
        out[str(sid)] = {"decision": dec, "motif": str(v.get("motif", "")),
                         "par": str(v.get("par", "")), "date": str(v.get("date", ""))}  # fmt: skip
    return out


def _constat(s: CalcStep) -> str:
    ck = s.check
    if ck is None:
        return s.note or s.title
    if ck.unit in ("", "-") and s.note:
        return f"{s.title} : {s.note}"
    lhs = fmt_value(ck.lhs, ck.unit) if ck.lhs is not None else fmt_value(s.value, s.unit)
    rhs = fmt_value(ck.rhs, ck.unit) if ck.rhs is not None else "?"
    txt = f"{s.title} : {ck.criterion} non vérifié ({lhs} pour {rhs} {ck.unit})".replace("  ", " ")
    return txt + (f" – {s.note}" if s.note else "")


def _rule(step_id: str) -> Mapping[str, Any] | None:
    for r in cfg()["avis"]["regles"]:
        if re.search(r["match"], step_id):
            return r
    return None


def avis_de(results: list[OuvrageResult], validations: Mapping[str, Mapping[str, Any]] | None = None
            ) -> list[Avis]:  # fmt: skip
    """One avis per failed check and per « bride non appairée », with the engineer's decision."""
    validations = validations or {}
    out: list[Avis] = []
    for r in results:
        o = r.ouvrage
        for s in r.steps:
            failed = s.check is not None and not s.check.ok
            info = s.check is None and ".bride_libre_" in s.id
            if not (failed or info):
                continue
            rule = _rule(s.id)
            if rule is None:
                rule = {"sujet": s.title, "usuel": "", "pistes": []}
            a = Avis(id=s.id, serie=o.serie, ouvrage=o.nom, sujet=rule["sujet"],
                     constat=_constat(s), usuel=rule.get("usuel", ""), pistes=list(rule.get("pistes", [])))  # fmt: skip
            v = validations.get(s.id)
            if v:
                a.statut, a.motif, a.par, a.date = v["decision"], v["motif"], v["par"], v["date"]
            out.append(a)
    return out


def inconnues(validations: Mapping[str, Any], avis: list[Avis]) -> list[str]:
    """Decisions that name no avis of this run (a step id that changed): reported, not used."""
    ids = {a.id for a in avis}
    return sorted(k for k in validations if k not in ids)


def modele_validations(avis: list[Avis]) -> str:
    """A validations.yaml to fill, one block per avis still to validate (commented)."""
    lines = ["# Décisions de l'ingénieur sur les avis Hydra (docs/spec_equipement.md §6).",
             "# Décommenter un bloc, choisir decision: accepte | a_corriger | a_verifier, donner le motif.",
             "# Hydra ne corrige rien : une acceptation garde le calcul tel quel et cite votre motif.", ""]  # fmt: skip
    for a in avis:
        if a.statut != "a_valider":
            continue
        lines += [f"# Série {a.serie} – {a.sujet} : {a.constat[:150]}",
                  f"# {a.id}:", "#   decision: a_verifier", "#   motif: \"\"", "#   par: \"\"",
                  "#   date: \"\"", ""]  # fmt: skip
    return "\n".join(lines) + "\n"
