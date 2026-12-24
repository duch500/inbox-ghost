"""Uruchamianie z wiersza poleceń: python -m inbox_inventory.

Z plikiem MBOX i --out działa jak dawniej: tworzy raport HTML i CSV bez
internetu. Bez argumentów otwiera okno, a z nazwą polecenia je wykonuje.
"""

import argparse
import sys
from collections import Counter
from datetime import datetime, timezone

from inbox_inventory.aggregate import STATUS_ORDER, Inventory
from inbox_inventory.classify import RulesError, classify, is_own_message, load_rules
from inbox_inventory.reader import ReadStats, read_headers
from inbox_inventory.report import SIGNAL_LABELS, load_requests, write_csv, write_html


def parse_args(argv):
    """Czyta argumenty wiersza poleceń."""
    parser = argparse.ArgumentParser(
        prog="python -m inbox_inventory",
        description="Czyta nagłówki z pliku MBOX i tworzy listę domen, w których możesz mieć konto.",
    )
    parser.add_argument("mbox", help="plik MBOX z Google Takeout (tylko odczyt)")
    parser.add_argument(
        "--out",
        required=True,
        help="katalog na wyniki; istniejące accounts.csv i report.html zostaną nadpisane",
    )
    parser.add_argument(
        "--my-address",
        action="append",
        default=[],
        help="własny adres; wiadomości od niego są pomijane; można powtarzać",
    )
    return parser.parse_args(argv)


def scan(messages, rules, my_addresses, inventory):
    """Klasyfikuje wiadomości i dodaje je do inventory.

    Zwraca (licznik sygnałów, liczba pominiętych własnych wiadomości).
    """
    counts = Counter()
    own = 0
    for message in messages:
        if is_own_message(message, my_addresses):
            own += 1
            continue
        signals = classify(message, rules)
        counts.update(signals)
        inventory.add(message, signals)
    return counts, own


def print_stats(stats):
    """Wypisuje same liczby, bez adresów i tematów."""
    print(f"Wiadomości: {stats.messages}")
    print(f"Błędy kodowania: {stats.decode_errors}")
    print(f"Brakujące lub błędne daty: {stats.date_errors}")
    print(f"  w tym zastąpione datą z linii From: {stats.fallback_dates}")
    print(f"Wiadomości bez adresu nadawcy: {stats.missing_senders}")
    print(f"Pominięte linie 'From ' o innym formacie: {stats.rejected_separators}")
    print(f"Ucięte bloki nagłówków: {stats.truncated_headers}")


def print_signals(signals, own):
    """Wypisuje, ile wiadomości ma dany sygnał."""
    print(f"Pominięte własne wiadomości: {own}")
    print("Sygnały (wiadomość może mieć kilka):")
    for name, label in SIGNAL_LABELS.items():
        print(f"  {label}: {signals[name]}")


def print_accounts(accounts, skipped_free_mail):
    """Wypisuje, ile domen ma dany status."""
    print(f"Pominięte maile z domen darmowej poczty: {skipped_free_mail}")
    print(f"Domeny: {len(accounts)}")
    statuses = Counter(account.status for account in accounts)
    for status in STATUS_ORDER:
        print(f"  {status}: {statuses[status]}")


def main(argv=None):
    """Uruchamia skan, zapisuje wyniki i zwraca kod wyjścia (0 to powodzenie)."""
    args = parse_args(argv)
    stats = ReadStats()
    now = datetime.now(timezone.utc)
    try:
        requests = load_requests()
    except OSError as error:
        return fail(f"Nie można odczytać szablonów żądań: {error}")
    try:
        rules = load_rules()
        inventory = Inventory(rules, now)
        messages = read_headers(args.mbox, stats)
        signals, own = scan(messages, rules, args.my_address, inventory)
    except RulesError as error:
        return fail(f"Błąd w rules.json: {error}")
    except OSError as error:
        return fail(f"Nie można odczytać pliku: {error}")
    print_stats(stats)
    if stats.messages == 0:
        return fail("Nie znaleziono wiadomości. Czy to plik MBOX?")
    print_signals(signals, own)
    accounts = inventory.accounts()
    print_accounts(accounts, inventory.skipped_free_mail)
    try:
        paths = [
            write_csv(accounts, args.out),
            write_html(accounts, requests, now, args.out),
        ]
    except OSError as error:
        return fail(f"Nie można zapisać wyników: {error}")
    for path in paths:
        print(f"Zapisano: {path}")
    print("Te pliki zawierają dane wrażliwe. Nie wysyłaj ich i nie trzymaj w chmurze.")
    return 0


def uses_report(argv):
    """Rozpoznaje dawny sposób użycia: plik i katalog wyników."""
    return any(item == "--out" or item.startswith("--out=") for item in argv)


def start(argv):
    """Wybiera raport albo nową część programu.

    Część z oknem ładuje się dopiero tutaj, więc raport jej nie dotyka.
    """
    if uses_report(argv):
        return main(argv)
    from inbox_inventory.cli import main as run_command

    return run_command(argv)


def entry():
    """Punkt startowy polecenia inbox-ghost."""
    # Konsola bez polskich znaków pokaże "?", zamiast przerwać program.
    sys.stdout.reconfigure(errors="replace")
    sys.exit(start(sys.argv[1:]))


def fail(text):
    """Wypisuje błąd i zwraca kod 1."""
    print(text, file=sys.stderr)
    return 1


if __name__ == "__main__":
    entry()
