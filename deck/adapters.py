"""Installed data readers may be enabled by the host. Native execution stays explicitly routed."""

import os
import re
from dataclasses import dataclass
from functools import partial
from importlib.metadata import entry_points
from typing import Callable

from .broker import TBank
from .history_reader import VENUES, CsvReader
from .iss import MoexISS
from .runtime_errors import check


class LocalFeed:
    def __init__(self, env, token):
        if env != "public" or token:
            raise ValueError("Unexpected credentials")

    async def accounts(self):
        return []


def valid_socket(path):
    return (
        isinstance(path, str)
        and os.path.isabs(path)
        and "\0" not in path
        and len(os.fsencode(path)) < 108
    )


@dataclass(frozen=True)
class Adapter:
    name: str
    factory: Callable
    environments: tuple[str, ...]
    capabilities: tuple[str, ...]
    venue: str = "MOEX"
    paper_socket: str = ""

    def public(self, key):
        return dict(
            id=key,
            name=self.name,
            environments=self.environments,
            capabilities=self.capabilities,
            venue=self.venue,
            local_feed=bool(self.paper_socket),
        )


def registry(enabled):
    result = {
        "tbank": Adapter(
            "Т-Банк · Invest API",
            TBank,
            ("sandbox", "production"),
            ("Portfolio", "Market", "Data", "Paper", "Shadow", "Sandbox", "Live"),
        ),
        "moex": Adapter("MOEX ISS", MoexISS, ("public",), ("Market", "Data")),
    }
    if path := os.getenv("DECK_PAPER_SOCKET"):
        if not valid_socket(path):
            raise ValueError("Invalid DECK_PAPER_SOCKET")
        result["local_feed"] = Adapter(
            "MOEX · Local feed",
            LocalFeed,
            ("public",),
            ("Paper", "Shadow"),
            paper_socket=path,
        )
    if os.getenv("DECK_CSV_DIR"):
        if not os.path.isabs(os.environ["DECK_CSV_DIR"]):
            raise ValueError("DECK_CSV_DIR must be absolute")
        for venue in VENUES:
            result["csv_" + venue.lower()] = Adapter(
                "CSV · " + venue,
                partial(CsvReader, venue=venue),
                ("public",),
                ("Data",),
                venue,
            )
    for key in filter(None, map(str.strip, enabled.split(","))):
        if (
            key in result
            or key == "local_feed"
            or key in {"csv_" + venue.lower() for venue in VENUES}
            or not re.fullmatch("[a-z][a-z0-9_]{0,31}", key)
        ):
            raise ValueError("Invalid adapter name")
        (ep,) = entry_points(group="nautilus_deck.readers", name=key)
        reader = ep.load()
        if (
            not isinstance(reader, Adapter)
            or not reader.environments
            or not reader.capabilities
            or not set(reader.environments) <= {"sandbox", "production", "public"}
            or not set(reader.capabilities)
            <= {"Portfolio", "Market", "Data", "Paper", "Shadow"}
            or (
                set(reader.capabilities) & {"Paper", "Shadow"}
                and (reader.venue != "MOEX" or not valid_socket(reader.paper_socket))
            )
            or ("Data" in reader.capabilities and reader.venue not in VENUES)
        ):
            raise ValueError("Expected read-only Deck adapter")
        result[key] = reader
    return result


adapters = registry(os.getenv("DECK_ADAPTERS", ""))


def adapter(key):
    check(key in adapters, "Адаптер не установлен")
    return adapters[key]


def client(key, env, token):
    selected = adapter(key)
    check(env in selected.environments, "Несовместимый ключ")
    check(bool(token) == (env != "public"), "Проверьте токен адаптера")
    return selected.factory(env, token)
