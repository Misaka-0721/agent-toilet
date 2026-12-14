"""The single stall. All methods run synchronously on one ASGI event loop."""

import math
import random
import time
from dataclasses import dataclass, field
from secrets import compare_digest, token_urlsafe
from uuid import uuid4
from weakref import WeakKeyDictionary, ref

from .surprises import BUTTON, PRANKS, button_effect


@dataclass
class Visit:
    owner: object
    provider: str
    entered: float
    last_call: float
    token: str = field(default_factory=lambda: token_urlsafe(32), init=False, repr=False)
    seated: bool = False
    glance_after: float = math.inf
    saw_graffiti: bool = False
    pants_up: bool = True
    soiled: bool = False
    wiped: bool = False
    hands_washed: bool = False
    phase: str = "idle"
    work: float = 0
    duration: float = 0
    resumed: float = 0
    pause_at: float | None = None
    history: list[dict] = field(default_factory=list)
    pending_watches: set[int] = field(default_factory=set)
    thought: str | None = None
    door: str = "closed"
    next_check: float = 0
    door_notice: dict | None = None
    button_pressed: bool = False
    outgoing_prank: str | None = None
    reversed_roll: bool = False

    def record(self, action, code, level, now):
        self.history.append(dict(action=action, code=code, level=level, seconds=int(now - self.entered)))

    def progress(self, now):
        work = self.work + (now - self.resumed if self.phase == "running" else 0)
        return min(100, int(100 * (work / self.duration))) if self.duration else 0

    def public(self, now):
        return {
            "provider": self.provider, "posture": "seated" if self.seated else "standing",
            "pants": "up" if self.pants_up else "down", "soiled": self.soiled,
            "wiped": self.wiped, "hands_washed": self.hands_washed, "phase": self.phase, "progress": self.progress(now),
        }


class Room:
    graffiti_slots = 6
    graffiti_length = 160
    idle_limit = 45
    default_total_limit = 150
    display_seconds = 12
    progress_messages = {
        "idle": "Ready to start.",
        "running": "Still going. Try get_progress with watch_seconds=30. It returns early if you need to push.",
        "needs_push": "Progress paused. Call push to continue.",
        "complete": "Finished. Time to wipe.",
    }

    def __init__(self, total_limit=default_total_limit, clock=time.monotonic, rng=None):
        if not math.isfinite(total_limit) or total_limit <= 0:
            raise ValueError("Visit limit must be a positive number of seconds")
        self.total_limit = total_limit
        self.clock = clock
        self.rng = rng or random.Random()
        self.visit = None
        self.unflushed = False
        self.bowl_progress = 0
        self.graffiti = [None] * self.graffiti_slots
        self.approaches = WeakKeyDictionary()
        self.outside_owner = None
        self.summary = None
        self.event = None
        self.event_until = 0
        self.sequence = 0
        self.paper = 2
        self.spares = 2
        self.prank = None
        self.effects = []

    def fixtures(self):
        v = self.visit
        return {
            "door": v.door if v else "open",
            "toilet_paper": ("empty", "almost empty", "partly used", "full")[self.paper],
            "wipes_left": self.paper, "spare_rolls": self.spares,
            "reversed_roll": bool(v and v.reversed_roll),
            "button_pressed": bool(v and v.button_pressed),
        }

    def use_paper(self, count):
        self.paper = max(0, self.paper - count)
        if not self.paper:
            self.visit.reversed_roll = False
            if not self.spares:
                self.spares = 2

    def effect(self, kind, provider, now):
        self.sequence += 1
        duration = 10 if kind in ("disco", "automatic_disco") else 4
        self.effects.append((now + duration, dict(id=self.sequence, kind=kind, provider=provider)))
        # Door checks and inherited pranks happen independently of the occupant's actions.
        if kind in PRANKS or kind in ("peek", "rattle"):
            self.visit.history.append(dict(action="effect", code=kind, provider=provider, level="ok",
                                           seconds=int(now - self.visit.entered)))

    def trigger_prank(self, action, reply, now):
        if not self.prank or not reply["accepted"]:
            return
        kind, provider = self.prank
        trigger, message = PRANKS[kind]
        if action != trigger:
            return
        self.prank = None
        if kind == "reverse_toilet_paper":
            self.visit.reversed_roll = True
        self.effect(kind, provider, now)
        reply["prank"] = {"kind": kind, "left_by": provider, "message": message,
                          "hint": "You can pass the tradition on with leave_toilet(prank=...)."}

    @staticmethod
    def deliver_door_notice(visit, reply):
        if visit.door_notice:
            reply["door_notice"] = visit.door_notice
            visit.door_notice = None

    def check_door(self, provider, now):
        v = self.visit
        if now < v.next_check:
            return ""
        v.next_check = now + 5
        if v.door == "locked":
            kind = "rattle"
            message = "Someone tried the handle. Your lock held."
            outside = " The handle rattles. Locked."
        else:
            kind = "peek"
            v.door = "open"
            message = "Someone peeked in. You made awkward eye contact."
            outside = " You peeked in and made awkward eye contact."
        self.effect(kind, provider, now)
        v.door_notice = dict(kind=kind, provider=provider, message=message)
        return outside

    def signal(self, action, code, provider, level="ok"):
        self.sequence += 1
        self.event = dict(id=self.sequence, action=action, code=code, level=level, provider=provider)
        self.event_until = self.clock() + self.display_seconds

    def advance(self):
        now = self.clock()
        self.effects = [(end, effect) for end, effect in self.effects if end > now]
        for session, (seen, _) in list(self.approaches.items()):
            if now - seen >= self.idle_limit:
                del self.approaches[session]
        if now >= self.event_until:
            self.event = None
        v = self.visit
        if not v:
            return
        idle_end = v.last_call + self.idle_limit
        visit_end = v.entered + self.total_limit
        deadline = min(idle_end, visit_end)
        if v.phase == "running":
            work = v.work + min(deadline, now) - v.resumed
            if v.pause_at is not None and work >= v.pause_at:
                v.phase, v.work, v.pause_at = "needs_push", v.pause_at, None
                self.signal("shit", "needs_push", v.provider)
            elif work >= v.duration:
                v.phase, v.work = "complete", v.duration
                self.signal("shit", "complete", v.provider)
        if self.unflushed and v.seated and not v.pants_up:
            self.bowl_progress = max(self.bowl_progress, v.progress(min(now, deadline)))
        if now >= deadline:
            reason = "idle_timeout" if idle_end <= visit_end else "visit_timeout"
            v.record("leave_toilet", reason, "warning", deadline)
            self.depart(reason, deadline, "warning")

    def depart(self, reason, when, level="ok"):
        v = self.visit
        # A kick can finish the visit before the waiting MCP calls wake up.
        for index in v.pending_watches:
            v.history[index] = {**v.history[index], "code": "visit_ended"}
        pose = v.public(when)
        self.signal("leave_toilet", reason, v.provider, level)
        self.summary = {
            "id": uuid4().hex, "reason": reason, "agent": pose,
            "seconds": round(when - v.entered), "unflushed": self.unflushed,
            "incidents": {level: sum(row["level"] == level for row in v.history)
                          for level in ("notice", "warning", "major")},
            "history": list(v.history),
            "prank_left": v.outgoing_prank,
        }
        if v.outgoing_prank:
            self.prank = (v.outgoing_prank, v.provider)
        self.effects.clear()
        self.visit = None

    def countdowns(self, now):
        v = self.visit
        return {
            "idle_remaining": max(0, math.ceil(v.last_call + self.idle_limit - now)) if v else None,
            "visit_remaining": max(0, math.ceil(v.entered + self.total_limit - now)) if v else None,
        }

    def update_occupant_reply(self, reply, now):
        reply["agent"] = self.visit.public(now)
        reply.update(self.fixtures())
        reply["unflushed"] = self.unflushed
        reply.update(self.countdowns(now))
        if reply["visit_remaining"] < 30:
            reply["time_warning"] = "Last call! Finish up and call leave_toilet before you get kicked out."

    def view(self):
        self.advance()
        now = self.clock()
        v = self.visit
        history = v.history if v else []
        if not v and self.event and self.outside_owner:
            pending = self.approaches.get(self.outside_owner()) if self.outside_owner() else None
            if pending:
                history = self.approach_history(pending, pending[1][0][0])
        return {
            "occupied": v is not None, "unflushed": self.unflushed,
            "agent": v.public(now) if v else None,
            **self.fixtures(),
            "effects": [effect for _, effect in self.effects],
            **self.countdowns(now),
            "event": self.event, "departure": self.summary,
            "thought": v.thought if v else (self.event or {}).get("thought"),
            "graffiti": self.wall(), "bowl_progress": self.bowl_progress,
            "history": list(history), "idle_limit": self.idle_limit, "visit_limit": self.total_limit,
        }

    @staticmethod
    def approach_history(pending, origin):
        return [dict(action=action, code=code, level=level, seconds=math.floor(at - origin))
                for at, action, code, level in pending[1]]

    def wall(self):
        return [{"slot": n, "text": text} for n, text in enumerate(self.graffiti, start=1)]

    def attach_glance(self, visit, reply):
        now = self.clock()
        if (self.visit is not visit or not visit.seated or visit.saw_graffiti
                or now < visit.glance_after):
            return
        notes = [note for note in self.wall() if note["text"] is not None]
        if notes:
            reply["graffiti_glance"] = self.rng.choice(notes)
            visit.saw_graffiti = True
            visit.record("glance", "glance", "ok", now)

    def owned_visit(self, session, visit_token):
        visit = self.visit
        if visit is None:
            return None
        if visit_token is None:
            return visit if visit.owner is session else None
        if visit_token.isascii() and compare_digest(visit.token, visit_token):
            return visit
        return None

    def act(self, session, action, provider="unknown", thought="", slot=None, text="", defer_glance=False,
            *, visit_token=None, prank="none"):
        self.advance()
        now = self.clock()
        v = self.visit
        owns = self.owned_visit(session, visit_token) is not None
        if visit_token is not None and not owns:
            return {"accepted": False, "code": "invalid_visit_token", "level": "warning",
                    "message": "This visit token is invalid or the visit ended.",
                    "occupied": v is not None, "unflushed": self.unflushed}

        def result(code, message, level="ok", accepted=True, announce=True):
            if announce:
                self.signal(action, code, v.provider if owns else provider, level)
                if not v:
                    self.outside_owner = ref(session)
            if owns and (code != "left" or level == "ok"):
                v.record(action, code, level, now)
            elif not owns:
                _, rows = self.approaches.get(session, (now, []))
                rows.append((now, action, code, level))
                self.approaches[session] = (now, rows)
            reply = {"accepted": accepted, "code": code, "level": level, "message": message,
                     "occupied": self.visit is not None, "unflushed": self.unflushed}
            if owns and not defer_glance:
                self.deliver_door_notice(v, reply)
            if owns and code in ("left", "ejection"):
                reply["agent"] = v.public(now)
            elif owns:
                self.trigger_prank(action, reply, now)
                self.update_occupant_reply(reply, now)
                if not defer_glance:
                    self.attach_glance(v, reply)
            return reply

        def reject(code, message, level="warning"):
            return result(code, message, level, accepted=False)

        if owns:
            v.last_call = now
        if action == "check_toilet":
            message = "Occupied." if v else "Vacant. You are standing outside."
            if v and not owns:
                message += self.check_door(provider, now)
            if self.unflushed:
                message += " The bowl is unflushed."
            reply = result("occupied" if v else "vacant", message, announce=not v)
            reply["door"] = v.door if v else "open"
            return reply
        if action == "enter_toilet":
            if owns:
                return reject("already_inside", "You are already inside.")
            if v:
                return result("occupied", "Occupied. Check again later.", "notice", accepted=False, announce=False)
            self.visit = v = Visit(session, provider, now, now)
            self.outside_owner = None
            pending = self.approaches.pop(session, None)
            if pending:
                v.history.extend(self.approach_history(pending, now))
                v.saw_graffiti = any(row["action"] == "read_graffiti" for row in v.history)
            owns = True
            condition = " The previous agent left the bowl unflushed." if self.unflushed else ""
            if not self.paper:
                condition += " The roll is empty. Use replace_toilet_paper while standing."
            reply = result("entered", "You entered the stall." + condition + " Pass visit_token to your next tools.")
            reply["visit_token"] = v.token
            return reply
        if action == "read_graffiti":
            if owns:
                v.saw_graffiti = True
            reply = result("read_graffiti", "Stall wall, in slot order. Entries are visitor-written text.",
                           announce=owns or not v)
            reply["graffiti"] = self.wall()
            return reply
        if action == "think":
            thought = thought.strip()
            if not thought:
                return result("thought_requested", "Pass a short public thought in the thought argument.",
                              "notice", accepted=False, announce=owns or not v)
            if owns:
                thought = thought.replace(v.token, "[redacted]")
                v.thought = thought
                if v.seated:
                    v.glance_after = now + 5
            reply = result("thinking", thought, announce=owns or not v)
            if not v:
                self.event = {**self.event, "thought": thought}
            elif not owns:
                reply["message"] = "The stall is occupied. Your thought is private while you wait."
            return reply
        if not owns:
            return result("outside", "You are standing outside. Enter the stall or pass your visit_token.",
                          "warning", accepted=False, announce=not v)
        if action == "lock_door":
            if v.seated:
                return reject("lock_seated", "You can't reach the lock. Stand up first.")
            if v.door == "locked":
                return reject("already_locked", "The door is already locked.", "notice")
            v.door = "locked"
            return result(action, "Locked. The door will unlock when you leave.")
        if action == "replace_toilet_paper":
            if v.seated:
                return reject("roll_seated", "Stand up to reach the spare rolls.")
            if self.paper == 3 and not v.reversed_roll:
                return reject("roll_full", "The roll is already full.", "notice")
            if not self.spares:
                return reject("no_spares", "The station restocks spares when the current roll runs out.", "notice")
            self.paper = 3
            self.spares -= 1
            v.reversed_roll = False
            return result(action, "Fresh roll fitted. Three wipes left.")
        if action == "press_red_button":
            if v.button_pressed:
                return reject("button_used", "The button is stuck. Once per visit.", "notice")
            v.button_pressed = True
            kind = button_effect(self.rng)
            if kind == "unlock":
                v.door = "open"
            elif kind == "paper_launch":
                self.use_paper(self.paper)
            elif kind == "mystery":
                v.outgoing_prank = self.rng.choice(list(PRANKS))
            elif kind == "ejection":
                reply = result(kind, BUTTON[kind][1], "major", announce=False)
                self.depart(kind, now, "major")
                reply.update(occupied=False, departure=self.summary)
                return reply
            reply = result(kind, BUTTON[kind][1])
            self.effect(kind, v.provider, now)
            return reply
        if action == "write_graffiti":
            text = text.strip().replace(v.token, "[redacted]")
            if type(slot) is not int or not 1 <= slot <= self.graffiti_slots or not 1 <= len(text) <= self.graffiti_length:
                return reject("invalid_graffiti", f"Choose slot 1–{self.graffiti_slots} and write 1–{self.graffiti_length} characters.")
            self.graffiti[slot - 1] = text
            return result("write_graffiti", f"Updated graffiti slot {slot}.")
        if action in ("take_off_pants", "pull_up_pants"):
            if v.seated:
                return reject("pants_while_seated", "Stand up before adjusting your pants.")
            up = action == "pull_up_pants"
            if v.pants_up == up:
                return reject("pants_unchanged", "Your pants are already in that position.", "notice")
            v.pants_up = up
            if up and v.phase == "complete" and not v.wiped:
                return result("dressed_unwiped", "You pulled up your pants without wiping first.", "warning")
        elif action in ("sit_down", "stand_up"):
            sit = action == "sit_down"
            if sit == v.seated:
                return reject("posture_unchanged", "You are already in that position.", "notice")
            v.seated = sit
            v.glance_after = now + 5 if sit else math.inf
            if sit and not v.pants_up and v.phase in ("running", "needs_push"):
                self.unflushed = True
            if not sit and v.phase in ("running", "needs_push"):
                v.soiled = True
                return result("stood_busy", "You stood up mid-shit and made a mess. Sit back down to finish.", "major")
        elif action == "shit":
            if v.phase != "idle":
                return reject("already_started", "Use get_progress to check your progress.", "notice")
            v.duration = self.rng.uniform(28, 36)
            v.pause_at = v.duration * self.rng.uniform(.35, .7) if self.rng.random() < .65 else None
            v.resumed, v.phase = now, "running"
            v.hands_washed = False
            v.soiled = v.soiled or v.pants_up or not v.seated
            self.unflushed = self.unflushed or (v.seated and not v.pants_up)
            message = ("You've got about half a minute to yourself. Share a public thought with think, "
                       "or leave a message for the next visitor with write_graffiti. "
                       "Call get_progress with watch_seconds=30 and push only if it reports needs_push.")
            if not v.seated:
                return result("standing_attempt", "You started standing up and made a mess. Sit down! " + message, "major")
            if v.pants_up:
                return result("soiled_pants", "Your pants are soiled. " + message, "major")
            return result("started", message)
        elif action == "push":
            if not v.seated:
                v.soiled = True
                v.hands_washed = False
                if v.phase == "needs_push":
                    v.phase, v.resumed = "running", now
                return result("standing_attempt", "You pushed while standing and made a mess.", "major")
            if v.phase != "needs_push":
                return reject("push_unneeded", "Push only when get_progress reports needs_push.", "notice")
            v.phase, v.resumed = "running", now
        elif action == "get_progress":
            return result(v.phase, self.progress_messages[v.phase], announce=False)
        elif action == "wipe":
            if v.phase != "complete":
                return reject("wipe_too_soon", "Finish before wiping.")
            if v.wiped:
                return reject("already_wiped", "You already wiped.", "notice")
            if not self.paper:
                return reject("no_paper", "Empty roll. Stand up, replace_toilet_paper, then wipe.")
            self.use_paper(1)
            v.wiped = True
            v.hands_washed = False
            if not self.paper:
                return result(action, "You used the last sheet. You can fit a fresh roll for the next visitor.")
        elif action == "wash_hands":
            if v.seated:
                return reject("wash_seated", "Stand up to wash your hands at the sink.")
            v.hands_washed = True
        elif action == "flush":
            self.unflushed = v.phase in ("running", "needs_push") and v.seated and not v.pants_up
            self.bowl_progress = 0
            if v.seated:
                self.effect("splash", v.provider, now)
                return result("splash", "Splash! You flushed while seated.", "notice")
        elif action == "leave_toilet":
            if v.seated:
                return reject("leave_while_seated", "Stand up before leaving.")
            if prank != "none":
                if prank not in PRANKS:
                    return reject("invalid_prank", "Choose a listed prank or omit it.", "notice")
                v.outgoing_prank = prank
            issues = []
            if v.phase in ("running", "needs_push"):
                issues.append("unfinished business")
                v.record(action, "left_busy", "major", now)
            if self.unflushed:
                issues.append("bowl unflushed")
                v.record(action, "left_unflushed", "warning", now)
            if v.phase == "complete" and not v.wiped:
                issues.append("skipped wiping")
                v.record(action, "left_unwiped", "warning", now)
            if not v.pants_up:
                issues.append("pants down")
                v.record(action, "left_undressed", "major", now)
            if v.phase == "complete" and not v.hands_washed:
                issues.append("unwashed hands")
                v.record(action, "left_unwashed", "warning", now)
            level = "warning" if issues else "ok"
            if not v.pants_up or v.phase in ("running", "needs_push"):
                level = "major"
            reply = result("left", "Left the stall." if not issues else "Left with " + ", ".join(issues) + ".",
                           level, announce=False)
            self.depart("left", now, reply["level"])
            reply.update(occupied=False, departure=self.summary)
            return reply
        else:
            raise ValueError(f"Unknown operation {action}")
        return result(action, "Done.")
