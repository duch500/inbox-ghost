"""Składanie pism z szablonów, wiadomość e-mail i linki do ręcznej wysyłki."""

import hashlib
import re
from email.message import EmailMessage
from email.utils import formataddr
from pathlib import Path
from string import Template
from urllib.parse import quote, urlencode

from inbox_inventory.core.errors import AppError

FOLDER = Path(__file__).with_name("letter_templates")
TEMPLATES = {"delete": ("deletion", "intermediary"), "limit": ("objection",)}
ALL_TEMPLATES = ("deletion", "intermediary", "objection")

BRANDS = {
    "pl": "Wniosek obejmuje także Państwa marki i serwisy: {}.",
    "en": "This request also covers your brands and services: {}.",
}
TEST_NOTE = {
    "pl": "TEST. Pismo próbne wysłane tylko na Twój adres. Żadna firma go nie dostała.",
    "en": "TEST. A trial letter sent only to your own address. No company received it.",
}

# Sam adres, bez nazwy, nawiasów i przecinków. Dzięki temu blokady sprawdzają
# dokładnie tę domenę, do której idzie pismo.
ADDRESS = re.compile(
    r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)+"
)
# Znaki sterujące, niewidoczne znaki odwracające kierunek tekstu i połówki par UTF-16.
CONTROL = re.compile(
    r"[\x00-\x1f\x7f-\x9f\u200b\u200e\u200f\u2028-\u202e\u2060-\u2069\ufeff\ud800-\udfff]")
# [[...]]: fragment rozszerzający wniosek. Pismo zawężone go pomija.
EXTENSION = re.compile(r"\[\[(.*?)\]\]", re.S)
# Adres lub link w zawężeniu to znak, że wkleiła się polityka prywatności.
QUOTED_POLICY = re.compile(r"\S@\S|https?://|\bwww\.", re.I)

# Dłuższy link przeglądarka albo system mogą uciąć. Windows i Chromium
# przyjmują mailto do około 2048 znaków. Dla Gmaila zostawiamy zapas.
MAILTO_LIMIT = 2000
GMAIL_LIMIT = 6000


def is_address(text):
    """Sprawdza, czy tekst jest jednym gołym adresem e-mail."""
    return len(text or "") <= 254 and bool(ADDRESS.fullmatch(text or ""))


def check_line(*values):
    """Odrzuca znaki sterujące, które mogłyby dopisać nagłówek wiadomości."""
    if any(CONTROL.search(value or "") for value in values):
        raise AppError("error.control_character")


def check_scope(text):
    """Zawężenie ma być własnym zdaniem użytkownika, bez adresów i linków."""
    check_line(text)
    if QUOTED_POLICY.search(text):
        raise AppError("error.scope_link")


def choose_template(company):
    """Zwraca szablon wynikający z decyzji albo wybrany przez użytkownika."""
    allowed = TEMPLATES.get(company["decision"], ())
    if company["template"] in allowed:
        return company["template"]
    return allowed[0] if allowed else ""


def choose_language(company, default="auto"):
    """Język pisma: wybrany dla firmy, ustawiony ogólnie albo dobrany po domenie."""
    for choice in (company["language"], default):
        if choice in ("pl", "en"):
            return choice
    return "pl" if company["domain"].endswith(".pl") else "en"


def fill(name, language, narrowed=False, **fields):
    """Wypełnia szablon i zwraca (temat, treść)."""
    text = (FOLDER / f"{name}_{language}.txt").read_text(encoding="utf-8")
    text = EXTENSION.sub("" if narrowed else r"\1", text)
    head, _, body = Template(text).substitute(**fields).partition("\n\n")
    subject = head.removeprefix("Subject: ").strip()
    return subject, re.sub(r"\n{3,}", "\n\n", body).strip() + "\n"


def compose(company, identity, default_language="auto"):
    """Składa pismo dla firmy. identity to (adres, imię i nazwisko)."""
    language = choose_language(company, default_language)
    extra = []
    if company["brands"]:
        extra.append(BRANDS[language].format(company["brands"]))
    if company["scope"]:
        extra.append(company["scope"])
    return fill(
        choose_template(company),
        language,
        narrowed=bool(company["scope"]),
        email=identity[0],
        full_name=identity[1],
        extra="\n" + "\n\n".join(extra) + "\n" if extra else "",
    )


def fingerprint(identity, subject, body):
    """Skrót treści pisma. Pozwala poznać, że szkic jest już nieaktualny."""
    text = "\0".join((*identity, subject, body))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def compose_reminder(company, sent_letter, identity, default_language="auto"):
    """Składa ponaglenie do wysłanego pisma."""
    subject = sent_letter["subject"] or compose_subject(company, sent_letter, default_language)
    return fill(
        "reminder",
        choose_language(company, default_language),
        subject=subject,
        sent_date=sent_letter["sent_at"][:10],
        email=identity[0],
        full_name=identity[1],
    )


def compose_subject(company, sent_letter, default_language):
    """Odtwarza temat pisma, gdy historia go nie zawiera."""
    language = choose_language(company, default_language)
    return fill(sent_letter["template"], language, email="", full_name="", extra="")[0]


def compose_test(identity, language):
    """Składa pismo próbne do samego użytkownika."""
    subject, body = fill(
        "deletion", language, email=identity[0], full_name=identity[1], extra=""
    )
    return f"TEST: {subject}", f"{TEST_NOTE[language]}\n\n{body}"


def build_message(identity, recipient, subject, body):
    """Buduje wiadomość do jednego odbiorcy, bez CC i BCC."""
    check_line(identity[0], identity[1], recipient, subject)
    if not is_address(recipient):
        raise AppError("error.bad_address")
    message = EmailMessage()
    message["From"] = formataddr((identity[1], identity[0]))
    message["To"] = recipient
    message["Subject"] = subject
    # 7 bitów: polskie znaki przejdą przez każdy serwer.
    message.set_content(body, cte="quoted-printable")
    return message


def gmail_link(recipient, subject, body):
    """Link otwierający gotową wiadomość w Gmailu. '' gdy byłby za długi."""
    query = urlencode(
        {"view": "cm", "fs": "1", "to": recipient, "su": subject, "body": body}, quote_via=quote
    )
    link = f"https://mail.google.com/mail/?{query}"
    return link if len(link) <= GMAIL_LIMIT else ""


def mailto_link(recipient, subject, body):
    """Link do programu pocztowego. '' gdy pismo zostałoby ucięte."""
    lines = body.replace("\n", "\r\n")
    # "?", "&" i "%" w adresie muszą być zakodowane, bo zmieniłyby link.
    link = f"mailto:{quote(recipient, safe='@+')}?subject={quote(subject)}&body={quote(lines)}"
    return link if len(link) <= MAILTO_LIMIT else ""
