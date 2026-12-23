"""Neutralize spreadsheet formula injection in CSV cells."""
from __future__ import annotations

import re
from typing import Any, Iterable, List

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
_NUMERIC_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$")


def csv_safe_cell(value: Any) -> Any:
    """Prefix formula-like text with a quote; leave numbers and safe strings alone."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value
    text = str(value)
    if not text:
        return text
    if _NUMERIC_RE.fullmatch(text):
        return text
    if text[0] in _FORMULA_PREFIXES:
        return "'" + text
    return text


def csv_safe_row(row: Iterable[Any]) -> List[Any]:
    return [csv_safe_cell(cell) for cell in row]
