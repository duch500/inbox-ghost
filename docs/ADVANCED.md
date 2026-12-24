# Advanced use

English · **[Polski](ADVANCED.pl.md)**

## Demo mode

In a terminal, in the program folder:

```
python -m inbox_inventory demo
```

It opens the window with over 500 made-up companies and a pretend Gmail. The data is in a temporary folder and disappears when you close it.

## Installing with pipx

```
pipx install .
inbox-ghost
```

The dot means the current folder. The `inbox-ghost` command then works anywhere. Without installing, type `python -m inbox_inventory` instead.

## Command line

The same blocks, limits and history apply as in the window. `inbox-ghost --help` shows all commands and `inbox-ghost <command> --help` describes one.

| Command | Action |
|---|---|
| `import file.mbox` | loads mail |
| `status --list` | summary; `--list` adds companies with a decision |
| `decide delete company.example` | decision: `delete`, `limit`, `keep`, `junk` or `none` |
| `address company.example --email dpo@company.example` | the company's address; `--form URL` means a form |
| `approve --all` | approves clean cases; name the others explicitly |
| `find --allow` | searches company websites; `--allow` permits the connections |
| `send` | shows the queue and sends nothing |
| `send --really --limit 5` | `--really` really sends, `--limit` caps the number of letters |
| `set daily_limit 30` | changes the 24-hour limit of letters (1-200, recommended 40) |
| `delete-data --yes` | deletes the data; `--yes` confirms |

## When and where the program connects

The mail analysis works offline, which `tests/test_no_network.py` enforces.

| When | Where |
|---|---|
| first double-click run or installation | pypi.org |
| you connect or disconnect Gmail, send a test, drafts or letters, or delete your data while Gmail is connected | accounts.google.com, oauth2.googleapis.com, gmail.googleapis.com |
| you allow searching company websites | those websites; they will see your IP address |
| you update the company database in Settings | codeload.github.com |

The program collects no statistics and has no server of its own. Links you click are opened by your browser.

## Where the data is

- Windows: `%LOCALAPPDATA%\inbox-ghost`
- macOS: `~/Library/Application Support/inbox-ghost`
- another folder: the `INBOX_GHOST_DATA` variable

The Gmail login is in the system password storage, never in a file. The program uses the `gmail.compose` permission, which can create and send drafts.

## HTML and CSV report

A separate part of the program, entirely offline:

```
python -m inbox_inventory "C:\mail\file.mbox" --out results --my-address me@example.org
```

`--out` is the results folder (it overwrites `accounts.csv` and `report.html`), and `--my-address` is your address, whose emails are skipped; it can be repeated. The CSV column names are in Polish: domain, sender name, status, types of evidence, first trace, last trace, number of emails, subscription, warnings, sample subject. The report has its own templates and six decisions on keys `1`-`6`. You can edit phrases and domain lists in `inbox_inventory/rules.json`.

## Development

- Tests: `python -m unittest discover -s tests`. They do not connect to the internet and use a pretend Gmail.
- Refreshing the company database: `python tools/build_companies.py <database folder> <date YYYY-MM-DD>`.
- The [analysis and report specification](SPEC.md) and [technical decisions](DECYZJE.md) are in Polish.
