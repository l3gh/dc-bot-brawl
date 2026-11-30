import asyncio
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import discord

import account
import bot
import discovery
import logger
import player_store
import players
import presentation
from brawl_api import BrawlAPI, BSError, InvalidLookup, _enc, validate_tag
from trophy_chart import battlelog_to_trophy_history, build_trophy_graph


def interaction_mock():
    interaction = MagicMock()
    interaction.user.id = 123
    interaction.client.brawl.get = AsyncMock()
    interaction.client.brawl.brawlers = AsyncMock()
    interaction.followup.send = AsyncMock()
    interaction.response.send_message = AsyncMock()
    interaction.response.defer = AsyncMock()
    interaction.edit_original_response = AsyncMock()
    return interaction


class StorageTests(unittest.IsolatedAsyncioTestCase):
    async def test_existing_database_link_and_unlink(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "links.db"
            with sqlite3.connect(database) as connection:
                connection.executescript("""
                    CREATE TABLE linked_tags (
                        discord_id INTEGER PRIMARY KEY,
                        bs_tag TEXT NOT NULL,
                        linked_at TEXT NOT NULL
                    );
                    INSERT INTO linked_tags VALUES (123, '8VR800VJL', '2025-01-01');
                """)
            with patch.object(player_store, "DB_PATH", database):
                player_store.db_init()
                interaction = interaction_mock()
                self.assertEqual(
                    await presentation.resolve_tag(interaction, None, None), "8VR800VJL"
                )
                interaction.client.brawl.get.return_value = {"name": "Player"}
                await account.link_cmd.callback(interaction, " ppq9 ")
                self.assertEqual(player_store.db_get(123), "PPQ9")
                interaction.client.brawl.get.assert_awaited_once_with(
                    "/players/%23PPQ9"
                )
                await account.unlink_cmd.callback(interaction)
                self.assertIsNone(player_store.db_get(123))
                self.assertFalse(player_store.db_delete(123))


class HelperTests(unittest.TestCase):
    def test_validate_and_encode_tag(self):
        self.assertEqual(validate_tag(" #8vr8ooVJL "), "8VR800VJL")
        self.assertEqual(_enc("PPQ9"), "%23PPQ9")
        with self.assertRaises(InvalidLookup):
            validate_tag("  ")

    def test_estimated_history(self):
        battles = [
            {"battle": {"trophyChange": 8}},
            {"battle": {}},
            {"battle": {"trophyChange": -3}},
        ]
        self.assertEqual(battlelog_to_trophy_history(battles, 105), [100, 97, 105])
        self.assertEqual(battlelog_to_trophy_history([{"battle": {}}], 100), [])
        data = build_trophy_graph("PPQ9", "Player", [100, 97, 105], 105, 200, 2)
        self.assertTrue(data.read().startswith(b"\x89PNG\r\n\x1a\n"))

    def test_commands_serialize(self):
        instance = bot.BrawlBot("test")
        commands = {
            command.name: command.to_dict(instance.tree)
            for command in instance.tree.get_commands()
        }
        self.assertTrue(
            {"link", "profile", "events", "trophygraph", "help", "restart"}
            <= commands.keys()
        )
        self.assertNotIn("powerplay_seasons", commands)
        self.assertTrue(commands["brawlerinfo"]["options"][0]["autocomplete"])


class APITests(unittest.IsolatedAsyncioTestCase):
    async def test_http_errors_do_not_relay_upstream_text(self):
        response = AsyncMock(status=429)
        session = MagicMock()
        session.get.return_value.__aenter__.return_value = response
        client = BrawlAPI(session, "test")
        with self.assertRaisesRegex(BSError, "rate limiting"):
            await client.get("/brawlers")
        response.json.assert_not_awaited()
        response.status = 200
        response.json.return_value = ["array on object endpoint"]
        with self.assertRaisesRegex(BSError, "unreadable"):
            await client.get("/brawlers")
        session.get.return_value.__aenter__.side_effect = (
            aiohttp.ClientConnectionError()
        )
        with self.assertRaisesRegex(BSError, "Couldn't reach"):
            await client.get("/brawlers")

    async def test_concurrent_catalog_fetches_share_one_request(self):
        client = BrawlAPI(MagicMock(), "test")
        rows = [{"name": "SHELLY"}]
        with patch.object(
            client, "get", new_callable=AsyncMock, return_value={"items": rows}
        ) as get:
            self.assertEqual(
                await asyncio.gather(client.brawlers(), client.brawlers()), [rows, rows]
            )
            get.assert_awaited_once_with("/brawlers")


class DiscordTests(unittest.IsolatedAsyncioTestCase):
    async def test_restart_is_owner_only(self):
        interaction = interaction_mock()
        interaction.client.restart_requested = False
        interaction.client.is_owner = AsyncMock(return_value=False)
        interaction.client.close = AsyncMock()
        await bot.restart_cmd.callback(interaction)
        self.assertTrue(
            interaction.response.send_message.await_args.kwargs["ephemeral"]
        )
        interaction.client.close.assert_not_awaited()
        interaction.client.is_owner.return_value = True
        await bot.restart_cmd.callback(interaction)
        await bot.restart_cmd.callback(interaction)
        self.assertTrue(interaction.client.restart_requested)
        interaction.client.close.assert_awaited_once()

    async def test_deferred_error_edits_original(self):
        interaction = interaction_mock()
        interaction.response.is_done.return_value = True
        instance = bot.BrawlBot("test")
        error = discord.app_commands.CommandInvokeError(
            account.link_cmd, InvalidLookup("Enter a player tag.")
        )
        await instance.command_error(interaction, error)
        self.assertEqual(
            interaction.edit_original_response.await_args.kwargs["embed"].description,
            "Enter a player tag.",
        )

    async def test_pages_show_remaining_rows_and_reject_other_users(self):
        interaction = interaction_mock()
        await presentation.send_pages(
            interaction, "Rows", [str(index) for index in range(13)]
        )
        call = interaction.followup.send.await_args.kwargs
        view = call["view"]
        self.assertTrue(view.previous.disabled)
        self.assertFalse(view.next_page.disabled)
        other = interaction_mock()
        other.user.id = 456
        self.assertFalse(await view.interaction_check(other))
        other.response.send_message.assert_awaited_once()
        self.assertTrue(await view.interaction_check(interaction))
        await view.move(interaction, 1)
        self.assertEqual(
            interaction.edit_original_response.await_args.kwargs["embed"].description,
            "10\n11\n12",
        )
        self.assertTrue(view.next_page.disabled)
        self.assertFalse(view.previous.disabled)

    async def test_events_use_live_and_upcoming_labels(self):
        interaction = interaction_mock()
        interaction.client.brawl.get.return_value = [
            {
                "startTime": "20261130T010000.000Z",
                "endTime": "20261130T020000.000Z",
                "event": {"map": "Up"},
            },
            {
                "startTime": "20261129T230000.000Z",
                "endTime": "20261130T010000.000Z",
                "event": {"map": "Live"},
            },
            {"endTime": "20261129T235500.000Z", "event": {"map": "Expired"}},
        ]
        with patch.object(discovery, "datetime", wraps=datetime) as clock:
            clock.now.return_value = datetime(2026, 11, 30, tzinfo=timezone.utc)
            await discovery.events_cmd.callback(interaction)
        description = interaction.followup.send.await_args.kwargs["embed"].description
        self.assertTrue(description.startswith("**Live**"))
        self.assertIn("Ends <t:", description)
        self.assertIn("Starts <t:", description)
        self.assertNotIn("Expired", description)

    async def test_autocomplete_prefers_prefix_and_empty_search_does_not_match_first(
        self,
    ):
        interaction = interaction_mock()
        interaction.client.brawl.brawlers.return_value = [
            {"name": "BULL"},
            {"name": "BIBI"},
            {"name": "MR. P"},
        ]
        choices = await discovery.autocomplete_brawler(interaction, "b")
        self.assertEqual([choice.value for choice in choices], ["BIBI", "BULL"])
        with self.assertRaises(InvalidLookup):
            await discovery.find_brawler(interaction, "  ")

    async def test_profile_uses_explicit_tag(self):
        interaction = interaction_mock()
        interaction.client.brawl.get.return_value = {"name": "Player", "trophies": 1234}
        await players.profile_cmd.callback(interaction, tag="#PPQ9")
        interaction.client.brawl.get.assert_awaited_once_with("/players/%23PPQ9")
        self.assertEqual(
            interaction.followup.send.await_args.kwargs["embed"].fields[0].value,
            "1,234",
        )

    async def test_audit_logging_is_optional_and_nonblocking(self):
        interaction = interaction_mock()
        interaction.user.display_name = "Tester"
        interaction.guild = None
        with patch.object(logger, "WEBHOOK_URL", ""):
            await logger.log_interaction(interaction, "profile")
            self.assertFalse(logger._tasks)
        with (
            patch.object(logger, "WEBHOOK_URL", "https://example.invalid"),
            patch.object(logger, "send_log", new_callable=AsyncMock) as send,
        ):
            await logger.log_interaction(interaction, "profile")
            await asyncio.sleep(0)
            send.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
