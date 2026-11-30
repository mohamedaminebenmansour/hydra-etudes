import pytest

from hydra_etudes import config


@pytest.fixture(autouse=True)
def _fresh_cache():
    config.clear_cache()
    yield
    config.clear_cache()


@pytest.mark.parametrize("name", config.CONFIG_NAMES)
def test_all_configs_load_and_are_flagged_demo(name):
    data = config.load_config(name)
    assert data["meta"]["status"] == "DEMO"


def test_known_values():
    assert config.get("materials", "concrete.fck_mpa") == pytest.approx(30.0, rel=0.01)
    assert config.get("materials", "steel.gamma_s") == pytest.approx(1.15, rel=0.01)
    assert config.get("demo_assumptions", "seismic.soil_factor_s.B") == pytest.approx(1.2, rel=0.01)
    assert config.get("checks", "hydraulics.min_service_pressure_kpa") == pytest.approx(100.0)


def test_hand_calc_from_config():
    # fcd = alpha_cc * fck / gamma_c = 1.0 * 30 / 1.5 = 20.0 MPa
    c = config.load_config("materials")["concrete"]
    fcd = c["alpha_cc"] * c["fck_mpa"] / c["gamma_c"]
    assert fcd == pytest.approx(20.0, rel=0.01)
    # fyd = 500 / 1.15 = 434.78 MPa
    s = config.load_config("materials")["steel"]
    assert s["fyk_mpa"] / s["gamma_s"] == pytest.approx(434.78, rel=0.01)


def test_cache_parses_once_and_returns_copies():
    a = config.load_config("materials")
    a["concrete"]["fck_mpa"] = -1.0  # mutating the copy must not leak into the cache
    b = config.load_config("materials")
    assert b["concrete"]["fck_mpa"] == 30.0
    info = config._load_raw.cache_info()
    assert info.misses == 1 and info.hits == 1


def test_missing_key_and_file():
    with pytest.raises(KeyError, match="concrete.nope"):
        config.get("materials", "concrete.nope")
    with pytest.raises(FileNotFoundError):
        config.load_config("does_not_exist")


def test_env_override(tmp_path, monkeypatch):
    (tmp_path / "materials.yaml").write_text("meta: {status: DEMO}\nx: 2.5\n", encoding="utf-8")
    monkeypatch.setenv("HYDRA_CONFIG_DIR", str(tmp_path))
    assert config.get("materials", "x") == 2.5
