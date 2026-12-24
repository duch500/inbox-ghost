"""Moduły sieciowe bez internetu: udawane strony, Google i magazyn haseł."""

import base64
import hashlib
import http.client
import io
import json
import sys
import socket
import threading
import time
import types
import unittest
import urllib.error
import urllib.request
import zipfile
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from core_helpers import ME, NAME, CoreCase, FakeGmail
from inbox_inventory.core import cases, companies, letters, store
from inbox_inventory.core.errors import AppError, DraftMissing, GmailRefused
from inbox_inventory.net import companies_update, google, https, tokens, web

FILLER = "<p>" + "tekst " * 300 + "</p>"
CLIENT = ("123.apps.googleusercontent.com", "sekret")


def resolver(*addresses):
    return lambda *_args, **_kwargs: [(0, 0, 0, "", (address, 443)) for address in addresses]


class HttpsTest(unittest.TestCase):
    """Program nie da się skierować do sieci domowej."""

    def test_only_public_addresses(self):
        for address in ("127.0.0.1", "10.0.0.5", "192.168.1.1", "169.254.169.254", "::1",
                        "::ffff:10.0.0.5", "2002:0a00:0005::1", "0.0.0.0", "224.0.0.1", "64:ff9b::c0a8:101", "fec0::1"):
            with self.subTest(address), self.assertRaises(https.FetchError):
                https.public_address("firma.example", resolver(address))
        with self.assertRaises(https.FetchError):  # wystarczy jeden zły adres
            https.public_address("firma.example", resolver("8.8.8.8", "10.0.0.5"))
        self.assertEqual(https.public_address("firma.example", resolver("8.8.8.8")), "8.8.8.8")

    def test_bad_urls(self):
        for url in ("http://firma.example/", "https://firma.example:8443/", "file:///x",
                    "https://ja@firma.example/", "https://", "https://[zly/"):
            with self.subTest(url), self.assertRaises(https.FetchError):
                https.fetch_page(url, resolver=resolver("8.8.8.8"))

    def test_redirect_to_private_address_is_refused(self):
        def resolve(host, *_args, **_kwargs):
            return resolver("10.0.0.5" if host == "wewn.example" else "8.8.8.8")()
        connected = []

        class Connection:
            def __init__(self, host, address, _context):
                connected.append((host, address))

            def request(self, *_args, **_kwargs):
                pass

            def getresponse(self):
                return types.SimpleNamespace(
                    status=302, getheader=lambda *_: "https://wewn.example/")

            def close(self):
                pass

            abort = close
        with mock.patch.object(https, "_PinnedConnection", Connection):
            with self.assertRaises(https.FetchError):
                https.fetch_page("https://firma.example/", resolver=resolve)
        self.assertEqual(connected, [("firma.example", "8.8.8.8")])


    def test_slow_server_is_cut_off(self):
        ours, theirs = socket.socketpair()
        self.addCleanup(ours.close)
        self.addCleanup(theirs.close)
        done = threading.Event()

        def drip():
            while not done.wait(0.05):
                try:
                    theirs.sendall(b"x")
                except OSError:
                    return
        thread = threading.Thread(target=drip)
        thread.start()

        class Connection(https._PinnedConnection):
            def connect(self):
                self.sock = self._raw = ours
        start = time.monotonic()
        with mock.patch.object(https, "_PinnedConnection", Connection), \
                mock.patch.object(https, "PAGE_TIMEOUT", 0.5):
            with self.assertRaises(https.FetchError):
                https.fetch_page("https://firma.example/", resolver=resolver("8.8.8.8"))
        done.set()
        thread.join()
        self.assertLess(time.monotonic() - start, 5)

    def test_port_cannot_be_taken_over(self):
        with google._CallbackServer(("127.0.0.1", 0), google._Callback) as server:
            with socket.socket() as other:
                other.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                with self.assertRaises(OSError):
                    other.bind(server.server_address)
                    other.listen()


def hide(email, key=0x5A):
    return bytes([key, *(ord(char) ^ key for char in email)]).hex()


class WebTest(unittest.TestCase):
    """Rozpoznawanie adresu na stronie polityki prywatności."""

    def best(self, source):
        found = web.find_addresses(source, "firma.example")
        return found[0] if found else None

    def test_hidden_forms_of_address(self):
        for source in (
            '<p>Inspektor ochrony danych: <a href="mailto:iod%40firma.example?subject=x">x</a></p>',
            "<p>Dane osobowe: &#105;od&#64;firma.example</p>",
            "<p>RODO: iod [at] firma [dot] example</p>",
            "<p>RODO: iod (at) firma.example</p>",
            f'<p>RODO: <a href="/cdn-cgi/l/email-protection#{hide("iod@firma.example")}">x</a></p>',
            f'<p>RODO: <span data-cfemail="{hide("iod@firma.example")}">x</span></p>',
        ):
            with self.subTest(source):
                self.assertEqual(self.best(source), ("iod@firma.example", True))

    def test_privacy_address_beats_sales_address(self):
        source = f"<p>Biuro: biuro@firma.example</p>{FILLER}<p>RODO: iod@inna.example</p>"
        self.assertEqual(self.best(source), ("iod@inna.example", True))

    def test_footer_is_not_context(self):
        source = f"{FILLER}<footer>Polityka prywatności biuro@firma.example</footer>"
        self.assertEqual(self.best(source), ("biuro@firma.example", False))

    def test_scripts_and_partial_matches_are_ignored(self):
        self.assertIsNone(self.best("<script>var a='iod@firma.example'</script>"))
        self.assertIsNone(self.best("<p>logo@2x.png@</p>"))

    def test_hostile_pages_are_quick(self):
        size = 1_000_000  # tyle najwyżej pobiera fetch_page
        pages = ("<div class=footer>" + "<a href=x>a</a>@" * 60_000, " " * size, "a%" * (size // 2),
                 "a." * (size // 2), "[ " * (size // 2), "a@" + "a." * (size // 2),
                 "a@" + "a-" * (size // 2), "ochron" * (size // 6),
                 "<footer>x</footer>a@b.example " * 30_000,
                 '<a href="' + "ochron" * (size // 6) + '">x</a>')
        for page in pages:
            with self.subTest(page[:30]):
                start = time.monotonic()
                web.find_addresses(page, "firma.example")
                web.policy_links(page, "https://firma.example/", "firma.example")
                self.assertLess(time.monotonic() - start, 5)

    def fetch(self, pages):
        def fetch(url, allowed):
            self.assertTrue(allowed("www.firma.example"))
            self.assertFalse(allowed("firma.example.evil.test"))
            self.visited.append(url)
            if url not in pages:
                raise https.FetchError("http_404")
            return https.Page(url, "text/html", pages[url])
        self.visited = []
        return fetch

    def test_look_up_follows_policy_link_in_own_domain(self):
        home = ('<a href="https://obca.test/privacy">Privacy</a><a href="/kontakt">Kontakt</a>'
                '<a href="/pp">Polityka prywatności</a><p>biuro@firma.example</p>')
        fetch = self.fetch({"https://firma.example/": home,
                            "https://firma.example/pp": "<p>RODO: iod@firma.example</p>"})
        self.assertEqual(web.look_up("firma.example", fetch), {
            "found": True, "email": "iod@firma.example", "url": "https://firma.example/pp",
            "in_context": True})
        self.assertEqual(self.visited, ["https://firma.example/", "https://firma.example/pp"])

    def test_best_address_from_all_policy_pages(self):
        fetch = self.fetch({
            "https://firma.example/": '<a href="/privacy-blog">x</a><a href="/privacy">y</a>',
            "https://firma.example/privacy-blog": "<p>Privacy: autor@firma.example</p>",
            "https://firma.example/privacy": "<p>Privacy: dpo@firma.example</p>"})
        self.assertEqual(web.look_up("firma.example", fetch)["email"], "dpo@firma.example")

    def test_no_address_is_not_guessed(self):
        fetch = self.fetch({"https://firma.example/": "<p>biuro@firma.example</p>"})
        self.assertFalse(web.look_up("firma.example", fetch)["found"])

    def test_many(self):
        def fetch(url, allowed):
            if "zla" in url:
                raise RuntimeError
            raise https.FetchError("unknown_host")
        result = dict(web.look_up_many(["zla.example", "b.example"], fetch))
        self.assertEqual({k: v["reason"] for k, v in result.items()},
                         {"zla.example": "RuntimeError", "b.example": "unknown_host"})
        stopped = dict(web.look_up_many(["b.example"], fetch, stopped=lambda: True))
        self.assertEqual(stopped["b.example"]["reason"], "stopped")


class LookupResultTest(CoreCase):
    """Adres ze strony jest propozycją i nie zastępuje wpisu użytkownika."""

    def test_proposal_is_not_approved(self):
        self.db.execute("INSERT INTO companies (domain, root, decision)"
                        " VALUES ('a.example', 'a.example', 'delete')")
        result = {"found": True, "email": "iod@a.example", "url": "https://a.example/p",
                  "in_context": False}
        self.assertTrue(cases.apply_lookup(self.db, "a.example", result))
        contact = store.contact(self.db, "a.example")
        self.assertEqual((contact["source"], contact["quality"]), ("website", "out_of_context"))
        self.assertEqual(self.obstacle("a.example"), "not_approved")
        self.assertFalse(cases.apply_lookup(self.db, "a.example", {**result, "email": "x@a.example"}))


    def test_known_form_is_not_replaced(self):
        self.add("a.example", approve=False)
        cases.set_contact(self.db, "a.example", "form", url="https://a.example/f",
                          source="datenanfragen")
        self.assertEqual(cases.lookup_candidates(self.db), [])


class UpdateTest(CoreCase):
    """Aktualizacja bazy firm."""

    def archive(self, count):
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w") as files:
            files.writestr("data-master/package.json", "{}")
            for number in range(count):
                record = {"web": f"https://f{number}.example", "name": "F",
                          "email": f"iod@f{number}.example"}
                files.writestr(f"data-master/companies/f{number}.json", json.dumps(record))
        return output.getvalue()

    def test_newer_copy_is_used(self):
        self.assertEqual(companies_update.update(self.paths, lambda: self.archive(1200)), 1200)
        with mock.patch.object(companies, "BUNDLED", self.paths.companies):
            self.assertEqual(len(companies.load(self.paths).records), 1200)

    def test_unpacked_size_is_limited(self):
        with mock.patch.object(companies_update, "MAX_UNPACKED", 1000):
            with self.assertRaises(AppError):
                companies_update.update(self.paths, lambda: self.archive(1200))

    def test_bad_download_keeps_old_copy(self):
        self.paths.create().companies.write_text("stara")
        for archive in (b"nie zip", self.archive(3)):
            with self.assertRaises(AppError):
                companies_update.update(self.paths, lambda archive=archive: archive)
        self.assertEqual(self.paths.companies.read_text(), "stara")
        self.assertGreater(len(companies.load(self.paths).records), 2000)


class FakeKeyring:
    """Udawany magazyn haseł jako moduł keyring."""

    def __init__(self, plaintext=False):
        self.data = {}
        self.module = types.ModuleType("keyring")
        self.module.get_password = lambda service, name: self.data.get((service, name))
        self.module.set_password = lambda s, n, value: self.data.__setitem__((s, n), value)
        self.module.delete_password = lambda s, n: self.data.pop((s, n))
        backend = type("PlaintextKeyring" if plaintext else "WinVault", (), {})()
        self.module.get_keyring = lambda: backend
        backends = types.ModuleType("keyring.backends")
        backends.fail = types.ModuleType("keyring.backends.fail")
        backends.fail.Keyring = type("Keyring", (), {})
        self.module.backends = backends
        self.modules = {"keyring": self.module, "keyring.backends": backends,
                        "keyring.backends.fail": backends.fail}


class GoogleCase(unittest.TestCase):
    """Podstawia udawany magazyn haseł."""

    def setUp(self):
        self.ring = FakeKeyring()
        patch = mock.patch.dict(sys.modules, self.ring.modules)
        patch.start()
        self.addCleanup(patch.stop)


class TokenTest(GoogleCase):
    """Token tylko w magazynie haseł i w granicach limitu Windows."""

    def test_round_trip(self):
        self.assertIsNone(tokens.load())
        values = {"client_id": "a", "client_secret": "b", "refresh_token": "c"}
        tokens.save(values)
        self.assertEqual(tokens.load(), values)
        tokens.delete()
        tokens.delete()
        self.assertEqual(self.ring.data, {})

    def test_longest_google_token_fits(self):
        # Google: token odświeżania do 512 bajtów; plik klienta ograniczamy do 400 znaków.
        tokens.save({"client_id": "i" * 300, "client_secret": "s" * 100, "refresh_token": "r" * 512})
        with self.assertRaises(AppError):
            tokens.save({"client_id": "i", "client_secret": "s", "refresh_token": "r" * 1300})

    def test_plaintext_storage_and_missing_library_are_refused(self):
        with mock.patch.dict(sys.modules, FakeKeyring(plaintext=True).modules):
            with self.assertRaises(AppError):
                tokens.load()
        with mock.patch.dict(sys.modules, {"keyring": None}):
            with self.assertRaises(AppError) as error:
                tokens.load()
        self.assertEqual(error.exception.code, "error.keyring_missing")

    def test_storage_error_does_not_show_token(self):
        self.ring.module.set_password = mock.Mock(side_effect=RuntimeError("tajny-token"))
        with self.assertRaises(AppError) as error:
            tokens.save({"refresh_token": "tajny-token"})
        self.assertNotIn("tajny", str(error.exception.params))


class LoginTest(GoogleCase):
    """Logowanie z PKCE na adresie 127.0.0.1."""

    def login(self, scope=google.SCOPE, state=None, extra="&code=kod"):
        def browser(url):
            self.query = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}

            def answer():
                target = self.query["redirect_uri"]
                for value in ([state] if state else []) + [self.query["state"]]:
                    try:
                        urllib.request.urlopen(f"{target}/?state={value}{extra}", timeout=5).close()
                    except urllib.error.HTTPError as error:
                        error.close()
                        self.rejected = True
            self.thread = threading.Thread(target=answer)
            self.thread.start()

        def api(url, data=None, headers=None):
            self.request = (url, {k: v[0] for k, v in parse_qs(data.decode()).items()})
            return 200, {"refresh_token": "1//odswiezanie", "scope": scope}
        try:
            google.login(CLIENT, browser, api=api)
        finally:
            self.thread.join()

    def test_success(self):
        self.login()
        url, fields = self.request
        self.assertEqual((url, fields["code"]), (google.TOKEN_URL, "kod"))
        digest = hashlib.sha256(fields["code_verifier"].encode()).digest()
        self.assertEqual(self.query["code_challenge"],
                         base64.urlsafe_b64encode(digest).decode().rstrip("="))
        self.assertEqual(self.query["scope"], google.SCOPE)
        self.assertEqual(tokens.load()["refresh_token"], "1//odswiezanie")

    def test_wrong_state_is_ignored(self):
        self.rejected = False
        self.login(state="obcy")
        self.assertTrue(self.rejected)

    def test_empty_connection_does_not_block_login(self):
        idle = []

        def browser(url):
            port = urlsplit(parse_qs(urlsplit(url).query)["redirect_uri"][0]).port
            idle.append(socket.create_connection(("127.0.0.1", port)))
        start = time.monotonic()
        with mock.patch.object(google._Callback, "timeout", 0.2), \
                mock.patch.object(google, "LOGIN_TIMEOUT", 0.5), \
                self.assertRaises(AppError) as error:
            google.login(CLIENT, browser)
        idle[0].close()
        self.assertEqual(error.exception.code, "error.login_timeout")
        self.assertLess(time.monotonic() - start, 5)

    def test_refusal_and_missing_scope(self):
        for options, code in (({"extra": "&error=access_denied"}, "error.login_refused"),
                              ({"scope": "openid"}, "error.login_scope")):
            with self.subTest(code), self.assertRaises(AppError) as error:
                self.login(**options)
            self.assertEqual(error.exception.code, code)
            self.assertIsNone(tokens.load())

    def test_client_file(self):
        good = {"installed": {"client_id": CLIENT[0], "client_secret": CLIENT[1],
                              "token_uri": "https://obcy.test/token"}}
        self.assertEqual(google.read_client_file(json.dumps(good)), CLIENT)
        bad = ["[" * 15_000, " " * 30_000 + json.dumps(good),
               json.dumps({"installed": {"client_id": "a b\n" + CLIENT[0], "client_secret": "s"}}),
               json.dumps({"installed": {"client_id": CLIENT[0], "client_secret": "s&x=1"}}),
               "", "[]", "{}", '{"installed": 1}', '{"installed": {"client_id": "x"}}',
               json.dumps({"installed": {"client_id": "x.test", "client_secret": "s"}})]
        for text in bad:
            with self.subTest(text), self.assertRaises(AppError) as error:
                google.read_client_file(text)
            self.assertEqual(error.exception.code, "error.client_file")
        with self.assertRaises(AppError) as error:
            google.read_client_file('{"web": {}}')
        self.assertEqual(error.exception.code, "error.client_web")


class GmailTest(GoogleCase):
    """Gmail API na udawanych odpowiedziach."""

    def setUp(self):
        super().setUp()
        tokens.save({"client_id": "a", "client_secret": "b", "refresh_token": "tajny"})
        self.calls, self.answers = [], {}

    def api(self, url, data=None, headers=None):
        self.calls.append((url, data, headers))
        if url == google.TOKEN_URL:
            return self.answers.get("token", (200, {"access_token": "dostep", "expires_in": 3600}))
        return self.answers.get(url.removeprefix(google.API + "/"), (200, {"id": "d1"}))

    def test_draft_and_send(self):
        gmail = google.Gmail(self.api)
        message = letters.build_message((ME, NAME), "iod@a.example", "Temat", "Treść\n")
        self.assertEqual(gmail.create_draft(message), "d1")
        gmail.send_draft("d1")
        urls = [url for url, _, _ in self.calls]
        self.assertEqual(urls, [google.TOKEN_URL, f"{google.API}/drafts", f"{google.API}/drafts/send"])
        raw = json.loads(self.calls[1][1])["message"]["raw"]
        self.assertEqual(base64.urlsafe_b64decode(raw), message.as_bytes())
        self.assertTrue(all("tajny" not in url and "dostep" not in url for url in urls))

    def test_status_codes(self):
        expected = {401: GmailRefused, 403: GmailRefused, 429: GmailRefused, 404: DraftMissing}
        for status in (401, 403, 429, 404, 400, 500, 302):
            self.answers["drafts/send"] = (status, {})
            with self.subTest(status), self.assertRaises(AppError) as error:
                google.Gmail(self.api).send_draft("d1")
            self.assertIs(type(error.exception), expected.get(status, AppError))

    def test_expired_login(self):
        self.answers["token"] = (400, {"error": "invalid_grant"})
        with self.assertRaises(GmailRefused) as error:
            google.Gmail(self.api).ready()
        self.assertEqual(error.exception.code, "error.login_expired")
        tokens.delete()
        with self.assertRaises(GmailRefused):
            google.Gmail(self.api)

    def test_logout_sends_token_in_body_and_always_deletes_it(self):
        def strange(url, data=None):
            raise http.client.BadStatusLine("x")

        def broken(url, data=None):
            self.calls.append((url, data, None))
            raise ConnectionError(url)
        saved = tokens.load()
        self.assertIs(google.logout(strange), False)
        self.assertEqual(self.ring.data, {})
        tokens.save(saved)
        self.assertIs(google.logout(broken), False)
        url, data, _ = self.calls[0]
        self.assertNotIn("tajny", url)
        self.assertEqual(data, b"token=tajny")
        self.assertIsNone(google.logout(broken))
        self.assertEqual(self.ring.data, {})


class InterfaceTest(unittest.TestCase):
    """Udawany Gmail z testów ma te same metody co prawdziwy."""

    def test_same_methods(self):
        for name in ("ready", "address", "create_draft", "send_draft"):
            self.assertTrue(callable(getattr(google.Gmail, name)))
            self.assertTrue(callable(getattr(FakeGmail, name)))


if __name__ == "__main__":
    unittest.main()
