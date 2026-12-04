"""Text (French or English) -> ProjectInput fields with regular expressions: no AI, no network.

Only what the text states is returned. A value that is not recognised is left out (the caller
uses the demo default and says so); two different values for one field, or a range, are left out
too and reported in `ambiguous`. Word lists, units and DEMO seismic values: config/ai.yaml.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from typing import Any, NamedTuple

from hydra_etudes.config import load_config

NUMBER = r"\d{1,3}(?: \d{3})+(?:[.,]\d+)?(?!\d)|\d+(?:[.,]\d+)*"
PER_HEAD = r"(?:hab\w*|pers\w*|capita|inhabitants?)"
DAY = r"(?:jours?|j|days?|d)"
# longest units first; `(?![\w/^])` after each: "m" is neither "m3" nor "m/s"
UNITS = {
    "lpcd": rf"(?:l|lit\w*)\s*(?:/|par|per)\s*(?:{DAY}\s*(?:/|et par|par|per|\.)\s*)?{PER_HEAD}"
    rf"(?:\s*(?:/|et par|par|per|\.)\s*{DAY})?|lpcd",
    "m3": r"m\s?\^?3|metres?[ -]cubes?|m cubes?|cubic met(?:er|re)s?",
    "litre": r"litres?|liters?|l",
    "person": r"habitants?|hab\.?|inhabitants?|personnes?|people|persons?|ames",
    "pressure": r"bars?|kpa|mpa|pa|t/m2|kn/m2|dan/m2|dan/cm2|kgf?/cm2|kgf?/m2",
    "g": r"%\s*(?:de\s+)?g|g",
    "m/s2": r"m/s2|m/s\^2",
    "m": r"metres?|meters?|ml|m",
}
QUANTITY = re.compile(
    rf"(?<![\w.,'])(?P<sign>-\s?)?(?:(?P<low>{NUMBER})\s*(?P<sep>a|ou|to|or|-|et|and)\s*)?"
    rf"(?P<value>{NUMBER})\s*(?:"
    + "|".join(f"(?P<u{i}>{u})" for i, u in enumerate(UNITS.values()))
    + r")(?![\w/^])"
)
PER = re.compile(r"\s*(?:/|par\b|per\b)")
CLAUSE = re.compile(r"[;\n()]|[,.:](?=\s|$)")
LINK = r"\s*(?:de|du|des|d'|pour|au|of|for|in)\s*(?:le |la |l'|les |the )?"
SEISMIC = r"(?:sism\w*|seism\w*|earthquakes?)"


class Reading(NamedTuple):
    values: dict[str, Any]
    ambiguous: list[str]  # fields with several values in the text: left out


class _Found:
    """Values met for each field; None = a range."""

    def __init__(self) -> None:
        self.by_field: dict[str, list[Any]] = {}

    def add(self, field: str, value: Any) -> None:
        values = self.by_field.setdefault(field, [])
        if value not in values:
            values.append(value)

    def reading(self) -> Reading:
        single = {k: v[0] for k, v in self.by_field.items() if len(v) == 1 and v[0] is not None}
        return Reading(single, [k for k in self.by_field if k not in single])


def _clean(text: str) -> str:
    """One form for exponents, spaces, quotes and dashes; case and accents are kept."""
    text = unicodedata.normalize("NFKC", text)
    return re.sub(r"[ \t]+", " ", text.translate(str.maketrans("’‘–—−", "''---")))


def _plain(text: str) -> str:
    """Lower case without accents."""
    decomposed = unicodedata.normalize("NFD", text.lower())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def _number(text: str, grouped: bool) -> float | None:
    """`grouped`: 1.200 or 1,200 means 1200 (people, m3), not 1.2. None = not a number."""
    text = text.replace(" ", "")
    if grouped and re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", text):
        text = re.sub(r"[.,]", "", text)
    text = text.replace(",", ".")
    return float(text) if text.count(".") <= 1 else None


def _nearest(words: Mapping[str, str], before: str, after: str) -> str | None:
    """Meaning of a number: the word it is linked to ("0.7 kPa de vent"), else the last word
    before it in the same clause ("vent de 0.7 kPa")."""
    for name, pattern in words.items():
        if re.match(rf"{LINK}(?:{pattern})\b", after):
            return name
    best: tuple[tuple[int, int], str | None] = ((-1, 0), None)  # (end, length): longest wins
    for name, pattern in words.items():
        for m in re.finditer(rf"\b(?:{pattern})\b", before):
            best = max(best, ((m.end(), len(m[0])), name), key=lambda x: x[0])
    return best[1]


def _length(before: str, after: str, words: Mapping[str, str], follows_volume: bool) -> str | None:
    """ProjectInput field of a number in metres."""
    at = r"(?:^|\s)(?:a|at|@|:|=)\s*(?:environ |about )?$"
    level = r"\b(?:cotes?|altitudes?|niveau|elevation|level|ngf|ngt)\b"
    if re.match(r"\s*(?:de haut(?:eur)?|high|tall|above ground|au[- ]dessus du (?:sol|terrain))\b",
                after):  # fmt: skip
        return "tower_height_m"
    kind = _nearest(words, before, after)
    if kind == "height":
        return "tower_height_m"
    if kind in ("ground", "user") and (re.search(level, before) or re.search(at, before)):
        return {"ground": "ground_level_m", "user": "critical_user_level_m"}[kind]
    if kind == "tower":  # "chateau d'eau de 25 m"
        return "tower_height_m"
    if (kind == "tank" or (kind is None and follows_volume)) and re.search(at, before):
        return "tower_height_m"  # "cuve a 25 m", "150 m3, a 25 m"
    return None


def _quantities(text: str, cfg: Mapping[str, Any], found: _Found) -> None:
    words, names = cfg["words"], list(UNITS)
    last_unit, last_end = "", 0
    for m in QUANTITY.finditer(text):
        unit = next(n for i, n in enumerate(names) if m[f"u{i}"])
        breaks = [c.end() for c in CLAUSE.finditer(text, 0, m.start()) if c[0] != ":"]
        before = text[breaks[-1] if breaks else 0 : m.start()]
        end = CLAUSE.search(text, m.end())
        after = text[m.end() : end.start() if end else len(text)]
        follows_volume = last_unit == "m3" and not text[last_end : m.start()].strip(" ,").replace(
            "a", "", 1
        )
        last_unit, last_end = unit, m.end()
        if PER.match(text, m.end()) or re.search(r"\bx ?$", before):
            continue  # a flow, a density, or several tanks
        grouped = unit in ("m3", "litre", "person")
        value = _number(m["value"], grouped)
        if m["low"]:
            if m["sep"] not in ("et", "and"):
                value = None
            elif re.search(r"\b(?:entre|between) ?$", before):
                value = None
        if m["sign"] and value is not None:
            value = -value
        written = m[f"u{names.index(unit)}"].replace(" ", "")

        def put(field: str, factor: float = 1.0, value: float | None = value) -> None:
            found.add(field, None if value is None else round(value * factor, 9))

        if unit == "lpcd":
            put("dotation_l_per_day")
        elif unit == "person":
            put("population")
        elif unit in ("m3", "litre"):
            kind = _nearest(words["volume"], before, after)
            if kind == "dotation" and unit == "litre":
                put("dotation_l_per_day")
            elif kind == "tank" or (kind is None and unit == "m3"):
                put("tank_volume_m3", 1.0 if unit == "m3" else cfg["units"]["litre_m3"])
        elif unit == "pressure":
            kind = _nearest(words["pressure"], before, after)
            field = {"soil": "soil_q_adm_kpa", "wind": "wind_q_kpa"}.get(kind or "")
            if field:
                put(field, cfg["units"]["kpa"][re.sub(r"s$|f(?=/)", "", written)])
        elif unit == "g":
            put("seismic_ag_g", 0.01 if written.startswith("%") else 1.0)
        elif unit == "m/s2":
            if re.search(rf"\bag\b|{SEISMIC}|acceleration", before + after):
                put("seismic_ag_g", 1 / cfg["units"]["g_m_s2"])
        else:
            field = _length(before, after, words["length"], follows_volume)
            if field:
                put(field)


def _without_unit(text: str, cfg: Mapping[str, Any], found: _Found) -> None:
    """"population : 1200", "ag = 0.15", "cote du terrain 52"."""
    link = r"\s*(?:de |d'|of |est de |is )?[:=]?\s*"
    unit = r"\s*(?:[%/a-z-]*\d|[%/]|m\b|l\b|k\b|mill|bar|kpa|mpa|g\b)"
    alone = rf"(-?)({NUMBER})(?![\w.,]*\d)(?!{unit})"
    for field, label, grouped in (
        ("population", r"\bpopulation", True),
        ("dotation_l_per_day", r"\bdotation", False),
        ("seismic_ag_g", r"\bag", False),
    ):
        for m in re.finditer(label + link + alone, text):
            value = _number(m[2], grouped)
            if value is not None:
                found.add(field, -value if m[1] else value)
    level = r"\b(?:cote|altitude|niveau|level|elevation)\b([^,;.\n\d]*?)"
    for m in re.finditer(level + alone, text):
        breaks = [c.end() for c in CLAUSE.finditer(text, 0, m.start()) if c[0] != ":"]
        start = breaks[-1] if breaks else 0
        kind = _nearest(cfg["words"]["length"], text[start : m.start(2)], "")
        field = {"ground": "ground_level_m", "user": "critical_user_level_m"}.get(kind or "")
        value = _number(m[3], False)
        if field and value is not None:
            found.add(field, -value if m[2] else value)


def seismic_level(text: str) -> tuple[str, float] | None:
    """Level written in words ("sismicité moyenne") and its DEMO ag in g. None when there is no
    such word, when two levels are given, or when the text also gives a number."""
    levels = _seismic_levels(text)
    return (levels[0]["label"], levels[0]["ag_g"]) if len(levels) == 1 else None


def _seismic_levels(text: str) -> list[dict[str, Any]]:
    text = _plain(_clean(text))
    cfg = load_config("ai")["rules"]
    found = _Found()
    _quantities(text, cfg, found)
    _without_unit(text, cfg, found)
    if "seismic_ag_g" in found.by_field:
        return []
    levels = cfg["seismic_levels"]
    no = r"\b(?:sans|non|hors(?: zone)?|aucun\w*(?: risque)?|no|not|without)"
    if re.search(rf"{no}[ -]{SEISMIC}", text):
        return [levels["none"]]
    names = {w: k for k, v in levels.items() for w in v["words"]}
    word = "|".join(sorted(map(re.escape, names), key=len, reverse=True))
    word = rf"(?<!vent )(?<!wind )\b(?:{word})\b(?! (?:vents?|winds?)\b)"
    several = rf"(?:{word})(?:\s*(?:a|ou|et|to|or|and|-|/)\s*(?:{word}))?"
    gap = r"(?: (?!vent|wind)[\w']+){0,2}?"
    m = re.search(rf"{SEISMIC}{gap}\s*:? ({several})", text) or re.search(
        rf"({several}){gap} {SEISMIC}", text
    )
    return [levels[k] for k in dict.fromkeys(names[w] for w in re.findall(word, m[1]))] if m else []


def _words(raw: str, text: str, found: _Found) -> None:
    for kind, pattern in load_config("ai")["rules"]["words"]["support"].items():
        if re.search(rf"(?<!sans )(?<!without )\b(?:{pattern})\b", text):
            found.add("support_type", kind)
    # capital letter: "sol à 2 bars" is not a soil of class A
    for m in re.finditer(
        r"(?i:\b(b[ée]ton|concrete)?(?: de| of)? ?\b(?:classe|class|cat[ée]gorie)"
        r"(?: de sol| du sol| of soil)?\s*[:=]?\s*)([A-Eb-e])(?![\w'/])", raw
    ):  # fmt: skip
        if not m[1]:
            found.add("soil_class", m[2].upper())
    soil = r"(?i:\b(?:sol|soil)(?: de type| type)?\s*[:=]?) ([A-E])(?![\w'/])(?! ?\d)"
    for m in re.finditer(soil, raw):
        found.add("soil_class", m[1])
    name = re.search(
        r"(?i:\b(?:nom du projet|nom|projet|project name|project)\s*[:=]\s*)"
        r"[«\"]?\s*([^,;.\n»\"]+)", raw
    ) or re.search(
        r"(?i:\b(?:village|commune|ville|douar|localit[ée]|town)(?: de| d'| of)? ?)"
        r"((?:[A-ZÀ-Þ][\w'-]+)(?: (?:[A-ZÀ-Þ][\w'-]+|el|de|du|des|la))*)", raw
    )  # fmt: skip
    if name and name[1].strip():
        found.add("project_name", name[1].strip()[:80])


def read(text: str) -> Reading:
    """Fields of ProjectInput stated in `text`, in SI units of ProjectInput."""
    raw = _clean(text)
    plain = _plain(raw)
    cfg, found = load_config("ai")["rules"], _Found()
    _quantities(plain, cfg, found)
    _without_unit(plain, cfg, found)
    for level in _seismic_levels(text):
        found.add("seismic_ag_g", level["ag_g"])
    _words(raw, plain, found)
    return found.reading()
