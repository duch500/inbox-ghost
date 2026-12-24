"""Szkice, wysyłka i ponaglenia.

Stan trafia do bazy przed wywołaniem Gmaila i po nim. Gdy wynik jest nieznany,
pismo zostaje w stanie in_progress i czeka na decyzję człowieka, bo ponowienie
mogłoby wysłać je drugi raz.

Obiekt gmail ma metody: ready(), address(), create_draft(wiadomość) -> id
i send_draft(id). Testy i tryb demo podstawiają udawany.
"""

import random
from dataclasses import dataclass
from typing import Callable

from inbox_inventory.core import cases, letters, store
from inbox_inventory.core.errors import AppError, DraftMissing, GmailRefused
from inbox_inventory.core.lock import exclusive

TRIAL_LIMIT = 15
# Zalecany limit dobowy i najwyższy, jaki można ustawić. Gmail dopuszcza 500 maili
# na dobę, ale liczy też te, które użytkownik wysyła sam.
DAILY_LIMIT = 40
MAX_DAILY_LIMIT = 200
PAUSE = (30, 90)
UNLOCK_WORDS = ("WYSYŁAJ", "WYSYLAJ", "SEND")
UNLOCKED = "sending_unlocked"


@dataclass
class Job:
    """Wszystko, czego potrzebuje wysyłka poza samymi danymi.

    report(kod, **parametry) dostaje postęp, bez danych użytkownika.
    wait(sekundy) czeka i zwraca True, gdy użytkownik kazał przerwać.
    """

    db: object
    paths: object
    base: object
    connect: Callable
    report: Callable
    wait: Callable
    pause: Callable = random.uniform


def identity(db):
    """Zwraca (adres, podpis) albo błąd, gdy użytkownik ich nie podał."""
    email, name = store.get_setting(db, "email"), store.get_setting(db, "full_name")
    if not letters.is_address(email) or not name.strip():
        raise AppError("error.no_identity")
    letters.check_line(email, name)
    return email, name


def connect(job, who):
    """Łączy z Gmailem i sprawdza, czy zalogowane jest właściwe konto."""
    gmail = job.connect()
    if gmail.address().lower() != who[0].lower():
        raise GmailRefused("error.other_account")
    return gmail


def queue(db, base):
    """Firmy gotowe do wysłania: najpierw istniejące szkice, potem reszta."""
    context = cases.load_context(db, base)
    rows = db.execute("SELECT * FROM companies ORDER BY domain").fetchall()
    ready = [row for row in rows if cases.obstacle(context, row, for_sending=True) is None]
    return sorted(ready, key=lambda row: row["domain"] not in context.letters)


def _call(job, company, kind, refused_state, action):
    """Wywołuje Gmaila. Odmowa oznacza, że nic się nie stało; inny błąd: nie wiadomo."""
    try:
        return action()
    except DraftMissing:
        raise
    except GmailRefused as error:
        store.save_letter(job.db, company, kind, state=refused_state, error=error.code)
        raise
    except Exception as error:
        reason = error.code if isinstance(error, AppError) else type(error).__name__
        store.save_letter(job.db, company, kind, error=reason)
        raise AppError("error.unknown_result", domain=company["domain"]) from None


def _claim_new(job, domain, who, trial):
    """Sprawdza przeszkody i rezerwuje pismo jedną transakcją.

    Adres i treść pochodzą z tego samego odczytu co kontrola, więc pismo nie
    trafi na adres zmieniony w międzyczasie. Zwraca (firma, wiadomość, powód).
    """
    with store.transaction(job.db):
        context = cases.load_context(job.db, job.base)
        company = store.company(job.db, domain)
        reason = cases.obstacle(context, company)
        if reason:
            return company, None, reason
        address = context.contacts[domain]["email"]
        subject, body = letters.compose(company, who, context.language)
        message = letters.build_message(who, address, subject, body)
        store.save_letter(
            job.db, company, state="in_progress", address=address, subject=subject,
            template=letters.choose_template(company), method="gmail", trial=int(trial),
            content=letters.fingerprint(who, subject, body),
        )
    return company, message, None


def _create_draft(job, gmail, domain, who, trial):
    """Tworzy w Gmailu szkic pisma. Zwraca powód, gdy nie wolno, albo None."""
    # Odnowienie dostępu może trwać, więc jest przed kontrolą.
    gmail.ready()
    company, message, reason = _claim_new(job, domain, who, trial)
    if reason:
        return reason
    draft_id = _call(job, company, "first", "error", lambda: gmail.create_draft(message))
    store.save_letter(job.db, company, state="draft", draft_id=draft_id, error="")
    return None


def trial_room(db):
    """Ile próbnych szkiców można jeszcze utworzyć."""
    used = db.execute("SELECT COUNT(*) FROM letters WHERE trial = 1").fetchone()[0]
    return max(TRIAL_LIMIT - used, 0)


def create_trial(job):
    """Tworzy próbne szkice do przeczytania w Gmailu. Niczego nie wysyła."""
    with exclusive(job.paths):
        who = identity(job.db)
        context = cases.load_context(job.db, job.base)
        chosen = [
            row for row in queue(job.db, job.base) if row["domain"] not in context.letters
        ][: trial_room(job.db)]
        if not chosen:
            job.report("log.nothing_for_trial")
            return 0
        gmail = connect(job, who)
        created = 0
        for company in chosen:
            if job.wait(0):
                job.report("log.stopped")
                break
            # Dwie firmy z listy mogą mieć ten sam adres: druga zostanie pominięta.
            if _create_draft(job, gmail, company["domain"], who, trial=True):
                continue
            created += 1
            job.report("log.draft", domain=company["domain"])
        job.report("log.trial_done", count=created)
        return created


def is_unlocked(db):
    """Sprawdza, czy użytkownik odblokował wysyłkę."""
    return store.get_setting(db, UNLOCKED) == "1"


def unlock(db, word):
    """Odblokowuje wysyłkę po próbie i wpisaniu słowa."""
    trials = db.execute(
        "SELECT COUNT(*) FROM letters WHERE trial = 1 AND draft_id <> ''"
    ).fetchone()[0]
    if not trials:
        raise AppError("error.no_trial")
    if word.strip() not in UNLOCK_WORDS:
        raise AppError("error.wrong_word")
    store.set_setting(db, UNLOCKED, "1")


def check_number(value, low, high):
    """Zwraca liczbę całkowitą z zakresu albo zgłasza czytelny błąd."""
    text = str(value).strip()
    correct = type(value) in (int, str) and text.isascii() and text.isdigit() and len(text) <= 6
    if not correct or not low <= int(text) <= high:
        raise AppError("error.bad_number", min=low, max=high)
    return int(text)


def daily_limit(db):
    """Limit dobowy wybrany przez użytkownika; uszkodzony zapis oznacza zalecany."""
    try:
        return check_number(store.get_setting(db, "daily_limit", str(DAILY_LIMIT)), 1, MAX_DAILY_LIMIT)
    except AppError:
        return DAILY_LIMIT


def budget(db):
    """Ile pism można jeszcze wysłać w bieżącym oknie 24 godzin."""
    return max(daily_limit(db) - store.sent_last_day(db), 0)


def send(job, limit=None):
    """Wysyła kolejkę, najwyżej limit pism. Zwraca liczbę wysłanych."""
    with exclusive(job.paths):
        if not is_unlocked(job.db):
            raise AppError("error.locked")
        who = identity(job.db)
        waiting = [row["domain"] for row in queue(job.db, job.base)]
        room = budget(job.db) if limit is None else min(budget(job.db), limit)
        if not waiting or room <= 0:
            job.report("log.nothing_to_send" if not waiting else "log.daily_limit")
            return 0
        gmail = connect(job, who)
        sent = 0
        for domain in waiting:
            if sent >= room or budget(job.db) <= 0:
                break
            # Przerwa jest przed kontrolą, żeby kontrola była tuż przed wysyłką.
            if job.wait(job.pause(*PAUSE) if sent else 0):
                job.report("log.stopped")
                break
            sent += _send_one(job, gmail, domain, who)
        job.report("log.sent_total", count=sent)
        return sent


def _claim_draft(job, domain):
    """Ostatnia kontrola tuż przed wysłaniem szkicu, w jednej transakcji z zapisem."""
    with store.transaction(job.db):
        company = store.company(job.db, domain)
        context = cases.load_context(job.db, job.base)
        reason = cases.obstacle(context, company, for_sending=True)
        if not reason and not is_unlocked(job.db):
            reason = "locked"
        if not reason:
            store.save_letter(job.db, company, state="in_progress")
    return company, reason


def _send_one(job, gmail, domain, who):
    """Sprawdza wszystko od nowa i wysyła jedno pismo. Zwraca 1, gdy wyszło."""
    reason = None
    if store.letter(job.db, domain) is None:
        reason = _create_draft(job, gmail, domain, who, trial=False)
    if not reason:
        gmail.ready()
        company, reason = _claim_draft(job, domain)
    if reason:
        job.report("log.skipped", domain=domain, reason=reason)
        return 0
    letter = store.letter(job.db, domain)
    try:
        _call(job, company, "first", "draft", lambda: gmail.send_draft(letter["draft_id"]))
    except DraftMissing:
        # Skasowany albo wysłany ręcznie w Gmailu: rozstrzyga użytkownik.
        store.save_letter(job.db, company, state="draft_deleted")
        job.report("log.draft_deleted", domain=domain)
        return 0
    store.record_sent(job.db, company, letter["address"])
    job.report("log.sent", domain=domain)
    return 1


def reminders(db, base):
    """Firmy, dla których można przygotować ponaglenie."""
    context = cases.load_context(db, base)
    rows = db.execute("SELECT * FROM companies ORDER BY domain").fetchall()
    return [row for row in rows if cases.reminder_obstacle(context, row) is None]


def create_reminders(job):
    """Tworzy szkice ponagleń. Nigdy ich nie wysyła: robi to użytkownik w Gmailu."""
    with exclusive(job.paths):
        who = identity(job.db)
        chosen = reminders(job.db, job.base)
        if not chosen:
            job.report("log.no_reminders")
            return 0
        gmail = connect(job, who)
        created = 0
        for company in chosen:
            if job.wait(0):
                job.report("log.stopped")
                break
            gmail.ready()
            with store.transaction(job.db):
                company = store.company(job.db, company["domain"])
                context = cases.load_context(job.db, job.base)
                if cases.reminder_obstacle(context, company):
                    continue
                letter = context.letters[company["domain"]]
                subject, body = _reminder_text(job.db, company, letter, who)
                message = letters.build_message(who, letter["address"], subject, body)
                store.save_letter(
                    job.db, company, "reminder", state="in_progress", template="reminder",
                    address=letter["address"], subject=subject, method="gmail",
                )
            draft_id = _call(job, company, "reminder", "error", lambda: gmail.create_draft(message))
            store.save_letter(
                job.db, company, "reminder", state="draft", draft_id=draft_id, error=""
            )
            created += 1
            job.report("log.reminder_draft", domain=company["domain"])
        return created


def _reminder_text(db, company, letter, who):
    """Składa temat i treść ponaglenia."""
    language = store.get_setting(db, "letter_language")
    return letters.compose_reminder(company, letter, who, language)


def send_test(job, language="pl"):
    """Wysyła jedno pismo z dopiskiem TEST, wyłącznie na adres użytkownika.

    Nie wymaga odblokowania i nie zostawia śladu w historii firm.
    """
    who = identity(job.db)
    subject, body = letters.compose_test(who, language)
    message = letters.build_message(who, who[0], subject, body)
    gmail = connect(job, who)
    gmail.send_draft(gmail.create_draft(message))
    job.report("log.test_sent")


def preview(db, base, domain, kind="first"):
    """Zwraca pismo do pokazania i linki do ręcznej wysyłki. Niczego nie zmienia."""
    who = identity(db)
    company = store.company(db, domain)
    if kind == "reminder":
        letter = store.letter(db, domain)
        if letter is None:
            raise AppError("error.wrong_state", domain=domain)
        address = letter["address"]
        subject, body = _reminder_text(db, company, letter, who)
    else:
        if not letters.choose_template(company):
            raise AppError("obstacle.no_decision", domain=domain)
        contact = store.contact(db, domain)
        address = contact["email"] if contact else ""
        subject, body = letters.compose(company, who, store.get_setting(db, "letter_language"))
    return {"to": address, "subject": subject, "body": body}


def _manual_obstacle(context, company, kind, again):
    """Przeszkody ręcznej wysyłki. Ponowne otwarcie pomija tylko stan pisma."""
    if kind == "reminder":
        check = cases.reminder_content_obstacle if again else cases.reminder_obstacle
    else:
        check = cases.reopen_obstacle if again else cases.obstacle
    return check(context, company)


def open_manually(db, paths, base, domain, how, kind="first"):
    """Przygotowuje ręczną wysyłkę: how to gmail, mailto albo copy.

    Obowiązują te same przeszkody i limit co przy wysyłce automatycznej. Pismo
    dostaje stan opened, więc automat go nie wyśle, zanim użytkownik nie powie,
    co się stało. Pusty link oznacza, że pismo trzeba skopiować.
    """
    if how not in ("gmail", "mailto", "copy") or kind not in ("first", "reminder"):
        raise AppError("error.bad_value")
    with exclusive(paths):
        company = store.company(db, domain)
        context = cases.load_context(db, base)
        known = (context.letters if kind == "first" else context.reminders).get(domain)
        again = known is not None and known["state"] == "opened"
        reason = _manual_obstacle(context, company, kind, again)
        if reason:
            raise AppError(f"obstacle.{reason}", domain=domain)
        if not again and budget(db) <= 0:
            raise AppError("log.daily_limit")
        text = preview(db, base, domain, kind)
        template = letters.choose_template(company) if kind == "first" else "reminder"
        if known and known["address"] != text["to"]:
            raise AppError("obstacle.draft_outdated", domain=domain)
        letters.build_message(identity(db), text["to"], text["subject"], text["body"])
        store.save_letter(
            db, company, kind, state="opened", template=template, address=text["to"],
            subject=text["subject"], method="manual",
        )
    make = {"gmail": letters.gmail_link, "mailto": letters.mailto_link}.get(how)
    link = make(text["to"], text["subject"], text["body"]) if make else ""
    return {**text, "link": link}
