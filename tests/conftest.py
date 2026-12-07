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
    return d
