"""Logowanie do Google i Gmail API: tylko szkice i ich wysyłka.

Program nie czyta skrzynki. Każdy użytkownik ma własnego klienta OAuth.
"""

import base64
import hashlib
import json
import re
import secrets
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

from inbox_inventory.core.errors import AppError, DraftMissing, GmailRefused
from inbox_inventory.net import tokens
from inbox_inventory.net.https import ExclusivePort, call_api

SCOPE = "https://www.googleapis.com/auth/gmail.compose"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
API = "https://gmail.googleapis.com/gmail/v1/users/me"
LOGIN_TIMEOUT = 300
# Prawdziwy plik ma ok. 500 znaków.
MAX_CLIENT_FILE = 20_000
CLIENT_ID = re.compile(r"[A-Za-z0-9._-]{1,200}\.apps\.googleusercontent\.com")
CLIENT_SECRET = re.compile(r"[A-Za-z0-9._~-]{1,200}")
CLOSE_TAB = (
    "<!doctype html><meta charset=utf-8><title>inbox-ghost</title>"
    "<p>Gotowe. Wróć do okna programu. / Done. Return to the program window.</p>"
)


def read_client_file(text):
    """Sprawdza credentials.json i zwraca (identyfikator, sekret).

    Adresy z pliku pomijamy: podmieniony plik mógłby wskazać obcy serwer.
    """
    if len(text) > MAX_CLIENT_FILE:
        raise AppError("error.client_file")
    try:
        data = json.loads(text)
        if "web" in data:
            raise AppError("error.client_web")
        client = data["installed"]
        client_id, secret = client["client_id"], client["client_secret"]
    except (ValueError, KeyError, TypeError, RecursionError):
        raise AppError("error.client_file") from None
    if not (isinstance(client_id, str) and isinstance(secret, str)):
        raise AppError("error.client_file")
    if not CLIENT_ID.fullmatch(client_id) or not CLIENT_SECRET.fullmatch(secret):
        raise AppError("error.client_file")
    return client_id, secret


class _CallbackServer(ExclusivePort, HTTPServer):
    """Czeka na odpowiedź Google tylko na tym komputerze."""


class _Callback(BaseHTTPRequestHandler):
    """Odbiera jedną odpowiedź Google na adresie 127.0.0.1."""

    # Przeglądarka potrafi otworzyć puste połączenie na zapas. Nie czekamy na nie.
    timeout = 5

    def do_GET(self):
        """Przyjmuje tylko odpowiedź z właściwą wartością state."""
        query = parse_qs(urlsplit(self.path).query)
        state = query.get("state", [""])[0]
        if not secrets.compare_digest(state.encode(), self.server.state.encode()):
            self.send_error(404)
            return
        self.server.answer = query
        body = CLOSE_TAB.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Security-Policy", "default-src 'none'")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        """Nie wypisuje adresu: zawiera kod logowania."""


def login(client, open_browser, stopped=lambda: False, api=call_api):
    """Loguje przez przeglądarkę i zapisuje token w magazynie haseł."""
    client_id, secret = client
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    with _CallbackServer(("127.0.0.1", 0), _Callback) as server:
        server.state, server.answer, server.timeout = secrets.token_urlsafe(32), None, 1
        redirect = f"http://127.0.0.1:{server.server_port}"
        open_browser(f"{AUTH_URL}?" + urlencode({
            "client_id": client_id,
            "redirect_uri": redirect,
            "response_type": "code",
            "scope": SCOPE,
            "state": server.state,
            "code_challenge": base64.urlsafe_b64encode(digest).decode("ascii").rstrip("="),
            "code_challenge_method": "S256",
            "access_type": "offline",
            "prompt": "consent",
        }))
        end = time.monotonic() + LOGIN_TIMEOUT
        while server.answer is None:
            if stopped() or time.monotonic() > end:
                raise AppError("error.login_timeout")
            server.handle_request()
        answer = server.answer
    if "code" not in answer:
        raise AppError("error.login_refused")
    status, reply = _token_request(api, {
        "client_id": client_id,
        "client_secret": secret,
        "code": answer["code"][0],
        "code_verifier": verifier,
        "grant_type": "authorization_code",
        "redirect_uri": redirect,
    })
    if status != 200 or not reply.get("refresh_token"):
        raise AppError("error.login_failed", status=status)
    if SCOPE not in reply.get("scope", "").split():
        # Użytkownik może odznaczyć zgodę na ekranie Google.
        raise AppError("error.login_scope")
    tokens.save({
        "client_id": client_id, "client_secret": secret, "refresh_token": reply["refresh_token"],
    })


def _token_request(api, fields):
    """Wysyła dane w treści, nigdy w adresie: adresy trafiają do logów."""
    try:
        return api(TOKEN_URL, data=urlencode(fields).encode("ascii"))
    except OSError as error:
        raise AppError("error.no_connection", reason=type(error).__name__) from None


def logout(api=call_api):
    """Unieważnia token w Google i zawsze usuwa go z komputera.

    Zwraca None (nie było tokenu), True (unieważniony) albo False (tylko usunięty).
    """
    revoked = None
    try:
        saved = tokens.load()
        if saved:
            data = urlencode({"token": saved["refresh_token"]}).encode("ascii")
            revoked = api(REVOKE_URL, data=data)[0] == 200
    except Exception:  # Żaden błąd po stronie Google nie może zatrzymać usunięcia.
        revoked = False
    finally:
        tokens.delete()
    return revoked


class Gmail:
    """Cienka warstwa nad Gmail API, z metodami opisanymi w core/sending.py."""

    def __init__(self, api=call_api):
        self._api = api
        self._saved = tokens.load()
        if not self._saved:
            raise GmailRefused("error.not_logged_in")
        self._access, self._expires = "", 0.0

    def ready(self):
        """Odnawia dostęp z zapasem, zanim zmieni się stan pisma."""
        if time.monotonic() < self._expires - 300:
            return
        status, reply = _token_request(self._api, {
            "client_id": self._saved["client_id"],
            "client_secret": self._saved.get("client_secret", ""),
            "refresh_token": self._saved["refresh_token"],
            "grant_type": "refresh_token",
        })
        if status in (400, 401):
            raise GmailRefused("error.login_expired")
        if status != 200 or not reply.get("access_token"):
            raise AppError("error.gmail_http", status=status)
        self._access = reply["access_token"]
        self._expires = time.monotonic() + float(reply.get("expires_in", 0))

    def _call(self, path, body=None):
        """Wywołuje API. 401, 403 i 429 oznaczają, że nic się nie wydarzyło."""
        self.ready()
        data = None if body is None else json.dumps(body).encode("utf-8")
        headers = {"Authorization": f"Bearer {self._access}", "Content-Type": "application/json"}
        status, reply = self._api(f"{API}/{path}", data=data, headers=headers)
        if status in (401, 403, 429):
            raise GmailRefused("error.gmail_refused", status=status)
        if status == 404:
            raise DraftMissing("error.draft_missing")
        if status != 200:
            raise AppError("error.gmail_http", status=status)
        return reply

    def address(self):
        """Zwraca adres zalogowanego konta."""
        try:
            return self._call("profile").get("emailAddress", "")
        except OSError as error:
            raise AppError("error.no_connection", reason=type(error).__name__) from None

    def create_draft(self, message):
        """Tworzy szkic i zwraca jego identyfikator."""
        raw = base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")
        draft_id = self._call("drafts", {"message": {"raw": raw}}).get("id")
        if not draft_id:
            raise AppError("error.gmail_http", status=200)
        return draft_id

    def send_draft(self, draft_id):
        """Wysyła istniejący szkic. Po wysłaniu szkic znika, więc nie wyjdzie drugi raz."""
        self._call("drafts/send", {"id": draft_id})
