"""
Focus coach: notices when your focus is slipping, and when you're in the zone.

It compares your most recent review cards with how you did earlier in the same
focus session. Only review cards count (new and learning cards are naturally
slower and shakier, so they'd look like fatigue when they aren't). It's tuned to
stay quiet: one nudge per session at most, never in the first 10 minutes, and
only when accuracy *and* speed both drop clearly.
"""

from __future__ import annotations

import json
import os
import statistics
import time

RECENT = 15            # the "how am I doing right now" window, in review cards
MIN_BASELINE = 12      # review cards needed before that window to compare against
MIN_ELAPSED = 10 * 60  # never nudge in the first 10 minutes
ACC_DROP = 0.15        # accuracy has to fall by at least 15 points...
ACC_CEILING = 0.75     # ...and be at or below 75%
SLOWER = 1.35          # answers have to be at least 35% slower
ZONE_ACC = 0.90        # "in the zone": 90%+ recent accuracy...
ZONE_PACE = 1.10       # ...at about your usual speed or faster
ZONE_WINDOW = 60       # offer the extra time in the last minute
EXTEND_MINUTES = 5
MIN_REVIEWS_TO_LOG = 20
HISTORY_DAYS = 14


def _acc(items) -> float:
    return sum(1 for ease, _ms in items if ease > 1) / len(items)


def _pace(items) -> float:
    return statistics.median(ms for _ease, ms in items)


def compare(log: list):
    """(earlier, recent) accuracy and pace, or None if there isn't enough to go on."""
    if len(log) < MIN_BASELINE + RECENT:
        return None
    earlier, recent = log[:-RECENT], log[-RECENT:]
    return {
        "acc_then": _acc(earlier), "acc_now": _acc(recent),
        "pace_then": _pace(earlier), "pace_now": _pace(recent),
    }


def slipping(log: list, elapsed: float) -> bool:
    if elapsed < MIN_ELAPSED:
        return False
    c = compare(log)
    if not c:
        return False
    return (
        c["acc_now"] <= c["acc_then"] - ACC_DROP
        and c["acc_now"] <= ACC_CEILING
        and c["pace_now"] >= c["pace_then"] * SLOWER
    )


def in_zone(log: list) -> bool:
    c = compare(log)
    if not c:
        return False
    return (
        c["acc_now"] >= ZONE_ACC
        and c["acc_now"] >= c["acc_then"] - (1 / RECENT + 0.01)  # one missed card is noise, not a slump
        and c["pace_now"] <= c["pace_then"] * ZONE_PACE
    )


class Coach:
    def __init__(self, path: str) -> None:
        self.path = path
        self.history: list = self._load()
        self.reset()

    # ---- one focus session
    def reset(self) -> None:
        self.nudge: dict | None = None
        self.slip_minute: int | None = None
        self.slip_nudged = False
        self.zone_offered = False
        self.extended = False
        self.logged = False

    def after_answer(self, log: list, elapsed: float, can_break: bool) -> bool:
        """Called after each answer while focusing. Returns True if the nudge changed."""
        if self.slip_minute is not None or self.extended:
            return False
        if not slipping(log, elapsed):
            return False
        self.slip_minute = max(1, round(elapsed / 60))
        if can_break and not self.slip_nudged:
            self.slip_nudged = True
            self.nudge = {"kind": "slip", "text": "Focus is slipping"}
            return True
        return False

    def near_end(self, log: list, left: float) -> bool:
        """Called while focusing. Offers extra time once, in the last minute, if you're sharp."""
        if self.zone_offered or self.extended or self.slip_minute is not None:
            return False
        if left > ZONE_WINDOW or not in_zone(log):
            return False
        self.zone_offered = True
        self.nudge = {"kind": "zone", "text": "You're in the zone"}
        return True

    def dismiss(self) -> None:
        self.nudge = None

    def extend(self) -> None:
        self.extended = True
        self.nudge = None

    # ---- after the session
    def finish(self, log: list, focus_minutes: int) -> None:
        """Remember how this session went, if there was enough to judge."""
        self.nudge = None
        if self.logged or len(log) < MIN_REVIEWS_TO_LOG:
            return
        self.logged = True
        self.history.append({
            "t": int(time.time()),
            "focus": int(focus_minutes),
            "slip": self.slip_minute,
            "reviews": len(log),
        })
        self.history = self.history[-80:]
        self._save()

    def line(self, long_break: bool) -> str:
        """One sentence for the break screen about the session that just ended."""
        if long_break:
            hint = self.insight()
            if hint:
                return hint
        if self.slip_minute is not None:
            return f"Your focus started slipping around minute {self.slip_minute}."
        if self.extended:
            return "You stayed sharp the whole way through."
        return ""

    def insight(self) -> str:
        """A pattern across your recent sessions, once there's enough to say something honest."""
        cutoff = time.time() - HISTORY_DAYS * 86400
        recent = [s for s in self.history if s.get("t", 0) >= cutoff]
        if len(recent) < 5:
            return ""
        slips = [s["slip"] for s in recent if s.get("slip")]
        if len(slips) >= 3 and len(slips) / len(recent) >= 0.5:
            typical = round(statistics.median(slips))
            suggest = max(10, 5 * round(typical / 5))
            focus = statistics.median(s.get("focus", 25) for s in recent)
            if suggest < focus:
                return (f"Lately your focus tends to slip around minute {typical}. "
                        f"{suggest}-minute sessions might suit you better.")
            return f"Lately your focus tends to slip around minute {typical}."
        if len(slips) / len(recent) < 0.2:
            return "You've held your focus through almost all of your recent sessions."
        return ""

    # ---- storage (user_files survives add-on updates)
    def _load(self) -> list:
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, list) else []
        except (OSError, ValueError):
            return []

    def _save(self) -> None:
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.history, f)
            os.replace(tmp, self.path)
        except OSError:
            pass
