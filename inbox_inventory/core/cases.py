"""Decyzje, adresy, zatwierdzanie i powody, dla których pismo nie może wyjść.

Okno, wiersz poleceń i wysyłka pytają o przeszkody tę samą funkcję: obstacle().
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from inbox_inventory.core import companies, letters, protection, store
from inbox_inventory.core.errors import AppError

DECISIONS = ("", "delete", "limit", "keep", "junk")
WRITING = ("delete", "limit")
CHANNELS = ("email", "form", "letter", "none")
# Miesiąc na odpowiedź. 31 dni, żeby nie ponaglać za wcześnie.
DEADLINE = timedelta(days=31)
# Stany, z których można wrócić, bo pismo na pewno lub zdaniem użytkownika nie wyszło.
UNDOABLE = ("in_progress", "draft", "opened", "error", "draft_deleted")


@dataclass
class Context:
    """Stan całej bazy potrzebny do oceny przeszkód, wczytany jednym odczytem."""

    protected: set
    contacts: dict
    letters: dict
    reminders: dict
    roots: dict
    addresses: dict
    my_address: str
    full_name: str
    language: str
    base: companies.CompanyBase


def load_context(db, base):
    """Wczytuje świeży stan bazy."""
    rows = db.execute("SELECT * FROM letters").fetchall()
    context = Context(
        protected=protection.load_protected(db),
        contacts={row["domain"]: row for row in db.execute("SELECT * FROM contacts")},
        letters={row["domain"]: row for row in rows if row["kind"] == "first"},
        reminders={row["domain"]: row for row in rows if row["kind"] == "reminder"},
        roots={},
        addresses={},
        my_address=store.get_setting(db, "email"),
        full_name=store.get_setting(db, "full_name"),
        language=store.get_setting(db, "letter_language", "auto"),
        base=base,
    )
    # Tylko odmowa Gmaila daje pewność, że pismo nie dotarło. Szkic, którego nie
    # ma w Gmailu, użytkownik mógł wysłać tam sam, więc nadal blokuje.
    active = [row for row in rows if row["state"] != "error"]
    for row in active + db.execute("SELECT * FROM send_log").fetchall():
        context.roots.setdefault(row["root"], set()).add(row["domain"])
        if row["address"]:
            context.addresses.setdefault(row["address"].lower(), set()).add(row["domain"])
    return context


def risk(context, company):
    """Zwraca powód ostrożności przy tej firmie albo ''."""
    record = context.base.find(company["domain"])
    return protection.risk(
        company["domain"],
        company["name"],
        store.from_json(company["evidence"]),
        record["k"] if record else (),
        context.my_address,
    )


def approved(contact):
    """Zatwierdzenie dotyczy konkretnego adresu: zmiana adresu je unieważnia."""
    return bool(contact and contact["email"]) and contact["approved_email"] == contact["email"]


def written_elsewhere(context, company, address):
    """Sprawdza, czy ta firma lub ten adres dostały już pismo pod inną domeną."""
    domain = company["domain"]
    if context.roots.get(company["root"], set()) - {domain}:
        return True
    used = context.addresses.get(address.lower(), set())
    if used - {domain}:
        return True
    # Ta sama firma po zwrocie: nowe pismo tylko na inny adres.
    return domain in used and domain not in context.letters


def content_obstacle(context, company):
    """Przeszkody niezależne od zatwierdzenia i stanu pisma."""
    if company["decision"] == "keep":
        return "protected"
    if company["decision"] not in WRITING:
        return "no_decision"
    contact = context.contacts.get(company["domain"])
    email = contact["email"] if contact else ""
    if protection.blocked_by(
        context.protected, company["domain"], protection.address_domain(email)
    ):
        return "protected"
    if contact and contact["channel"] in ("form", "letter"):
        return "other_channel"
    if not contact or contact["channel"] != "email" or not email:
        return "no_address"
    if not letters.is_address(email):
        return "bad_address"
    if email.lower() == context.my_address.lower():
        return "own_address"
    if written_elsewhere(context, company, email):
        return "already_written"
    if company["todo"] and not company["todo_done"]:
        return "todo"
    if risk(context, company) and not company["checked"]:
        return "check_first"
    return None


def obstacle(context, company, for_sending=False):
    """Zwraca kod powodu, dla którego nie wolno utworzyć szkicu, albo None.

    for_sending=True dopuszcza istniejący szkic, o ile nic się nie zmieniło.
    """
    letter = context.letters.get(company["domain"])
    if letter and not (for_sending and letter["state"] == "draft"):
        return f"state_{letter['state']}"
    reason = content_obstacle(context, company)
    if reason:
        return reason
    contact = context.contacts[company["domain"]]
    if not approved(contact):
        return "not_approved"
    if letter and _outdated(context, company, contact, letter):
        return "draft_outdated"
    return None


def _outdated(context, company, contact, letter):
    """Sprawdza, czy po utworzeniu szkicu zmieniły się dane, z których powstał.

    Poprawki zrobione w Gmailu są w porządku: porównujemy dane programu.
    """
    if not letter["draft_id"] or letter["address"] != contact["email"]:
        return True
    if letter["template"] != letters.choose_template(company):
        return True
    if not letter["content"]:
        return False  # Szkic z wcześniejszej wersji programu nie ma skrótu.
    identity = (context.my_address, context.full_name)
    text = letters.compose(company, identity, context.language)
    return letter["content"] != letters.fingerprint(identity, *text)


def reopen_obstacle(context, company):
    """Przeszkody dla pisma już otwartego ręcznie: wszystkie poza jego stanem."""
    reason = content_obstacle(context, company)
    if not reason and not approved(context.contacts[company["domain"]]):
        reason = "not_approved"
    return reason


def single_only(context, company):
    """Powody, dla których adres trzeba zatwierdzić pojedynczo."""
    contact = context.contacts.get(company["domain"])
    reasons = []
    if risk(context, company):
        reasons.append("risk")
    if company["todo"]:
        reasons.append("todo")
    if company["scope"]:
        reasons.append("scope")
    if {"suspicious", "spam", "odd_domain"} & set(store.from_json(company["warnings"])):
        reasons.append("suspicious")
    if contact:
        domain = protection.address_domain(contact["email"])
        if not related(domain, company["domain"]):
            reasons.append("other_domain")
        if contact["quality"] in ("scraped", "out_of_context"):
            reasons.append("weak_source")
    return reasons


def related(first, second):
    """Ta sama domena albo jedna jest subdomeną drugiej."""
    return protection.same_or_sub(first, second) or protection.same_or_sub(second, first)


def decide(db, changes):
    """Zapisuje decyzje {domena: decyzja}. Zwraca poprzednie, żeby dało się cofnąć."""
    if any(value not in DECISIONS for value in changes.values()):
        raise AppError("error.bad_value")
    previous = {}
    with store.transaction(db):
        for domain, decision in changes.items():
            previous[domain] = store.company(db, domain)["decision"]
            store.update(db, "companies", domain, decision=decision)
    return previous


def set_options(db, domain, **options):
    """Zapisuje opcje pisma jednej firmy po sprawdzeniu wartości."""
    company = store.company(db, domain)
    allowed = {"template", "language", "scope", "brands", "todo", "todo_done", "checked"}
    if set(options) - allowed:
        raise AppError("error.bad_value")
    if options.get("template", "") not in ("", *letters.ALL_TEMPLATES):
        raise AppError("error.bad_value")
    if options.get("language", "") not in ("", "pl", "en"):
        raise AppError("error.bad_value")
    for name in ("scope", "brands", "todo"):
        if name in options:
            options[name] = str(options[name]).strip()[:500]
            letters.check_line(options[name])
    if "scope" in options:
        letters.check_scope(options["scope"])
    if options.get("todo", company["todo"]) != company["todo"]:
        options["todo_done"] = 0
    for name in ("todo_done", "checked"):
        if name in options:
            options[name] = int(bool(options[name]))
    if options:
        store.update(db, "companies", domain, **options)


def set_contact(db, domain, channel, email="", url="", source="user", quality="", date=None):
    """Zapisuje kontakt firmy. Zmieniony adres traci zatwierdzenie."""
    store.company(db, domain)
    email, url = email.strip(), url.strip()
    letters.check_line(url)
    if channel not in CHANNELS:
        raise AppError("error.bad_value")
    if channel == "email" and not letters.is_address(email):
        raise AppError("error.bad_address")
    if url and not _is_web_page(url):
        raise AppError("error.bad_url")
    if channel != "email":
        email = ""
    db.execute(
        "INSERT INTO contacts (domain, channel, email, url, source, source_date, quality)"
        " VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (domain) DO UPDATE SET channel ="
        " excluded.channel, email = excluded.email, url = excluded.url, source = excluded.source,"
        " source_date = excluded.source_date, quality = excluded.quality,"
        " approved_email = CASE WHEN email = excluded.email THEN approved_email ELSE '' END",
        (domain, channel, email, url, source, date or store.now()[:10], quality),
    )


def _is_web_page(url):
    """Dopuszcza zwykły adres strony, bez javascript: i podobnych."""
    try:
        parts = urlsplit(url)
        return len(url) <= 2000 and parts.scheme in ("http", "https") and bool(parts.hostname)
    except ValueError:
        return False


def approve(db, base, domains, batch):
    """Zatwierdza adresy. Grupowo tylko te bez powodów do ostrożności.

    domains to {domena: adres widziany przez użytkownika}: gdy adres zmienił się
    w międzyczasie, zatwierdzenie nie powstaje. Zwraca (zatwierdzone, pominięte).
    """
    done, skipped = [], {}
    with store.transaction(db):
        context = load_context(db, base)
        for domain, seen in domains.items():
            company = store.company(db, domain)
            contact = context.contacts.get(domain)
            letter = context.letters.get(domain)
            reason = f"state_{letter['state']}" if letter else content_obstacle(context, company)
            if not reason and contact["email"] != seen:
                reason = "address_changed"
            if not reason and batch and single_only(context, company):
                reason = "single_only"
            if reason:
                skipped[domain] = reason
                continue
            store.update(
                db, "contacts", domain, approved_email=contact["email"], approved_at=store.now()
            )
            done.append(domain)
    return done, skipped


def unapprove(db, domains):
    """Cofa zatwierdzenie adresów."""
    with store.transaction(db):
        for domain in domains:
            store.update(db, "contacts", domain, approved_email="", approved_at="")


def refresh_contacts(db, base):
    """Uzupełnia adresy z bazy Datenanfragen. Nie zmienia wpisów użytkownika.

    Firm, do których pismo już powstało, też nie rusza: zapis ma zostać spójny.
    """
    changed = 0
    query = (
        "SELECT c.domain, k.source, k.email, k.url, k.channel FROM companies c"
        " LEFT JOIN contacts k USING (domain)"
        " WHERE NOT EXISTS (SELECT 1 FROM letters l WHERE l.domain = c.domain)"
        " AND COALESCE(k.source, '') <> 'user'"
    )
    with store.transaction(db):
        for row in db.execute(query).fetchall():
            record = base.find(row["domain"])
            if record is None:
                continue
            fields = base.contact(record)
            if fields["channel"] != "email" and row["source"] == "website":
                continue
            set_contact(db, row["domain"], source="datenanfragen", date=base.date, **fields)
            changed += 1
    return changed


def lookup_candidates(db):
    """Firmy bez adresu i pisma, dla których warto poszukać adresu na stronie.

    Gdy wiadomo, że firma przyjmuje wnioski przez formularz, nie szukamy e-maila.
    """
    query = (
        "SELECT c.domain FROM companies c LEFT JOIN contacts k USING (domain)"
        " WHERE c.decision IN ('delete', 'limit') AND COALESCE(k.email, '') = ''"
        " AND COALESCE(k.source, '') <> 'user' AND COALESCE(k.channel, '') <> 'form'"
        " AND NOT EXISTS (SELECT 1 FROM letters l WHERE l.domain = c.domain) ORDER BY c.domain"
    )
    return [row["domain"] for row in db.execute(query)]


def apply_lookup(db, domain, result):
    """Zapisuje adres znaleziony na stronie jako propozycję bez zatwierdzenia."""
    if not result["found"] or domain not in lookup_candidates(db):
        return False
    quality = "verified" if result["in_context"] else "out_of_context"
    set_contact(db, domain, "email", result["email"], result["url"], "website", quality)
    return True


def mark(db, base, domain, what):
    """Zapisuje, co użytkownik zrobił z pismem albo czego się dowiedział."""
    company = store.company(db, domain)
    letter, reminder = store.letter(db, domain), store.letter(db, domain, "reminder")
    state = letter["state"] if letter else ""
    if what == "sent":
        _mark_sent(db, base, company, letter)
    elif what == "undo" and state in UNDOABLE:
        db.execute("DELETE FROM letters WHERE domain = ? AND kind = 'first'", (domain,))
    elif what in ("replied", "bounced", "closed") and state in ("sent", "replied", "bounced"):
        store.save_letter(db, company, state=what)
    elif what == "reopen" and state in ("replied", "bounced", "closed"):
        store.save_letter(db, company, state="sent")
    elif what == "retry" and state == "bounced":
        # Adres zostaje w dzienniku, więc nowe pismo może iść tylko na inny.
        db.execute("DELETE FROM letters WHERE domain = ?", (domain,))
        store.update(db, "contacts", domain, approved_email="")
    elif what == "reminder_sent" and reminder and reminder["state"] in ("draft", "opened", "in_progress"):
        store.record_sent(db, company, letter["address"], "reminder")
    elif what == "reminder_undo" and reminder and reminder["state"] in UNDOABLE:
        db.execute("DELETE FROM letters WHERE domain = ? AND kind = 'reminder'", (domain,))
    else:
        raise AppError("error.wrong_state", domain=domain)


def _mark_sent(db, base, company, letter):
    """Zapisuje pismo, które użytkownik wysłał sam."""
    domain = company["domain"]
    if letter:
        if letter["state"] not in UNDOABLE:
            raise AppError("error.wrong_state", domain=domain)
        store.record_sent(db, company, letter["address"])
        return
    reason = obstacle(load_context(db, base), company)
    # Formularz i list też liczą się jako wysłane pismo.
    if reason not in (None, "other_channel"):
        raise AppError(f"obstacle.{reason}", domain=domain)
    contact = store.contact(db, domain)
    store.record_sent(
        db, company, contact["email"], template=letters.choose_template(company), method="manual"
    )


def is_overdue(letter, moment=None):
    """Sprawdza, czy minął miesiąc bez odpowiedzi."""
    limit = store.stamp((moment or datetime.now(timezone.utc)) - DEADLINE)
    return letter["state"] == "sent" and letter["sent_at"] < limit


def reminder_obstacle(context, company):
    """Powód, dla którego nie wolno przygotować ponaglenia, albo None."""
    domain = company["domain"]
    letter = context.letters.get(domain)
    if not letter or not is_overdue(letter):
        return "not_overdue"
    if domain in context.reminders:
        return "already_reminded"
    return reminder_content_obstacle(context, company)


def reminder_content_obstacle(context, company):
    """Przeszkody dla ponaglenia niezależne od jego stanu."""
    letter = context.letters.get(company["domain"])
    if not letter or letter["state"] != "sent":
        return "not_overdue"
    if company["decision"] not in WRITING:
        return "no_decision"
    if not letters.is_address(letter["address"]):
        return "no_address"
    if protection.blocked_by(
        context.protected, company["domain"], protection.address_domain(letter["address"])
    ):
        return "protected"
    return None


def protect_domain(db, domain, add=True):
    """Dopisuje domenę do listy "nie ruszaj" albo ją usuwa."""
    domain = protection.ascii_domain(domain.strip().lower().rstrip("."))
    if not letters.is_address(f"a@{domain}"):
        raise AppError("error.bad_domain")
    if add:
        db.execute("INSERT OR IGNORE INTO protected VALUES (?)", (domain,))
    else:
        db.execute("DELETE FROM protected WHERE domain = ?", (domain,))
