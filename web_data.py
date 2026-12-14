"""Data from the web: exchange rates from an API and scraped currency names.

Exchange rates come from the Frankfurter API (https://frankfurter.dev),
a free API that needs no key. Currency names are scraped from the table of
ISO 4217 currency codes on Wikipedia using requests and BeautifulSoup.
"""

import re

import requests
from bs4 import BeautifulSoup


RATE_URL = "https://api.frankfurter.dev/v2/rate/{base}/{quote}"
CURRENCY_PAGE_URL = "https://en.wikipedia.org/wiki/ISO_4217"
HEADERS = {"User-Agent": "INST326-BudgetTracker/1.0 "
                         "(University of Maryland student project)"}
TIMEOUT = 10


class WebDataError(Exception):
    """Raised when data can't be downloaded or read from the web."""


def get_usd_rate(currency, on_date=None):
    """Get how many U.S. dollars one unit of a currency is worth.

    If there's no rate for the exact date (for example, a date the API
    doesn't cover yet), the latest rate is used instead.

    Args:
        currency (str): three-letter code, such as "EUR".
        on_date (str, optional): date as YYYY-MM-DD.

    Returns:
        tuple: (rate as float, date of the rate as str).

    Raises:
        WebDataError: if the API can't be reached or gives back something
            the program can't read.
    """
    if currency == "USD":
        return 1.0, on_date
    url = RATE_URL.format(base=currency, quote="USD")
    params = {"date": on_date} if on_date else {}
    try:
        response = requests.get(url, params=params, headers=HEADERS,
                                timeout=TIMEOUT)
        if response.status_code == 404 and on_date:
            response = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
        if response.status_code == 422:
            raise WebDataError(
                f"The exchange rate service doesn't support {currency}.")
        response.raise_for_status()
        data = response.json()
        rate = float(data["rate"])
        return rate, data.get("date", on_date)
    except requests.exceptions.HTTPError:
        raise WebDataError("The exchange rate service returned an error.")
    except requests.exceptions.RequestException:
        raise WebDataError("Couldn't reach the exchange rate service. "
                           "Check your internet connection.")
    except (KeyError, TypeError, ValueError):
        raise WebDataError("The exchange rate service sent back data "
                           "the program couldn't read.")


def _clean(text):
    """Remove footnote marks like [a] or [12] and extra spaces."""
    return re.sub(r"\[[^\]]*\]", "", text).strip()


def parse_currency_table(html):
    """Pull currency codes and names out of an HTML page.

    The function looks for the first table whose header row has a "Code"
    column and a "Currency" column, then reads each row's cells.

    Args:
        html (str): the page's HTML.

    Returns:
        dict: currency code -> currency name, e.g. {"EUR": "Euro"}.
            Empty if no matching table is found.
    """
    soup = BeautifulSoup(html, "html.parser")
    for table in soup.find_all("table"):
        rows = table.find_all("tr")
        if len(rows) < 2:
            continue
        headers = [_clean(cell.text).lower()
                   for cell in rows[0].find_all(["th", "td"])]
        if "code" not in headers or "currency" not in headers:
            continue
        code_column = headers.index("code")
        name_column = headers.index("currency")
        names = {}
        for row in rows[1:]:
            cells = row.find_all(["th", "td"])
            if len(cells) <= max(code_column, name_column):
                continue
            code = _clean(cells[code_column].text)
            name = _clean(cells[name_column].text)
            if re.fullmatch(r"[A-Z]{3}", code) and name:
                names[code] = name
        if names:
            return names
    return {}


def scrape_currency_names(url=CURRENCY_PAGE_URL):
    """Download the currency code page and scrape its table.

    Args:
        url (str): the page to scrape.

    Returns:
        dict: currency code -> currency name.

    Raises:
        WebDataError: if the page can't be downloaded or has no usable
            table.
    """
    try:
        page = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
        page.raise_for_status()
    except requests.exceptions.RequestException:
        raise WebDataError("Couldn't download the list of currency names. "
                           "Check your internet connection.")
    names = parse_currency_table(page.text)
    if not names:
        raise WebDataError("The currency page didn't have the table the "
                           "program expected.")
    return names