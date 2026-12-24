"""Testy czytania MBOX. Wyłącznie dane syntetyczne."""

import io
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from inbox_inventory import reader
from inbox_inventory.reader import ReadStats, read_headers, read_stream
from synthetic_mbox import build_message, sample_mbox


def scan(data):
    """Czyta bajty z pamięci i zwraca (wiadomości, liczniki)."""
    stats = ReadStats()
    return list(read_stream(io.BytesIO(data), stats)), stats


def scan_one(**kwargs):
    """Buduje i czyta jedną wiadomość."""
    messages, stats = scan(build_message(**kwargs))
    if len(messages) != 1:
        raise AssertionError(f"Oczekiwano 1 wiadomości, jest {len(messages)}")
    return messages[0], stats


class SplittingTest(unittest.TestCase):
    """Podział pliku na wiadomości."""

    def test_sample_counts(self):
        _, stats = scan(sample_mbox())
        expected = ReadStats(
            messages=6,
            decode_errors=1,
            date_errors=2,
            fallback_dates=2,
            missing_senders=1,
            rejected_separators=1,
        )
        self.assertEqual(stats, expected)

    def test_empty_file(self):
        self.assertEqual(scan(b""), ([], ReadStats()))

    def test_file_that_is_not_mbox(self):
        self.assertEqual(scan(b"zwykly tekst\ndruga linia\n")[0], [])

    def test_file_cut_inside_headers(self):
        messages, _ = scan(valid_separator() + b"\nSubject: Koniec")
        self.assertEqual(messages[0].subject, "Koniec")

    def test_crlf(self):
        data = build_message() + build_message(Subject="Drugi")
        messages, _ = scan(data.replace(b"\n", b"\r\n"))
        self.assertEqual([m.subject for m in messages], ["Test", "Drugi"])

    def test_separator_without_timezone(self):
        separator = b"From a@example.com Mon Jan  6 04:49:45 2020"
        self.assertEqual(scan_one(separator=separator)[1].messages, 1)

    def test_from_line_in_body_is_rejected_and_counted(self):
        _, stats = scan_one(body=b"From now on\nSubject: falszywy")
        self.assertEqual(stats.rejected_separators, 1)

    def test_escaped_separator_in_body_is_ignored(self):
        _, stats = scan_one(body=b">" + valid_separator())
        self.assertEqual(stats.rejected_separators, 0)

    def test_headers_in_body_are_ignored(self):
        body = b"From: Oszust <x@example.pl>\nSubject: falszywy"
        message, _ = scan_one(body=body)
        self.assertEqual(message.sender_address, "kontakt@example.com")
        self.assertEqual(message.subject, "Test")

    def test_body_is_not_in_results(self):
        message, _ = scan_one(body=b"TAJNA-TRESC")
        self.assertNotIn("TAJNA-TRESC", repr(message))


class LimitsTest(unittest.TestCase):
    """Limity chroniące pamięć."""

    def test_separator_inside_long_line_is_not_a_boundary(self):
        body = b"x" * reader.CHUNK_SIZE + valid_separator()
        _, stats = scan_one(body=body)
        self.assertEqual(stats.rejected_separators, 0)

    def test_long_header_line_is_joined(self):
        subject = "a" * (reader.CHUNK_SIZE + 100)
        self.assertEqual(scan_one(Subject=subject)[0].subject, subject)

    def test_too_large_headers_are_cut_and_counted(self):
        extra = [("X-Smieci", "a" * reader.MAX_HEADER_BYTES), ("To", "za-limitem")]
        messages, stats = scan(build_message(To=None, extra=extra) + build_message())
        self.assertEqual(messages[0].subject, "Test")
        self.assertEqual(messages[0].to, "")
        self.assertEqual(len(messages), 2)
        self.assertEqual(stats.truncated_headers, 1)

    def test_too_long_encoded_text_is_not_decoded(self):
        subject = "=?utf-8?q?a?= " * 10_000
        message, stats = scan_one(Subject=subject)
        self.assertEqual(message.subject, subject.strip())
        self.assertEqual(stats.decode_errors, 1)

    def test_nested_comments_do_not_stop_scan(self):
        message, _ = scan_one(From="(" * 50_000 + " <a@example.com>")
        self.assertEqual(message.sender_address, "a@example.com")


class DecodingTest(unittest.TestCase):
    """Kodowanie tekstu."""

    def assert_subject(self, raw, expected, errors=0):
        message, stats = scan_one(Subject=raw)
        self.assertEqual(message.subject, expected)
        self.assertEqual(stats.decode_errors, errors)

    def test_quoted_printable(self):
        self.assert_subject("=?UTF-8?Q?Za=C5=BC=C3=B3=C5=82=C4=87?=", "Zażółć")

    def test_base64(self):
        self.assert_subject("=?UTF-8?B?xbzDs8WCdw==?=", "żółw")

    def test_iso_8859_2(self):
        self.assert_subject("=?ISO-8859-2?Q?=BF=F3=B3w?=", "żółw")

    def test_folded_words_join_without_space(self):
        self.assert_subject("=?UTF-8?Q?Za=C5=BC?=\n =?UTF-8?Q?=C3=B3=C5=82=C4=87?=", "Zażółć")

    def test_folded_plain_text_keeps_space(self):
        self.assert_subject("Pierwsza\n\tdruga", "Pierwsza druga")

    def test_plain_text_next_to_encoded(self):
        self.assert_subject("Konto: =?UTF-8?Q?=C5=BC=C3=B3=C5=82w?= ok", "Konto: żółw ok")

    def test_raw_utf8(self):
        self.assert_subject("Żółw", "Żółw")

    def test_raw_bytes_that_are_not_utf8(self):
        self.assert_subject(b"\xbf\xf3w", "\ufffd\ufffdw", errors=1)

    def test_unknown_charset(self):
        self.assert_subject("=?nieznane?B?YWJj?=", "=?nieznane?B?YWJj?=", errors=1)

    def test_broken_base64(self):
        self.assert_subject("=?utf-8?B?a?=", "=?utf-8?B?a?=", errors=1)

    def test_encoded_control_characters_become_spaces(self):
        self.assert_subject("=?UTF-8?Q?a=0D=0Ab=00c?=", "a b c")

    def test_header_names_ignore_case(self):
        message, _ = scan_one(Subject=None, extra=[("SUBJECT", "Duze")])
        self.assertEqual(message.subject, "Duze")


class SenderTest(unittest.TestCase):
    """Nazwa i adres nadawcy."""

    def assert_sender(self, raw, name, address):
        message, _ = scan_one(From=raw)
        self.assertEqual((message.sender_name, message.sender_address), (name, address))

    def test_encoded_name(self):
        self.assert_sender("=?UTF-8?Q?=C5=BB=C3=B3=C5=82w?= <A@Example.COM>", "Żółw", "a@example.com")

    def test_address_only(self):
        self.assert_sender("a@example.com", "", "a@example.com")

    def test_address_in_quoted_name(self):
        self.assert_sender('"bank@example.pl" <x@example.org>', "bank@example.pl", "x@example.org")

    def test_address_in_unquoted_name(self):
        self.assert_sender("bank@example.pl <x@example.org>", "bank@example.pl", "x@example.org")

    def test_address_in_encoded_name(self):
        raw = "=?UTF-8?Q?=3Cbank=40example.pl=3E?= <x@example.org>"
        self.assert_sender(raw, "<bank@example.pl>", "x@example.org")

    def test_escaped_quotes_in_name(self):
        self.assert_sender(r'"Sklep \"Test\"" <a@example.com>', 'Sklep "Test"', "a@example.com")

    def test_address_with_comment(self):
        self.assert_sender("a@example.com (Sklep)", "Sklep", "a@example.com")

    def test_unquoted_comma_in_name(self):
        self.assert_sender("Firma, Sp. z o.o. <b@example.org>", "Firma, Sp. z o.o.", "b@example.org")

    def test_missing_closing_bracket_is_tolerated(self):
        self.assert_sender("Nazwa <a@example.com", "Nazwa", "a@example.com")

    def test_missing_or_invalid_sender(self):
        for raw in (None, "", "bez adresu", "Nazwa <bez-malpy>"):
            with self.subTest(raw=raw):
                message, stats = scan_one(From=raw)
                self.assertEqual(message.sender_address, "")
                self.assertEqual(stats.missing_senders, 1)


class DateTest(unittest.TestCase):
    """Daty w UTC i data zastępcza."""

    FALLBACK = datetime(2020, 1, 6, 4, 49, 45, tzinfo=timezone.utc)

    def test_date_is_converted_to_utc(self):
        message, stats = scan_one()
        self.assertEqual(message.date, datetime(2020, 1, 4, 11, tzinfo=timezone.utc))
        self.assertEqual(stats.date_errors, 0)

    def test_date_without_timezone_is_utc(self):
        message, _ = scan_one(Date="Sat, 04 Jan 2020 12:00:00")
        self.assertEqual(message.date, datetime(2020, 1, 4, 12, tzinfo=timezone.utc))

    def test_bad_dates_use_separator(self):
        bad = (None, "", "nie data", "Sat, 32 Jan 2020 12:00:00 +0000",
               "Sat, 04 Jan 2020 12:00:00 +9999", "Fri, 31 Dec 9999 23:00:00 -0500")
        for raw in bad:
            with self.subTest(raw=raw):
                message, stats = scan_one(Date=raw)
                self.assertEqual(message.date, self.FALLBACK)
                self.assertEqual((stats.date_errors, stats.fallback_dates), (1, 1))

    def test_separator_timezone_is_used(self):
        separator = b"From 1@xxx Mon Jan 06 04:49:45 +0200 2020"
        message, _ = scan_one(Date=None, separator=separator)
        self.assertEqual(message.date.hour, 2)

    def test_both_dates_invalid(self):
        separator = b"From 1@xxx Mon Jan 99 04:49:45 +0000 2020"
        message, stats = scan_one(Date=None, separator=separator)
        self.assertIsNone(message.date)
        self.assertEqual((stats.date_errors, stats.fallback_dates), (1, 0))


class OtherHeadersTest(unittest.TestCase):
    """Etykiety, uwierzytelnienie, wypisanie z listy."""

    def test_labels_encoded_as_whole(self):
        extra = [("X-Gmail-Labels", "=?UTF-8?Q?Odebrane,Wa=C5=BCne,_Spam?=")]
        self.assertEqual(scan_one(extra=extra)[0].labels, ("Odebrane", "Ważne", "Spam"))

    def test_missing_optional_headers(self):
        message, _ = scan_one()
        self.assertEqual((message.labels, message.auth_results), ((), ()))
        self.assertFalse(message.list_unsubscribe)

    def test_list_unsubscribe(self):
        extra = [("List-Unsubscribe", "<https://example.com/x>")]
        self.assertTrue(scan_one(extra=extra)[0].list_unsubscribe)

    def test_auth_results_keep_file_order(self):
        extra = [
            ("Authentication-Results", "mx.google.com;\n dmarc=pass"),
            ("Authentication-Results", "inny.test; dmarc=fail"),
        ]
        expected = ("mx.google.com; dmarc=pass", "inny.test; dmarc=fail")
        self.assertEqual(scan_one(extra=extra)[0].auth_results, expected)


class FileModeTest(unittest.TestCase):
    """Plik źródłowy jest tylko czytany."""

    def test_file_is_opened_read_only_and_unchanged(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.mbox"
            path.write_bytes(sample_mbox())
            with mock.patch("builtins.open", wraps=open) as opened:
                messages = list(read_headers(path, ReadStats()))
            opened.assert_called_once_with(path, "rb")
            self.assertEqual(len(messages), 6)
            self.assertEqual(path.read_bytes(), sample_mbox())


def valid_separator():
    """Poprawna linia rozdzielająca, bez znaku końca linii."""
    return b"From 2@xxx Tue Jan 07 04:49:45 +0000 2020"


if __name__ == "__main__":
    unittest.main()
