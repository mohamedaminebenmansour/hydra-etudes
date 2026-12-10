"""Runs the validator on tests/reference: fails if any `exact` item is RED.

No grey (NOT IMPLEMENTED) item is allowed: every `exact` or `approx` item must be green.
"""

import pytest

from hydra_etudes import validation

# Grey allowed ONLY for these items (ref id, block, item), « en attente de la décision du
# propriétaire, voir docs/RUN_LOG.md E4-E6 »: pn_choice and by_DE_PN_m (PN of pipe 9: the study's
# own PN rule gives PN16 at node 2 = 100.99 m, the study keeps PN10; INCONSISTENT note
# distribution.pn_rule), protection_effect (status exact but no expected value in ref_07).
# Every other exact / approx item of every reference must be GREEN.
PENDING_ITEMS = {
    ("ref_07_chaamba", "network_static", "pn_choice"),
    ("ref_07_chaamba", "quantities", "by_DE_PN_m"),
    ("ref_07_chaamba", "water_hammer", "protection_effect"),
}
# V7: emptied in step N7 (every ref_08 item has its adapter). No reference may be grey.
# V9 P8: ref_10 is 100 % green and left this set. ref_10b_guattar_pl1 stays: its 12 « reading » items
# (profiles_found, pl1_points, ...) need the OCR of the stroke PDF (Tesseract + data/real/guattar/
# PROFIL_ABD_FINAL.pdf), neither of which is available on this machine; the 8 depth items and
# redesign_pl1 (from the hand-read CSV) are green and no item is red.
PENDING_REFS: set[str] = {"ref_10b_guattar_pl1"}


@pytest.fixture(scope="module")
def report():
    return validation.run()


def test_no_exact_item_is_red(report):
    assert report.ok, "\n" + validation.summary_text(report)


def test_ref_01_materials_fully_green(report):
    s = report.summary("ref_01_bael_materials")
    assert s.testable == 19
    assert s.pct_green == pytest.approx(100.0), validation.summary_text(report)


def test_every_reference_file_is_loaded(report):
    ids = {s.ref_id for s in report.summaries}
    assert len(ids) == len(validation.reference_files())
    assert {"ref_01_bael_materials", "ref_02_sidi_khouiled_1000m3"} <= ids


def test_ref_04_epanet_fully_green(report):
    s = report.summary("ref_04_epanet_net1")
    assert s.testable == 4
    assert s.pct_green == pytest.approx(100.0), validation.summary_text(report)


def test_ref_03_implemented_items_all_green(report):
    items = [i for i in report.items if i.ref_id == "ref_03_demo_100m3_hand"]
    implemented = [i for i in items if i.result != validation.GREY]
    assert len(implemented) >= 8  # geometry, hoop, housner x5, wind_factor
    assert all(i.result == validation.GREEN for i in implemented), validation.summary_text(report)


def test_all_implemented_exact_and_approx_items_green(report):
    tested = [
        i
        for i in report.items
        if i.status in ("exact", "approx")
        and not ((i.ref_id, i.block, i.key) in PENDING_ITEMS and i.result == validation.GREY)
        and not (i.ref_id in PENDING_REFS and i.result == validation.GREY)
    ]
    assert all(i.result == validation.GREEN for i in tested), validation.summary_text(report)
    for ref in ("ref_01_bael_materials", "ref_02_sidi_khouiled_1000m3", "ref_03_demo_100m3_hand",
                "ref_04_epanet_net1"):  # fmt: skip
        assert report.summary(ref).pct_green == pytest.approx(100.0), ref


# M10: private client references, absent from a public clone


def _private(report, ref_id):
    summary = next((s for s in report.summaries if s.ref_id == ref_id), None)
    if summary is None or summary.skipped:
        pytest.skip(validation.SKIPPED)
    return summary


def test_ref_06_pipes_fully_green(report):
    s = _private(report, "ref_06_pehd_pv")
    assert s.testable == 12
    assert s.pct_green == pytest.approx(100.0), validation.summary_text(report)


def test_ref_05_profile_geometry_green(report):
    _private(report, "ref_05_zaghdoud_pl07")
    items = [i for i in report.items if i.module == "m10_reseau.profile"]
    assert len(items) == 8
    assert all(i.result == validation.GREEN for i in items), validation.summary_text(report)


# M2 / M3 adapters on the exact reference inputs (hand values in the reference files)


def test_m2_m3_adapters_ref_03():
    from hydra_etudes import validation_registry as vr

    assert vr.m2_geometry_adapter({"D_m": 6.0, "Hw_m": 3.55})["V_m3"] == pytest.approx(
        100.37, rel=0.002
    )
    hoop = vr.m3_hoop_adapter(
        {"gamma_w_kN_m3": 10, "Hw_m": 3.55, "R_int_m": 3.0, "band_convention": "bottom_edge"}
    )
    assert hoop["T_base_kN_per_m"] == pytest.approx(106.5, rel=0.002)  # 10 * 3.55 * 3.00
    h = vr.m3_housner_adapter({"D_m": 6.0, "H_m": 3.55, "g": 9.81})
    assert h["hi_m"] == pytest.approx(0.375 * 3.55, rel=0.005)
    assert h["Tc_s"] == pytest.approx(2.594, rel=0.005)
    assert vr.m3_wind_adapter({"H_m": 20})["qH_over_q10"] == pytest.approx(1.1875)


def test_m3_adapters_ref_02():
    from hydra_etudes import validation_registry as vr

    hoop = vr.m3_hoop_adapter(
        {"gamma_w_kN_m3": 10, "Hw_m": 6.74, "R_int_m": 7.25, "band_height_m": 1.0}
    )
    assert hoop["T_max_kN_per_m"] == pytest.approx(488.65, rel=0.002)  # 10 * 6.74 * 7.25
    # mid-band: 10 * (6.74 - 0.5) * 7.25 = 452.4
    assert hoop["_alternatives"]["T_max_kN_per_m"]["mid_band"] == pytest.approx(452.4, rel=0.002)
    w = vr.m3_wind_adapter({"q10_daN_m2": 70, "H_m": 32.7})
    assert w["qH_daN_m2"] == pytest.approx(95.7, rel=0.005)  # 70 * 2.5 * 50.7 / 92.7


def test_ref_05_hydraulics_green(report):
    _private(report, "ref_05_zaghdoud_pl07")
    items = [i for i in report.items if i.module == "m10_reseau.hydraulics"]
    assert len(items) == 10
    assert all(i.result == validation.GREEN for i in items), validation.summary_text(report)


def test_ref_05_slope_blocks_and_equipment_green(report):
    _private(report, "ref_05_zaghdoud_pl07")
    blocks = [i for i in report.items if i.module == "m10_reseau.slope_blocks"]
    assert len(blocks) == 12  # 4 printed blocks: type, L, P
    equip = {i.key: i for i in report.items if i.module == "m10_reseau.equipment"}
    assert equip["recall"].min == 0.8
    assert all(i.result == validation.GREEN for i in [*blocks, equip["recall"]])
    assert equip["precision"].computed >= 0.5  # not one proposal everywhere


def test_ref_05_fully_green(report):
    s = _private(report, "ref_05_zaghdoud_pl07")
    items = [i for i in report.items if i.module == "m10_reseau.water_hammer"]
    assert len(items) == 2 and all(i.result == validation.GREEN for i in items)
    assert s.pct_green == pytest.approx(100.0), validation.summary_text(report)


@pytest.mark.parametrize("ref_id", ["ref_05_zaghdoud_pl07", "ref_06_pehd_pv"])
def test_private_references_have_no_grey_item(report, ref_id):
    _private(report, ref_id)
    assert not [i for i in report.items if i.ref_id == ref_id and i.result == validation.GREY]
