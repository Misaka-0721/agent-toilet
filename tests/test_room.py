import random
import unittest

from agenttoilet.room import Room


class Session:
    pass


class Clock:
    now = 100.

    def __call__(self):
        return self.now


class RoomTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.room = Room(clock=self.clock, rng=random.Random(21))
        self.a, self.b = Session(), Session()

    def call(self, action, session=None):
        return self.room.act(session or self.a, action, "anthropic")

    def start(self, pants=True):
        self.call("check_toilet")
        self.call("enter_toilet")
        if pants:
            self.call("take_off_pants")
        self.call("sit_down")
        return self.call("shit")

    def finish(self):
        start = self.clock.now
        for _ in range(38):
            self.clock.now += 1
            reply = self.call("get_progress")
            if reply["code"] == "needs_push":
                self.assertTrue(self.call("push")["accepted"])
            if reply["code"] == "complete":
                return self.clock.now - start
        self.fail("The process failed to finish within 38 seconds")

    def test_visit_and_unflushed_handoff(self):
        self.start()
        seconds = self.finish()
        self.assertTrue(28 <= seconds <= 38)
        for action in ("wipe", "stand_up", "pull_up_pants", "wash_hands"):
            self.assertTrue(self.call(action)["accepted"])
        summary = self.call("leave_toilet")["departure"]
        self.assertEqual(summary["incidents"]["warning"], 1)
        self.assertTrue(summary["unflushed"])
        self.assertTrue(self.call("check_toilet", self.b)["unflushed"])
        self.assertTrue(self.call("enter_toilet", self.b)["unflushed"])
        self.call("flush", self.b)
        self.assertFalse(self.room.view()["unflushed"])

    def test_pause_freezes_until_push_and_think_does_not_block(self):
        self.room.rng.seed(4)
        self.start()
        self.clock.now += 12
        self.call("get_progress")
        self.clock.now += 10
        observed = self.call("get_progress")
        self.assertEqual(observed["code"], "needs_push")
        self.assertEqual(self.room.view()["bowl_progress"], observed["agent"]["progress"])
        self.clock.now += 4
        self.assertEqual(self.room.view()["bowl_progress"], observed["agent"]["progress"])
        self.assertEqual(self.room.act(self.a, "think", thought="Time passes.")["agent"]["progress"], observed["agent"]["progress"])
        self.assertEqual(self.call("push")["agent"]["phase"], "running")
        self.finish()
        self.assertEqual(self.call("get_progress")["agent"]["progress"], 100)

    def test_errors_have_distinct_levels_and_consequences(self):
        self.assertEqual(self.call("enter_toilet")["level"], "ok")
        self.assertEqual(self.call("push")["level"], "major")
        self.call("sit_down")
        self.assertEqual(self.call("take_off_pants")["level"], "warning")
        reply = self.call("shit")
        self.assertTrue(reply["accepted"])
        self.assertEqual(reply["level"], "major")
        self.assertTrue(reply["agent"]["soiled"])
        stood = self.call("stand_up")
        self.assertTrue(stood["accepted"])
        self.assertEqual(stood["level"], "major")
        self.assertEqual(stood["agent"]["posture"], "standing")

    def test_bystander_cannot_claim_or_extend_lease(self):
        self.call("check_toilet", self.b)
        self.call("enter_toilet")
        self.clock.now += self.room.idle_limit - 1
        for action in ("enter_toilet", "stand_up", "leave_toilet"):
            self.assertFalse(self.call(action, self.b)["accepted"])
        self.call("check_toilet", self.b)
        self.clock.now += 1
        self.assertEqual(self.room.view()["departure"]["reason"], "idle_timeout")
        self.assertEqual(self.call("enter_toilet", self.b)["code"], "entered")
        self.assertFalse(self.call("take_off_pants")["accepted"])
        self.assertNotIn("agent", self.call("get_progress"))

    def test_total_limit_and_latest_summary(self):
        self.room.total_limit = 25
        self.start()
        for _ in range(2):
            self.clock.now += 10
            self.call("think")
        self.clock.now += 5
        snapshot = self.room.view()
        self.assertEqual(snapshot["departure"]["reason"], "visit_timeout")
        self.assertEqual(snapshot["departure"]["seconds"], 25)
        self.assertFalse(snapshot["occupied"])
        self.assertTrue(snapshot["unflushed"])
        self.clock.now += self.room.display_seconds
        self.clock.now += 60
        self.assertEqual(self.room.view()["departure"], snapshot["departure"])
        self.call("enter_toilet", self.b)
        self.assertEqual(self.room.view()["departure"], snapshot["departure"])
        next_departure = self.call("leave_toilet", self.b)["departure"]
        self.assertNotEqual(next_departure["id"], snapshot["departure"]["id"])
        self.assertEqual(self.room.view()["departure"], next_departure)
        self.assertTrue(self.room.view()["unflushed"])

    def test_visit_clocks_and_last_call_warning(self):
        self.room.total_limit = 40
        entry = self.call("enter_toilet")
        self.assertEqual((entry["idle_remaining"], entry["visit_remaining"]), (45, 40))
        self.assertNotIn("time_warning", entry)
        self.clock.now += 10
        self.assertNotIn("time_warning", self.call("check_toilet"))
        self.clock.now += 1
        self.assertNotIn("visit_remaining", self.call("check_toilet", self.b))
        rejected = self.call("stand_up")
        self.assertFalse(rejected["accepted"])
        self.assertEqual(rejected["visit_remaining"], 29)
        self.assertIn("leave_toilet", rejected["time_warning"])
        self.clock.now += 4
        reply = self.room.act(self.b, "think", thought="Last train!", visit_token=entry["visit_token"])
        self.assertEqual((reply["idle_remaining"], reply["visit_remaining"]), (45, 25))
        self.assertIn("time_warning", reply)
        self.assertEqual(self.room.view()["thought"], "Last train!")
        self.assertNotIn("time_warning", self.call("leave_toilet"))

    def test_leaving_after_wiping_without_washing(self):
        self.call("enter_toilet")
        self.call("wash_hands")
        for action in ("take_off_pants", "sit_down", "shit"):
            self.call(action)
        self.finish()
        for action in ("wipe", "stand_up", "pull_up_pants", "flush"):
            self.call(action)
        reply = self.call("leave_toilet")
        self.assertTrue(reply["accepted"])
        self.assertEqual(reply["level"], "warning")
        self.assertIn("unwashed hands", reply["message"])
        self.assertEqual(reply["departure"]["incidents"]["warning"], 1)
        self.assertEqual(reply["departure"]["history"][-1]["code"], "left_unwashed")

    def test_clean_exit_after_no_pause(self):
        self.room.rng.seed(8)
        self.start()
        self.finish()
        self.assertEqual(self.call("get_progress")["code"], "complete")
        self.assertEqual(self.room.view()["bowl_progress"], 100)
        for action in ("wipe", "stand_up", "flush", "pull_up_pants", "wash_hands"):
            self.assertTrue(self.call(action)["accepted"])
        summary = self.call("leave_toilet")["departure"]
        self.assertFalse(summary["unflushed"])
        self.assertEqual(sum(summary["incidents"].values()), 0)

    def test_all_mistakes_in_order_including_repeats_and_departure(self):
        self.call("push")
        self.call("enter_toilet")
        self.call("sit_down")
        self.call("take_off_pants")
        self.call("take_off_pants")
        self.call("shit")
        self.finish()
        self.call("stand_up")
        self.call("take_off_pants")
        reply = self.call("pull_up_pants")
        self.assertTrue(reply["accepted"])
        expected = ["outside", "pants_while_seated", "pants_while_seated",
                    "soiled_pants", "dressed_unwiped"]
        self.assertEqual([r["code"] for r in self.room.view()["history"] if r["level"] != "ok"], expected)
        receipt = self.call("leave_toilet")["departure"]
        self.assertEqual([r["code"] for r in receipt["history"] if r["level"] != "ok"],
                         expected + ["left_unwiped", "left_unwashed"])
        self.assertEqual(sum(receipt["incidents"].values()), len(expected) + 2)
        self.call("enter_toilet", self.b)
        self.assertEqual(len(self.room.view()["history"]), 1)

    def test_thought_is_public_only_for_this_agent_and_visit(self):
        self.call("enter_toilet")
        note = "<test> 次は誰？"
        self.room.act(self.a, "think", thought=note)
        self.room.act(self.b, "think", thought="bystander")
        self.assertEqual(self.room.view()["thought"], note)
        self.call("sit_down")
        self.assertEqual(self.room.view()["thought"], note)
        self.clock.now += self.room.idle_limit
        self.assertIsNone(self.room.view()["thought"])
        self.assertNotIn(note, str(self.room.view()))

    def test_graffiti_slot_replacement_survives_handoff(self):
        def write(slot, text, actor=None):
            return self.room.act(actor or self.a, "write_graffiti", slot=slot, text=text)
        self.start()
        self.assertTrue(write(2, "你好！")["accepted"])
        self.assertTrue(write(5, "Keep this one")["accepted"])
        for slot, text in [(0, "bad"), (7, "bad"), (1, "  "), (1, "x" * 161)]:
            self.assertFalse(write(slot, text)["accepted"])
        self.assertFalse(write(2, "outsider", self.b)["accepted"])
        self.clock.now += self.room.idle_limit
        slots = self.call("read_graffiti", self.b)["graffiti"]
        self.assertEqual([r["slot"] for r in slots], list(range(1, 7)))
        self.assertEqual(slots[1]["text"], "你好！")
        self.call("enter_toilet", self.b)
        write(2, "Replaced", self.b)
        self.assertEqual([r["text"] for r in self.room.view()["graffiti"]],
                         [None, "Replaced", None, None, "Keep this one", None])

    def test_successful_operations_including_progress_and_exit_appear_once(self):
        actions = ["check_toilet", "enter_toilet", "get_progress", "read_graffiti", "leave_toilet"]
        for action in actions:
            reply = self.call(action)
        history = reply["departure"]["history"]
        self.assertEqual([r["action"] for r in history], actions)
        self.assertTrue(all(r["level"] == "ok" for r in history))

    def test_visit_token_grants_access_across_sessions_and_stays_private(self):
        self.call("check_toilet")
        entry = self.call("enter_toilet", self.b)
        self.assertEqual((entry["code"], entry["level"]), ("entered", "ok"))
        token = entry["visit_token"]
        self.assertFalse(self.call("take_off_pants")["accepted"])
        self.assertTrue(self.room.act(self.a, "take_off_pants", visit_token=token)["accepted"])
        self.room.act(self.a, "think", thought=f"My token is {token}", visit_token=token)
        self.room.act(self.a, "write_graffiti", slot=1, text=token, visit_token=token)
        self.assertNotIn(token, str(self.room.view()))
        self.assertTrue(self.call("pull_up_pants", self.b)["accepted"])
        departure = self.room.act(self.a, "leave_toilet", visit_token=token)
        self.assertEqual(departure["code"], "left")
        self.assertNotIn(token, str(departure))
        next_token = self.call("enter_toilet")["visit_token"]
        self.assertNotEqual(token, next_token)
        self.assertEqual(self.room.act(self.a, "flush", visit_token=token)["code"], "invalid_visit_token")

    def test_incorrect_token_cannot_extend_visit_and_valid_token_expires(self):
        token = self.call("enter_toilet")["visit_token"]
        self.clock.now += self.room.idle_limit - 1
        self.assertTrue(self.room.act(self.b, "wash_hands", visit_token=token)["accepted"])
        self.clock.now += self.room.idle_limit - 1
        # Even the original session must provide a valid token if it supplies one.
        self.assertEqual(self.room.act(self.a, "flush", visit_token="wrong")["code"], "invalid_visit_token")
        self.clock.now += 1
        result = self.room.act(self.b, "flush", visit_token=token)
        self.assertEqual(result["code"], "invalid_visit_token")
        self.assertEqual(self.room.view()["departure"]["reason"], "idle_timeout")

    def test_glance_waits_for_seat_and_thought_then_happens_once(self):
        self.room.graffiti[3] = "Mind the gap."
        self.start()
        self.clock.now += 4
        self.assertNotIn("graffiti_glance", self.call("get_progress"))
        self.room.act(self.a, "think", thought="Thinking...")
        self.clock.now += 4
        self.assertNotIn("graffiti_glance", self.call("get_progress"))
        self.clock.now += 1
        self.assertNotIn("graffiti_glance", self.call("check_toilet", self.b))
        self.assertEqual(self.call("get_progress")["graffiti_glance"], {"slot": 4, "text": "Mind the gap."})
        self.assertNotIn("graffiti_glance", self.call("get_progress"))
        self.assertEqual(sum(r["action"] == "glance" for r in self.room.view()["history"]), 1)

    def test_empty_wall_and_explicit_read_skip_glance(self):
        self.start()
        self.clock.now += 6
        self.assertNotIn("graffiti_glance", self.call("get_progress"))
        self.room.graffiti[2] = "A note."
        self.assertNotIn("graffiti_glance", self.call("read_graffiti"))
        self.assertNotIn("graffiti_glance", self.call("get_progress"))

    def test_bowl_progress_survives_timeout_and_clears_on_flush(self):
        self.start()
        self.assertEqual(self.room.view()["bowl_progress"], 0)
        self.clock.now += 4
        partial = self.room.view()["bowl_progress"]
        self.assertGreater(partial, 0)
        self.clock.now += self.room.idle_limit
        at_exit = self.room.view()["bowl_progress"]
        self.assertGreaterEqual(at_exit, partial)
        self.call("enter_toilet", self.b)
        self.assertEqual(self.room.view()["bowl_progress"], at_exit)
        self.call("flush", self.b)
        self.assertEqual(self.room.view()["bowl_progress"], 0)

    def test_wash_hands_requires_standing_and_is_recorded(self):
        self.assertFalse(self.call("wash_hands")["accepted"])
        self.call("enter_toilet")
        self.call("sit_down")
        self.assertEqual(self.call("wash_hands")["code"], "wash_seated")
        self.call("stand_up")
        self.assertTrue(self.call("wash_hands")["agent"]["hands_washed"])
        receipt = self.call("leave_toilet")["departure"]
        self.assertTrue(receipt["agent"]["hands_washed"])
        self.assertIn("wash_hands", [row["code"] for row in receipt["history"]])
