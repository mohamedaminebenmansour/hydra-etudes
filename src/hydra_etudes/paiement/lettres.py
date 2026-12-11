"""Amounts in words for the certificat de paiement: « cent soixante-dix mille huit cent
quatre-vingts dinars et cent quarante millimes ». Traditional French spelling (hyphens below 100,
« et un », « quatre-vingts » / « cents » plural only at the end, « mille » invariable)."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

_UNITS = [
    "zéro", "un", "deux", "trois", "quatre", "cinq", "six", "sept", "huit", "neuf", "dix",
    "onze", "douze", "treize", "quatorze", "quinze", "seize", "dix-sept", "dix-huit", "dix-neuf",
]  # fmt: skip
_TENS = {2: "vingt", 3: "trente", 4: "quarante", 5: "cinquante", 6: "soixante"}


def _below_100(n: int, final: bool) -> str:
    if n < 20:
        return _UNITS[n]
    t, u = divmod(n, 10)
    if t in (7, 9):  # soixante-dix…, quatre-vingt-dix…
        base = "soixante" if t == 7 else "quatre-vingt"
        rest = 10 + u
        if t == 7 and u == 1:
            return "soixante et onze"
        return f"{base}-{_UNITS[rest]}"
    if t == 8:
        return (
            "quatre-vingts"
            if u == 0 and final
            else ("quatre-vingt" if u == 0 else f"quatre-vingt-{_UNITS[u]}")
        )
    word = _TENS[t]
    if u == 0:
        return word
    if u == 1:
        return f"{word} et un"
    return f"{word}-{_UNITS[u]}"


def _below_1000(n: int, final: bool) -> str:
    h, r = divmod(n, 100)
    parts = []
    if h:
        if h == 1:
            parts.append("cent")
        else:
            parts.append(f"{_UNITS[h]} cent" + ("s" if r == 0 and final else ""))
    if r:
        parts.append(_below_100(r, final))
    return " ".join(parts)


def en_lettres(n: int) -> str:
    """Whole number in French words (0 <= n < 10**12)."""
    if n < 0 or n >= 10**12:
        raise ValueError(f"montant hors limites : {n}")
    if n == 0:
        return "zéro"
    milliards, r = divmod(n, 10**9)
    millions, r = divmod(r, 10**6)
    milliers, unites = divmod(r, 1000)
    parts = []
    if milliards:
        parts.append(f"{_below_1000(milliards, True)} milliard" + ("s" if milliards > 1 else ""))
    if millions:
        parts.append(f"{_below_1000(millions, True)} million" + ("s" if millions > 1 else ""))
    if milliers:
        parts.append("mille" if milliers == 1 else f"{_below_1000(milliers, False)} mille")
    if unites:
        parts.append(_below_1000(unites, True))
    return " ".join(parts)


def montant_en_lettres(amount: float) -> str:
    """Amount in dinars and millimes, e.g. 170880.14 -> « … dinars et cent quarante millimes »."""
    m = int((Decimal(str(amount)) * 1000).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    if m < 0:
        return "moins " + montant_en_lettres(-m / 1000)
    dinars, millimes = divmod(m, 1000)
    d = f"{en_lettres(dinars)} dinar" + ("s" if dinars > 1 else "")
    if not millimes:
        return d
    mm = f"{en_lettres(millimes)} millime" + ("s" if millimes > 1 else "")
    return f"{d} et {mm}"
