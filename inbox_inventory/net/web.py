"""Szuka adresu do spraw prywatności na stronie firmy. Zwykły kod, bez AI.

Działa tylko po włączeniu przez użytkownika. Znaleziony adres jest propozycją,
którą trzeba zatwierdzić. Program nie zgaduje adresów.
"""

import html
import re
from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor, as_completed
from html.parser import HTMLParser
from urllib.parse import unquote, urljoin, urlsplit

from inbox_inventory.core.letters import is_address
from inbox_inventory.core.protection import address_domain, same_or_sub
from inbox_inventory.net.https import FetchError, fetch_page

CONTEXT = 300
MAX_POLICY_PAGES = 3
MAX_ADDRESSES = 200
MAX_LINK = 500
THREADS = 8
PRIVACY = re.compile(
    r"rodo|dane osobowe|danych osobowych|ochron\w* danych|\biod\b|inspektor|privacy|prywatno|"
    r"gdpr|data protection|\bdpo\b|personal data|datenschutz", re.I)
POLICY_LINK = re.compile(r"privacy|prywatno|rodo|gdpr|datenschutz|ochron\w*.danych|dane.osobowe", re.I)
# Ograniczone powtórzenia: strona firmy nie może zatrzymać programu długim ciągiem znaków.
EMAIL = re.compile(
    r"(?<![\w.%+-])[a-z0-9][a-z0-9._%+-]{0,63}@(?:[a-z0-9-]{1,63}\.){1,8}[a-z]{2,24}(?![\w-]|\.\w)",
    re.I)
PRIVACY_MAILBOX = re.compile(r"iod|dpo|rodo|gdpr|privacy|prywatno|daneosobowe|dane\.osobowe|datenschutz|odo", re.I)
IMAGE_ENDS = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp")
SKIPPED_TAGS = ("script", "style", "noscript", "template")


class PageText(HTMLParser):
    """Widoczny tekst strony, linki do polityki i położenie stopki."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.links, self.footers = [], [], []
        self.length = 0
        self._skip = 0
        self._footer = None
        self._depth = self._footer_start = 0
        self._link = None

    def _add(self, text):
        """Dodaje tekst i pamięta jego łączną długość."""
        self.parts.append(text)
        self.length += len(text)

    def handle_starttag(self, tag, attrs):
        """Zapamiętuje linki i dodaje adresy ukryte w atrybutach."""
        values = {name: (value or "")[:MAX_LINK] for name, value in attrs}
        if tag in SKIPPED_TAGS:
            self._skip += 1
        marks = f"{values.get('id', '')} {values.get('class', '')}".lower()
        if self._footer == tag:
            self._depth += 1
        elif self._footer is None and (tag == "footer" or "footer" in marks):
            self._footer, self._depth, self._footer_start = tag, 1, self.length
        href = values.get("href", "")
        if tag == "a" and href:
            self._link = [href, ""]
            self.links.append(self._link)
        hidden = values.get("data-cfemail", "")
        if "/cdn-cgi/l/email-protection#" in href:
            hidden = href.partition("#")[2]
        if hidden:
            self._add(f" {decode_cloudflare(hidden)} ")
        if href.lower().startswith("mailto:"):
            self._add(f" {normalize(unquote(href[7:].partition('?')[0]))} ")

    def handle_endtag(self, tag):
        """Zamyka pomijany znacznik, link i stopkę."""
        if tag in SKIPPED_TAGS and self._skip:
            self._skip -= 1
        if tag == "a":
            self._link = None
        if tag == self._footer:
            self._depth -= 1
            if self._depth == 0:
                self.footers.append((self._footer_start, self.length))
                self._footer = None

    def handle_data(self, data):
        """Dodaje widoczny tekst."""
        if self._skip:
            return
        self._add(normalize(data) + " ")
        if self._link is not None and len(self._link[1]) < 200:
            self._link[1] += data[:MAX_LINK]

    def close(self):
        """Niezamknięta stopka ciągnie się do końca strony."""
        super().close()
        if self._footer is not None:
            self.footers.append((self._footer_start, self.length))
            self._footer = None


def decode_cloudflare(text):
    """Odczytuje adres ukryty przez Cloudflare: pierwszy bajt to klucz XOR."""
    try:
        data = bytes.fromhex(text)
        return bytes(item ^ data[0] for item in data[1:]).decode("utf-8")
    except (ValueError, IndexError):
        return ""


def normalize(text):
    """Zamienia zapisy typu: iod [at] firma [dot] pl na zwykły adres."""
    # Najpierw pojedyncze spacje: dzięki temu wzorce nie cofają się po długich odstępach.
    text = " ".join(html.unescape(text).split())
    text = re.sub(r" ?[\[({] ?(?:at|małpa|malpa) ?[\])}] ?", "@", text, flags=re.I)
    return re.sub(r" ?[\[({] ?(?:dot|kropka) ?[\])}] ?", ".", text, flags=re.I)


def parse(source):
    """Zamienia HTML na PageText."""
    page = PageText()
    page.feed(source)
    page.close()
    return page


def find_addresses(source, domain):
    """Zwraca adresy ze strony, od najlepszego: [(adres, czy przy ochronie danych)]."""
    page = parse(source)
    text = "".join(page.parts)
    starts = [start for start, _ in page.footers]
    found = {}
    for number, match in enumerate(EMAIL.finditer(text)):
        if number >= MAX_ADDRESSES:
            break
        email = match.group().lower()
        if not is_address(email) or email.endswith(IMAGE_ENDS):
            continue
        around = text[max(0, match.start() - CONTEXT): match.end() + CONTEXT]
        last = bisect_right(starts, match.start()) - 1
        in_footer = last >= 0 and match.start() < page.footers[last][1]
        close = not in_footer and bool(PRIVACY.search(around.replace(match.group(), " ")))
        found[email] = found.get(email, False) or close

    return sorted(found.items(), key=lambda item: _rank(item[0], item[1], domain))


def _rank(email, close, domain):
    """Najpierw kontekst, potem nazwa skrzynki, potem domena firmy."""
    own = same_or_sub(address_domain(email), domain)
    return (not close, not PRIVACY_MAILBOX.search(email.partition("@")[0]), not own, email)


def policy_links(source, base_url, domain):
    """Zwraca linki do polityki prywatności w domenie firmy."""
    links = []
    for href, label in parse(source).links:
        try:
            url = urljoin(base_url, href).partition("#")[0]
            host = urlsplit(url).hostname
        except ValueError:
            continue
        if url.startswith("https://") and same_or_sub(host, domain) and url not in links:
            if POLICY_LINK.search(unquote(href)) or POLICY_LINK.search(label):
                links.append(url)
    return links[:MAX_POLICY_PAGES]


def look_up(domain, fetch=fetch_page):
    """Szuka adresu jednej firmy. Zwraca słownik z wynikiem albo powodem braku.

    Bierze pod uwagę tylko strony polityki prywatności, a nie adresy ze strony
    głównej: tam jest zwykle kontakt handlowy.
    """
    def allowed(host):
        return same_or_sub(host, domain)

    home = None
    for host in (domain, f"www.{domain}"):
        try:
            home = fetch(f"https://{host}/", allowed=allowed)
            break
        except FetchError as error:
            reason = str(error)
    if home is None:
        return {"found": False, "reason": reason}
    best = None
    for url in policy_links(home.text, home.url, domain):
        try:
            page = fetch(url, allowed=allowed)
        except FetchError:
            continue
        if page.content_type not in ("text/html", "application/xhtml+xml", "text/plain"):
            continue
        for email, close in find_addresses(page.text, domain)[:1]:
            candidate = (_rank(email, close, domain), email, page.url, close)
            best = min(best or candidate, candidate)
    if best is None:
        return {"found": False, "reason": "no_address_on_page"}
    return {"found": True, "email": best[1], "url": best[2], "in_context": best[3]}


def look_up_many(domains, fetch=fetch_page, stopped=lambda: False):
    """Sprawdza wiele firm naraz. Oddaje pary (domena, wynik) w miarę postępu."""
    def fetch_unless_stopped(url, allowed):
        if stopped():
            raise FetchError("stopped")
        return fetch(url, allowed=allowed)

    def one(domain):
        return look_up(domain, fetch_unless_stopped)

    with ThreadPoolExecutor(max_workers=THREADS) as pool:
        waiting = {pool.submit(one, domain): domain for domain in domains}
        for future in as_completed(waiting):
            try:
                yield waiting[future], future.result()
            except Exception as error:  # Dziwna strona nie przerywa reszty.
                yield waiting[future], {"found": False, "reason": type(error).__name__}
