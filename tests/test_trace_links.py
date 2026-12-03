"""trace_links: origin of the inputs of a step, found from full-precision values."""

from hydra_etudes.trace import CalcStep
from hydra_etudes.trace_links import input_links


def _step(sid: str, formula: str, value: float, **inputs: float) -> CalcStep:
    return CalcStep(id=sid, title=sid, formula=formula, inputs=inputs, value=value, unit="m",
                    reference="test")  # fmt: skip


def links(*steps, project=None, rules=()):
    return input_links(steps, project or {}, rules)


def test_long_value_needs_no_symbol():
    a = _step("M1.A.x", "x = y", 12.3456789012)
    b = _step("M2.B.z", "w = 2 * q", 24.7, q=12.3456789012)
    assert links(a, b)["M2.B.z"] == {"q": "M1.A.x"}


def test_short_value_needs_the_symbol():
    a = _step("M1.A.D", "D = d", 6.0)
    b = _step("M2.B.A", "A = D * n", 36.0, D=6.0, n=6.0)
    assert links(a, b)["M2.B.A"] == {"D": "M1.A.D"}


def test_zero_one_and_heights_are_not_linked_by_chance():
    a = _step("M1.A.V", "V = q", 1.0)
    b = _step("M2.B.V2", "V2 = V * k", 1.0, V=1.0)
    c = _step("M1.A.z", "z = h", 19.75)
    d = _step("M2.B.N", "N = z", 19.75, z=19.75)
    assert links(a, b, c, d) == {"M1.A.V": {}, "M2.B.V2": {}, "M1.A.z": {}, "M2.B.N": {}}


def test_unit_change_and_later_steps():
    later = _step("M2.B.y", "y = x", 5.0, fsu=347826.0869565217)
    source = _step("M5.MAT.fsu", "fsu = fe / gamma_s", 347.8260869565217)
    assert links(source, later)["M2.B.y"] == {"fsu": "M5.MAT.fsu"}
    assert links(later, source)["M2.B.y"] == {}  # a step never uses a later one


def test_load_case_is_respected():
    value = 8596.489321722407
    acc1 = _step("M3.COMB.ACC1.FULL.M", "M = a", value)
    acc2 = _step("M3.COMB.ACC2.FULL.M", "M = a", value)
    use = _step("M6.SOIL.ACC2.FULL.e", "e = M / N", 2.0, M=value)
    assert links(acc1, acc2, use)["M6.SOIL.ACC2.FULL.e"] == {"M": "M3.COMB.ACC2.FULL.M"}
    assert links(acc1, use)["M6.SOIL.ACC2.FULL.e"] == {}


def test_project_input_only_with_the_same_value():
    s = _step("M6.SOIL.check", "s <= q", 1.5, q=200.0)
    rules = [[r"M6\..*", "q", "soil"]]
    assert links(s, project={"soil": 200.0}, rules=rules)["M6.SOIL.check"] == {"q": "project:soil"}
    assert links(s, project={"soil": 150.0}, rules=rules)["M6.SOIL.check"] == {}
