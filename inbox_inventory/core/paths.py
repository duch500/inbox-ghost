"""Folder danych użytkownika, poza repozytorium i poza folderem programu."""

import os
import sys
from dataclasses import dataclass
from pathlib import Path

from inbox_inventory.core.errors import AppError

APP_NAME = "inbox-ghost"
ENV_NAME = "INBOX_GHOST_DATA"


@dataclass(frozen=True)
class Paths:
    """Ścieżki plików w folderze danych."""

    root: Path

    @property
    def database(self):
        """Baza z firmami, decyzjami i historią pism."""
        return self.root / "inbox-ghost.db"

    @property
    def lock(self):
        """Plik blokady: naraz wysyła jeden proces."""
        return self.root / "inbox-ghost.lock"

    @property
    def companies(self):
        """Nowsza kopia bazy Datenanfragen, pobrana przez użytkownika."""
        return self.root / "companies.json"

    def create(self):
        """Tworzy folder dostępny tylko dla użytkownika."""
        self.root.mkdir(parents=True, exist_ok=True)
        if os.name == "posix":
            self.root.chmod(0o700)
        return self


def default_paths():
    """Zwraca standardowy folder danych systemu albo folder ze zmiennej."""
    custom = os.environ.get(ENV_NAME)
    if custom:
        return Paths(Path(custom))
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return Paths(base / APP_NAME)


def delete_all(paths):
    """Usuwa pliki programu z folderu danych. Obcych plików nie rusza."""
    names = [paths.database, paths.companies, paths.lock]
    names += [Path(f"{paths.database}{end}") for end in ("-journal", "-wal", "-shm")]
    try:
        for path in names:
            path.unlink(missing_ok=True)
        if paths.root.is_dir() and not any(paths.root.iterdir()):
            paths.root.rmdir()
    except OSError as error:
        raise AppError("error.delete_failed", reason=type(error).__name__) from None
