"""Example projects (config/projects.yaml `examples`): real or DEMO studies already in the
repository, turned into ordinary projects. They replace the menu groups named after one project
(« Étude Chaâmba »...): any project gets the same pages.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from hydra_etudes.config import load_config
from hydra_etudes.projet.model import Ouvrage
from hydra_etudes.projet.repository import REPO_ROOT, ProjectError, ProjectRepository
from hydra_etudes.projet.sourced import Sourced


def catalogue(base: Path = REPO_ROOT) -> dict[str, dict[str, Any]]:
    """Examples available on this computer (a private one only when its files are here)."""
    out = {}
    for eid, ex in load_config("projects")["examples"].items():
        sources = [base / f for o in ex["ouvrages"] for f in o.get("files", [])]
        available = all(s.exists() for s in sources)
        if ex.get("private") and not available:
            continue
        out[eid] = {**ex, "available": available}
    return out


def _data_from(ref: str) -> dict[str, Sourced]:
    fname, _, key = ref.partition(":")
    block = load_config(fname)
    for part in key.split("."):
        block = block[part]
    src = f"config/{fname}.yaml {key}"
    return {k: Sourced(value=v, origin="demo", source=src) for k, v in block.items()}


def _reservoir_data(type_key: str, values: dict[str, Any]) -> dict[str, Sourced]:
    """Form of a catalogue type: defaults (origin « default »), then the example's own values."""
    from hydra_etudes.catalogue import form

    src = "config/projects.yaml examples"
    data = {"type": Sourced(value=type_key, origin="demo", source=src)}
    for f in form(type_key):
        if f.default is not None:
            data[f.key] = Sourced(value=f.default, unit=f.unit, origin="default",
                                  source="config/catalogue.yaml")  # fmt: skip
    units = {f.key: f.unit for f in form(type_key)}
    for k, v in values.items():
        data[k] = Sourced(value=v, unit=units.get(k, ""), origin="demo", source=src)
    return data


def materialise(eid: str, repo: ProjectRepository, *, pid: str | None = None,
                base: Path = REPO_ROOT) -> Any:  # fmt: skip
    """Create project `pid` (default: the example id, -2... if taken) from example `eid`."""
    cat = catalogue(base)
    if eid not in cat:
        raise ProjectError(
            f"exemple {eid!r} inconnu ou absent de cet ordinateur ({', '.join(cat)})"
        )
    ex = cat[eid]
    if not ex["available"]:
        raise ProjectError(f"exemple {eid!r} : fichiers sources absents")
    pid = pid or (eid if not repo.folder(eid).exists() else repo.new_id(eid))
    p = repo.create(ex["title"], id=pid, maitre_ouvrage=ex["maitre_ouvrage"],
                    mission=ex["mission"], example=eid)  # fmt: skip
    try:
        ouvrages = []
        for spec in ex["ouvrages"]:
            paths: list[str] = []
            for f in spec.get("files", []):
                src = base / f
                p, added = repo.add_file(p, src, dest=f"{spec['id']}/{src.name}",
                                         origin="imported", source=f)  # fmt: skip
                paths += added
            data = _data_from(spec["data_from"]) if spec.get("data_from") else {}
            if spec.get("reservoir_type"):
                data = _reservoir_data(spec["reservoir_type"], spec.get("values", {}))
            ouvrages.append(Ouvrage(id=spec["id"], kind=spec["kind"], name=spec.get("name", ""),
                                    inputs=paths, data=data))  # fmt: skip
        p = p.model_copy(update={"ouvrages": ouvrages})
        p = type(p).model_validate(p.model_dump())
        repo.save(p)
    except Exception:
        repo.delete(p.id)
        raise
    return p
