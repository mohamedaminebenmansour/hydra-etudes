"""M11 pumping (spec_M11 §2.3): hand calculations, Chaâmba study, ref_07 pumping_hmt.

Static lifts: H_forage = dynamic level depth, H_surface = inlet - wellhead.
Rising main: Di = DE - 2e,
J Darcy-Weisbach (Colebrook) and Hazen-Williams (C 120, n 1.85), singular 5 %, margin 10 %,
P = rho g Q HMT / eta (eta 0.55): DEMO values of etude_aep.yaml. Tolerance 1 % (CLAUDE.md).
"""

import copy
import math

import pytest

from hydra_etudes import validation
from hydra_etudes.config import load_config
from hydra_etudes.m11_etude_aep import demand as dem
from hydra_etudes.m11_etude_aep import pumping as pm
from hydra_etudes.m11_etude_aep.studio import ETUDE_ROOT
from hydra_etudes.m11_etude_aep.study_input import read_project
from hydra_etudes.trace import Trace

REL = 0.01
CFG = load_config("etude_aep")
CHAAMBA = ETUDE_ROOT / "chaamba"
G, NU, Q = 9.81, 1.01e-6, 1.0e-3


def _k(hw_c=120.0, n=1.85):
    return pm.Constants(
        g=G, nu=NU, rho=1000.0, colebrook={"k": -2.0, "b": 3.7, "c": 2.51, "tolerance": 1e-12,
        "max_iterations": 100}, laminar={"f_re": 64.0, "re_max": 2000.0, "re_turbulent": 4000.0},
        hw_k=10.67, hw_n=n, hw_n_d=4.87, hw_c=hw_c,
    )  # fmt: skip


def _hand_hw(Di, C=120.0, n=1.85):
    return 10.67 * Q**n / (C**n * Di**4.87) * 1000.0  # m/km


# --------------------------------------------------------------------------- #
# Hand calculations
# --------------------------------------------------------------------------- #


def test_formulas_by_hand():
    assert pm.power_kw(1000.0, 9.81, 0.001, 100.0, 0.5) == pytest.approx(1.962, rel=REL)
    assert pm.hmt(100.0, 5.0, 10.0) == pytest.approx(115.5, rel=REL)
    assert pm.lift(776.54, 676.4) == pytest.approx(100.14, rel=1e-6)
    c = {"tol_pct": 1.0, "approx_pct": 5.0}
    assert pm.compare_status(-0.5, c) == "cohérent"
    assert pm.compare_status(-4.0, c) == "approché"
    assert pm.compare_status(-11.0, c) == "non cohérent"


@pytest.mark.parametrize(
    "DE, PN, Di_mm, J_cb",
    [(75, 16, 61.4, 2.469), (75, 10, 66.0, 1.748), (110, 10, 96.8, 0.282)],
)
def test_section_by_hand(DE, PN, Di_mm, J_cb):
    """Di = DE - 2 e (EN 12201-2: 75 SDR11 e 6.8, 75 SDR17 e 4.5, 110 SDR17 e 6.6).
    V = 4 Q / (pi Di²); Colebrook f checked by its own equation; J_cb hand values (m/km)."""
    r, steps = pm.section_losses("M11.PMP.T", Q, DE, PN, 1000.0, _k())
    Di = Di_mm / 1000.0
    assert r.Di_mm == pytest.approx(Di_mm, rel=1e-6)
    assert r.V_m_s == pytest.approx(4 * Q / (math.pi * Di**2), rel=REL)
    assert r.Re == pytest.approx(r.V_m_s * Di / NU, rel=REL)
    lhs = 1 / math.sqrt(r.f)
    rhs = -2.0 * math.log10(1e-5 / (3.7 * Di) + 2.51 / (r.Re * math.sqrt(r.f)))
    assert lhs == pytest.approx(rhs, rel=1e-6)
    assert r.J_m_km["colebrook"] == pytest.approx(J_cb, rel=REL)
    assert r.J_m_km["hazen_williams"] == pytest.approx(_hand_hw(Di), rel=REL)
    assert r.dH_m["colebrook"] == pytest.approx(J_cb, rel=REL)  # L = 1 km
    assert {s.id for s in steps} >= {"M11.PMP.T.Di", "M11.PMP.T.f", "M11.PMP.T.dH_colebrook"}


def test_variant_de75_by_hand():
    """DE75: 600 m x 2.469 + 2524 m x 1.748 = 1.481 + 4.412 = 5.893 m; x 1.05 = 6.188 m.
    HMT = (100.14 + 6.188) x 1.10 = 116.96 m; P = 9.81 x 0.001 x 116.96 / 0.55 = 2.086 kW;
    implied margin of 132 m: 132 - 106.33 = 25.67 m."""
    spec = CFG["projects"]["chaamba"]["pumping"]["rising_main_variants"]["DE75"]
    v, steps = pm.variant("DE75", spec, Q, 100.14, 3124.0, 132.0, CFG, _k())
    assert v.length_m == pytest.approx(3124.0)
    assert v.dH_lin_m["colebrook"] == pytest.approx(5.893, rel=REL)
    assert v.dH_m["colebrook"] == pytest.approx(6.188, rel=REL)
    assert v.hmt_raw_m["colebrook"] == pytest.approx(106.33, rel=REL)
    assert v.hmt_m["colebrook"] == pytest.approx(116.96, rel=REL)
    assert v.power_kw["colebrook"] == pytest.approx(2.086, rel=REL)
    assert v.implied_margin_m["colebrook"] == pytest.approx(25.67, rel=REL)
    assert v.diff_pct["colebrook"] == pytest.approx(-11.39, rel=REL)
    assert v.status["colebrook"] == "non cohérent"
    hw = 600 * _hand_hw(0.0614) / 1000 + 2524 * _hand_hw(0.066) / 1000
    assert v.dH_lin_m["hazen_williams"] == pytest.approx(hw, rel=REL)
    assert Trace(steps=steps).get("M11.PMP.DE75.L_coherence").ok


def test_variant_de110_takes_project_length():
    """length_m null -> rising_main.length_m: 3124 m x 0.282 m/km = 0.881 m; x 1.05 = 0.925 m."""
    spec = CFG["projects"]["chaamba"]["pumping"]["rising_main_variants"]["DE110"]
    v, _ = pm.variant("DE110", spec, Q, 100.14, 3124.0, None, CFG, _k())
    assert v.length_m == pytest.approx(3124.0)
    assert v.dH_m["colebrook"] == pytest.approx(0.925, rel=REL)
    assert v.hmt_m["colebrook"] == pytest.approx((100.14 + 0.925) * 1.1, rel=REL)
    assert v.implied_margin_m == {} and v.status == {}  # no study HMT: no comparison


def test_variant_length_check_only_when_it_can_fail():
    """E8 review: DE110 takes the length of project.yaml (length_m null), so « L = L_projet » can
    never fail: an info step, not a Check. DE75 (600 + 2524 m given) keeps its Check and fails
    when the project's length differs (3000 m: 4.1 % > 0.5 %). Two sections without a length
    would give 2 x L: refused."""
    de110 = CFG["projects"]["chaamba"]["pumping"]["rising_main_variants"]["DE110"]
    _, steps = pm.variant("DE110", de110, Q, 100.14, 3124.0, None, CFG, _k())
    s = Trace(steps=steps).get("M11.PMP.DE110.L_coherence")
    assert s.check is None and "3124" in str(s.value)
    de75 = CFG["projects"]["chaamba"]["pumping"]["rising_main_variants"]["DE75"]
    _, steps = pm.variant("DE75", de75, Q, 100.14, 3000.0, None, CFG, _k())
    assert not Trace(steps=steps).get("M11.PMP.DE75.L_coherence").ok
    two = {"label": "x", "sections": [{"DE_mm": 110, "PN_bar": 10, "length_m": None}] * 2}
    with pytest.raises(ValueError, match="plusieurs tronçons"):
        pm.variant("X", two, Q, 100.14, 3124.0, None, CFG, _k())


# --------------------------------------------------------------------------- #
# Chaâmba study
# --------------------------------------------------------------------------- #


@pytest.fixture(scope="module")
def chaamba():
    if not (CHAAMBA / "project.yaml").is_file():
        pytest.skip("data/real/chaamba absent")
    return pm.run_pumping("chaamba", CHAAMBA)


def test_chaamba_lifts_and_forage(chaamba):
    """115.95 + 100.14 = 216.09 m; forage HMT (115.95 + 2) x 1.1 = 129.75 m, P = 2.314 kW."""
    res, _ = chaamba
    assert res.H_forage_m == pytest.approx(115.95, rel=1e-6)
    assert res.H_surface_m == pytest.approx(100.14, rel=1e-6)
    assert res.H_total_m == pytest.approx(216.09, rel=1e-6)
    assert res.hmt_forage_m == pytest.approx(129.745, rel=REL)
    assert res.power_forage_kw == pytest.approx(2.314, rel=REL)


def test_chaamba_variants_vs_study(chaamba):
    """Both variants, both methods; none reproduces 132 m with the DEMO margin (reported)."""
    res, _ = chaamba
    assert set(res.variants) == {"DE75", "DE110"}
    de75, de110 = res.variants["DE75"], res.variants["DE110"]
    assert de75.hmt_m["colebrook"] == pytest.approx(116.96, rel=REL)
    assert de110.hmt_m["colebrook"] == pytest.approx(111.17, rel=REL)
    assert de110.implied_margin_m["colebrook"] == pytest.approx(30.93, rel=REL)
    for v in res.variants.values():
        assert v.hmt_m["hazen_williams"] > v.hmt_m["colebrook"]  # C 120 is rougher than eps 0.01 mm
        assert all(s == "non cohérent" for s in v.status.values())
    assert "Aucune variante" in res.conclusion and "approché" in res.conclusion


def test_chaamba_hours_energy_checks(chaamba):
    """Study 2017: 9.4 h; E (DE75) = (2.314 + 2.086) x 9.4 = 41.36 kWh/d.
    Ours 2017 peak day: 37.70 m3/d / 3.6 = 10.47 h <= 20 h."""
    res, steps = chaamba
    t = Trace(steps=steps)
    row = next(r for r in res.hours if r.year == 2017 and r.basis == "étude")
    assert row.hours == pytest.approx(9.4) and row.ok
    assert row.energy_kwh_d["DE75"] == pytest.approx(41.36, rel=REL)
    jmax = next(r for r in res.hours if r.year == 2017 and r.basis == "calcul jour de pointe")
    assert jmax.hours == pytest.approx(10.47, rel=REL) and jmax.ok
    assert res.yield_ok and res.submergence_ok
    assert t.get("M11.PMP.CHK.immersion").value == pytest.approx(9.05, rel=REL)
    assert t.get("M11.PMP.H.volume_forage.2017").ok
    # absorbed power of the submersible pump above the indicative 2.2 kW with eta DEMO 0.55
    assert not t.get("M11.PMP.CHK.puissance.forage").ok
    assert t.get("M11.PMP.CHK.puissance.surface.DE75").ok


def test_chaamba_study_hmt_never_used(chaamba):
    """Changing design_hmt_m changes the comparison only, never the HMT."""
    cfg = load_config("etude_aep")
    project, _ = read_project("chaamba", CHAAMBA, cfg)
    other = project.model_copy(update={"raw": copy.deepcopy(project.raw)})
    other.raw["pumping"]["design_hmt_m"] = 200.0
    d, _ = dem.run(project, cfg)
    a, _ = pm.run(project, d, cfg)
    b, _ = pm.run(other, d, cfg)
    for key in a.variants:
        assert a.variants[key].hmt_m == b.variants[key].hmt_m
        assert a.variants[key].diff_pct != b.variants[key].diff_pct


def test_chaamba_steps_unique_and_traced(chaamba):
    _, steps = chaamba
    trace = Trace(steps=steps)
    assert {s.id.split(".")[1] for s in trace.steps} == {"PRJ", "PMP"}
    assert all(s.module == "M11" and s.reference for s in trace.steps)


@pytest.mark.slow
def test_ref_07_pumping_hmt():
    report = validation.run()
    items = {i.key: i for i in report.items if i.block == "pumping_hmt"}
    assert set(items) == {"static_lift_surface_pump_m", "hmt_consistency"}
    assert all(i.result == validation.GREEN for i in items.values()), validation.summary_text(
        report
    )
    assert items["static_lift_surface_pump_m"].computed == pytest.approx(100.14, rel=1e-6)
    assert "alternatives" in items["hmt_consistency"].note
