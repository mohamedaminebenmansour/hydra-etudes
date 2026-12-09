"""M10 profile loader and geometry on a small synthetic profile (hand values)."""

import pytest

from hydra_etudes.m10_reseau import profile
from hydra_etudes.m10_reseau.profile import ProfileError

HEADER = "point,pk_m,tn_m_ngt,projet_m_ngt,profondeur_m,source_note\n"
# point 4 is absent from the numbering; point 5: 98.00 - 96.70 - 1.25 = 0.05 m
ROWS = """1,10.00,100.00,99.00,1.00,
2,60.00,102.50,101.40,1.10,début de pente
3,110.00,101.00,100.10,0.90,
5,210.00,98.00,96.70,1.25,"noté, vérifié"
"""


def test_geometry_hand_values():
    p = profile.parse_profile(HEADER + ROWS)
    assert p.level_reference == "axis"
    assert p.points[1].note == "début de pente" and p.points[3].note == "noté, vérifié"
    geo, steps = profile.run(p)
    assert geo.n_points == 4 and geo.missing_points == [4]
    assert geo.total_length_m == pytest.approx(200.0)  # 210 - 10
    assert (geo.z_tn_min_m, geo.z_tn_max_m) == (98.00, 102.50)
    assert (geo.z_projet_min_m, geo.z_projet_max_m) == (96.70, 101.40)
    assert (geo.depth_min_m, geo.depth_max_m) == (0.90, 1.25)
    assert geo.depth_consistency_max_m == pytest.approx(0.05)
    assert geo.depth_consistency_ok and geo.inconsistent_points == []
    d = {s.id: s for s in steps}
    assert len(d) == len(steps) == 10
    assert d["M10.PROF.L"].substituted == "L = 210 - 10.0"
    assert d["M10.PROF.z_TN_max"].note == "102.50 m au point 2 (PK 60.00 m)"
    assert d["M10.PROF.n_points"].note == "Numéros absents du levé : 4"
    assert d["M10.PROF.check_ecart"].ok is True


@pytest.mark.parametrize(("depth", "ok"), [("1.24", True), ("1.23", False)])
def test_depth_consistency_limit(depth, ok):
    # 98.00 - 96.70 = 1.30 ; gap 0.06 (limit, accepted) then 0.07
    geo, steps = profile.run(profile.parse_profile(HEADER + ROWS.replace("1.25", depth)))
    assert geo.depth_consistency_ok is ok
    assert geo.inconsistent_points == ([] if ok else [5])
    check = next(s for s in steps if s.check)
    assert check.ok is ok and ("Points à vérifier : 5" in check.note) is not ok


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("point,pk_m\n1,2\n", "colonnes absentes : tn_m_ngt, projet_m_ngt, profondeur_m"),
        ("", "colonnes absentes"),
        (HEADER + "1,0.00,100.00,99.00,1.00,\n", "au moins deux points"),
        (HEADER + ROWS + "6,210.00,98,97,1,\n", "ligne 6 : le PK 210.00 n'est pas supérieur"),
        (HEADER + ROWS + "5,250.00,98,97,1,\n", "ligne 6 : le numéro de point 5 ne suit pas 5"),
        (HEADER + ROWS + "6,250.00,abc,97,1,\n", "ligne 6 : tn_m_ngt non numérique"),
        (HEADER + ROWS + "6,250.00,nan,97,1,\n", "ligne 6 : tn_m_ngt non numérique"),
        (HEADER + ROWS + "6,250.00,98\n", "ligne 6 : projet_m_ngt non numérique"),
        (HEADER + ROWS + "x,250.00,98,97,1,\n", "ligne 6 : numéro de point non valide"),
        (HEADER + ROWS + "6,250,00,98,00,97,00,1\n", "trop de colonnes"),
    ],
)
def test_invalid_files(text, message):
    with pytest.raises(ProfileError, match=message):
        profile.parse_profile(text)


def test_every_error_is_listed():
    with pytest.raises(ProfileError) as e:
        profile.parse_profile(HEADER + "1,a,1,1,1,\n2,0,1,b,1,\n")
    assert len(e.value.errors) == 2


def test_load_file_and_adapter(tmp_path):
    from hydra_etudes import validation_registry as vr

    path = tmp_path / "p.csv"
    path.write_text(HEADER + ROWS, encoding="utf-8-sig", newline="\r\n")  # as saved by Excel
    assert len(profile.load_profile(path).points) == 4
    assert vr.m10_profile_adapter({"data_file": str(path)})["total_length_m"] == 200.0
    path.write_text(HEADER + ROWS, encoding="cp1252")
    with pytest.raises(ProfileError, match="UTF-8"):
        profile.load_profile(path)


def _depths(depth):
    rows = "".join(f"{i},{30 * i},{100 + depth:.2f},100.00,{depth:.2f},\n" for i in range(1, 11))
    return profile.parse_profile(HEADER + rows, {"level_reference": "axis"})


RULE = {"level_reference": "axis", "invert_detection": {"cover_m": 1.0, "tolerance_m": 0.02,
                                                         "share_min": 0.5}}  # fmt: skip


def test_level_reference_deduced_from_cover_plus_de():
    # 1.16 = 1.00 + DE 0.16 at every point: bottom of the pipe
    prof, steps = profile.deduce_level_reference(_depths(1.16), 0.16, RULE)
    assert prof.level_reference == "invert" and prof.level_note.startswith("fil d'eau bas (déduit")
    assert steps[0].value == 1.0
    # 1.30 nowhere: the config value, said as an assumption
    prof, steps = profile.deduce_level_reference(_depths(1.30), 0.16, RULE)
    assert prof.level_reference == "axis" and "hypothèse par défaut" in prof.level_note
    assert steps[0].value == 0.0
