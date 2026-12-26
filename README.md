# 👻 inbox-ghost

English · **[Polski](README.pl.md)**

inbox-ghost finds companies in your Gmail that may hold your data. Then it helps you send them ready-made letters: a request to erase your data, or to stop sending you ads.

The program runs on your own computer, in a browser window, in English and Polish. It guides you step by step, so you do not need to be good with computers.

![The program window with a tip on what to do now](docs/img/decide-en.png)

## Before you start

- **Deleting an account cannot be undone.** You may lose purchases, games, points, tickets and money in the account. Check what you have there first.
- **This is not legal advice.** The letters refer to the GDPR, the European Union's data protection law. A company may keep some data when the law requires it.
- **Your mail stays on your computer.** The program does not send it to anyone. No letter goes out without your approval.

You need a Gmail account and a computer with Windows or macOS.

## 1. Install

### Windows

1. **Install Python.** It is a free add-on the program needs to run. Go to [python.org/downloads](https://www.python.org/downloads/), download it and install it. If you see the option "Add python.exe to PATH", select it.
2. **Download inbox-ghost.** At the top of this page click the green **Code** button, then **Download ZIP**.
3. **Unpack the file.** Right-click it and choose "Extract All".
4. **Start it.** In the unpacked folder, double-click `start-windows.bat`.

Windows may show the warning "Windows protected your PC", because the program has no paid signature. If the file came from this page, choose "More info", then "Run anyway".

### macOS

1. **Install Python.** It is a free add-on the program needs to run. Go to [python.org/downloads](https://www.python.org/downloads/), download it and install it.
2. **Download inbox-ghost.** At the top of this page click the green **Code** button, then **Download ZIP**.
3. **Unpack the file** with a double click, if the system has not done it already.
4. **Start it.** In the unpacked folder, double-click `start-macos.command`.

The first time, macOS blocks the file, because the program has no paid signature. If the file came from this page, open System Settings > Privacy & Security, scroll down and click "Open Anyway".

### What you will see

A black window with text opens, and after a moment your browser shows the program. **Do not close the black window** while you work. The first time, the program downloads a small add-on that stores your login safely.

![Welcome page: choosing the language and appearance](docs/img/welcome-en.png)

## 2. Download a copy of your mail

1. Go to [takeout.google.com](https://takeout.google.com/) and sign in.
2. Deselect everything, then select only **Mail**.
3. Click "Next step". Choose a download link by email, a one-time archive and Zip files. Set the largest size available, so that you get one file.
4. Click "Create export". Google takes from a few minutes to a few days, then emails you a link. The link works for about 7 days.
5. Download the file and unpack it. Inside is a file ending in `.mbox`.

This file contains all your mail. Do not send it to anyone, and delete it when you finish.

## 3. Four steps in the program

In every step the **"What to do now"** box shows the next thing to do. Everything is saved automatically, so you can stop and come back.

### Step 1: Load

Enter your address and choose the `.mbox` file. A large mailbox may take a few minutes to load.

### Step 2: Decide

For each company choose one of four options. A decision alone sends nothing.

| Key | Decision | What it means |
|---|---|---|
| `1` | delete | you will ask the company to erase the account and data |
| `2` | limit | the account stays, but the company should stop sending ads and review requests |
| `3` | keep | nothing happens, the program will not write to this company |
| `4` | junk | a suspicious message or spam, the program ignores it |

You can click or use the keyboard. After a digit the program moves to the next company by itself. The `↑` `↓` arrows change the company, `0` clears a decision and `Z` undoes a mistake.

### Step 3: Check

The program shows each company's address, where it came from, and the text of the letter. A letter goes only to an address you approve. Banks, public bodies and shops need separate confirmation that you will not lose anything.

![Step 3: addresses and letters to approve](docs/img/check-en.png)

### Step 4: Send and track

Choose one of the ways:

- **By hand, no setup.** The easiest way to start. A button opens the prepared message in Gmail. You click "Send" there, return to the program and click "Sent".
- **Automatically through Gmail.** Good for many companies. It needs a one-time connection, about 10 minutes.

![Step 4: sending by hand](docs/img/send-en.png)

A company usually has one month to reply. The program does not read your mailbox, so when someone replies, click "They replied". After a month without a reply it prepares a reminder.

## Connecting Gmail (optional)

In step 4 choose "Automatically through Gmail", then "Connect step by step". The program opens the right Google pages and tells you what to click. You create your own free access, so nobody else gets it.

Good to know:

- Google shows a "Google hasn't verified this app" screen. This is normal, because it is your own app.
- After 7 days you need to log in again. The "Log in again" button is enough.
- Before any real sending, the program sends you a test and creates trial drafts. Read them in Gmail, but do not send them from there.
- The program sends at most 40 letters in 24 hours, with pauses. You can change this with "Change limit", but above 40 Google is more likely to block your sending for a day.

When you finish, choose Settings > "Disconnect Gmail".

## When something goes wrong

| What you see | What to do |
|---|---|
| "Python 3.11 or newer is needed" | Install Python (section 1), then start the program again. |
| "Unpack the downloaded ZIP file first" | Close the window, right-click the ZIP file, choose "Extract All" and start the program from the new folder. |
| "There are no emails in this file" or "This is a packed archive" | Unpack the downloaded archive and choose the `.mbox` file, not the `.zip`. |
| "The program is not running" | The black window was closed. Start the program again; your decisions are saved. |
| "The login has expired" | Step 4 > "Log in again". |
| "Gmail refused (code 429)" | This is Gmail's daily limit. Try again tomorrow. |
| "It is not known whether the letter went out" | Look in the Sent folder in Gmail, then click "It did go out" or "It did not go out, start again". |
| "No secure password storage found" | Choose sending by hand, or start the program again with the internet on. |
| A letter came back with an error | Click "Bounced", then "Send to another address". |

## Questions

**Does the program delete my accounts?** No. It sends a request, and the company deletes the account.

**Will it find every company?** No. It looks at email subjects and a few other details, so it will miss some.

**How does it know the companies' addresses?** From the public [Datenanfragen](https://github.com/datenanfragen/data) database. If an address is missing, click "Enter address" and paste the text of the company's privacy policy: the program finds the address in it on your computer. You can also type the address yourself or allow the program to look for it in the privacy policy on the company's website. The company then sees an ordinary visit from your internet connection, but not your name or email.

**Does it work offline?** Loading mail and deciding do. Sending and searching for addresses need the internet. [Exact list of connections](docs/ADVANCED.md#when-and-where-the-program-connects).

**How do I remove the program and my data?** First Settings > "Delete my data", then delete the program folder, the `.mbox` file and the downloaded archive.

**Can I try it first?** Yes, there is a [demo mode](docs/ADVANCED.md#demo-mode) with made-up companies.

## Support the program

inbox-ghost is free and will stay free. If it helped you, you can support its author through [GitHub Sponsors](https://github.com/sponsors/duch500). You will also find the "Sponsor on GitHub" button in Settings. This is voluntary and unlocks no extra features.

## Help and security

Found a bug? Open a report in the **Issues** tab. Do not attach your mail or screenshots with real companies. Report security problems as described in [SECURITY.md](SECURITY.md).

[Advanced use](docs/ADVANCED.md) · [Changelog](CHANGELOG.md) · [MIT License](LICENSE) · [Third-party components](THIRD_PARTY.md)
