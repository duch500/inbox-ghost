"""Zapis wyników: accounts.csv i report.html.

Wygląd i działanie raportu są w report_template.html. Tutaj wstawiamy do niego
dane. Raport jest jednym plikiem i niczego nie pobiera ani nie wysyła.
"""

import base64
import csv
import hashlib
import json
from pathlib import Path

from inbox_inventory.aggregate import STATUS_ORDER

CSV_NAME = "accounts.csv"
HTML_NAME = "report.html"
HTML_TEMPLATE = Path(__file__).with_name("report_template.html")

REQUESTS_DIR = Path(__file__).parent / "templates"
# Klucz używany w raporcie, opis, plik polski, plik angielski.
REQUESTS = (
    ("deletion", "usunięcie konta i danych", "usuniecie_konta.txt", "account_deletion.txt"),
    ("objection", "sprzeciw wobec marketingu", "sprzeciw_marketing.txt", "marketing_objection.txt"),
    ("access", "dostęp do danych", "dostep_do_danych.txt", "data_access.txt"),
    ("reminder", "ponaglenie", "ponaglenie.txt", "reminder.txt"),
)

SIGNAL_LABELS = {
    "closure": "zamknięcie konta",
    "registration": "rejestracja lub weryfikacja adresu",
    "password_reset": "reset hasła",
    "login_alert": "alert logowania",
    "login_code": "kod logowania",
    "payment": "faktura lub płatność",
    "newsletter": "newsletter",
    "mail": "zwykły mail",
}

COLUMNS = (
    "domena",
    "nazwa nadawcy",
    "status",
    "typy dowodów",
    "pierwszy ślad",
    "ostatni ślad",
    "liczba maili",
    "subskrypcja",
    "ostrzeżenia",
    "przykładowy temat",
)

# Ostatnie cztery to szerokie odpowiedniki, które arkusz może potraktować tak samo.
FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r", "＝", "＋", "－", "＠")


def write_csv(accounts, out_dir):
    """Zapisuje accounts.csv w katalogu wyników i zwraca ścieżkę.

    Poprzedni accounts.csv zostaje nadpisany. Średnik i BOM (utf-8-sig)
    sprawiają, że polski Excel poprawnie dzieli kolumny i pokazuje litery.
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / CSV_NAME
    with path.open("w", encoding="utf-8-sig", newline="") as output:
        writer = csv.writer(output, delimiter=";", quoting=csv.QUOTE_ALL)
        writer.writerow(COLUMNS)
        for account in accounts:
            writer.writerow([safe_cell(value) for value in account_row(account)])
    return path


def safe_cell(value):
    """Poprzedza apostrofem tekst, który arkusz uznałby za formułę."""
    text = str(value)
    if text.startswith(FORMULA_STARTS) or text.lstrip().startswith(FORMULA_STARTS):
        return "'" + text
    return text


def account_row(account):
    """Zamienia konto na wartości w kolejności COLUMNS."""
    return [
        account.domain,
        account.sender_name,
        account.status,
        ", ".join(SIGNAL_LABELS[name] for name in account.evidence),
        format_date(account.first_seen),
        format_date(account.last_seen),
        account.messages,
        format_subscription(account.subscription),
        ", ".join(account.warnings),
        account.sample_subject,
    ]


def format_date(date):
    """Zapisuje datę jako RRRR-MM-DD albo pusty tekst."""
    return date.strftime("%Y-%m-%d") if date else ""


def format_subscription(subscription):
    """Opisuje subskrypcję jednym zdaniem albo pustym tekstem."""
    if subscription is None:
        return ""
    last = format_date(subscription.last)
    return f"płatności: {subscription.payments}, ostatnia: {last}, cykl: {subscription.cycle}"


def load_requests(folder=REQUESTS_DIR):
    """Wczytuje szablony żądań w obu językach, bez zmiany treści."""
    return [
        {
            "key": key,
            "label": label,
            "pl": _read_request(folder / "pl" / polish),
            "en": _read_request(folder / "en" / english),
        }
        for key, label, polish, english in REQUESTS
    ]


def _read_request(path):
    """Dzieli szablon na temat (pierwsza linia po dwukropku) i treść."""
    first_line, _, body = path.read_text(encoding="utf-8").partition("\n")
    return {"subject": first_line.partition(": ")[2], "body": body.strip()}


def write_html(accounts, requests, created, out_dir):
    """Zapisuje report.html w katalogu wyników i zwraca ścieżkę."""
    data = {
        "created": format_date(created),
        "saved": "",
        # "report" to pełna lista, "actions" to pisma tworzone z raportu.
        "page": "report",
        "language": "pl",
        # Pusty motyw: jak w systemie.
        "theme": "",
        "statuses": STATUS_ORDER,
        "accounts": [account_data(account) for account in accounts],
        "templates": requests,
    }
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / HTML_NAME
    path.write_text(build_html(data), encoding="utf-8", newline="\n")
    return path


def account_data(account):
    """Zamienia konto na dane dla skryptu w raporcie."""
    return {
        "domain": account.domain,
        "name": account.sender_name,
        "status": account.status,
        "evidence": [SIGNAL_LABELS[name] for name in account.evidence],
        "first": format_date(account.first_seen),
        "last": format_date(account.last_seen),
        "messages": account.messages,
        "subscription": subscription_data(account.subscription),
        "warnings": account.warnings,
        "subject": account.sample_subject,
        # Uzupełnia ją użytkownik w raporcie.
        "decision": "",
    }


def subscription_data(subscription):
    """Zamienia subskrypcję na dane, bo opis tłumaczy skrypt w raporcie."""
    if subscription is None:
        return None
    return {
        "payments": subscription.payments,
        "last": format_date(subscription.last),
        "cycle": subscription.cycle,
    }


def build_html(data):
    """Wstawia do szablonu skrót skryptu i dane."""
    page = HTML_TEMPLATE.read_text(encoding="utf-8")
    page = page.replace("__SCRIPT_HASH__", script_hash(page))
    # Dane na końcu, żeby ich treść nie była już przeszukiwana.
    return page.replace("__DATA__", safe_json(data))


def safe_json(data):
    """Zapisuje JSON bez znaku "<", więc dane nie zamkną znacznika script."""
    return json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")


def script_hash(page):
    """Liczy skrót skryptu dla CSP: przeglądarka uruchomi tylko ten skrypt."""
    script = page.partition("<script>")[2].partition("</script>")[0]
    digest = hashlib.sha256(script.encode("utf-8")).digest()
    return "sha256-" + base64.b64encode(digest).decode("ascii")
