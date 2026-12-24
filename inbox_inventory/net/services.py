"""Zestaw działań, które łączą się z internetem.

Okno i wiersz poleceń dostają ten zestaw z zewnątrz, dlatego testy i tryb demo
mogą podstawić udawany i na pewno niczego nie wyślą.
"""

import webbrowser
from dataclasses import dataclass
from typing import Callable

from inbox_inventory.net import companies_update, google, tokens, web


@dataclass
class Services:
    """Działania sieciowe programu."""

    connect: Callable
    read_client: Callable
    login: Callable
    logout: Callable
    saved_client: Callable
    look_up_many: Callable
    update_base: Callable
    open_browser: Callable
    demo: bool = False


def saved_client():
    """Zwraca zapisanego klienta OAuth, żeby po 7 dniach nie wybierać pliku od nowa."""
    values = tokens.load()
    return (values["client_id"], values.get("client_secret", "")) if values else None


def real():
    """Zwraca prawdziwe działania."""
    return Services(
        connect=google.Gmail,
        read_client=google.read_client_file,
        login=google.login,
        logout=google.logout,
        saved_client=saved_client,
        look_up_many=web.look_up_many,
        update_base=companies_update.update,
        open_browser=webbrowser.open,
    )
