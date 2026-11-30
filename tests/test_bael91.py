"""BAEL 91 materials (spec_M5 §1). Expected values = tests/reference ref_01 (tol 0.5 %)."""

import copy
import math

import pytest

from hydra_etudes.codes import bael91
from hydra_etudes.config import load_config

TOL = 0.005  # ref_01 tolerance
MAT = load_config("materials")  # the bael91 functions do no I/O: config is passed in

# ref_01 case A: fc28=25, FeE400 ; case B: fc28=30, FeE500 (eta=1.6, gb 1.5/1.15, gs 1.15/1.0)
REF_A = {
    "ft28_mpa": 2.10,
    "Eij_mpa": 32164,
    "Evj_mpa": 10819,
    "fbu_mpa": 14.17,
    "fbu_acc_mpa": 18.48,
    "sigma_bc_mpa": 15.0,
    "fsu_mpa": 347.8,
    "fsu_acc_mpa": 400.0,
    "sigma_s_FP_mpa": 201.6,
    "sigma_s_FTP_mpa": 164.97,
}
REF_B = {
    "ft28_mpa": 2.40,
    "Eij_mpa": 34180,
    "Evj_mpa": 11497,
    "fbu_mpa": 17.00,
    "fbu_acc_mpa": 22.17,
    "sigma_bc_mpa": 18.0,
    "fsu_mpa": 434.8,
    "sigma_s_FP_mpa": 215.6,  # 110*sqrt(1.6*2.4) = 215.6 < 2/3*500 (no 0.5 fe floor)
    "sigma_s_FTP_mpa": 176.4,
}


def test_config_keys():
    m = load_config("materials")
    assert m["code_system"] == "BAEL91"
    assert m["cracking_water_elements"] == "FTP"
    assert m["eta"] == 1.6
    assert m["gamma_b"] == {"durable": 1.5, "accidental": 1.15}
    assert m["gamma_s"] == {"durable": 1.15, "accidental": 1.0}


@pytest.mark.parametrize("fc28, fe, ref", [(25.0, 400.0, REF_A), (30.0, 500.0, REF_B)])
def test_materials_match_ref_01(fc28, fe, ref):
    result, steps = bael91.materials(fc28, fe, mat=MAT)
    values = result.model_dump()
    for key, expected in ref.items():
        assert values[key] == pytest.approx(expected, rel=TOL), key
    assert [s.id for s in steps] == [
        "M5.MAT.ft28",
        "M5.MAT.Eij",
        "M5.MAT.Evj",
        "M5.MAT.fbu",
        "M5.MAT.fbu_acc",
        "M5.MAT.sigma_bc",
        "M5.MAT.fsu",
        "M5.MAT.fsu_acc",
        "M5.MAT.sigma_s_FP",
        "M5.MAT.sigma_s_FTP",
    ]
    # water-retaining elements use FTP (config cracking_water_elements)
    assert result.cracking_water_elements == "FTP"
    assert result.sigma_s_water_mpa == pytest.approx(ref["sigma_s_FTP_mpa"], rel=TOL)


def test_ft28_step_fields():
    s = bael91.ft28(mat=MAT)  # 0.6 + 0.06 * 25 = 2.1
    assert s.value == pytest.approx(2.1, rel=TOL)
    assert s.id == "M5.MAT.ft28" and s.module == "M5"
    assert s.unit == "MPa" and s.section == "4"
    assert s.substituted == "ft28 = 0.600 + 0.0600 × 25.0"
    assert bael91.ft28(mat=MAT, section="4.2").section == "4.2"


@pytest.mark.parametrize(
    "func, situation, expected, sid",
    [
        (bael91.fbu, "durable", 14.17, "M5.MAT.fbu"),  # 0.85*25/1.5
        (bael91.fbu, "accidental", 18.48, "M5.MAT.fbu_acc"),  # 0.85*25/1.15
        (bael91.fsu, "durable", 347.8, "M5.MAT.fsu"),  # 400/1.15
        (bael91.fsu, "accidental", 400.0, "M5.MAT.fsu_acc"),  # 400/1.0
    ],
)
def test_situations(func, situation, expected, sid):
    s = func(situation=situation, mat=MAT)
    assert s.value == pytest.approx(expected, rel=TOL)
    assert s.id == sid


def test_sigma_s_fp_fe_bound_governs():
    # fe=235, ft28=2.1: min(2/3*235=156.7, 201.6) = 156.7
    assert bael91.sigma_s_fp(fe=235.0, ft28=2.1, mat=MAT).value == pytest.approx(156.7, rel=TOL)


def test_sigma_s_ftp_fe_bound_governs():
    # fe=235: min(0.5*235=117.5, 165.0) = 117.5
    assert bael91.sigma_s_ftp(fe=235.0, mat=MAT).value == pytest.approx(117.5, rel=TOL)


def test_sigma_s_dispatch_uses_config_default():
    assert bael91.sigma_s(mat=MAT).id == "M5.MAT.sigma_s_FTP"
    assert bael91.sigma_s(cracking="FP", mat=MAT).id == "M5.MAT.sigma_s_FP"
    with pytest.raises(ValueError):
        bael91.sigma_s(cracking="XX", mat=MAT)  # type: ignore[arg-type]


def test_coefficients_come_from_config():
    m = copy.deepcopy(load_config("materials"))
    m["eta"] = 1.0  # round bars
    # FTP: 90 * sqrt(1.0 * 2.1) = 130.4 ; min(200, 130.4)
    assert bael91.sigma_s_ftp(mat=m).value == pytest.approx(90 * math.sqrt(2.1), rel=TOL)
    m["bael91"]["concrete"]["fc28_mpa"] = 30.0
    assert bael91.sigma_bc(mat=m).value == pytest.approx(18.0, rel=TOL)
    m["cracking_water_elements"] = "FP"
    assert bael91.materials(mat=m)[0].sigma_s_water_mpa == pytest.approx(
        min(2 / 3 * 400, 110 * math.sqrt(1.0 * 2.4)), rel=TOL
    )


def test_all_steps_are_traceable():
    _, steps = bael91.materials(mat=MAT)
    for s in steps:
        assert s.module == "M5"
        assert s.reference.startswith("BAEL 91")
        assert s.substituted and s.substituted != s.formula


def test_functions_are_pure_mat_is_required():
    # no hidden load_config: calling without the materials mapping is an error
    with pytest.raises(TypeError):
        bael91.ft28()  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        bael91.materials()  # type: ignore[call-arg]
