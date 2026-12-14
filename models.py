"""Transaction and budget classes for the multi-currency budget tracker.

This module holds the core objects of the program. A Transaction stores one
purchase or payment, and the Expense and Income subclasses tell the program
which direction the money moved. A Budget holds every transaction as well as the
monthly spending limit for each category.

Regular expressions are used to check dates, amounts, and currency codes, and
to sort descriptions into spending categories.
"""

import re
from datetime import date


DATE_PATTERN = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$")
MONTH_PATTERN = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
AMOUNT_PATTERN = re.compile(r"^\$?(\d{1,3}(,\d{3})+|\d+)(\.\d{1,2})?$")
CURRENCY_PATTERN = re.compile(r"^[A-Za-z]{3}$")

# Keywords are checked in this order, so "uber eats" is matched as Food
# before "uber" can match as Transport.
CATEGORY_KEYWORDS = {
    "Income": ["paycheck", "payroll", "salary", "refund", "deposit",
               "stipend", "scholarship"],
    "Food": ["uber eats", "doordash", "grubhub", "restaurant", "cafe",
             "coffee", "starbucks", "chipotle", "pizza", "grocery",
             "groceries", "safeway", "giant", "trader joe's", "aldi",
             "dining", "dinner", "lunch", "breakfast", "taco", "bakery",
             "panera"],
    "Transport": ["uber", "lyft", "metro", "bus", "train", "amtrak", "taxi",
                  "gas", "shell", "exxon", "parking", "toll"],
    "Housing": ["rent", "landlord", "apartment", "electric", "water bill",
                "internet", "comcast"],
    "Travel": ["hotel", "airbnb", "hostel", "airline", "flight", "airport"],
    "Subscriptions": ["spotify", "netflix", "hulu", "apple music",
                      "youtube premium", "gym"],
    "Shopping": ["amazon", "target", "walmart", "costco", "mall", "nike",
                 "store", "bookstore"],
    "Entertainment": ["movie", "cinema", "concert", "ticket", "museum",
                      "bowling", "game"],
}

DEFAULT_CATEGORY = "Other"


class TransactionError(ValueError):
    """Raised when a transaction has a value the program can't accept."""


def parse_date(text):
    """Turn a YYYY-MM-DD string into a date object.

    Args:
        text (str): the date typed by the user or read from a file.

    Returns:
        datetime.date: the matching date.

    Raises:
        TransactionError: if the text isn't a real date in YYYY-MM-DD form.
    """
    if isinstance(text, date):
        return text
    text = str(text).strip()
    match = DATE_PATTERN.match(text)
    if not match:
        raise TransactionError(
            f"'{text}' isn't a valid date. Use the format YYYY-MM-DD, "
            "for example 2026-11-05.")
    year, month, day = (int(part) for part in match.groups())
    try:
        return date(year, month, day)
    except ValueError:
        raise TransactionError(f"{text} isn't a real calendar date.")


def parse_month(text):
    """Check that a month is written as YYYY-MM and return it unchanged.

    Args:
        text (str): the month to check.

    Returns:
        str: the cleaned month string.

    Raises:
        TransactionError: if the text isn't in YYYY-MM form.
    """
    text = str(text).strip()
    if not MONTH_PATTERN.match(text):
        raise TransactionError(
            f"'{text}' isn't a valid month. Use the format YYYY-MM, "
            "for example 2026-11.")
    return text


def parse_amount(text):
    """Turn an amount such as "12.50", "$1,200" or 30 into a float.

    Args:
        text (str, int, or float): the amount to check.

    Returns:
        float: the amount, rounded to cents.

    Raises:
        TransactionError: if the amount has letters, is negative or zero,
            or has more than two decimal places.
    """
    if isinstance(text, (int, float)) and not isinstance(text, bool):
        value = float(text)
    else:
        text = str(text).strip()
        if text.startswith("-"):
            raise TransactionError(
                "Amounts can't be negative. Enter the amount as a positive "
                "number and choose expense or income instead.")
        if not AMOUNT_PATTERN.match(text):
            raise TransactionError(
                f"'{text}' isn't a valid amount. Use numbers only, like "
                "12.50 or 1200.")
        value = float(text.replace("$", "").replace(",", ""))
    if value <= 0:
        raise TransactionError("The amount has to be greater than zero.")
    return round(value, 2)


def parse_currency(text, valid_codes=None):
    """Check a three-letter currency code and return it in capitals.

    Args:
        text (str): the currency code, such as "usd" or "EUR".
        valid_codes (set of str, optional): known currency codes. When this
            is given, the code must be one of them.

    Returns:
        str: the code in capital letters.

    Raises:
        TransactionError: if the code isn't three letters or isn't a known
            currency.
    """
    text = str(text).strip()
    if not CURRENCY_PATTERN.match(text):
        raise TransactionError(
            f"'{text}' isn't a currency code. Use the three-letter code, "
            "for example USD, EUR or MXN.")
    code = text.upper()
    if valid_codes and code not in valid_codes:
        raise TransactionError(f"{code} isn't a currency code I recognize.")
    return code


def categorize(description):
    """Pick a spending category from keywords in a description.

    Args:
        description (str): what the transaction was for, e.g. "Uber to DCA".

    Returns:
        str: the first category whose keyword appears in the description,
            or "Other" if none match.
    """
    for category, keywords in CATEGORY_KEYWORDS.items():
        pattern = r"\b(" + "|".join(re.escape(word) for word in keywords) + r")\b"
        if re.search(pattern, description, re.IGNORECASE):
            return category
    return DEFAULT_CATEGORY


class Transaction:
    """One purchase or payment.

    Attributes:
        date (datetime.date): when the transaction happened.
        description (str): what it was for.
        amount (float): the amount in its original currency.
        currency (str): three-letter currency code.
        category (str): spending category.
        usd_amount (float or None): the amount in U.S. dollars, or None if
            it hasn't been converted yet.
        id (int or None): the database id, once the transaction is saved.
    """

    kind = "transaction"

    def __init__(self, date_text, description, amount, currency="USD",
                 category=None, usd_amount=None, transaction_id=None,
                 valid_codes=None):
        """Check every value and set up the transaction.

        Args:
            date_text (str or datetime.date): date as YYYY-MM-DD.
            description (str): what the transaction was for.
            amount (str or float): amount in the original currency.
            currency (str): three-letter currency code. Defaults to USD.
            category (str, optional): category to use instead of the
                keyword guess.
            usd_amount (float, optional): amount already converted to USD.
            transaction_id (int, optional): database id.
            valid_codes (set of str, optional): known currency codes.

        Raises:
            TransactionError: if any value is invalid.
        """
        self.date = parse_date(date_text)
        description = str(description).strip()
        if not description:
            raise TransactionError("The description can't be blank.")
        self.description = description
        self.amount = parse_amount(amount)
        self.currency = parse_currency(currency, valid_codes)
        self.category = category.strip().title() if category else \
            categorize(description)
        if usd_amount is not None:
            self.usd_amount = round(float(usd_amount), 2)
        elif self.currency == "USD":
            self.usd_amount = self.amount
        else:
            self.usd_amount = None
        self.id = transaction_id

    @property
    def month(self):
        """str: the month of the transaction as YYYY-MM."""
        return self.date.strftime("%Y-%m")

    @property
    def is_converted(self):
        """bool: True if the amount has a U.S. dollar value."""
        return self.usd_amount is not None

    def signed_usd(self):
        """Return the USD amount as it affects the balance.

        Returns:
            float or None: the amount in dollars, or None if not converted.
        """
        return self.usd_amount

    def to_row(self):
        """Return the values in the order the database stores them.

        Returns:
            tuple: (date, description, amount, currency, usd_amount,
                category, kind)
        """
        return (self.date.isoformat(), self.description, self.amount,
                self.currency, self.usd_amount, self.category, self.kind)

    def amount_text(self):
        """Return the amount as text, with the dollar value if it differs.

        Returns:
            str: for example "45.00 EUR ($52.10)" or "$12.50".
        """
        if self.currency == "USD":
            return f"${self.amount:,.2f}"
        if self.usd_amount is None:
            return f"{self.amount:,.2f} {self.currency} (not converted yet)"
        return f"{self.amount:,.2f} {self.currency} (${self.usd_amount:,.2f})"

    def __lt__(self, other):
        """Sort transactions by date, then by description."""
        return (self.date, self.description) < (other.date, other.description)

    def __str__(self):
        id_text = f"#{self.id}" if self.id is not None else "new"
        return (f"{id_text:>5}  {self.date}  {self.description:<28.28}  "
                f"{self.category:<13}  {self.amount_text()}")

    def __repr__(self):
        return (f"{type(self).__name__}({self.date.isoformat()!r}, "
                f"{self.description!r}, {self.amount!r}, {self.currency!r})")


class Expense(Transaction):
    """Money going out, like a purchase or a bill."""

    kind = "expense"

    def signed_usd(self):
        """Return the USD amount as a negative number, since it's spending.

        Returns:
            float or None: the negative dollar amount, or None.
        """
        amount = super().signed_usd()
        return -amount if amount is not None else None

    def __str__(self):
        return super().__str__() + "  (expense)"


class Income(Transaction):
    """Money coming in, like a paycheck or a refund."""

    kind = "income"

    def __init__(self, date_text, description, amount, currency="USD",
                 category=None, usd_amount=None, transaction_id=None,
                 valid_codes=None):
        """Set up the income. The category is always "Income"."""
        super().__init__(date_text, description, amount, currency,
                         "Income", usd_amount, transaction_id, valid_codes)

    def __str__(self):
        return super().__str__() + "  (income)"


def make_transaction(kind, *args, **kwargs):
    """Create an Expense or an Income.

    Args:
        kind (str): "expense" or "income" (or "e" / "i").
        *args, **kwargs: passed on to the class.

    Returns:
        Expense or Income: the new transaction.

    Raises:
        TransactionError: if kind isn't expense or income.
    """
    kind = str(kind).strip().lower()
    if kind in ("expense", "e"):
        return Expense(*args, **kwargs)
    if kind in ("income", "i"):
        return Income(*args, **kwargs)
    raise TransactionError("Type 'e' for expense or 'i' for income.")


class Budget:
    """All of a user's transactions and their monthly category limits.

    Attributes:
        transactions (list of Transaction): every saved transaction.
        limits (dict): category name -> monthly limit in USD.
    """

    def __init__(self, transactions=None, limits=None):
        """Start a budget, optionally with existing data.

        Args:
            transactions (list of Transaction, optional): starting data.
            limits (dict, optional): starting category limits.
        """
        self.transactions = []
        self.limits = {}
        for transaction in transactions or []:
            self.add(transaction)
        for category, amount in (limits or {}).items():
            self.set_limit(category, amount)

    def add(self, transaction):
        """Add a transaction.

        Args:
            transaction (Transaction): the transaction to add.

        Raises:
            TypeError: if the object isn't a Transaction.
        """
        if not isinstance(transaction, Transaction):
            raise TypeError("Only Transaction objects can be added.")
        self.transactions.append(transaction)

    def remove(self, transaction_id):
        """Remove a transaction by its id.

        Args:
            transaction_id (int): the database id.

        Returns:
            Transaction or None: the removed transaction, or None if no
                transaction has that id.
        """
        for transaction in self.transactions:
            if transaction.id == transaction_id:
                self.transactions.remove(transaction)
                return transaction
        return None

    def set_limit(self, category, amount):
        """Set the monthly spending limit for a category.

        Args:
            category (str): category name.
            amount (str or float): the limit in USD.

        Raises:
            TransactionError: if the category is blank or the amount is
                invalid.
        """
        category = str(category).strip().title()
        if not category:
            raise TransactionError("The category can't be blank.")
        self.limits[category] = parse_amount(amount)

    def search(self, term):
        """Find transactions whose description or category has a word.

        Args:
            term (str): the text to look for (not case sensitive).

        Returns:
            list of Transaction: matches, sorted by date.
        """
        term = term.strip().lower()
        return sorted(t for t in self.transactions
                      if term in t.description.lower()
                      or term in t.category.lower())

    def for_month(self, month):
        """Return the transactions from one month.

        Args:
            month (str): YYYY-MM.

        Returns:
            list of Transaction: the month's transactions, sorted by date.
        """
        return sorted(t for t in self.transactions if t.month == month)

    def months(self):
        """Return every month that has at least one transaction.

        Returns:
            list of str: months as YYYY-MM, oldest first.
        """
        return sorted({t.month for t in self.transactions})

    def categories(self):
        """Return the set of categories used so far."""
        return {t.category for t in self.transactions}

    def unconverted(self):
        """Return transactions that don't have a USD amount yet."""
        return [t for t in self.transactions if not t.is_converted]

    def __len__(self):
        return len(self.transactions)

    def __iter__(self):
        return iter(sorted(self.transactions))