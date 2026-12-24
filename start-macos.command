#!/bin/sh
# Uruchamia inbox-ghost dwuklikiem. / Starts inbox-ghost with a double click.
cd "$(dirname "$0")" || exit 1

echo "Uruchamiam inbox-ghost. To okno musi zostać otwarte."
echo "Starting inbox-ghost. Keep this window open."

check='import sys; sys.exit(sys.version_info < (3, 11))'
python=""
for name in python3 python3.14 python3.13 python3.12 python3.11; do
  if command -v "$name" >/dev/null 2>&1 && "$name" -I -c "$check" >/dev/null 2>&1; then
    python="$name"
    break
  fi
done
if [ -z "$python" ]; then
  echo "Potrzebny jest Python 3.11 lub nowszy: https://www.python.org/downloads/"
  echo "Python 3.11 or newer is needed: https://www.python.org/downloads/"
  exit 1
fi

if [ ! -f .venv/ready.txt ]; then
  echo "Pierwsze uruchomienie: instaluję biblioteki keyring i certifi z internetu (pypi.org)."
  echo "First run: installing the keyring and certifi libraries from the internet (pypi.org)."
  if "$python" -I -m venv .venv &&
    .venv/bin/python -I -m pip install --quiet --disable-pip-version-check "keyring>=25,<26" certifi; then
    echo ok > .venv/ready.txt
  else
    echo "Instalacja się nie udała. Program działa dalej, ale tylko z wysyłką ręczną."
    echo "Installation failed. The program still works, but only with sending by hand."
    exec "$python" -m inbox_inventory "$@"
  fi
fi
exec .venv/bin/python -m inbox_inventory "$@"
