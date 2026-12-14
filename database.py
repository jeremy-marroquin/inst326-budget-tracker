"""Saving and loading budget data with SQLite, plus CSV import.

The database keeps four tables:
    transactions  every expense and income
    limits        the monthly limit for each category
    rates         exchange rates already downloaded, so the same rate
                  isn't requested twice and old rates still work offline
    currencies    currency names scraped from the web
"""

import csv
import sqlite3

from models import Transaction, TransactionError, make_transaction


REQUIRED_COLUMNS = {"date", "description", "amount", "currency"}


def connect(path="budget.db"):
    """Open the database and create the tables if they don't exist yet.

    Args:
        path (str): the database file. ":memory:" keeps it in memory,
            which the tests use.

    Returns:
        sqlite3.Connection: the open connection.
    """
    conn = sqlite3.connect(path)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date TEXT NOT NULL,
            description TEXT NOT NULL,
            amount REAL NOT NULL,
            currency TEXT NOT NULL,
            usd_amount REAL,
            category TEXT NOT NULL,
            kind TEXT NOT NULL
        )""")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS limits (
            category TEXT PRIMARY KEY,
            amount REAL NOT NULL
        )""")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS rates (
            currency TEXT NOT NULL,
            date TEXT NOT NULL,
            rate REAL NOT NULL,
            PRIMARY KEY (currency, date)
        )""")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS currencies (
            code TEXT PRIMARY KEY,
            name TEXT NOT NULL
        )""")
    conn.commit()
    return conn


def save_transaction(conn, transaction):
    """Insert a transaction and store its new id on the object.

    Args:
        conn (sqlite3.Connection): open database.
        transaction (Transaction): the transaction to save.

    Returns:
        int: the new transaction's id.
    """
    cursor = conn.execute(
        """INSERT INTO transactions
           (date, description, amount, currency, usd_amount, category, kind)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        transaction.to_row())
    conn.commit()
    transaction.id = cursor.lastrowid
    return transaction.id


def update_usd_amount(conn, transaction):
    """Save a transaction's converted dollar amount.

    Args:
        conn (sqlite3.Connection): open database.
        transaction (Transaction): a saved transaction with usd_amount set.
    """
    conn.execute("UPDATE transactions SET usd_amount = ? WHERE id = ?",
                 (transaction.usd_amount, transaction.id))
    conn.commit()


def transaction_exists(conn, transaction):
    """Check whether the same transaction is already saved.

    This stops the same CSV file from being imported twice.

    Args:
        conn (sqlite3.Connection): open database.
        transaction (Transaction): the transaction to look for.

    Returns:
        bool: True if a transaction with the same date, description,
            amount and currency exists.
    """
    row = conn.execute(
        """SELECT 1 FROM transactions
           WHERE date = ? AND description = ? AND amount = ? AND currency = ?""",
        (transaction.date.isoformat(), transaction.description,
         transaction.amount, transaction.currency)).fetchone()
    return row is not None


def _row_to_transaction(row):
    """Build an Expense or Income from a database row."""
    (transaction_id, date_text, description, amount, currency, usd_amount,
     category, kind) = row
    return make_transaction(kind, date_text, description, amount, currency,
                            category=category, usd_amount=usd_amount,
                            transaction_id=transaction_id)


def load_transactions(conn):
    """Load every saved transaction.

    Args:
        conn (sqlite3.Connection): open database.

    Returns:
        list of Transaction: all transactions, oldest first.
    """
    rows = conn.execute(
        """SELECT id, date, description, amount, currency, usd_amount,
                  category, kind
           FROM transactions ORDER BY date, id""").fetchall()
    return [_row_to_transaction(row) for row in rows]


def delete_transaction(conn, transaction_id):
    """Delete a transaction by id.

    Args:
        conn (sqlite3.Connection): open database.
        transaction_id (int): the id to delete.

    Returns:
        bool: True if a row was deleted, False if the id wasn't found.
    """
    cursor = conn.execute("DELETE FROM transactions WHERE id = ?",
                          (transaction_id,))
    conn.commit()
    return cursor.rowcount > 0


def search_transactions(conn, term):
    """Search descriptions and categories with SQL LIKE.

    Args:
        conn (sqlite3.Connection): open database.
        term (str): text to look for, not case sensitive.

    Returns:
        list of Transaction: matching transactions, oldest first.
    """
    pattern = f"%{term.strip()}%"
    rows = conn.execute(
        """SELECT id, date, description, amount, currency, usd_amount,
                  category, kind
           FROM transactions
           WHERE description LIKE ? OR category LIKE ?
           ORDER BY date, id""", (pattern, pattern)).fetchall()
    return [_row_to_transaction(row) for row in rows]


def save_limit(conn, category, amount):
    """Save or replace a category's monthly limit."""
    conn.execute("INSERT OR REPLACE INTO limits (category, amount) "
                 "VALUES (?, ?)", (category, amount))
    conn.commit()


def load_limits(conn):
    """Return every category limit as a dict of category -> amount."""
    return dict(conn.execute("SELECT category, amount FROM limits"))


def save_rate(conn, currency, rate_date, rate):
    """Remember an exchange rate (units of USD per one unit of currency)."""
    conn.execute("INSERT OR REPLACE INTO rates (currency, date, rate) "
                 "VALUES (?, ?, ?)", (currency, rate_date, rate))
    conn.commit()


def get_saved_rate(conn, currency, rate_date):
    """Look up a saved rate for one currency on one date.

    Returns:
        float or None: the rate, or None if it hasn't been saved.
    """
    row = conn.execute("SELECT rate FROM rates WHERE currency = ? AND date = ?",
                       (currency, rate_date)).fetchone()
    return row[0] if row else None


def get_latest_saved_rate(conn, currency):
    """Find the most recent saved rate for a currency.

    Used as a backup when the exchange rate API can't be reached.

    Returns:
        tuple or None: (date, rate) or None if no rate is saved.
    """
    return conn.execute(
        "SELECT date, rate FROM rates WHERE currency = ? "
        "ORDER BY date DESC LIMIT 1", (currency,)).fetchone()


def save_currency_names(conn, names):
    """Save scraped currency names.

    Args:
        conn (sqlite3.Connection): open database.
        names (dict): currency code -> currency name.
    """
    conn.executemany("INSERT OR REPLACE INTO currencies (code, name) "
                     "VALUES (?, ?)", names.items())
    conn.commit()


def load_currency_names(conn):
    """Return the saved currency names as a dict of code -> name."""
    return dict(conn.execute("SELECT code, name FROM currencies"))


def read_transactions_csv(path, valid_codes=None):
    """Read transactions from a CSV file, skipping rows with bad values.

    The file needs date, description, amount and currency columns. An
    optional type column can say "expense" or "income"; without it, rows
    whose description sounds like income (paycheck, refund, etc.) are
    treated as income and everything else as an expense.

    Args:
        path (str): the CSV file.
        valid_codes (set of str, optional): known currency codes.

    Returns:
        tuple: (list of Transaction, list of str). The second list explains
            each skipped row.

    Raises:
        FileNotFoundError: if the file doesn't exist.
        TransactionError: if required columns are missing.
    """
    transactions = []
    problems = []
    with open(path, newline="", encoding="utf-8-sig") as file:
        reader = csv.DictReader(file)
        columns = {name.strip().lower() for name in reader.fieldnames or []}
        missing = REQUIRED_COLUMNS - columns
        if missing:
            raise TransactionError(
                "The CSV file is missing these columns: "
                + ", ".join(sorted(missing)))
        for line_number, raw_row in enumerate(reader, start=2):
            row = {key.strip().lower(): (value or "").strip()
                   for key, value in raw_row.items() if key}
            try:
                kind = row.get("type") or ""
                if not kind:
                    guess = Transaction(row["date"], row["description"],
                                        row["amount"], row["currency"] or "USD",
                                        valid_codes=valid_codes)
                    kind = "income" if guess.category == "Income" else "expense"
                transaction = make_transaction(
                    kind, row["date"], row["description"], row["amount"],
                    row["currency"] or "USD", valid_codes=valid_codes)
            except TransactionError as error:
                problems.append(f"Line {line_number}: {error}")
                continue
            transactions.append(transaction)
    return transactions, problems