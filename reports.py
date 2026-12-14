"""Monthly spending reports built with pandas.

All amounts in the reports are in U.S. dollars. Transactions that haven't
been converted yet are left out of the totals, and the report says how many
were left out.
"""

import os

import matplotlib
matplotlib.use("Agg")  # save charts to files without opening a window
import matplotlib.pyplot as plt
import pandas as pd


COLUMNS = ["id", "date", "description", "category", "kind", "currency",
           "amount", "usd_amount"]


def to_dataframe(transactions):
    """Put transactions into a pandas DataFrame.

    Args:
        transactions (list of Transaction): the transactions to include.

    Returns:
        pandas.DataFrame: one row per transaction, with a "month" column.
    """
    rows = [(t.id, t.date, t.description, t.category, t.kind, t.currency,
             t.amount, t.usd_amount) for t in transactions]
    df = pd.DataFrame(rows, columns=COLUMNS)
    df["date"] = pd.to_datetime(df["date"])
    df["month"] = df["date"].dt.strftime("%Y-%m")
    return df


def category_summary(df, month):
    """Total a month's expenses by category.

    Args:
        df (pandas.DataFrame): from to_dataframe().
        month (str): YYYY-MM.

    Returns:
        pandas.DataFrame: indexed by category, with "spent" (USD) and
            "percent" columns, largest category first.
    """
    expenses = df[(df["month"] == month) & (df["kind"] == "expense")
                  & df["usd_amount"].notna()]
    summary = (expenses.groupby("category")["usd_amount"].sum()
               .sort_values(ascending=False).to_frame("spent"))
    total = summary["spent"].sum()
    summary["percent"] = (summary["spent"] / total * 100) if total else 0.0
    return summary.round(2)


def largest_expenses(df, month, count=5):
    """Return the biggest expenses of a month.

    Args:
        df (pandas.DataFrame): from to_dataframe().
        month (str): YYYY-MM.
        count (int): how many to return.

    Returns:
        pandas.DataFrame: the largest expenses by USD amount.
    """
    expenses = df[(df["month"] == month) & (df["kind"] == "expense")]
    return expenses.nlargest(count, "usd_amount")


def over_limit(summary, limits):
    """Find categories that spent more than their limit.

    Args:
        summary (pandas.DataFrame): from category_summary().
        limits (dict): category -> monthly limit in USD.

    Returns:
        list of tuple: (category, spent, limit) for each category over its
            limit.
    """
    warnings = []
    for category, limit in sorted(limits.items()):
        spent = summary["spent"].get(category, 0.0)
        if spent > limit:
            warnings.append((category, round(float(spent), 2), limit))
    return warnings


def build_report(df, month, limits):
    """Write the month's report as text for the terminal.

    Args:
        df (pandas.DataFrame): from to_dataframe().
        month (str): YYYY-MM.
        limits (dict): category -> monthly limit in USD.

    Returns:
        str: the full report.
    """
    month_df = df[df["month"] == month]
    if month_df.empty:
        return f"There are no transactions for {month}."

    summary = category_summary(df, month)
    spent = summary["spent"].sum()
    income = month_df[(month_df["kind"] == "income")]["usd_amount"].sum()
    skipped = int(month_df["usd_amount"].isna().sum())

    lines = [f"Spending report for {month}", "=" * 46]
    lines.append(f"Income:       ${income:>10,.2f}")
    lines.append(f"Spending:     ${spent:>10,.2f}")
    lines.append(f"Difference:   ${income - spent:>10,.2f}")
    lines.append("")
    lines.append(f"{'Category':<15}{'Spent':>12}{'Share':>8}{'Limit':>11}")
    for category, row in summary.iterrows():
        limit = limits.get(category)
        limit_text = f"${limit:,.2f}" if limit else "-"
        lines.append(f"{category:<15}${row['spent']:>11,.2f}"
                     f"{row['percent']:>7.1f}%{limit_text:>11}")

    lines.append("")
    lines.append("Largest expenses:")
    for _, row in largest_expenses(df, month).iterrows():
        if pd.isna(row["usd_amount"]):
            continue
        lines.append(f"  {row['date']:%Y-%m-%d}  {row['description']:<28.28}"
                     f"  ${row['usd_amount']:>9,.2f}")

    warnings = over_limit(summary, limits)
    if warnings:
        lines.append("")
        for category, amount, limit in warnings:
            lines.append(f"WARNING: {category} is over its limit by "
                         f"${amount - limit:,.2f} (${amount:,.2f} of "
                         f"${limit:,.2f}).")
    if skipped:
        lines.append("")
        lines.append(f"Note: {skipped} transaction(s) aren't in these totals "
                     "because they haven't been converted to USD yet.")
    lines.append("")
    lines.append("Exchange rates: Frankfurter (frankfurter.dev)")
    return "\n".join(lines)


def save_chart(summary, month, folder="output"):
    """Save a bar chart of spending by category as a PNG file.

    Args:
        summary (pandas.DataFrame): from category_summary().
        month (str): YYYY-MM, used in the title and file name.
        folder (str): where to save the file.

    Returns:
        str: the path of the saved image.
    """
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"spending_{month}.png")
    ax = summary["spent"].plot(kind="bar", color="#2f6f9f", figsize=(8, 5),
                               title=f"Spending by category, {month}")
    ax.set_xlabel("")
    ax.set_ylabel("U.S. dollars")
    ax.tick_params(axis="x", labelrotation=30)
    figure = ax.get_figure()
    figure.tight_layout()
    figure.savefig(path)
    plt.close(figure)
    return path


def save_summary_csv(summary, month, limits, folder="output"):
    """Save the category summary as a CSV file.

    Args:
        summary (pandas.DataFrame): from category_summary().
        month (str): YYYY-MM, used in the file name.
        limits (dict): category -> monthly limit in USD.
        folder (str): where to save the file.

    Returns:
        str: the path of the saved file.
    """
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"summary_{month}.csv")
    output = summary.copy()
    output["limit"] = [limits.get(category) for category in output.index]
    output.to_csv(path, index_label="category")
    return path