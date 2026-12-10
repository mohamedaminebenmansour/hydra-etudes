"""M14 P3: OCR logic that needs neither pypdfium2 nor Tesseract (text cleaning, rows, equipment words)."""

import numpy as np
import pytest

from hydra_etudes.config import load_config
from hydra_etudes.m14_profil.readers import ocr

CFG = load_config("profile_import")["ocr"]
DXF = load_config("profile_import")["dxf"]


@pytest.mark.parametrize(("text", "field", "raw", "sure"), [
    ("570.15", "projet", "570.15", True), ("570,15", "projet", "570.15", True),
    ("570.1", "projet", "570.1?", False), ("570.", "projet", "570.??", False),
    ("P18", "number", "P18", True), ("", "tn", None, True), ("57.0.15", "tn", "57.0.15", False)])
def test_clean_text(text, field, raw, sure):
    got, conf = ocr.clean_text(text, field, CFG)
    assert got == raw
    assert (conf >= CFG["confidence_format_ok"]) is sure


def test_rows_by_fuzzy_label_and_elimination():
    texts = ["Numéro de profils", "Altitudes TN", "Altitudes Proiet", "Ecarts Projet - TN", "Abscisses", "???"]
    rows, flags = ocr.identify_rows(texts, CFG, DXF)
    assert rows == {0: "number", 1: "tn", 2: "projet", 3: "depth", 4: "pk", 5: "partial"}
    assert len(flags) == 1  # the last row came by elimination
    rows, _ = ocr.identify_rows(["ALTITUDES TN", "AL TITUDES PR0JET"], CFG, DXF)
    assert rows == {0: "tn", 1: "projet"}


def test_equipment_words_tolerate_ocr_noise():
    assert ocr.equipment_name("ouvrage de ventouse (projeté)", DXF, CFG) == "Ventouse"
    assert ocr.equipment_name("Ventouae", DXF, CFG) == "Ventouse"
    assert ocr.equipment_name("coude 1/4", DXF, CFG) == "Coude"
    assert ocr.equipment_name("xyz 123", DXF, CFG) is None


def test_prepare_cell_erases_rules_rotates_and_drops_neighbour_strokes():
    g = np.full((60, 40), 255, np.uint8)
    g[:, 5] = 0  # a tick through the whole cell
    g[20:23, 10:30] = 0  # a vertical text seen sideways: 20 px along x, 3 px thick ... placed as a bar
    g[0:4, 15:25] = 0  # stroke of the neighbour touching the top end of the crop
    img = ocr.prepare_cell(g, CFG)
    assert img is not None
    ys, xs = np.nonzero(img < 128)
    # tick and neighbour gone: the remaining ink is the bar, rotated (20 px wide -> 20 px tall)
    assert (ys.max() - ys.min() + 1, xs.max() - xs.min() + 1) == (20, 3)
    assert ocr.prepare_cell(np.full((10, 10), 255, np.uint8), CFG) is None


def test_missing_engine_message_is_french(monkeypatch):
    monkeypatch.setattr(ocr, "find_tesseract", lambda cfg=None: None)
    try:
        ocr.tesseract_engine()
    except ocr.ReadError as exc:
        assert "Tesseract" in exc.args[0] or "pytesseract" in exc.args[0]
    else:
        pytest.fail("ReadError attendue")
