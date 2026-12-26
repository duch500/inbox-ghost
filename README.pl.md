# 👻 inbox-ghost

**[English](README.md)** · Polski

inbox-ghost znajduje w Twojej poczcie Gmail firmy, które mogą mieć Twoje dane. Potem pomaga wysłać im gotowe pisma: prośbę o usunięcie danych albo o koniec reklam.

Program działa na Twoim komputerze, w oknie przeglądarki, po polsku i angielsku. Prowadzi krok po kroku, więc nie musisz znać się na komputerach.

![Okno programu z podpowiedzią, co teraz zrobić](docs/img/decide-pl.png)

## Zanim zaczniesz

- **Usunięcia konta nie da się cofnąć.** Możesz stracić zakupy, gry, punkty, bilety i pieniądze na koncie. Najpierw sprawdź, co tam masz.
- **To nie jest porada prawna.** Pisma powołują się na RODO, czyli unijne przepisy o ochronie danych. Firma może zachować część danych, gdy wymaga tego prawo.
- **Twoja poczta zostaje na komputerze.** Program jej nikomu nie wysyła. Żadne pismo nie wyjdzie bez Twojej zgody.

Potrzebujesz konta Gmail i komputera z Windows albo macOS.

## 1. Zainstaluj

### Windows

1. **Zainstaluj Pythona.** To darmowy dodatek, bez którego program nie ruszy. Wejdź na [python.org/downloads](https://www.python.org/downloads/), pobierz go i zainstaluj. Jeśli zobaczysz opcję „Add python.exe to PATH”, zaznacz ją.
2. **Pobierz inbox-ghost.** Na górze tej strony kliknij zielony przycisk **Code**, a potem **Download ZIP**.
3. **Rozpakuj plik.** Kliknij go prawym przyciskiem myszy i wybierz „Wyodrębnij wszystkie”.
4. **Uruchom.** W rozpakowanym folderze kliknij dwukrotnie `start-windows.bat`.

Windows może pokazać ostrzeżenie „System Windows ochronił ten komputer”, bo program nie ma płatnego podpisu. Jeśli plik pochodzi z tej strony, wybierz „Więcej informacji”, a potem „Uruchom mimo to”.

### macOS

1. **Zainstaluj Pythona.** To darmowy dodatek, bez którego program nie ruszy. Wejdź na [python.org/downloads](https://www.python.org/downloads/), pobierz go i zainstaluj.
2. **Pobierz inbox-ghost.** Na górze tej strony kliknij zielony przycisk **Code**, a potem **Download ZIP**.
3. **Rozpakuj plik** dwuklikiem, jeśli system nie zrobił tego sam.
4. **Uruchom.** W rozpakowanym folderze kliknij dwukrotnie `start-macos.command`.

macOS za pierwszym razem zablokuje plik, bo program nie ma płatnego podpisu. Jeśli plik pochodzi z tej strony, otwórz Ustawienia systemowe > Prywatność i ochrona, przewiń w dół i kliknij „Otwórz mimo to”.

### Co zobaczysz

Otworzy się czarne okno z tekstem, a po chwili przeglądarka z programem. **Nie zamykaj czarnego okna**, dopóki pracujesz. Za pierwszym razem program pobiera z internetu mały dodatek, który bezpiecznie przechowuje logowanie.

![Ekran powitalny: wybór języka i wyglądu](docs/img/welcome-pl.png)

## 2. Pobierz kopię swojej poczty

1. Wejdź na [takeout.google.com](https://takeout.google.com/) i zaloguj się.
2. Odznacz wszystko, a potem zaznacz tylko **Pocztę** (Mail).
3. Przejdź dalej i wybierz jednorazowy eksport, wysłanie linku e-mailem oraz typ `.zip`. Ustaw największy dostępny rozmiar, żeby dostać jeden plik.
4. Utwórz eksport. Google przygotowuje go od kilku minut do kilku dni i przyśle Ci link. Link działa około 7 dni.
5. Pobierz plik i rozpakuj go. W środku jest plik z końcówką `.mbox`.

Ten plik zawiera całą Twoją pocztę. Nikomu go nie wysyłaj i usuń go, gdy skończysz.

## 3. Cztery kroki w programie

W każdym kroku ramka **„Co teraz zrobić”** pokazuje następną czynność. Wszystko zapisuje się samo, więc możesz przerwać i wrócić.

### Krok 1: Wczytaj

Wpisz swój adres i wskaż plik `.mbox`. Duża skrzynka może się wczytywać kilka minut.

### Krok 2: Zdecyduj

Przy każdej firmie wybierz jedną z czterech opcji. Sama decyzja niczego nie wysyła.

| Klawisz | Decyzja | Co to znaczy |
|---|---|---|
| `1` | usuń | poprosisz firmę o usunięcie konta i danych |
| `2` | ogranicz | konto zostaje, ale firma ma przestać wysyłać reklamy i prośby o opinię |
| `3` | zostaw | nic się nie dzieje, program nie napisze do tej firmy |
| `4` | śmieć | podejrzana wiadomość lub spam, program ją pomija |

Możesz klikać albo używać klawiatury. Po cyfrze program sam przechodzi do następnej firmy. Strzałki `↑` `↓` zmieniają firmę, `0` usuwa decyzję, a `Z` cofa pomyłkę.

### Krok 3: Sprawdź

Program pokazuje adres każdej firmy, skąd go ma, i treść pisma. Pismo wyjdzie tylko na adres, który zatwierdzisz. Banki, urzędy i sklepy wymagają osobnego potwierdzenia, że niczego nie stracisz.

![Krok 3: adresy i pisma do zatwierdzenia](docs/img/check-pl.png)

### Krok 4: Wyślij i śledź

Wybierz jeden ze sposobów:

- **Ręcznie, bez konfiguracji.** Najprostszy na początek. Przycisk otwiera gotową wiadomość w Gmailu. Ty klikasz tam „Wyślij”, wracasz do programu i klikasz „Wysłane”.
- **Automatycznie przez Gmaila.** Dobry przy wielu firmach. Wymaga jednorazowego połączenia, około 10 minut.

![Krok 4: wysyłka ręczna](docs/img/send-pl.png)

Firma ma zwykle miesiąc na odpowiedź. Program nie czyta Twojej skrzynki, więc gdy ktoś odpowie, kliknij „Odpowiedzieli”. Po miesiącu bez odpowiedzi przygotuje ponaglenie.

## Połączenie z Gmailem (nieobowiązkowe)

W kroku 4 wybierz „Automatycznie przez Gmaila”, a potem „Połącz krok po kroku”. Program otwiera kolejne strony Google i mówi, co na nich kliknąć. Tworzysz własny, bezpłatny dostęp, więc nikt inny go nie dostaje.

Warto wiedzieć:

- Google pokaże ekran „Google nie zweryfikowało tej aplikacji”. To normalne, bo to Twoja własna aplikacja.
- Po 7 dniach trzeba zalogować się ponownie. Wystarczy przycisk „Zaloguj ponownie”.
- Przed prawdziwą wysyłką program wyśle test do Ciebie i utworzy próbne szkice. Przeczytaj je w Gmailu, ale nie wysyłaj ich stamtąd.
- Program wysyła najwyżej 40 pism na 24 godziny, z przerwami. Zmienisz to przyciskiem „Zmień limit”, ale powyżej 40 rośnie ryzyko, że Google na dobę zablokuje Ci wysyłanie.

Gdy skończysz, wybierz Ustawienia > „Odłącz Gmaila”.

## Gdy coś nie działa

| Co widzisz | Co zrobić |
|---|---|
| „Potrzebny jest Python 3.11 lub nowszy” | Zainstaluj Pythona (punkt 1), a potem uruchom program ponownie. |
| „Najpierw rozpakuj pobrany plik ZIP” | Zamknij okno, kliknij plik ZIP prawym przyciskiem myszy, wybierz „Wyodrębnij wszystkie” i uruchom program z nowego folderu. |
| „W pliku nie ma maili” albo „To jest spakowane archiwum” | Rozpakuj pobrane archiwum i wybierz plik `.mbox`, a nie `.zip`. |
| „Program jest wyłączony” | Czarne okno zostało zamknięte. Uruchom program ponownie, Twoje decyzje są zapisane. |
| „Logowanie wygasło” | Krok 4 > „Zaloguj ponownie”. |
| „Gmail odmówił (kod 429)” | To dzienny limit Gmaila. Spróbuj jutro. |
| „Nie wiadomo, czy pismo wyszło” | Zajrzyj w Gmailu do folderu Wysłane, a potem kliknij „Jednak wyszło” albo „Nie wyszło, zacznij od nowa”. |
| „Brak bezpiecznego magazynu haseł” | Wybierz wysyłkę ręczną albo uruchom program ponownie z włączonym internetem. |
| Pismo wróciło z błędem | Kliknij „Zwrócone”, a potem „Wyślij na inny adres”. |

## Pytania

**Czy program usuwa moje konta?** Nie. Wysyła prośbę, a konto usuwa firma.

**Czy znajdzie wszystkie firmy?** Nie. Ocenia tematy maili i kilka innych informacji, więc część pominie.

**Skąd zna adresy firm?** Z publicznej bazy [Datenanfragen](https://github.com/datenanfragen/data). Gdy adresu brakuje, kliknij „Podaj adres” i wklej tekst polityki prywatności firmy: program znajdzie w nim adres na Twoim komputerze. Możesz też wpisać adres ręcznie albo pozwolić programowi poszukać go w polityce prywatności na stronie firmy. Firma widzi wtedy zwykłą wizytę z Twojego łącza, ale nie Twoje imię ani e-mail.

**Czy działa bez internetu?** Wczytywanie poczty i decyzje tak. Internet jest potrzebny do wysyłania i szukania adresów. [Dokładna lista połączeń](docs/ADVANCED.pl.md#kiedy-i-z-czym-program-się-łączy).

**Jak usunąć program i moje dane?** Najpierw Ustawienia > „Usuń moje dane”, potem skasuj folder programu, plik `.mbox` i pobrane archiwum.

**Mogę najpierw popróbować?** Tak, jest [tryb demo](docs/ADVANCED.pl.md#tryb-demo) z wymyślonymi firmami.

## Wesprzyj program

inbox-ghost jest darmowy i taki zostanie. Jeśli Ci pomógł, możesz wesprzeć autora przez [GitHub Sponsors](https://github.com/sponsors/duch500). Przycisk „Wesprzyj na GitHubie” jest też w Ustawieniach. To dobrowolne i nie odblokowuje dodatkowych funkcji.

## Pomoc i bezpieczeństwo

Znalazłeś(-aś) błąd? Załóż zgłoszenie w karcie **Issues**. Nie dołączaj swojej poczty ani zrzutów ekranu z prawdziwymi firmami. Problemy z bezpieczeństwem zgłaszaj według [SECURITY.md](SECURITY.md).

[Dla zaawansowanych](docs/ADVANCED.pl.md) · [Lista zmian](CHANGELOG.md) · [Licencja MIT](LICENSE) · [Obce składniki](THIRD_PARTY.md)
