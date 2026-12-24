# Specyfikacja analizy i raportu HTML

> **English:** Specification of the analysis and the HTML report, for developers. This document is in Polish; the user documentation in English starts in the [README](../README.md).

> Ten dokument opisuje analizę MBOX i raport HTML. Okno, adresy i wysyłkę opisuje `DECYZJE.md`.

## Cel
Inwentaryzacja kont z jednej skrzynki, a potem ręczne usuwanie lub ograniczanie. Ta część programu niczego nie wysyła, nie usuwa i z niczym się nie łączy. Nie stwierdza, że konto istnieje: pokazuje dowody.

## Struktura
    inbox_inventory/
      __main__.py    argumenty i przebieg
      reader.py      strumieniowe czytanie MBOX, tylko nagłówki
      classify.py    przypisanie sygnałów na podstawie rules.json
      aggregate.py   grupowanie po domenie, status, subskrypcje
      report.py      HTML i CSV
      report_template.html  wygląd i skrypt raportu
      rules.json     frazy PL i EN, wagi (edytowalne)
      templates/{pl,en}/*.txt
    tests/           testy i generator syntetycznego MBOX

## Czytanie (reader.py)
- Plik może mieć wiele GB: czytaj linia po linii, nie ładuj całości, nie używaj `mailbox.mbox`.
- Wiadomość zaczyna się linią `From ` na początku wiersza; nagłówki kończą się pustą linią; resztę pomiń.
- Linia `From ` musi pasować do ścisłego wzorca (nadawca, dzień tygodnia, miesiąc, dzień, godzina, opcjonalna strefa, rok). Inne linie `From ` policz i pomiń.
- Nagłówki: From, To, Subject, Date, List-Unsubscribe, Authentication-Results, X-Gmail-Labels.
- Dekoduj RFC 2047 i kontynuacje linii. Błędne kodowanie lub data nie przerywa skanu: policz i pokaż liczbę błędów.
- Brak lub błąd `Date`: użyj daty z linii `From `, błąd i tak policz.

## Klasyfikacja
- Sygnały mocne: kod logowania, reset hasła, alert logowania, rejestracja/weryfikacja adresu, faktura/płatność.
- Sygnały słabe: newsletter (List-Unsubscribe), zwykły mail.
- Zamknięcie: potwierdzenie usunięcia konta. Uwaga: "potwierdź usunięcie konta" to prośba, nie zamknięcie.
- Dopasowanie bez względu na wielkość liter i polskie znaki, frazy z granicami słów.
- Wiadomości od `--my-address` pomijaj (argument można powtarzać).
- Zamknięcie wyklucza inne sygnały z tej samej wiadomości.
- Odpowiedzi i przekazania (Re:, Odp:, Fwd: itp.) nie są sygnałem mocnym.

## Grupowanie
- Klucz: domena nadawcy sprowadzona do domeny rejestrowanej. Krótka lista sufiksów dwuczłonowych (com.pl, net.pl, org.pl, co.uk itd.) w rules.json.
- Domeny darmowej poczty (gmail.com, wp.pl, o2.pl, onet.pl itd.) pomijaj i podaj ich liczbę. Wyjątek: zostaw wiarygodne wiadomości z sygnałem konta (logowanie, hasło, rejestracja, zamknięcie), ale nie z samą płatnością.

## Status (w tej kolejności)
1. `prawdopodobnie usunięte`: potwierdzenie zamknięcia nowsze niż ostatni sygnał mocny.
2. `prawdopodobnie aktywne`: sygnał mocny z ostatnich 24 miesięcy.
3. `niepewne`: sygnał mocny starszy.
4. `tylko marketing lub korespondencja`: brak sygnałów mocnych.

Wiadomości ze Spamu i `podejrzane` nie liczą się do statusu; zostają w liczbie maili i w ostrzeżeniach.
Okresy 24 miesięcy i 400 dni licz od dnia uruchomienia.

## Subskrypcje
Sygnał płatności z ostatnich 400 dni: oznacz, podaj liczbę płatności, datę ostatniej i przybliżony cykl (miesięczny/roczny/nieregularny). Kwot nie odczytuj.

## Ostrzeżenia
- `podejrzane`: DMARC lub SPF i DKIM bez powodzenia w Authentication-Results. Licz tylko nagłówek dodany przez mx.google.com.
- `tylko spam`: wszystkie wiadomości z domeny mają etykietę Spam. Etykiety mogą być po polsku lub angielsku.

## Wyniki
- `accounts.csv` (UTF-8 z BOM) i `report.html`.
- Kolumny: domena, nazwa nadawcy, status, typy dowodów, pierwszy i ostatni ślad, liczba maili, subskrypcja, ostrzeżenia, przykładowy temat najmocniejszego dowodu.
- W tematach maskuj ciągi 4-8 cyfr oraz tokeny wyglądające na kody.
- CSV: wartości zaczynające się od = + - @ tab lub CR poprzedź apostrofem.

## Raport HTML
- Jeden plik, bez zasobów zewnętrznych. CSP: `default-src 'none'; style-src 'unsafe-inline'; script-src '<skrót SHA-256 skryptu>'; form-action 'none'; base-uri 'none'`.
- Dane wstawiaj jako JSON z zamienionym `<` na `\u003c`; w JS tylko `textContent`, nigdy `innerHTML`.
- Żadnych klikalnych linków ani adresów wziętych z maili.
- Filtrowanie po statusie, sortowanie, wyszukiwarka, licznik.
- Decyzja przy wierszu: usuń / ogranicz / wypisz / zostaw / pomyłka / śmieć. Przyciski w dwóch rzędach po trzy, ponowne kliknięcie cofa wybór. Eksport do CSV: wszystkie serwisy oprócz śmieci. Ostrzeżenie przed zamknięciem karty z niezapisanymi decyzjami.
- Zapis kopii raportu z decyzjami (`report-<data>-<godzina>.html`), żeby można było przerwać i wrócić. Bez zapisu w pamięci przeglądarki.
- Przycisk "Utwórz pisma do wysłania": osobny plik HTML (`report-pisma-<data>-<godzina>.html`) tylko z serwisami "usuń" i "ogranicz". Dla każdego wybór szablonu, podstawione pola i kopiowanie do schowka. Bez wysyłania.
- Praca na wielu serwisach: filtr po decyzji, oznaczenie wszystkich widocznych bez decyzji, cofanie zmian, klawisze 1-6 z przejściem do następnego serwisu bez decyzji.
- Wczytanie decyzji z zapisanego raportu lub pism: uzupełnia tylko puste pola i przyjmuje tylko znane wartości.
- Pisma: data wysłania, przybliżony termin odpowiedzi (miesiąc) i podpowiedź ponaglenia po terminie. Stan pism można zapisać do pliku.
- Przełączniki: język strony (EN/PL) i motyw jasny/ciemny. Początkowo polski i motyw systemu; kopie zachowują wybór.
- Pola: {firma} {email_konta} {data} {imie_nazwisko}. Adres i imię użytkownik wpisuje raz na stronie z pismami; nie zapisuj ich w plikach.
