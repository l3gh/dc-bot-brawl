import asyncio
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp

import bot
import logger


class DatabaseTests(unittest.TestCase):
    def test_link_replace_and_unlink(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(bot, "DB_PATH", Path(directory) / "links.db"):
            bot.db_init()
            self.assertIsNone(bot.db_get(123))
            bot.db_set(123, "ABC")
            bot.db_set(123, "XYZ")
            self.assertEqual(bot.db_get(123), "XYZ")
            bot.db_delete(123)
            self.assertIsNone(bot.db_get(123))


class HelperTests(unittest.TestCase):
    def test_tag_normalization_and_url_encoding(self):
        self.assertEqual(bot._norm("  #abc  "), "ABC")
        self.assertEqual(bot._enc(" #a/b?c"), "%23A%2FB%3FC")

    def test_history_is_oldest_to_newest_and_skips_missing_changes(self):
        battles = [{"battle": {"trophyChange": 8}}, {"battle": {}}, {"battle": {"trophyChange": -3}}]
        self.assertEqual(bot.battlelog_to_trophy_history(battles, 105), [100, 97, 105])
        self.assertEqual(bot.battlelog_to_trophy_history([{"battle": {}}], 100), [])

    def test_graph_is_png(self):
        data = bot.build_trophy_graph("ABC", "Player", [100, 97, 105], 105, 200, 2)
        self.assertTrue(data.read().startswith(b"\x89PNG\r\n\x1a\n"))

    def test_expected_commands_registered(self):
        names = {command.name for command in bot.bot.tree.get_commands()}
        self.assertTrue({"link", "profile", "events", "trophygraph"} <= names)
        self.assertEqual(len(names), 21)


class AsyncTests(unittest.IsolatedAsyncioTestCase):
    async def test_api_error_response_and_timeout(self):
        response = AsyncMock()
        response.status = 403
        response.json.return_value = {"reason": "accessDenied", "message": "Invalid IP"}
        context = MagicMock()
        context.__aenter__ = AsyncMock(return_value=response)
        context.__aexit__ = AsyncMock(return_value=False)
        session = MagicMock()
        session.get.return_value = context
        with self.assertRaises(bot.BSError) as result:
            await bot.bs_get(session, "/brawlers")
        self.assertEqual((result.exception.status, result.exception.message), (403, "Invalid IP"))
        context.__aenter__.side_effect = asyncio.TimeoutError()
        with self.assertRaises(bot.BSError) as result:
            await bot.bs_get(session, "/brawlers")
        self.assertEqual(result.exception.reason, "connection_error")

    async def test_api_success(self):
        response = AsyncMock(status=200)
        response.json.return_value = {"items": [1]}
        context = MagicMock()
        context.__aenter__ = AsyncMock(return_value=response)
        context.__aexit__ = AsyncMock(return_value=False)
        session = MagicMock()
        session.get.return_value = context
        self.assertEqual(await bot.bs_get(session, "/brawlers"), {"items": [1]})

    async def test_audit_logging_is_optional_and_nonblocking(self):
        interaction = MagicMock()
        interaction.user.display_name = "Tester"
        interaction.guild = None
        with patch.object(logger, "WEBHOOK_URL", ""):
            await logger.log_interaction(interaction, "profile")
            self.assertFalse(logger._tasks)
        with patch.object(logger, "WEBHOOK_URL", "https://example.invalid"), patch.object(logger, "send_log", new_callable=AsyncMock) as send:
            await logger.log_interaction(interaction, "profile")
            await asyncio.sleep(0)
            send.assert_awaited_once()

    async def test_events_limits_embed_fields(self):
        interaction = MagicMock()
        interaction.response.defer = AsyncMock()
        interaction.followup.send = AsyncMock()
        events = [{"slotId": i, "event": {"mode": "gemGrab", "map": "Map"}} for i in range(30)]
        with patch.object(bot, "log_interaction", new_callable=AsyncMock), patch.object(bot, "bs_get", new_callable=AsyncMock, return_value=events):
            await bot.events_cmd.callback(interaction)
        embed = interaction.followup.send.await_args.kwargs["embed"]
        self.assertEqual(len(embed.fields), 25)
        self.assertIn("25 of 30", embed.footer.text)

    async def test_brawler_list_handles_empty_results(self):
        interaction = MagicMock()
        interaction.response.defer = AsyncMock()
        interaction.followup.send = AsyncMock()
        with patch.object(bot, "log_interaction", new_callable=AsyncMock), patch.object(bot, "bs_get", new_callable=AsyncMock, return_value={"items": []}):
            await bot.brawlerlist_cmd.callback(interaction)
        self.assertIn("(0)", interaction.followup.send.await_args.kwargs["embed"].title)

    async def test_resolve_tag_prioritizes_explicit_tag(self):
        interaction = MagicMock()
        with patch.object(bot, "db_get") as lookup:
            self.assertEqual(await bot.resolve_tag(interaction, None, " #abc "), "ABC")
            lookup.assert_not_called()


if __name__ == "__main__":
    unittest.main()
