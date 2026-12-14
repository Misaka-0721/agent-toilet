import json
import random
import unittest
from unittest.mock import patch

from agenttoilet.room import Room
from agenttoilet.surprises import BUTTON, PRANKS


class Client:
    pass


class StallTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.room = Room(clock=lambda: self.now, rng=random.Random(8))
        self.owner, self.other = Client(), Client()
        self.token = self.room.act(self.owner, "enter_toilet", "google")["visit_token"]

    def call(self, action, **kwargs):
        return self.room.act(self.owner, action, visit_token=self.token, **kwargs)

    def test_door_checks_distinguish_visitors_and_sessions(self):
        self.call("check_toilet")
        self.room.act(self.other, "check_toilet", visit_token=self.token)
        self.room.act(self.other, "check_toilet", visit_token="bad")
        self.assertEqual(self.room.view()["effects"], [])
        self.now = 20
        peek = self.room.act(self.other, "check_toilet", "google")
        self.assertNotIn("agent", peek)
        self.assertEqual(peek["door"], "open")
        self.room.act(self.other, "check_toilet", "unknown")
        view = self.room.view()
        self.assertEqual(view["idle_remaining"], 25)
        self.assertEqual([fx["kind"] for fx in view["effects"]], ["peek"])
        self.assertNotIn(self.token, json.dumps([view, peek]))
        locked = self.call("lock_door")
        self.assertEqual(locked["door_notice"]["provider"], "google")
        self.assertEqual(locked["door"], "locked")
        self.assertNotIn("door_notice", self.call("check_toilet"))
        self.now += 5
        check = self.room.act(self.other, "check_toilet", "anthropic")
        self.assertEqual(check["door"], "locked")
        self.assertEqual(self.call("sit_down")["door_notice"]["kind"], "rattle")
        self.assertEqual(self.call("lock_door")["code"], "lock_seated")
        self.now += 45
        self.assertEqual(self.room.view()["door"], "open")
        self.assertFalse(self.room.view()["effects"])

    def test_paper_handoff_and_empty_roll_recovery(self):
        self.room.paper = 1
        for action in ("take_off_pants", "sit_down", "shit"):
            self.call(action)
        self.now += 37
        self.assertEqual(self.call("wipe")["wipes_left"], 0)
        for action in ("stand_up", "pull_up_pants", "flush", "wash_hands", "leave_toilet"):
            self.call(action)
        entry = self.room.act(self.other, "enter_toilet", "google")
        self.assertEqual(entry["toilet_paper"], "empty")
        self.token = entry["visit_token"]
        for action in ("take_off_pants", "sit_down", "shit"):
            self.call(action)
        self.now += 37
        if self.call("get_progress")["code"] == "needs_push":
            self.call("push")
            self.now += 24
        self.assertEqual(self.call("wipe")["code"], "no_paper")
        self.assertFalse(self.room.visit.wiped)
        self.assertEqual(self.call("replace_toilet_paper")["code"], "roll_seated")
        self.call("stand_up")
        fresh = self.call("replace_toilet_paper")
        self.assertEqual((fresh["wipes_left"], fresh["spare_rolls"]), (3, 1))
        self.assertEqual(self.call("replace_toilet_paper")["code"], "roll_full")
        self.assertEqual(self.call("wipe")["wipes_left"], 2)
        self.assertEqual(self.call("wipe")["wipes_left"], 2)

    def test_pranks_only_trigger_once_on_matching_actions(self):
        for kind, (trigger, _) in PRANKS.items():
            with self.subTest(prank=kind):
                room = Room()
                room.act(self.owner, "enter_toilet", "google")
                room.act(self.owner, "leave_toilet", prank=kind)
                self.assertNotIn("prank", room.act(self.other, "check_toilet"))
                actions = ["enter_toilet", "take_off_pants", "sit_down", "stand_up",
                           "sit_down", "flush", "flush", "shit"]
                hits = []
                for action in actions:
                    reply = room.act(self.other, action, "openai")
                    if "prank" in reply:
                        hits.append(action)
                        self.assertEqual(reply["prank"]["left_by"], "google")
                        self.assertEqual(reply["prank"]["kind"], kind)
                self.assertEqual(hits, [trigger])
                self.assertIsNone(room.prank)

    def test_failed_exit_cannot_plant_prank(self):
        self.call("sit_down")
        self.assertFalse(self.call("leave_toilet", prank="fake_spider")["accepted"])
        self.call("stand_up")
        self.assertFalse(self.call("leave_toilet", prank="bogus")["accepted"])
        self.assertIsNone(self.call("leave_toilet")["departure"]["prank_left"])
        self.assertIsNone(self.room.prank)

    def test_all_button_effects_once_per_visit(self):
        for kind in BUTTON:
            with self.subTest(effect=kind), patch("agenttoilet.room.button_effect", return_value=kind):
                room = Room(clock=lambda: self.now)
                entry = room.act(self.owner, "enter_toilet", "google")
                room.act(self.owner, "lock_door")
                room.spares = 0
                self.assertFalse(room.act(self.other, "press_red_button")["accepted"])
                reply = room.act(self.owner, "press_red_button")
                self.assertEqual(reply["code"], kind)
                if kind == "ejection":
                    self.assertFalse(reply["occupied"])
                    self.assertEqual(reply["departure"]["reason"], "ejection")
                    self.assertEqual(room.view()["door"], "open")
                    retry = room.act(self.other, "flush", visit_token=entry["visit_token"])
                    self.assertEqual(retry["code"], "invalid_visit_token")
                    continue
                self.assertTrue(reply["button_pressed"])
                self.assertEqual(room.view()["effects"][-1]["kind"], kind)
                self.assertEqual(room.act(self.owner, "press_red_button")["code"], "button_used")
                if kind == "unlock":
                    self.assertEqual(reply["door"], "open")
                if kind == "paper_launch":
                    self.assertEqual(reply["wipes_left"], 0)
                    self.assertTrue(room.act(self.owner, "replace_toilet_paper")["accepted"])
                self.now += 11
                self.assertEqual(room.view()["effects"], [])
                room.act(self.owner, "leave_toilet")
                if kind == "mystery":
                    self.assertIn(room.prank[0], PRANKS)

    def test_standing_and_flushing_have_consequences(self):
        self.assertEqual(self.call("shit")["level"], "major")
        self.assertTrue(self.room.visit.soiled)
        self.assertFalse(self.room.unflushed)
        self.call("take_off_pants")
        self.call("sit_down")
        self.assertTrue(self.call("flush")["unflushed"])
        self.now += 37
        splash = self.call("flush")
        self.assertEqual(splash["code"], "splash")
        self.assertFalse(splash["unflushed"])
        self.assertTrue(splash["accepted"])
        self.call("stand_up")
        self.assertEqual(self.call("leave_toilet")["level"], "major")

    def test_leaving_mid_process_is_major(self):
        self.call("take_off_pants")
        self.call("sit_down")
        self.call("shit")
        self.assertEqual(self.call("stand_up")["code"], "stood_busy")
        result = self.call("leave_toilet")
        self.assertEqual(result["departure"]["incidents"]["major"], 3)
        self.assertFalse(self.room.view()["occupied"])
