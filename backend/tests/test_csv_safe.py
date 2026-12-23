from csv_safe import csv_safe_cell, csv_safe_row


def test_formula_prefixes_are_quoted():
    assert csv_safe_cell("=1+1") == "'=1+1"
    assert csv_safe_cell("+1+1") == "'+1+1"
    assert csv_safe_cell("-1+1") == "'-1+1"
    assert csv_safe_cell("@SUM(A1)") == "'@SUM(A1)"
    assert csv_safe_row(["=1+1", "-3", "ok"]) == ["'=1+1", "-3", "ok"]
