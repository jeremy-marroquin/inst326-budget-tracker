"""Multi-currency budget tracker: the command-line program.

Run it from the terminal, for example:

    python3 main.py --csv sample_transactions.csv
    python3 main.py --month 2026-11
    python3 main.py --db my_budget.db

The program loads any saved data, optionally imports a CSV file, and then
shows a menu for adding, deleting and searching transactions, setting
category limits, and printing monthly reports.
"""

import argparse
import sqlite3
import sys
from datetime import date

import database as db
import reports
import web_data
from models import (Budget, TransactionError, categorize, make_transaction,
                    parse_amount, parse_currency, parse_date, parse_month)


MENU = """
What would you like to do?
  1. Import transactions from a CSV file
  2. Add a transaction
  3. Delete a transaction
  4. Search transactions
  5. View all transactions
  6. Set a monthly limit for a category
  7. Show a monthly report
  8. Retry currency conversion
  9. Quit"""


def ask(prompt, check=None, default=None, input_func=input):
    """Ask a question until the answer passes a check.

    Args:
        prompt (str): the question to show.
        check (function, optional): turns the answer into the value to
            return, or raises TransactionError/ValueError if it's invalid.
        default (str, optional): used when the user just presses Enter.
        input_func (function): where answers come from. Tests can pass in
            a fake input function.

    Returns:
        the checked answer.
    """
    while True:
        answer = input_func(prompt).strip()
        if not answer and default is not None:
            answer = default
        try:
            return check(answer) if check else answer
        except (TransactionError, ValueError) as error:
            print(f"  {error} Please try again.")


def parse_kind(text):
    """Turn "e"/"expense" or "i"/"income" into "expense" or "income"."""
    text = text.strip().lower()
    if text in ("e", "expense"):
        return "expense"
    if text in ("i", "income"):
        return "income"
    raise TransactionError("Type e for expense or i for income.")


def parse_yes_no(text):
    """Turn a yes/no answer into True or False."""
    text = text.strip().lower()
    if text in ("y", "yes"):
        return True
    if text in ("n", "no"):
        return False
    raise TransactionError("Type y for yes or n for no.")


def parse_not_blank(text):
    """Make sure an answer isn't empty."""
    if not text.strip():
        raise TransactionError("This can't be left blank.")
    return text.strip()


def parse_id(text):
    """Turn a transaction id into a positive whole number."""
    if not text.strip().isdigit() or int(text) == 0:
        raise TransactionError(f"'{text}' isn't a valid id. Use the number "
                               "shown next to the transaction.")
    return int(text)


def valid_code_set(currency_names):
    """Return the currency codes to accept, or None to only check format.

    USD is always accepted, even if the scraped list left it out.
    """
    return set(currency_names) | {"USD"} if currency_names else None


def get_currency_names(conn):
    """Load currency names from the database, scraping them if needed.

    Args:
        conn (sqlite3.Connection): open database.

    Returns:
        dict: currency code -> name. Empty if they couldn't be scraped.
    """
    names = db.load_currency_names(conn)
    if names:
        return names
    print("Downloading the list of currency names...")
    try:
        names = web_data.scrape_currency_names()
    except web_data.WebDataError as error:
        print(f"  {error}")
        print("  Currency codes will only be checked for their format "
              "until the list can be downloaded.")
        return {}
    db.save_currency_names(conn, names)
    print(f"  Saved {len(names)} currency names.")
    return names


def convert_to_usd(conn, transaction):
    """Fill in a transaction's U.S. dollar amount.

    A rate already saved for that currency and date is used first. If not,
    the rate is downloaded and saved. If the API can't be reached, the most
    recent saved rate for that currency is used, and the user is told.

    Args:
        conn (sqlite3.Connection): open database.
        transaction (Transaction): the transaction to convert.

    Returns:
        bool: True if the transaction now has a USD amount.
    """
    if transaction.is_converted:
        return True
    day = transaction.date.isoformat()
    rate = db.get_saved_rate(conn, transaction.currency, day)
    if rate is None:
        try:
            rate, _ = web_data.get_usd_rate(transaction.currency, day)
            db.save_rate(conn, transaction.currency, day, rate)
        except web_data.WebDataError as error:
            saved = db.get_latest_saved_rate(conn, transaction.currency)
            if saved is None:
                print(f"  Couldn't convert {transaction.description} "
                      f"({transaction.currency}): {error}")
                return False
            rate_date, rate = saved
            print(f"  {error} Using the saved {transaction.currency} rate "
                  f"from {rate_date} instead.")
    transaction.usd_amount = round(transaction.amount * rate, 2)
    return True


def import_csv(conn, budget, path, currency_names):
    """Import a CSV file into the database and the budget.

    Rows with bad values and rows that are already saved are skipped, and
    the user is told why.

    Args:
        conn (sqlite3.Connection): open database.
        budget (Budget): the budget to add to.
        path (str): the CSV file.
        currency_names (dict): code -> name, used to check currency codes.

    Returns:
        int: how many transactions were imported.
    """
    try:
        transactions, problems = db.read_transactions_csv(
            path, valid_code_set(currency_names))
    except FileNotFoundError:
        print(f"  I couldn't find a file called '{path}'. Check the name "
              "and that it's in the same folder you're running from.")
        return 0
    except (TransactionError, UnicodeDecodeError) as error:
        print(f"  That file couldn't be read: {error}")
        return 0

    imported = duplicates = 0
    for transaction in transactions:
        if db.transaction_exists(conn, transaction):
            duplicates += 1
            continue
        convert_to_usd(conn, transaction)
        db.save_transaction(conn, transaction)
        budget.add(transaction)
        imported += 1

    print(f"  Imported {imported} transaction(s) from {path}.")
    if duplicates:
        print(f"  Skipped {duplicates} that were already saved.")
    if problems:
        print(f"  Skipped {len(problems)} row(s) with problems:")
        for problem in problems:
            print(f"    {problem}")
    return imported


def add_transaction(conn, budget, currency_names, input_func=input):
    """Walk the user through typing in one transaction."""
    valid_codes = valid_code_set(currency_names)
    kind = ask("Expense or income? (e/i): ", parse_kind, input_func=input_func)
    today = date.today().isoformat()
    when = ask(f"Date (YYYY-MM-DD, Enter for {today}): ", parse_date,
               default=today, input_func=input_func)
    description = ask("Description: ", parse_not_blank, input_func=input_func)
    amount = ask("Amount: ", parse_amount, input_func=input_func)
    currency = ask("Currency code (Enter for USD): ",
                   lambda text: parse_currency(text, valid_codes),
                   default="USD", input_func=input_func)
    if currency != "USD" and currency in currency_names:
        print(f"  {currency} is the {currency_names[currency]}.")

    category = None
    if kind == "expense":
        guess = categorize(description)
        category = ask(f"Category (Enter to use {guess}): ", parse_not_blank,
                       default=guess, input_func=input_func)

    transaction = make_transaction(kind, when, description, amount, currency,
                                   category=category, valid_codes=valid_codes)
    convert_to_usd(conn, transaction)
    db.save_transaction(conn, transaction)
    budget.add(transaction)
    print("  Saved:")
    print(transaction)


def delete_transaction(conn, budget, input_func=input):
    """Ask for an id, confirm, and delete that transaction."""
    if not len(budget):
        print("  There are no transactions to delete yet.")
        return
    transaction_id = ask("Id of the transaction to delete: ", parse_id,
                         input_func=input_func)
    match = [t for t in budget.transactions if t.id == transaction_id]
    if not match:
        print(f"  There's no transaction with id {transaction_id}. "
              "Use option 5 to see the ids.")
        return
    print(match[0])
    if ask("Delete this transaction? (y/n): ", parse_yes_no,
           input_func=input_func):
        db.delete_transaction(conn, transaction_id)
        budget.remove(transaction_id)
        print("  Deleted.")
    else:
        print("  Nothing was deleted.")


def search(conn, input_func=input):
    """Search saved transactions by description or category."""
    term = ask("Search for: ", parse_not_blank, input_func=input_func)
    results = db.search_transactions(conn, term)
    if not results:
        print(f"  Nothing matched '{term}'.")
        return
    print(f"  {len(results)} match(es):")
    for transaction in results:
        print(transaction)


def view_all(budget):
    """Print every transaction, oldest first."""
    if not len(budget):
        print("  No transactions yet. Import a CSV file or add one.")
        return
    for transaction in budget:
        print(transaction)
    print(f"  {len(budget)} transaction(s) in total.")


def set_limit(conn, budget, input_func=input):
    """Set a monthly spending limit for a category."""
    used = sorted(budget.categories() - {"Income"})
    if used:
        print("  Categories so far: " + ", ".join(used))
    category = ask("Category: ", parse_not_blank, input_func=input_func).title()
    amount = ask(f"Monthly limit for {category} in USD: ", parse_amount,
                 input_func=input_func)
    budget.set_limit(category, amount)
    db.save_limit(conn, category, amount)
    print(f"  {category} now has a monthly limit of ${amount:,.2f}.")


def show_report(budget, month=None, input_func=input, save_files=None):
    """Print a month's report and offer to save the chart and CSV.

    Args:
        budget (Budget): the data to report on.
        month (str, optional): YYYY-MM. If not given, the user is asked.
        input_func (function): where answers come from.
        save_files (bool, optional): skip the question and save (True) or
            don't save (False).
    """
    months = budget.months()
    if not months:
        print("  There's nothing to report yet.")
        return
    if month is None:
        print("  Months with data: " + ", ".join(months))
        month = ask(f"Month (YYYY-MM, Enter for {months[-1]}): ", parse_month,
                    default=months[-1], input_func=input_func)
    df = reports.to_dataframe(budget.transactions)
    print()
    print(reports.build_report(df, month, budget.limits))

    summary = reports.category_summary(df, month)
    if summary.empty:
        return
    if save_files is None:
        save_files = ask("Save a chart and a summary CSV? (y/n): ",
                         parse_yes_no, input_func=input_func)
    if save_files:
        chart = reports.save_chart(summary, month)
        csv_path = reports.save_summary_csv(summary, month, budget.limits)
        print(f"  Saved {chart} and {csv_path}")


def retry_conversion(conn, budget):
    """Try again to convert transactions that don't have a USD amount."""
    waiting = budget.unconverted()
    if not waiting:
        print("  Every transaction already has a USD amount.")
        return
    fixed = 0
    for transaction in waiting:
        if convert_to_usd(conn, transaction):
            db.update_usd_amount(conn, transaction)
            fixed += 1
    print(f"  Converted {fixed} of {len(waiting)} transaction(s).")


def run_menu(conn, budget, currency_names, input_func=input):
    """Show the menu until the user quits."""
    while True:
        print(MENU)
        choice = input_func("Choose 1-9: ").strip()
        if choice == "1":
            path = ask("CSV file name: ", parse_not_blank,
                       input_func=input_func)
            import_csv(conn, budget, path, currency_names)
        elif choice == "2":
            add_transaction(conn, budget, currency_names, input_func)
        elif choice == "3":
            delete_transaction(conn, budget, input_func)
        elif choice == "4":
            search(conn, input_func)
        elif choice == "5":
            view_all(budget)
        elif choice == "6":
            set_limit(conn, budget, input_func)
        elif choice == "7":
            show_report(budget, input_func=input_func)
        elif choice == "8":
            retry_conversion(conn, budget)
        elif choice == "9":
            print("Your data is saved. Goodbye!")
            return
        else:
            print(f"  '{choice}' isn't an option. Type a number from 1 to 9.")


def month_argument(text):
    """Check the --month argument for argparse."""
    try:
        return parse_month(text)
    except TransactionError as error:
        raise argparse.ArgumentTypeError(str(error))


def parse_args(arglist):
    """Read the command-line arguments.

    Args:
        arglist (list of str): the arguments, usually sys.argv[1:].

    Returns:
        argparse.Namespace: with csv, db and month attributes.
    """
    parser = argparse.ArgumentParser(
        description="Track spending in any currency and see monthly "
                    "reports in U.S. dollars.")
    parser.add_argument("--csv", help="CSV file of transactions to import")
    parser.add_argument("--db", default="budget.db",
                        help="database file to use (default: budget.db)")
    parser.add_argument("--month", type=month_argument,
                        help="print the report for this month (YYYY-MM)")
    return parser.parse_args(arglist)


def main(arglist=None):
    """Start the program."""
    args = parse_args(arglist if arglist is not None else sys.argv[1:])
    try:
        conn = db.connect(args.db)
    except sqlite3.Error as error:
        print(f"The database file '{args.db}' couldn't be opened: {error}")
        sys.exit(1)

    try:
        budget = Budget(db.load_transactions(conn), db.load_limits(conn))
        print(f"Loaded {len(budget)} saved transaction(s) from {args.db}.")
        currency_names = get_currency_names(conn)
        if args.csv:
            import_csv(conn, budget, args.csv, currency_names)
        if args.month:
            show_report(budget, args.month, save_files=False)
        run_menu(conn, budget, currency_names)
    except (KeyboardInterrupt, EOFError):
        print("\nYour data is saved. Goodbye!")
    finally:
        conn.close()


if __name__ == "__main__":
    main()