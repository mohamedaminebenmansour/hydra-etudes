"""`python -m hydra_etudes profil <file>`: any drawing -> checked profile -> every study of M10, the
depth and slope review and the optimised line, one folder per PL (spec_M14 §4-§6).
PROTOTYPE - NOT FOR CONSTRUCTION.

Nothing is calculated here: readers, repair, M10 (`run_outputs`), `intake`, `outputs`.
Output: outputs/profil-<file>/<PL>/ (the M10 files + profondeur.json), and synthese_profils.xlsx
when the file holds several PLs.
"""

from __future__ import annotations

import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau import pipes
from hydra_etudes.m10_reseau.bundle import failures, verdict
from hydra_etudes.m10_reseau.outputs import NetworkOutputs, run_outputs
from hydra_etudes.m10_reseau.profile import ProfileError
from hydra_etudes.m14_profil import intake as itk
from hydra_etudes.m14_profil import outputs as m14_out
from hydra_etudes.m14_profil.model import REVIEW, ReadProfile
from hydra_etudes.m14_profil.readers import read_file
from hydra_etudes.m14_profil.writer import write_profiles
from hydra_etudes.pipeline import DEFAULT_OUT_ROOT, slugify

FOLDER_PREFIX = "profil-"
SYNTHESIS = "synthese_profils.xlsx"
NOTICE = "PROTOTYPE – NE PAS UTILISER POUR L'EXÉCUTION / PROTOTYPE – NOT FOR CONSTRUCTION"


class ReviewPending(Exception):
    """The reading still has cells to review (red): the French message lists them."""

    def __init__(self, messages: list[str]) -> None:
        super().__init__("\n".join(messages))
        self.messages = messages


@dataclass
class PLResult:
    name: str
    folder: Path
    kind: str = ""
    outputs: NetworkOutputs | None = None
    m14: m14_out.ProfilM14 | None = None
    intake: itk.IntakeResult | None = None
    error: list[str] = field(default_factory=list)
    saved_to: Path | None = None
    accepted_review: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.outputs is not None and not self.error


@dataclass
class ProfilRun:
    source: Path
    folder: Path
    pls: list[PLResult]
    synthesis: Path | None
    runtime_s: float

    @property
    def files(self) -> list[Path]:
        out: list[Path] = []
        for pl in self.pls:
            if pl.outputs is not None:
                out += list(pl.outputs.files.values())
        return out + ([self.synthesis] if self.synthesis else [])


def review_messages(profiles: list[ReadProfile]) -> list[str]:
    """French lines naming each cell still to review (empty list = nothing to review)."""
    out: list[str] = []
    for prof in profiles:
        cells = prof.reading_report["review_cells"]
        if prof.status and not prof.points:
            out.append(f"{prof.name} : le dessin n'a pas pu être lu comme profil ({prof.status}).")
        if cells:
            names = ", ".join(f"{c['point']} {c['field']}" for c in cells)
            out.append(f"{prof.name} : {len(cells)} cellule(s) à vérifier (rouge) : {names}.")
    return out


def _accepted(prof: ReadProfile) -> list[str]:
    return [f"{c['point']} {c['field']}" for c in prof.reading_report["review_cells"]]


def _pipe_di(prof: ReadProfile) -> float | None:
    t = prof.title
    if t.DE_mm is None:
        return None
    try:
        pipe, _ = pipes.select(t.DE_mm, PN_bar=t.PN_bar) if t.PN_bar else pipes.select(t.DE_mm)
        return float(pipe.Di_m)
    except Exception:  # an unknown DE only switches the unit check off
        return None


def run_profil(
    path: str | Path,
    out_root: str | Path | None = None,
    *,
    answers: Mapping[str, Any] | None = None,
    accept_review: bool = False,
    save: bool = False,
    date: str | None = None,
) -> ProfilRun:
    """Read `path` and run every PL it holds.

    answers: content of the answers file (`intake.split_answers`). accept_review: go on although
    cells are red (they are flagged in every output). save: write the answers into
    config/network_scenarios.yaml. Raises ReadError, ReviewPending, IntakeError.
    """
    path = Path(path)
    profiles = read_file(path)
    if not profiles:
        from hydra_etudes.m14_profil.readers.base import ReadError

        raise ReadError(f"{path.name} : aucun profil en long trouvé.")
    return run_profiles(profiles, path, out_root, answers=answers, accept_review=accept_review,
                        save=save, date=date)


def run_profiles(
    profiles: list[ReadProfile],
    path: str | Path,
    out_root: str | Path | None = None,
    *,
    answers: Mapping[str, Any] | None = None,
    accept_review: bool = False,
    save: bool = False,
    date: str | None = None,
) -> ProfilRun:
    """Run profiles already read (and possibly corrected, Studio « Importer »): same as run_profil
    after the reading. Raises ReviewPending, IntakeError."""
    t0 = time.perf_counter()
    path = Path(path)
    pending = review_messages(profiles)
    if pending and not accept_review:
        raise ReviewPending([
            *pending,
            "Corrigez ces cellules (écran « Importer » du Studio, ou le fichier source), "
            "ou relancez avec --accept-review pour calculer quand même : "
            "les sorties porteront alors la mention « lecture non revue ».",
        ])
    names = [p.name for p in profiles]
    per_pl = itk.split_answers(dict(answers), names) if answers else {n: {} for n in names}
    root = Path(out_root) if out_root else DEFAULT_OUT_ROOT
    folder = root / f"{FOLDER_PREFIX}{slugify(path.stem)}"
    results = [_run_one(prof, folder, per_pl[prof.name], accept_review, save, date)
               for prof in profiles]  # fmt: skip
    synthesis = write_synthesis(results, folder / SYNTHESIS) if len(results) > 1 else None
    return ProfilRun(path, folder, results, synthesis, time.perf_counter() - t0)


def _run_one(prof: ReadProfile, folder: Path, answers: Mapping[str, Any], accept: bool,
             save: bool, date: str | None) -> PLResult:  # fmt: skip
    pl = PLResult(name=prof.name, folder=folder / slugify(prof.name))
    pl.accepted_review = _accepted(prof) if accept else []
    pts = [p for p in prof.points if p.tn.value is not None]
    try:
        # 1. project data (type, HMT / H0, Q, closure time)
        known = prof.title.type if prof.title.type in ("refoulement", "gravity") else None
        res, istep = itk.resolve_answers(
            prof.name, answers, pipe_kind=known, Di_m=_pipe_di(prof),
            tn_first_m=pts[0].tn.value if pts else 0.0,
        )  # fmt: skip
        pl.intake, pl.kind = res, res.kind
        if known is None and res.kind_known:  # type given by the user: the meta file says it
            prof.title.type = res.kind
            prof.title.usage = "refoulement" if res.kind == "refoulement" else prof.title.usage
        if pl.accepted_review:
            prof.flags.append(
                f"Lecture non revue : {len(pl.accepted_review)} cellule(s) à vérifier acceptée(s) "
                "(--accept-review) : " + ", ".join(pl.accepted_review)
            )
        # 2. the profile as M10 reads it: <name>.csv + <name>.meta.json
        written = write_profiles([prof], pl.folder)[0]
        if not written.csv_text:
            pl.error = [f"{prof.name} : profil rejeté à l'écriture ({written.status})",
                        *[str(f) for f in written.meta.get("flags", [])]]  # fmt: skip
            return pl
        csv = pl.folder / f"{written.name}.csv"
        # 3. every M10 output + M14 sheet, layer, chapter
        accepted = pl.accepted_review

        def extra(study: Any) -> m14_out.ProfilM14:
            m = m14_out.analyse(study, prof, res, accepted)
            m.steps = [*istep, *m.steps]
            return m

        pl.outputs = run_outputs(csv, folder, res.override, date=date, out_dir=pl.folder, extra=extra)
        pl.m14 = pl.outputs.bundle.m14
        if save and answers and res.override:
            pl.saved_to = itk.save_answers(written.name, res.override)
    except ProfileError as exc:
        pl.error = ["Profil en long non valide :", *exc.errors]
    except itk.IntakeError as exc:
        pl.error = list(exc.errors)
    except PermissionError as exc:
        from hydra_etudes.ui_data import run_error

        pl.error = list(run_error(exc)[1])
    return pl


# --------------------------------------------------------------------------- #
# Synthesis
# --------------------------------------------------------------------------- #

HEADERS = (
    "PL", "Type", "Points", "Longueur [m]", "DE [mm]", "PN [bar]", "H0 [m NGT]", "Q [L/s]",
    "Données à confirmer", "Vérifications M10", "Profondeur max. [m]", "Profondeur moyenne [m]",
    "Longueur sous pente min. [m]", "Déblai en excès [m3]", "Déblai économisé [m3]",
    "Ligne optimisée", "Lecture non revue", "Dossier",
)


def write_synthesis(results: list[PLResult], path: Path) -> Path:
    """One row per PL: the numbers of the study, what is to confirm, the optimised line."""
    from openpyxl.styles import Font

    from hydra_etudes.report_xlsx import new_workbook, write_table

    wb = new_workbook()
    ws = wb.create_sheet("Synthèse des PL")
    rows = []
    for pl in results:
        if not pl.ok or pl.m14 is None or pl.outputs is None:
            rows.append((pl.name, pl.kind, *([""] * 14), " ; ".join(pl.error) or "non calculé",
                         "", pl.folder.name))  # fmt: skip
            continue
        b, d, r = pl.outputs.bundle, pl.m14.depth, pl.m14.redesign
        v = b.study.resolved.values
        confirm = ", ".join(k.split("_")[0] for k, x in v.items() if x.to_confirm) or "aucune"
        rows.append((
            pl.name, "refoulement" if pl.kind == "refoulement" else "gravitaire", len(b.study.profile.points),
            round(d.length_m, 2), b.study.resolved.pipe.DE_mm, b.study.resolved.pipe.PN_bar,
            v["H0_m_ngt"].value, v["Q_l_s"].value, confirm, verdict(b), d.max_depth_m,
            round(d.mean_depth_m, 3), round(d.flat_length_m, 1), d.excess_volume_m3,
            r.volume_saved_m3 if r.volume_saved_m3 is not None else "",
            {"proposal": "proposée", "already_optimal": "déjà optimale",
             "infeasible": "impossible"}[r.status],
            f"{len(pl.accepted_review)} cellule(s)" if pl.accepted_review else "non", pl.folder.name,
        ))  # fmt: skip
    write_table(ws, HEADERS, rows)
    ws.cell(1, len(HEADERS) + 2, NOTICE).font = Font(bold=True, color="C00000")
    for i in range(1, len(HEADERS) + 1):
        ws.column_dimensions[ws.cell(1, i).column_letter].width = 16
    ws.freeze_panes = "B2"
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


def summary_lines(run: ProfilRun) -> list[str]:
    """What the CLI prints for a run (French)."""
    cfg = load_config("network_outputs")
    out = [cfg["notice"]]
    for pl in run.pls:
        out.append(f"PL {pl.name}")
        if not pl.ok or pl.outputs is None or pl.m14 is None:
            out += [f"  ERREUR : {t}" for t in pl.error]
            continue
        b, m = pl.outputs.bundle, pl.m14
        out.append(f"  Type          : {'refoulement' if pl.kind == 'refoulement' else 'gravitaire'}"
                   + ("" if pl.intake and pl.intake.kind_known else " (non lu, supposé)"))  # fmt: skip
        out.append(f"  Vérifications : {verdict(b)}")
        out += [f"    {t}" for t in failures(b)]
        out.append(f"  Profondeur    : max {m.depth.max_depth_m:.2f} m, moyenne {m.depth.mean_depth_m:.2f} m, "
                   f"déblai en excès {m.depth.excess_volume_m3:.1f} m3")  # fmt: skip
        out.append(f"  Ligne optimisée : {m.redesign.message}")
        for q in (pl.intake.unknown if pl.intake else []):
            out.append(f"  À confirmer   : {q} non fourni, valeur DEMO ({itk.make_question(q, pl.kind).demo_fallback})")  # type: ignore[arg-type]
        for text in (pl.intake.warnings if pl.intake else []):
            if text.startswith("Type de conduite non lu"):
                continue  # already shown as « à confirmer »
            out.append(f"  Attention     : {text}")
        if pl.accepted_review:
            out.append(f"  Lecture non revue : {len(pl.accepted_review)} cellule(s) acceptée(s)")
        if pl.saved_to:
            out.append(f"  Réponses enregistrées dans {pl.saved_to}")
        out.append(f"  Dossier       : {pl.folder}")
    return out


__all__ = ["PLResult", "ProfilRun", "ReviewPending", "REVIEW", "run_profil", "run_profiles", "summary_lines"]
