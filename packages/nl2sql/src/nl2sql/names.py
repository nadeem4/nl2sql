"""Table and column names as words."""
from __future__ import annotations

import re

_WORDS = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")


def words(name: str) -> str:
    """``BillingCountry`` and ``billing_country`` as ``billing country``."""
    return " ".join(w.lower() for w in _WORDS.findall(name))
