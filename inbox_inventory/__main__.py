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
from inbox_inventory.core.texts import system_language
from inbox_inventory.reader import ReadStats, read_headers
from inbox_inventory.report import SIGNAL_LABELS, load_requests, write_csv, write_html

SIGNALS_EN = {
    "closure": "account closure",
    "registration": "registration or address verification",
    "password_reset": "password reset",
    "login_alert": "login alert",
    "login_code": "login code",
    "payment": "invoice or payment",
    "newsletter": "newsletter",
    "mail": "ordinary email",
}
# W kolejności STATUS_ORDER.
STATUSES_EN = ("probably active", "uncertain", "only marketing or messages", "probably deleted")


def choose(polish, english):
    """Wybiera tekst w języku systemu."""
    return polish if system_language() == "pl" else english


def parse_args(argv):
    """Czyta argumenty wiersza poleceń."""
    parser = argparse.ArgumentParser(
        prog="python -m inbox_inventory",
        description="Czyta nagłówki z pliku MBOX i tworzy listę domen, w których możesz mieć konto. / "
             "Reads headers from an MBOX file and lists domains where you may have an account.",
    )
    parser.add_argument("mbox", help="plik MBOX z Google Takeout (tylko odczyt) / "
             "MBOX file from Google Takeout (read only)")
    parser.add_argument(
        "--out",
        required=True,
        help="katalog na wyniki; istniejące accounts.csv i report.html zostaną nadpisane / "
             "results folder; existing accounts.csv and report.html are overwritten",
    )
    parser.add_argument(
        "--my-address",
        action="append",
        default=[],
        help="własny adres; wiadomości od niego są pomijane; można powtarzać / "
             "your own address; its messages are skipped; can be repeated",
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
    print(choose("Wiadomości: ", "Messages: ") + str(stats.messages))
    print(choose("Błędy kodowania: ", "Encoding errors: ") + str(stats.decode_errors))
    print(choose("Brakujące lub błędne daty: ",
                 "Missing or invalid dates: ") + str(stats.date_errors))
    print(choose("  w tym zastąpione datą z linii From: ",
                 "  replaced with the date from the From line: ") + str(stats.fallback_dates))
    print(choose("Wiadomości bez adresu nadawcy: ",
                 "Messages without a sender address: ") + str(stats.missing_senders))
    print(choose("Pominięte linie 'From ' o innym formacie: ",
                 "Skipped 'From ' lines in another format: ") + str(stats.rejected_separators))
    print(choose("Ucięte bloki nagłówków: ",
                 "Truncated header blocks: ") + str(stats.truncated_headers))


def print_signals(signals, own):
    """Wypisuje, ile wiadomości ma dany sygnał."""
    print(choose("Pominięte własne wiadomości: ", "Skipped own messages: ") + str(own))
    print(choose("Sygnały (wiadomość może mieć kilka):", "Signals (a message can have several):"))
    for name, label in SIGNAL_LABELS.items():
        print(f"  {choose(label, SIGNALS_EN[name])}: {signals[name]}")


def print_accounts(accounts, skipped_free_mail):
    """Wypisuje, ile domen ma dany status."""
    print(choose("Pominięte maile z domen darmowej poczty: ",
                 "Skipped messages from free mail domains: ") + str(skipped_free_mail))
    print(choose("Domeny: ", "Domains: ") + str(len(accounts)))
    statuses = Counter(account.status for account in accounts)
    for status, english in zip(STATUS_ORDER, STATUSES_EN):
        print(f"  {choose(status, english)}: {statuses[status]}")


def main(argv=None):
    """Uruchamia skan, zapisuje wyniki i zwraca kod wyjścia (0 to powodzenie)."""
    args = parse_args(argv)
    stats = ReadStats()
    now = datetime.now(timezone.utc)
    try:
        requests = load_requests()
    except OSError as error:
        return fail(choose("Nie można odczytać szablonów żądań: ",
                           "Cannot read the request templates: ") + str(error))
    try:
        rules = load_rules()
        inventory = Inventory(rules, now)
        messages = read_headers(args.mbox, stats)
        signals, own = scan(messages, rules, args.my_address, inventory)
    except RulesError as error:
        return fail(choose("Błąd w rules.json: ", "Error in rules.json: ") + str(error))
    except OSError as error:
        return fail(choose("Nie można odczytać pliku: ", "Cannot read the file: ") + str(error))
    print_stats(stats)
    if stats.messages == 0:
        return fail(choose("Nie znaleziono wiadomości. Czy to plik MBOX?",
                           "No messages found. Is this an MBOX file?"))
    print_signals(signals, own)
    accounts = inventory.accounts()
    print_accounts(accounts, inventory.skipped_free_mail)
    try:
        paths = [
            write_csv(accounts, args.out),
            write_html(accounts, requests, now, args.out),
        ]
    except OSError as error:
        return fail(choose("Nie można zapisać wyników: ", "Cannot save the results: ") + str(error))
    for path in paths:
        print(choose("Zapisano: ", "Saved: ") + str(path))
    print(choose("Te pliki zawierają dane wrażliwe. Nie wysyłaj ich i nie trzymaj w chmurze.",
                 "These files contain sensitive data. Do not send them or keep them in the cloud."))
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
