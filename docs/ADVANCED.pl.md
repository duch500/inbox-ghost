# Dla zaawansowanych

**[English](ADVANCED.md)** · Polski

## Tryb demo

W terminalu, w folderze programu:

```
python -m inbox_inventory demo
```

Otwiera okno z ponad 500 wymyślonymi firmami i udawanym Gmailem. Dane są w folderze tymczasowym i znikają po zamknięciu.

## Instalacja przez pipx

```
pipx install .
inbox-ghost
```

Kropka oznacza bieżący folder. Potem polecenie `inbox-ghost` działa z każdego miejsca. Bez instalacji wpisuj zamiast niego `python -m inbox_inventory`.

## Wiersz poleceń

Obowiązują te same blokady, limity i historia co w oknie. `inbox-ghost --help` pokazuje wszystkie polecenia, a `inbox-ghost <polecenie> --help` opis jednego.

| Polecenie | Działanie |
|---|---|
| `import plik.mbox` | wczytuje pocztę |
| `status --list` | podsumowanie; `--list` dodaje firmy z decyzją |
| `decide delete firma.example` | decyzja: `delete`, `limit`, `keep`, `junk` albo `none` |
| `address firma.example --email iod@firma.example` | adres firmy; `--form URL` oznacza formularz |
| `approve --all` | zatwierdza czyste przypadki; pozostałe podaj z nazwy |
| `find --allow` | szuka adresów na stronach firm; `--allow` to zgoda na połączenia |
| `send` | pokazuje kolejkę i nic nie wysyła |
| `send --really --limit 5` | `--really` naprawdę wysyła, `--limit` ogranicza liczbę pism |
| `set daily_limit 30` | zmienia limit pism na 24 godziny (1-200, zalecane 40) |
| `delete-data --yes` | usuwa dane; `--yes` potwierdza |

## Kiedy i z czym program się łączy

Analiza poczty działa bez internetu. Pilnuje tego `tests/test_no_network.py`.

| Kiedy | Z czym |
|---|---|
| pierwsze uruchomienie dwuklikiem lub instalacja | pypi.org |
| połączysz lub odłączysz Gmaila, wyślesz test, szkice lub pisma, usuniesz dane przy połączonym Gmailu | accounts.google.com, oauth2.googleapis.com, gmail.googleapis.com |
| pozwolisz szukać adresów na stronach firm | strony tych firm; zobaczą Twój adres IP |
| zaktualizujesz bazę firm w Ustawieniach | codeload.github.com |

Program nie zbiera statystyk i nie ma własnego serwera. Linki, które klikasz, otwiera Twoja przeglądarka.

## Gdzie są dane

- Windows: `%LOCALAPPDATA%\inbox-ghost`
- macOS: `~/Library/Application Support/inbox-ghost`
- inny folder: zmienna `INBOX_GHOST_DATA`

Logowanie do Gmaila jest w magazynie haseł systemu, nigdy w pliku. Program używa uprawnienia `gmail.compose`, które pozwala tworzyć i wysyłać szkice.

## Raport HTML i CSV

Osobna część programu, w całości bez internetu:

```
python -m inbox_inventory "C:\poczta\plik.mbox" --out wyniki --my-address ja@example.org
```

`--out` to folder na wyniki (nadpisuje `accounts.csv` i `report.html`), a `--my-address` to Twój adres, z którego maile są pomijane; można podać go kilka razy. Raport ma własne szablony i sześć decyzji na klawiszach `1`-`6`. Frazy i listy domen zmienisz w `inbox_inventory/rules.json`.

## Rozwój

- Testy: `python -m unittest discover -s tests`. Nie łączą się z internetem i używają udawanego Gmaila.
- Odświeżenie bazy firm: `python tools/build_companies.py <folder bazy> <data RRRR-MM-DD>`.
- [Specyfikacja analizy i raportu](SPEC.md) i [decyzje techniczne](DECYZJE.md) są po polsku.
