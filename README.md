# Multi-Currency Budget Tracker

INST326 Final Project, Jeremy Marroquin

A command-line budget tracker written in Python. It imports transactions from a CSV file, sorts each one into a spending category, converts purchases made in other currencies to U.S. dollars, and saves everything in a SQLite database. It then prints monthly reports by category, warns you when a category goes over its limit, and can save a bar chart and a summary CSV.

I wanted something that works for everyday spending in the U.S. and also when traveling abroad, where charges come in a foreign currency.

## Setup

You need Python 3 and these packages:

```
python3 -m pip install pandas requests beautifulsoup4 matplotlib pytest
```

## Running it

From the project folder:

```
python3 main.py --csv sample_transactions.csv
```

Other options:

- `--db FILE` uses a different database file (the default is `budget.db`)
- `--month YYYY-MM` prints that month's report as soon as the program starts

After that, a menu lets you import another CSV, add, delete, search, or view transactions, set monthly limits, show a report, or retry currency conversion. Your data stays in the database between runs.

The CSV file needs `date`, `description`, `amount`, and `currency` columns. Dates use the YYYY-MM-DD format. A `type` column (expense or income) is optional; without it, descriptions like "paycheck" or "refund" are counted as income.

## Running the tests

```
python3 -m pytest test_tracker.py
```

The tests don't use the internet. The web functions are tested with sample HTML and a fake API response.

## Files

| File | What it does |
| --- | --- |
| `models.py` | `Transaction`, `Expense`, `Income`, and `Budget` classes; regex checks for dates, amounts, and currency codes; keyword categories |
| `database.py` | SQLite tables for transactions, limits, saved exchange rates, and currency names; CSV import |
| `web_data.py` | Exchange rates from the Frankfurter API; scraping currency names with BeautifulSoup |
| `reports.py` | pandas monthly summaries, limit warnings, the bar chart, and the summary CSV |
| `main.py` | Command-line arguments, the menu, and input error handling |
| `test_tracker.py` | pytest tests |
| `sample_transactions.csv` | Made-up sample data, including three rows with mistakes on purpose |

## Data sources

- Exchange rates: Frankfurter (https://frankfurter.dev), a free API with no key required
- Currency names: the ISO 4217 table on Wikipedia (https://en.wikipedia.org/wiki/ISO_4217)

## Ethics and privacy

The sample data is made up, and the program never asks for or stores account or card numbers. All data stays in a local database file on your own computer. Exchange rates are saved after the first download so the program doesn't request the same rate twice, and the scraper downloads the currency page only once and identifies itself as a student project in its requests.