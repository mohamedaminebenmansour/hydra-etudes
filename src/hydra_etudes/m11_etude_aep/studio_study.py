"""Studio JSON of a whole AEP study (spec_M11 §2, §4): GET /api/etude/<name>/study.

No engineering here: study.run_study runs every module once (as the CLI `etude-aep`, without
writing files) and compare.compare builds the comparison with the real study. The result is kept
in this process until a file of the project folder changes (about 0.2 s to compute, 1639 steps).
Values are given in engine units; only the study's water hammer envelopes are added for display.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau.studio import NetworkError
from hydra_etudes.m11_etude_aep.compare import compare
from hydra_etudes.m11_etude_aep.settings import known, settings
from hydra_etudes.m11_etude_aep.study import run_study
from hydra_etudes.m11_etude_aep.water_hammer import read_envelopes
from hydra_etudes.serialize import step_contract
from hydra_etudes.trace_links import input_links

Json = dict[str, Any]

_cache: dict[tuple[str, str], tuple[tuple[tuple[str, int, int], ...], Json]] = {}
_lock = threading.Lock()


def _signature(data_dir: Path) -> tuple[tuple[str, int, int], ...]:
    """Name, modification time and size of every file of the project folder (cache key)."""
    if not data_dir.is_dir():
        return ()
    return tuple(
        (p.name, p.stat().st_mtime_ns, p.stat().st_size)
        for p in sorted(data_dir.iterdir())
        if p.is_file()
    )


def clear_cache() -> None:
    with _lock:
        _cache.clear()


def study_contract(name: str, etude_root: Path) -> Json:
    """JSON of the whole study of project `name`; NetworkError (French) when it cannot be built."""
    texts = load_config("ui_fr")["etude_aep"]
    cfg = load_config("etude_aep")
    if not known(cfg, name, Path(etude_root) / name):
        raise NetworkError(404, [texts["unknown_project"]])
    data_dir = Path(etude_root) / name
    key = (name, str(data_dir.resolve()))
    sig = _signature(data_dir)
    with _lock:
        hit = _cache.get(key)
        if hit is not None and hit[0] == sig:
            return hit[1]
        try:
            out = build(name, data_dir, cfg, texts)
        except FileNotFoundError:
            raise NetworkError(404, [texts["missing_data"].format(name=name)]) from None
        except ValueError as exc:
            raise NetworkError(422, [texts["invalid_data"].format(name=name, error=exc)]) from exc
        _cache[key] = (sig, out)
        return out


def envelopes_contract(data_dir: Path, cfg: Json) -> Json:
    """The study's water hammer envelopes (water_hammer_envelopes.csv), by role of the case
    (config water_hammer.envelope_cases: without, start_with, stop_with). Display only."""
    w = cfg["water_hammer"]
    path = data_dir / w["envelopes_file"]
    env = read_envelopes(path) if path.is_file() else {}
    out: Json = {}
    for role, case in w["envelope_cases"].items():
        rows = env.get(case)
        if rows:
            out[role] = {
                "case": case,
                "nodes": [n for n, _, _ in rows],
                "h_max_m": [hi for _, hi, _ in rows],
                "h_min_m": [lo for _, _, lo in rows],
            }
    return {"file": w["envelopes_file"], "cases": out}


def build(name: str, data_dir: Path, cfg: Json, texts: Json) -> Json:
    t0 = time.perf_counter()
    study, steps = run_study(name, data_dir)
    comparison = compare(study, data_dir)
    run_time_s = time.perf_counter() - t0
    ids = {s.id for s in steps}
    rows = []
    for r in comparison.model_dump(mode="json")["rows"]:
        r["steps"] = [i for i in r["steps"] if i in ids]
        rows.append(r)
    links = input_links(steps, {}, [])
    scfg = cfg["studio"]["study"]
    dump = study.model_dump(mode="json", exclude={"project": {"raw"}, "network": True})
    checks = [s for s in steps if s.check is not None]
    return {
        "meta": {
            "project": name,
            "title": study.title,
            "source": study.source,
            "notice": cfg["outputs"]["notice"],
            "labels": texts["study"],
            "module": texts["schema"]["module"],
            "presentation": texts["presentation"],  # captions of the chapter in Présentation
            "display": {
                **scfg,
                "statuses": cfg["compare"]["statuses"],
                "steg_peak_h": cfg["reservoir_behaviour"]["auto_schedule"]["steg_peak_h"],
                "adopted_method": cfg["pumping"]["adopted_method"],
                "head_loss_methods": cfg["pumping"]["head_loss_methods"],
                "validation_variant": settings(cfg, name)["pumping"]["validation_variant"],
            },
            "checks_ok": sum(1 for s in checks if s.check.ok),  # type: ignore[union-attr]
            "checks_ko": sum(1 for s in checks if not s.check.ok),  # type: ignore[union-attr]
            "n_steps": len(steps),
            "run_time_s": run_time_s,
        },
        "project": dump["project"],
        "demand": dump["demand"],
        "reservoir": dump["reservoir"],
        "pumping": dump["pumping"],
        "water_hammer": {**dump["water_hammer"], "envelopes": envelopes_contract(data_dir, cfg)},
        "quantities": dump["quantities"],
        "comparison": {**comparison.model_dump(mode="json"), "rows": rows},
        "steps": {s.id: step_contract(s, links[s.id], s.title) for s in steps},
    }
