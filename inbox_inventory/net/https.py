"""Połączenia HTTPS: wspólne ustawienia i ochrona przed adresami z sieci domowej."""

import http.client
import ipaddress
import json
import socket
import ssl
import sys
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

TIMEOUT = 15
# Łączny czas na stronę z przekierowaniami. TIMEOUT dotyczy pojedynczego odczytu.
PAGE_TIMEOUT = 30
MAX_REDIRECTS = 5
# Adresy IPv6, za którymi bramka może ukrywać adres IPv4 z sieci domowej.
NAT64 = (ipaddress.ip_network("64:ff9b::/96"), ipaddress.ip_network("64:ff9b:1::/48"))
USER_AGENT = "Mozilla/5.0 (compatible; inbox-ghost)"


class FetchError(Exception):
    """Nie udało się pobrać strony. Powód jest krótkim kodem."""


@dataclass(frozen=True)
class Page:
    """Pobrana strona."""

    url: str
    content_type: str
    text: str


def tls_context():
    """Tworzy ustawienia TLS ze sprawdzaniem certyfikatów."""
    if sys.platform == "darwin":
        # Python z python.org nie ma na macOS własnych certyfikatów.
        try:
            import certifi

            return ssl.create_default_context(cafile=certifi.where())
        except ImportError:
            pass
    return ssl.create_default_context()


def public_address(host, resolver=socket.getaddrinfo):
    """Zwraca publiczny adres IP hosta. Adres prywatny lub lokalny to błąd."""
    try:
        found = [item[4][0] for item in resolver(host, 443, type=socket.SOCK_STREAM)]
        addresses = [ipaddress.ip_address(item.split("%")[0]) for item in found]
    except (OSError, ValueError, UnicodeError):
        raise FetchError("unknown_host") from None
    if not addresses or not all(_is_public(address) for address in addresses):
        raise FetchError("private_address")
    return str(addresses[0])


def _is_public(address):
    """Sprawdza też adres IPv4 ukryty w IPv6."""
    inner = getattr(address, "ipv4_mapped", None) or getattr(address, "sixtofour", None)
    if inner is not None and not inner.is_global:
        return False
    if address.version == 6 and (
            address.is_site_local or any(address in network for network in NAT64)):
        return False
    return address.is_global and not address.is_multicast


class _PinnedConnection(http.client.HTTPSConnection):
    """Łączy się dokładnie ze sprawdzonym adresem IP.

    Zwykłe połączenie pytałoby o adres drugi raz i mogłoby dostać inny.
    Certyfikat jest nadal sprawdzany dla nazwy hosta.
    """

    def __init__(self, host, address, context):
        super().__init__(host, 443, timeout=TIMEOUT, context=context)
        self._address = address
        self._tls = context
        self._raw = None
        self.expired = False

    def connect(self):
        """Otwiera połączenie TLS ze wskazanym adresem."""
        raw = socket.create_connection((self._address, 443), self.timeout)
        self._raw = raw
        try:
            self.sock = self._tls.wrap_socket(raw, server_hostname=self.host)
        except BaseException:
            raw.close()
            raise


    def abort(self):
        """Przerywa połączenie, które trwa za długo. Wołane z innego wątku."""
        self.expired = True
        for item in (self.sock, self._raw):
            try:
                if item is not None:
                    item.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def fetch_page(url, max_bytes=1_000_000, resolver=socket.getaddrinfo, allowed=None):
    """Pobiera publiczną stronę https. Każde przekierowanie jest sprawdzane.

    allowed(host) może ograniczyć, na jakie hosty wolno przejść.
    """
    context = tls_context()
    end = time.monotonic() + PAGE_TIMEOUT
    for _ in range(MAX_REDIRECTS + 1):
        parts = _check_url(url, allowed)
        address = public_address(parts.hostname, resolver)
        connection = _PinnedConnection(parts.hostname, address, context)
        timer = threading.Timer(max(end - time.monotonic(), 0), connection.abort)
        timer.daemon = True
        timer.start()
        try:
            path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
            headers = {"User-Agent": USER_AGENT, "Accept": "text/html,text/plain"}
            connection.request("GET", path, headers=headers)
            response = connection.getresponse()
            if response.status in (301, 302, 303, 307, 308):
                url = urljoin(url, response.getheader("Location", ""))
                continue
            if response.status != 200:
                raise FetchError(f"http_{response.status}")
            body = response.read(max_bytes)
            if connection.expired:
                raise FetchError("timeout")
            charset = response.headers.get_content_charset() or "utf-8"
            return Page(url, response.headers.get_content_type(), _decode(body, charset))
        except (OSError, http.client.HTTPException, ValueError) as error:
            raise FetchError(type(error).__name__) from None
        finally:
            timer.cancel()
            connection.close()
    raise FetchError("too_many_redirects")


def _check_url(url, allowed):
    """Dopuszcza tylko https na zwykłym porcie, bez loginu w adresie."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise FetchError("bad_url") from None
    if parts.scheme != "https" or not parts.hostname or port not in (None, 443) or parts.username:
        raise FetchError("https_only")
    if allowed and not allowed(parts.hostname):
        raise FetchError("other_site")
    return parts


def _decode(body, charset):
    """Dekoduje stronę; nieznane kodowanie traktuje jak UTF-8."""
    try:
        return body.decode(charset, errors="replace")
    except LookupError:
        return body.decode("utf-8", errors="replace")


class ExclusivePort:
    """Dodatek do serwera: na Windows nikt inny nie zajmie tego samego portu."""

    allow_reuse_address = sys.platform != "win32"

    def server_bind(self):
        """Zajmuje port na wyłączność."""
        if sys.platform == "win32":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """API Google nie przekierowuje. Przekierowanie mogłoby wynieść token."""

    def redirect_request(self, *_args, **_kwargs):
        """Odmawia przejścia pod inny adres."""
        return None


def call_api(url, data=None, headers=None, timeout=30):
    """Wysyła zapytanie do API i zwraca (status, słownik). Błąd sieci to OSError."""
    opener = urllib.request.build_opener(
        _NoRedirect, urllib.request.HTTPSHandler(context=tls_context())
    )
    request = urllib.request.Request(url, data=data, headers=headers or {})
    try:
        with opener.open(request, timeout=timeout) as response:
            return response.status, _json(response.read(1_000_000))
    except urllib.error.HTTPError as error:
        with error:
            return error.code, _json(error.read(100_000))


def _json(body):
    """Czyta odpowiedź JSON; inną traktuje jak pustą."""
    try:
        value = json.loads(body)
        return value if isinstance(value, dict) else {}
    except ValueError:
        return {}
