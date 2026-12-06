"""
Review stats for the break screen.

Each answer is read back from Anki's review log, so the numbers match Anki's own
stats: which button was pressed, whether the card was new, learning or a review,
and how long you spent on it.
"""

from __future__ import annotations

import math
import time
from datetime import datetime, timedelta

# revlog.type: 0 learning, 1 review, 2 relearning, 3 filtered (early review).
# 4 and 5 are manual reschedules, which aren't real answers.
ANSWER_TYPES = (0, 1, 2, 3)
REVIEW_TYPES = (1, 3)


def _pct(passed: int, total: int):
    return round(100 * passed / total) if total else None


class SessionStats:
    """Answers given during the current (or just finished) focus session."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.buttons = [0, 0, 0, 0]  # again, hard, good, easy
        self.new = 0
        self.reviews = 0
        self.reviews_passed = 0
        self.ms = 0
        self.review_log: list = []  # (ease, ms) for each review card, in order, for the focus coach
        self._history: list = []    # (ease, kind, ms, is_new[, nid]) for each recorded answer, for undo
        self.note_ids: list[int] = []
        self.started_at: float | None = None

    def to_dict(self) -> dict:
        return {
            "buttons": list(self.buttons),
            "new": int(self.new),
            "reviews": int(self.reviews),
            "reviews_passed": int(self.reviews_passed),
            "ms": int(self.ms),
            "review_log": [list(x) for x in self.review_log],
            "history": [list(x) for x in self._history],
            "note_ids": list(self.note_ids),
            "started_at": self.started_at,
        }

    def from_dict(self, data: dict) -> None:
        self.reset()
        if not isinstance(data, dict):
            return
        btns = data.get("buttons")
        if isinstance(btns, list) and len(btns) == 4:
            self.buttons = [max(0, int(x or 0)) for x in btns]
        self.new = max(0, int(data.get("new") or 0))
        self.reviews = max(0, int(data.get("reviews") or 0))
        self.reviews_passed = max(0, int(data.get("reviews_passed") or 0))
        self.ms = max(0, int(data.get("ms") or 0))
        rlog = data.get("review_log")
        if isinstance(rlog, list):
            self.review_log = [tuple(x) for x in rlog if isinstance(x, (list, tuple)) and len(x) == 2]
        hist = data.get("history")
        if isinstance(hist, list):
            self._history = [
                tuple(x) for x in hist if isinstance(x, (list, tuple)) and len(x) in (4, 5)
            ]
        nids = data.get("note_ids")
        if isinstance(nids, list):
            seen: set[int] = set()
            for x in nids:
                try:
                    v = int(x)
                    if v not in seen:
                        seen.add(v)
                        self.note_ids.append(v)
                except (TypeError, ValueError):
                    pass
        try:
            sa = data.get("started_at")
            self.started_at = float(sa) if sa is not None else None
        except (TypeError, ValueError):
            self.started_at = None

    def record(self, col, card_id: int) -> None:
        try:
            row = col.db.first(
                "select ease, type, time from revlog where cid = ? order by id desc limit 1",
                card_id,
            )
        except Exception:
            return
        if not row:
            return
        ease, kind, ms = row
        if kind not in ANSWER_TYPES or not 1 <= ease <= 4:
            return
        if self.started_at is None:
            self.started_at = time.time()
        ms_val = max(0, int(ms or 0))
        self.buttons[ease - 1] += 1
        self.ms += ms_val
        is_new = False
        if kind == 0:
            # The first answer on a brand-new card is logged as learning.
            try:
                seen_before = col.db.scalar(
                    "select count() from revlog where cid = ? and type in (0, 1, 2, 3)", card_id
                )
                if seen_before == 1:
                    self.new += 1
                    is_new = True
            except Exception:
                pass
        if kind in REVIEW_TYPES:
            self.review_log.append((ease, ms_val))
            self.reviews += 1
            if ease > 1:
                self.reviews_passed += 1
        nid = None
        try:
            raw_nid = col.db.scalar("select nid from cards where id = ?", card_id)
            if raw_nid is not None:
                nid = int(raw_nid)
                if nid not in self.note_ids:
                    self.note_ids.append(nid)
        except Exception:
            pass
        self._history.append((ease, kind, ms_val, is_new, nid))

    def undo(self) -> None:
        if not self._history:
            return
        entry = self._history.pop()
        ease, kind, ms_val, is_new = entry[:4]
        self.buttons[ease - 1] = max(0, self.buttons[ease - 1] - 1)
        self.ms = max(0, self.ms - ms_val)
        if is_new:
            self.new = max(0, self.new - 1)
        if kind in REVIEW_TYPES:
            if self.review_log:
                self.review_log.pop()
            self.reviews = max(0, self.reviews - 1)
            if ease > 1:
                self.reviews_passed = max(0, self.reviews_passed - 1)
        # Rebuild unique note_ids from remaining history (if entries track nid)
        rebuilt: list[int] = []
        seen: set[int] = set()
        for h in self._history:
            if len(h) >= 5 and h[4] is not None:
                v = int(h[4])
                if v not in seen:
                    seen.add(v)
                    rebuilt.append(v)
        if rebuilt or all(len(h) >= 5 for h in self._history):
            self.note_ids = rebuilt

    def payload(
        self,
        col,
        focus_seconds: float,
        card_mode: bool = False,
        card_target: int = 20,
        *,
        completed: int = 0,
        cycle: int = 4,
        short_break_sec: float = 300.0,
        long_break_sec: float = 900.0,
        current_break_remaining: float = 0.0,
        avg_quiz_sec_today: float = 0.0,
    ) -> dict:
        cards = sum(self.buttons)
        exact_per_card = (self.ms / 1000.0 / cards) if cards else None
        out = {
            "cards": cards,
            "again": self.buttons[0],
            "hard": self.buttons[1],
            "good": self.buttons[2],
            "easy": self.buttons[3],
            "new": self.new,
            "retention": _pct(self.reviews_passed, self.reviews),
            "per_card": round(exact_per_card) if exact_per_card is not None else None,
            "_exact_per_card": exact_per_card,
            "today_cards": None,
            "today_retention": None,
        }
        out.update(today(col))
        out.update(
            finish_line(
                col,
                out,
                focus_seconds,
                card_mode=card_mode,
                card_target=card_target,
                completed=completed,
                cycle=cycle,
                short_break_sec=short_break_sec,
                long_break_sec=long_break_sec,
                current_break_remaining=current_break_remaining,
                avg_quiz_sec_today=avg_quiz_sec_today,
            )
        )
        out.pop("_exact_per_card", None)
        return out


def today(col) -> dict:
    """Totals since Anki's day started (respects your 'next day starts at' setting)."""
    try:
        since = (col.sched.day_cutoff - 86400) * 1000
        cards, reviews, passed, ms = col.db.first(
            "select count(), "
            "sum(case when type in (1, 3) then 1 else 0 end), "
            "sum(case when type in (1, 3) and ease > 1 then 1 else 0 end), "
            "sum(time) "
            "from revlog where id > ? and type in (0, 1, 2, 3)",
            since,
        )
    except Exception:
        return {}
    return {
        "today_cards": cards or 0,
        "today_retention": _pct(passed or 0, reviews or 0),
        "today_per_card": (ms or 0) / 1000 / cards if cards else None,
    }


def deck_avg_per_card(col) -> float | None:
    """Average seconds per answer for the currently selected deck (and subdecks)."""
    try:
        decks = getattr(col, "decks", None)
        sched = getattr(col, "sched", None)
        db = getattr(col, "db", None)
        if not (decks and sched and db and hasattr(decks, "current")):
            return None
        cur = decks.current()
        if not isinstance(cur, dict) or "id" not in cur:
            return None
        did = int(cur["id"])
        if hasattr(decks, "deck_and_child_ids"):
            dids = [int(x) for x in decks.deck_and_child_ids(did)]
        else:
            dids = [did]
        if not dids:
            return None
        placeholders = ",".join("?" for _ in dids)
        since_today = (int(sched.day_cutoff) - 86400) * 1000
        sql = (
            "select count(), sum(min(r.time, 60000)) "
            "from revlog r join cards c on r.cid = c.id "
            f"where c.did in ({placeholders}) and r.id > ? and r.type in (0, 1, 2, 3)"
        )
        row = db.first(sql, *dids, since_today)
        cnt = int((row[0] if row else 0) or 0)
        ms = int((row[1] if row else 0) or 0)
        if cnt >= 5 and ms > 0:
            return (ms / 1000.0) / cnt
        since_14d = since_today - 13 * 86400 * 1000
        row14 = db.first(sql, *dids, since_14d)
        cnt14 = int((row14[0] if row14 else 0) or 0)
        ms14 = int((row14[1] if row14 else 0) or 0)
        if cnt14 > 0 and ms14 > 0:
            return (ms14 / 1000.0) / cnt14
    except Exception:
        return None
    return None


def finish_line(
    col,
    out: dict,
    focus_seconds: float,
    card_mode: bool = False,
    card_target: int = 20,
    *,
    completed: int = 0,
    cycle: int = 4,
    short_break_sec: float = 300.0,
    long_break_sec: float = 900.0,
    current_break_remaining: float = 0.0,
    avg_quiz_sec_today: float = 0.0,
    now: datetime | None = None,
) -> dict:
    """Cards still due in the deck you're studying, sessions remaining, and estimated finish clock time."""
    try:
        left = sum(col.sched.counts())
    except Exception:
        return {}
    sessions = None
    deck_pace = deck_avg_per_card(col)
    fallback_pace = out.get("_exact_per_card") or out.get("per_card") or out.get("today_per_card")
    pace = deck_pace if (deck_pace and deck_pace > 0) else fallback_pace

    if left:
        if card_mode and card_target > 0:
            sessions = max(1, math.ceil(left / card_target))
        elif pace and focus_seconds > 0:
            sessions = max(1, math.ceil(left * pace / focus_seconds))

    res: dict = {"left": left, "sessions_left": sessions}
    if left > 0 and pace and pace > 0:
        n_sessions = max(1, int(sessions or 1))
        cyc = max(1, int(cycle or 4))
        comp = max(0, int(completed or 0))
        focus_rem = float(left) * float(pace)
        breaks_rem = max(0.0, float(current_break_remaining or 0.0))
        avg_q = max(0.0, float(avg_quiz_sec_today or 0.0))
        for k in range(1, n_sessions):
            is_long = ((comp + k) % cyc) == 0
            breaks_rem += (float(long_break_sec) if is_long else float(short_break_sec)) + avg_q
        eta_sec = focus_rem + breaks_rem
        ref_now = now or datetime.now()
        eta_dt = ref_now + timedelta(seconds=eta_sec)
        res["eta_time"] = eta_dt.strftime("%H:%M")
        res["eta_minutes"] = max(1, int(round(eta_sec / 60.0)))
        res["deck_per_card"] = round(float(pace), 1)
    return res
