"""Polecenia dla zaawansowanych i uruchamianie okna.

Polecenia wołają te same funkcje z core/ co okno, więc obowiązują te same
blokady, limity i historia.
"""

import argparse
import sys
import time

from inbox_inventory import demo
from inbox_inventory.core import cases, companies, importing, sending, store, texts
from inbox_inventory.core.errors import AppError
from inbox_inventory.core.paths import default_paths, delete_all
from inbox_inventory.core.texts import all_texts, text
from inbox_inventory.net import google
from inbox_inventory.net import services as network
from inbox_inventory.window.api import SETTINGS, Api
from inbox_inventory.window.server import Window

MARKS = ("sent", "undo", "replied", "bounced", "closed", "reopen", "retry",
         "reminder_sent", "reminder_undo")


class Session:
    """Dane potrzebne poleceniom: ścieżki, baza firm, usługi i język."""

    def __init__(self, paths, services, args):
        self.paths, self.services, self.args = paths, services, args
        self.base = companies.load(paths)
        with store.opened(paths) as db:
            self.language = args.lang or store.get_setting(db, "language") or texts.system_language()

    def say(self, code, **params):
        """Wypisuje tekst w wybranym języku."""
        reason = f"obstacle.{params.get('reason')}"
        if reason in all_texts():
            params["reason"] = text(reason, self.language)
        print(text(code, self.language, **params), flush=True)

    def job(self, db):
        """Tworzy zadanie wysyłki dla wiersza poleceń."""
        def wait(seconds):
            time.sleep(seconds)
            return False  # Przerywa się klawiszami Ctrl+C.

        return sending.Job(
            db=db, paths=self.paths, base=self.base, connect=self.services.connect,
            report=self.say, wait=wait)


def window(session, db):
    """Otwiera okno programu w przeglądarce."""
    db.close()
    run_window(session, Api(session.paths, session.services))


def run_window(session, api):
    """Uruchamia serwer okna i czeka na jego zamknięcie."""
    server = Window(api)
    session.say("cli.window")
    print(f"  {server.start_url()}", flush=True)
    session.say("cli.window_close")
    if not session.args.no_browser:
        session.services.open_browser(server.start_url())
    try:
        server.run()
    except KeyboardInterrupt:
        server.server_close()


def run_demo(args):
    """Otwiera okno z wymyślonymi danymi w folderze tymczasowym."""
    with demo.prepared() as (folder, paths, base):
        session = Session(paths, demo.services(), args)
        session.base = base
        api = Api(paths, session.services, pause=lambda _low, _high: 1.5)
        api.base = base
        session.say("cli.demo_files")
        print(f"  {folder / 'demo.mbox'}\n  {folder / 'credentials-demo.json'}")
        run_window(session, api)
    session.say("cli.demo_gone")
    return 0


def import_file(session, db):
    """Wczytuje plik MBOX."""
    with open(session.args.file, "rb") as stream:
        result = importing.import_stream(db, stream, store.get_setting(db, "email"))
    cases.refresh_contacts(db, session.base)
    session.say("load.done", **result)


def status(session, db):
    """Pokazuje podsumowanie, a z --list także firmy z decyzją."""
    context = cases.load_context(db, session.base)
    rows = db.execute("SELECT * FROM companies ORDER BY domain").fetchall()
    unlocked = "cli.unlocked" if sending.is_unlocked(db) else "cli.locked"
    session.say("cli.status", companies=len(rows), ready=len(sending.queue(db, session.base)),
                budget=sending.budget(db), limit=sending.daily_limit(db), unlocked=text(unlocked, session.language))
    if not session.args.list:
        return
    for row in rows:
        if row["decision"] or row["domain"] in context.letters:
            reason = cases.obstacle(context, row, for_sending=True)
            contact = context.contacts.get(row["domain"])
            parts = [row["domain"], text(f"decision.{row['decision']}", session.language),
                     contact["email"] if contact else "",
                     text(f"obstacle.{reason}", session.language) if reason else "OK"]
            print("  " + " | ".join(parts))


def decide(session, db):
    """Zapisuje decyzję dla podanych firm."""
    value = "" if session.args.decision == "none" else session.args.decision
    cases.decide(db, dict.fromkeys(session.args.domains, value))
    session.say("decide.changed", count=len(session.args.domains))


def address(session, db):
    """Zapisuje adres albo formularz firmy."""
    args = session.args
    channel = "form" if args.form else "email"
    cases.set_contact(db, args.domain, channel, args.email or "", args.form or "")
    session.say("ui.saved")


def option(session, db):
    """Zapisuje opcję pisma jednej firmy."""
    value = session.args.value
    if session.args.name in ("todo_done", "checked"):
        value = value == "yes"
    cases.set_options(db, session.args.domain, **{session.args.name: value})
    session.say("ui.saved")


def approve(session, db):
    """Zatwierdza podane firmy pojedynczo albo wszystkie czyste przypadki."""
    context = cases.load_context(db, session.base)
    domains = session.args.domains
    if session.args.all:
        rows = db.execute("SELECT * FROM companies ORDER BY domain").fetchall()
        domains = [row["domain"] for row in rows if cases.obstacle(context, row) == "not_approved"
                   and not cases.single_only(context, row)]
    seen = {name: context.contacts[name]["email"] if name in context.contacts else ""
            for name in domains}
    done, skipped = cases.approve(db, session.base, seen, session.args.all)
    for domain in done:
        print(f"  {domain} -> {seen[domain]}")
    for domain, reason in skipped.items():
        session.say("log.skipped", domain=domain, reason=reason)
    session.say("check.approved", count=len(done))


def preview(session, db):
    """Wypisuje pismo do firmy."""
    letter = sending.preview(db, session.base, session.args.domain)
    print(f"{letter['to']}\n{letter['subject']}\n\n{letter['body']}")


def find(session, db):
    """Szuka adresów na stronach firm, tylko za zgodą użytkownika."""
    if session.args.allow:
        store.set_setting(db, "web_lookup", "1")
    if store.get_setting(db, "web_lookup") != "1":
        session.say("cli.list_lookup")
        return 1
    domains, found = cases.lookup_candidates(db), 0
    for domain, result in session.services.look_up_many(domains, stopped=lambda: False):
        found += cases.apply_lookup(db, domain, result)
    session.say("log.lookup_done", count=found, total=len(domains))


def update_base(session, _db):
    """Pobiera nową kopię bazy firm."""
    session.say("log.base_updated", count=session.services.update_base(session.paths))


def login(session, _db):
    """Loguje do Google plikiem klienta albo zapisanym klientem."""
    if session.args.file:
        with open(session.args.file, "rb") as file:
            content = file.read(google.MAX_CLIENT_FILE + 1)
        client = session.services.read_client(content.decode("utf-8", "replace"))
    else:
        client = session.services.saved_client()
    if client is None:
        raise AppError("error.no_client")
    session.services.login(client, session.services.open_browser, lambda: False)
    session.say("log.logged_in")


def logout(session, _db):
    """Unieważnia i usuwa token."""
    failed = session.services.logout() is False
    session.say("settings.logout_failed" if failed else "settings.logged_out")


def test(session, db):
    """Wysyła pismo próbne do użytkownika."""
    sending.send_test(session.job(db), session.language)


def trial(session, db):
    """Tworzy próbne szkice."""
    sending.create_trial(session.job(db))


def unlock(session, db):
    """Odblokowuje wysyłkę słowem."""
    sending.unlock(db, session.args.word)
    session.say("send.unlocked")


def send(session, db):
    """Wysyła kolejkę; bez --really tylko pokazuje, co by wysłał."""
    if session.args.really:
        sending.send(session.job(db), session.args.limit)
        return
    room = min(sending.budget(db), session.args.limit or sending.MAX_DAILY_LIMIT)
    for row in sending.queue(db, session.base)[:room]:
        address_now = store.contact(db, row["domain"])["email"]
        session.say("cli.would_send", domain=row["domain"], address=address_now)
    session.say("cli.dry_run")


def remind(session, db):
    """Tworzy szkice ponagleń; bez --create tylko je wymienia."""
    if session.args.create:
        sending.create_reminders(session.job(db))
        return
    for row in sending.reminders(db, session.base):
        session.say("cli.would_remind", domain=row["domain"])
    session.say("cli.dry_remind")


def mark(session, db):
    """Zapisuje, co stało się z pismem."""
    with sending.exclusive(session.paths):
        cases.mark(db, session.base, session.args.domain, session.args.what)
    session.say("ui.saved")


def protect(session, db):
    """Dopisuje domenę do listy "nie ruszaj" albo ją usuwa."""
    cases.protect_domain(db, session.args.domain, not session.args.remove)
    session.say("ui.saved")


def setting(session, db):
    """Zmienia ustawienie, z tą samą kontrolą co w oknie."""
    db.close()
    Api(session.paths, session.services).settings({session.args.name: session.args.value})
    session.say("ui.saved")


def delete_data(session, db):
    """Usuwa dane programu z komputera."""
    if not session.args.yes:
        session.say("cli.confirm_delete")
        return 1
    with sending.exclusive(session.paths):
        db.close()  # Drugi proces właśnie wysyła? Wtedy błąd, a nie kasowanie.
    try:
        session.services.logout()
        code = "app.deleted"
    except Exception:
        code = "app.deleted_token"
    delete_all(session.paths)
    session.say(code)


def positive(value):
    """Przyjmuje liczbę dodatnią."""
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("> 0")
    return number


def build_parser():
    """Opisuje polecenia po polsku i angielsku."""
    parser = argparse.ArgumentParser(
        prog="inbox-ghost",
        description="Bez polecenia otwiera okno. / Opens the window when no command is given.",
        epilog="Raport HTML / HTML report: python -m inbox_inventory <plik.mbox> --out <folder>")
    parser.add_argument("--lang", choices=("pl", "en"), help="język komunikatów / message language")
    parser.add_argument("--no-browser", action="store_true",
                        help="nie otwieraj przeglądarki / do not open the browser")
    commands = parser.add_subparsers(dest="command")

    def add(name, action, description):
        command = commands.add_parser(name, help=description, description=description)
        command.set_defaults(action=action)
        return command

    add("window", window, "otwórz okno / open the window")
    add("demo", None, "okno z wymyślonymi danymi / window with made-up data")
    add("import", import_file, "wczytaj plik MBOX / load an MBOX file").add_argument("file")
    add("status", status, "podsumowanie / summary").add_argument("--list", action="store_true")
    command = add("decide", decide, "decyzja dla firm / decision for companies")
    command.add_argument("decision", choices=("delete", "limit", "keep", "junk", "none"))
    command.add_argument("domains", nargs="+")
    command = add("address", address, "podaj adres firmy / enter a company address")
    command.add_argument("domain")
    channel = command.add_mutually_exclusive_group(required=True)
    channel.add_argument("--email")
    channel.add_argument("--form", metavar="URL")
    command = add("option", option, "opcja pisma / letter option")
    command.add_argument("domain")
    command.add_argument("name", choices=("template", "language", "scope", "brands", "todo",
                                          "todo_done", "checked"))
    command.add_argument("value", help="todo_done, checked: yes/no")
    command = add("approve", approve, "zatwierdź adresy / approve addresses")
    which = command.add_mutually_exclusive_group(required=True)
    which.add_argument("domains", nargs="*", default=[])
    which.add_argument("--all", action="store_true",
                       help="tylko czyste przypadki / clean cases only")
    add("preview", preview, "pokaż pismo / show the letter").add_argument("domain")
    command = add("find", find, "szukaj adresów na stronach firm / search company websites")
    command.add_argument("--allow", action="store_true", help="zgoda na połączenia / allow connecting")
    add("update-base", update_base, "pobierz bazę firm / download the company database")
    command = add("login", login, "zaloguj do Google / log in to Google")
    command.add_argument("file", nargs="?", help="credentials.json (pierwszy raz / first time)")
    add("logout", logout, "usuń logowanie / remove the login")
    add("test", test, "wyślij test do siebie / send a test to yourself")
    add("trial", trial, "utwórz próbne szkice / create trial drafts")
    add("unlock", unlock, "odblokuj wysyłkę / unlock sending").add_argument("word")
    command = add("send", send, "wyślij (domyślnie na sucho) / send (dry run by default)")
    command.add_argument("--really", action="store_true", help="naprawdę wyślij / really send")
    command.add_argument("--limit", type=positive, metavar="N",
                         help="najwięcej pism / most letters to send")
    command = add("remind", remind, "ponaglenia jako szkice / reminders as drafts")
    command.add_argument("--create", action="store_true", help="utwórz szkice / create drafts")
    command = add("mark", mark, "oznacz stan pisma / mark a letter")
    command.add_argument("what", choices=MARKS)
    command.add_argument("domain")
    command = add("protect", protect, "lista „nie ruszaj” / do-not-touch list")
    command.add_argument("domain")
    command.add_argument("--remove", action="store_true")
    command = add("set", setting, "ustawienie / setting")
    command.add_argument("name", choices=SETTINGS)
    command.add_argument("value")
    command = add("delete-data", delete_data, "usuń moje dane / delete my data")
    command.add_argument("--yes", action="store_true")
    return parser



def main(argv=None, paths=None, services=None):
    """Wykonuje polecenie. Zwraca 0 (dobrze), 1 (nic nie zrobiono) albo 2 (błąd)."""
    args = build_parser().parse_args(argv)
    if args.command == "demo":
        return run_demo(args)
    language = args.lang or texts.system_language()
    try:
        session = Session(paths or default_paths(), services or network.real(), args)
        language = session.language
        with store.opened(session.paths) as db:
            return getattr(args, "action", window)(session, db) or 0
    except AppError as error:
        print(text(error.code, language, **error.params), file=sys.stderr)
    except OSError as error:
        print(text("error.unexpected", language, reason=type(error).__name__), file=sys.stderr)
    except KeyboardInterrupt:
        print(text("log.stopped", language), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
