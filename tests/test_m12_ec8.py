"""R6: EC8-4 A.3.2 periods of a circular tank on the ground (hand values, Malhotra table)."""

import math

import pytest

from hydra_etudes.config import load_config
from hydra_etudes.m12_reservoir import ec8_tank

REL = 0.01
CFG = load_config("ground_tank")
TABLE = CFG["ec8_4_periods"]["table"]


def test_coefficients_on_a_row_and_between_rows():
    c = ec8_tank.coefficients(1.0, TABLE)
    assert c["Ci"] == pytest.approx(6.36) and c["Cc"] == pytest.approx(1.52)
    assert c["mi_ml"] == pytest.approx(0.548)
    c = ec8_tank.coefficients(0.6, TABLE)  # halfway 0.5 / 0.7
    assert c["Ci"] == pytest.approx((7.74 + 6.97) / 2)
    assert c["Cc"] == pytest.approx((1.74 + 1.60) / 2)


def test_outside_the_table_is_refused():
    with pytest.raises(ValueError, match="hors du tableau"):
        ec8_tank.coefficients(0.2, TABLE)
    with pytest.raises(ValueError, match="hors du tableau"):
        ec8_tank.coefficients(3.5, TABLE)


def test_periods_and_stiffness_by_hand():
    # H = R = 5 m, s = 0.25 m, E = 32164 MPa, rho = 1000 kg/m3
    per, steps = ec8_tank.run(5.0, 5.0, 0.25, 32164.0, 1000.0, CFG)
    t_imp = 6.36 * 5.0 * math.sqrt(1000 * 5.0 / (32164e6 * 0.25))  # 0.02508 s
    assert per.T_imp_s == pytest.approx(t_imp, rel=REL)
    assert per.T_imp_s == pytest.approx(0.02508, rel=REL)
    assert per.T_con_s == pytest.approx(1.52 * math.sqrt(5.0), rel=REL)  # 3.399 s
    m_i_t = 0.548 * 1.0 * math.pi * 25 * 5  # 215.2 t
    assert per.m_i_t == pytest.approx(m_i_t, rel=REL)
    assert per.K_eq_kn_m == pytest.approx(4 * math.pi**2 * m_i_t / t_imp**2, rel=REL)
    ids = {s.id for s in steps}
    assert {"M12.EC8.T_imp", "M12.EC8.T_con", "M12.EC8.K_eq"} <= ids
