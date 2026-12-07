"""Files of the optimiser of a new reservoir: outputs/nouveau-reservoir-<name>/ (spec_M12 §0 steps
5-9, step N6). PROTOTYPE, not for construction.

`run_outputs(path)` is the entry point of the CLI command `nouveau-reservoir`: steps 1-4
(`preliminary.run`), steps 5-9 (`optimise.run`), then
- results.json: inputs summary, variant space, counts, ranking (top 20), Pareto front, rejected
  counts, cheapest per type, finalists, sensitivity, comparison with the demo design, speed, every
  variant (summary);
- trace.json: every step of the preliminary study and of the chosen variant (design, durability,
  cost) + M12.OPT / M12.SENS;
- ranking.csv: the compliant variants by cost (separator ';', UTF-8 with BOM for Excel).
The name is the file name of the reservoir_project.yaml.
"""

from __future__ import annotations

import csv
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau.outputs import check_writable
from hydra_etudes.m12_reservoir import optimise, preliminary
from hydra_etudes.pipeline import DEFAULT_OUT_ROOT, slugify
from hydra_etudes.trace import Trace

PREFIX = "nouveau-reservoir-"
FILES = {"results": "results.json", "trace": "trace.json", "ranking": "ranking.csv"}


@dataclass
class OptimiseOutputs:
    prelim: Any
    result: optimise.OptimiseResult
    trace: Trace
    folder: Path
    files: dict[str, Path]
    runtime_s: float


def folder_name(path: str | Path) -> str:
    """data/demo/nouveau_reservoir.yaml -> nouveau-reservoir-nouveau-reservoir."""
    return f"{PREFIX}{slugify(Path(path).stem)}"


def _row(r: optimise.VariantResult, rank: int | None = None) -> dict[str, Any]:
    return {
        "rang": rank,
        "type": r.variant.type,
        "variante": r.label,
        "conforme": r.compliant,
        "premier_etablissement": r.first_cost,
        "cout_global": r.lifecycle_cost,
        "cout_par_m3": r.cost_per_m3,
        "marge_min_pct": r.min_margin_pct,
        "marge_min_verification": r.min_margin_id,
        "D_m": r.D_m,
        "Hw_m": r.Hw_m,
        "beton_m3": r.concrete_m3,
        "acier_kg": r.steel_kg,
        "dimensions_finales": r.dims,
        "parametres": r.variant.params,
        "motif_rejet": r.reason,
        "verifications_en_echec": r.failing,
        "erreur": r.error,
        "cle": r.key,
    }


def results_json(prelim: Any, res: optimise.OptimiseResult) -> dict[str, Any]:
    ranked = {k: i for i, k in enumerate(res.ranking, start=1)}
    pos = {r.key: i for i, r in enumerate(optimise.rank(res.variants), start=1)}
    return {
        "notice": load_config("outputs")["notice"],
        "projet": {
            "nom": prelim.project.value("nom"),
            "volume_m3": prelim.need.V_adopted_m3,
            "types_retenus": prelim.types.retained,
            "types_faisables": prelim.types.feasible,
        },
        "seed": res.seed,
        "classement_par": res.rank_by,
        "devise": res.currency,
        "espace": res.space,
        "nombre": {
            "variantes": res.n_variants,
            "calculees": res.n_computed,
            "en_cache": res.n_cached,
            "conformes": res.n_compliant,
            "rejetees": res.n_rejected,
        },
        "classement": [_row(res.by_key(k), ranked[k]) for k in res.ranking],
        "pareto": [_row(res.by_key(k), pos[k]) for k in res.pareto],
        "rejets_par_motif": res.rejected_by_reason,
        "verifications_en_echec": res.failing_check_counts,
        "moins_chere_par_type": {
            t: (_row(res.by_key(k), pos[k]) if k else None)
            for t, k in res.cheapest_per_type.items()
        },
        "finalistes": [_row(res.by_key(k), pos[k]) for k in res.finalists],
        "sensibilite": [s.model_dump(mode="json") for s in res.sensitivity],
        "comparaison_demo": res.demo.model_dump(mode="json") if res.demo else None,
        "vitesse": res.speed,
        "variantes": [_row(r, pos.get(r.key)) for r in res.variants],
    }


def write_csv(path: Path, res: optimise.OptimiseResult) -> None:
    cols = ["rang", "type", "variante", "premier_etablissement", "cout_global", "cout_par_m3",
            "marge_min_pct", "marge_min_verification", "D_m", "Hw_m", "beton_m3",
            "acier_kg"]  # fmt: skip
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(cols)
        for i, r in enumerate(optimise.rank(res.variants), start=1):
            row = _row(r, i)
            w.writerow(["" if row[c] is None else
                        (f"{row[c]:.2f}" if isinstance(row[c], float) else row[c])
                        for c in cols])  # fmt: skip


def run_outputs(
    path: str | Path,
    out_root: str | Path = DEFAULT_OUT_ROOT,
    *,
    ocfg: dict[str, Any] | None = None,
    workers: int | None = None,
    progress: Any = None,
) -> OptimiseOutputs:
    """Preliminary study + optimiser of a reservoir_project.yaml, and its files. Raises
    FileNotFoundError / ValueError (data not valid) or PermissionError (a file is open)."""
    t0 = time.perf_counter()
    out = Path(out_root) / folder_name(path)
    files = {k: out / f for k, f in FILES.items()}
    check_writable(files)
    prelim, s_pre = preliminary.run(path)
    res, steps, _ = optimise.run(prelim, ocfg, workers=workers, progress=progress)
    trace = Trace(steps=[*s_pre, *steps])
    out.mkdir(parents=True, exist_ok=True)
    files["results"].write_text(
        json.dumps(results_json(prelim, res), ensure_ascii=False, indent=1), encoding="utf-8"
    )
    files["trace"].write_text(
        json.dumps(trace.to_dict(), ensure_ascii=False, indent=1), encoding="utf-8"
    )
    write_csv(files["ranking"], res)
    return OptimiseOutputs(prelim, res, trace, out, files, time.perf_counter() - t0)
