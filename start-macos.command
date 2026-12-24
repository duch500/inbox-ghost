#!/bin/sh
# Uruchamia inbox-ghost dwuklikiem. / Starts inbox-ghost with a double click.
cd "$(dirname "$0")" || exit 1

# Teksty PL i EN / PL and EN messages
messages="inbox_inventory/start_messages"

check='import sys; sys.exit(sys.version_info < (3, 11))'
python=""
for name in python3 python3.14 python3.13 python3.12 python3.11; do
  if command -v "$name" >/dev/null 2>&1 && "$name" -I -c "$check" >/dev/null 2>&1; then
    python="$name"
    break
  fi
done
if [ -z "$python" ]; then
  cat "$messages/no_python.txt"
  exit 1
fi

cat "$messages/starting.txt"
if [ ! -f .venv/ready.txt ]; then
  cat "$messages/first_run.txt"
  if "$python" -I -m venv .venv &&
    .venv/bin/python -I -m pip install --quiet --disable-pip-version-check "keyring>=25,<26" certifi; then
    echo ok > .venv/ready.txt
  else
    cat "$messages/install_failed.txt"
    exec "$python" -m inbox_inventory "$@"
  fi
fi
exec .venv/bin/python -m inbox_inventory "$@"
