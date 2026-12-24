# Decyzje techniczne

> **English:** Technical decisions, for developers. This document is in Polish; the user documentation in English starts in the [README](../README.md).

**Nazwa pakietu zostaje `inbox_inventory`.** Dzięki temu dotychczasowe polecenia działają. Program dla użytkownika nazywa się inbox-ghost.

**Jedna baza SQLite w folderze danych systemu.** Jest w bibliotece standardowej, przetrwa przerwanie pracy i zapisuje każdą zmianę od razu.

**Gmail bez bibliotek Google.** Program potrzebuje kilku zapytań HTTPS, więc wystarczy biblioteka standardowa. Mniej obcego kodu ma dostęp do tokenu.

**Zależności: `keyring` i `certifi` (tylko macOS).** `keyring` zapisuje token w magazynie haseł Windows i macOS; pisanie tego samemu byłoby ryzykowne. `certifi` daje certyfikaty Pythonowi z python.org na macOS, który ich nie ma. Analiza MBOX i okno działają bez obu.

**W magazynie haseł tylko to, co niezbędne.** Windows ogranicza wpis do 2560 bajtów, czyli 1280 znaków w zapisie używanym przez `keyring`. Zapisujemy identyfikator klienta, jego sekret i token odświeżania; za długi wpis jest odrzucany z komunikatem.

**Zakres Gmaila zostaje `gmail.compose`.** Sprawdzono w dokumentacji Google 24.12.2026:

| | `gmail.send` (sensitive) | `gmail.compose` (restricted) |
|---|---|---|
| wysłanie wiadomości | tak | tak |
| utworzenie i wysłanie szkicu (`drafts.create`, `drafts.send`) | nie | tak |
| sprawdzenie zalogowanego konta (`getProfile`) | nie | tak |
| pominięcie szkicu skasowanego w Gmailu | nie | tak |
| ponowna wysyłka tego samego szkicu niemożliwa | nie | tak |

Z `gmail.send` zniknęłyby zabezpieczenia oparte na szkicach. Użytkownik ma własnego klienta w trybie testowym, więc weryfikacja Google nie jest potrzebna.
Źródła: developers.google.com/workspace/gmail/api/auth/scopes oraz opisy `users.drafts.send` i `users.getProfile`.

**Nie ma automatycznego zatwierdzania adresów.** Zawsze zatwierdza człowiek, pojedynczo albo grupą.

**Jeden adres dostaje jedno pismo.** Jeśli dwie domeny mają ten sam adres kontaktowy, drugie pismo jest blokowane. Wniosek dotyczy adresu e-mail użytkownika, więc drugie byłoby powtórzeniem.

**Otwarcie wiadomości w Gmailu ręcznie blokuje wysyłkę automatyczną** tej firmy, dopóki użytkownik nie kliknie "Wysłane" albo "Nie wysłałem(-am)". Inaczej mogłyby wyjść dwa pisma.

**Dwa zestawy pism.** Stary raport HTML zachowuje swoje szablony. Pisma w oknie są osobne, bo mają działać także bez konta w firmie.

**Plik MBOX trafia do programu strumieniem z przeglądarki.** Użytkownik wybiera go zwykłym oknem wyboru, a program czyta go w locie i nie zapisuje kopii.

**Kopia bazy Datenanfragen jest w repo** (`core/data/companies.json`, ok. 0,6 MB, 2742 firmy, stan z 24.12.2026). Zostały tylko pola używane przez program. Dopasowanie wymaga dokładnie tej samej domeny. Adresy ze ścieżką, czyli zwykle profile w cudzych serwisach, są pominięte. Kopię odświeża `tools/build_companies.py`, a u użytkownika polecenie `update-base`.

**Szukanie adresu na stronie firmy** zaczyna się od strony głównej, idzie najwyżej na trzy strony o prywatności w tej samej domenie i wybiera adres stojący przy tekście o ochronie danych. Bez takiej strony wynik jest pusty: program nie zgaduje.

**Połączenie ze sprawdzonym adresem IP.** Program sprawdza, czy adres strony jest publiczny, i łączy się dokładnie z nim. Inaczej adres mógłby się zmienić między sprawdzeniem a połączeniem.

**Limit wpisu w Windows Credential Manager** zmierzony 24.12.2026 zmyślonym wpisem: 1280 znaków przechodzi, 1281 już nie. Najdłuższy możliwy zestaw danych Google mieści się w limicie (test w `tests/test_net.py`).

**Link `mailto:` najwyżej 2000 znaków, link do Gmaila 6000.** Najdłuższe pismo (usunięcie, po polsku) daje ok. 2200 znaków, więc mieści się w linku do Gmaila, a w `mailto:` nie. Program proponuje wtedy kopiowanie.

**Okno to lokalny serwer z biblioteki standardowej i strona bez frameworka.** Nic nie trzeba instalować ani budować, a cały kod strony da się przeczytać w jednym pliku.

**Wysyłka sprawdza wszystko po przerwie, a nie przed nią.** Dzięki temu zmiana zdania w trakcie przerwy 30-90 s zatrzymuje pismo.

**Firmy wymagające ostrożności rozpoznaje ogólna lista:** słowa w nazwie i domenie, kategorie bazy Datenanfragen, płatności w mailach i dostawca skrzynki użytkownika. Woli ostrzec za często.

**Program wyłącza się godzinę po zamknięciu okna**, o ile nic nie wysyła.

**Tryb demo jest częścią programu.** Pozwala wypróbować wszystko bez własnych danych; ma osobny folder tymczasowy i udawanego Gmaila.

**Cztery decyzje: usuń, ogranicz, zostaw, śmieć.** Mniej opcji to szybsze decyzje. „Zostaw” jest twardą blokadą: do firmy ani na adresy w jej domenie nie powstanie pismo. Lista „nie ruszaj” w Ustawieniach obejmuje domeny spoza skrzynki.

**Decyzje z klawiatury widać od razu, a zapisują się po kolei.** Inaczej szybkie naciskanie cyfr trafiałoby dwa razy w tę samą firmę.

**Pliki do dwukliku tworzą środowisko `.venv` obok programu** i instalują w nim tylko `keyring` (na macOS także `certifi`). Gdy to się nie uda, program działa z wysyłką ręczną.

**Akcje w GitHub Actions mają przypięte skróty commitów**, a zadanie ma tylko prawo odczytu.

## Audyt bezpieczeństwa z 24.12.2026

Przegląd potwierdził 14 błędów. Wszystkie naprawiono, a błędy w Pythonie mają testy. Najważniejsze zasady, które z niego wynikły:

- **Szkic, którego nie ma w Gmailu, nadal blokuje firmę i adres.** Użytkownik mógł go wysłać tam sam. Rozstrzyga człowiek: „Jednak wyszło” albo „Nie wyszło”.
- **Ostatnia kontrola i zapis stanu są jedną operacją tuż przed wysłaniem szkicu.** Zmiana decyzji, adresu lub blokady w trakcie rozmowy z Gmailem zatrzymuje pismo.
- **Szkic pamięta skrót treści.** Po zmianie podpisu, języka lub zakresu stary szkic nie wyjdzie. Poprawki zrobione w Gmailu nadal działają.
- **Limit dobowy liczy też pisma otwarte ręcznie i te o nieznanym wyniku.**
- **Strona firmy nie może zatrzymać programu**: ograniczone wzorce, 1 MB i 30 sekund na firmową stronę.

Świadomie zostaje: ciasteczka przeglądarki nie rozróżniają portów, więc wrogi program działający już na tym komputerze mógłby poznać ciasteczko okna. Taki program i tak ma dostęp do plików użytkownika (zobacz `SECURITY.md`).

## Prowadzenie użytkownika

**Podpowiedzi są w zwykłym oknie, a nie w osobnym kreatorze.** Nowa osoba widzi jedną bieżącą czynność i jeden główny przycisk, a przy setkach firm nadal ma pełną listę. Podpowiedzi można ukryć.

**Stan podpowiedzi wynika z danych.** Odhaczenia nie są osobno zapisywane, więc zawsze zgadzają się z tym, co naprawdę zrobiono. Czynności, których program nie może sprawdzić, nie mają odhaczenia.

**Limit dobowy od 1 do 200, zalecany 40.** Gmail pozwala na 500 maili na dobę, razem ze zwykłą pocztą użytkownika (support.google.com/mail/answer/22839). 200 zostawia zapas, a powyżej 40 okno ostrzega i prosi o potwierdzenie.

**Dane z okna są sprawdzane dwa razy:** w przeglądarce, żeby szybko podpowiedzieć poprawkę, i w programie, który nie ufa przeglądarce. Lista pól, ich typów i długości jest w `window/api.py`.

**Adres z wklejonego tekstu zamiast podłączania AI.** Adresy e-mail da się znaleźć zwykłym wzorcem, a model językowy mógłby adres zmyślić i pismo z danymi trafiłoby do obcej osoby. Lokalny model wymagałby też osobnej instalacji. Wklejony tekst nie jest zapisywany ani wysyłany. „Zapisz i zatwierdź” korzysta z tych samych blokad co zwykłe zatwierdzenie.

**Teksty plików startowych są w `inbox_inventory/start_messages/`.** Windows i macOS pokazują te same teksty po polsku i angielsku. Plik `.bat` ma tylko znaki ASCII, bo `cmd` źle czyta w nim polskie litery. Wyjątkiem jest komunikat o nierozpakowanym archiwum: wtedy innych plików jeszcze nie ma.

**Język czarnego okna:** `--lang`, potem wybór z okna programu, potem język systemu (polski albo angielski).
