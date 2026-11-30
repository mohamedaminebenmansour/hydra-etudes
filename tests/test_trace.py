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


# --------------------------------------------------------------------------- #
# v2: step / check helpers, substitution
# --------------------------------------------------------------------------- #
from hydra_etudes.trace import Check, check, fmt_sig, step, substitute  # noqa: E402


def test_step_ring_tension_substituted():
    # Hand calc: T = 10 * 3.55 * 3.0 = 106.5 kN/m
    s = step(
        "tank.ring_tension",
        "Ring tension",
        "T = gamma_w * h * R",
        {"gamma_w": 10, "h": 3.55, "R": 3.0},
        lambda gamma_w, h, R: gamma_w * h * R,
        "kN/m",
        "test",
        section="5.3.2",
    )
    assert s.value == pytest.approx(106.5, rel=0.01)
    assert s.substituted == "T = 10 × 3.55 × 3.00"  # spec_00 §3
    assert s.inputs == {"gamma_w": 10, "h": 3.55, "R": 3.0}
    assert s.section == "5.3.2" and s.check is None and s.note == ""


@pytest.mark.parametrize(
    "x, expected",
    [
        (3.0, "3.00"),
        (10, "10"),  # ints shown as-is
        (10.0, "10.0"),
        (2500, "2500"),
        (3.55, "3.55"),
        (106.5, "107"),  # round half up
        (2.675, "2.68"),  # repr-based: not 2.67 from binary 2.67499...
        (999.6, "1000"),
        (32164.2, "32200"),
        (0.000153, "0.000153"),
        (9.996, "10.0"),
        (-2.5, "-2.50"),
        (0, "0"),
        ("FTP", "FTP"),
    ],
)
def test_fmt_sig(x, expected):
    assert fmt_sig(x) == expected


def test_substitute_whole_words_only_and_negatives():
    # 'h' must not be replaced inside 'h_w' or 'sqrt'; 'eta' not inside 'beta'
    out = substitute("y = h + h_w * sqrt(eta) - beta + a", {"h": 2, "eta": 1.6, "a": -1})
    assert out == "y = 2 + h_w × sqrt(1.60) - beta + (-1)"


def test_check_helper_le_and_ge():
    ok = check(
        "structure.sigma_s",
        "Steel stress",
        "sigma_s <= sigma_s_adm",
        150.0,
        164.97,
        "MPa",
        "BAEL",
        lhs_symbol="sigma_s",
        rhs_symbol="sigma_s_adm",
    )
    assert ok.check.ok and ok.ok
    assert ok.substituted == "150 ≤ 165"
    # margin = (164.97 - 150) / 164.97 = 9.07 %
    assert ok.check.margin_pct == pytest.approx(9.07, rel=0.01)
    bad = check("stability.overturn", "Overturning", "Fs >= 1.5", 1.2, 1.5, "-", "x", sense=">=")
    assert not bad.check.ok
    assert bad.substituted == "1.20 ≥ 1.50"
    assert bad.check.margin_pct == pytest.approx(-20.0, rel=0.01)


def test_v1_bool_check_still_accepted():
    s = make_step("a.b", "t", "f", {}, 1.0, "-", "r", True)
    assert isinstance(s.check, Check) and s.check.ok


@pytest.mark.parametrize(
    "x, unit, expected",
    [
        (7.7, "cm2", "7.70"),  # spec_00 §3: 2 decimals for cm²
        (6.4649, "cm²", "6.46"),
        (12.345, "cm2/m", "12.35"),  # half-up
        (106.5, "kN/ml", "107"),  # otherwise 3 significant figures
        (0.0001, "m2", "0.000100"),
    ],
)
def test_fmt_value_display_rounding(x, unit, expected):
    from hydra_etudes.trace import fmt_value

    assert fmt_value(x, unit) == expected


def test_step_display_and_cm2_check():
    s = make_step("M5.HOOP.As", "As", "As = T / s", {}, 7.7, "cm2", "r")
    assert s.display == "7.70 cm2"
    c = check("M5.HOOP.chk", "As", "As_prov >= As_req", 7.7, 6.4649, "cm2", "r", sense=">=")
    assert c.substituted == "7.70 ≥ 6.46"


def test_make_step_section_and_note():
    s = make_step("a.b", "t", "f", {}, 1.0, "-", "r", section="5.3.2", note="hyp")
    assert s.section == "5.3.2" and s.note == "hyp"
