"""Timed MCP watches with deterministic pauses and no wall-clock delay."""

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from agenttoilet import server
from agenttoilet.room import Room


class Session:
    client_params = None


class ProgressTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.now = 0
        self.room = Room(total_limit=31, clock=lambda: self.now)
        self.session = Session()
        self.ctx = SimpleNamespace(session=self.session, report_progress=AsyncMock())
        self.token = self.room.act(self.session, "enter_toilet")["visit_token"]
        for action in ("take_off_pants", "sit_down", "shit"):
            self.room.act(self.session, action)
        self.room.visit.pause_at = 3
        self.enterContext(patch.object(server, "room", self.room))
        self.enterContext(patch.object(server, "previous_view", None))
        self.enterContext(patch.object(server, "OPERATION_SECONDS", 0))
        self.enterContext(patch.object(server.asyncio, "sleep", self.sleep))

    async def sleep(self, seconds):
        self.now += seconds

    async def test_pause_updates_its_own_row_and_clocks(self):
        async def concurrent_thought(progress, total, message):
            if self.now == 0:
                self.before = self.room.view()
                self.room.act(self.session, "think", thought="Mind the gap!")

        self.ctx.report_progress.side_effect = concurrent_thought
        reply = await server.get_progress(self.ctx, self.token, watch_seconds=8)
        self.assertEqual(reply["code"], "needs_push")
        self.assertEqual((reply["idle_remaining"], reply["visit_remaining"]), (42, 28))
        self.assertIn("time_warning", reply)
        self.assertEqual(self.before["history"][-1]["code"], "running")
        rows = self.room.view()["history"][-2:]
        self.assertEqual([row["code"] for row in rows], ["needs_push", "thinking"])

    async def test_kick_during_watch_finalizes_departure_log(self):
        self.room.total_limit = 2
        reply = await server.get_progress(self.ctx, self.token, watch_seconds=8)
        self.assertEqual(reply["code"], "visit_ended")
        rows = self.room.summary["history"][-2:]
        self.assertEqual([row["code"] for row in rows], ["visit_ended", "visit_timeout"])

    async def test_long_watch_delivers_one_door_notice_without_renewal(self):
        self.room.visit.pause_at = None
        self.room.visit.duration = 36
        visitor = Session()

        async def peek(progress, total, message):
            if self.now == 15:
                self.room.act(visitor, "check_toilet", "anthropic")

        self.ctx.report_progress.side_effect = peek
        reply = await server.get_progress(self.ctx, self.token, watch_seconds=30)
        self.assertEqual((reply["idle_remaining"], reply["visit_remaining"]), (15, 1))
        self.assertEqual(reply["door"], "open")
        self.assertEqual(reply["door_notice"]["kind"], "peek")
        self.assertFalse(self.room.view()["effects"])
        self.assertNotIn("door_notice", self.room.act(self.session, "check_toilet"))
