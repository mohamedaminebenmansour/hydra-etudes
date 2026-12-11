import pytest

from hydra_etudes import config


@pytest.fixture(autouse=True)
def _fresh_cache():
    config.clear_cache()
    yield
    config.clear_cache()


ALL_NAMES = (
    config.CONFIG_NAMES
    + config.NETWORK_CONFIG_NAMES
    + config.AEP_CONFIG_NAMES
    + config.RESERVOIR_CONFIG_NAMES
    + config.MAP_NETWORK_CONFIG_NAMES
    + config.PROFILE_IMPORT_CONFIG_NAMES
    + config.CATALOGUE_CONFIG_NAMES
    + config.NOTE_CONFIG_NAMES
    + config.EXCHANGE_CONFIG_NAMES
    + config.SCENE_CONFIG_NAMES
    + config.PAIEMENT_CONFIG_NAMES
    + config.EQUIPEMENT_CONFIG_NAMES
    + config.SIMULATION_CONFIG_NAMES
)


@pytest.mark.parametrize("name", ALL_NAMES)
def test_all_configs_load_and_are_flagged_demo(name):
    data = config.load_config(name)
    assert data["meta"]["status"] == "DEMO"


def test_known_values():
    assert config.get("materials", "bael91.concrete.fc28_mpa") == pytest.approx(25.0, rel=0.01)
    assert config.get("materials", "gamma_s.durable") == pytest.approx(1.15, rel=0.01)
    assert config.get("seismic", "soil.B.S") == pytest.approx(1.2, rel=0.01)
    assert config.get("checks", "hydraulics.min_service_pressure_kpa") == pytest.approx(100.0)


def test_profile_rules_values():
    assert config.get("profile_rules", "depth.depth_target_m") == pytest.approx(1.20)
    assert config.get("profile_rules", "slope.slope_min_falling_pct") == pytest.approx(0.40)
    assert config.get("profile_rules", "trench.trench_width_m") == pytest.approx(
        config.get("network_costs", "quantities.trench_width_m")
    )


def test_hand_calc_from_config():
    # BAEL fbu = 0.85 * fc28 / (theta * gamma_b) = 0.85 * 25 / (1.0 * 1.5) = 14.17 MPa
    m = config.load_config("materials")
    b = m["bael91"]
    fbu = b["fbu"]["k"] * b["concrete"]["fc28_mpa"] / (b["fbu"]["theta"] * m["gamma_b"]["durable"])
    assert fbu == pytest.approx(14.17, rel=0.01)
    # fsu = fe / gamma_s = 400 / 1.15 = 347.83 MPa
    assert b["steel"]["fe_mpa"] / m["gamma_s"]["durable"] == pytest.approx(347.83, rel=0.01)


def test_materials_has_no_unused_ec2_keys():
    m = config.load_config("materials")
    assert set(m["concrete"]) == {"unit_weight_kn_m3"}
    assert set(m["steel"]) == {"es_mpa"}


def test_cache_parses_once_and_returns_copies():
    a = config.load_config("materials")
    a["concrete"]["unit_weight_kn_m3"] = -1.0  # mutating the copy must not leak into the cache
    b = config.load_config("materials")
    assert b["concrete"]["unit_weight_kn_m3"] == 25.0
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
