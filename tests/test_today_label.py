"""A live-feed price dated yesterday must not be called "today" (pre-demo review 2026-12-04)."""
import farmer_answers as fa


class _R:
    def __init__(self, lang):
        self.lang = lang

    def n(self, x):
        return x


ROW = {"source": "live", "price_rs_qtl": 695.0, "market": "Rayya APMC", "date": "2026-12-01"}


def test_live_row_from_today_says_today():
    line = fa._price_line(_R("en"), "Potato", "Amritsar", {**ROW, "days_old": 0})
    assert "today" in line and "last reported" not in line


def test_live_row_from_yesterday_says_last_reported():
    for lang, word in (("en", "today ("), ("hi", "आज ("), ("pa", "ਅੱਜ (")):
        line = fa._price_line(_R(lang), "Potato", "Amritsar", {**ROW, "days_old": 1})
        assert word not in line and "₹695" in line
