"""Read-only client for the official Brawl Stars API."""

import asyncio
import re
import time
from urllib.parse import quote

import aiohttp

BS_BASE = "https://api.brawlstars.com/v1"


class InvalidLookup(Exception):
    """An invalid lookup that can be explained directly to the user."""


class BSError(Exception):
    def __init__(self, status: int, message: str) -> None:
        self.status = status
        super().__init__(message)


def _norm(tag: str) -> str:
    return tag.strip().removeprefix("#").strip().upper()


def validate_tag(tag: str) -> str:
    clean = _norm(tag).replace("O", "0")
    if not re.fullmatch(r"[0289PYLQGRJCUV]{3,15}", clean):
        raise InvalidLookup(
            "Enter a Brawl Stars tag as shown in the game, for example `#8VR800VJL`."
        )
    return clean


def _enc(tag: str) -> str:
    return quote(f"#{_norm(tag)}", safe="")


def find_battle_player(battle: dict, tag: str) -> dict:
    entries = list(battle.get("players") or [])
    for team in battle.get("teams") or []:
        if isinstance(team, list):
            entries.extend(team)
        elif isinstance(team, dict):
            entries.extend(team.get("players") or [])

    normalized_tag = _norm(tag)
    return next(
        (entry for entry in entries if _norm(entry.get("tag", "")) == normalized_tag),
        {},
    )


def battle_trophy_change(battle: dict, player: dict) -> int | None:
    for source in (battle, player):
        change = source.get("trophyChange")
        if isinstance(change, int):
            return change

    brawlers = player.get("brawlers")
    if isinstance(brawlers, list) and brawlers:
        changes = [brawler.get("trophyChange") for brawler in brawlers]
        if all(isinstance(change, int) for change in changes):
            return sum(changes)
    return None


class BrawlAPI:
    def __init__(self, session: aiohttp.ClientSession, key: str) -> None:
        self.session = session
        self.key = key
        self._catalog: list[dict] = []
        self._catalog_expires = 0.0
        self._catalog_lock = asyncio.Lock()

    async def get(self, path: str) -> dict | list:
        try:
            async with self.session.get(
                f"{BS_BASE}{path}",
                headers={"Authorization": f"Bearer {self.key}"},
                allow_redirects=False,
            ) as response:
                if response.status != 200:
                    messages = {
                        400: "Brawl Stars rejected this lookup. Check the tag or country code.",
                        403: "Brawl Stars rejected the bot's API key or host IP.",
                        404: "Brawl Stars couldn't find that player, club, or ranking.",
                        429: "Brawl Stars is rate limiting requests. Try again shortly.",
                    }
                    raise BSError(
                        response.status,
                        messages.get(
                            response.status,
                            "The Brawl Stars API is unavailable. Try again shortly.",
                        ),
                    )
                try:
                    data = await response.json(content_type=None)
                except ValueError:
                    data = None
                # The rotation is an array. Other documented endpoints return objects.
                expected = (list, dict) if path == "/events/rotation" else dict
                if not isinstance(data, expected):
                    raise BSError(
                        response.status, "Brawl Stars returned an unreadable response."
                    )
                return data
        except (aiohttp.ClientError, asyncio.TimeoutError) as error:
            raise BSError(
                0, "Couldn't reach the Brawl Stars API. Try again shortly."
            ) from error

    async def brawlers(self) -> list[dict]:
        async with self._catalog_lock:
            if time.monotonic() >= self._catalog_expires:
                data = await self.get("/brawlers")
                items = data.get("items")
                if not isinstance(items, list):
                    raise BSError(
                        200, "Brawl Stars returned an unreadable brawler catalog."
                    )
                self._catalog = items
                self._catalog_expires = time.monotonic() + 900
            return self._catalog
