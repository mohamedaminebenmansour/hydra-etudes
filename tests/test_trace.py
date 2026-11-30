import pytest
from pydantic import ValidationError

from hydra_etudes.trace import CalcStep, Trace, make_step


def daily_volume(population: int, dotation_l_per_day: float) -> CalcStep:
    """Example pure calc: V = P * d / 1000 [m3/day]."""
    v = population * dotation_l_per_day / 1000.0
    return make_step(
        id="hydraulics.daily_volume",
        title="Daily consumption",
        formula="V = P * d / 1000",
        inputs={"P": population, "d": dotation_l_per_day},
        value=v,
        unit="m3/day",
        reference="test",
    )


def test_pure_step_hand_value():
    # 5000 inhabitants * 120 L/day / 1000 = 600 m3/day
    s = daily_volume(5000, 120.0)
    assert s.value == pytest.approx(600.0, rel=0.01)
    assert s.module == "hydraulics"
    assert s.check is None


def test_step_is_immutable_and_id_namespaced():
    s = daily_volume(1, 1.0)
    with pytest.raises(ValidationError):
        s.value = 0  # type: ignore[misc]
    with pytest.raises(ValidationError):
        make_step("noModule", "t", "f", {}, 1.0, "-", "r")


def _check(id_: str, ok: bool) -> CalcStep:
    return make_step(id_, "chk", "a <= b", {"a": 1.0, "b": 2.0}, 0.5, "-", "checks.yaml", ok)


def test_trace_add_get_filter():
    t = Trace()
    last = t.add(daily_volume(5000, 120.0), _check("structure.crack", True))
    assert last.id == "structure.crack"
    t.add(_check("stability.soil", False))
    assert len(t) == 3
    assert "hydraulics.daily_volume" in t
    assert t.get("hydraulics.daily_volume").value == pytest.approx(600.0)
    assert [s.id for s in t.by_module("structure")] == ["structure.crack"]
    assert t.by_module("unknown") == []
    assert t.modules() == ["hydraulics", "structure", "stability"]
    assert [s.id for s in t.failed_checks()] == ["stability.soil"]
    assert len(t.checks()) == 2


def test_trace_rejects_duplicates():
    t = Trace()
    t.add(daily_volume(1, 1.0))
    with pytest.raises(ValueError, match="Duplicate"):
        t.add(daily_volume(2, 2.0))
    with pytest.raises(KeyError):
        t.get("nope.nope")


def test_trace_to_dict_roundtrip():
    t = Trace()
    t.add(daily_volume(5000, 120.0))
    d = t.to_dict()
    assert d["steps"][0]["formula"] == "V = P * d / 1000"
    t2 = Trace.model_validate(d)
    assert t2.get("hydraulics.daily_volume").value == pytest.approx(600.0)
    with pytest.raises(ValidationError):
        Trace.model_validate({"steps": d["steps"] * 2})
