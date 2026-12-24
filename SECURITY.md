# Security

**[Polski](#polski)** · **[English](#english)**

## Polski

### Zgłaszanie błędów

Użyj prywatnego zgłoszenia: karta **Security** repozytorium, przycisk **Report a vulnerability**. Nie opisuj luki w publicznym zgłoszeniu i nie dołączaj swoich danych: pliku MBOX, bazy, zrzutów ekranu z prawdziwymi firmami, `credentials.json`.

### Co jest chronione

- **Poczta.** Program czyta nagłówki i nie zapisuje kopii pliku MBOX. Analiza działa bez internetu, czego pilnują testy.
- **Logowanie do Gmaila.** Jest w magazynie haseł Windows albo w Pęku kluczy macOS, nigdy w pliku. Uprawnienie `gmail.compose` pozwala tworzyć i wysyłać szkice, więc po zakończeniu pracy odłącz Gmaila w Ustawieniach.
- **Okno.** Serwer działa tylko na `127.0.0.1`, na losowym porcie. Wymaga jednorazowego linku, ciasteczka sesji, nagłówka CSRF oraz zgodnych nagłówków `Host` i `Origin`. Strona ma ścisłe CSP i nie pobiera niczego z zewnątrz.
- **Teksty z maili.** Są traktowane jak niezaufane: w oknie trafiają tylko do zwykłego tekstu, w pismach nie mogą dopisać nagłówków, a w CSV nie stają się formułami.
- **Strony firm.** Program łączy się tylko przez https, tylko z publicznymi adresami i dokładnie z tym adresem IP, który sprawdził.
- **Wysyłka.** Człowiek zatwierdza każdy adres. Są: próba, odblokowanie, limit pism na 24 godziny (domyślnie 40), blokada dwóch procesów i ochrona przed drugim pismem.

### Czego program nie chroni

- Przed innym programem lub osobą z dostępem do Twojego konta w systemie. Baza w folderze danych nie jest szyfrowana; włącz szyfrowanie dysku.
- Przed rozszerzeniami przeglądarki, które czytają otwarte strony.
- Przed podrobionym mailem, który przeszedł uwierzytelnienie, i przed błędnym adresem na stronie firmy. Dlatego adres zatwierdza człowiek.

## English

### Reporting a vulnerability

Use a private report: the repository's **Security** tab, **Report a vulnerability**. Do not describe the problem in a public issue and do not attach your data: the MBOX file, the database, screenshots with real companies, or `credentials.json`.

### What is protected

- **Mail.** The program reads headers and keeps no copy of the MBOX file. The analysis works offline, which tests enforce.
- **Gmail login.** It is stored in the Windows password storage or the macOS Keychain, never in a file. The `gmail.compose` permission can create and send drafts, so disconnect Gmail in Settings when you finish.
- **Window.** The server listens only on `127.0.0.1`, on a random port. It requires a one-time link, a session cookie, a CSRF header and matching `Host` and `Origin` headers. The page has a strict CSP and loads nothing from outside.
- **Text from emails.** It is treated as untrusted: shown only as plain text in the window, unable to add headers to letters, and never a formula in CSV.
- **Company websites.** The program connects only over https, only to public addresses, and exactly to the IP address it checked.
- **Sending.** A person approves every address. There is a trial, an unlock step, a 24-hour limit of letters (40 by default), a lock against two processes and protection against a second letter.

### What it does not protect against

- Another program or person with access to your system account. The database in the data folder is not encrypted; turn on disk encryption.
- Browser extensions that read open pages.
- A forged email that passed authentication, or a wrong address on a company website. This is why a person approves each address.
