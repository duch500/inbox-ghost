"""Generator syntetycznego MBOX. Wszystkie osoby, firmy i adresy są zmyślone.

Zapis przykładowego pliku (sample_mbox + accounts_mbox): python tests/synthetic_mbox.py <plik.mbox>
"""

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

SEPARATOR = b"From 1000000000000000001@xxx Mon Jan 06 04:49:45 +0000 2020"
DEFAULT_HEADERS = {
    "From": "Sklep <kontakt@example.com>",
    "To": "ja@example.org",
    "Subject": "Test",
    "Date": "Sat, 04 Jan 2020 12:00:00 +0100",
}


def build_message(body=b"Tresc", separator=SEPARATOR, extra=(), **changes):
    """Buduje jedną wiadomość jako bajty.

    changes podmienia nagłówki domyślne (None usuwa nagłówek),
    extra to lista dodatkowych par (nazwa, wartość).
    """
    headers = {**DEFAULT_HEADERS, **changes}
    pairs = [(k, v) for k, v in headers.items() if v is not None]
    lines = [separator]
    for name, value in pairs + list(extra):
        raw = value if isinstance(value, bytes) else value.encode("utf-8")
        lines.append(name.encode("ascii") + b": " + raw)
    return b"\n".join(lines) + b"\n\n" + body + b"\n\n"


def sample_mbox():
    """Zwraca przykładowy plik.

    Oczekiwane liczniki: 6 wiadomości, 1 błąd kodowania, 2 błędy dat
    (obie zastąpione), 1 brak nadawcy, 1 pominięta linia 'From '.
    Sygnały: 1 rejestracja, 1 newsletter, 4 zwykłe maile.
    """
    return b"".join(
        [
            build_message(Subject="=?UTF-8?Q?Potwierd=C5=BA_adres_e-mail?="),
            build_message(
                From="Biuletyn <news@example.pl>",
                extra=[
                    ("List-Unsubscribe", "<https://example.pl/wypisz>"),
                    ("X-Gmail-Labels", "=?UTF-8?Q?Odebrane,Wa=C5=BCne?="),
                ],
            ),
            build_message(Subject="=?nieznane?B?YWJj?="),
            build_message(Date="to nie jest data"),
            build_message(Date=None, body=b"From now on nic sie nie zmienia"),
            build_message(From=None),
        ]
    )


def accounts_mbox(now):
    """Zwraca 7 wiadomości z datami liczonymi od now.

    Oczekiwane: sklep.test aktywne z płatnością miesięczną, dawne.test
    usunięte, bank.test bez dowodów (podrobiony mail w Spamie).
    """
    def mail(days_ago, sender, subject, extra=()):
        date = (now - timedelta(days=days_ago)).strftime("%d %b %Y %H:%M:%S +0000")
        return build_message(From=sender, Subject=subject, Date=date, extra=extra)

    fake = [
        ("X-Gmail-Labels", "Spam"),
        ("Authentication-Results", "mx.google.com; spf=softfail; dmarc=fail"),
    ]
    return b"".join(
        [
            mail(70, "Sklep Test <faktury@sklep.test>", "Faktura 1111/A"),
            mail(40, "Sklep Test <faktury@sklep.test>", "Faktura 2222/A"),
            mail(10, "Sklep Test <faktury@mail.sklep.test>", "Faktura 3333/A"),
            mail(5, "Sklep Test <kod@sklep.test>", "123 456 to kod weryfikacyjny"),
            mail(900, "Dawne <info@dawne.test>", "Dziękujemy za rejestrację"),
            mail(300, "Dawne <info@dawne.test>", "Twoje konto zostało usunięte"),
            mail(3, "Bank <alert@bank.test>", "Reset hasła", fake),
        ]
    )


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Podaj ścieżkę pliku do utworzenia.")
    # Tryb "x": nie nadpisze istniejącego pliku.
    with Path(sys.argv[1]).open("xb") as output:
        output.write(sample_mbox() + accounts_mbox(datetime.now(timezone.utc)))
