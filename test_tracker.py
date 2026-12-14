"""Tests for the multi-currency budget tracker.

Run them from the project folder with:

    python3 -m pytest test_tracker.py

None of these tests use the internet. The web functions are tested with a
small sample HTML page and a fake API response instead.
"""

from datetime import date

import pytest
import requests

import database as db
import main
import reports
import web_data
from models import (Budget, Expense, Income, Transaction, TransactionError,
                    categorize, make_transaction, parse_amount,
                    parse_currency, parse_date, parse_month)


# ---------- models.py: checking input ----------

def test_parse_date_accepts_valid_date():
    assert parse_date("2026-11-05") == date(2026, 11, 5)


@pytest.mark.parametrize("bad", ["11/05/2026", "2026-13-01", "2026-02-30",
                                 "tomorrow", ""])
def test_parse_date_rejects_bad_dates(bad):
    with pytest.raises(TransactionError):
        parse_date(bad)


def test_parse_month():
    assert parse_month("2026-11") == "2026-11"
    with pytest.raises(TransactionError):
        parse_month("Nov 2026")


@pytest.mark.parametrize("text, expected", [("12.5", 12.5), ("$1,200", 1200.0),
                                            ("30", 30.0), (19.999, 20.0)])
def test_parse_amount_accepts_numbers(text, expected):
    assert parse_amount(text) == expected


@pytest.mark.parametrize("bad", ["twelve", "-5", "0", "12.345", "1,20", ""])
def test_parse_amount_rejects_bad_amounts(bad):
    with pytest.raises(TransactionError):
        parse_amount(bad)


def test_parse_currency():
    assert parse_currency("eur") == "EUR"
    with pytest.raises(TransactionError):
        parse_currency("USDD")
    with pytest.raises(TransactionError):
        parse_currency("XYZ", valid_codes={"USD", "EUR"})


@pytest.mark.parametrize("description, category", [
    ("Uber to the airport", "Transport"),
    ("Uber Eats dinner", "Food"),
    ("Paycheck from campus job", "Income"),
    ("Comcast internet bill", "Housing"),
    ("Something random", "Other"),
])
def test_categorize(description, category):
    assert categorize(description) == category


# ---------- models.py: classes ----------

def test_transaction_in_usd_is_already_converted():
    t = Expense("2026-11-01", "Chipotle", "12.85")
    assert t.usd_amount == 12.85
    assert t.category == "Food"
    assert t.month == "2026-11"


def test_foreign_transaction_waits_for_conversion():
    t = Expense("2026-11-27", "Cafe in Paris", "35", "EUR")
    assert t.usd_amount is None
    assert not t.is_converted
    assert "not converted yet" in t.amount_text()


def test_inheritance_and_signed_amounts():
    expense = Expense("2026-11-01", "Target", "20")
    income = Income("2026-11-02", "Paycheck", "500")
    assert isinstance(expense, Transaction)
    assert isinstance(income, Transaction)
    assert expense.signed_usd() == -20
    assert income.signed_usd() == 500
    assert income.category == "Income"


def test_transactions_sort_by_date():
    later = Expense("2026-11-20", "Lyft", "10")
    earlier = Expense("2026-11-02", "Metro", "5")
    assert sorted([later, earlier]) == [earlier, later]


def test_blank_description_is_rejected():
    with pytest.raises(TransactionError):
        Expense("2026-11-01", "   ", "10")


def test_make_transaction():
    assert isinstance(make_transaction("e", "2026-11-01", "Gas", "30"),
                      Expense)
    assert isinstance(make_transaction("income", "2026-11-01", "Pay", "30"),
                      Income)
    with pytest.raises(TransactionError):
        make_transaction("x", "2026-11-01", "Gas", "30")


def test_budget_search_month_and_limits():
    budget = Budget([Expense("2026-10-05", "Metro card", "20"),
                     Expense("2026-11-06", "Lyft home", "14.60"),
                     Income("2026-11-02", "Paycheck", "640")])
    assert len(budget) == 3
    assert [t.description for t in budget.search("lyft")] == ["Lyft home"]
    assert budget.months() == ["2026-10", "2026-11"]
    assert len(budget.for_month("2026-11")) == 2
    budget.set_limit("food", "200")
    assert budget.limits == {"Food": 200.0}
    with pytest.raises(TypeError):
        budget.add("not a transaction")


# ---------- database.py ----------

@pytest.fixture
def conn():
    connection = db.connect(":memory:")
    yield connection
    connection.close()


def test_save_load_and_delete(conn):
    expense = Expense("2026-11-04", "Trader Joe's groceries", "52.17")
    new_id = db.save_transaction(conn, expense)
    loaded = db.load_transactions(conn)
    assert len(loaded) == 1
    assert loaded[0].id == new_id
    assert isinstance(loaded[0], Expense)
    assert loaded[0].category == "Food"
    assert db.delete_transaction(conn, new_id)
    assert not db.delete_transaction(conn, new_id)
    assert db.load_transactions(conn) == []


def test_search_with_sql(conn):
    db.save_transaction(conn, Expense("2026-11-06", "Lyft home", "14.60"))
    db.save_transaction(conn, Expense("2026-11-08", "Chipotle", "12.85"))
    results = db.search_transactions(conn, "transport")
    assert [t.description for t in results] == ["Lyft home"]


def test_limits_and_rates(conn):
    db.save_limit(conn, "Food", 150)
    db.save_limit(conn, "Food", 175)
    assert db.load_limits(conn) == {"Food": 175}
    db.save_rate(conn, "EUR", "2026-11-01", 1.10)
    db.save_rate(conn, "EUR", "2026-11-20", 1.12)
    assert db.get_saved_rate(conn, "EUR", "2026-11-01") == 1.10
    assert db.get_saved_rate(conn, "EUR", "2026-12-01") is None
    assert db.get_latest_saved_rate(conn, "EUR") == ("2026-11-20", 1.12)


def test_duplicate_check(conn):
    expense = Expense("2026-11-04", "Target", "20")
    assert not db.transaction_exists(conn, expense)
    db.save_transaction(conn, expense)
    assert db.transaction_exists(conn, Expense("2026-11-04", "Target", "20"))


def test_read_csv_skips_bad_rows(tmp_path):
    path = tmp_path / "test.csv"
    path.write_text("date,description,amount,currency\n"
                    "2026-11-01,Chipotle,12.85,USD\n"
                    "2026-11-02,Paycheck,640,USD\n"
                    "2026-13-02,Chipotle,11.50,USD\n"
                    "2026-11-03,Bowling,twelve,USD\n")
    transactions, problems = db.read_transactions_csv(str(path))
    assert len(transactions) == 2
    assert isinstance(transactions[1], Income)
    assert len(problems) == 2
    assert problems[0].startswith("Line 4")


def test_read_csv_missing_file_and_columns(tmp_path):
    with pytest.raises(FileNotFoundError):
        db.read_transactions_csv(str(tmp_path / "nope.csv"))
    path = tmp_path / "bad.csv"
    path.write_text("date,amount\n2026-11-01,5\n")
    with pytest.raises(TransactionError):
        db.read_transactions_csv(str(path))


# ---------- web_data.py ----------

SAMPLE_HTML = """
<html><body>
<table><tr><th>Something else</th></tr><tr><td>ignore me</td></tr></table>
<table class="wikitable">
  <tr><th>Code</th><th>Num</th><th>D</th><th>Currency</th></tr>
  <tr><td>EUR</td><td>978</td><td>2</td><td>Euro</td></tr>
  <tr><td>MXN</td><td>484</td><td>2</td><td>Mexican peso[7]</td></tr>
  <tr><td>JPY</td><td>392</td><td>0</td><td>Japanese yen</td></tr>
  <tr><td>bad</td><td>000</td><td>2</td><td>Not a code</td></tr>
</table>
</body></html>
"""


def test_parse_currency_table():
    names = web_data.parse_currency_table(SAMPLE_HTML)
    assert names == {"EUR": "Euro", "MXN": "Mexican peso",
                     "JPY": "Japanese yen"}


def test_parse_currency_table_without_table():
    assert web_data.parse_currency_table("<p>no table here</p>") == {}


class FakeResponse:
    """Stands in for a requests response in the tests."""

    def __init__(self, data, status_code=200):
        self.data = data
        self.status_code = status_code

    def json(self):
        return self.data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.exceptions.HTTPError(f"{self.status_code} error")


def test_get_usd_rate(monkeypatch):
    def fake_get(url, params=None, headers=None, timeout=None):
        assert url.endswith("/EUR/USD")
        return FakeResponse({"date": "2026-11-27", "base": "EUR",
                             "quote": "USD", "rate": 1.16})
    monkeypatch.setattr(web_data.requests, "get", fake_get)
    assert web_data.get_usd_rate("EUR", "2026-11-27") == (1.16, "2026-11-27")
    assert web_data.get_usd_rate("USD") == (1.0, None)


def test_get_usd_rate_when_offline(monkeypatch):
    def fake_get(url, params=None, headers=None, timeout=None):
        raise requests.exceptions.ConnectionError("no internet")
    monkeypatch.setattr(web_data.requests, "get", fake_get)
    with pytest.raises(web_data.WebDataError):
        web_data.get_usd_rate("EUR")


def test_convert_uses_saved_rate_when_offline(conn, monkeypatch):
    def fake_get(url, params=None, headers=None, timeout=None):
        raise requests.exceptions.ConnectionError("no internet")
    monkeypatch.setattr(web_data.requests, "get", fake_get)
    db.save_rate(conn, "EUR", "2026-11-01", 1.10)
    expense = Expense("2026-11-27", "Cafe in Paris", "35", "EUR")
    assert main.convert_to_usd(conn, expense)
    assert expense.usd_amount == 38.5


# ---------- reports.py ----------

@pytest.fixture
def sample_df():
    transactions = [
        Expense("2026-11-01", "Rent payment", "950"),
        Expense("2026-11-04", "Trader Joe's groceries", "50"),
        Expense("2026-11-08", "Chipotle", "25"),
        Expense("2026-11-06", "Lyft home", "25"),
        Expense("2026-11-27", "Cafe in Paris", "35", "EUR"),
        Income("2026-11-02", "Paycheck", "640"),
        Expense("2026-10-05", "Metro card", "20"),
    ]
    return reports.to_dataframe(transactions)


def test_category_summary(sample_df):
    summary = reports.category_summary(sample_df, "2026-11")
    assert summary.loc["Food", "spent"] == 75
    assert summary.loc["Housing", "spent"] == 950
    assert round(summary["percent"].sum()) == 100
    assert "Income" not in summary.index


def test_over_limit(sample_df):
    summary = reports.category_summary(sample_df, "2026-11")
    warnings = reports.over_limit(summary, {"Food": 60, "Transport": 100})
    assert warnings == [("Food", 75.0, 60)]


def test_build_report(sample_df):
    text = reports.build_report(sample_df, "2026-11", {"Food": 60})
    assert "Spending report for 2026-11" in text
    assert "WARNING: Food" in text
    assert "1 transaction(s) aren't in these totals" in text
    assert reports.build_report(sample_df, "2025-01", {}) == \
        "There are no transactions for 2025-01."


def test_save_chart_and_csv(sample_df, tmp_path):
    summary = reports.category_summary(sample_df, "2026-11")
    chart = reports.save_chart(summary, "2026-11", folder=str(tmp_path))
    csv_path = reports.save_summary_csv(summary, "2026-11", {"Food": 60},
                                        folder=str(tmp_path))
    assert (tmp_path / "spending_2026-11.png").exists()
    assert "Food" in open(csv_path).read()
    assert chart.endswith(".png")


# ---------- main.py: menu helpers ----------

def test_ask_repeats_until_valid(capsys):
    answers = iter(["abc", "-4", "15.50"])
    value = main.ask("Amount: ", parse_amount,
                     input_func=lambda prompt: next(answers))
    assert value == 15.5
    output = capsys.readouterr().out
    assert output.count("Please try again") == 2


def test_parse_args():
    args = main.parse_args(["--csv", "data.csv", "--month", "2026-11"])
    assert args.csv == "data.csv"
    assert args.db == "budget.db"
    assert args.month == "2026-11"
    with pytest.raises(SystemExit):
        main.parse_args(["--month", "November"])