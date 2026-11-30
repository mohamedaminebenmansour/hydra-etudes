import pytest
from pydantic import ValidationError

from hydra_etudes.models import ProjectInput, StudyResult
from hydra_etudes.trace import make_step

BASE = dict(
    project_name="Demo",
    population=5000,
    dotation_l_per_day=120.0,
    tank_volume_m3=500.0,
    tower_height_m=20.0,
    ground_level_m=100.0,
    critical_user_level_m=105.0,
    support_type="shaft",
    soil_q_adm_kpa=200.0,
    wind_q_kpa=0.8,
    seismic_ag_g=0.15,
    soil_class="B",
)


def test_project_input_valid():
    p = ProjectInput(**BASE)
    assert p.tank_floor_level_m == pytest.approx(120.0)


@pytest.mark.parametrize(
    "override",
    [
        {"support_type": "tripod"},
        {"soil_class": "Z"},
        {"population": 0},
        {"tank_volume_m3": -1.0},
        {"critical_user_level_m": 125.0},  # above tank floor (120 m)
        {"unknown_field": 1},
    ],
)
def test_project_input_rejects(override):
    with pytest.raises(ValidationError):
        ProjectInput(**{**BASE, **override})


def test_study_result_checks_summary_and_serialisation():
    r = StudyResult(inputs=ProjectInput(**BASE))
    r.trace.add(
        make_step("structure.crack", "Crack", "wk <= wmax", {}, 0.00015, "m", "checks.yaml", True),
        make_step("stability.soil", "Soil", "s <= q", {}, 1.2, "-", "checks.yaml", False),
        make_step("hydraulics.v", "V", "V=P*d", {}, 600.0, "m3/day", "-"),
    )
    r.results["hydraulics"] = {"daily_volume_m3": 600.0}
    c = r.checks
    assert (c.total, c.passed, c.failed) == (2, 1, 1)
    assert c.failed_ids == ["stability.soil"] and not c.all_ok
    d = r.to_dict()
    assert d["checks"]["failed"] == 1
    assert d["inputs"]["soil_class"] == "B"
    assert len(d["trace"]["steps"]) == 3
