"""Tryb demo: wymyślona skrzynka, wymyślone firmy i udawany Gmail.

Służy do przeklikania programu. Niczego nie wysyła i nie łączy się z siecią,
a jego dane są w folderze tymczasowym, osobno od prawdziwych.
"""

import json
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from inbox_inventory.core import cases, companies, importing, store
from inbox_inventory.core.errors import AppError, DraftMissing, GmailRefused
from inbox_inventory.core.paths import Paths
from inbox_inventory.net import google
from inbox_inventory.net.services import Services, webbrowser

EMAIL = "jan.testowy@example.com"
COMPANY_COUNT = 520
FIRST = ("Zorza", "Klon", "Bursztyn", "Meduza", "Wiatrak", "Kasztan", "Lampart", "Mgła", "Orbita",
         "Pinezka", "Rubin", "Sowa", "Tulipan", "Żagiel")
SECOND = ("Moda", "Sport", "Podróże", "Sklep", "Bank", "Media", "Kursy", "Kino", "Ubezpieczenia",
          "Praca", "Zdrowie", "Gry", "Książki")
PLAIN = str.maketrans("ąćęłńóśźż", "acelnoszz")
SUBJECTS = (
    ("Potwierdź adres e-mail", ()),
    ("Nowości tego tygodnia", (("List-Unsubscribe", "<https://lista.example/x>"),)),
    ("Faktura za zamówienie", ()),
    ("Your verification code: 481516", ()),
    ("Reset hasła", ()),
    ("Spotkanie w czwartek", ()),
)


def firms():
    """Oddaje (domena, nazwa) wymyślonych firm."""
    for number in range(COMPANY_COUNT):
        first = FIRST[number % len(FIRST)]
        second = SECOND[(number // len(FIRST)) % len(SECOND)]
        name = f"{first} {second} {number + 1}"
        yield name.lower().translate(PLAIN).replace(" ", "-") + ".example", name


def mailbox(now):
    """Oddaje po kolei maile wymyślonej skrzynki jako bajty."""
    for number, (domain, name) in enumerate(firms()):
        for repeat in range(1 + number % 3):
            subject, extra = SUBJECTS[(number + repeat) % len(SUBJECTS)]
            date = now - timedelta(days=(number * 7 + repeat * 30) % 1500 + 1)
            if number % 40 == 39:
                extra += (("X-Gmail-Labels", "Spam"),)
            yield _message(f"{name} <kontakt@{domain}>", subject, date, extra)
    # Próba ataku: nazwa i temat udają HTML.
    yield _message('"<img src=x onerror=alert(1)>" <a@atak.example>',
                   "<script>alert(1)</script> Reset hasła", now, ())


def _message(sender, subject, date, extra):
    """Buduje jedną wiadomość w zapisie MBOX."""
    lines = [
        f"From 1@xxx {date.strftime('%a %b %d %H:%M:%S +0000 %Y')}",
        f"From: {sender}",
        f"To: {EMAIL}",
        f"Subject: {subject}",
        f"Date: {date.strftime('%d %b %Y %H:%M:%S +0000')}",
        *(f"{header}: {value}" for header, value in extra),
    ]
    return "\n".join(lines).encode("utf-8") + b"\n\nTresc\n\n"


def company_base():
    """Buduje wymyśloną bazę adresów: e-mail, formularz, inna domena albo brak."""
    records = []
    for number, (domain, name) in enumerate(firms()):
        kind = number % 10
        if kind in (7, 8):
            continue  # Tych firm nie ma w bazie: można poszukać na stronie.
        address = "iod@grupa-demo.example" if kind == 9 else f"iod@{domain}"
        records.append({
            "d": [domain], "n": name, "e": "" if kind == 6 else address,
            "f": f"https://{domain}/formularz" if kind == 6 else "", "m": "", "c": ["pl"], "k": [],
            "q": "verified", "s": f"https://{domain}/prywatnosc",
        })
    return {"source": "demo", "license": "", "date": "2026-01-15", "records": records}


class DemoGmail:
    """Udawany Gmail. Pamięta szkice tylko do zamknięcia programu."""

    drafts = {}
    logged_in = False

    def __init__(self):
        if not DemoGmail.logged_in:
            raise GmailRefused("error.not_logged_in")

    def ready(self):
        """Logowanie demo nie wygasa."""

    def address(self):
        """Zwraca wymyślony adres."""
        return EMAIL

    def create_draft(self, message):
        """Zapamiętuje szkic."""
        time.sleep(0.2)
        draft_id = f"demo{len(self.drafts) + 1}"
        self.drafts[draft_id] = message
        return draft_id

    def send_draft(self, draft_id):
        """Udaje wysyłkę. Co dziesiąty szkic udaje skasowany w Gmailu."""
        time.sleep(0.2)
        if draft_id.endswith("0"):
            raise DraftMissing("error.draft_missing")


def _login(_client, _open_browser, _stopped):
    """Udaje logowanie."""
    time.sleep(1)
    DemoGmail.logged_in = True


def _logout():
    """Udaje wylogowanie."""
    DemoGmail.logged_in = False
    return True


def _look_up_many(domains, stopped):
    """Udaje szukanie na stronach: dla co drugiej firmy znajduje adres."""
    for number, domain in enumerate(domains):
        if stopped():
            return
        time.sleep(0.05)
        if number % 2:
            yield domain, {"found": False, "reason": "no_address_on_page"}
        else:
            yield domain, {"found": True, "email": f"rodo@{domain}", "in_context": number % 4 == 0,
                           "url": f"https://{domain}/polityka"}


def _update_base(_paths):
    """Demo nie pobiera prawdziwej bazy."""
    raise AppError("error.base_download", reason="demo")


def services():
    """Zestaw udawanych działań sieciowych."""
    return Services(
        connect=DemoGmail, read_client=google.read_client_file, login=_login, logout=_logout,
        saved_client=lambda: None, look_up_many=_look_up_many, update_base=_update_base,
        open_browser=webbrowser.open, demo=True)


@contextmanager
def prepared():
    """Tworzy dane demo w folderze tymczasowym i sprząta po zakończeniu."""
    with tempfile.TemporaryDirectory(prefix="inbox-ghost-demo-", ignore_cleanup_errors=True) as name:
        folder = Path(name)
        now = datetime.now(timezone.utc)
        mbox = folder / "demo.mbox"
        with mbox.open("wb") as output:
            output.writelines(mailbox(now))
        client = {"installed": {"client_id": "demo.apps.googleusercontent.com",
                                "client_secret": "demo"}}
        (folder / "credentials-demo.json").write_text(json.dumps(client), encoding="utf-8")
        paths = Paths(folder / "dane").create()
        companies.write(paths.companies, company_base())
        base = companies.CompanyBase(json.loads(paths.companies.read_text(encoding="utf-8")))
        with store.opened(paths) as db, mbox.open("rb") as stream:
            store.set_setting(db, "email", EMAIL)
            importing.import_stream(db, stream, EMAIL)
            cases.refresh_contacts(db, base)
            _add_history(db, now)
        yield folder, paths, base


def _add_history(db, now):
    """Dodaje kilka dawnych pism, żeby było co śledzić."""
    known = [domain for domain, _ in list(firms())[:4]]
    for number, domain in enumerate(known):
        address = f"iod@{domain}"
        store.update(db, "companies", domain, decision="delete")
        row = store.company(db, domain)
        if domain == known[-1]:
            # Przykład pisma, przy którym zerwało się połączenie.
            store.save_letter(db, row, state="in_progress", template="deletion", address=address,
                              method="gmail")
            break
        sent = store.stamp(now - timedelta(days=40 - 10 * number))
        store.record_sent(db, row, address, template="deletion", sent_at=sent,
                          method="gmail")
