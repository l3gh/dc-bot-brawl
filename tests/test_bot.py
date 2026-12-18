import asyncio
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, call, patch

import aiohttp
import discord
from matplotlib.collections import LineCollection
from matplotlib.colors import to_hex

import account
import bot
import clubs
import discovery
import logger
import player_store
import players
import presentation
import ranked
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


def card_text(view):
    container = view.to_components()[0]
    assert container["type"] == discord.ComponentType.container.value
    return "\n".join(
        item["content"] for item in container["components"] if item["type"] == 10
    )


def button(view, label):
    return next(
        item
        for item in view.walk_children()
        if isinstance(item, discord.ui.Button) and item.label == label
    )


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
        data = build_trophy_graph([100, 97, 105])
        self.assertTrue(data.read().startswith(b"\x89PNG\r\n\x1a\n"))

    def test_battle_rows_and_chart_agree_on_trophy_changes(self):
        tag = "#PPQ9"
        opponent = {"tag": "#QQQ9", "trophyChange": 99}
        battles = [
            {"battle": {"players": [opponent, {"tag": tag, "trophyChange": 8}]}},
            {"battle": {"trophyChange": 0, "teams": [[{"tag": tag, "trophyChange": 6}]]}},
            {"battle": {"teams": [{"players": [
                {"tag": tag, "brawlers": [{"trophyChange": -2}, {"trophyChange": -1}]},
            ]}]}},
            {"battle": {"players": [
                {"tag": tag, "brawlers": [{"trophyChange": 2}, {}]},
            ]}},
            {"battle": {"players": [opponent]}},
        ]

        rows = players.battle_rows(battles, "ppq9")
        for row, label in zip(rows[:3], ("+8 trophies", "+0 trophies", "-3 trophies")):
            self.assertIn(label, row)
        for row in rows[3:]:
            self.assertNotIn(" trophies", row)
        self.assertEqual(
            battlelog_to_trophy_history(battles, 105, "ppq9"), [100, 97, 97, 105]
        )

    def test_ranked_graph_colors_rank_bands_and_marks_next_cutoff(self):
        with patch.object(ranked.Figure, "savefig", autospec=True) as save:
            ranked.build_ranked_graph([5340, 5181, 5716, 5660])
        axis = save.call_args.args[0].axes[0]

        self.assertEqual(
            [label.get_text() for label in axis.texts if " · " in label.get_text()],
            ["Mythic II · 5,000", "Mythic III · 5,500", "Legendary I · 6,000"],
        )
        self.assertEqual(
            [to_hex(band.get_facecolor()) for band in axis.patches],
            ["#ed6bea", "#ed6bea", "#ff6458"],
        )
        self.assertEqual(
            [(line.get_ydata()[0], line.get_linestyle()) for line in axis.lines],
            [(5500, "-"), (6000, "--")],
        )
        self.assertLess(axis.get_ylim()[0], 5181)
        self.assertGreater(axis.get_ylim()[1], 6000)
        trace = next(item for item in axis.collections if isinstance(item, LineCollection))
        self.assertEqual([to_hex(color) for color in trace.get_colors()], ["#ff9a9e", "#65e2ae", "#ff9a9e"])

    def test_ranked_graph_labels_all_rank_groups_for_a_full_ladder(self):
        with patch.object(ranked.Figure, "savefig", autospec=True) as save:
            ranked.build_ranked_graph([0, 11250, 11650])
        axis = save.call_args.args[0].axes[0]

        self.assertEqual(
            [label.get_text() for label in axis.texts if " · " in label.get_text()],
            [
                "Bronze · 0", "Silver · 750", "Gold · 1,500", "Diamond · 3,000",
                "Mythic · 4,500", "Legendary · 6,000", "Masters · 8,250", "Pro · 11,250",
            ],
        )
        self.assertEqual(len(axis.patches), 22)
        self.assertTrue(all(line.get_linestyle() == "-" for line in axis.lines))

    def test_commands_serialize(self):
        instance = bot.BrawlBot("test")
        commands = {
            command.name: command.to_dict(instance.tree)
            for command in instance.tree.get_commands()
        }
        self.assertEqual(
            set(commands),
            {
                "link",
                "unlink",
                "profile",
                "compare",
                "club",
                "events",
                "rankings",
                "rankedgraph",
                "schedules",
                "help",
                "restart",
            },
        )
        options = {option["name"]: option for option in commands["rankings"]["options"]}
        self.assertTrue(options["brawler"]["autocomplete"])
        self.assertEqual(
            [choice["name"] for choice in options["board"]["choices"]],
            ["Players", "Clubs"],
        )
        self.assertEqual(
            [
                (option["name"], option["required"])
                for option in commands["rankedgraph"]["options"]
            ],
            [("user", False), ("tag", False), ("season", False)],
        )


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
        interaction.id = 1
        instance = interaction.client = bot.BrawlBot("test")
        instance.is_owner = AsyncMock(return_value=False)
        instance.change_presence = AsyncMock()
        instance.close = AsyncMock()
        await bot.restart_cmd.callback(interaction)
        self.assertTrue(
            interaction.response.send_message.await_args.kwargs["ephemeral"]
        )
        instance.close.assert_not_awaited()
        instance.change_presence.assert_not_awaited()
        instance.is_owner.return_value = True
        duplicate = interaction_mock()
        duplicate.id = 2
        duplicate.client = instance
        with patch.object(bot.asyncio, "sleep", new_callable=AsyncMock) as sleep:
            await bot.restart_cmd.callback(interaction)
            await bot.restart_cmd.callback(duplicate)
        sleep.assert_awaited_once_with(bot.RESTARTING_SECONDS)
        presence = instance.change_presence
        presence.assert_awaited_once()
        self.assertEqual(presence.await_args.kwargs["activity"].state, "Restarting…")
        self.assertEqual(instance.restart_interaction_id, 1)
        with patch.object(bot, "log_interaction", new_callable=AsyncMock):
            await instance.on_app_command_completion(duplicate, bot.restart_cmd)
            instance.close.assert_not_awaited()
            await instance.on_app_command_completion(interaction, bot.restart_cmd)
        instance.close.assert_awaited_once()

    async def test_startup_activity_returns_to_normal_once(self):
        instance = bot.BrawlBot("test")
        self.assertEqual(instance.activity.state, "Restarted")
        with (
            patch.object(bot.asyncio, "sleep", new_callable=AsyncMock) as sleep,
            patch.object(instance, "change_presence", new_callable=AsyncMock) as presence,
        ):
            await instance.on_ready()
            await instance.on_ready()
        sleep.assert_awaited_once_with(bot.RESTARTED_SECONDS)
        self.assertEqual(
            presence.await_args_list,
            [call(activity=bot.RESTARTED_ACTIVITY), call(activity=bot.NORMAL_ACTIVITY)],
        )
        self.assertIsInstance(instance.activity, discord.CustomActivity)
        self.assertEqual(instance.activity.state, "BrawlBot")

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
        self.assertTrue(button(view, "Previous").disabled)
        self.assertFalse(button(view, "Next").disabled)
        other = interaction_mock()
        other.user.id = 456
        self.assertFalse(await view.interaction_check(other))
        other.response.send_message.assert_awaited_once()
        self.assertTrue(await view.interaction_check(interaction))
        await button(view, "Next").callback(interaction)
        await button(view, "Next").callback(interaction)
        interaction.edit_original_response.assert_awaited_with(view=view)
        self.assertIn("13–13 of 13", card_text(view))
        self.assertTrue(button(view, "Next").disabled)
        self.assertFalse(button(view, "Previous").disabled)

    async def test_sort_resets_pagination_and_expiry_disables_controls(self):
        interaction = interaction_mock()
        view = presentation.PagedCard(
            123, "Rows", {"Trophies": ["A"] * 7, "Name": ["B"]}
        )
        await view.send(interaction)
        await button(view, "Next").callback(interaction)
        select = next(
            item for item in view.walk_children() if isinstance(item, discord.ui.Select)
        )
        with patch.object(discord.ui.Select, "values", ["Name"]):
            await select.callback(interaction)
        self.assertEqual(view.index, 0)
        self.assertEqual(view.group, "Name")
        self.assertIn("\nB\n", card_text(view))
        view.message.edit = AsyncMock()
        await view.on_timeout()
        view.message.edit.assert_awaited_once_with(view=view)
        select = next(
            item for item in view.walk_children() if isinstance(item, discord.ui.Select)
        )
        self.assertTrue(select.disabled)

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
        view = interaction.followup.send.await_args.kwargs["view"]
        self.assertIn("**Live**", card_text(view))
        self.assertIn("Ends <t:", card_text(view))
        self.assertNotIn("**Up**", card_text(view))
        self.assertNotIn("Expired", str(view.groups))
        self.assertIn("Starts <t:", view.groups["Upcoming"][0])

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

    async def test_rankings_selects_player_club_and_brawler_boards(self):
        for options, path, heading in (
            ({}, "/rankings/global/players?limit=100", "Player rankings"),
            (
                {"board": "Clubs", "country": " us "},
                "/rankings/US/clubs?limit=100",
                "Club rankings",
            ),
            (
                {"brawler": "shelly"},
                "/rankings/global/brawlers/16000000?limit=100",
                "Shelly rankings",
            ),
        ):
            with self.subTest(options=options):
                interaction = interaction_mock()
                interaction.client.brawl.brawlers.return_value = [
                    {"name": "Shelly", "id": 16000000}
                ]
                interaction.client.brawl.get.return_value = {
                    "items": [{"name": "Entry", "trophies": 23}]
                }
                await discovery.rankings_cmd.callback(interaction, **options)
                interaction.client.brawl.get.assert_awaited_once_with(path)
                card = interaction.followup.send.await_args.kwargs["view"]
                self.assertIn(heading, card_text(card))
                self.assertIn("23 trophies", card_text(card))

    async def test_club_rankings_rejects_brawler_option_without_fetching(self):
        interaction = interaction_mock()
        with self.assertRaisesRegex(InvalidLookup, "Choose Players"):
            await discovery.rankings_cmd.callback(
                interaction, board="Clubs", brawler="Shelly"
            )
        interaction.client.brawl.get.assert_not_awaited()
        interaction.client.brawl.brawlers.assert_not_awaited()

    async def test_profile_uses_explicit_tag(self):
        interaction = interaction_mock()
        interaction.client.brawl.get.return_value = {"name": "Player", "trophies": 1234}
        await players.profile_cmd.callback(interaction, tag="#PPQ9")
        interaction.client.brawl.get.assert_awaited_once_with("/players/%23PPQ9")
        view = interaction.followup.send.await_args.kwargs["view"]
        self.assertIn("### 1,234 trophies", card_text(view))
        await button(view, "Brawlers").callback(interaction)
        roster = interaction.followup.send.await_args.kwargs
        self.assertTrue(roster["ephemeral"])
        self.assertIn("Peak trophies", roster["view"].groups)
        interaction.client.brawl.get.assert_awaited_once_with("/players/%23PPQ9")
        interaction.client.brawl.get.return_value = {"items": []}
        await button(view, "Recent battles").callback(interaction)
        self.assertTrue(interaction.followup.send.await_args.kwargs["ephemeral"])
        interaction.client.brawl.get.assert_awaited_with("/players/%23PPQ9/battlelog")

    async def test_club_roster_uses_the_members_in_the_club_response(self):
        interaction = interaction_mock()
        interaction.client.brawl.get.return_value = {
            "name": "Club",
            "members": [
                {"name": "Zed", "role": "president", "trophies": 30},
                {"name": "Amy", "role": "member", "trophies": 50},
            ],
        }
        await clubs.club_cmd.callback(interaction, tag="C:#PPQ9")
        card = interaction.followup.send.await_args.kwargs["view"]
        self.assertIn("**2 members**", card_text(card))
        await button(card, "Members").callback(interaction)
        reply = interaction.followup.send.await_args.kwargs
        self.assertTrue(reply["ephemeral"])
        self.assertIn("Amy", reply["view"].groups["Trophies"][0])
        self.assertIn("Zed", reply["view"].groups["Role"][0])
        interaction.client.brawl.get.assert_awaited_once_with("/clubs/%23PPQ9")

    async def test_trophy_chart_serializes_as_attachment_media(self):
        interaction = interaction_mock()

        async def get(path):
            if path.endswith("/battlelog"):
                return {"items": [{"battle": {"players": [
                    {"tag": "#PPQ9", "trophyChange": 10},
                ]}}]}
            return {"name": "Player", "trophies": 1234}

        interaction.client.brawl.get.side_effect = get
        await players.profile_cmd.callback(interaction, tag="#PPQ9")
        profile = interaction.followup.send.await_args.kwargs["view"]
        await button(profile, "Trophy chart").callback(interaction)
        payload = interaction.followup.send.await_args.kwargs
        self.assertTrue(payload["ephemeral"])
        self.assertEqual(payload["file"].filename, "trophy_graph.png")
        self.assertIn("+10 across 1", card_text(payload["view"]))
        components = payload["view"].to_components()[0]["components"]
        gallery = next(item for item in components if item["type"] == 12)
        self.assertEqual(
            gallery["items"][0]["media"]["url"], "attachment://trophy_graph.png"
        )

    async def test_ranked_text_aliases_share_chart_and_player_defaults(self):
        instance = bot.BrawlBot("test", text_commands=True)
        self.assertTrue(instance.intents.guild_messages)
        self.assertTrue(instance.intents.message_content)
        message = MagicMock(webhook_id=None)
        message.author.bot = False
        message.author.id = 123
        message.mentions = [MagicMock(id=456)]
        for content, target, season in (
            (".rg", 123, 51),
            (".rankedgraph <@456> 50", 456, 50),
            (".rg 50", 123, 50),
            (".rg #PPQ9 50", None, 50),
        ):
            message.content = content
            message.channel.send = AsyncMock()
            with (
                self.subTest(content=content),
                patch.object(presentation, "db_get", return_value="PPQ9") as lookup,
                patch.object(ranked, "tracker_json", side_effect=[
                    {"tag": "PPQ9", "seasons": [50, 51]},
                    {"season": season, "points": [[1796035200000, 5340]]},
                ]) as read,
            ):
                await instance.on_message(message)
                if target is None:
                    lookup.assert_not_called()
                else:
                    lookup.assert_called_once_with(target)
                read.assert_awaited_with(instance.session, f"PPQ9-{season}.json")
                reply = message.channel.send.await_args.kwargs
                self.assertEqual(reply["file"].filename, "ranked_graph.png")
                self.assertIn(f"Season {season}", card_text(reply["view"]))

    async def test_ranked_text_filters_and_errors(self):
        disabled = bot.BrawlBot("test")
        self.assertFalse(disabled.intents.message_content)
        instance = bot.BrawlBot("test", test_guild_id=42, text_commands=True)
        message = MagicMock(content=".rg", webhook_id=None)
        message.author.bot = False
        message.guild.id = 42
        message.channel.send = AsyncMock()
        with patch.object(ranked, "ranked_graph_text") as handler:
            await disabled.on_message(message)
            message.author.bot = True
            await instance.on_message(message)
            message.author.bot = False
            message.guild.id = 43
            await instance.on_message(message)
            message.guild.id = 42
            message.content = ".rgextra"
            await instance.on_message(message)
            handler.assert_not_awaited()

        for content, expected in ((".rg", "/link"), (".rg #PPQ9 bad", "Use `.rg")):
            message.content = content
            with patch.object(presentation, "db_get", return_value=None):
                await instance.on_message(message)
            self.assertIn(expected, message.channel.send.await_args.kwargs["embed"].description)

    async def test_rankedgraph_uses_linked_tag_and_attaches_latest_season_chart(self):
        interaction = interaction_mock()
        session = interaction.client.session
        responses = [
            {"tag": "PPQ9", "name": "Player", "seasons": [50, 51]},
            {
                "season": 51, "rank": "Mythic II",
                "points": [
                    [1796035200000, 5340],
                    [1796035500000, 5340],
                    [1796121900000, 5300],
                    [1796122200000, 5340],
                    [1796122500000, 5280],
                    [1796122800000, 5280],
                ],
            },
        ]
        context = session.get.return_value
        response = context.__aenter__.return_value
        response.status = 200
        response.json.side_effect = responses

        with (
            patch.object(presentation, "db_get", return_value="PPQ9") as lookup,
            patch.object(ranked, "build_ranked_graph", wraps=ranked.build_ranked_graph) as graph,
        ):
            await ranked.rankedgraph_cmd.callback(interaction)

        lookup.assert_called_once_with(123)
        graph.assert_called_once_with([5340, 5300, 5340, 5280])
        interaction.response.defer.assert_awaited_once()
        expected_urls = [
            f"{ranked.TRACKER_URL}/api/brawl-ranked/{file}"
            for file in ("PPQ9.json", "PPQ9-51.json")
        ]
        self.assertEqual(
            session.get.call_args_list,
            [call(url, allow_redirects=False) for url in expected_urls],
        )
        reply = interaction.followup.send.await_args.kwargs
        self.assertEqual(reply["file"].filename, "ranked_graph.png")
        self.assertTrue(reply["file"].fp.read().startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertIn("-60 Elo across 6 snapshots", card_text(reply["view"]))
        self.assertIn("Last checked <t:1796122800:f>", card_text(reply["view"]))
        self.assertEqual(
            button(reply["view"], "Open web tracker").url,
            f"{ranked.TRACKER_URL}/tools/ranked/?tag=PPQ9",
        )
        gallery = next(
            item for item in reply["view"].to_components()[0]["components"] if item["type"] == 12
        )
        self.assertEqual(gallery["items"][0]["media"]["url"], "attachment://ranked_graph.png")
        interaction.client.brawl.get.assert_not_awaited()

    async def test_rankedgraph_missing_tag_is_a_friendly_error(self):
        interaction = interaction_mock()
        response = interaction.client.session.get.return_value.__aenter__.return_value
        response.status = 404
        with self.assertRaisesRegex(InvalidLookup, "no saved Ranked Elo"):
            await ranked.rankedgraph_cmd.callback(interaction, tag="#PPQ9")
        response.json.assert_not_awaited()
        interaction.followup.send.assert_not_awaited()

    async def test_rankedgraph_requested_season_has_single_point(self):
        interaction = interaction_mock()
        read = AsyncMock(side_effect=[
            {"tag": "PPQ9", "name": "Player", "seasons": [51, 50]},
            {"season": 50, "rank": "", "points": [[1796035200000, 0]]},
        ])
        with patch.object(ranked, "tracker_json", read):
            await ranked.rankedgraph_cmd.callback(interaction, tag="#PPQ9", season=50)
        read.assert_awaited_with(interaction.client.session, "PPQ9-50.json")
        text = card_text(interaction.followup.send.await_args.kwargs["view"])
        self.assertIn("**0 Elo**", text)
        self.assertIn("First snapshot", text)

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
