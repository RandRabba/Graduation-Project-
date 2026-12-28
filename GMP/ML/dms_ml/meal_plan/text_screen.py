"""Text screen for meal-plan text. GMP text never contains medication / dosage language, and engine-written text
never claims safety, health effects or preferences. Food names come from the source databases and are screened for
medication language only (their own words are kept verbatim).

The same word list as dms_ml.recommend.recommendation (that module imports pandas through the dish catalog, so it is
not imported here), extended with Arabic medication / dose terms.
"""
from __future__ import annotations

import re

MEDICATION_TEXT = re.compile(
    r"\b(insulin|medication|medicine|metformin|dose|dosage|dosing|units? of|mg of|tablets?|pills?|injections?)\b"
    r"|(\u0627\u0646\u0633\u0648\u0644\u064a\u0646|\u0625\u0646\u0633\u0648\u0644\u064a\u0646|\u062c\u0631\u0639\u0629"
    r"|\u062f\u0648\u0627\u0621|\u0623\u062f\u0648\u064a\u0629|\u062d\u0642\u0646\u0629)",   # not "hubub": also means grains
    re.IGNORECASE)
CLAIM_TEXT = re.compile(
    r"\b(liked?|likes|dislike[sd]?|love[sd]?|favou?rites?|enjoy(s|ed)?|safe|safely|healthy|healthier|"
    r"cures?|treats?|prevents?|guaranteed?|allergen[- ]?free|free (of|from) allergens?|hypoallergenic)\b",
    re.IGNORECASE)


def medication_problem(text: str | None) -> bool:
    return bool(text) and MEDICATION_TEXT.search(text) is not None


def engine_text_problem(text: str | None) -> bool:
    return bool(text) and (MEDICATION_TEXT.search(text) is not None or CLAIM_TEXT.search(text) is not None)
