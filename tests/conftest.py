"""Former demo defaults, pinned for the tests whose hand values were computed with them.

The demo defaults changed (docs/DEMO_DECISIONS.md): population 2500 -> 900, fire reserve
120 -> 30 m3, ag 0.15 -> 0.10 g, partial uplift accepted for ACC with e <= 0.25 Dr.
The hand calculations of the older tests stay valid with the inputs pinned here.
"""

import shutil

import pytest
import yaml

from hydra_etudes.config import config_dir, load_config


def _former_foundation() -> dict:
    fc = load_config("foundation")
    fc["uplift_allowed"] = {"ELS": False, "ELU": False, "ACC": False}
    fc["core_ratio"] = {"ELS": 0.125, "ELU": 0.125, "ACC": 0.125}
    return fc


@pytest.fixture(autouse=True)
def rules_provider_in_tests(monkeypatch):
    """No test reaches a real model: the shipped provider (config/ai.yaml, ollama since V7) is
    replaced by the rules. A test that needs a provider sets ai_layer.configured itself."""
    from hydra_etudes import ai_layer

    monkeypatch.setattr(ai_layer, "configured", lambda: "rules")

    def no_model_list(*_):  # the list of the Ollama models is never read: configured model kept
        raise OSError("no network in the tests")

    monkeypatch.setattr(ai_layer, "_get", no_model_list)


@pytest.fixture(scope="session")
def no_uplift_foundation() -> dict:
    """foundation.yaml with no uplift and e <= Dr/8 for every combination (spec_M6 v1)."""
    return _former_foundation()


@pytest.fixture(scope="session")
def former_config_dir(tmp_path_factory):
    """Copy of config/ with the former foundation rule and fire reserve (HYDRA_CONFIG_DIR)."""
    d = tmp_path_factory.mktemp("former") / "config"
    shutil.copytree(config_dir(), d)
    hyd = load_config("hydraulics")
    hyd["fire_reserve_m3"] = 120
    for name, data in (("foundation", _former_foundation()), ("hydraulics", hyd)):
        (d / f"{name}.yaml").write_text(
            yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8"
        )
    _pre_review_patch(d)
    return d


# Review C6-C10 (2026-12-10) changed the defaults: importance factor 1.0 -> 1.2, crack width
# check on, temperature gradient on. The method tests of M3, M5, M6 and the design loop were
# hand-calculated with the former values: they run on a copy of config/ with those three values
# (the new behaviour has its own hand-checked tests, tests/test_review_c6_c10.py).
PRE_REVIEW = {
    "seismic.yaml": ("importance_factor: 1.2", "importance_factor: 1.0"),
    "durability.yaml": (
        "  enabled: true                # review C9",
        "  enabled: false               # review C9",
    ),
    "rc_design.yaml": ("thermal:\n  enabled: true", "thermal:\n  enabled: false"),
}


def _pre_review_patch(d):
    for name, (old, new) in PRE_REVIEW.items():
        text = (d / name).read_text(encoding="utf-8")
        if new in text:  # copied from an already patched folder
            continue
        assert old in text, f"{name}: {old!r} not found"
        (d / name).write_text(text.replace(old, new, 1), encoding="utf-8")


@pytest.fixture(scope="session")
def pre_review_dir(tmp_path_factory):
    d = tmp_path_factory.mktemp("pre_review") / "config"
    shutil.copytree(config_dir(), d)
    _pre_review_patch(d)
    return d


@pytest.fixture(scope="module")
def pre_review_config(pre_review_dir):
    """Use for a whole module: `pytestmark = pytest.mark.usefixtures("pre_review_config")` does
    not reach module fixtures, so modules depend on it from their first module fixture."""
    import os

    from hydra_etudes import config

    old = os.environ.get("HYDRA_CONFIG_DIR")
    os.environ["HYDRA_CONFIG_DIR"] = str(pre_review_dir)
    config.clear_cache()
    yield pre_review_dir
    if old is None:
        os.environ.pop("HYDRA_CONFIG_DIR", None)
    else:
        os.environ["HYDRA_CONFIG_DIR"] = old
    config.clear_cache()
