"""Decyzje, adresy, zatwierdzanie i blokady. Firmy są zmyślone."""

import io
import json
import sqlite3
import unittest
from datetime import datetime, timezone

from core_helpers import CoreCase, FakeGmail, base_of
from inbox_inventory.core import cases, companies, importing, paths, protection, sending, store
from inbox_inventory.core.errors import AppError
from synthetic_mbox import accounts_mbox, build_message


class ProtectionTest(CoreCase):
    """Lista "nie ruszaj" zastępuje nazwy firm wpisane w kod."""

    def test_company_subdomain_and_recipient(self):
        cases.protect_domain(self.db, "Chroniona.example")
        self.add("chroniona.example")
        self.add("poczta.chroniona.example")
        self.add("inna.example", email="iod@mail.chroniona.example")
        self.add("niechroniona.example")
        self.add("chroniona.example.org")
        result = [self.obstacle(d) for d in (
            "chroniona.example", "poczta.chroniona.example", "inna.example",
            "niechroniona.example", "chroniona.example.org")]
        self.assertEqual(result, ["protected"] * 3 + [None, None])

    def test_decision_protects_other_rows_too(self):
        self.add("grupa.example", decision="keep")
        self.add("sklepik.example", email="iod@grupa.example")
        self.assertEqual(self.obstacle("sklepik.example"), "protected")

    def test_only_delete_and_limit_create_letters(self):
        for decision in ("", "junk"):
            self.add(f"x{decision}.example", decision=decision)
            self.assertEqual(self.obstacle(f"x{decision}.example"), "no_decision")
        with self.assertRaises(AppError):
            cases.decide(self.db, {"x.example": "DELETE"})

    def test_polish_characters_in_domain(self):
        cases.protect_domain(self.db, "żółw.example")
        self.assertTrue(protection.blocked_by(
            protection.load_protected(self.db), "sklep.żółw.example"))
        self.assertTrue(protection.same_or_sub("xn--w-uga1v8h.example", "żółw.example"))

    def test_risk(self):
        risk = protection.risk
        self.assertEqual(risk("mojbank.example"), "bank")
        self.assertEqual(risk("firma.example", "Bank Zmyślony"), "bank")
        self.assertEqual(risk("firma.gov.pl"), "office")
        self.assertEqual(risk("firma.example", evidence=("payment",)), "money")
        self.assertEqual(risk("firma.example", categories=("insurance",)), "insurer")
        self.assertEqual(risk("poczta.example", my_address="ja@poczta.example"), "main_mail")
        self.assertEqual(risk("firma.example", "Firma", ("newsletter",)), "")


class ApprovalTest(CoreCase):
    """Zatwierdza człowiek; grupowo tylko czyste przypadki."""

    def approve(self, domain, batch=True, seen=None):
        contact = store.contact(self.db, domain)
        seen = seen or (contact["email"] if contact else "")
        return cases.approve(self.db, self.base, {domain: seen}, batch)

    def test_clean_case_in_batch(self):
        self.add("a.example", approve=False)
        self.assertEqual(self.obstacle("a.example"), "not_approved")
        self.assertEqual(self.approve("a.example"), (["a.example"], {}))
        self.assertIsNone(self.obstacle("a.example"))

    def test_batch_skips_cases_needing_attention(self):
        self.add("grupa.example", email="iod@inna.example", approve=False)
        self.add("zakres.example", scope="Tylko rekrutacja.", approve=False)
        self.add("dziwna.example", warnings='["suspicious"]', approve=False)
        self.add("bank.example", checked=1, approve=False)
        self.add("zadanie.example", todo="Pobierz faktury", todo_done=1, approve=False)
        for domain in ("grupa", "zakres", "dziwna", "bank", "zadanie"):
            with self.subTest(domain):
                done, skipped = self.approve(f"{domain}.example")
                self.assertEqual((done, list(skipped.values())), ([], ["single_only"]))
                self.assertEqual(len(self.approve(f"{domain}.example", batch=False)[0]), 1)

    def test_risky_company_needs_confirmation(self):
        self.add("bank.example", approve=False)
        self.assertEqual(self.approve("bank.example", batch=False)[1]["bank.example"], "check_first")
        cases.set_options(self.db, "bank.example", checked=True)
        self.assertEqual(self.approve("bank.example", batch=False)[0], ["bank.example"])

    def test_todo_blocks_until_done(self):
        self.add("a.example")
        cases.set_options(self.db, "a.example", todo="Wykorzystaj punkty")
        self.assertEqual(self.obstacle("a.example"), "todo")
        cases.set_options(self.db, "a.example", todo_done=True)
        self.assertIsNone(self.obstacle("a.example"))
        cases.set_options(self.db, "a.example", todo="Coś innego")  # nowe zadanie, znów czeka
        self.assertEqual(self.obstacle("a.example"), "todo")

    def test_changed_address_loses_approval(self):
        self.add("a.example")
        cases.set_contact(self.db, "a.example", "email", "nowy@a.example")
        self.assertEqual(self.obstacle("a.example"), "not_approved")
        cases.set_contact(self.db, "a.example", "email", "iod@a.example")  # powrót też nie wystarcza
        self.assertEqual(self.obstacle("a.example"), "not_approved")

    def test_address_changed_after_user_saw_it(self):
        self.add("a.example", approve=False)
        _, skipped = self.approve("a.example", seen="stary@a.example")
        self.assertEqual(skipped, {"a.example": "address_changed"})

    def test_bad_values_are_refused(self):
        self.add("a.example")
        for email in ("Biuro <iod@a.example>", "a@a.example, b@b.example", "iod@a", "", "x\n@a.example"):
            with self.subTest(email), self.assertRaises(AppError):
                cases.set_contact(self.db, "a.example", "email", email)
        for options in ({"scope": "zob. https://a.example"}, {"scope": "pisz: x@a.example"},
                        {"brands": "a\nBcc: b"}, {"template": "../x"}, {"decision": "keep"}):
            with self.subTest(options), self.assertRaises(AppError):
                cases.set_options(self.db, "a.example", **options)
        with self.assertRaises(AppError):
            cases.set_contact(self.db, "a.example", "form", url="javascript:alert(1)")


class DuplicateTest(CoreCase):
    """Jedna firma i jeden adres dostają jedno pismo."""

    def test_same_address_under_two_domains(self):
        self.add("a.example", email="iod@grupa.example")
        self.add("b.example", email="IOD@grupa.example")
        self.unlock()
        gmail = FakeGmail()
        self.assertEqual(self.send(gmail), 1)
        self.assertEqual(self.obstacle("b.example"), "already_written")

    def test_same_company_under_subdomain(self):
        self.add("poczta.a.example")
        self.db.execute("UPDATE companies SET root = 'a.example'")
        row = store.company(self.db, "poczta.a.example")
        store.record_sent(self.db, row, "iod@a.example", template="deletion")
        self.add("a.example", email="nowy@a.example")
        self.assertEqual(self.obstacle("a.example"), "already_written")

    def test_trial_does_not_draft_the_same_address_twice(self):
        self.add("a.example", email="iod@grupa.example")
        self.add("b.example", email="iod@grupa.example")
        gmail = FakeGmail()
        self.assertEqual(sending.create_trial(self.job(gmail)), 1)

    def test_bounced_letter_can_go_only_to_another_address(self):
        self.add("a.example")
        self.unlock()
        gmail = FakeGmail()
        self.send(gmail)
        with self.assertRaises(AppError):  # bez zwrotu nie ma drugiego pisma
            cases.mark(self.db, self.base, "a.example", "retry")
        cases.mark(self.db, self.base, "a.example", "bounced")
        cases.mark(self.db, self.base, "a.example", "retry")
        self.assertEqual(self.obstacle("a.example"), "already_written")
        cases.set_contact(self.db, "a.example", "email", "dpo@a.example")
        cases.approve(self.db, self.base, {"a.example": "dpo@a.example"}, False)
        self.assertEqual(self.send(gmail), 1)
        self.assertEqual(gmail.recipients(), ["iod@a.example", "dpo@a.example"])

    def test_sent_letter_cannot_be_undone(self):
        self.add("a.example")
        self.unlock()
        self.send(FakeGmail())
        for what in ("undo", "sent", "nieznane"):
            with self.subTest(what), self.assertRaises(AppError):
                cases.mark(self.db, self.base, "a.example", what)

    def test_form_is_marked_by_user(self):
        self.add("a.example")
        cases.set_contact(self.db, "a.example", "form", url="https://a.example/rodo")
        self.assertEqual(self.obstacle("a.example"), "other_channel")
        cases.mark(self.db, self.base, "a.example", "sent")
        self.assertEqual(self.obstacle("a.example"), "state_sent")


class ImportTest(CoreCase):
    """Analiza trafia prosto do kolejki, bez plików pośrednich."""

    def setUp(self):
        super().setUp()
        self.moment = datetime.now(timezone.utc)

    def run_import(self, data=None):
        stream = io.BytesIO(data or accounts_mbox(self.moment))
        return importing.import_stream(self.db, stream, moment=self.moment)

    def test_companies_are_saved(self):
        result = self.run_import()
        self.assertEqual((result["companies"], result["new"], result["messages"]), (3, 3, 7))
        row = store.company(self.db, "sklep.test")
        self.assertEqual(row["status"], "active")
        self.assertIn("payment", json.loads(row["evidence"]))
        self.assertEqual(json.loads(row["subscription"])["cycle"], "monthly")
        self.assertEqual(json.loads(store.company(self.db, "bank.test")["warnings"]),
                         ["suspicious", "spam"])

    def test_second_import_keeps_decisions_and_history(self):
        self.run_import()
        cases.decide(self.db, {"sklep.test": "keep"})
        self.assertEqual(self.run_import()["new"], 0)
        self.assertEqual(store.company(self.db, "sklep.test")["decision"], "keep")

    def test_bad_file_changes_nothing(self):
        self.run_import()
        with self.assertRaises(AppError):
            self.run_import(b"to nie jest poczta\n")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM companies").fetchone()[0], 3)

    def test_unusual_sender_does_not_break_import(self):
        self.run_import(build_message(From='"x\'); DROP TABLE companies;--" <a@b.test>'))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM companies").fetchone()[0], 1)


class BaseTest(CoreCase):
    """Baza Datenanfragen: tylko dokładna domena, zawsze ze źródłem i datą."""

    def fill(self, *records):
        self.base = base_of(*records)
        return cases.refresh_contacts(self.db, self.base)

    def add_bare(self, domain):
        self.db.execute("INSERT INTO companies (domain, root) VALUES (?, ?)", (domain, domain))

    def test_match_by_domain_with_source(self):
        self.add_bare("firma.example")
        self.add_bare("firma2.example")
        self.assertEqual(self.fill({"d": ["firma.example"], "n": "Firma2", "e": "iod@firma.example"}), 1)
        contact = store.contact(self.db, "firma.example")
        self.assertEqual((contact["email"], contact["source"], contact["source_date"]),
                         ("iod@firma.example", "datenanfragen", "2026-01-02"))
        self.assertFalse(cases.approved(contact))
        self.assertIsNone(store.contact(self.db, "firma2.example"))

    def test_user_entry_wins(self):
        self.add_bare("firma.example")
        cases.set_contact(self.db, "firma.example", "email", "moj@firma.example")
        self.fill({"d": ["firma.example"], "e": "iod@firma.example"})
        self.assertEqual(store.contact(self.db, "firma.example")["email"], "moj@firma.example")

    def test_changed_base_address_needs_new_approval(self):
        self.add_bare("firma.example")
        cases.decide(self.db, {"firma.example": "delete"})
        self.fill({"d": ["firma.example"], "e": "iod@firma.example"})
        cases.approve(self.db, self.base, {"firma.example": "iod@firma.example"}, True)
        self.assertIsNone(self.obstacle("firma.example"))
        self.fill({"d": ["firma.example"], "e": "nowy@firma.example"})
        self.assertEqual(self.obstacle("firma.example"), "not_approved")

    def test_form_letter_and_country(self):
        form = {"d": ["f.example"], "f": "https://f.example/form", "m": "webform", "e": "x@f.example"}
        post = {"d": ["l.example"], "m": "letter", "e": "x@l.example"}
        german = {"d": ["k.example"], "c": ["de"], "e": "de@k.example"}
        polish = {"d": ["k.example"], "c": ["pl"], "e": "pl@k.example"}
        for domain in ("f.example", "l.example", "k.example"):
            self.add_bare(domain)
        self.fill(form, post, german, polish)
        channels = [store.contact(self.db, d)["channel"] for d in ("f.example", "l.example")]
        self.assertEqual(channels, ["form", "letter"])
        self.assertEqual(store.contact(self.db, "k.example")["email"], "pl@k.example")

    def test_bundled_copy(self):
        base = companies.load()
        self.assertGreater(len(base.records), 2000)
        for record in base.records:
            contact = base.contact(record)
            if contact["channel"] == "email":
                self.assertTrue(contact["email"])

    def test_convert_checks_values(self):
        good = {"web": "https://www.a.example/", "name": "A", "email": "iod@a.example",
                "runs": ["b.example", "Marka B"], "sources": ["https://a.example/p"]}
        bad = {"web": "https://c.example", "email": "nie adres", "webform": "javascript:x"}
        profile = {"web": "https://portal.example/users/firma", "email": "x@y.example"}
        raw = [good, bad, profile, "tekst", {"web": 5}] + [good] * 1000
        records = companies.convert(raw, "2026-01-01")["records"]
        self.assertEqual(records[0]["d"], ["a.example", "b.example"])
        self.assertEqual((records[-1]["e"], records[-1]["f"]), ("", ""))
        self.assertEqual(len(records), 1002)
        with self.assertRaises(AppError):
            companies.convert([good], "2026-01-01")


class StoreTest(CoreCase):
    """Baza i folder danych."""

    def test_newer_database_is_refused(self):
        self.db.execute("PRAGMA user_version = 99")
        with self.assertRaises(AppError), store.opened(self.paths):
            pass

    def test_old_decision_is_converted(self):
        self.add("a.example")
        self.db.execute("UPDATE companies SET decision = 'protect'")
        self.db.execute("ALTER TABLE letters DROP COLUMN content")
        self.db.execute("PRAGMA user_version = 1")
        with store.opened(self.paths) as db:
            self.assertEqual(store.company(db, "a.example")["decision"], "keep")
        self.assertEqual(self.obstacle("a.example"), "protected")

    def test_transaction_is_all_or_nothing(self):
        self.add("a.example")
        with self.assertRaises(AppError):
            cases.decide(self.db, {"a.example": "keep", "brak.example": "keep"})
        self.assertEqual(store.company(self.db, "a.example")["decision"], "delete")

    def test_unique_letter_per_company(self):
        self.add("a.example")
        row = store.company(self.db, "a.example")
        store.save_letter(self.db, row, state="draft", template="deletion")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("INSERT INTO letters (domain, kind, root, template, state, changed_at)"
                            " VALUES ('a.example', 'first', 'x', 'x', 'x', 'x')")

    def test_delete_all_leaves_foreign_files(self):
        self.db.close()
        foreign = self.paths.root / "moje.txt"
        foreign.write_text("x")
        paths.delete_all(self.paths)
        self.assertEqual(list(self.paths.root.iterdir()), [foreign])


if __name__ == "__main__":
    unittest.main()
