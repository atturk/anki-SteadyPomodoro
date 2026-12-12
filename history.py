"""
Persistent multi-day focus session & break history synced with Anki's rollover hour.

Each completed session and break stores its exact Unix timestamps (`started_ts`,
`ended_ts`) so that if the user changes Anki's "Next day starts at X hours past
midnight" setting, records dynamically re-bucket into the right study day without
duplication or data loss.
"""

from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime, timedelta


def get_rollover_hour(col=None) -> int:
    """Returns Anki's configured study-day rollover hour (0-23), defaulting to 4."""
    if col is not None:
        try:
            sched = getattr(col, "sched", None)
            if sched is not None and getattr(sched, "day_cutoff", None) is not None:
                return datetime.fromtimestamp(int(sched.day_cutoff)).hour
        except Exception:
            pass
        try:
            if hasattr(col, "get_config"):
                val = col.get_config("rollover")
                if val is not None:
                    return max(0, min(23, int(val)))
        except Exception:
            pass
    return 4


def study_day_for_ts(ts: float, rollover_hour: int = 4) -> str:
    """Maps a Unix timestamp to its Anki YYYY-MM-DD study day for `rollover_hour`."""
    dt = datetime.fromtimestamp(float(ts)) - timedelta(hours=int(rollover_hour))
    return dt.strftime("%Y-%m-%d")


def today_study_day(col=None) -> str:
    """Returns the current Anki YYYY-MM-DD study day."""
    if col is not None:
        try:
            sched = getattr(col, "sched", None)
            if sched is not None and getattr(sched, "day_cutoff", None) is not None:
                cutoff = int(sched.day_cutoff)
                return datetime.fromtimestamp(cutoff - 86400).strftime("%Y-%m-%d")
        except Exception:
            pass
    return study_day_for_ts(time.time(), get_rollover_hour(col))


def format_day_label(day_key: str, today_key: str) -> str:
    """Formats a YYYY-MM-DD study day key in English: 'Today', 'Yesterday', or '10 Dec'."""
    if not day_key or day_key == today_key:
        return "Today"
    try:
        today_dt = datetime.strptime(today_key, "%Y-%m-%d").date()
        target_dt = datetime.strptime(day_key, "%Y-%m-%d").date()
        if target_dt == today_dt - timedelta(days=1):
            return "Yesterday"
        return f"{target_dt.day} {target_dt.strftime('%b')}"
    except ValueError:
        return day_key


def reconstruct_ts(day_key: str, hhmm: str, rollover_hour: int = 4) -> float:
    """
    Reconstructs an approximate local Unix timestamp from a legacy YYYY-MM-DD study day
    and 'HH:MM' clock string so dynamic rollover bucketing maps it back to `day_key`.
    """
    try:
        base = datetime.strptime(day_key, "%Y-%m-%d")
    except ValueError:
        return time.time()
    hour = int(rollover_hour)
    minute = 0
    if isinstance(hhmm, str) and ":" in hhmm:
        parts = hhmm.strip().split(":", 1)
        try:
            hour = max(0, min(23, int(parts[0])))
            minute = max(0, min(59, int(parts[1][:2])))
        except ValueError:
            pass
    dt = base.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if hour < int(rollover_hour):
        dt += timedelta(days=1)
    return dt.timestamp()


class HistoryStore:
    """Persistent atomic JSON registry of completed focus sessions, breaks, and AI calls."""

    def __init__(self, path: str) -> None:
        self.path = path
        self._lock = threading.RLock()
        self.sessions: list[dict] = []
        self.breaks: list[dict] = []
        self.api_calls: list[dict] = []
        self._seq = 0
        self.load()

    def _next_id(self, prefix: str, ts: float) -> str:
        self._seq += 1
        return f"{prefix}_{int(ts * 1000)}_{self._seq}"

    def load(self) -> None:
        with self._lock:
            try:
                with open(self.path, encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    raw_s = data.get("sessions")
                    raw_b = data.get("breaks")
                    raw_c = data.get("api_calls")
                    self.sessions = [dict(x) for x in (raw_s or []) if isinstance(x, dict)]
                    self.breaks = [dict(x) for x in (raw_b or []) if isinstance(x, dict)]
                    self.api_calls = [
                        self._normalize_call(dict(x))
                        for x in (raw_c or [])
                        if isinstance(x, dict)
                    ]
                else:
                    self.sessions = []
                    self.breaks = []
                    self.api_calls = []
            except (OSError, ValueError):
                self.sessions = []
                self.breaks = []
                self.api_calls = []
            self.sessions.sort(key=lambda x: float(x.get("ended_ts") or 0.0))
            self.breaks.sort(key=lambda x: float(x.get("ended_ts") or 0.0))
            self.api_calls.sort(key=lambda x: float(x.get("ts") or 0.0))

    def save(self) -> None:
        with self._lock:
            try:
                os.makedirs(os.path.dirname(self.path), exist_ok=True)
                tmp = f"{self.path}.tmp"
                payload = {
                    "version": 1,
                    "sessions": self.sessions,
                    "breaks": self.breaks,
                    "api_calls": self.api_calls,
                }
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(payload, f, ensure_ascii=False)
                os.replace(tmp, self.path)
            except OSError:
                pass

    def _normalize_session(self, entry: dict, fallback_day: str = "", rollover_hour: int = 4) -> dict:
        rec = dict(entry)
        dur = max(0, int(rec.get("duration_sec") or 0))
        ended_ts = rec.get("ended_ts")
        if ended_ts is None:
            if fallback_day:
                ended_ts = reconstruct_ts(fallback_day, str(rec.get("ended_at") or ""), rollover_hour)
            else:
                ended_ts = time.time()
        ended_ts = float(ended_ts)
        started_ts = rec.get("started_ts")
        if started_ts is None:
            started_ts = max(0.0, ended_ts - dur)
        else:
            started_ts = float(started_ts)
        rec["started_ts"] = started_ts
        rec["ended_ts"] = ended_ts
        if not rec.get("ended_at"):
            rec["ended_at"] = datetime.fromtimestamp(ended_ts).strftime("%H:%M")
        if not rec.get("id"):
            rec["id"] = self._next_id("s", ended_ts)
        rec["note_ids"] = [int(n) for n in (rec.get("note_ids") or [])]
        return rec

    def _normalize_break(self, entry: dict, fallback_day: str = "", rollover_hour: int = 4) -> dict:
        rec = dict(entry)
        actual = max(0, int(rec.get("actual_sec") or 0))
        ended_ts = rec.get("ended_ts")
        if ended_ts is None:
            if fallback_day:
                ended_ts = reconstruct_ts(fallback_day, str(rec.get("ended_at") or ""), rollover_hour)
            else:
                ended_ts = time.time()
        ended_ts = float(ended_ts)
        started_ts = rec.get("started_ts")
        if started_ts is None:
            started_ts = max(0.0, ended_ts - actual)
        else:
            started_ts = float(started_ts)
        rec["started_ts"] = started_ts
        rec["ended_ts"] = ended_ts
        if not rec.get("ended_at"):
            rec["ended_at"] = datetime.fromtimestamp(ended_ts).strftime("%H:%M")
        if not rec.get("id"):
            rec["id"] = self._next_id("b", ended_ts)
        return rec

    @staticmethod
    def _session_sig(s: dict) -> tuple:
        return (
            round(float(s.get("ended_ts") or 0.0), 1),
            str(s.get("ended_at") or ""),
            int(s.get("cards") or 0),
            tuple(int(n) for n in (s.get("note_ids") or [])),
        )

    @staticmethod
    def _break_sig(b: dict) -> tuple:
        return (
            round(float(b.get("ended_ts") or 0.0), 1),
            str(b.get("ended_at") or ""),
            int(b.get("actual_sec") or 0),
            int(b.get("target_sec") or 0),
        )

    @staticmethod
    def _opt_int(val) -> int | None:
        if val is None or val == "":
            return None
        try:
            return max(0, int(val))
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _opt_float(val) -> float | None:
        if val is None or val == "":
            return None
        try:
            v = float(val)
            return v if v >= 0.0 else None
        except (TypeError, ValueError):
            return None

    def _normalize_call(self, entry: dict) -> dict:
        rec = dict(entry)
        ts = rec.get("ts")
        ts_val = float(ts) if ts is not None else time.time()
        rec["ts"] = ts_val
        if not rec.get("time_str"):
            rec["time_str"] = datetime.fromtimestamp(ts_val).strftime("%H:%M")
        if not rec.get("id"):
            rec["id"] = self._next_id("c", ts_val)
        ctype = str(rec.get("call_type") or "generate").strip().lower()
        if ctype not in ("generate", "regenerate", "critique", "repair", "test"):
            ctype = "generate"
        rec["call_type"] = ctype
        rec["provider"] = str(rec.get("provider") or "").strip()
        rec["model"] = str(rec.get("model") or "").strip()
        rec["prompt_tokens"] = self._opt_int(rec.get("prompt_tokens"))
        rec["completion_tokens"] = self._opt_int(rec.get("completion_tokens"))
        tot = self._opt_int(rec.get("total_tokens"))
        if tot is None and (rec["prompt_tokens"] is not None or rec["completion_tokens"] is not None):
            tot = int(rec["prompt_tokens"] or 0) + int(rec["completion_tokens"] or 0)
        rec["total_tokens"] = tot
        rec["cached_tokens"] = self._opt_int(rec.get("cached_tokens"))
        rec["reasoning_tokens"] = self._opt_int(rec.get("reasoning_tokens"))
        rec["cost_usd"] = self._opt_float(rec.get("cost_usd"))
        rec["cost_source"] = str(rec.get("cost_source") or "unavailable").strip()
        rec["generation_id"] = str(rec.get("generation_id") or "").strip()
        try:
            rec["elapsed_ms"] = max(0, int(rec.get("elapsed_ms") or 0))
        except (TypeError, ValueError):
            rec["elapsed_ms"] = 0
        st = str(rec.get("status") or "ok").strip().lower()
        rec["status"] = "error" if st == "error" else "ok"
        rec["error"] = str(rec.get("error") or "")[:300]
        return rec

    def add_session(self, entry: dict, *, save: bool = True) -> dict:
        with self._lock:
            rec = self._normalize_session(entry)
            rec_id = str(rec["id"])
            rec_sig = self._session_sig(rec)
            for existing in self.sessions:
                if str(existing.get("id") or "") == rec_id or self._session_sig(existing) == rec_sig:
                    return dict(existing)
            self.sessions.append(rec)
            self.sessions.sort(key=lambda x: float(x.get("ended_ts") or 0.0))
            if save:
                self.save()
            return dict(rec)

    def pop_last_session(self) -> dict | None:
        with self._lock:
            if not self.sessions:
                return None
            removed = self.sessions.pop()
            self.save()
            return dict(removed)

    def add_break(self, entry: dict, *, save: bool = True) -> dict:
        with self._lock:
            rec = self._normalize_break(entry)
            rec_id = str(rec["id"])
            rec_sig = self._break_sig(rec)
            for existing in self.breaks:
                if str(existing.get("id") or "") == rec_id or self._break_sig(existing) == rec_sig:
                    return dict(existing)
            self.breaks.append(rec)
            self.breaks.sort(key=lambda x: float(x.get("ended_ts") or 0.0))
            if save:
                self.save()
            return dict(rec)

    def add_api_call(self, entry: dict, *, save: bool = True) -> dict:
        with self._lock:
            rec = self._normalize_call(entry)
            rec_id = str(rec["id"])
            for existing in self.api_calls:
                if str(existing.get("id") or "") == rec_id:
                    return dict(existing)
            self.api_calls.append(rec)
            self.api_calls.sort(key=lambda x: float(x.get("ts") or 0.0))
            if save:
                self.save()
            return dict(rec)

    def update_api_call(self, call_id: str, updates: dict, *, save: bool = True) -> bool:
        if not call_id or not isinstance(updates, dict):
            return False
        with self._lock:
            for idx, existing in enumerate(self.api_calls):
                if str(existing.get("id") or "") == str(call_id):
                    merged = dict(existing)
                    for k, v in updates.items():
                        if v is not None or k in ("error",):
                            merged[k] = v
                    self.api_calls[idx] = self._normalize_call(merged)
                    if save:
                        self.save()
                    return True
            return False

    def migrate_legacy_day(
        self,
        day_key: str,
        sessions: list[dict],
        breaks: list[dict],
        rollover_hour: int = 4,
    ) -> bool:
        """Migrates unarchived today_log / today_breaks from session_state.json without duplicates."""
        if not day_key or (not sessions and not breaks):
            return False
        with self._lock:
            changed = False
            existing_s_sigs = {self._session_sig(x) for x in self.sessions}
            existing_s_legacy = {
                (study_day_for_ts(float(x.get("ended_ts") or 0.0), rollover_hour), str(x.get("ended_at") or ""), int(x.get("cards") or 0), tuple(int(n) for n in (x.get("note_ids") or [])))
                for x in self.sessions
            }
            for s in sessions or []:
                rec = self._normalize_session(s, fallback_day=day_key, rollover_hour=rollover_hour)
                legacy_k = (day_key, str(rec.get("ended_at") or ""), int(rec.get("cards") or 0), tuple(rec.get("note_ids") or []))
                if self._session_sig(rec) in existing_s_sigs or legacy_k in existing_s_legacy:
                    continue
                self.sessions.append(rec)
                existing_s_sigs.add(self._session_sig(rec))
                existing_s_legacy.add(legacy_k)
                changed = True

            existing_b_sigs = {self._break_sig(x) for x in self.breaks}
            existing_b_legacy = {
                (study_day_for_ts(float(x.get("ended_ts") or 0.0), rollover_hour), str(x.get("ended_at") or ""), int(x.get("actual_sec") or 0))
                for x in self.breaks
            }
            for b in breaks or []:
                rec = self._normalize_break(b, fallback_day=day_key, rollover_hour=rollover_hour)
                legacy_k = (day_key, str(rec.get("ended_at") or ""), int(rec.get("actual_sec") or 0))
                if self._break_sig(rec) in existing_b_sigs or legacy_k in existing_b_legacy:
                    continue
                self.breaks.append(rec)
                existing_b_sigs.add(self._break_sig(rec))
                existing_b_legacy.add(legacy_k)
                changed = True

            if changed:
                self.sessions.sort(key=lambda x: float(x.get("ended_ts") or 0.0))
                self.breaks.sort(key=lambda x: float(x.get("ended_ts") or 0.0))
                self.save()
            return changed

    def sessions_by_day(self, rollover_hour: int = 4) -> dict[str, list[dict]]:
        """Buckets all sessions dynamically by `rollover_hour`, assigning 1-based `num` per day."""
        with self._lock:
            grouped: dict[str, list[dict]] = {}
            for s in self.sessions:
                day = study_day_for_ts(float(s.get("ended_ts") or 0.0), rollover_hour)
                grouped.setdefault(day, []).append(dict(s))
            for day, entries in grouped.items():
                entries.sort(key=lambda x: float(x.get("ended_ts") or 0.0))
                for idx, entry in enumerate(entries, start=1):
                    entry["num"] = idx
            return dict(sorted(grouped.items()))

    def breaks_by_day(self, rollover_hour: int = 4) -> dict[str, list[dict]]:
        """Buckets all breaks dynamically by `rollover_hour`, keeping sequential order."""
        with self._lock:
            grouped: dict[str, list[dict]] = {}
            for b in self.breaks:
                day = study_day_for_ts(float(b.get("ended_ts") or 0.0), rollover_hour)
                grouped.setdefault(day, []).append(dict(b))
            for day, entries in grouped.items():
                entries.sort(key=lambda x: float(x.get("ended_ts") or 0.0))
                for idx, entry in enumerate(entries, start=1):
                    if entry.get("num") is None:
                        entry["num"] = idx
            return dict(sorted(grouped.items()))

    def api_calls_by_day(self, rollover_hour: int = 4) -> dict[str, list[dict]]:
        """Buckets all LLM API calls dynamically by `rollover_hour`."""
        with self._lock:
            grouped: dict[str, list[dict]] = {}
            for c in self.api_calls:
                day = study_day_for_ts(float(c.get("ts") or 0.0), rollover_hour)
                grouped.setdefault(day, []).append(dict(c))
            for day, entries in grouped.items():
                entries.sort(key=lambda x: float(x.get("ts") or 0.0))
            return dict(sorted(grouped.items()))

    def available_days(self, rollover_hour: int = 4) -> list[str]:
        """Returns sorted YYYY-MM-DD study days that have at least 1 logged session."""
        return sorted(self.sessions_by_day(rollover_hour).keys())
