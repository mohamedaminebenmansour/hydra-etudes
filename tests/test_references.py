"""Runs the validator on tests/reference: fails if any `exact` item is RED.

Grey (NOT IMPLEMENTED) items are allowed. Implemented references must stay green.
"""

import pytest

from hydra_etudes import validation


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
