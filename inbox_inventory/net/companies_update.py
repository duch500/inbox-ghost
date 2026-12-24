"""Pobiera świeżą kopię bazy Datenanfragen na polecenie użytkownika."""

import io
import json
import urllib.request
import zipfile

from inbox_inventory.core import companies, store
from inbox_inventory.core.errors import AppError
from inbox_inventory.net.https import USER_AGENT, tls_context

ARCHIVE = "https://codeload.github.com/datenanfragen/data/zip/refs/heads/master"
MAX_FILE = 200_000
MAX_FILES = 20_000
MAX_UNPACKED = 20_000_000


def update(paths, download=None):
    """Pobiera bazę, sprawdza ją i zapisuje w folderze danych. Zwraca liczbę firm."""
    try:
        archive = (download or _download)()
        raw = _read_records(archive)
    except (OSError, ValueError, zipfile.BadZipFile) as error:
        raise AppError("error.base_download", reason=type(error).__name__) from None
    data = companies.convert(raw, store.now()[:10])
    companies.write(paths.create().companies, data)
    return len(data["records"])


def _download():
    """Pobiera archiwum z GitHuba, najwyżej MAX_BYTES bajtów."""
    request = urllib.request.Request(ARCHIVE, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=60, context=tls_context()) as response:
        body = response.read(companies.MAX_BYTES + 1)
    if len(body) > companies.MAX_BYTES:
        raise ValueError("za duży plik")
    return body


def _read_records(archive):
    """Czyta pliki companies/*.json prosto z archiwum, bez rozpakowania na dysk."""
    records, size = [], 0
    with zipfile.ZipFile(io.BytesIO(archive)) as files:
        entries = [item for item in files.infolist() if _is_company(item.filename)]
        for item in entries[:MAX_FILES]:
            size += item.file_size
            if size > MAX_UNPACKED:
                raise ValueError("za duża baza")
            if item.file_size <= MAX_FILE:
                records.append(json.loads(files.read(item)))
    return records


def _is_company(name):
    """Rozpoznaje plik firmy: data-master/companies/nazwa.json."""
    parts = name.split("/")
    return len(parts) == 3 and parts[1] == "companies" and parts[2].endswith(".json")
