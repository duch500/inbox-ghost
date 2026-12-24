"""Blokada: naraz tylko jeden proces zmienia stan pism.

System zwalnia ją sam, także gdy program zostanie nagle przerwany.
"""

import os
from contextlib import contextmanager

from inbox_inventory.core.errors import AppError

if os.name == "nt":
    import msvcrt

    def _acquire(file):
        """Zajmuje pierwszy bajt pliku albo zgłasza OSError."""
        file.seek(0)
        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)

    def _release(file):
        """Zwalnia pierwszy bajt pliku."""
        file.seek(0)
        msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)
else:
    import fcntl

    def _acquire(file):
        """Zajmuje plik albo zgłasza OSError."""
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _release(file):
        """Zwalnia plik."""
        fcntl.flock(file, fcntl.LOCK_UN)


@contextmanager
def exclusive(paths):
    """Wykonuje blok na wyłączność. Drugi proces dostaje błąd, a nie czeka."""
    paths.create()
    with open(paths.lock, "a+b") as file:
        try:
            _acquire(file)
        except OSError:
            raise AppError("error.busy") from None
        try:
            yield
        finally:
            _release(file)
