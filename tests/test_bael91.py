"""BAEL 91 materials — hand calculations with fc28 = 25 MPa, fe = 400 MPa, eta = 1.6."""

import copy
import math

import pytest

from hydra_etudes.codes import bael91
from hydra_etudes.config import load_config

REL = 0.01


def test_config_keys():
    m = load_config("materials")
    assert m["code_system"] == "BAEL91"
    assert m["cracking_water_elements"] == "FTP"
    assert m["eta"] == 1.6
    assert m["gamma_b"] == {"durable": 1.5, "accidental": 1.15}
    assert m["gamma_s"] == {"durable": 1.15, "accidental": 1.0}


def test_ft28():
    s = bael91.ft28()  # 0.6 + 0.06 * 25 = 2.1
    assert s.value == pytest.approx(2.1, rel=REL)
    assert s.unit == "MPa" and s.id == "bael91.ft28" and s.section == "M5 §1"
    assert s.substituted == "ft28 = 0.600 + 0.0600 * 25.0"


def test_ft28_explicit_fc28():
    assert bael91.ft28(30.0).value == pytest.approx(2.4, rel=REL)  # 0.6 + 1.8


def test_eij_evj():
    # 25^(1/3) = 2.924 -> Eij = 32164 MPa, Evj = 10819 MPa
    assert bael91.eij().value == pytest.approx(32164.0, rel=REL)
    assert bael91.evj().value == pytest.approx(10819.0, rel=REL)


@pytest.mark.parametrize(
    "situation, expected",
    [("durable", 14.17), ("accidental", 18.48)],  # 0.85*25/1.5 ; 0.85*25/1.15
)
def test_fbu(situation, expected):
    s = bael91.fbu(situation=situation)
    assert s.value == pytest.approx(expected, rel=REL)
    assert s.id == f"bael91.fbu_{situation}"


def test_sigma_bc():
    assert bael91.sigma_bc().value == pytest.approx(15.0, rel=REL)  # 0.6 * 25


@pytest.mark.parametrize(
    "situation, expected",
    [("durable", 347.8), ("accidental", 400.0)],  # 400/1.15 ; 400/1.0
)
def test_fsu(situation, expected):
    assert bael91.fsu(situation=situation).value == pytest.approx(expected, rel=REL)


def test_sigma_s_fp():
    # sqrt(1.6*2.1)=1.833 ; 110*1.833=201.6 ; max(200, 201.6)=201.6 ; min(266.7, 201.6)
    s = bael91.sigma_s_fp()
    assert s.value == pytest.approx(201.6, rel=REL)
    assert s.inputs["ft28"] == pytest.approx(2.1)


def test_sigma_s_ftp():
    # 90*1.833 = 165.0 ; min(200, 165.0) = 165.0
    assert bael91.sigma_s_ftp().value == pytest.approx(165.0, rel=REL)


def test_sigma_s_fp_lower_bound_governs():
    # fe = 500, ft28 = 2.1: max(250, 201.6) = 250 ; min(333.3, 250) = 250
    assert bael91.sigma_s_fp(fe=500.0, ft28=2.1).value == pytest.approx(250.0, rel=REL)


def test_sigma_s_ftp_fe_bound_governs():
    # fe = 235 (round bars, still eta 1.6 here): min(117.5, 165.0) = 117.5
    assert bael91.sigma_s_ftp(fe=235.0).value == pytest.approx(117.5, rel=REL)


def test_sigma_s_dispatch_uses_config_default():
    assert bael91.sigma_s().id == "bael91.sigma_s_FTP"
    assert bael91.sigma_s(cracking="FP").id == "bael91.sigma_s_FP"
    with pytest.raises(ValueError):
        bael91.sigma_s(cracking="XX")  # type: ignore[arg-type]


def test_coefficients_come_from_config():
    m = copy.deepcopy(load_config("materials"))
    m["eta"] = 1.0  # round bars
    # FTP: 90 * sqrt(1.0 * 2.1) = 130.4 ; min(200, 130.4)
    assert bael91.sigma_s_ftp(mat=m).value == pytest.approx(90 * math.sqrt(2.1), rel=REL)
    m["bael91"]["concrete"]["fc28_mpa"] = 30.0
    assert bael91.sigma_bc(mat=m).value == pytest.approx(18.0, rel=REL)


def test_all_steps_are_traceable():
    for s in [
        bael91.ft28(),
        bael91.eij(),
        bael91.evj(),
        bael91.fbu(),
        bael91.sigma_bc(),
        bael91.fsu(),
        bael91.sigma_s_fp(),
        bael91.sigma_s_ftp(),
    ]:
        assert s.module == "bael91"
        assert s.reference.startswith("BAEL 91")
        assert s.substituted and s.substituted != s.formula
