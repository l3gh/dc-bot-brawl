import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import discord

import player_store
import ranked_timer
import scheduled_posts as jobs
import schedules
from brawl_api import InvalidLookup


def instant(value):
    return int(datetime.fromisoformat(value + "+00:00").timestamp())


class ScheduleTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        database = patch.object(
            player_store, "DB_PATH", Path(directory.name) / "test.db"
        )
        database.start()
        self.addCleanup(database.stop)
        player_store.db_init()
        self.post = jobs.Post(1, 123, "PPQ9", "10")
        self.i = MagicMock(guild_id=1, edit_original_response=AsyncMock())
        self.i.user.id = 42
        self.i.permissions.manage_guild = True
        self.i.response = AsyncMock()
        self.i.response.is_done = lambda: self.i.response.defer.await_count > 0
        self.i.followup.send = AsyncMock()
        self.i.client.is_owner = AsyncMock(return_value=False)
        self.i.client.test_guild_id = None

    def test_calendar(self):
        self.assertEqual(
            jobs.next_run("02:30", "Europe/Berlin", instant("2026-03-29T00:00")),
            instant("2026-03-29T01:30"),
        )
        self.assertEqual(
            jobs.next_run("02:30", "Europe/Berlin", instant("2026-10-25T00:31")),
            instant("2026-10-26T01:30"),
        )
        for timing, zone in [("24:00", "UTC"), ("0", "UTC"), ("12:30", "bad/zone")]:
            with self.assertRaises(InvalidLookup):
                jobs.next_run(timing, zone, 0)

    def test_isolation_pause_and_claim(self):
        self.assertEqual(jobs.pending(100000, None), [])
        post = self.post.save(True)
        player_store.db_init()
        self.assertEqual(jobs.load(1), post)
        self.assertEqual(jobs.load(2), jobs.Post(2))
        self.assertFalse(jobs.pending(post.due, 2))
        self.assertFalse(jobs.claim(post, post.due - 1))
        self.assertTrue(jobs.claim(post, post.due + 1201))
        self.assertFalse(jobs.claim(post, post.due + 1201))
        self.assertEqual(jobs.load(1).due, post.due + 1800)
        paused = post.save(False)
        self.assertFalse(jobs.pending(post.due + 9999, None))
        with self.assertRaises(InvalidLookup):
            post.save(True)
        self.assertIsNotNone(paused.save(True).due)

    async def test_manager_never_reads_global_and_modal_rechecks(self):
        i = self.i
        with patch("schedules.collector") as control:
            await schedules.schedules_cmd.callback(i)
            i.response.defer.assert_awaited_once_with(ephemeral=True)
            self.assertNotIn(
                "Global", i.edit_original_response.call_args.kwargs["content"]
            )
            view = schedules.Editor(i, self.post)
            await view.open_global(i)
            control.assert_not_called()
            self.assertTrue(await view.interaction_check(i))
            i.permissions.manage_guild = False
            await schedules.Timing(view).on_submit(i)
            self.assertEqual(i.edit_original_response.await_count, 1)
            self.assertFalse(await view.interaction_check(i))
            i.client.is_owner.return_value = True
            global_view = schedules.Editor(i, self.post, True)
            self.assertTrue(await global_view.interaction_check(i))
            i.guild_id = 2
            self.assertFalse(await global_view.interaction_check(i))
            i.guild_id = 1
            i.user.id = 50
            self.assertFalse(await view.interaction_check(i))

    async def test_global_controls(self):
        i = self.i
        i.client.is_owner.return_value = True
        with patch(
            "schedules.collector",
            return_value={"minutes": 5, "active": True, "due": 600},
        ) as control:
            await schedules.Editor(i, self.post).open_global(i)
            view = i.edit_original_response.call_args.kwargs["view"]
            self.assertTrue(view.global_task)
            self.assertEqual(schedules.Timing(view).when.default, "5")
            await view.toggle(i)
            control.assert_any_call("pause")
            await view.run(i)
            control.assert_any_call("run")
            i.client.is_owner.return_value = False
            self.assertFalse(await view.interaction_check(i))

    async def test_preview_and_delivery_share_snapshots(self):
        i = self.i
        channel = MagicMock(spec=discord.TextChannel)
        channel.send = AsyncMock()
        i.client.get_guild.return_value.get_channel.return_value = channel
        channel.guild.id = 2
        with self.assertRaises(InvalidLookup):
            jobs.destination(i.client, self.post)
        channel.guild.id = 1
        data = [
            {"tag": "PPQ9", "seasons": [1]},
            {"season": 1, "points": [[1234000, 2000]]},
        ]
        with (
            patch.dict(os.environ, RANKED_POST_TAGS="PPQ9,PPQ8"),
            patch("schedules.collector") as control,
            patch("ranked.tracker_json", side_effect=data * 2),
            patch("scheduled_posts.time.time", return_value=1000) as clock,
        ):
            await schedules.Editor(i, self.post).detail(i)
            view = i.edit_original_response.call_args.kwargs["view"]
            self.assertTrue(
                next(
                    x for x in view.children if getattr(x, "label", None) == "Save"
                ).disabled
            )
            await view.preview(i)
            preview = i.followup.send.call_args.kwargs
            self.assertTrue(preview["ephemeral"])
            self.assertIn("<t:1234:f>", preview["content"])
            channel.send.assert_not_awaited()
            self.assertFalse(jobs.load(1).revision)
            await i.edit_original_response.call_args.kwargs["view"].save(i)
            clock.return_value = 1600
            posts = jobs.Posts(i.client)
            await posts.tick()
            await posts.tick()
            channel.send.assert_awaited_once()
            self.assertEqual(
                preview["content"], channel.send.call_args.kwargs["content"]
            )
            control.assert_not_called()


class TimerTests(unittest.TestCase):
    def test_calendar_and_fixed_unit(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(ranked_timer, "DIRECTORY", Path(directory)),
            patch.object(
                ranked_timer,
                "systemctl",
                return_value="TimersCalendar={ OnCalendar=*-*-* *:00/5:00 ; next_elapse=... }\nActiveState=active\nNextElapseUSecRealtime=Fri 2026-12-18 15:35:00 UTC",
            ) as systemctl,
        ):
            self.assertEqual(
                ranked_timer.control("status")["due"], instant("2026-12-18T15:35")
            )
            ranked_timer.control("15")
            self.assertIn(
                "OnCalendar=\nOnCalendar=*-*-* *:00/15:00",
                (Path(directory) / "90-discord.conf").read_text(),
            )
            systemctl.assert_any_call("restart", "brawl-ranked.timer")
            with self.assertRaises(ValueError):
                ranked_timer.control("1\n[Service]")
