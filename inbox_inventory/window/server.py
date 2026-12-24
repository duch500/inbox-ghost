"""Lokalny serwer okna, dostępny tylko z tego komputera.

Ochrona: adres 127.0.0.1 i losowy port, jednorazowy sekret w linku startowym,
ciasteczko sesji, dokładna kontrola Host i Origin, nagłówek CSRF i ścisłe CSP.
"""

import json
import secrets
import threading
import time
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from inbox_inventory.core import texts
from inbox_inventory.core.errors import AppError
from inbox_inventory.net.https import ExclusivePort

FOLDER = Path(__file__).parent
FILES = {
    "/": (FOLDER / "index.html", "text/html; charset=utf-8"),
    "/app.js": (FOLDER / "app.js", "text/javascript; charset=utf-8"),
    "/app.css": (FOLDER / "app.css", "text/css; charset=utf-8"),
    "/texts.json": (texts.FILE, "application/json; charset=utf-8"),
}
MAX_JSON = 2_000_000
MAX_SKIPPED = 4 * MAX_JSON
# Uśpione karty przeglądarki milczą długo, dlatego czekamy godzinę.
IDLE_SECONDS = 3600
SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
        "form-action 'none'; base-uri 'none'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Cache-Control": "no-store",
}


class Window(ExclusivePort, ThreadingHTTPServer):
    """Serwer jednego okna z sekretami tej sesji."""

    daemon_threads = True

    def __init__(self, api):
        super().__init__(("127.0.0.1", 0), Handler)
        self.api = api
        self.start_token = secrets.token_urlsafe(32)
        self.session = secrets.token_urlsafe(32)
        self.csrf = secrets.token_urlsafe(32)
        self.host = f"127.0.0.1:{self.server_port}"
        # Ciasteczka nie rozróżniają portów, więc port jest w nazwie.
        self.cookie = f"inbox_ghost_{self.server_port}"
        self.last_seen = time.monotonic()
        self._token_lock = threading.Lock()

    def start_url(self):
        """Link startowy. Działa raz."""
        return f"http://{self.host}/start?token={self.start_token}"

    def use_token(self, token):
        """Przyjmuje sekret startowy tylko jeden raz."""
        with self._token_lock:
            if self.start_token and secrets.compare_digest(
                    token.encode(), self.start_token.encode()):
                self.start_token = ""
                return True
        return False

    def run(self):
        """Działa do zamknięcia programu albo godziny bez otwartego okna."""
        threading.Thread(target=self.serve_forever, daemon=True).start()
        while not self.api.finished:
            time.sleep(0.3)
            if self.api.job.running:
                self.last_seen = time.monotonic()
            if time.monotonic() - self.last_seen > IDLE_SECONDS:
                break
        time.sleep(0.5)  # Ostatnia odpowiedź musi dotrzeć do okna.
        self.shutdown()
        self.server_close()

    def handle_error(self, request, client_address):
        """Zerwane połączenie z przeglądarką nie jest błędem programu."""


class Handler(BaseHTTPRequestHandler):
    """Obsługuje jedno zapytanie z przeglądarki."""

    server_version = "inbox-ghost"
    sys_version = ""
    timeout = 60

    def log_message(self, *_args):
        """Nie wypisuje zapytań: link startowy zawiera sekret."""

    def do_GET(self):
        """Oddaje start i pliki okna."""
        if not self._good_host():
            return self._refuse(403)
        parts = urlsplit(self.path)
        if parts.path == "/start":
            return self._start(parse_qs(parts.query).get("token", [""])[0])
        if parts.path not in FILES:
            return self._refuse(404)
        if not self._has_session():
            return self._refuse(403)
        path, content_type = FILES[parts.path]
        body = path.read_bytes()
        if parts.path == "/":
            body = body.replace(b"__CSRF__", self.server.csrf.encode("ascii"))
        return self._send(200, body, content_type)

    def do_POST(self):
        """Wykonuje działanie okna."""
        if not (self._good_host() and self._good_origin() and self._has_session()
                and self._same(self.headers.get("X-CSRF", ""), self.server.csrf)):
            return self._refuse(403)
        self.server.last_seen = time.monotonic()
        try:
            size = int(self.headers.get("Content-Length", ""))
        except ValueError:
            return self._refuse(411)
        if size < 0 or self.headers.get("Transfer-Encoding"):
            return self._refuse(400)
        if self.path == "/import":
            return self._import(size)
        if not self.path.startswith("/api/") or size > MAX_JSON:
            return self._refuse(404 if size <= MAX_JSON else 413)
        return self._action(self.path.removeprefix("/api/"), self.rfile.read(size))

    def _start(self, token):
        """Zamienia jednorazowy sekret na ciasteczko sesji."""
        if not self.server.use_token(token):
            return self._refuse(403)
        cookie = f"{self.server.cookie}={self.server.session}; HttpOnly; SameSite=Strict; Path=/"
        self.send_response(303)
        self._headers({"Location": "/", "Set-Cookie": cookie, "Content-Length": "0"})
        return self.end_headers()

    def _import(self, size):
        """Czyta wybrany plik MBOX prosto z połączenia."""
        self.close_connection = True
        try:
            self._json(200, self.server.api.import_mbox(self.rfile, size))
        except AppError as error:
            self._json(409, {"code": error.code, "params": error.params})

    def _action(self, name, body):
        """Wykonuje działanie i oddaje wynik albo kod błędu."""
        try:
            data = json.loads(body or b"{}")
            if not isinstance(data, dict):
                raise ValueError
            self._json(200, self.server.api.call(name, data))
        except AppError as error:
            self._json(409, {"code": error.code, "params": error.params})
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
            self._json(400, {"code": "error.bad_value", "params": {}})
        except Exception as error:
            self._json(500, {"code": "error.unexpected", "params": {"reason": type(error).__name__}})

    @staticmethod
    def _same(first, second):
        """Porównuje sekrety w stałym czasie."""
        return secrets.compare_digest(first.encode("utf-8", "replace"), second.encode("utf-8"))

    def _good_host(self):
        """Chroni przed podmianą DNS: nazwa musi być dokładnie nasza."""
        return self.headers.get_all("Host") == [self.server.host]

    def _good_origin(self):
        """Zmiany przyjmujemy tylko od własnej strony."""
        site = self.headers.get("Sec-Fetch-Site", "same-origin")
        return self.headers.get("Origin") == f"http://{self.server.host}" and site == "same-origin"

    def _has_session(self):
        """Sprawdza ciasteczko sesji."""
        try:
            cookie = SimpleCookie(self.headers.get("Cookie", "")).get(self.server.cookie)
        except CookieError:
            return False
        return cookie is not None and self._same(cookie.value, self.server.session)

    def _json(self, status, data):
        """Wysyła odpowiedź JSON."""
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8")

    def _refuse(self, status):
        """Odmawia bez szczegółów."""
        self.close_connection = True
        self._skip_body()
        text = "inbox-ghost: uruchom program ponownie / start the program again"
        self._send(status, text.encode("utf-8"), "text/plain; charset=utf-8")

    def _skip_body(self):
        """Czyta i porzuca treść, bo Windows zerwałby połączenie przed odpowiedzią."""
        size = self.headers.get("Content-Length", "")
        left = min(int(size), MAX_SKIPPED) if size.isascii() and size.isdigit() else 0
        while left > 0:
            chunk = self.rfile.read(min(left, 65536))
            if not chunk:
                break
            left -= len(chunk)

    def _send(self, status, body, content_type):
        """Wysyła odpowiedź z nagłówkami bezpieczeństwa."""
        self.send_response(status)
        self._headers({"Content-Type": content_type, "Content-Length": str(len(body))})
        self.end_headers()
        self.wfile.write(body)

    def _headers(self, extra):
        """Dodaje nagłówki bezpieczeństwa i podane."""
        for name, value in {**SECURITY_HEADERS, **extra}.items():
            self.send_header(name, value)
