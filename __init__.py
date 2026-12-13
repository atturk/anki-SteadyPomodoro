"""
Steady Pomodoro — a quiet Pomodoro timer that lives in the corner of Anki's reviewer.

The timer runs in Python (so it keeps going when you leave the reviewer);
the reviewer page only draws it.
"""

from __future__ import annotations

import concurrent.futures
import json
import math
import os
import sys
import threading
import time
import urllib.parse
import weakref
from datetime import datetime, timedelta

from anki.hooks import wrap
from aqt import gui_hooks, mw
from aqt.qt import (
    QAbstractItemView,
    QAction,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QColor,
    QColorDialog,
    QComboBox,
    QDate,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFont,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QKeySequence,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QLocale,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSize,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QStackedWidget,
    Qt,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextCharFormat,
    QTime,
    QTimer,
    QVBoxLayout,
    QWidget,
)
from aqt.reviewer import Reviewer
from aqt.utils import showInfo, tooltip

try:
    from aqt.webview import AnkiWebView
except ImportError:
    AnkiWebView = None  # type: ignore[assignment]

try:
    from aqt.overview import Overview
except ImportError:
    Overview = ()  # type: ignore[assignment]
try:
    from aqt.deckbrowser import DeckBrowser
except ImportError:
    DeckBrowser = ()  # type: ignore[assignment]

from . import coach
from . import history
from . import messages
from . import prayer_times as pt
from . import quiz
from . import stats
from . import telegram_bot as tg

try:
    from aqt.theme import theme_manager
except ImportError:  # very old Anki
    theme_manager = None

ADDON = __name__
HERE = os.path.dirname(__file__)


def _load_addon_version() -> str:
    try:
        with open(os.path.join(HERE, "manifest.json"), encoding="utf-8") as f:
            data = json.load(f)
        ver = str(data.get("human_version") or "").strip()
        if ver:
            return ver
    except Exception:
        pass
    return "0.3.1"


ADDON_VERSION = _load_addon_version()


def _run_on_main(fn) -> None:
    """Schedules a callable onto Anki's Qt main thread from a background worker."""
    taskman = getattr(mw, "taskman", None)
    if taskman is not None and hasattr(taskman, "run_on_main"):
        taskman.run_on_main(fn)
    else:
        QTimer.singleShot(0, fn)

DEFAULTS = {
    "card_mode": False,
    "card_target": 20,
    "menubar_counter": False,
    "focus_minutes": 25,
    "short_break_minutes": 5,
    "long_break_minutes": 15,
    "sessions_before_long_break": 4,
    "auto_start_on_review": True,
    "auto_start_breaks": True,
    "auto_start_focus": False,
    "pause_when_leaving_review": False,
    "allow_pause": True,
    "pause_penalty": False,
    "pause_penalty_minutes": 2,
    "position": "bottom-right",
    "thread_position": "bottom",
    "custom_position": None,
    "draggable": True,
    "size": 100,
    "idle_opacity": 35,
    "focus_color": "",
    "break_color": "",
    "overtime_color": "#c4705a",
    "answer_feedback": True,
    "answer_feedback_target": "both",
    "glow_size": 100,
    "again_color": "#c4705a",
    "hard_color": "#c9a24d",
    "good_color": "#6f9a6f",
    "easy_color": "#5b7fa6",
    "show_time": True,
    "show_thread": True,
    "break_screen": True,
    "break_screen_shortcut": "",
    "break_zoom": 1.0,
    "break_zoom_in_shortcut": "",
    "break_zoom_out_shortcut": "",
    "break_zoom_reset_shortcut": "",
    "break_tolerance_seconds": 5,
    "break_on_time_tolerance_seconds": 10,
    "auto_sync_on_break": False,
    "triple_space_skip": True,
    "break_end_action": "return",
    "chime": True,
    "shortcut": "Ctrl+Alt+P",
    # Prayer-time breaks are opt-in and stay off unless switched on in Settings.
    "prayer_breaks": False,
    "prayer_city": "",
    "prayer_latitude": None,
    "prayer_longitude": None,
    "prayer_method": "mwl",
    "prayer_asr": "standard",
    "prayer_high_latitude": "middle",
    "prayer_list": ["fajr", "dhuhr", "asr", "maghrib", "isha"],
    "prayer_break_minutes": 15,
    "prayer_delay_minutes": 0,
    "prayer_heads_up_minutes": 5,
    "prayer_allow_end_early": True,
    "prayer_adjust": {"fajr": 0, "dhuhr": 0, "asr": 0, "maghrib": 0, "isha": 0},
    # Break screen: personal messages and a game that carries on from break to break.
    "your_name": "",
    "message_mode": "mix",
    "message_types": ["inspiration", "islamic", "roast", "facts"],
    "custom_messages": [],
    "break_games": True,
    "break_stats": True,
    "focus_coach": True,
    # Background sound, generated on the computer so it works offline.
    "sound": "off",
    "sound_volume": 40,
    "sound_during": "breaks",
    # Telegram break-end notifications (opt-in, off by default).
    "telegram_enabled": False,
    "telegram_bots": [],
    "telegram_bot_token": "",
    "telegram_chat_id": "",
    "telegram_message": "Break is over, {name}! Time for your next focus session ({target}). {cards_left} cards left today.",
    "telegram_heads_up_seconds": 0,
    "telegram_heads_up_message": "Heads up: your break ends in {seconds_left}s!",
    "telegram_nag_minutes": 0,
    "telegram_nag_message": "Still away? Your break ended {nag_minutes} min ago — come back to Anki!",
    # Qbank-style break Quiz mode (opt-in, off by default).
    "quiz_enabled": False,
    "quiz_badge_ready": True,
    "quiz_badge_generate": True,
    "quiz_language": "it",
    "quiz_prompt": "",
    "quiz_filter_scope": "all",
    "quiz_filter_query": "",
    "quiz_profiles": None,
    "quiz_critique_enabled": False,
    "quiz_llm_preset": "openrouter",
    "quiz_llm_base_url": "https://openrouter.ai/api/v1",
    "quiz_llm_api_key": "",
    "quiz_llm_model": "google/gemini-2.5-flash",
    "quiz_llm_structured_output": False,
}

SOUNDS = [
    ("Off", "off"),
    ("Rain", "rain"),
    ("Rain & thunder", "storm"),
    ("Ocean waves", "waves"),
    ("Wind", "wind"),
    ("Fireplace", "fire"),
    ("White noise", "white"),
    ("Pink noise", "pink"),
    ("Brown noise", "brown"),
]

# Settings that change the calculated times (used as a cache key).
PRAYER_CALC_KEYS = [
    "prayer_latitude",
    "prayer_longitude",
    "prayer_method",
    "prayer_asr",
    "prayer_high_latitude",
    "prayer_adjust",
]

POSITIONS = [
    ("Bottom right", "bottom-right"),
    ("Bottom left", "bottom-left"),
    ("Top right", "top-right"),
    ("Top left", "top-left"),
    ("Where I dragged it", "custom"),
]

THREAD_POSITIONS = [
    ("Bottom", "bottom"),
    ("Top", "top"),
]

BREAK_END_ACTIONS = [
    ("Return to review screen immediately", "return"),
    ("Blinking 0:00", "blink"),
    ("Overtime Stopwatch", "stopwatch"),
]

# Muted picks offered as "custom colours" in the colour picker.
PALETTE = [
    "#6d7c91",  # slate
    "#7d9a84",  # sage
    "#5b7fa6",  # dusk blue
    "#5e9a9a",  # teal
    "#8a6f94",  # plum
    "#b07a7a",  # clay rose
    "#b39a6b",  # sand
    "#55595e",  # graphite
]

FOCUS, SHORT, LONG = "focus", "short", "long"
PHASE_NAMES = {FOCUS: "Focus", SHORT: "Short break", LONG: "Long break"}


def conf() -> dict:
    c = dict(DEFAULTS)
    c.update(mw.addonManager.getConfig(ADDON) or {})
    return c


def _read(name: str) -> str:
    with open(os.path.join(HERE, "web", name), encoding="utf-8") as f:
        return f.read()


CSS = _read("pomo.css")
HTML = _read("pomo.html")
JS = _read("pomo.js")
GAMES_JS = _read("games.js")
SOUNDS_JS = _read("sounds.js")
WORDS = _read("words.txt").strip()  # Daily word dictionary, 5-letter words run together

# Game progress lives in user_files so it survives add-on updates.
GAME_FILE = os.path.join(HERE, "user_files", "games.json")
COACH_FILE = os.path.join(HERE, "user_files", "focus_history.json")
STATE_FILE = os.path.join(HERE, "user_files", "session_state.json")
HISTORY_FILE = os.path.join(HERE, "user_files", "history.json")
QUIZ_BANK_FILE = os.path.join(HERE, "user_files", "quiz_bank.json")


def _rollover_hour() -> int:
    col = getattr(mw, "col", None) if mw is not None else None
    return history.get_rollover_hour(col)


def _study_day_key() -> str:
    """Returns a stable YYYY-MM-DD key for Anki's current study day."""
    col = getattr(mw, "col", None) if mw is not None else None
    return history.today_study_day(col)


def _load_games() -> dict:
    try:
        with open(GAME_FILE, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


game_save = _load_games()


def save_games(raw: str) -> None:
    global game_save
    try:
        data = json.loads(raw)
    except ValueError:
        return
    if not isinstance(data, dict):
        return
    game_save = data
    try:
        os.makedirs(os.path.dirname(GAME_FILE), exist_ok=True)
        tmp = GAME_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(tmp, GAME_FILE)
    except OSError:
        pass


def clock(t) -> str:
    """A time in the computer's own 12/24-hour style."""
    try:
        return QLocale().toString(QTime(t.hour, t.minute), QLocale.FormatType.ShortFormat)
    except Exception:
        return t.strftime("%H:%M")


def _praying() -> bool:
    g = globals().get("guard")
    return bool(g is not None and g.active)


def night_mode() -> bool:
    if theme_manager is None:
        return False
    return bool(getattr(theme_manager, "night_mode", False))


def _normalize_bot(raw: dict | None, idx: int = 1) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    try:
        offset = int(raw.get("send_offset_seconds") or 0)
    except (TypeError, ValueError):
        offset = 0
    try:
        heads_up = int(raw.get("heads_up_seconds") or 0)
    except (TypeError, ValueError):
        heads_up = 0
    try:
        nag = int(raw.get("nag_minutes") or 0)
    except (TypeError, ValueError):
        nag = 0
    return {
        "name": str(raw.get("name") or f"Bot {idx}").strip() or f"Bot {idx}",
        "enabled": bool(raw.get("enabled", True)),
        "bot_token": str(raw.get("bot_token") or "").strip(),
        "chat_id": str(raw.get("chat_id") or "").strip(),
        "send_offset_seconds": max(-300, min(3600, offset)),
        "message": str(raw.get("message") or DEFAULTS["telegram_message"]).strip()
        or DEFAULTS["telegram_message"],
        "heads_up_seconds": max(0, min(300, heads_up)),
        "heads_up_message": str(
            raw.get("heads_up_message") or DEFAULTS["telegram_heads_up_message"]
        ).strip()
        or DEFAULTS["telegram_heads_up_message"],
        "nag_minutes": max(0, min(60, nag)),
        "nag_message": str(raw.get("nag_message") or DEFAULTS["telegram_nag_message"]).strip()
        or DEFAULTS["telegram_nag_message"],
    }


def _get_telegram_bots(c: dict) -> list[dict]:
    bots = c.get("telegram_bots")
    if isinstance(bots, list) and len(bots) > 0:
        return [_normalize_bot(b, i + 1) for i, b in enumerate(bots)]
    legacy_token = str(c.get("telegram_bot_token") or "").strip()
    legacy_chat = str(c.get("telegram_chat_id") or "").strip()
    if legacy_token or legacy_chat:
        return [
            _normalize_bot(
                {
                    "name": "Bot 1",
                    "enabled": True,
                    "bot_token": legacy_token,
                    "chat_id": legacy_chat,
                    "send_offset_seconds": 0,
                    "message": c.get("telegram_message"),
                    "heads_up_seconds": c.get("telegram_heads_up_seconds"),
                    "heads_up_message": c.get("telegram_heads_up_message"),
                    "nag_minutes": c.get("telegram_nag_minutes"),
                    "nag_message": c.get("telegram_nag_message"),
                },
                1,
            )
        ]
    return []


def _sync_ankiweb_only() -> None:
    """Syncs collection and media with AnkiWeb without triggering AnkiHub's wrapper on _sync_collection_and_media."""
    try:
        import inspect
        import aqt.sync

        if mw is None or not getattr(mw, "col", None):
            return
        if hasattr(mw, "_can_sync_unattended") and not mw._can_sync_unattended():
            return
        if getattr(mw, "media_syncer", None) and mw.media_syncer.is_syncing():
            return
        if getattr(mw, "pm", None) is None or mw.pm.sync_auth() is None:
            return

        remote_cls = getattr(aqt.sync, "RemoteCollectionChanges", None)
        remote_changes = remote_cls() if callable(remote_cls) else None

        def note_remote_collection_changes(changes) -> None:
            nonlocal remote_changes
            remote_changes = changes

        def finish_sync() -> None:
            try:
                if hasattr(mw, "_refresh_after_sync"):
                    mw._refresh_after_sync()
                pomo.push()
            except Exception:
                pass

        def on_collection_sync_finished() -> None:
            try:
                if getattr(mw, "col", None):
                    mw.col.models._clear_cache()
                gui_hooks.sync_did_finish()
                if hasattr(mw, "reset"):
                    mw.reset()
                if remote_changes is not None and getattr(remote_changes, "collection_changed", False):
                    try:
                        from aqt import rwkv_scheduler

                        if hasattr(rwkv_scheduler, "refresh_rwkv_state_after_sync"):
                            rwkv_scheduler.refresh_rwkv_state_after_sync(mw, finish_sync)
                            return
                    except Exception:
                        pass
                finish_sync()
            except Exception:
                pass

        gui_hooks.sync_will_start()
        sig = inspect.signature(aqt.sync.sync_collection)
        if "on_remote_collection_changes" in sig.parameters and remote_cls is not None:
            aqt.sync.sync_collection(
                mw,
                on_done=on_collection_sync_finished,
                on_remote_collection_changes=note_remote_collection_changes,
            )
        else:
            aqt.sync.sync_collection(mw, on_done=on_collection_sync_finished)
    except Exception:
        pass


_was_break_covered: bool = False


def _sync_reviewer_lock(preview: dict | None = None) -> None:
    """Locks reviewer controls and shortcuts while the break screen cover is active."""
    global _was_break_covered
    if mw is None:
        return
    in_review = getattr(mw, "state", None) == "review"
    p = globals().get("pomo")
    covered = bool(in_review and p is not None and p.is_break_covered(preview))
    was_covered = _was_break_covered
    _was_break_covered = covered
    allow_undo = (not covered) or bool(p is not None and p.is_tolerance_active())

    bottom = getattr(mw, "bottomWeb", None)
    if bottom is not None:
        try:
            # Never call QWebEngineView.setEnabled(False) on macOS: re-enabling it can leave
            # Chromium input/clicks unresponsive until focus leaves and re-enters the view.
            if not bottom.isEnabled():
                bottom.setEnabled(True)
            if covered:
                bottom.eval(
                    "if(document.body){document.body.style.pointerEvents='none';document.body.style.opacity='0.45';}"
                )
            else:
                bottom.eval(
                    "if(document.body){document.body.style.pointerEvents='';document.body.style.opacity='';}"
                )
        except Exception:
            pass

    modal_typing = bool(covered and p is not None and getattr(p, "quiz_regen_modal_open", False))
    for scut in getattr(mw, "stateShortcuts", None) or []:
        try:
            want_enabled = not modal_typing
            if scut.isEnabled() != want_enabled:
                scut.setEnabled(want_enabled)
        except Exception:
            pass

    form = getattr(mw, "form", None)
    act_undo = getattr(form, "actionUndo", None) if form is not None else None
    if act_undo is not None:
        try:
            if covered and not allow_undo:
                act_undo.setEnabled(False)
            elif hasattr(mw, "update_undo_actions"):
                mw.update_undo_actions()
            elif getattr(mw, "col", None):
                act_undo.setEnabled(bool(mw.col.undo_status().undo))
        except Exception:
            pass

    if in_review and not covered:
        rev = getattr(mw, "reviewer", None)
        if rev is not None:
            if not getattr(rev, "_states_mutated", True):
                rev._states_mutated = True
            if was_covered:
                if getattr(rev, "card", None) is None:
                    QTimer.singleShot(
                        0,
                        lambda: (
                            mw.moveToState("overview")
                            if getattr(mw, "state", None) == "review"
                            and getattr(getattr(mw, "reviewer", None), "card", None) is None
                            else None
                        ),
                    )
                else:
                    card = getattr(rev, "card", None)
                    if card is not None and hasattr(card, "start_timer"):
                        try:
                            # Reset Anki's per-card answer timer so break duration doesn't inflate revlog.time.
                            card.start_timer()
                        except Exception:
                            pass
                    try:
                        if getattr(rev, "state", "") == "answer" and hasattr(rev, "_showEaseButtons"):
                            rev._showEaseButtons()
                        elif hasattr(rev, "_showAnswerButton"):
                            rev._showAnswerButton()
                    except Exception:
                        pass
                    web = getattr(rev, "web", None)
                    if web is not None:
                        try:
                            web.setFocus()
                        except Exception:
                            pass


# --------------------------------------------------------------------------- timer


class Pomodoro:
    def __init__(self) -> None:
        self.mode = FOCUS
        self.running = False
        self.user_paused = False
        self.completed = 0
        self.cards_done = 0
        self.total = self.length(FOCUS)
        self.remaining = self.total
        self.ends_at = 0.0
        self.picker = messages.Picker()
        self.message: dict | None = None
        self.session = stats.SessionStats()
        self.coach = coach.Coach(COACH_FILE)
        self.history: list = []  # messages shown this break, for the ‹ › arrows
        self.hindex = 0

        # Break tolerance window (Undo-only window before break timer starts)
        self.tolerance_active = False
        self.tolerance_ends_at = 0.0
        self._tolerance_auto_start = True
        self._pre_break_snapshot: dict | None = None
        self._undo_in_flight = False
        self._pending_natural_break = False
        self._break_space_taps: list[float] = []

        # Post-break overtime / blinking 0:00 state
        self.break_expired = False
        self.expired_action = "return"
        self.expired_at = 0.0

        # Multi-bot Telegram state
        self._tg_sent_this_break: set = set()
        self._tg_post_timers: list[QTimer] = []

        # Daily persistent state & multi-day history log
        self.history_store = history.HistoryStore(HISTORY_FILE)
        self.today_log: list[dict] = []
        self.today_breaks: list[dict] = []
        self.viewed_day: str = ""
        self._loaded_day: str = ""
        self._focus_started_at: float = time.time()

        # Break screen visibility & background break/quiz/pause timing
        self.break_screen_hidden: bool = False
        self.break_started_wall: float = 0.0
        self.break_target_sec: int = 0
        self.break_paused_sec: float = 0.0
        self._break_pause_started_at: float = 0.0
        self.break_manually_paused: bool = False
        self.break_quiz_sec: float = 0.0
        self._break_quiz_started_at: float = 0.0
        self._quiz_timer_visible: bool = False

        # Break Qbank quiz state & persistent registry
        self.quiz_bank = quiz.QuizBank(QUIZ_BANK_FILE)
        self.quiz_open = False
        self.quiz_loading = False
        self.quiz_loading_more = False
        self.quiz_error = ""
        self.quiz_items: list[dict] = []
        self.quiz_index = 0
        self.quiz_answers: dict[str, int] = {}
        self.quiz_completed = False
        self.quiz_gen_id = 0
        self.quiz_regenerating_id = ""
        self.quiz_regen_modal_open = False
        self._quiz_paused_timer = False
        self._quiz_last_session_nums: list[int] | None = None
        self._quiz_last_day_key: str = ""
        self._need_bootstrap: bool = True
        self._profile_partition_cache: tuple | None = None
        self._break_stats_cache: tuple | None = None

        self.ticker = QTimer(mw)
        self.ticker.setInterval(500)
        self.ticker.timeout.connect(self._tick)

        self.tolerance_timer = QTimer(mw)
        self.tolerance_timer.setInterval(200)
        self.tolerance_timer.timeout.connect(self._tick_tolerance)

        self.load_state()

    def load_state(self) -> None:
        day = _study_day_key()
        rollover = _rollover_hour()
        self.history_store.load()
        try:
            with open(STATE_FILE, encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                data = {}
        except (OSError, ValueError):
            data = {}

        saved_day = str(data.get("day") or "")
        saved_log = data.get("today_log") if isinstance(data.get("today_log"), list) else []
        saved_breaks = data.get("today_breaks") if isinstance(data.get("today_breaks"), list) else []
        if saved_day and (saved_log or saved_breaks):
            self.history_store.migrate_legacy_day(saved_day, saved_log, saved_breaks, rollover)

        day_sessions = self.history_store.sessions_by_day(rollover).get(day, [])
        day_breaks = self.history_store.breaks_by_day(rollover).get(day, [])

        if saved_day == day:
            self._loaded_day = day
            self.completed = max(0, int(data.get("completed") or 0))
            self.cards_done = max(0, int(data.get("cards_done") or 0))
            self.session.from_dict(data.get("session_stats") or {})
            self.today_log = day_sessions if day_sessions else list(saved_log)
            self.today_breaks = day_breaks if day_breaks else list(saved_breaks)
            try:
                self._focus_started_at = float(data.get("focus_started_at") or time.time())
            except (TypeError, ValueError):
                self._focus_started_at = time.time()
            c = conf()
            if not c.get("card_mode") and self.mode == FOCUS and not self.running:
                try:
                    rem = float(data.get("focus_remaining") or 0)
                    focus_len = self.length(FOCUS)
                    if 0 < rem <= focus_len:
                        self.total = focus_len
                        self.remaining = rem
                except (TypeError, ValueError):
                    pass
        else:
            self._loaded_day = day
            self.completed = len(day_sessions)
            self.cards_done = 0
            self.session.reset()
            self.today_log = list(day_sessions)
            self.today_breaks = list(day_breaks)
            self._focus_started_at = time.time()
            if self.mode == FOCUS and not self.running:
                self.total = self.length(FOCUS)
                self.remaining = self.total
            self.save_state()
        self.viewed_day = ""

    def _ensure_same_day(self) -> None:
        day = _study_day_key()
        if self._loaded_day and day != self._loaded_day:
            self._loaded_day = day
            self.viewed_day = ""
            rollover = _rollover_hour()
            day_sessions = self.history_store.sessions_by_day(rollover).get(day, [])
            day_breaks = self.history_store.breaks_by_day(rollover).get(day, [])
            self.completed = len(day_sessions)
            self.cards_done = 0
            self.session.reset()
            self.today_log = list(day_sessions)
            self.today_breaks = list(day_breaks)
            self._focus_started_at = time.time()
            if self.mode == FOCUS and not self.running:
                self.total = self.length(FOCUS)
                self.remaining = self.total

    def save_state(self) -> None:
        day = _study_day_key()
        if not self._loaded_day:
            self._loaded_day = day
        focus_rem = (
            self.left()
            if self.mode == FOCUS
            else self.length(FOCUS)
        )
        payload = {
            "day": self._loaded_day,
            "completed": int(self.completed),
            "cards_done": int(self.cards_done) if self.mode == FOCUS else 0,
            "focus_remaining": round(float(focus_rem), 2),
            "focus_started_at": self._focus_started_at,
            "session_stats": self.session.to_dict() if self.mode == FOCUS else {},
            "today_log": list(self.today_log),
            "today_breaks": list(self.today_breaks),
        }
        try:
            os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
            tmp = STATE_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(payload, f)
            os.replace(tmp, STATE_FILE)
        except OSError:
            pass

    def clear_today_log(self) -> None:
        self.today_log = []
        self.today_breaks = []
        self.save_state()
        self.push()

    def toggle_break_screen(self) -> None:
        if self.mode == FOCUS or _praying():
            return
        self.break_screen_hidden = not self.break_screen_hidden
        self.push()

    def _begin_break_tracking(self, target_sec: float) -> None:
        self.break_screen_hidden = False
        self.viewed_day = ""
        self.break_started_wall = time.time()
        self.break_target_sec = max(1, int(round(target_sec)))
        self.break_paused_sec = 0.0
        self._break_pause_started_at = 0.0
        self.break_manually_paused = False
        self.break_quiz_sec = 0.0
        self._break_quiz_started_at = 0.0
        self._quiz_timer_visible = False

    def _reset_break_tracking(self) -> None:
        self.break_screen_hidden = False
        self.break_started_wall = 0.0
        self.break_target_sec = 0
        self.break_paused_sec = 0.0
        self._break_pause_started_at = 0.0
        self.break_manually_paused = False
        self.break_quiz_sec = 0.0
        self._break_quiz_started_at = 0.0
        self._quiz_timer_visible = False

    def _flush_break_pause(self, now: float | None = None) -> None:
        if self._break_pause_started_at > 0:
            t = time.time() if now is None else now
            self.break_paused_sec += max(0.0, t - self._break_pause_started_at)
            self._break_pause_started_at = 0.0

    def _flush_break_quiz(self, now: float | None = None) -> None:
        if self._break_quiz_started_at > 0:
            t = time.time() if now is None else now
            self.break_quiz_sec += max(0.0, t - self._break_quiz_started_at)
            self._break_quiz_started_at = 0.0

    def current_quiz_elapsed_sec(self, now: float | None = None) -> float:
        t = time.time() if now is None else now
        extra = max(0.0, t - self._break_quiz_started_at) if self._break_quiz_started_at > 0 else 0.0
        return self.break_quiz_sec + extra

    def avg_quiz_sec_today(self) -> float:
        if not self.today_breaks:
            return 0.0
        total_q = sum(max(0, int(b.get("quiz_sec") or 0)) for b in self.today_breaks)
        return total_q / float(len(self.today_breaks))

    def _record_finished_break(self, kind: str) -> None:
        if self.break_started_wall <= 0:
            self._reset_break_tracking()
            return
        now = time.time()
        self._flush_break_pause(now)
        self._flush_break_quiz(now)
        actual = max(0, int(round(now - self.break_started_wall)))
        paused = max(0, int(round(self.break_paused_sec)))
        quiz_s = max(0, int(round(self.break_quiz_sec)))
        target = max(1, int(self.break_target_sec or self.length(kind)))
        if actual >= 2:
            non_quiz = max(0, actual - quiz_s)
            delta = non_quiz - target
            num = int(self.today_log[-1]["num"]) if self.today_log else (len(self.today_breaks) + 1)
            b_entry = {
                "num": num,
                "kind": kind if kind in (SHORT, LONG) else SHORT,
                "started_ts": self.break_started_wall,
                "ended_ts": now,
                "started_at": clock(datetime.fromtimestamp(self.break_started_wall)),
                "ended_at": clock(datetime.fromtimestamp(now)),
                "target_sec": target,
                "actual_sec": actual,
                "paused_sec": paused,
                "quiz_sec": quiz_s,
                "non_quiz_actual_sec": non_quiz,
                "delta_sec": delta,
            }
            stored_b = self.history_store.add_break(b_entry)
            self.today_breaks.append(stored_b)
        self._reset_break_tracking()

    # ---- helpers
    @staticmethod
    def length(mode: str) -> float:
        c = conf()
        key = {
            FOCUS: "focus_minutes",
            SHORT: "short_break_minutes",
            LONG: "long_break_minutes",
        }[mode]
        return max(1, int(c[key])) * 60.0

    def left(self) -> float:
        if self.running:
            return max(0.0, self.ends_at - time.time())
        return self.remaining

    def is_break_covered(self, preview: dict | None = None) -> bool:
        if _praying():
            return True
        if self.mode == FOCUS or self.break_screen_hidden:
            return False
        if mw is not None and getattr(mw, "state", None) == "deckBrowser":
            return False
        c = conf()
        if preview:
            c.update(preview)
        return bool(c.get("break_screen"))

    def is_tolerance_active(self) -> bool:
        return bool((self.tolerance_active or self._undo_in_flight) and self.mode != FOCUS and not _praying())

    def _end_tolerance_early(self) -> None:
        self._break_space_taps.clear()
        if self.tolerance_active or self._undo_in_flight:
            self.tolerance_timer.stop()
            self.tolerance_active = False
            self._undo_in_flight = False
            self._pre_break_snapshot = None

    def register_break_space_press(self, now: float | None = None) -> bool:
        """Skips the break after 3 rapid Spacebar taps (and triggers break sync if still in tolerance)."""
        c = conf()
        if not c.get("triple_space_skip", True):
            return False
        if self.mode == FOCUS or _praying() or not c.get("break_screen"):
            return False
        t = time.monotonic() if now is None else float(now)
        if self._break_space_taps and (t - self._break_space_taps[-1]) > 0.55:
            self._break_space_taps = [t]
        else:
            self._break_space_taps.append(t)
        if len(self._break_space_taps) < 3:
            return False
        self._break_space_taps.clear()
        should_sync = bool(self.tolerance_active and c.get("auto_sync_on_break"))
        if self.break_expired:
            self.dismiss_expired_break()
        else:
            self.skip()
        if should_sync:
            QTimer.singleShot(50, _sync_ankiweb_only)
        return True

    def _consume_pending_natural_break(self) -> None:
        if not self._pending_natural_break:
            return
        self._pending_natural_break = False
        if self.mode == FOCUS:
            self._advance(natural=True)

    def cancel_post_break_telegram(self) -> None:
        while self._tg_post_timers:
            t = self._tg_post_timers.pop()
            try:
                t.stop()
                t.deleteLater()
            except Exception:
                pass

    # ---- controls
    def start(self, by_user: bool = False) -> None:
        if _praying():
            if by_user:
                tooltip("Paused for prayer", period=1500)
            return
        if self.mode != FOCUS and self.break_expired:
            return
        if self.mode == FOCUS and conf().get("card_mode"):
            self.push()
            return
        if by_user:
            self._end_tolerance_early()
            self.user_paused = False
            if self.mode != FOCUS:
                self._flush_break_pause()
                self.break_manually_paused = False
                if self.quiz_open:
                    # User explicitly resumed the break timer during Quiz:
                    # fade out green +N:NN, return timer to center, keep quiz_sec counting in background.
                    self._quiz_timer_visible = False
                    self._quiz_paused_timer = False
        if self.running:
            if by_user and self.mode != FOCUS:
                self.push()
            return
        if self.mode == FOCUS and self.remaining >= self.total - 0.5 and self.cards_done == 0:
            self._focus_started_at = time.time()
        self.ends_at = time.time() + self.remaining
        self.running = True
        self.ticker.start()
        self.push()

    # ---- break messages
    def new_message(self, c: dict) -> None:
        # Long breaks open with a get-up-and-move prompt; the › arrow moves on to the usual mix.
        if self.mode == LONG and (c.get("message_mode") or "mix") != "off":
            self.message = self.picker.body()
        else:
            self.message = self.picker.pick(c)
        self.history = [self.message] if self.message else []
        self.hindex = 0

    def next_message(self) -> None:
        if self.mode == FOCUS or not self.history:
            return
        if self.hindex < len(self.history) - 1:
            self.hindex += 1
        else:
            nxt = self.picker.pick(conf())
            if not nxt:
                return
            self.history = (self.history + [nxt])[-30:]
            self.hindex = len(self.history) - 1
        self.message = self.history[self.hindex]
        self.push()

    def prev_message(self) -> None:
        if self.mode == FOCUS or self.hindex <= 0:
            return
        self.hindex -= 1
        self.message = self.history[self.hindex]
        self.push()

    def locked(self, c: dict | None = None) -> bool:
        """Focus is running and the user has switched pausing off."""
        c = c or conf()
        if c.get("card_mode"):
            return False
        return self.mode == FOCUS and self.running and not c["allow_pause"]

    def pause(self, by_user: bool = False) -> None:
        if self.mode == FOCUS and conf().get("card_mode"):
            return
        if self.mode != FOCUS and self.break_expired:
            return
        if by_user and self.running and self.mode == FOCUS:
            c = conf()
            if not c["allow_pause"]:
                tooltip("Pausing is off for focus sessions", period=1800)
                return
            if c["pause_penalty"]:
                extra = max(1, int(c["pause_penalty_minutes"])) * 60
                self.ends_at += extra
                self.total += extra
                tooltip(f"+{extra // 60} min added to this session", period=2200)
        if by_user:
            self.user_paused = True
            if self.mode != FOCUS:
                self.break_manually_paused = True
                self._quiz_timer_visible = False
                if self._break_pause_started_at <= 0:
                    self._break_pause_started_at = time.time()
        if not self.running:
            if by_user and self.mode != FOCUS:
                self.push()
            return
        self.remaining = self.left()
        self.running = False
        self.ticker.stop()
        self.save_state()
        self.push()

    def toggle(self) -> None:
        if self.mode == FOCUS and conf().get("card_mode"):
            return
        if self.mode != FOCUS and self.break_expired:
            return
        if self.running:
            self.pause(by_user=True)
        else:
            self.start(by_user=True)

    def _blocked(self) -> bool:
        c = conf()
        if c.get("card_mode"):
            return False
        if self.mode == FOCUS and not c["allow_pause"] and self.running:
            tooltip("Pausing is off, so the session can't be restarted or skipped", period=2200)
            return True
        return False

    def _reset_quiz_state(self) -> None:
        self.quiz_gen_id += 1
        self.quiz_open = False
        self.quiz_loading = False
        self.quiz_loading_more = False
        self.quiz_error = ""
        self.quiz_items = []
        self.quiz_index = 0
        self.quiz_answers = {}
        self.quiz_completed = False
        self.quiz_regenerating_id = ""
        if self.quiz_regen_modal_open:
            self.quiz_regen_modal_open = False
            _sync_reviewer_lock()
        self._quiz_paused_timer = False
        self._quiz_last_session_nums = None

    def _pause_for_quiz(self) -> None:
        if self.mode == FOCUS or self.break_expired:
            return
        if self._break_quiz_started_at <= 0:
            self._break_quiz_started_at = time.time()
        self._flush_break_pause()
        self.break_manually_paused = False
        if self.tolerance_active:
            was_auto = bool(self._tolerance_auto_start)
            self._end_tolerance_early()
            if conf().get("auto_sync_on_break"):
                QTimer.singleShot(50, _sync_ankiweb_only)
            if self.running:
                self.pause(by_user=False)
                self._quiz_paused_timer = True
            else:
                self._quiz_paused_timer = was_auto
            self._quiz_timer_visible = True
        elif self.running:
            self.pause(by_user=False)
            self._quiz_paused_timer = True
            self._quiz_timer_visible = True
        elif self.user_paused or not self.running:
            # Even if break hadn't started yet (or was paused), starting quiz shows green quiz counter.
            self._quiz_timer_visible = True

    def _resume_from_quiz(self) -> None:
        self._flush_break_quiz()
        self._quiz_timer_visible = False
        self.break_manually_paused = False
        should_resume = self._quiz_paused_timer
        self._quiz_paused_timer = False
        if should_resume and self.mode != FOCUS and not self.break_expired and not self.running:
            self.start(by_user=False)

    def active_viewed_day(self) -> str:
        today_key = _study_day_key()
        if self.viewed_day:
            return self.viewed_day
        return today_key

    def _viewed_day_logs(self) -> tuple[str, list[dict], list[dict], bool, bool, str]:
        today_key = _study_day_key()
        rollover = _rollover_hour()
        s_map = self.history_store.sessions_by_day(rollover)
        b_map = self.history_store.breaks_by_day(rollover)
        if self.today_log or today_key not in s_map:
            s_map[today_key] = [dict(x) for x in self.today_log]
        if self.today_breaks or today_key not in b_map:
            b_map[today_key] = [dict(x) for x in self.today_breaks]
        session_days = sorted(d for d, lst in s_map.items() if lst)
        cur_day = self.viewed_day or today_key
        if cur_day != today_key and cur_day not in s_map:
            cur_day = today_key
            self.viewed_day = ""
        can_prev = any(d < cur_day for d in session_days)
        can_next = cur_day < today_key
        day_label = history.format_day_label(cur_day, today_key)
        return cur_day, list(s_map.get(cur_day) or []), list(b_map.get(cur_day) or []), can_prev, can_next, day_label

    def nav_history_day(self, direction: str) -> None:
        if self.mode == FOCUS:
            return
        today_key = _study_day_key()
        rollover = _rollover_hour()
        s_map = self.history_store.sessions_by_day(rollover)
        if self.today_log:
            s_map[today_key] = [dict(x) for x in self.today_log]
        session_days = sorted(d for d, lst in s_map.items() if lst)
        cur_day = self.viewed_day or today_key
        target_day = cur_day
        if direction == "prev":
            earlier = [d for d in session_days if d < cur_day]
            if not earlier:
                return
            target_day = earlier[-1]
        elif direction == "next":
            if cur_day >= today_key:
                return
            later = [d for d in session_days if d > cur_day and d <= today_key]
            target_day = later[0] if later else today_key
        elif direction == "today":
            target_day = today_key
        else:
            return
        self.viewed_day = "" if target_day == today_key else target_day
        self._profile_partition_cache = None
        self.push()

    def _collect_quiz_note_ids(
        self, session_nums: list[int] | None, day_key: str | None = None
    ) -> list[int]:
        cur_day, day_sessions, _brk, _cp, _cn, _lbl = self._viewed_day_logs()
        target_day = day_key or cur_day
        if target_day != cur_day:
            today_key = _study_day_key()
            if target_day == today_key and self.today_log:
                day_sessions = list(self.today_log)
            else:
                day_sessions = self.history_store.sessions_by_day(_rollover_hour()).get(target_day, [])

        raw_ids: list[int] = []
        seen: set[int] = set()
        if session_nums:
            wanted = set(int(x) for x in session_nums)
            for entry in day_sessions:
                if int(entry.get("num") or 0) in wanted:
                    for nid in entry.get("note_ids") or []:
                        v = int(nid)
                        if v not in seen:
                            seen.add(v)
                            raw_ids.append(v)
        elif day_sessions:
            # Default: ALL sessions of the viewed day (both Today and past days).
            for entry in day_sessions:
                for nid in entry.get("note_ids") or []:
                    v = int(nid)
                    if v not in seen:
                        seen.add(v)
                        raw_ids.append(v)
        if not raw_ids and not session_nums and target_day == _study_day_key():
            for nid in self.session.note_ids:
                v = int(nid)
                if v not in seen:
                    seen.add(v)
                    raw_ids.append(v)
        return raw_ids

    def _invalidate_break_caches(self) -> None:
        self._profile_partition_cache = None
        self._break_stats_cache = None

    def _partition_notes_cached(
        self, pool_nids: list[int], enabled_profiles: list[dict]
    ) -> list[tuple[dict, list[int]]]:
        unique_nids = list(dict.fromkeys(int(n) for n in (pool_nids or [])))
        if not unique_nids or not enabled_profiles:
            return []
        prof_sig = tuple(
            (
                str(p.get("id") or ""),
                bool(p.get("enabled", True)),
                str(p.get("scope") or "all"),
                str(p.get("query") or ""),
            )
            for p in enabled_profiles
        )
        key = (tuple(unique_nids), prof_sig)
        cached = self._profile_partition_cache
        if cached is not None and cached[0] == key:
            return cached[1]
        col = getattr(mw, "col", None)
        find_fn = col.find_notes if col is not None else (lambda _q: [])
        groups = quiz.partition_notes_by_profiles(
            unique_nids, enabled_profiles, find_fn, scope_to_pool=True
        )
        self._profile_partition_cache = (key, groups)
        return groups

    def _cached_break_stats(self, c: dict) -> dict | None:
        if self.mode == FOCUS or not c["break_stats"] or not getattr(mw, "col", None):
            return None
        col = mw.col
        cur_deck_id = None
        try:
            decks = getattr(col, "decks", None)
            if decks is not None and hasattr(decks, "current"):
                cur = decks.current()
                if isinstance(cur, dict):
                    cur_deck_id = cur.get("id")
        except Exception:
            cur_deck_id = None
        card_mode = bool(c.get("card_mode"))
        card_target = max(1, int(c.get("card_target") or 20))
        cycle = max(1, int(c["sessions_before_long_break"]))
        avg_q = self.avg_quiz_sec_today()
        key = (
            self.mode,
            self.completed,
            self.cards_done,
            len(self.today_log),
            len(self.today_breaks),
            int(self.session.ms),
            tuple(self.session.buttons),
            round(avg_q),
            card_mode,
            card_target,
            cycle,
            int(self.length(FOCUS)),
            int(self.length(SHORT)),
            int(self.length(LONG)),
            cur_deck_id,
            int(time.time() // 30),
        )
        cached = self._break_stats_cache
        if cached is not None and cached[0] == key:
            return cached[1]
        res = self.session.payload(
            col,
            self.length(FOCUS),
            card_mode=card_mode,
            card_target=card_target,
            completed=self.completed,
            cycle=cycle,
            short_break_sec=self.length(SHORT),
            long_break_sec=self.length(LONG),
            current_break_remaining=self.left(),
            avg_quiz_sec_today=avg_q,
        )
        self._break_stats_cache = (key, res)
        return res

    def start_quiz(
        self,
        session_nums: list[int] | None = None,
        force_new: bool = False,
        day_key: str | None = None,
    ) -> None:
        c = conf()
        if not c.get("quiz_enabled") or self.mode == FOCUS or _praying() or not c.get("break_screen") or self.break_screen_hidden:
            return
        if force_new and session_nums is None:
            session_nums = self._quiz_last_session_nums
            if day_key is None:
                day_key = self._quiz_last_day_key or self.active_viewed_day()
        else:
            self._quiz_last_session_nums = list(session_nums) if session_nums else None
            day_key = day_key or self.active_viewed_day()
            self._quiz_last_day_key = day_key

        self._pause_for_quiz()
        pool_nids = self._collect_quiz_note_ids(session_nums, day_key=day_key)

        profiles = quiz.get_quiz_profiles(c)
        enabled_profiles = [p for p in profiles if p.get("enabled", True)]
        if not enabled_profiles:
            self.quiz_open = True
            self.quiz_loading = False
            self.quiz_loading_more = False
            self.quiz_items = []
            self.quiz_index = 0
            self.quiz_answers = {}
            self.quiz_completed = False
            self.quiz_error = "No active quiz profiles. Add or enable one in Settings \u2192 Quiz."
            self.push()
            return

        col = getattr(mw, "col", None)
        try:
            groups = self._partition_notes_cached(pool_nids, enabled_profiles)
        except Exception as err:
            self.quiz_open = True
            self.quiz_loading = False
            self.quiz_loading_more = False
            self.quiz_items = []
            self.quiz_completed = False
            self.quiz_error = f"Invalid filter query: {err}"
            self.push()
            return

        if not pool_nids or not groups:
            self.quiz_open = True
            self.quiz_loading = False
            self.quiz_loading_more = False
            self.quiz_items = []
            self.quiz_index = 0
            self.quiz_answers = {}
            self.quiz_completed = False
            self.quiz_error = "No flashcards from the selected session(s) match your active Quiz profile(s)."
            self.push()
            return

        all_recycled: list[dict] = []
        seen_recycled_ids: set[str] = set()
        tasks: list[tuple[dict, list[dict], int, int]] = []

        for prof, group_nids in groups:
            recycled_g, uncovered_nids_g, need_min_g, need_max_g = self.quiz_bank.plan_quiz_session(
                group_nids, force_new=force_new
            )
            for item in recycled_g:
                qid = str(item.get("id") or "")
                if qid not in seen_recycled_ids:
                    seen_recycled_ids.add(qid)
                    all_recycled.append(item)

            uncovered_notes_g: list[dict] = []
            if uncovered_nids_g and col is not None:
                for nid in uncovered_nids_g:
                    try:
                        note = col.get_note(nid)
                        payload = quiz.extract_note_payload(note)
                        if payload:
                            uncovered_notes_g.append(payload)
                    except Exception:
                        continue
            if uncovered_notes_g and need_max_g > 0:
                adj_min = min(need_min_g, len(uncovered_notes_g))
                adj_max = min(need_max_g, len(uncovered_notes_g))
                tasks.append((prof, uncovered_notes_g, adj_min, adj_max))

        self.quiz_gen_id += 1
        gen_id = self.quiz_gen_id
        self.quiz_open = True
        self.quiz_error = ""
        self.quiz_regenerating_id = ""
        if self.quiz_regen_modal_open:
            self.quiz_regen_modal_open = False
            _sync_reviewer_lock()
        presented = [quiz.shuffle_quiz_options(q) for q in all_recycled]
        self.quiz_items = quiz.shuffle_quizzes(presented)
        self.quiz_index = 0
        self.quiz_answers = {}
        self.quiz_completed = False

        if not tasks:
            self.quiz_loading = False
            self.quiz_loading_more = False
            if not self.quiz_items:
                self.quiz_error = "Could not extract note content for quiz generation."
            self.push()
            return

        self.quiz_loading = len(all_recycled) == 0
        self.quiz_loading_more = len(all_recycled) > 0
        self.push()

        preset = str(c.get("quiz_llm_preset") or "openrouter")
        base_url = str(c.get("quiz_llm_base_url") or "")
        api_key = str(c.get("quiz_llm_api_key") or "")
        model = str(c.get("quiz_llm_model") or "")
        structured = bool(c.get("quiz_llm_structured_output"))
        critique_pass = bool(c.get("quiz_critique_enabled", False))

        def _run_task(task: tuple[dict, list[dict], int, int]) -> list[dict]:
            prof, notes_list, t_min, t_max = task
            res = quiz.generate_quizzes_for_notes(
                notes_list,
                t_min,
                t_max,
                base_url=base_url,
                api_key=api_key,
                model=model,
                base_prompt=str(prof.get("prompt") or ""),
                language=str(prof.get("language") or "it"),
                preset=preset,
                structured_output=structured,
                critique_pass=critique_pass,
            )
            for q_item in res:
                q_item["profile_id"] = prof["id"]
            return res

        def worker() -> None:
            generated: list[dict] = []
            errs: list[str] = []
            if len(tasks) == 1:
                try:
                    generated.extend(_run_task(tasks[0]))
                except Exception as exc:
                    errs.append(str(exc))
            else:
                with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, len(tasks))) as pool:
                    fut_map = {pool.submit(_run_task, t): t[0]["name"] for t in tasks}
                    for fut in concurrent.futures.as_completed(fut_map):
                        pname = fut_map[fut]
                        try:
                            generated.extend(fut.result())
                        except Exception as exc:
                            errs.append(f"{pname}: {exc}")

            err_msg = "; ".join(errs)

            def finish() -> None:
                self._on_quiz_generated(gen_id, generated, err_msg)

            _run_on_main(finish)

        threading.Thread(target=worker, daemon=True).start()

    def _on_quiz_generated(self, gen_id: int, generated: list[dict], err_msg: str) -> None:
        saved = self.quiz_bank.add_items(generated) if generated else []
        if gen_id != self.quiz_gen_id:
            return
        self.quiz_loading = False
        self.quiz_loading_more = False
        if saved:
            new_items = quiz.shuffle_quizzes(saved)
            if self.quiz_items:
                keep = max(0, min(len(self.quiz_items), self.quiz_index + 1))
                tail = self.quiz_items[keep:] + new_items
                self.quiz_items = self.quiz_items[:keep] + quiz.shuffle_quizzes(tail)
            else:
                self.quiz_items = new_items
        if err_msg:
            if not self.quiz_items:
                self.quiz_error = err_msg
            else:
                tooltip(f"Could not generate additional quizzes: {err_msg}", period=2800)
        elif not saved and not self.quiz_items:
            self.quiz_error = "No quizzes were returned by the model."
        self.push()

    def _resolve_profile_for_quiz(self, item: dict, c: dict) -> dict:
        profiles = quiz.get_quiz_profiles(c)
        pid = str(item.get("profile_id") or "")
        if pid:
            for p in profiles:
                if p["id"] == pid:
                    return p
        enabled = [p for p in profiles if p.get("enabled", True)]
        nids = [int(n) for n in (item.get("note_ids") or [])]
        if nids and enabled and getattr(mw, "col", None) is not None:
            try:
                groups = self._partition_notes_cached(nids, enabled)
                if groups:
                    return groups[0][0]
            except Exception:
                pass
        if enabled:
            return enabled[0]
        if profiles:
            return profiles[0]
        return quiz.normalize_quiz_profile(
            {
                "id": "qp_default",
                "name": "Default",
                "enabled": True,
                "language": c.get("quiz_language") or "it",
                "prompt": c.get("quiz_prompt") or "",
                "scope": c.get("quiz_filter_scope") or "all",
                "query": c.get("quiz_filter_query") or "",
            }
        )

    def delete_and_regenerate_quiz(self, quiz_id: str, feedback: str = "") -> None:
        if self.quiz_regen_modal_open:
            self.quiz_regen_modal_open = False
            _sync_reviewer_lock()
        if not self.quiz_open or self.quiz_regenerating_id:
            return
        target = next((q for q in self.quiz_items if q["id"] == quiz_id), None)
        if target is None:
            return
        col = getattr(mw, "col", None)
        source_notes: list[dict] = []
        if col is not None:
            for nid in target.get("note_ids") or []:
                try:
                    note = col.get_note(int(nid))
                    payload = quiz.extract_note_payload(note)
                    if payload:
                        source_notes.append(payload)
                except Exception:
                    continue
        if not source_notes:
            tooltip("No linked flashcards found for this question.", period=3000)
            self.push()
            return

        c = conf()
        prof = self._resolve_profile_for_quiz(target, c)
        preset = str(c.get("quiz_llm_preset") or "openrouter")
        base_url = str(c.get("quiz_llm_base_url") or "")
        api_key = str(c.get("quiz_llm_api_key") or "")
        model = str(c.get("quiz_llm_model") or "")
        structured = bool(c.get("quiz_llm_structured_output"))
        critique_pass = bool(c.get("quiz_critique_enabled", False))

        self.quiz_regenerating_id = quiz_id
        gen_id = self.quiz_gen_id
        target_copy = dict(target)
        prof_id = prof["id"]
        prof_prompt = str(prof.get("prompt") or "")
        prof_lang = str(prof.get("language") or "it")
        self.push()

        def worker() -> None:
            new_item: dict | None = None
            err_msg = ""
            try:
                new_item = quiz.regenerate_single_quiz(
                    source_notes,
                    target_copy,
                    feedback=feedback,
                    base_url=base_url,
                    api_key=api_key,
                    model=model,
                    base_prompt=prof_prompt,
                    language=prof_lang,
                    preset=preset,
                    structured_output=structured,
                    critique_pass=critique_pass,
                )
            except Exception as exc:
                err_msg = str(exc)

            def finish() -> None:
                self._on_single_quiz_regenerated(gen_id, quiz_id, prof_id, new_item, err_msg)

            _run_on_main(finish)

        threading.Thread(target=worker, daemon=True).start()

    def _on_single_quiz_regenerated(
        self,
        gen_id: int,
        old_quiz_id: str,
        profile_id: str,
        new_item: dict | None,
        err_msg: str,
    ) -> None:
        if self.quiz_regenerating_id == old_quiz_id:
            self.quiz_regenerating_id = ""
        if gen_id != self.quiz_gen_id or not self.quiz_open:
            return
        if err_msg or not new_item:
            tooltip(
                f"Could not regenerate question: {err_msg or 'No question returned'}",
                period=3500,
            )
            self.push()
            return

        new_item["profile_id"] = profile_id
        self.quiz_bank.delete_items([old_quiz_id])
        saved_list = self.quiz_bank.add_items([new_item])
        if saved_list:
            replacement = saved_list[0]
            self.quiz_answers.pop(old_quiz_id, None)
            for idx, q in enumerate(self.quiz_items):
                if q["id"] == old_quiz_id:
                    self.quiz_items[idx] = replacement
                    break
        self.push()

    def answer_quiz(self, quiz_id: str, opt_idx: int) -> None:
        if not self.quiz_open:
            return
        for item in self.quiz_items:
            if item["id"] == quiz_id:
                if quiz_id in self.quiz_answers:
                    return
                idx = max(0, min(len(item["options"]) - 1, int(opt_idx)))
                self.quiz_answers[quiz_id] = idx
                is_correct = idx == int(item["correct_index"])
                item["status"] = "correct" if is_correct else "wrong"
                self.quiz_bank.mark_answered(quiz_id, is_correct)
                self.push()
                return

    def next_quiz(self) -> None:
        if not self.quiz_open or not self.quiz_items:
            return
        if self.quiz_index + 1 < len(self.quiz_items):
            self.quiz_index += 1
        else:
            self.quiz_completed = True
            self._resume_from_quiz()
        self.push()

    def prev_quiz(self) -> None:
        if not self.quiz_open:
            return
        if self.quiz_completed:
            self.quiz_completed = False
            self.quiz_index = max(0, len(self.quiz_items) - 1)
            self.push()
            return
        if self.quiz_index > 0:
            self.quiz_index -= 1
            self.push()

    def delete_quiz(self, quiz_id: str) -> None:
        if not self.quiz_open:
            return
        self.quiz_bank.delete_items([quiz_id])
        self.quiz_items = [q for q in self.quiz_items if q["id"] != quiz_id]
        self.quiz_answers.pop(quiz_id, None)
        if not self.quiz_items:
            if self.quiz_loading or self.quiz_loading_more:
                self.quiz_index = 0
            else:
                self.quiz_error = "All questions in this set were removed. Click Regenerate for new ones."
        elif self.quiz_index >= len(self.quiz_items):
            self.quiz_completed = True
            self.quiz_index = max(0, len(self.quiz_items) - 1)
            self._resume_from_quiz()
        self.push()

    def close_quiz(self) -> None:
        if not self.quiz_open:
            return
        self.quiz_gen_id += 1
        self.quiz_open = False
        self.quiz_loading = False
        self.quiz_loading_more = False
        self.quiz_regenerating_id = ""
        if self.quiz_regen_modal_open:
            self.quiz_regen_modal_open = False
            _sync_reviewer_lock()
        self._resume_from_quiz()
        self.push()

    def reset_quiz(self, quiz_id: str) -> None:
        if not self.quiz_open or not quiz_id:
            return
        self.quiz_bank.reset_items([quiz_id])
        self.quiz_answers.pop(quiz_id, None)
        for idx, q in enumerate(self.quiz_items):
            if q["id"] == quiz_id:
                updated = dict(q)
                updated["status"] = "unanswered"
                self.quiz_items[idx] = quiz.shuffle_quiz_options(updated)
                break
        self.push()

    def adjust_break_zoom(self, delta: float | None) -> float:
        c = conf()
        if delta is None:
            new_z = 1.0
        else:
            cur = float(c.get("break_zoom", 1.0) or 1.0)
            new_z = round(max(0.6, min(2.0, cur + float(delta))), 2)
        c["break_zoom"] = new_z
        mw.addonManager.writeConfig(ADDON, c)
        tooltip(f"Zoom {round(new_z * 100)}%", period=1200)
        self.push()
        _refresh_open_review_dialogs()
        return new_z

    def open_quiz_note(self, nid: int) -> None:
        try:
            import aqt

            browser = aqt.dialogs.open("Browser", mw)
            if browser is not None and hasattr(browser, "search_for"):
                browser.search_for(f"nid:{int(nid)}")
                browser.activateWindow()
                browser.raise_()
        except Exception:
            tooltip(f"Could not open note {nid}", period=2000)

    def advance_quiz_on_space(self) -> bool:
        """Advances to the next quiz question (or completion) via Spacebar only after answering."""
        if not self.quiz_open or self.quiz_loading or self.quiz_completed or not self.quiz_items:
            return False
        idx = max(0, min(self.quiz_index, len(self.quiz_items) - 1))
        cur = self.quiz_items[idx]
        if cur["id"] not in self.quiz_answers:
            return False
        self.next_quiz()
        return True

    def _quiz_badge_meta(self, c: dict) -> dict | None:
        if not (self.mode != FOCUS and c.get("quiz_enabled") and c.get("break_screen") and not self.break_screen_hidden):
            return None
        show_ready = bool(c.get("quiz_badge_ready", True))
        show_gen = bool(c.get("quiz_badge_generate", True))
        if not show_ready and not show_gen:
            return {
                "show_ready": False,
                "show_generate": False,
                "session_nids": {},
                "unanswered_bank": [],
                "nid_profiles": {},
            }

        enabled_profiles = [
            p for p in quiz.get_quiz_profiles(c) if p.get("enabled", True)
        ]

        today_key = _study_day_key()
        cur_day, day_sessions, _day_breaks, _cp, _cn, _lbl = self._viewed_day_logs()

        raw_session_nids: dict[str, list[int]] = {}
        all_nids: list[int] = []
        seen_all: set[int] = set()
        for entry in day_sessions[-16:]:
            num_key = str(int(entry.get("num") or 0))
            nids: list[int] = []
            seen: set[int] = set()
            for raw_id in entry.get("note_ids") or []:
                v = int(raw_id)
                if v not in seen:
                    seen.add(v)
                    nids.append(v)
                if v not in seen_all:
                    seen_all.add(v)
                    all_nids.append(v)
            raw_session_nids[num_key] = nids
        if cur_day == today_key and not day_sessions and self.session.note_ids:
            nids_cur: list[int] = []
            seen_cur: set[int] = set()
            for raw_id in self.session.note_ids:
                v = int(raw_id)
                if v not in seen_cur:
                    seen_cur.add(v)
                    nids_cur.append(v)
                if v not in seen_all:
                    seen_all.add(v)
                    all_nids.append(v)
            raw_session_nids["current"] = nids_cur

        nid_profiles: dict[str, str] = {}
        if all_nids and enabled_profiles:
            try:
                groups = self._partition_notes_cached(all_nids, enabled_profiles)
                for prof, matched in groups:
                    pid = prof["id"]
                    for nid in matched:
                        nid_profiles[str(nid)] = pid
            except Exception:
                nid_profiles = {}

        session_nids: dict[str, list[int]] = {}
        for k, nlist in raw_session_nids.items():
            session_nids[k] = [nid for nid in nlist if str(nid) in nid_profiles]

        unanswered_bank = self.quiz_bank.unanswered_note_ids()
        return {
            "show_ready": show_ready,
            "show_generate": show_gen,
            "session_nids": session_nids,
            "unanswered_bank": unanswered_bank,
            "nid_profiles": nid_profiles,
        }

    def _quiz_payload(self) -> dict | None:
        if not self.quiz_open:
            return None
        idx = max(0, min(self.quiz_index, max(0, len(self.quiz_items) - 1)))
        cur = self.quiz_items[idx] if self.quiz_items else None
        answered_count = sum(1 for q in self.quiz_items if q["id"] in self.quiz_answers)
        correct_count = sum(
            1
            for q in self.quiz_items
            if q["id"] in self.quiz_answers
            and self.quiz_answers[q["id"]] == int(q["correct_index"])
        )
        cur_payload = None
        if cur is not None:
            chosen = self.quiz_answers.get(cur["id"])
            cur_payload = {
                "id": cur["id"],
                "question": cur["question"],
                "options": cur["options"],
                "correct_index": int(cur["correct_index"]),
                "chosen": chosen,
                "explanation": cur["explanation"] if chosen is not None else "",
                "note_ids": cur["note_ids"] if chosen is not None else [],
                "can_regen": bool(cur.get("note_ids")),
            }
        return {
            "open": True,
            "loading": self.quiz_loading,
            "loading_more": self.quiz_loading_more,
            "regenerating": bool(
                self.quiz_regenerating_id and cur is not None and cur["id"] == self.quiz_regenerating_id
            ),
            "error": self.quiz_error,
            "index": idx,
            "total": len(self.quiz_items),
            "answered_count": answered_count,
            "correct_count": correct_count,
            "completed": self.quiz_completed,
            "current": cur_payload,
        }

    def restart_phase(self) -> None:
        if self._blocked():
            return
        self._pending_natural_break = False
        self._end_tolerance_early()
        self._reset_quiz_state()
        self._invalidate_break_caches()
        self.break_expired = False
        self.expired_at = 0.0
        self.cancel_post_break_telegram()
        if self.mode == FOCUS and conf().get("card_mode"):
            self.cards_done = 0
            self.session.reset()
            self.coach.reset()
            self._focus_started_at = time.time()
            self.running = False
            self.ticker.stop()
            self.save_state()
            self.push()
            return
        self.running = False
        self.ticker.stop()
        self._tg_sent_this_break = set()
        self.total = self.length(self.mode)
        self.remaining = self.total
        if self.mode == FOCUS:
            self._focus_started_at = time.time()
        self.user_paused = True
        self.save_state()
        self.push()

    def reset_cycle(self) -> None:
        if self._blocked():
            return
        self._pending_natural_break = False
        self._end_tolerance_early()
        self._reset_quiz_state()
        self._invalidate_break_caches()
        self._reset_break_tracking()
        self.break_expired = False
        self.expired_at = 0.0
        self.cancel_post_break_telegram()
        self.session.reset()
        self.coach.reset()
        self.mode = FOCUS
        self.completed = 0
        self.cards_done = 0
        self._focus_started_at = time.time()
        self.restart_phase()
        tooltip("Pomodoro cycle reset", period=1500)

    def skip(self) -> None:
        if self._blocked():
            return
        if self.mode != FOCUS and self.break_expired:
            self.dismiss_expired_break()
            return
        self._pending_natural_break = False
        self._end_tolerance_early()
        self.break_expired = False
        self.expired_at = 0.0
        self._advance(natural=False)

    # ---- internals
    def _tick_tolerance(self) -> None:
        if self._undo_in_flight:
            return
        if not self.tolerance_active or self.mode == FOCUS:
            self.tolerance_timer.stop()
            self.tolerance_active = False
            return
        if time.time() >= self.tolerance_ends_at:
            self.tolerance_timer.stop()
            self.tolerance_active = False
            self._pre_break_snapshot = None
            c = conf()
            if c.get("auto_sync_on_break"):
                QTimer.singleShot(50, _sync_ankiweb_only)
            if self._tolerance_auto_start:
                self.start()
            else:
                self.push()

    def revert_break_on_undo(self) -> None:
        """Called when the user triggers Undo during the break start tolerance window."""
        self._pending_natural_break = False
        self.tolerance_timer.stop()
        self.tolerance_active = False
        self._undo_in_flight = False
        self._reset_quiz_state()
        self._reset_break_tracking()
        self._invalidate_break_caches()
        self.break_expired = False
        self.expired_at = 0.0
        self.running = False
        self.ticker.stop()
        self.cancel_post_break_telegram()

        snap = self._pre_break_snapshot or {}
        self._pre_break_snapshot = None
        if snap.get("logged_session") and self.today_log:
            self.today_log.pop()
            self.history_store.pop_last_session()
        self.mode = FOCUS
        self.completed = int(snap.get("completed", max(0, self.completed - 1)))
        self.session.undo()

        c = conf()
        if c.get("card_mode"):
            prev_cards = int(snap.get("cards_done", max(1, int(c.get("card_target") or 20))))
            self.cards_done = max(0, prev_cards - 1)
            self.total = self.length(FOCUS)
            self.remaining = self.total
            self.save_state()
            self.push()
        else:
            self.total = float(snap.get("total") or self.length(FOCUS))
            self.remaining = max(5.0, float(snap.get("remaining") or 5.0))
            self.save_state()
            if snap.get("was_running", True):
                self.start()
            else:
                self.push()
        tooltip("Last review undone — back to your focus session", period=2000)

    def dismiss_expired_break(self) -> None:
        """Called when the user clicks anywhere on the expired break screen (blinking 0:00 or stopwatch)."""
        if self.mode == FOCUS or not self.break_expired:
            return
        ended_kind = self.mode
        self.break_expired = False
        self.expired_at = 0.0
        self._end_tolerance_early()
        self._reset_quiz_state()
        self._invalidate_break_caches()
        self._record_finished_break(ended_kind)
        self.cancel_post_break_telegram()

        c = conf()
        self.mode = FOCUS
        self.cards_done = 0
        self.session.reset()
        self.coach.reset()
        self._focus_started_at = time.time()
        self.running = False
        self.ticker.stop()
        self.total = self.length(FOCUS)
        self.remaining = self.total
        self.user_paused = False
        self.save_state()

        auto = bool(c["auto_start_focus"]) and not bool(c.get("card_mode"))
        if auto:
            self.start()
        else:
            self.push()

    def _tick(self) -> None:
        if self.running and time.time() >= self.ends_at:
            if self.mode != FOCUS:
                c = conf()
                end_action = c.get("break_end_action") or "return"
                if c.get("break_screen") and end_action in ("blink", "stopwatch"):
                    self.running = False
                    self.remaining = 0.0
                    self.ticker.stop()
                    self.break_expired = True
                    self.expired_action = end_action
                    self.expired_at = time.time()
                    if c["chime"] and self._reviewer_web() is not None:
                        self._eval("window.SteadyPomo && SteadyPomo.chime()")
                    self._on_break_ended_naturally(c)
                    self.push()
                    return
            self._advance(natural=True)
            return
        if self.running and self.mode != FOCUS:
            c = conf()
            if c.get("telegram_enabled"):
                left_sec = self.left()
                for idx, bot in enumerate(_get_telegram_bots(c)):
                    if not bot.get("enabled"):
                        continue
                    heads_up = int(bot.get("heads_up_seconds") or 0)
                    if (
                        heads_up > 0
                        and (idx, "heads_up") not in self._tg_sent_this_break
                        and left_sec <= heads_up
                    ):
                        self._tg_sent_this_break.add((idx, "heads_up"))
                        self._send_bot_message(
                            bot,
                            bot.get("heads_up_message") or DEFAULTS["telegram_heads_up_message"],
                            c,
                            {"seconds_left": int(math.ceil(left_sec))},
                        )
                    offset = int(bot.get("send_offset_seconds") or 0)
                    if (
                        offset < 0
                        and (idx, "main") not in self._tg_sent_this_break
                        and left_sec <= abs(offset)
                    ):
                        self._tg_sent_this_break.add((idx, "main"))
                        self._send_bot_message(
                            bot,
                            bot.get("message") or DEFAULTS["telegram_message"],
                            c,
                            {"seconds_left": int(math.ceil(left_sec))},
                        )
        elif self.running and self.mode == FOCUS and conf()["focus_coach"] and not conf().get("card_mode"):
            if self.coach.near_end(self.session.review_log, self.left()):
                self.push()

    # ---- focus coach
    def coach_after_answer(self) -> None:
        c = conf()
        if c.get("card_mode") or not (c["focus_coach"] and self.running and self.mode == FOCUS):
            return
        elapsed = self.total - self.left()
        if self.coach.after_answer(self.session.review_log, elapsed, can_break=bool(c["allow_pause"])):
            self.push()

    def break_now(self) -> None:
        if self.mode != FOCUS or _praying():
            return
        self.coach.dismiss()
        self._advance(natural=True)

    def extend_focus(self) -> None:
        if self.mode != FOCUS or not self.running or conf().get("card_mode"):
            return
        extra = coach.EXTEND_MINUTES * 60
        self.ends_at += extra
        self.total += extra
        self.coach.extend()
        tooltip(f"+{coach.EXTEND_MINUTES} min. Keep going.", period=1800)
        self.push()

    def nudge_off(self) -> None:
        self.coach.dismiss()
        self.push()

    def _advance(self, natural: bool) -> None:
        c = conf()
        self._pending_natural_break = False
        self._ensure_same_day()
        self._end_tolerance_early()
        self._reset_quiz_state()
        self._invalidate_break_caches()
        self.break_expired = False
        self.expired_at = 0.0
        self.cancel_post_break_telegram()
        finished = self.mode
        if finished != FOCUS:
            self._record_finished_break(finished)
        if finished == FOCUS:
            snap = {
                "completed": self.completed,
                "cards_done": self.cards_done,
                "total": self.total,
                "remaining": self.left(),
                "was_running": self.running,
                "logged_session": False,
            }
            if not c.get("card_mode"):
                self.coach.finish(self.session.review_log, self.total / 60)
            self.completed += 1
            every = max(1, int(c["sessions_before_long_break"]))
            nxt = LONG if self.completed % every == 0 else SHORT
            auto = bool(c["auto_start_breaks"])

            cards_count = sum(self.session.buttons)
            if natural or cards_count > 0 or self.cards_done > 0:
                ret = stats._pct(self.session.reviews_passed, self.session.reviews)
                per_card = round(self.session.ms / 1000 / cards_count) if cards_count else None
                now_ts = time.time()
                now_dt = datetime.fromtimestamp(now_ts)
                start_ts = self.session.started_at or self._focus_started_at or now_ts
                dur_sec = max(1, int(round(now_ts - start_ts)))
                s_entry = {
                    "num": self.completed,
                    "cycle_pos": (self.completed - 1) % every + 1,
                    "cycle_len": every,
                    "started_ts": start_ts,
                    "ended_ts": now_ts,
                    "started_at": clock(datetime.fromtimestamp(start_ts)),
                    "ended_at": clock(now_dt),
                    "duration_sec": dur_sec,
                    "mode": "cards" if c.get("card_mode") else "timer",
                    "cards": self.cards_done if c.get("card_mode") else cards_count,
                    "target": max(1, int(c.get("card_target") or 20))
                    if c.get("card_mode")
                    else int(c.get("focus_minutes") or 25),
                    "retention": ret,
                    "per_card": per_card,
                    "again": self.session.buttons[0],
                    "hard": self.session.buttons[1],
                    "good": self.session.buttons[2],
                    "easy": self.session.buttons[3],
                    "new": self.session.new,
                    "note_ids": list(self.session.note_ids),
                    "break_kind": nxt,
                }
                stored_s = self.history_store.add_session(s_entry)
                self.today_log.append(stored_s)
                snap["logged_session"] = True
            if natural:
                self._pre_break_snapshot = snap
        else:
            nxt = FOCUS
            auto = bool(c["auto_start_focus"]) and not bool(c.get("card_mode"))

        self.mode = nxt
        if nxt != FOCUS:
            self._tg_sent_this_break = set()
            self.new_message(c)
            self._begin_break_tracking(self.length(nxt))
        else:
            self._reset_break_tracking()
            self.cards_done = 0
            self.session.reset()  # a fresh focus session gets fresh stats
            self.coach.reset()
            self._focus_started_at = time.time()
        self.running = False
        self.ticker.stop()
        self.total = self.length(nxt)
        self.remaining = self.total
        self.user_paused = False
        self.save_state()

        if natural and finished == FOCUS and nxt != FOCUS:
            tol_secs = max(0, int(c.get("break_tolerance_seconds", 5)))
            if tol_secs > 0 and c.get("break_screen"):
                self.tolerance_active = True
                self.tolerance_ends_at = time.time() + tol_secs
                self._tolerance_auto_start = bool(auto)
                self.tolerance_timer.start()
                self.push()
                self._notify(finished, nxt, bool(auto), c)
                return
            else:
                self._pre_break_snapshot = None
                if c.get("auto_sync_on_break"):
                    QTimer.singleShot(50, _sync_ankiweb_only)

        # Start automatically if configured (including when skipping manually to a break).
        if auto and (natural or nxt != FOCUS):
            self.start()
        else:
            self.push()

        if natural:
            self._notify(finished, nxt, bool(auto), c)
            if finished != FOCUS and nxt == FOCUS:
                self._on_break_ended_naturally(c)

    def _telegram_context(self, c: dict, extra: dict | None = None) -> dict:
        name = (c.get("your_name") or "").strip() or "there"
        card_mode = bool(c.get("card_mode"))
        card_target = max(1, int(c.get("card_target") or 20))
        focus_mins = max(1, int(c.get("focus_minutes") or 25))
        target_str = f"{card_target} cards" if card_mode else f"{focus_mins} min"
        every = max(1, int(c.get("sessions_before_long_break") or 4))
        done = self.completed % every
        if done == 0 and self.completed > 0:
            done = every
        cards_left = 0
        try:
            if getattr(mw, "col", None):
                cards_left = sum(mw.col.sched.counts())
        except Exception:
            pass
        ctx = {
            "name": name,
            "target": target_str,
            "sessions_done": done,
            "cycle": every,
            "cards_left": cards_left,
            "nag_minutes": 0,
            "seconds_left": 0,
        }
        if extra:
            ctx.update(extra)
        return ctx

    def _send_bot_message(
        self, bot: dict, template: str, c: dict, extra: dict | None = None
    ) -> None:
        token = str(bot.get("bot_token") or "").strip()
        chat_id = str(bot.get("chat_id") or "").strip()
        tmpl = str(template or "").strip()
        if not (token and chat_id and tmpl):
            return
        ctx_extra = {"nag_minutes": int(bot.get("nag_minutes") or 0)}
        if extra:
            ctx_extra.update(extra)
        text = tg.format_message(tmpl, self._telegram_context(c, ctx_extra))
        if text:
            tg.send_message_async(token, chat_id, text)

    def _schedule_post_break_bot(self, delay_ms: int, bot: dict, template: str) -> None:
        t = QTimer(mw)
        t.setSingleShot(True)

        def fire() -> None:
            if t in self._tg_post_timers:
                self._tg_post_timers.remove(t)
            t.deleteLater()
            if _praying():
                return
            c_now = conf()
            if not c_now.get("telegram_enabled"):
                return
            self._send_bot_message(bot, template, c_now)

        t.timeout.connect(fire)
        self._tg_post_timers.append(t)
        t.start(max(100, int(delay_ms)))

    def _on_break_ended_naturally(self, c: dict) -> None:
        self.cancel_post_break_telegram()
        if not c.get("telegram_enabled"):
            return
        for idx, bot in enumerate(_get_telegram_bots(c)):
            if not bot.get("enabled"):
                continue
            token = str(bot.get("bot_token") or "").strip()
            chat_id = str(bot.get("chat_id") or "").strip()
            if not (token and chat_id):
                continue
            offset = int(bot.get("send_offset_seconds") or 0)
            msg_tmpl = str(bot.get("message") or DEFAULTS["telegram_message"]).strip()
            if offset <= 0:
                if (idx, "main") not in self._tg_sent_this_break and msg_tmpl:
                    self._tg_sent_this_break.add((idx, "main"))
                    self._send_bot_message(bot, msg_tmpl, c)
            else:
                if msg_tmpl:
                    self._schedule_post_break_bot(offset * 1000, bot, msg_tmpl)

            nag_mins = int(bot.get("nag_minutes") or 0)
            nag_tmpl = str(bot.get("nag_message") or DEFAULTS["telegram_nag_message"]).strip()
            if nag_mins > 0 and nag_tmpl:
                self._schedule_post_break_bot(nag_mins * 60 * 1000, bot, nag_tmpl)

    def _notify(self, finished: str, nxt: str, auto: bool, c: dict) -> None:
        in_review = self._reviewer_web() is not None
        if c["chime"] and in_review:
            self._eval("window.SteadyPomo && SteadyPomo.chime()")

        mins = int(self.total // 60)
        name = (c.get("your_name") or "").strip()
        if finished == FOCUS:
            msg = f"Focus done{', ' + name if name else ''}. {PHASE_NAMES[nxt]}: {mins} min"
            if not auto:
                msg += " (press start when you're ready)"
        else:
            if c.get("card_mode"):
                msg = f"Break over. Back to it ({max(1, int(c.get('card_target') or 20))} cards)"
            else:
                msg = "Break over. Back to it" if auto else "Break over. Click the timer to start focusing"
        # With the break cover showing, the cover already says it; stay quiet.
        if not (in_review and c["break_screen"] and nxt != FOCUS):
            tooltip(msg, period=3500)

    def _reviewer_web(self):
        if mw.state != "review" or not getattr(mw, "reviewer", None):
            return None
        return getattr(mw.reviewer, "web", None)

    def _active_web(self):
        state = getattr(mw, "state", None)
        if state == "review" and getattr(mw, "reviewer", None):
            return getattr(mw.reviewer, "web", None)
        if state == "overview" and getattr(mw, "overview", None):
            return getattr(mw.overview, "web", None) or getattr(mw, "web", None)
        if state == "deckBrowser" and getattr(mw, "deckBrowser", None):
            return getattr(mw.deckBrowser, "web", None) or getattr(mw, "web", None)
        return None

    def _eval(self, js: str) -> None:
        web = self._active_web()
        if web is not None:
            web.eval(js)

    def payload(self, preview: dict | None = None) -> dict:
        c = conf()
        if preview:
            c.update(preview)
        card_mode = bool(c.get("card_mode"))
        card_target = max(1, int(c.get("card_target") or 20))
        position = c["position"]
        thread_pos = "top" if c.get("thread_position") == "top" else "bottom"
        custom = _valid_custom(c.get("custom_position"))
        message = None
        if self.mode != FOCUS:
            if self.message is None:
                self.new_message(c)
            message = messages.render(self.message, c.get("your_name") or "")
            message["can_prev"] = self.hindex > 0
        if position == "custom" and not custom:
            position = DEFAULTS["position"]
        is_expired = bool(self.break_expired and self.mode != FOCUS)
        expired_mode = (c.get("break_end_action") or "return") if is_expired else ""
        if is_expired and expired_mode not in ("blink", "stopwatch"):
            expired_mode = self.expired_action if self.expired_action in ("blink", "stopwatch") else "stopwatch"
        in_deck_browser = bool(mw is not None and getattr(mw, "state", None) == "deckBrowser")
        cover_visible = bool(c["break_screen"]) and not self.break_screen_hidden and not in_deck_browser
        if self.mode != FOCUS:
            cur_day, day_sessions, day_breaks, can_prev, can_next, day_label = self._viewed_day_logs()
            today_key = _study_day_key()
            viewed_is_today = cur_day == today_key
        else:
            cur_day, day_sessions, day_breaks, can_prev, can_next, day_label, viewed_is_today = (
                "", [], [], False, False, "Today", True
            )
        return {
            "mode": self.mode,
            "in_review": bool(getattr(mw, "state", None) == "review"),
            "card_mode": card_mode,
            "cards_done": self.cards_done,
            "card_target": card_target,
            "running": self.running,
            "remaining": round(self.left(), 2),
            "total": self.total,
            "completed": self.completed,
            "cycle": max(1, int(c["sessions_before_long_break"])),
            "position": position,
            "thread_position": thread_pos,
            "custom": custom,
            "draggable": bool(c["draggable"]),
            "scale": max(50, min(300, int(c["size"]))) / 100.0,
            "glow_scale": max(25, min(200, int(c.get("glow_size", 100)))) / 100.0,
            "focus_color": _valid_color(c.get("focus_color")),
            "break_color": _valid_color(c.get("break_color")),
            "overtime_color": _valid_color(c.get("overtime_color")) or DEFAULTS["overtime_color"],
            "opacity": max(5, min(100, int(c["idle_opacity"]))) / 100.0,
            "show_time": bool(c["show_time"]),
            "show_thread": bool(c["show_thread"]),
            "break_screen": cover_visible,
            "break_zoom": round(max(0.6, min(2.0, float(c.get("break_zoom", 1.0) or 1.0))), 2),
            "tolerance": bool(self.is_tolerance_active()),
            "break_paused_manual": bool(
                self.mode != FOCUS
                and not self.running
                and not self.tolerance_active
                and not self.break_expired
                and not self._quiz_timer_visible
                and (self.break_manually_paused or self.user_paused)
            ),
            "quiz_timer_visible": bool(
                self.mode != FOCUS and self.quiz_open and self._quiz_timer_visible
            ),
            "quiz_elapsed": round(self.current_quiz_elapsed_sec(), 1),
            "expired": is_expired,
            "expired_mode": expired_mode,
            "expired_elapsed": round(max(0.0, time.time() - self.expired_at), 2)
            if (is_expired and self.expired_at > 0)
            else 0.0,
            "message": message,
            "stats": self._cached_break_stats(c),
            "today_log": day_sessions[-16:] if self.mode != FOCUS else [],
            "today_breaks": day_breaks[-16:] if self.mode != FOCUS else [],
            "viewed_day": cur_day,
            "viewed_day_label": day_label,
            "viewed_is_today": viewed_is_today,
            "can_prev_day": can_prev,
            "can_next_day": can_next,
            "break_on_time_tolerance": max(0, int(c.get("break_on_time_tolerance_seconds", 10))),
            "quiz_enabled": bool(c.get("quiz_enabled")) and cover_visible,
            "quiz_badge_meta": self._quiz_badge_meta(c),
            "quiz": self._quiz_payload() if self.mode != FOCUS else None,
            "game_on": bool(c["break_games"]) and cover_visible,
            "night": night_mode(),
            "locked": self.mode == FOCUS and self.running and not c["allow_pause"] and not card_mode,
            "nudge": self.coach.nudge
            if self.mode == FOCUS and c["focus_coach"] and not card_mode and not _praying()
            else None,
            "coach_line": self.coach.line(self.mode == LONG)
            if self.mode != FOCUS and c["focus_coach"] and not card_mode
            else "",
            "prayer": guard.payload() if "guard" in globals() else {"active": False, "note": ""},
            "sound": {
                "kind": c.get("sound") or "off",
                "volume": max(0, min(100, int(c.get("sound_volume") or 0))),
                "during": c.get("sound_during") or "breaks",
                # While Settings is open, play the chosen sound so you can hear it and set the volume.
                "preview": bool(preview) and (c.get("sound") or "off") != "off",
            },
        }

    def push(self, preview: dict | None = None) -> None:
        data = json.dumps(self.payload(preview))
        fix_opacity = (
            "if(document.body){document.body.style.opacity='1';document.body.style.transition='opacity 0s';}"
            if self.is_break_covered(preview)
            else ""
        )
        need_bootstrap = bool(
            getattr(mw, "state", None) != "review" and self._need_bootstrap
        )
        prefix = _bootstrap_ui_js() if need_bootstrap else ""
        if need_bootstrap:
            self._need_bootstrap = False
        self._eval(f"{prefix}{fix_opacity}window.SteadyPomo && SteadyPomo.sync({data})")
        _sync_reviewer_lock(preview)
        _refresh_menu(preview)


def _valid_color(value) -> str:
    if isinstance(value, str) and value.strip():
        col = QColor(value.strip())
        if col.isValid():
            return col.name()
    return ""


def _valid_custom(value):
    try:
        h, v = value["h"], value["v"]
        x, y = float(value["x"]), float(value["y"])
    except (TypeError, KeyError, ValueError):
        return None
    if h not in ("left", "right") or v not in ("top", "bottom"):
        return None
    return {"h": h, "v": v, "x": max(0.0, min(1.0, x)), "y": max(0.0, min(1.0, y))}


def save_dragged_position(h: str, x: str, v: str, y: str) -> None:
    custom = _valid_custom({"h": h, "x": x, "v": v, "y": y})
    if not custom:
        return
    c = conf()
    c["position"] = "custom"
    c["custom_position"] = custom
    mw.addonManager.writeConfig(ADDON, c)
    pomo.push()


pomo = Pomodoro()
_active_settings_dialogs: "weakref.WeakSet[SettingsDialog]" = weakref.WeakSet()


def _refresh_open_log_tabs() -> None:
    for dlg in list(_active_settings_dialogs):
        try:
            dlg._refresh_log_tab()
        except Exception:
            pass


def _on_llm_call(record: dict) -> str:
    saved = pomo.history_store.add_api_call(record)
    _run_on_main(_refresh_open_log_tabs)
    return str(saved.get("id") or "")


def _on_llm_call_update(call_id: str, updates: dict) -> None:
    if pomo.history_store.update_api_call(call_id, updates):
        _run_on_main(_refresh_open_log_tabs)


quiz.set_llm_call_logger(_on_llm_call, _on_llm_call_update)


# --------------------------------------------------------------------------- prayer breaks


class PrayerGuard:
    """Watches the clock and pauses reviewing at prayer times (only when switched on)."""

    def __init__(self) -> None:
        self.active: dict | None = None
        self.resume = False
        self.note = ""
        self.done: set = set()
        self.warned: set = set()
        self._cache: dict = {}
        self.timer = QTimer(mw)
        self.timer.setInterval(2000)
        self.timer.timeout.connect(self.check)
        self.timer.start()

    # ---- settings helpers
    @staticmethod
    def location(c: dict):
        try:
            lat = float(c.get("prayer_latitude"))
            lng = float(c.get("prayer_longitude"))
        except (TypeError, ValueError):
            return None
        if not (-90 <= lat <= 90 and -180 <= lng <= 180):
            return None
        return lat, lng

    def enabled(self, c: dict) -> bool:
        return bool(c.get("prayer_breaks")) and self.location(c) is not None

    def times_for(self, day, c: dict) -> list:
        """[(prayer, adhan time incl. fine-tuning)] for one day, in local time."""
        where = self.location(c)
        if where is None:
            return []
        key = (day, json.dumps({k: c.get(k) for k in PRAYER_CALC_KEYS}, sort_keys=True))
        if key in self._cache:
            return self._cache[key]
        raw = pt.calculate(
            day,
            where[0],
            where[1],
            c.get("prayer_method", "mwl"),
            c.get("prayer_asr", "standard"),
            None,
            c.get("prayer_high_latitude", "middle"),
        )
        tweaks = c.get("prayer_adjust") or {}
        out = []
        for name in pt.PRAYERS:
            t = raw.get(name)
            if t is None:
                continue
            try:
                t += timedelta(minutes=int(tweaks.get(name, 0)))
            except (TypeError, ValueError):
                pass
            out.append((name, t))
        if len(self._cache) > 12:
            self._cache.clear()
        self._cache[key] = out
        return out

    # ---- clock
    def check(self) -> None:
        c = conf()
        if not self.enabled(c):
            if self.active:
                self.finish(quiet=True)
            self._set_note("")
            return

        now = datetime.now().astimezone()
        if self.active:
            if now >= self.active["ends"]:
                self.finish()
            return

        length = timedelta(minutes=max(1, int(c["prayer_break_minutes"])))
        delay = timedelta(minutes=max(0, int(c["prayer_delay_minutes"])))
        heads_up = timedelta(minutes=max(0, int(c["prayer_heads_up_minutes"])))
        chosen = set(c.get("prayer_list") or [])
        today = now.date()
        note = ""

        for day in (today - timedelta(days=1), today, today + timedelta(days=1)):
            for name, adhan in self.times_for(day, c):
                if name not in chosen:
                    continue
                start = adhan + delay
                key = f"{day.isoformat()}:{name}"
                if start <= now < start + length:
                    if key not in self.done:
                        self.begin(name, key, start + length)
                        return
                elif heads_up and start - heads_up <= now < start:
                    label = pt.NAMES[name][0]
                    mins = max(1, math.ceil((start - now).total_seconds() / 60))
                    note = f"{label} in {mins} min"
                    if key not in self.warned:
                        self.warned.add(key)
                        tooltip(f"{label} in {mins} min. Reviews pause at {clock(start)}.", period=4000)

        self._set_note(note)

    def _set_note(self, note: str) -> None:
        if note != self.note:
            self.note = note
            pomo.push()

    # ---- break lifecycle
    def begin(self, name: str, key: str, ends: datetime) -> None:
        c = conf()
        self.done.add(key)
        self.note = ""
        self.active = {"name": name, "ends": ends}
        self.resume = pomo.running
        if pomo.running:
            pomo.remaining = pomo.left()
            pomo.running = False
            pomo.ticker.stop()
        if c["chime"] and pomo._reviewer_web() is not None:
            pomo._eval("window.SteadyPomo && SteadyPomo.chime()")
        mins = max(1, math.ceil((ends - datetime.now().astimezone()).total_seconds() / 60 - 0.05))
        tooltip(f"{pt.NAMES[name][0]}: time to pray. Reviews are paused for {mins} min.", period=5000)
        pomo.push()

    def finish(self, quiet: bool = False) -> None:
        self.active = None
        resume, self.resume = self.resume, False
        if resume:
            pomo.start()
        if not quiet:
            tooltip("Welcome back" + (". Your timer is running again." if resume else "."), period=3000)
        pomo.push()

    def end_early(self) -> None:
        if self.active and conf()["prayer_allow_end_early"]:
            self.finish()

    def payload(self) -> dict:
        if not self.active:
            return {"active": False, "note": self.note}
        name = self.active["name"]
        left = (self.active["ends"] - datetime.now().astimezone()).total_seconds()
        return {
            "active": True,
            "name": pt.NAMES[name][0],
            "arabic": pt.NAMES[name][1],
            "remaining": round(max(0.0, left), 2),
            "can_end": bool(conf()["prayer_allow_end_early"]),
            "note": "",
        }

    def summary(self) -> str:
        c = conf()
        now = datetime.now().astimezone()
        lines = []
        chosen = set(c.get("prayer_list") or [])
        for name, t in self.times_for(now.date(), c):
            mark = "" if name in chosen else "  (no pause)"
            lines.append(f"{pt.NAMES[name][0]}: {clock(t)}{mark}")
        return "\n".join(lines)


guard = PrayerGuard()


# --------------------------------------------------------------------------- hooks


_BOOTSTRAP_STATIC_HEAD: str | None = None
_BOOTSTRAP_STATIC_TAIL: str | None = None


def _bootstrap_ui_js() -> str:
    """Dynamically injects Steady Pomodoro assets onto <html> on pages that bypass webview_will_set_content."""
    global _BOOTSTRAP_STATIC_HEAD, _BOOTSTRAP_STATIC_TAIL
    if _BOOTSTRAP_STATIC_HEAD is None or _BOOTSTRAP_STATIC_TAIL is None:
        _BOOTSTRAP_STATIC_HEAD = (
            "if (!window.SteadyPomo && document.head && document.documentElement) {\n"
            f"  if (!document.getElementById('sp-injected-style')) {{ var _s = document.createElement('style'); _s.id = 'sp-injected-style'; _s.textContent = {json.dumps(CSS)}; document.head.appendChild(_s); }}\n"
            f"  if (!document.getElementById('sp-root')) {{ var _w = document.createElement('div'); _w.innerHTML = {json.dumps(HTML)}; while (_w.firstChild) document.documentElement.appendChild(_w.firstChild); }}\n"
            "  window.SteadyPomoGameSave = "
        )
        _BOOTSTRAP_STATIC_TAIL = (
            ";\n"
            f"  window.SteadyPomoWords = {json.dumps(WORDS)};\n"
            f"  {GAMES_JS}\n"
            f"  {SOUNDS_JS}\n"
            f"  {JS}\n"
            "}\n"
        )
    saved = json.dumps(game_save).replace("</", "<\\/")
    return f"{_BOOTSTRAP_STATIC_HEAD}{saved}{_BOOTSTRAP_STATIC_TAIL}"


def on_webview_will_set_content(web_content, context) -> None:
    targets = tuple(
        cls for cls in (Reviewer, Overview, DeckBrowser) if isinstance(cls, type)
    )
    if not targets or not isinstance(context, targets):
        return
    web_content.head += f"<style>{CSS}</style>"
    saved = json.dumps(game_save).replace("</", "<\\/")
    web_content.body += (
        HTML
        + f"<script>window.SteadyPomoGameSave = {saved};"
        + f"window.SteadyPomoWords = {json.dumps(WORDS)};</script>"
        + f"<script>{GAMES_JS}</script>"
        + f"<script>{SOUNDS_JS}</script>"
        + f"<script>{JS}</script>"
    )


def on_show_question(card) -> None:
    guard.check()
    if pomo._pending_natural_break:
        pomo._consume_pending_natural_break()
        return
    if pomo.is_break_covered():
        pomo.push()
        return
    c = conf()
    if (
        not c.get("card_mode")
        and c["auto_start_on_review"]
        and pomo.mode == FOCUS
        and not pomo.running
        and not pomo.user_paused
    ):
        pomo.start()
    else:
        pomo.push()


def on_show_answer(card) -> None:
    if pomo.mode == FOCUS:
        pomo.cancel_post_break_telegram()


def on_did_answer(reviewer, card, ease) -> None:
    pomo.cancel_post_break_telegram()
    pomo._ensure_same_day()
    # Only answers given while focusing count towards the session.
    if pomo.mode == FOCUS and getattr(mw, "col", None):
        pomo._invalidate_break_caches()
        if pomo.cards_done == 0 and sum(pomo.session.buttons) == 0:
            pomo._focus_started_at = time.time()
        pomo.session.record(mw.col, card.id)
        c = conf()
        if c.get("answer_feedback") and 1 <= int(ease) <= 4:
            target_kind = c.get("answer_feedback_target") or "both"
            color_key = {1: "again_color", 2: "hard_color", 3: "good_color", 4: "easy_color"}[int(ease)]
            fb_color = _valid_color(c.get(color_key)) or DEFAULTS[color_key]
            pomo._eval(
                f"window.SteadyPomo && SteadyPomo.pulse({json.dumps(fb_color)}, {json.dumps(target_kind)})"
            )
        if c.get("card_mode"):
            pomo.cards_done += 1
            target = max(1, int(c.get("card_target") or 20))
            if pomo.cards_done >= target:
                pomo._pending_natural_break = True
                pomo.save_state()
                QTimer.singleShot(0, pomo._consume_pending_natural_break)
            else:
                pomo.save_state()
                pomo.push()
        else:
            pomo.save_state()
            pomo.coach_after_answer()


def on_state_did_undo(changes=None) -> None:
    if mw.state != "review":
        return
    if pomo.is_tolerance_active():
        pomo.revert_break_on_undo()
        return
    if pomo.mode != FOCUS:
        return
    pomo._invalidate_break_caches()
    pomo.session.undo()
    if conf().get("card_mode"):
        pomo.cards_done = max(0, pomo.cards_done - 1)
    pomo.save_state()
    pomo.push()


def _trigger_tolerance_undo() -> None:
    if mw.state != "review" or not pomo.is_tolerance_active():
        return
    if hasattr(mw, "undo"):
        mw.undo()


def on_will_answer(ease_tuple, reviewer, card):
    if guard.active:
        tooltip("Reviews are paused for prayer", period=1500)
        return (False, ease_tuple[1])
    # With the break cover up the card is hidden, so a stray key mustn't answer it.
    if pomo.mode != FOCUS and conf()["break_screen"]:
        tooltip("You're on a break. Skip it to keep reviewing.", period=1800)
        return (False, ease_tuple[1])
    return ease_tuple


def on_state_change(new_state: str, old_state: str) -> None:
    pomo._need_bootstrap = new_state != "review"
    _sync_reviewer_lock()
    if new_state == "review":
        guard.check()
    if old_state == "review" and new_state == "overview" and pomo._pending_natural_break:
        pomo._consume_pending_natural_break()
    if old_state == "review" and new_state != "review":
        c = conf()
        if not c.get("card_mode") and c["pause_when_leaving_review"] and c["allow_pause"]:
            pomo.pause()
    if new_state in ("review", "overview", "deckBrowser") and pomo.mode != FOCUS:
        if new_state != "review":
            pomo._need_bootstrap = True
        QTimer.singleShot(80, pomo.push)
    else:
        _refresh_menu()


def on_theme_change() -> None:
    pomo.push()


def on_js_message(handled, message: str, context):
    if not isinstance(message, str) or not message.startswith("steadypomo:"):
        return handled
    if message.startswith("steadypomo:game:"):
        save_games(message[len("steadypomo:game:"):])
        return (True, None)
    parts = message.split(":")
    cmd = parts[1] if len(parts) > 1 else ""
    if cmd == "move" and len(parts) == 6:
        save_dragged_position(*parts[2:6])
        return (True, None)
    if cmd == "quizstart":
        nums = None
        if len(parts) > 2 and parts[2].strip():
            nums = [int(x) for x in parts[2].split(",") if x.strip().isdigit()]
        QTimer.singleShot(0, lambda s_nums=nums: pomo.start_quiz(session_nums=s_nums, force_new=False))
        return (True, None)
    if cmd == "quizregen":
        QTimer.singleShot(0, lambda: pomo.start_quiz(session_nums=None, force_new=True))
        return (True, None)
    if cmd == "quizanswer" and len(parts) >= 4:
        qid = parts[2]
        try:
            opt_idx = int(parts[3])
        except ValueError:
            return (True, None)
        QTimer.singleShot(0, lambda q=qid, i=opt_idx: pomo.answer_quiz(q, i))
        return (True, None)
    if cmd == "quizdelete" and len(parts) >= 3:
        qid = parts[2]
        QTimer.singleShot(0, lambda q=qid: pomo.delete_quiz(q))
        return (True, None)
    if cmd == "quizreset" and len(parts) >= 3:
        qid = parts[2]
        QTimer.singleShot(0, lambda q=qid: pomo.reset_quiz(q))
        return (True, None)
    if cmd == "quizregenmodal" and len(parts) >= 3:
        pomo.quiz_regen_modal_open = parts[2] == "1"
        _sync_reviewer_lock()
        return (True, None)
    if message.startswith("steadypomo:quizdelregen:"):
        raw_parts = message.split(":", 3)
        qid = raw_parts[2] if len(raw_parts) > 2 else ""
        fb = urllib.parse.unquote(raw_parts[3]) if len(raw_parts) > 3 else ""
        if qid:
            QTimer.singleShot(0, lambda q=qid, f=fb: pomo.delete_and_regenerate_quiz(q, f))
        return (True, None)
    if cmd == "quiznote" and len(parts) >= 3:
        try:
            nid = int(parts[2])
        except ValueError:
            return (True, None)
        QTimer.singleShot(0, lambda n=nid: pomo.open_quiz_note(n))
        return (True, None)
    actions = {
        "toggle": pomo.toggle,
        "reset": pomo.restart_phase,
        "skip": pomo.skip,
        "settings": open_settings,
        "prayed": guard.end_early,
        "msgnext": pomo.next_message,
        "breaknow": pomo.break_now,
        "extend": pomo.extend_focus,
        "nudgeoff": pomo.nudge_off,
        "msgprev": pomo.prev_message,
        "undo": _trigger_tolerance_undo,
        "dismissbreak": pomo.dismiss_expired_break,
        "togglebreakscreen": pomo.toggle_break_screen,
        "quizclose": pomo.close_quiz,
        "quiznext": pomo.next_quiz,
        "quizprev": pomo.prev_quiz,
        "dayprev": lambda: pomo.nav_history_day("prev"),
        "daynext": lambda: pomo.nav_history_day("next"),
        "daytoday": lambda: pomo.nav_history_day("today"),
    }
    fn = actions.get(cmd)
    if fn:
        # Defer so we're not running Qt dialogs inside the JS bridge callback.
        QTimer.singleShot(0, fn)
    return (True, None)


def on_profile_open() -> None:
    pomo.load_state()
    _refresh_menu()


def on_profile_close() -> None:
    pomo.pause()
    pomo.save_state()


# --------------------------------------------------------------------------- menu

_menu_actions: dict = {}
_menubar_counter_action: QAction | None = None
_menubar_counter_menu: QMenu | None = None


def _update_menubar_counter(c: dict) -> None:
    global _menubar_counter_action, _menubar_counter_menu
    show = bool(c.get("card_mode")) and bool(c.get("menubar_counter"))
    bar = getattr(mw.form, "menubar", None) if mw and getattr(mw, "form", None) else None
    if bar is None:
        return
    if not show:
        if _menubar_counter_action is not None:
            _menubar_counter_action.setVisible(False)
        if _menubar_counter_menu is not None:
            _menubar_counter_menu.menuAction().setVisible(False)
        return

    target = max(1, int(c.get("card_target") or 20))
    text = f"[{pomo.cards_done}/{target}]" if pomo.mode == FOCUS else "[Break]"
    if _menubar_counter_menu is None:
        _menubar_counter_menu = QMenu(text, mw)
        restart_act = QAction("Restart counter (0)", mw)
        restart_act.triggered.connect(pomo.restart_phase)
        _menubar_counter_menu.addAction(restart_act)
        skip_act = QAction("Skip to next phase", mw)
        skip_act.triggered.connect(pomo.skip)
        _menubar_counter_menu.addAction(skip_act)
        _menubar_counter_menu.addSeparator()
        log_act = QAction("Session log…", mw)
        log_act.triggered.connect(lambda _checked=False: open_settings(tab=LOG_TAB_INDEX))
        _menubar_counter_menu.addAction(log_act)
        quiz_bank_act = QAction("Quiz bank…", mw)
        quiz_bank_act.triggered.connect(lambda _checked=False: open_quiz_bank())
        _menubar_counter_menu.addAction(quiz_bank_act)
        settings_act = QAction("Settings…", mw)
        settings_act.triggered.connect(lambda _checked=False: open_settings())
        _menubar_counter_menu.addAction(settings_act)
        info_act = QAction("Info…", mw)
        info_act.triggered.connect(lambda _checked=False: open_info())
        _menubar_counter_menu.addAction(info_act)
        _menubar_counter_action = bar.addMenu(_menubar_counter_menu)
    else:
        _menubar_counter_menu.setTitle(text)
        _menubar_counter_menu.menuAction().setVisible(True)
        if _menubar_counter_action is not None:
            _menubar_counter_action.setText(text)
            _menubar_counter_action.setVisible(True)


def _refresh_menu(preview: dict | None = None) -> None:
    c = conf()
    if preview:
        c.update(preview)
    _update_menubar_counter(c)
    act = _menu_actions.get("toggle")
    if act is None:
        return
    prayers = _menu_actions.get("prayers")
    if prayers is not None:
        prayers.setVisible("guard" in globals() and guard.enabled(c))
    if c.get("card_mode") and pomo.mode == FOCUS:
        target = max(1, int(c.get("card_target") or 20))
        act.setText(f"Focus ({pomo.cards_done}/{target} cards)")
        act.setEnabled(False)
    else:
        act.setEnabled(True)
        left = int(pomo.left())
        label = "Pause" if pomo.running else "Start"
        act.setText(f"{label}  ({PHASE_NAMES[pomo.mode]} {left // 60}:{left % 60:02d})")
    bs_act = _menu_actions.get("break_screen")
    if bs_act is not None:
        bs_act.setShortcut(QKeySequence(c.get("break_screen_shortcut") or ""))
        if pomo.mode == FOCUS or not c.get("break_screen"):
            bs_act.setEnabled(False)
            bs_act.setText("Show break screen")
        else:
            bs_act.setEnabled(True)
            bs_act.setText("Show break screen" if pomo.break_screen_hidden else "Hide break screen")
    _sync_zoom_shortcuts(c)


def _sync_zoom_shortcuts(c: dict | None = None) -> None:
    cfg = c or conf()
    mapping = (
        ("zoom_in", "break_zoom_in_shortcut"),
        ("zoom_out", "break_zoom_out_shortcut"),
        ("zoom_reset", "break_zoom_reset_shortcut"),
    )
    for act_key, conf_key in mapping:
        act = _menu_actions.get(act_key)
        if act is None:
            continue
        seq = str(cfg.get(conf_key) or "").strip()
        act.setShortcut(QKeySequence(seq))
        act.setEnabled(bool(seq))


def _trigger_break_zoom(delta: float | None) -> None:
    active_win = QApplication.activeWindow() if QApplication.instance() is not None else None
    if isinstance(active_win, QuizReviewDialog) or pomo.is_break_covered():
        pomo.adjust_break_zoom(delta)


def show_prayer_times() -> None:
    text = guard.summary()
    showInfo(text or "Set your location in Settings to see prayer times.", title="Today's prayer times")


def setup_menu() -> None:
    menu = QMenu("Steady Pomodoro", mw)
    mw.form.menuTools.addMenu(menu)

    toggle = QAction("Start", mw)
    toggle.setShortcut(QKeySequence(conf()["shortcut"]))
    toggle.triggered.connect(pomo.toggle)
    menu.addAction(toggle)

    break_toggle = QAction("Show break screen", mw)
    break_toggle.setShortcut(QKeySequence(conf().get("break_screen_shortcut") or ""))
    break_toggle.setShortcutContext(Qt.ShortcutContext.ApplicationShortcut)
    break_toggle.triggered.connect(pomo.toggle_break_screen)
    menu.addAction(break_toggle)

    restart = QAction("Restart this phase", mw)
    restart.triggered.connect(pomo.restart_phase)
    menu.addAction(restart)

    skip = QAction("Skip to next phase", mw)
    skip.triggered.connect(pomo.skip)
    menu.addAction(skip)

    reset = QAction("Reset cycle", mw)
    reset.triggered.connect(pomo.reset_cycle)
    menu.addAction(reset)

    menu.addSeparator()
    prayers = QAction("Today's prayer times", mw)
    prayers.triggered.connect(show_prayer_times)
    menu.addAction(prayers)

    session_log = QAction("Session log…", mw)
    session_log.triggered.connect(lambda _checked=False: open_settings(tab=LOG_TAB_INDEX))
    menu.addAction(session_log)

    quiz_bank_act = QAction("Quiz bank…", mw)
    quiz_bank_act.triggered.connect(lambda _checked=False: open_quiz_bank())
    menu.addAction(quiz_bank_act)

    settings = QAction("Settings…", mw)
    settings.triggered.connect(lambda _checked=False: open_settings())
    menu.addAction(settings)

    info_act = QAction("Info…", mw)
    info_act.triggered.connect(lambda _checked=False: open_info())
    menu.addAction(info_act)

    menu.aboutToShow.connect(_refresh_menu)
    zoom_in_act = QAction("Break/quiz zoom in", mw)
    zoom_in_act.setShortcutContext(Qt.ShortcutContext.ApplicationShortcut)
    zoom_in_act.triggered.connect(lambda _checked=False: _trigger_break_zoom(0.1))
    mw.addAction(zoom_in_act)

    zoom_out_act = QAction("Break/quiz zoom out", mw)
    zoom_out_act.setShortcutContext(Qt.ShortcutContext.ApplicationShortcut)
    zoom_out_act.triggered.connect(lambda _checked=False: _trigger_break_zoom(-0.1))
    mw.addAction(zoom_out_act)

    zoom_reset_act = QAction("Break/quiz zoom reset", mw)
    zoom_reset_act.setShortcutContext(Qt.ShortcutContext.ApplicationShortcut)
    zoom_reset_act.triggered.connect(lambda _checked=False: _trigger_break_zoom(None))
    mw.addAction(zoom_reset_act)

    _menu_actions.update(
        toggle=toggle,
        break_screen=break_toggle,
        prayers=prayers,
        zoom_in=zoom_in_act,
        zoom_out=zoom_out_act,
        zoom_reset=zoom_reset_act,
    )
    _refresh_menu()
    # Delay initial menubar counter creation slightly so other addons (like AnkiHub) finish adding their menus first.
    QTimer.singleShot(1500, _refresh_menu)


# --------------------------------------------------------------------------- settings


def _spin(lo: int, hi: int, value: int, suffix: str = "") -> QSpinBox:
    s = QSpinBox()
    s.setRange(lo, hi)
    s.setValue(int(value))
    if suffix:
        s.setSuffix(suffix)
    return s


def _slider(lo: int, hi: int, value: int, suffix: str):
    """A slider with a matching number box, returns (row widget, spin box)."""
    row = QWidget()
    lay = QHBoxLayout(row)
    lay.setContentsMargins(0, 0, 0, 0)
    slider = QSlider(Qt.Orientation.Horizontal)
    slider.setRange(lo, hi)
    slider.setValue(int(value))
    spin = _spin(lo, hi, value, suffix)
    slider.valueChanged.connect(spin.setValue)
    spin.valueChanged.connect(slider.setValue)
    lay.addWidget(slider, 1)
    lay.addWidget(spin)
    return row, spin


class ColorPicker(QWidget):
    """A swatch that opens the colour picker, plus a button to go back to the theme colour."""

    def __init__(self, value: str, fallback: str, title: str, on_change) -> None:
        super().__init__()
        self.value = _valid_color(value)
        self.fallback = fallback
        self.title = title
        self.on_change = on_change

        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.swatch = QPushButton()
        self.swatch.setFixedSize(56, 22)
        self.swatch.setCursor(Qt.CursorShape.PointingHandCursor)
        self.swatch.clicked.connect(self.pick)
        self.note = QLabel()
        self.reset = QPushButton("Use default")
        self.reset.clicked.connect(self.clear)
        lay.addWidget(self.swatch)
        lay.addWidget(self.note)
        lay.addStretch(1)
        lay.addWidget(self.reset)
        self._paint()

    def _paint(self) -> None:
        shown = self.value or self.fallback
        self.swatch.setStyleSheet(
            f"QPushButton {{ background: {shown}; border: 1px solid rgba(128,128,128,0.45);"
            " border-radius: 5px; }"
        )
        self.swatch.setToolTip(f"Choose {self.title.lower()}")
        self.note.setText(self.value.upper() if self.value else "Default")
        self.reset.setEnabled(bool(self.value))

    def pick(self) -> None:
        for i, hex_ in enumerate(PALETTE):
            QColorDialog.setCustomColor(i, QColor(hex_))
        col = QColorDialog.getColor(QColor(self.value or self.fallback), self, self.title)
        if col.isValid():
            self.value = col.name()
            self._paint()
            self.on_change()

    def clear(self) -> None:
        self.value = ""
        self._paint()
        self.on_change()


class _CompactTextEdit(QPlainTextEdit):
    """Plain-text editor whose Qt size hints match its configured fixed height."""

    def __init__(self, text: str = "", height: int = 80, parent=None) -> None:
        super().__init__(text, parent)
        self._target_height = int(height)
        self.setMinimumHeight(self._target_height)
        self.setMaximumHeight(self._target_height)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def sizeHint(self) -> QSize:
        hint = super().sizeHint()
        return QSize(hint.width(), self._target_height)

    def minimumSizeHint(self) -> QSize:
        return QSize(220, self._target_height)


def _note_label(text: str = "", top_pad: int = 0) -> QLabel:
    """Create a word-wrapped helper note label that never clips vertically."""
    lbl = QLabel(text)
    lbl.setWordWrap(True)
    lbl.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
    lbl.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
    lbl.setStyleSheet(
        f"color: #7a828e; font-size: 12px; padding-top: {int(top_pad)}px; padding-bottom: 4px;"
    )
    return lbl


def _section_heading(text: str, top_margin: int = 12) -> QLabel:
    """Create a bold section heading for settings forms."""
    lbl = QLabel(text)
    lbl.setStyleSheet(f"font-weight: 600; margin-top: {int(top_margin)}px;")
    return lbl


def _setup_form(
    parent: QWidget,
    margins: tuple[int, int, int, int] = (16, 14, 16, 14),
) -> QFormLayout:
    """Configure a consistent, non-overlapping QFormLayout."""
    form = QFormLayout(parent)
    form.setContentsMargins(*margins)
    form.setHorizontalSpacing(14)
    form.setVerticalSpacing(10)
    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
    form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.DontWrapRows)
    form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    form.setFormAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
    return form


def _scrollable_tab(content: QWidget) -> QScrollArea:
    """Wrap a tab widget in a borderless vertical QScrollArea."""
    area = QScrollArea()
    area.setWidget(content)
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    return area


class TelegramBotDialog(QDialog):
    """Sub-dialog to configure a single Telegram bot and its send timing."""

    def __init__(self, bot: dict | None, index: int, get_context_fn, parent=None) -> None:
        super().__init__(parent or mw)
        self.setWindowTitle("Telegram Bot")
        self.setMinimumSize(520, 560)
        self.resize(540, 620)
        self._get_context = get_context_fn
        data = _normalize_bot(bot, index)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 14, 16, 14)
        outer.setSpacing(10)
        self.bot_enabled = QCheckBox("Enable this bot")
        self.bot_enabled.setChecked(bool(data.get("enabled", True)))
        outer.addWidget(self.bot_enabled)

        self.body = QWidget()
        form = _setup_form(self.body, margins=(4, 6, 4, 6))

        self.bot_name = QLineEdit(data.get("name") or f"Bot {index}")
        self.bot_name.setPlaceholderText(f"Bot {index}")

        # Bot token with Show/Hide
        token_row = QWidget()
        tl = QHBoxLayout(token_row)
        tl.setContentsMargins(0, 0, 0, 0)
        self.tg_token = QLineEdit(data.get("bot_token") or "")
        self.tg_token.setPlaceholderText("123456789:ABCdefGHIjklMNOpqrsTUVwxyz")
        self.tg_token.setEchoMode(QLineEdit.EchoMode.Password)
        self.tg_show_btn = QPushButton("Show")
        self.tg_show_btn.setFixedWidth(64)
        self.tg_show_btn.clicked.connect(self._toggle_token_visibility)
        tl.addWidget(self.tg_token, 1)
        tl.addWidget(self.tg_show_btn)

        # Chat ID with Detect button
        chat_row = QWidget()
        cl = QHBoxLayout(chat_row)
        cl.setContentsMargins(0, 0, 0, 0)
        self.tg_chat_id = QLineEdit(str(data.get("chat_id") or ""))
        self.tg_chat_id.setPlaceholderText("e.g. 123456789")
        self.tg_detect_btn = QPushButton("Detect Chat ID")
        self.tg_detect_btn.clicked.connect(self._detect_chat_id)
        cl.addWidget(self.tg_chat_id, 1)
        cl.addWidget(self.tg_detect_btn)

        # Bidirectional send timing stepper (-300s to +3600s)
        self.tg_offset = _spin(
            -300, 3600, int(data.get("send_offset_seconds") or 0), " sec relative to break end"
        )
        self.tg_offset.setSingleStep(10)
        self.tg_offset_note = _note_label()

        # Main break-end message
        self.tg_message = _CompactTextEdit(
            data.get("message") or DEFAULTS["telegram_message"], height=72
        )
        self.tg_message.setPlaceholderText(DEFAULTS["telegram_message"])

        placeholders_note = _note_label(
            "Placeholders: {name}, {target} (e.g. 20 cards or 25 min), "
            "{sessions_done}, {cycle}, {cards_left}."
        )

        # Optional heads-up before break ends
        self.tg_heads_up = _spin(0, 300, int(data.get("heads_up_seconds") or 0), " sec before")
        self.tg_heads_up.setSingleStep(10)
        self.tg_heads_up.setSpecialValueText("Off")
        self.tg_heads_up_msg = QLineEdit(
            data.get("heads_up_message") or DEFAULTS["telegram_heads_up_message"]
        )
        self.tg_heads_up_msg.setPlaceholderText(DEFAULTS["telegram_heads_up_message"])
        self.tg_heads_up_msg.setCursorPosition(0)

        # Optional second reminder (nag) if user hasn't returned
        self.tg_nag = _spin(0, 60, int(data.get("nag_minutes") or 0), " min after break ends")
        self.tg_nag.setSpecialValueText("Off")
        self.tg_nag_msg = QLineEdit(
            data.get("nag_message") or DEFAULTS["telegram_nag_message"]
        )
        self.tg_nag_msg.setPlaceholderText(DEFAULTS["telegram_nag_message"])
        self.tg_nag_msg.setCursorPosition(0)

        # Test button and status label
        test_row = QWidget()
        test_lay = QHBoxLayout(test_row)
        test_lay.setContentsMargins(0, 4, 0, 0)
        self.tg_test_btn = QPushButton("Send test message")
        self.tg_test_btn.clicked.connect(self._send_test)
        self.tg_status = QLabel("")
        self.tg_status.setWordWrap(True)
        test_lay.addWidget(self.tg_test_btn)
        test_lay.addWidget(self.tg_status, 1)

        form.addRow("Bot name", self.bot_name)
        form.addRow("Bot token", token_row)
        form.addRow("Chat ID", chat_row)
        form.addRow("Send timing", self.tg_offset)
        form.addRow("", self.tg_offset_note)
        form.addRow("Break-end message", self.tg_message)
        form.addRow("", placeholders_note)
        form.addRow("Heads-up", self.tg_heads_up)
        form.addRow("Heads-up text", self.tg_heads_up_msg)
        form.addRow("Second reminder", self.tg_nag)
        form.addRow("Reminder text", self.tg_nag_msg)
        form.addRow("", test_row)

        outer.addWidget(_scrollable_tab(self.body), 1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)

        self.bot_enabled.toggled.connect(self._sync_ui)
        self.tg_offset.valueChanged.connect(self._sync_ui)
        self.tg_heads_up.valueChanged.connect(self._sync_ui)
        self.tg_nag.valueChanged.connect(self._sync_ui)
        self._sync_ui()

    def _toggle_token_visibility(self) -> None:
        if self.tg_token.echoMode() == QLineEdit.EchoMode.Password:
            self.tg_token.setEchoMode(QLineEdit.EchoMode.Normal)
            self.tg_show_btn.setText("Hide")
        else:
            self.tg_token.setEchoMode(QLineEdit.EchoMode.Password)
            self.tg_show_btn.setText("Show")

    def _sync_ui(self, *_args) -> None:
        on = self.bot_enabled.isChecked()
        self.body.setEnabled(on)
        self.tg_heads_up_msg.setEnabled(on and self.tg_heads_up.value() > 0)
        self.tg_nag_msg.setEnabled(on and self.tg_nag.value() > 0)
        v = self.tg_offset.value()
        if v == 0:
            self.tg_offset_note.setText("Sent right when the break ends (0 sec).")
        elif v < 0:
            self.tg_offset_note.setText(f"Sent {abs(v)} sec before the break ends.")
        else:
            self.tg_offset_note.setText(
                f"Sent +{v} sec after the break ends (only if you haven\u2019t resumed reviewing yet)."
            )

    def _detect_chat_id(self) -> None:
        token = self.tg_token.text().strip()
        if not token:
            self.tg_status.setText("Enter your Bot token first.")
            return
        self.tg_detect_btn.setEnabled(False)
        self.tg_status.setText("Checking recent messages…")

        def done(ok: bool, cid: str, info: str) -> None:
            if not self.isVisible():
                return
            self.tg_detect_btn.setEnabled(True)
            if ok and cid:
                self.tg_chat_id.setText(cid)
            self.tg_status.setText(info)

        tg.detect_chat_id_async(token, done)

    def _send_test(self) -> None:
        token = self.tg_token.text().strip()
        chat_id = self.tg_chat_id.text().strip()
        tmpl = self.tg_message.toPlainText().strip() or DEFAULTS["telegram_message"]
        if not token:
            self.tg_status.setText("Enter your Bot token first.")
            return
        if not chat_id:
            self.tg_status.setText("Enter or detect your Chat ID first.")
            return
        self.tg_test_btn.setEnabled(False)
        self.tg_status.setText("Sending…")
        ctx = self._get_context({"seconds_left": self.tg_heads_up.value() or 30, "nag_minutes": self.tg_nag.value()})
        text = tg.format_message(tmpl, ctx)

        def done(ok: bool, msg: str) -> None:
            if not self.isVisible():
                return
            self.tg_test_btn.setEnabled(True)
            self.tg_status.setText("Test message sent!" if ok else f"Error: {msg}")

        tg.send_message_async(token, chat_id, text, done)

    def bot_data(self, default_index: int = 1) -> dict:
        return _normalize_bot(
            {
                "name": self.bot_name.text().strip() or f"Bot {default_index}",
                "enabled": self.bot_enabled.isChecked(),
                "bot_token": self.tg_token.text().strip(),
                "chat_id": self.tg_chat_id.text().strip(),
                "send_offset_seconds": self.tg_offset.value(),
                "message": self.tg_message.toPlainText().strip() or DEFAULTS["telegram_message"],
                "heads_up_seconds": self.tg_heads_up.value(),
                "heads_up_message": self.tg_heads_up_msg.text().strip()
                or DEFAULTS["telegram_heads_up_message"],
                "nag_minutes": self.tg_nag.value(),
                "nag_message": self.tg_nag_msg.text().strip() or DEFAULTS["telegram_nag_message"],
            },
            default_index,
        )


QUIZ_TAB_INDEX = 4
LOG_TAB_INDEX = 8


class QuizProfileDialog(QDialog):
    """Modal editor for a single Quiz profile (name, enabled, language, prompt, and query)."""

    def __init__(
        self,
        profile: dict | None,
        existing_profiles: list[dict],
        index: int = 1,
        parent=None,
    ) -> None:
        super().__init__(parent or mw)
        self.setWindowTitle("Quiz Profile")
        self.setMinimumSize(540, 580)
        self.resize(580, 660)
        self._existing_profiles = [dict(p) for p in (existing_profiles or [])]
        data = quiz.normalize_quiz_profile(profile or {}, index)
        if profile is None or not str((profile or {}).get("id") or "").strip():
            used_ids = {str(p.get("id") or "") for p in self._existing_profiles}
            n = index
            while f"qp_{n}" in used_ids:
                n += 1
            data["id"] = f"qp_{n}"
            if not profile:
                data["name"] = f"Profile {n}"
        self._profile_id = data["id"]
        self._orig_id = data["id"] if profile is not None else None
        self._result: dict = data

        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 14, 16, 14)
        outer.setSpacing(10)

        self.profile_enabled = QCheckBox("Enable this quiz profile")
        self.profile_enabled.setChecked(bool(data.get("enabled", True)))
        outer.addWidget(self.profile_enabled)

        body = QWidget()
        form = _setup_form(body, margins=(4, 4, 4, 4))

        self.profile_name = QLineEdit(data.get("name") or f"Profile {index}")
        self.profile_name.setPlaceholderText("e.g. USMLE, Bioimmagini")
        form.addRow("Profile name", self.profile_name)

        form.addRow(_section_heading("Prompt & language", top_margin=6))

        self.profile_language = QComboBox()
        for label, val in quiz.QUIZ_LANGUAGES:
            self.profile_language.addItem(label, val)
        self.profile_language.setCurrentIndex(
            max(0, self.profile_language.findData(data.get("language") or "it"))
        )
        form.addRow("Quiz language", self.profile_language)

        prompt_txt = (data.get("prompt") or "").strip() or quiz.DEFAULT_QUIZ_PROMPT
        self.profile_prompt = _CompactTextEdit(prompt_txt, height=110)
        form.addRow("System prompt", self.profile_prompt)

        p_btn_row = QWidget()
        p_lay = QHBoxLayout(p_btn_row)
        p_lay.setContentsMargins(0, 0, 0, 0)
        self.restore_btn = QPushButton("Restore default prompt")
        self.restore_btn.clicked.connect(
            lambda: self.profile_prompt.setPlainText(quiz.DEFAULT_QUIZ_PROMPT)
        )
        p_lay.addWidget(self.restore_btn)
        p_lay.addStretch(1)
        form.addRow("", p_btn_row)
        form.addRow(
            _note_label(
                "Fixed rules stay at the top for prompt caching; selected note IDs, note text, "
                "and target question count (N/2 to N) are appended at the bottom."
            )
        )

        form.addRow(_section_heading("Deck & card filter", top_margin=6))

        self.profile_scope = QComboBox()
        self.profile_scope.addItem("All reviewed cards in session", "all")
        self.profile_scope.addItem("Custom Anki search query", "query")
        self.profile_scope.setCurrentIndex(
            max(0, self.profile_scope.findData(data.get("scope") or "all"))
        )
        form.addRow("Card pool", self.profile_scope)

        self.profile_query = QLineEdit(data.get("query") or "")
        self.profile_query.setPlaceholderText(
            'e.g. deck:Medicina::USMLE OR "deck:Patologia generale"'
        )
        form.addRow("Custom query", self.profile_query)

        self.query_status = _note_label("")
        form.addRow("", self.query_status)

        outer.addWidget(_scrollable_tab(body), 1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)

        self._check_timer = QTimer(self)
        self._check_timer.setSingleShot(True)
        self._check_timer.setInterval(1000)
        self._check_timer.timeout.connect(self._run_query_check)

        self.profile_scope.currentIndexChanged.connect(self._on_scope_or_enabled_changed)
        self.profile_enabled.toggled.connect(self._on_scope_or_enabled_changed)
        self.profile_query.textChanged.connect(self._on_query_text_changed)

        self._sync_query_field()
        self._run_query_check()

    def _sync_query_field(self) -> None:
        is_query = self.profile_scope.currentData() == "query"
        self.profile_query.setEnabled(is_query)

    def _on_scope_or_enabled_changed(self, *_args) -> None:
        self._sync_query_field()
        self._check_timer.stop()
        self._run_query_check()

    def _on_query_text_changed(self, *_args) -> None:
        if self.profile_scope.currentData() != "query":
            self._check_timer.stop()
            return
        self.query_status.setStyleSheet("")
        self.query_status.setText("Checking query…")
        self._check_timer.start()

    def _candidate_dict(self) -> dict:
        return quiz.normalize_quiz_profile(
            {
                "id": self._profile_id,
                "name": self.profile_name.text().strip() or "Profile",
                "enabled": self.profile_enabled.isChecked(),
                "language": self.profile_language.currentData() or "it",
                "prompt": self.profile_prompt.toPlainText().strip(),
                "scope": self.profile_scope.currentData() or "all",
                "query": self.profile_query.text().strip(),
            }
        )

    @staticmethod
    def _format_conflicts(conflicts: list[dict]) -> str:
        all_c = [c for c in conflicts if c.get("all_conflict")]
        if all_c:
            names = ", ".join(f"'{c['name']}'" for c in all_c[:3])
            return f"Cannot use 'All reviewed cards' while {names} is enabled."
        parts = [f"'{c['name']}' ({c['overlap']} notes)" for c in conflicts[:3]]
        more = f" (+{len(conflicts) - 3} more)" if len(conflicts) > 3 else ""
        return "Overlaps with " + ", ".join(parts) + more

    def _run_query_check(self) -> tuple[bool, str]:
        cand = self._candidate_dict()
        col = getattr(mw, "col", None)
        if col is None:
            self.query_status.setStyleSheet("")
            self.query_status.setText("Collection unavailable; query will be checked when open.")
            return True, ""
        try:
            count, conflicts = quiz.check_profile_overlaps(
                cand, self._existing_profiles, col.find_notes, exclude_id=self._orig_id
            )
        except Exception as err:
            msg = f"Invalid query: {err}"
            self.query_status.setStyleSheet("color: #c4705a;")
            self.query_status.setText(msg)
            return False, msg

        if conflicts:
            msg = self._format_conflicts(conflicts)
            if cand["scope"] == "query":
                msg = f"Matches {count} notes · {msg}"
            self.query_status.setStyleSheet("color: #c4705a;")
            self.query_status.setText(msg)
            return False, msg

        suffix = "No overlaps" if cand["enabled"] else "profile disabled"
        self.query_status.setStyleSheet("color: #4d8257;")
        self.query_status.setText(f"Matches {count} notes · {suffix}")
        return True, ""

    def _on_accept(self) -> None:
        self._check_timer.stop()
        ok, err_msg = self._run_query_check()
        if not ok:
            QMessageBox.warning(self, "Quiz profile conflict", err_msg)
            return
        self._result = self._candidate_dict()
        self.accept()

    def reject(self) -> None:
        self._check_timer.stop()
        super().reject()

    def closeEvent(self, event) -> None:
        self._check_timer.stop()
        super().closeEvent(event)

    def result_profile(self) -> dict:
        return dict(self._result)


class QuizEditDialog(QDialog):
    """Modal editor for modifying a single saved quiz item."""

    def __init__(self, item: dict, parent=None) -> None:
        super().__init__(parent or mw)
        self.setWindowTitle("Edit quiz")
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        form.setVerticalSpacing(8)
        lay.addLayout(form)

        self.q_edit = _CompactTextEdit(item.get("question") or "", height=88)
        form.addRow("Question", self.q_edit)

        opts = list(item.get("options") or [])
        while len(opts) < 5:
            opts.append("")
        self.opt_edits: list[QLineEdit] = []
        for idx in range(5):
            letter = chr(ord("A") + idx)
            ed = QLineEdit(opts[idx])
            self.opt_edits.append(ed)
            form.addRow(f"Option {letter}", ed)

        self.correct_combo = QComboBox()
        for idx in range(5):
            letter = chr(ord("A") + idx)
            self.correct_combo.addItem(letter, idx)
        self.correct_combo.setCurrentIndex(max(0, min(4, int(item.get("correct_index") or 0))))
        form.addRow("Correct answer", self.correct_combo)

        self.exp_edit = _CompactTextEdit(item.get("explanation") or "", height=88)
        form.addRow("Explanation", self.exp_edit)

        nids_str = ", ".join(str(n) for n in (item.get("note_ids") or []))
        self.nids_edit = QLineEdit(nids_str)
        self.nids_edit.setPlaceholderText("Comma-separated Anki Note IDs")
        form.addRow("Note IDs", self.nids_edit)

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def values(self) -> dict:
        nids: list[int] = []
        for part in self.nids_edit.text().split(","):
            s = part.strip()
            if s.isdigit():
                v = int(s)
                if v not in nids:
                    nids.append(v)
        return {
            "question": self.q_edit.toPlainText().strip(),
            "options": [e.text().strip() for e in self.opt_edits],
            "correct_index": int(self.correct_combo.currentData() or 0),
            "explanation": self.exp_edit.toPlainText().strip(),
            "note_ids": nids,
        }


_open_quiz_review_dialogs: list["QuizReviewDialog"] = []


def _register_review_dialog(dlg: "QuizReviewDialog") -> None:
    if dlg not in _open_quiz_review_dialogs:
        _open_quiz_review_dialogs.append(dlg)
    dlg.finished.connect(
        lambda _res=0, d=dlg: _open_quiz_review_dialogs.remove(d)
        if d in _open_quiz_review_dialogs
        else None
    )


def _refresh_open_review_dialogs() -> None:
    for dlg in list(_open_quiz_review_dialogs):
        try:
            dlg._push()
        except Exception:
            pass


class QuizReviewDialog(QDialog):
    """Floating quiz review window reusing the Qbank quiz panel outside breaks."""

    _PANEL_HTML = """
    <div id="sp-review-wrap">
      <div class="sp-b-quiz" id="sp-quiz-panel" aria-live="polite">
        <div class="sp-q-head">
          <div class="sp-q-meta">
            <span id="sp-q-counter">Quiz</span>
            <span id="sp-q-more-badge">Adding new…</span>
          </div>
          <div class="sp-q-head-actions">
            <span class="sp-q-icon-btn" role="button" id="sp-q-reset" data-local="quizreset" title="Reset this quiz to unanswered">
              <svg viewBox="0 0 16 16"><path d="M3.4 6.2H11a2.8 2.8 0 1 1 0 5.6H6.2"/><path d="M5.6 3.8 3.2 6.2l2.4 2.4"/></svg>
            </span>
            <span class="sp-q-icon-btn" role="button" id="sp-q-regen" data-local="quizdelregenopen" title="Delete &amp; regenerate this question with AI">
              <svg viewBox="0 0 16 16"><path d="M8 2.2l1.2 3.4 3.4 1.2-3.4 1.2L8 11.4 6.8 8 3.4 6.8l3.4-1.2z"/><path d="M12.4 10.2l.5 1.4 1.4.5-1.4.5-.5 1.4-.5-1.4-1.4-.5 1.4-.5z"/></svg>
            </span>
            <span class="sp-q-icon-btn sp-q-del-btn" role="button" id="sp-q-del" data-local="quizdelask" title="Delete this quiz permanently">
              <svg viewBox="0 0 16 16"><path d="M3.2 4.4h9.6M6 4.4V3.1h4v1.3M4.8 4.4l.6 8.3h5.2l.6-8.3"/></svg>
            </span>
            <span class="sp-q-icon-btn" role="button" id="sp-q-close" data-local="close" title="Close quiz review window">
              <svg viewBox="0 0 16 16"><path d="M4.2 4.2l7.6 7.6M11.8 4.2l-7.6 7.6"/></svg>
            </span>
          </div>
        </div>

        <div id="sp-q-del-confirm">
          <span>Remove this quiz?</span>
          <div class="sp-q-del-actions">
            <span class="sp-q-pill-btn" role="button" data-local="quizdelcancel">Cancel</span>
            <span class="sp-q-pill-btn sp-q-accent" role="button" id="sp-q-del-regen-btn" data-local="quizdelregenopen">Delete &amp; Regenerate…</span>
            <span class="sp-q-pill-btn sp-q-danger" role="button" data-local="quizdelconfirm">Delete</span>
          </div>
        </div>

        <div id="sp-q-regen-modal" role="dialog" aria-modal="true" aria-labelledby="sp-q-regen-title">
          <div class="sp-q-regen-card">
            <div class="sp-q-regen-head">
              <div id="sp-q-regen-title">Delete &amp; regenerate question</div>
              <div class="sp-q-regen-sub">Only the flashcard(s) linked to this question will be sent to the AI.</div>
            </div>
            <div class="sp-q-regen-chips">
              <span class="sp-q-regen-chip" role="button" data-local="quizregenchip" data-instruction="The correct answer or its keyword is revealed in the stem (word repeat / giveaway). Hide it and require clinical inference.">Answer in stem</span>
              <span class="sp-q-regen-chip" role="button" data-local="quizregenchip" data-instruction="Too easy / 1st-order recall. Require 2-step clinical reasoning.">Too easy</span>
              <span class="sp-q-regen-chip" role="button" data-local="quizregenchip" data-instruction="Distractors are weak or implausible. Write 5 realistic, homogeneous differentials.">Weak distractors</span>
              <span class="sp-q-regen-chip" role="button" data-local="quizregenchip" data-instruction="Ambiguous or medically inaccurate relative to the source note. Make the single best answer clear and accurate.">Ambiguous / inaccurate</span>
              <span class="sp-q-regen-chip" role="button" data-local="quizregenchip" data-instruction="Test a different clinical scenario, mechanism, or management angle from the source note(s).">Different angle</span>
            </div>
            <textarea id="sp-q-regen-comment" rows="3" placeholder="Optional instructions for the AI (e.g. don't mention the echo finding, ask about the downstream mechanism)…"></textarea>
            <div class="sp-q-regen-actions">
              <span class="sp-q-nav-btn" role="button" data-local="quizdelregencancel">Cancel</span>
              <span class="sp-q-nav-btn sp-q-primary" role="button" data-local="quizdelregensubmit">Delete &amp; Regenerate</span>
            </div>
          </div>
        </div>

        <div id="sp-q-skeleton">
          <div class="sp-skel sp-skel-title"></div>
          <div class="sp-skel sp-skel-line"></div>
          <div class="sp-skel sp-skel-line"></div>
          <div class="sp-skel sp-skel-line sp-short"></div>
          <div class="sp-skel sp-skel-opt"></div>
          <div class="sp-skel sp-skel-opt"></div>
          <div class="sp-skel sp-skel-opt"></div>
          <div class="sp-skel sp-skel-opt"></div>
          <div class="sp-skel sp-skel-opt"></div>
        </div>

        <div id="sp-q-error"></div>

        <div id="sp-q-body">
          <div id="sp-q-stem"></div>
          <div id="sp-q-options"></div>
          <div id="sp-q-feedback">
            <div id="sp-q-verdict"></div>
            <div id="sp-q-explanation"></div>
            <div id="sp-q-notes"></div>
          </div>
          <div class="sp-q-foot">
            <span class="sp-q-nav-btn" role="button" id="sp-q-prev" data-local="prev">Previous</span>
            <span class="sp-q-nav-btn sp-q-primary" role="button" id="sp-q-next" data-local="next">Next</span>
          </div>
        </div>

        <div id="sp-q-done">
          <div class="sp-q-done-icon">
            <svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M8.5 12.4l2.4 2.4 4.8-5.1"/></svg>
          </div>
          <div class="sp-q-done-title">Review complete!</div>
          <div id="sp-q-done-score"></div>
          <div class="sp-q-done-actions">
            <span class="sp-q-nav-btn" role="button" data-local="prev">Review answers</span>
            <span class="sp-q-nav-btn sp-q-primary" role="button" data-local="close">Done</span>
          </div>
        </div>
      </div>
    </div>
    """

    _REVIEW_JS = r"""
    (function () {
      var st = null;
      var pendingDelId = "";
      var regenModalId = "";
      var focusedOpt = -1;
      var focusedQuizId = "";
      var $ = function (id) { return document.getElementById(id); };
      function send(cmd) { if (typeof pycmd === "function") pycmd("spreview:" + cmd); }

      function applyOptFocus() {
        var host = $("sp-q-options");
        if (!host) return;
        var btns = host.querySelectorAll(".sp-q-opt");
        for (var i = 0; i < btns.length; i++) {
          var on = (i === focusedOpt);
          btns[i].classList.toggle("sp-q-kb-focus", on);
          if (on && btns[i].scrollIntoView) {
            try { btns[i].scrollIntoView({ block: "nearest" }); } catch (_e) {}
          }
        }
      }

      function confirmOpt() {
        if (!st || st.loading || st.regenerating || st.completed || regenModalId) return false;
        var cur = st.current;
        if (!cur || cur.chosen != null || focusedOpt < 0) return false;
        var opts = Array.isArray(cur.options) ? cur.options : [];
        if (focusedOpt >= opts.length) return false;
        var pick = focusedOpt;
        focusedOpt = -1;
        applyOptFocus();
        send("answer:" + cur.id + ":" + pick);
        return true;
      }

      function closeRegen() {
        regenModalId = "";
        var m = $("sp-q-regen-modal");
        if (m) m.classList.remove("sp-open");
        var ta = $("sp-q-regen-comment");
        if (ta) ta.value = "";
        var ch = document.querySelectorAll(".sp-q-regen-chip.sp-on");
        for (var i = 0; i < ch.length; i++) ch[i].classList.remove("sp-on");
      }

      function submitRegen() {
        if (!regenModalId) return;
        var qid = regenModalId;
        var parts = [];
        var ch = document.querySelectorAll(".sp-q-regen-chip.sp-on");
        for (var i = 0; i < ch.length; i++) {
          var inst = (ch[i].dataset.instruction || ch[i].textContent || "").trim();
          if (inst) parts.push("- " + inst);
        }
        var ta = $("sp-q-regen-comment");
        if (ta && ta.value.trim()) parts.push(ta.value.trim());
        closeRegen();
        send("delregen:" + qid + ":" + encodeURIComponent(parts.join("\n")));
      }

      function render(q) {
        st = q;
        var root = $("sp-root");
        if (root) {
          root.classList.toggle("sp-night", !!(q && q.night));
          root.style.setProperty("--sp-zoom", String((q && q.break_zoom) || 1));
        }
        if (!q) return;

        var skel = $("sp-q-skeleton"), errBox = $("sp-q-error"), body = $("sp-q-body"),
            doneBox = $("sp-q-done"), counter = $("sp-q-counter"),
            moreBadge = $("sp-q-more-badge"), resetBtn = $("sp-q-reset"),
            regenBtn = $("sp-q-regen"), delBtn = $("sp-q-del"),
            delConfirm = $("sp-q-del-confirm"), delRegenBtn = $("sp-q-del-regen-btn");

        if (moreBadge) moreBadge.style.display = q.loading_more ? "inline-block" : "none";
        skel.style.display = "none";
        errBox.style.display = "none";
        body.style.display = "none";
        doneBox.style.display = "none";

        var cur = q.current;
        if (!cur || pendingDelId !== cur.id) pendingDelId = "";
        if (!cur || cur.id !== focusedQuizId || cur.chosen != null) {
          focusedOpt = -1;
          focusedQuizId = cur ? String(cur.id || "") : "";
        }
        if (regenModalId && (!cur || cur.id !== regenModalId || q.loading || q.regenerating || q.completed)) {
          closeRegen();
        }
        if (resetBtn) resetBtn.style.display = (cur && !q.loading && !q.regenerating && !q.completed) ? "inline-flex" : "none";
        if (regenBtn) regenBtn.style.display = (cur && cur.can_regen && !q.loading && !q.regenerating && !q.completed) ? "inline-flex" : "none";
        if (delBtn) delBtn.style.display = (cur && !q.loading && !q.regenerating && !q.completed) ? "inline-flex" : "none";
        if (delRegenBtn) delRegenBtn.style.display = (cur && cur.can_regen) ? "inline-block" : "none";
        if (delConfirm) delConfirm.style.display = (pendingDelId && cur && pendingDelId === cur.id && !q.regenerating) ? "flex" : "none";

        if (q.regenerating) { counter.textContent = "Regenerating question\u2026"; skel.style.display = "block"; return; }
        if (q.loading) { counter.textContent = "Generating Qbank quiz\u2026"; skel.style.display = "block"; return; }
        if (q.completed) {
          counter.textContent = "Complete \u00b7 " + q.correct_count + "/" + q.total;
          var pct = q.total > 0 ? Math.round((100 * q.correct_count) / q.total) : 0;
          $("sp-q-done-score").textContent = "You answered " + q.correct_count + " of " + q.total + " correctly (" + pct + "%).";
          doneBox.style.display = "block";
          return;
        }
        if (q.error && !cur) { counter.textContent = "Quiz Review"; errBox.textContent = q.error; errBox.style.display = "block"; return; }
        if (!cur) return;

        counter.textContent = "Question " + (q.index + 1) + " of " + q.total +
          (q.answered_count ? " \u00b7 Score " + q.correct_count + "/" + q.answered_count : "");
        $("sp-q-stem").textContent = cur.question || "";

        var optHost = $("sp-q-options");
        optHost.innerHTML = "";
        var opts = Array.isArray(cur.options) ? cur.options : [];
        var answered = cur.chosen != null;
        for (var idx = 0; idx < opts.length; idx++) {
          var btn = document.createElement("button");
          btn.type = "button";
          btn.className = "sp-q-opt";
          btn.dataset.local = "opt";
          btn.dataset.quizId = cur.id;
          btn.dataset.optIdx = String(idx);
          if (answered) {
            btn.classList.add("sp-q-locked");
            if (idx === cur.correct_index) btn.classList.add("sp-q-correct");
            else if (idx === cur.chosen) btn.classList.add("sp-q-wrong");
            else btn.classList.add("sp-q-dim");
          }
          var letter = document.createElement("span");
          letter.className = "sp-q-letter";
          letter.textContent = String.fromCharCode(65 + idx);
          var txt = document.createElement("span");
          txt.textContent = opts[idx];
          btn.appendChild(letter);
          btn.appendChild(txt);
          optHost.appendChild(btn);
        }

        var fbBox = $("sp-q-feedback");
        if (answered) {
          fbBox.style.display = "block";
          var isOk = cur.chosen === cur.correct_index;
          var verdictEl = $("sp-q-verdict");
          verdictEl.textContent = isOk ? "Correct" : "Incorrect";
          verdictEl.className = isOk ? "sp-v-ok" : "sp-v-bad";
          $("sp-q-explanation").textContent = cur.explanation || "";
          var notesHost = $("sp-q-notes");
          notesHost.innerHTML = "";
          var nids = Array.isArray(cur.note_ids) ? cur.note_ids : [];
          for (var ni = 0; ni < nids.length; ni++) {
            var pill = document.createElement("span");
            pill.className = "sp-q-note-pill";
            pill.setAttribute("role", "button");
            pill.dataset.local = "note";
            pill.dataset.nid = String(nids[ni]);
            pill.textContent = "Note #" + (ni + 1);
            pill.title = "Open linked flashcard in Anki Browser";
            notesHost.appendChild(pill);
          }
        } else {
          fbBox.style.display = "none";
        }
        $("sp-q-prev").classList.toggle("sp-off", q.index <= 0);
        $("sp-q-next").textContent = (q.index + 1 >= q.total) ? "Finish" : "Next";
        body.style.display = "block";
      }

      document.addEventListener("click", function (e) {
        var modal = $("sp-q-regen-modal");
        if (regenModalId && modal && e.target === modal) { closeRegen(); return; }
        var el = e.target.closest("[data-local]");
        if (!el) return;
        var act = el.dataset.local;
        if (act === "opt") { if (!el.classList.contains("sp-q-locked")) send("answer:" + el.dataset.quizId + ":" + el.dataset.optIdx); }
        else if (act === "quizreset") { if (st && st.current) { pendingDelId = ""; focusedOpt = -1; send("reset:" + st.current.id); } }
        else if (act === "prev") send("prev");
        else if (act === "next") send("next");
        else if (act === "close") send("close");
        else if (act === "note") send("note:" + el.dataset.nid);
        else if (act === "quizdelask") { if (st && st.current) { pendingDelId = st.current.id; render(st); } }
        else if (act === "quizdelcancel") { pendingDelId = ""; if (st) render(st); }
        else if (act === "quizdelconfirm") { if (pendingDelId) { var id = pendingDelId; pendingDelId = ""; send("delete:" + id); } }
        else if (act === "quizdelregenopen") {
          if (st && st.current) {
            pendingDelId = "";
            regenModalId = st.current.id;
            var ta = $("sp-q-regen-comment"); if (ta) ta.value = "";
            var ch = document.querySelectorAll(".sp-q-regen-chip.sp-on");
            for (var i = 0; i < ch.length; i++) ch[i].classList.remove("sp-on");
            if (modal) modal.classList.add("sp-open");
            render(st);
            setTimeout(function () { if (ta) ta.focus(); }, 0);
          }
        }
        else if (act === "quizregenchip") el.classList.toggle("sp-on");
        else if (act === "quizdelregencancel") closeRegen();
        else if (act === "quizdelregensubmit") submitRegen();
      });

      window.addEventListener("keydown", function (e) {
        if (e.target && (e.target.tagName === "TEXTAREA" || e.target.tagName === "INPUT")) {
          if (e.key === "Escape") { e.preventDefault(); closeRegen(); }
          else if ((e.metaKey || e.ctrlKey) && e.key === "Enter") { e.preventDefault(); submitRegen(); }
          return;
        }
        if (regenModalId && e.key === "Escape") { e.preventDefault(); closeRegen(); return; }
        if (!regenModalId && st && !e.metaKey && !e.ctrlKey && !e.altKey) {
          var qCur = st.current;
          var qOpts = (qCur && Array.isArray(qCur.options)) ? qCur.options : [];
          if (e.key === "ArrowDown" && !st.loading && !st.regenerating && !st.completed) {
            e.preventDefault();
            if (qCur && qCur.chosen == null && qOpts.length > 0) {
              focusedOpt = (focusedOpt < 0) ? 0 : Math.min(qOpts.length - 1, focusedOpt + 1);
              applyOptFocus();
            }
            return;
          }
          if (e.key === "ArrowUp" && !st.loading && !st.regenerating && !st.completed) {
            e.preventDefault();
            if (qCur && qCur.chosen == null && qOpts.length > 0) {
              focusedOpt = (focusedOpt < 0) ? (qOpts.length - 1) : Math.max(0, focusedOpt - 1);
              applyOptFocus();
            }
            return;
          }
          if (e.key === "Enter" && !e.repeat) {
            e.preventDefault();
            confirmOpt();
            return;
          }
          if (e.key === "ArrowLeft" && !e.repeat && !st.loading && !st.regenerating) {
            e.preventDefault();
            send("prev");
            return;
          }
          if (e.key === "ArrowRight" && !e.repeat && !st.loading && !st.regenerating && !st.completed) {
            e.preventDefault();
            send("next");
            return;
          }
        }
        if ((e.key === " " || e.code === "Space") && st && !st.loading && !st.completed && st.current && st.current.chosen != null) {
          e.preventDefault();
          send("next");
        }
      });

      window.SteadyReview = { render: render };
    })();
    """

    def __init__(self, parent=None, title: str = "Steady Pomodoro — Quiz Review", on_change=None) -> None:
        super().__init__(parent or mw)
        self.setWindowTitle(title)
        self.setMinimumSize(560, 460)
        self.resize(760, 620)
        self.items: list[dict] = []
        self.index: int = 0
        self.answers: dict[str, int] = {}
        self.completed: bool = False
        self.loading: bool = False
        self.loading_more: bool = False
        self.regenerating_id: str = ""
        self.error: str = ""
        self._gen_id: int = 0
        self._on_change = on_change
        self._page_ready = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        if AnkiWebView is not None:
            self._web = AnkiWebView(self)
            self._web.set_bridge_command(self._on_bridge_cmd, self)
            if hasattr(self._web, "loadFinished"):
                self._web.loadFinished.connect(self._on_web_loaded)
            lay.addWidget(self._web, 1)
            night_cls = " sp-night" if night_mode() else ""
            bg = "#222427" if night_mode() else "#f8f9fa"
            html_doc = (
                "<!DOCTYPE html><html><head><meta charset='utf-8'>"
                f"<style>{CSS}"
                f"html, body {{ margin: 0; padding: 0; height: 100%; background: {bg}; }}"
                "#sp-root { min-height: 100%; display: flex; align-items: stretch; justify-content: center; padding: 14px; box-sizing: border-box; }"
                "#sp-review-wrap { width: 100%; max-width: 720px; display: flex; flex-direction: column; zoom: var(--sp-zoom, 1); }"
                "#sp-review-wrap .sp-b-quiz { display: flex; flex-direction: column; width: 100%; }"
                "#sp-review-wrap #sp-quiz-panel { max-height: calc((100vh - 28px) / var(--sp-zoom, 1)); animation: none; }"
                f"</style></head><body><div id='sp-root' class='{night_cls}'>"
                f"{self._PANEL_HTML}</div><script>{self._REVIEW_JS}</script></body></html>"
            )
            self._web.setHtml(html_doc)
        else:
            self._web = None
            self._fallback_lbl = QLabel("Quiz Review")
            self._fallback_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lay.addWidget(self._fallback_lbl, 1)

    @classmethod
    def from_selected_quizzes(cls, items: list[dict], parent=None, on_change=None) -> "QuizReviewDialog":
        dlg = cls(parent=parent, title=f"Steady Pomodoro — Quiz Review ({len(items)})", on_change=on_change)
        presented = [quiz.shuffle_quiz_options(dict(q)) for q in (items or [])]
        dlg.items = quiz.shuffle_quizzes(presented)
        dlg._push()
        return dlg

    @classmethod
    def from_note_ids(
        cls,
        note_ids: list[int],
        title_label: str = "",
        parent=None,
        on_change=None,
    ) -> "QuizReviewDialog":
        title = f"Steady Pomodoro — Quiz Review ({title_label})" if title_label else "Steady Pomodoro — Quiz Review"
        dlg = cls(parent=parent, title=title, on_change=on_change)
        dlg.start_for_notes(note_ids)
        return dlg

    def start_for_notes(self, note_ids: list[int]) -> None:
        c = conf()
        profiles = quiz.get_quiz_profiles(c)
        enabled_profiles = [p for p in profiles if p.get("enabled", True)]
        if not enabled_profiles:
            self.error = "No active quiz profiles. Add or enable one in Settings → Quiz."
            self._push()
            return
        col = getattr(mw, "col", None)
        try:
            groups = pomo._partition_notes_cached(note_ids, enabled_profiles)
        except Exception as err:
            self.error = f"Invalid filter query: {err}"
            self._push()
            return
        if not note_ids or not groups:
            self.error = "No flashcards in this selection match your active Quiz profile(s)."
            self._push()
            return

        all_recycled: list[dict] = []
        seen_ids: set[str] = set()
        tasks: list[tuple[dict, list[dict], int, int]] = []
        for prof, group_nids in groups:
            rec_g, uncov_g, min_g, max_g = pomo.quiz_bank.plan_quiz_session(group_nids, force_new=False)
            for item in rec_g:
                qid = str(item.get("id") or "")
                if qid not in seen_ids:
                    seen_ids.add(qid)
                    all_recycled.append(item)
            notes_g: list[dict] = []
            if uncov_g and col is not None:
                for nid in uncov_g:
                    try:
                        note = col.get_note(int(nid))
                        pl = quiz.extract_note_payload(note)
                        if pl:
                            notes_g.append(pl)
                    except Exception:
                        continue
            if notes_g and max_g > 0:
                tasks.append((prof, notes_g, min(min_g, len(notes_g)), min(max_g, len(notes_g))))

        self._gen_id += 1
        gen_id = self._gen_id
        self.error = ""
        self.answers = {}
        self.completed = False
        self.index = 0
        self.items = quiz.shuffle_quizzes([quiz.shuffle_quiz_options(q) for q in all_recycled])
        if not tasks:
            self.loading = False
            self.loading_more = False
            if not self.items:
                self.error = "Could not extract note content for quiz generation."
            self._push()
            return

        self.loading = len(all_recycled) == 0
        self.loading_more = len(all_recycled) > 0
        self._push()

        preset = str(c.get("quiz_llm_preset") or "openrouter")
        base_url = str(c.get("quiz_llm_base_url") or "")
        api_key = str(c.get("quiz_llm_api_key") or "")
        model = str(c.get("quiz_llm_model") or "")
        structured = bool(c.get("quiz_llm_structured_output"))
        critique_pass = bool(c.get("quiz_critique_enabled", False))

        def _run_task(task: tuple[dict, list[dict], int, int]) -> list[dict]:
            prof, nlist, lo, hi = task
            res = quiz.generate_quizzes_for_notes(
                nlist, lo, hi,
                base_url=base_url, api_key=api_key, model=model,
                base_prompt=str(prof.get("prompt") or ""),
                language=str(prof.get("language") or "it"),
                preset=preset, structured_output=structured, critique_pass=critique_pass,
            )
            for item in res:
                item["profile_id"] = prof["id"]
            return res

        def worker() -> None:
            generated: list[dict] = []
            errs: list[str] = []
            if len(tasks) == 1:
                try:
                    generated.extend(_run_task(tasks[0]))
                except Exception as exc:
                    errs.append(str(exc))
            else:
                with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, len(tasks))) as pool:
                    fut_map = {pool.submit(_run_task, t): t[0]["name"] for t in tasks}
                    for fut in concurrent.futures.as_completed(fut_map):
                        try:
                            generated.extend(fut.result())
                        except Exception as exc:
                            errs.append(f"{fut_map[fut]}: {exc}")

            err_msg = "; ".join(errs)

            def finish() -> None:
                self._on_batch_generated(gen_id, generated, err_msg)

            _run_on_main(finish)

        threading.Thread(target=worker, daemon=True).start()

    def _on_batch_generated(self, gen_id: int, generated: list[dict], err_msg: str) -> None:
        saved = pomo.quiz_bank.add_items(generated) if generated else []
        if saved:
            self._notify_change()
        if gen_id != self._gen_id:
            return
        self.loading = False
        self.loading_more = False
        if saved:
            new_items = quiz.shuffle_quizzes(saved)
            if self.items:
                keep = max(0, min(len(self.items), self.index + 1))
                tail = self.items[keep:] + new_items
                self.items = self.items[:keep] + quiz.shuffle_quizzes(tail)
            else:
                self.items = new_items
        if err_msg:
            if not self.items:
                self.error = err_msg
            else:
                tooltip(f"Could not generate additional quizzes: {err_msg}", period=2800)
        elif not saved and not self.items:
            self.error = "No quizzes were returned by the model."
        self._push()

    def _notify_change(self) -> None:
        if callable(self._on_change):
            try:
                self._on_change()
            except Exception:
                pass

    def _on_web_loaded(self, _ok: bool = True) -> None:
        self._page_ready = True
        self._push()

    def state_payload(self) -> dict:
        idx = max(0, min(self.index, max(0, len(self.items) - 1)))
        cur = self.items[idx] if self.items else None
        ans_cnt = sum(1 for q in self.items if q["id"] in self.answers)
        ok_cnt = sum(
            1 for q in self.items if q["id"] in self.answers and self.answers[q["id"]] == int(q["correct_index"])
        )
        cur_pl = None
        if cur is not None:
            chosen = self.answers.get(cur["id"])
            cur_pl = {
                "id": cur["id"],
                "question": cur["question"],
                "options": cur["options"],
                "correct_index": int(cur["correct_index"]),
                "chosen": chosen,
                "explanation": cur["explanation"] if chosen is not None else "",
                "note_ids": cur["note_ids"] if chosen is not None else [],
                "can_regen": bool(cur.get("note_ids")),
            }
        return {
            "night": night_mode(),
            "break_zoom": round(max(0.6, min(2.0, float(conf().get("break_zoom", 1.0) or 1.0))), 2),
            "loading": self.loading,
            "loading_more": self.loading_more,
            "regenerating": bool(self.regenerating_id and cur is not None and cur["id"] == self.regenerating_id),
            "error": self.error,
            "index": idx,
            "total": len(self.items),
            "answered_count": ans_cnt,
            "correct_count": ok_cnt,
            "completed": self.completed,
            "current": cur_pl,
        }

    def _push(self) -> None:
        if self._web is not None and self._page_ready:
            self._web.eval(f"window.SteadyReview && SteadyReview.render({json.dumps(self.state_payload())})")

    def answer_quiz(self, quiz_id: str, opt_idx: int) -> None:
        for item in self.items:
            if item["id"] == quiz_id:
                if quiz_id in self.answers:
                    return
                idx = max(0, min(len(item["options"]) - 1, int(opt_idx)))
                self.answers[quiz_id] = idx
                is_ok = idx == int(item["correct_index"])
                item["status"] = "correct" if is_ok else "wrong"
                pomo.quiz_bank.mark_answered(quiz_id, is_ok)
                self._notify_change()
                self._push()
                return

    def next_quiz(self) -> None:
        if not self.items:
            return
        if self.index + 1 < len(self.items):
            self.index += 1
        else:
            self.completed = True
        self._push()

    def prev_quiz(self) -> None:
        if self.completed:
            self.completed = False
            self.index = max(0, len(self.items) - 1)
            self._push()
            return
        if self.index > 0:
            self.index -= 1
            self._push()

    def delete_quiz(self, quiz_id: str) -> None:
        pomo.quiz_bank.delete_items([quiz_id])
        self.items = [q for q in self.items if q["id"] != quiz_id]
        self.answers.pop(quiz_id, None)
        if not self.items and not self.loading:
            self.error = "All quizzes in this session were deleted."
        elif self.index >= len(self.items):
            self.completed = True
            self.index = max(0, len(self.items) - 1)
        self._notify_change()
        self._push()

    def reset_quiz(self, quiz_id: str) -> None:
        if not quiz_id:
            return
        pomo.quiz_bank.reset_items([quiz_id])
        self.answers.pop(quiz_id, None)
        for idx, q in enumerate(self.items):
            if q["id"] == quiz_id:
                updated = dict(q)
                updated["status"] = "unanswered"
                self.items[idx] = quiz.shuffle_quiz_options(updated)
                break
        self._notify_change()
        self._push()

    def delete_and_regenerate_quiz(self, quiz_id: str, feedback: str = "") -> None:
        if self.regenerating_id:
            return
        target = next((q for q in self.items if q["id"] == quiz_id), None)
        if target is None:
            return
        col = getattr(mw, "col", None)
        source_notes: list[dict] = []
        if col is not None:
            for nid in target.get("note_ids") or []:
                try:
                    note = col.get_note(int(nid))
                    pl = quiz.extract_note_payload(note)
                    if pl:
                        source_notes.append(pl)
                except Exception:
                    continue
        if not source_notes:
            tooltip("No linked flashcards found for this question.", period=3000)
            self._push()
            return

        c = conf()
        prof = pomo._resolve_profile_for_quiz(target, c)
        preset = str(c.get("quiz_llm_preset") or "openrouter")
        base_url = str(c.get("quiz_llm_base_url") or "")
        api_key = str(c.get("quiz_llm_api_key") or "")
        model = str(c.get("quiz_llm_model") or "")
        structured = bool(c.get("quiz_llm_structured_output"))
        critique_pass = bool(c.get("quiz_critique_enabled", False))

        self.regenerating_id = quiz_id
        gen_id = self._gen_id
        target_copy = dict(target)
        prof_id = prof["id"]
        prof_prompt = str(prof.get("prompt") or "")
        prof_lang = str(prof.get("language") or "it")
        self._push()

        def worker() -> None:
            new_item: dict | None = None
            err_msg = ""
            try:
                new_item = quiz.regenerate_single_quiz(
                    source_notes, target_copy, feedback=feedback,
                    base_url=base_url, api_key=api_key, model=model,
                    base_prompt=prof_prompt, language=prof_lang,
                    preset=preset, structured_output=structured, critique_pass=critique_pass,
                )
            except Exception as exc:
                err_msg = str(exc)

            def finish() -> None:
                self._on_single_regenerated(gen_id, quiz_id, prof_id, new_item, err_msg)

            _run_on_main(finish)

        threading.Thread(target=worker, daemon=True).start()

    def _on_single_regenerated(
        self, gen_id: int, old_id: str, profile_id: str, new_item: dict | None, err_msg: str
    ) -> None:
        if self.regenerating_id == old_id:
            self.regenerating_id = ""
        if gen_id != self._gen_id:
            return
        if err_msg or not new_item:
            tooltip(f"Could not regenerate question: {err_msg or 'No question returned'}", period=3500)
            self._push()
            return
        new_item["profile_id"] = profile_id
        pomo.quiz_bank.delete_items([old_id])
        saved = pomo.quiz_bank.add_items([new_item])
        if saved:
            repl = saved[0]
            self.answers.pop(old_id, None)
            for idx, q in enumerate(self.items):
                if q["id"] == old_id:
                    self.items[idx] = repl
                    break
        self._notify_change()
        self._push()

    def _on_bridge_cmd(self, message: str):
        if not isinstance(message, str) or not message.startswith("spreview:"):
            return None
        if message.startswith("spreview:delregen:"):
            raw_parts = message.split(":", 3)
            qid = raw_parts[2] if len(raw_parts) > 2 else ""
            fb = urllib.parse.unquote(raw_parts[3]) if len(raw_parts) > 3 else ""
            if qid:
                QTimer.singleShot(0, lambda q=qid, f=fb: self.delete_and_regenerate_quiz(q, f))
            return None
        parts = message.split(":")
        cmd = parts[1] if len(parts) > 1 else ""
        if cmd == "answer" and len(parts) >= 4:
            qid = parts[2]
            try:
                opt_idx = int(parts[3])
            except ValueError:
                return None
            QTimer.singleShot(0, lambda q=qid, i=opt_idx: self.answer_quiz(q, i))
        elif cmd == "delete" and len(parts) >= 3:
            qid = parts[2]
            QTimer.singleShot(0, lambda q=qid: self.delete_quiz(q))
        elif cmd == "reset" and len(parts) >= 3:
            qid = parts[2]
            QTimer.singleShot(0, lambda q=qid: self.reset_quiz(q))
        elif cmd == "note" and len(parts) >= 3:
            try:
                nid = int(parts[2])
            except ValueError:
                return None
            QTimer.singleShot(0, lambda n=nid: pomo.open_quiz_note(n))
        elif cmd == "next":
            QTimer.singleShot(0, self.next_quiz)
        elif cmd == "prev":
            QTimer.singleShot(0, self.prev_quiz)
        elif cmd == "close":
            QTimer.singleShot(0, self.close)
        return None


class QuizBankDialog(QDialog):
    """Manage saved quizzes: filter by status/search/notes, edit, reset, delete, or review selected."""

    def __init__(
        self,
        parent=None,
        *,
        note_ids_filter: set[int] | None = None,
        filter_label: str = "",
    ) -> None:
        super().__init__(parent or mw)
        self.setWindowTitle("Steady Pomodoro — Quiz Bank")
        self.setMinimumSize(680, 480)
        self.resize(740, 560)
        self._note_ids_filter: set[int] | None = (
            {int(x) for x in note_ids_filter} if note_ids_filter is not None else None
        )
        self._ext_filter_label = str(filter_label or "").strip()

        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 14, 16, 14)
        outer.setSpacing(10)

        self.ext_filter_bar = QWidget()
        ef_lay = QHBoxLayout(self.ext_filter_bar)
        ef_lay.setContentsMargins(0, 0, 0, 0)
        ef_lay.setSpacing(8)
        self.ext_filter_lbl = _note_label()
        self.ext_filter_clear_btn = QPushButton("Clear day/session filter")
        self.ext_filter_clear_btn.clicked.connect(self._clear_note_filter)
        ef_lay.addWidget(self.ext_filter_lbl, 1)
        ef_lay.addWidget(self.ext_filter_clear_btn)
        outer.addWidget(self.ext_filter_bar)
        self.ext_filter_bar.setVisible(self._note_ids_filter is not None)

        filter_row = QHBoxLayout()
        filter_row.setSpacing(8)
        self.status_combo = QComboBox()
        for label, val in (
            ("All statuses", "all"),
            ("Unanswered", "unanswered"),
            ("Wrong", "wrong"),
            ("Correct", "correct"),
        ):
            self.status_combo.addItem(label, val)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search question, explanation, or Note ID…")
        filter_row.addWidget(self.status_combo)
        filter_row.addWidget(self.search_edit, 1)
        outer.addLayout(filter_row)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Status", "Question", "Notes", "Created"])
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setStretchLastSection(False)
        self.table.itemDoubleClicked.connect(lambda _item: self._edit_selected())
        self.table.itemSelectionChanged.connect(self._sync_buttons)
        outer.addWidget(self.table, 1)

        self.summary_label = _note_label()
        outer.addWidget(self.summary_label)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)
        self.edit_btn = QPushButton("Edit…")
        self.reset_sel_btn = QPushButton("Reset selected")
        self.del_sel_btn = QPushButton("Delete selected")
        self.review_sel_btn = QPushButton("Review selected…")
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)

        self.edit_btn.clicked.connect(self._edit_selected)
        self.reset_sel_btn.clicked.connect(self._reset_selected)
        self.del_sel_btn.clicked.connect(self._delete_selected)
        self.review_sel_btn.clicked.connect(self._review_selected)

        for b in (
            self.edit_btn,
            self.reset_sel_btn,
            self.del_sel_btn,
            self.review_sel_btn,
        ):
            btn_row.addWidget(b)
        btn_row.addStretch(1)
        btn_row.addWidget(close_btn)
        outer.addLayout(btn_row)

        self.status_combo.currentIndexChanged.connect(self.refresh)
        self.search_edit.textChanged.connect(self.refresh)
        self._visible_items: list[dict] = []
        self.refresh()

    def _clear_note_filter(self) -> None:
        self._note_ids_filter = None
        self._ext_filter_label = ""
        self.ext_filter_bar.setVisible(False)
        self.refresh()

    def _filtered(self) -> list[dict]:
        status = self.status_combo.currentData() or "all"
        q = self.search_edit.text().strip().lower()
        out = []
        for item in pomo.quiz_bank.all_items():
            if self._note_ids_filter is not None:
                if not (set(item.get("note_ids") or []) & self._note_ids_filter):
                    continue
            if status != "all" and item.get("status") != status:
                continue
            if q:
                hay = " ".join(
                    [
                        item.get("question") or "",
                        item.get("explanation") or "",
                        " ".join(str(n) for n in (item.get("note_ids") or [])),
                    ]
                ).lower()
                if q not in hay:
                    continue
            out.append(item)
        out.reverse()
        return out

    def refresh(self) -> None:
        all_items = pomo.quiz_bank.all_items()
        self._visible_items = self._filtered()
        if self._note_ids_filter is not None:
            self.ext_filter_bar.setVisible(True)
            lbl = self._ext_filter_label or "selected sessions"
            self.ext_filter_lbl.setText(
                f"Filtered by {lbl} · {len(self._visible_items)} matching quiz(zes)"
            )
        else:
            self.ext_filter_bar.setVisible(False)
        self.table.setRowCount(len(self._visible_items))
        status_map = {"unanswered": "Pending", "correct": "Correct", "wrong": "Wrong"}

        for row, item in enumerate(self._visible_items):
            st_txt = status_map.get(item.get("status") or "unanswered", "Pending")
            q_txt = (item.get("question") or "").replace("\n", " ")
            if len(q_txt) > 110:
                q_txt = q_txt[:109].rstrip() + "…"
            nids_txt = str(len(item.get("note_ids") or []))
            created = str(item.get("created_at") or "")
            for col, txt in enumerate((st_txt, q_txt, nids_txt, created)):
                cell = QTableWidgetItem(txt)
                if col in (0, 2, 3):
                    cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row, col, cell)

        unans = sum(1 for x in all_items if x.get("status") == "unanswered")
        wrong = sum(1 for x in all_items if x.get("status") == "wrong")
        self.summary_label.setText(
            f"Showing {len(self._visible_items)} of {len(all_items)} quizzes "
            f"({unans} unanswered · {wrong} wrong)."
        )
        self._sync_buttons()

    def _selected_ids(self) -> list[str]:
        rows = (
            {idx.row() for idx in self.table.selectionModel().selectedRows()}
            if self.table.selectionModel()
            else set()
        )
        return [
            self._visible_items[r]["id"]
            for r in sorted(rows)
            if 0 <= r < len(self._visible_items)
        ]

    def _sync_buttons(self) -> None:
        sel = self._selected_ids()
        has_sel = len(sel) > 0
        self.edit_btn.setEnabled(len(sel) == 1)
        self.reset_sel_btn.setEnabled(has_sel)
        self.del_sel_btn.setEnabled(has_sel)
        self.review_sel_btn.setEnabled(has_sel)

    def _edit_selected(self) -> None:
        sel = self._selected_ids()
        if len(sel) != 1:
            return
        item = pomo.quiz_bank.get(sel[0])
        if not item:
            return
        dlg = QuizEditDialog(item, parent=self)
        if dlg.exec():
            pomo.quiz_bank.update_item(sel[0], dlg.values())
            self.refresh()

    def _reset_selected(self) -> None:
        sel = self._selected_ids()
        if not sel:
            return
        pomo.quiz_bank.reset_items(quiz_ids=sel)
        self.refresh()

    def _delete_selected(self) -> None:
        sel = self._selected_ids()
        if not sel:
            return
        ans = QMessageBox.question(
            self,
            "Delete quizzes",
            f"Permanently delete {len(sel)} selected quiz(zes)?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans == QMessageBox.StandardButton.Yes:
            pomo.quiz_bank.delete_items(sel)
            self.refresh()

    def _review_selected(self) -> None:
        sel = self._selected_ids()
        if not sel:
            return
        ans = QMessageBox.question(
            self,
            "Review selected quizzes",
            f"Start a quiz review session with {len(sel)} selected quiz(zes)?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        items = [it for qid in sel for it in [pomo.quiz_bank.get(qid)] if it is not None]
        if not items:
            return
        dlg = QuizReviewDialog.from_selected_quizzes(items, parent=self, on_change=self.refresh)
        _register_review_dialog(dlg)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()


class SettingsDialog(QDialog):
    def __init__(self, parent=None, initial_tab: int | None = None) -> None:
        super().__init__(parent or mw)
        _active_settings_dialogs.add(self)
        self.setWindowTitle("Steady Pomodoro")
        self.setMinimumSize(680, 660)
        self.resize(710, 780)
        c = conf()
        self._saved_custom_position = c.get("custom_position")

        self.tabs = QTabWidget()
        self.tabs.addTab(_scrollable_tab(self._cards_tab(c)), "Cards")
        self.tabs.addTab(_scrollable_tab(self._timer_tab(c)), "Timer")
        self.tabs.addTab(_scrollable_tab(self._look_tab(c)), "Look")
        self.tabs.addTab(_scrollable_tab(self._breaks_tab(c)), "Breaks")
        self.tabs.addTab(_scrollable_tab(self._quiz_tab(c)), "Quiz")
        self.tabs.addTab(_scrollable_tab(self._sound_tab(c)), "Sound")
        self.tabs.addTab(_scrollable_tab(self._prayer_tab(c)), "Prayer times")
        self.tabs.addTab(_scrollable_tab(self._telegram_tab(c)), "Telegram")
        self.tabs.addTab(self._log_tab(c), "Log")

        if initial_tab is not None and 0 <= int(initial_tab) < self.tabs.count():
            self.tabs.setCurrentIndex(int(initial_tab))

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        layout.addWidget(self.tabs, 1)
        layout.addWidget(buttons)

        # Live preview on the review screen while the window is open.
        for spin in (self.size, self.opacity, self.card_target):
            spin.valueChanged.connect(self.preview)
        self.position.currentIndexChanged.connect(self.preview)
        self.thread_position.currentIndexChanged.connect(self.preview)
        for box in (self.show_time, self.show_thread, self.break_screen, self.draggable, self.games_on,
                    self.stats_on, self.quiz_enabled, self.card_mode, self.menubar_counter):
            box.toggled.connect(self.preview)
        self.name.textChanged.connect(self.preview)
        self.sound.currentIndexChanged.connect(self._sound_changed)
        self.sound_volume.valueChanged.connect(self.preview)
        self.sound_during.currentIndexChanged.connect(self.preview)
        self.break_screen.toggled.connect(self._sync_games)
        self.break_screen.toggled.connect(self._sync_quiz_widgets)

        self.card_mode.toggled.connect(self._refresh_log_tab)
        self.card_target.valueChanged.connect(self._refresh_log_tab)
        self.focus.valueChanged.connect(self._refresh_log_tab)
        self.cycle.valueChanged.connect(self._refresh_log_tab)
        self.break_on_time_tolerance.valueChanged.connect(self._refresh_log_tab)

        self._sync_card_mode()
        self._sync_quiz_widgets()
        self._sync_prayer_widgets()
        self._sync_telegram_widgets()
        self._refresh_log_tab()

    # ------------------------------------------------------------------ tabs
    def _cards_tab(self, c: dict) -> QWidget:
        w = QWidget()
        outer = QVBoxLayout(w)
        outer.setContentsMargins(16, 14, 16, 14)
        outer.setSpacing(8)

        self.card_mode = QCheckBox("Use card target instead of timer for focus sessions")
        self.card_mode.setChecked(bool(c.get("card_mode")))
        intro = _note_label(
            "When enabled, focus sessions end after you review a chosen number of cards "
            "instead of a countdown timer. Short and long breaks remain timed."
        )
        outer.addWidget(self.card_mode)
        outer.addWidget(intro)

        self.cards_body = QWidget()
        form = _setup_form(self.cards_body, margins=(0, 6, 0, 0))

        self.card_target = _spin(1, 1000, int(c.get("card_target") or 20), " cards")
        self.menubar_counter = QCheckBox("Show card counter in the menu bar (e.g. [2/20])")
        self.menubar_counter.setChecked(bool(c.get("menubar_counter")))

        form.addRow("Cards per session", self.card_target)
        form.addRow(self.menubar_counter)

        note = _note_label(
            "Every answered card (Again, Hard, Good or Easy) advances the global counter by 1 "
            "across all decks, and Undo reduces it by 1. Your progress and completed session count "
            "are saved across Anki restarts.\n\nIn the floating bar, the timer is replaced by X/Y "
            "(with Restart and Skip controls). In the top menu bar, it appears as [X/Y] "
            "during focus and [Break] during breaks."
        )
        form.addRow(note)

        outer.addWidget(self.cards_body)
        outer.addStretch(1)

        self.card_mode.toggled.connect(self._sync_card_mode)
        return w

    def _timer_tab(self, c: dict) -> QWidget:
        self.focus = _spin(1, 240, c["focus_minutes"], " min")
        self.short = _spin(1, 60, c["short_break_minutes"], " min")
        self.long = _spin(1, 120, c["long_break_minutes"], " min")
        self.cycle = _spin(1, 12, c["sessions_before_long_break"], " sessions")
        self.shortcut = QKeySequenceEdit(QKeySequence(c["shortcut"]))

        self.auto_review = QCheckBox("Start focusing when I start reviewing")
        self.auto_review.setChecked(bool(c["auto_start_on_review"]))
        self.auto_breaks = QCheckBox("Start breaks automatically")
        self.auto_breaks.setChecked(bool(c["auto_start_breaks"]))
        self.auto_focus = QCheckBox("Start the next focus session automatically")
        self.auto_focus.setChecked(bool(c["auto_start_focus"]))
        self.pause_leave = QCheckBox("Pause when I leave the review screen")
        self.pause_leave.setChecked(bool(c["pause_when_leaving_review"]))

        self.allow_pause = QCheckBox("Allow pausing during focus sessions")
        self.allow_pause.setChecked(bool(c["allow_pause"]))
        self.penalty = QCheckBox("Add time each time I pause a focus session")
        self.penalty.setChecked(bool(c["pause_penalty"]))
        self.penalty_minutes = _spin(1, 15, c["pause_penalty_minutes"], " min per pause")
        self.discipline_note = _note_label()
        self.allow_pause.toggled.connect(self._sync_discipline)
        self.penalty.toggled.connect(self._sync_discipline)
        self.chime = QCheckBox("Soft chime when a session or break ends")
        self.chime.setChecked(bool(c["chime"]))
        self.coach_on = QCheckBox("Focus coach: notice when my focus slips or I\u2019m in the zone")
        self.coach_on.setChecked(bool(c["focus_coach"]))

        w = QWidget()
        self.timer_form = _setup_form(w)
        self.timer_form.addRow("Focus", self.focus)
        self.timer_form.addRow("Short break", self.short)
        self.timer_form.addRow("Long break", self.long)
        self.timer_form.addRow("Long break after", self.cycle)
        self.timer_form.addRow("Start/pause shortcut", self.shortcut)
        for box in (self.auto_review, self.auto_breaks, self.auto_focus, self.pause_leave, self.chime,
                    self.coach_on):
            self.timer_form.addRow(box)

        self.pausing_heading = _section_heading("Pausing")
        self.timer_form.addRow(self.pausing_heading)
        self.timer_form.addRow(self.allow_pause)
        self.timer_form.addRow(self.penalty)
        self.timer_form.addRow("Penalty", self.penalty_minutes)
        self.timer_form.addRow(self.discipline_note)
        self._sync_discipline()
        return w

    def _sync_card_mode(self, *_args) -> None:
        is_cards = self.card_mode.isChecked()
        self.cards_body.setEnabled(is_cards)
        # Disable time-based focus settings when card mode is active
        self.focus.setEnabled(not is_cards)
        focus_lbl = self.timer_form.labelForField(self.focus)
        if focus_lbl is not None:
            focus_lbl.setEnabled(not is_cards)
        self.auto_review.setEnabled(not is_cards)
        self.auto_focus.setEnabled(not is_cards)
        self.coach_on.setEnabled(not is_cards)
        self.pausing_heading.setEnabled(not is_cards)
        self.allow_pause.setEnabled(not is_cards)
        self._sync_discipline()

    def _sync_discipline(self, *_args) -> None:
        is_cards = hasattr(self, "card_mode") and self.card_mode.isChecked()
        allowed = self.allow_pause.isChecked()
        self.penalty.setEnabled((not is_cards) and allowed)
        self.penalty_minutes.setEnabled((not is_cards) and allowed and self.penalty.isChecked())
        pen_lbl = self.timer_form.labelForField(self.penalty_minutes) if hasattr(self, "timer_form") else None
        if pen_lbl is not None:
            pen_lbl.setEnabled((not is_cards) and allowed and self.penalty.isChecked())
        self.pause_leave.setEnabled((not is_cards) and allowed)
        if is_cards:
            text = "Focus timer and pausing options are disabled while Card mode is active."
        elif not allowed:
            text = ("While a focus session runs, pause, skip and restart are locked. "
                    "Breaks and prayer pauses work as normal.")
        elif self.penalty.isChecked():
            text = ("Each pause adds time to the session you're in. "
                    "Prayer pauses and automatic pauses never count.")
        else:
            text = ""
        self.discipline_note.setText(text)
        self.discipline_note.setVisible(bool(text))

    def _look_tab(self, c: dict) -> QWidget:
        self.position = QComboBox()
        for label, value in POSITIONS:
            self.position.addItem(label, value)
        self.position.setCurrentIndex(max(0, self.position.findData(c["position"])))
        self.draggable = QCheckBox("Let me drag the timer anywhere")
        self.draggable.setChecked(bool(c["draggable"]))

        self.thread_position = QComboBox()
        for label, value in THREAD_POSITIONS:
            self.thread_position.addItem(label, value)
        self.thread_position.setCurrentIndex(
            max(0, self.thread_position.findData(c.get("thread_position") or "bottom"))
        )

        size_row, self.size = _slider(50, 250, c["size"], " %")
        opacity_row, self.opacity = _slider(5, 100, c["idle_opacity"], " %")

        dark = night_mode()
        self.focus_color = ColorPicker(
            c["focus_color"], "#93a2b8" if dark else "#6d7c91", "Focus colour", self.preview
        )
        self.break_color = ColorPicker(
            c["break_color"], "#98b59f" if dark else "#7d9a84", "Break colour", self.preview
        )
        self.overtime_color = ColorPicker(
            c.get("overtime_color"),
            DEFAULTS["overtime_color"],
            "Overtime colour",
            self.preview,
        )

        self.show_time = QCheckBox("Show the countdown (off = dot and progress line only)")
        self.show_time.setChecked(bool(c["show_time"]))
        self.show_thread = QCheckBox("Show the progress line along the edge")
        self.show_thread.setChecked(bool(c["show_thread"]))
        self.break_screen = QCheckBox("Cover the card during breaks")
        self.break_screen.setChecked(bool(c["break_screen"]))

        w = QWidget()
        form = _setup_form(w)
        form.addRow("Position", self.position)
        form.addRow("", self.draggable)
        form.addRow("Progress line position", self.thread_position)
        form.addRow("Size", size_row)
        form.addRow("Resting visibility", opacity_row)
        form.addRow("Focus colour", self.focus_color)
        form.addRow("Break colour", self.break_color)
        form.addRow("Overtime colour", self.overtime_color)
        for box in (self.show_time, self.show_thread, self.break_screen):
            form.addRow(box)

        fb_heading = _section_heading("Answer feedback")
        form.addRow(fb_heading)
        self.answer_feedback = QCheckBox("Bounce and glow with answer colour when I answer a card")
        self.answer_feedback.setChecked(bool(c.get("answer_feedback", True)))
        form.addRow(self.answer_feedback)

        self.fb_body = QWidget()
        fb_form = _setup_form(self.fb_body, margins=(0, 4, 0, 0))
        self.answer_feedback_target = QComboBox()
        self.answer_feedback_target.addItem("Progress line and floating bar", "both")
        self.answer_feedback_target.addItem("Progress line only", "thread")
        self.answer_feedback_target.addItem("Floating bar only", "pill")
        self.answer_feedback_target.setCurrentIndex(
            max(0, self.answer_feedback_target.findData(c.get("answer_feedback_target") or "both"))
        )
        glow_row, self.glow_size = _slider(25, 200, int(c.get("glow_size", 100)), " %")
        self.again_color = ColorPicker(
            c.get("again_color"),
            DEFAULTS["again_color"],
            "Again colour",
            lambda: self._preview_pulse(self.again_color.value or DEFAULTS["again_color"]),
        )
        self.hard_color = ColorPicker(
            c.get("hard_color"),
            DEFAULTS["hard_color"],
            "Hard colour",
            lambda: self._preview_pulse(self.hard_color.value or DEFAULTS["hard_color"]),
        )
        self.good_color = ColorPicker(
            c.get("good_color"),
            DEFAULTS["good_color"],
            "Good colour",
            lambda: self._preview_pulse(self.good_color.value or DEFAULTS["good_color"]),
        )
        self.easy_color = ColorPicker(
            c.get("easy_color"),
            DEFAULTS["easy_color"],
            "Easy colour",
            lambda: self._preview_pulse(self.easy_color.value or DEFAULTS["easy_color"]),
        )
        fb_form.addRow("Animate", self.answer_feedback_target)
        fb_form.addRow("Glow height", glow_row)
        fb_form.addRow("Again colour", self.again_color)
        fb_form.addRow("Hard colour", self.hard_color)
        fb_form.addRow("Good colour", self.good_color)
        fb_form.addRow("Easy colour", self.easy_color)
        form.addRow(self.fb_body)

        self.answer_feedback.toggled.connect(self._sync_feedback)
        self.answer_feedback_target.currentIndexChanged.connect(
            lambda: self._preview_pulse(self.good_color.value or DEFAULTS["good_color"])
        )
        self.glow_size.valueChanged.connect(
            lambda: self._preview_pulse(self.good_color.value or DEFAULTS["good_color"])
        )
        self._sync_feedback()
        return w

    def _sync_feedback(self, *_args) -> None:
        self.fb_body.setEnabled(self.answer_feedback.isChecked())

    def _preview_pulse(self, color: str) -> None:
        self.preview()
        if self.answer_feedback.isChecked():
            target = self.answer_feedback_target.currentData() or "both"
            pomo._eval(
                f"window.SteadyPomo && SteadyPomo.pulse({json.dumps(color)}, {json.dumps(target)})"
            )

    def _breaks_tab(self, c: dict) -> QWidget:
        w = QWidget()
        form = _setup_form(w)

        self.name = QLineEdit(c.get("your_name") or "")
        self.name.setPlaceholderText("What should the break screen call you?")
        form.addRow("Your name", self.name)

        self.break_end_action = QComboBox()
        for label, value in BREAK_END_ACTIONS:
            self.break_end_action.addItem(label, value)
        self.break_end_action.setCurrentIndex(
            max(0, self.break_end_action.findData(c.get("break_end_action") or "return"))
        )
        form.addRow("When break ends", self.break_end_action)

        self.break_tolerance = _spin(
            0, 30, int(c.get("break_tolerance_seconds", 5)), " sec"
        )
        self.break_tolerance.setSpecialValueText("Off")
        form.addRow("Undo tolerance window", self.break_tolerance)

        self.break_on_time_tolerance = _spin(
            0, 120, int(c.get("break_on_time_tolerance_seconds", 10)), " sec"
        )
        self.break_on_time_tolerance.setSpecialValueText("0 sec")
        form.addRow("On-time break tolerance", self.break_on_time_tolerance)

        def _shortcut_row(seq_str: str) -> tuple[QHBoxLayout, QKeySequenceEdit]:
            ed = QKeySequenceEdit(QKeySequence(seq_str))
            clr = QPushButton("Clear")
            clr.setFixedWidth(56)
            clr.clicked.connect(ed.clear)
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(6)
            row.addWidget(ed, 1)
            row.addWidget(clr)
            return row, ed

        bs_row, self.break_screen_shortcut = _shortcut_row(c.get("break_screen_shortcut") or "")
        form.addRow("Show/hide break screen shortcut", bs_row)

        self.auto_sync_on_break = QCheckBox("Sync automatically when break starts")
        self.auto_sync_on_break.setChecked(bool(c.get("auto_sync_on_break")))
        form.addRow(self.auto_sync_on_break)

        self.triple_space_skip = QCheckBox("Press Space 3\u00d7 quickly during a break to skip it")
        self.triple_space_skip.setChecked(bool(c.get("triple_space_skip", True)))
        form.addRow(self.triple_space_skip)

        tol_note = _note_label(
            "When a break starts, the colon blinks during the Undo tolerance window so you can "
            "still undo your last card while all other review actions are locked. Once those "
            "seconds pass, Undo locks too, the break timer starts, and Anki syncs if enabled.\n\n"
            "If quick Space skip is on, tapping Space 3 times quickly during the tolerance window "
            "syncs (if enabled) and skips straight to focus; once the break timer starts, it just skips."
        )
        form.addRow(tol_note)

        form.addRow(_section_heading("Break & quiz zoom"))
        zi_row, self.break_zoom_in_shortcut = _shortcut_row(c.get("break_zoom_in_shortcut") or "")
        zo_row, self.break_zoom_out_shortcut = _shortcut_row(c.get("break_zoom_out_shortcut") or "")
        zr_row, self.break_zoom_reset_shortcut = _shortcut_row(c.get("break_zoom_reset_shortcut") or "")
        form.addRow("Zoom in shortcut", zi_row)
        form.addRow("Zoom out shortcut", zo_row)
        form.addRow("Reset zoom shortcut", zr_row)
        form.addRow(
            _note_label(
                "Uses isolated CSS zoom on the break screen and Quiz Review window so it never interferes with Zoom for Anki."
            )
        )

        heading = _section_heading("Break messages")
        form.addRow(heading)
        self.message_mode = QComboBox()
        for key, label in messages.MODES:
            self.message_mode.addItem(label, key)
        self.message_mode.setCurrentIndex(max(0, self.message_mode.findData(c.get("message_mode") or "mix")))
        form.addRow("Message style", self.message_mode)
        chosen = set(c.get("message_types") or [])
        self.message_boxes = {}
        for key, label in messages.KINDS:
            box = QCheckBox(label.replace("&", "&&"))  # a lone & is a Qt shortcut marker
            box.setChecked(key in chosen)
            self.message_boxes[key] = box
            form.addRow(box)
        self.message_mode.currentIndexChanged.connect(self._sync_messages)
        self.custom_messages = _CompactTextEdit(
            "\n".join(c.get("custom_messages") or []), height=80
        )
        self.custom_messages.setPlaceholderText(
            "Your own messages, one per line. {name} is replaced with your name."
        )
        form.addRow("Your own", self.custom_messages)
        self.messages_note = _note_label()
        form.addRow(self.messages_note)
        self._sync_messages()

        heading = _section_heading("Break game")
        form.addRow(heading)
        self.games_on = QCheckBox("Show a game on the break screen")
        self.games_on.setChecked(bool(c["break_games"]))
        form.addRow(self.games_on)
        self.games_note = _note_label()
        form.addRow(self.games_note)

        heading = _section_heading("Session stats")
        form.addRow(heading)
        self.stats_on = QCheckBox("Show stats from the focus session I just finished")
        self.stats_on.setChecked(bool(c["break_stats"]))
        form.addRow(self.stats_on)
        stats_note = _note_label(
            "Cards answered, retention (reviews you didn\u2019t press Again on), time per card, "
            "new cards, the Again/Hard/Good/Easy split and today\u2019s totals."
        )
        form.addRow(stats_note)
        self._sync_games()
        return w

    def _sync_messages(self, *_args) -> None:
        mode = self.message_mode.currentData()
        for box in self.message_boxes.values():
            box.setEnabled(mode == "mix")
        self.custom_messages.setEnabled(mode in ("mix", "custom"))
        if mode == "mix":
            text = "A new message every break, rotating between the kinds you tick (plus your own)."
        elif mode == "off":
            text = "The break screen just shows a short reminder to rest."
        else:
            text = "A new message every break, only from this kind."
        self.messages_note.setText(text)

    def _sync_games(self, *_args) -> None:
        cover = self.break_screen.isChecked()
        self.games_on.setEnabled(cover)
        if cover:
            text = ("Minesweeper, Snake or the Daily word. Pick one on the break screen; "
                    "an unfinished game is saved and carries on at your next break.")
        else:
            text = "Needs \u201cCover the card during breaks\u201d (Look tab) to be on."
        self.games_note.setText(text)

    # ------------------------------------------------------------------ quiz tab
    def _quiz_tab(self, c: dict) -> QWidget:
        w = QWidget()
        outer = QVBoxLayout(w)
        outer.setContentsMargins(16, 14, 16, 14)
        outer.setSpacing(8)

        self.quiz_enabled = QCheckBox("Enable quiz mode on the break screen")
        self.quiz_enabled.setChecked(bool(c.get("quiz_enabled")))
        intro = _note_label(
            "Adds a Quiz icon to the break screen to practice USMLE/NBME-style single-best-answer "
            "questions generated from the flashcards you just reviewed."
        )
        outer.addWidget(self.quiz_enabled)
        outer.addWidget(intro)

        self.quiz_body = QWidget()
        form = _setup_form(self.quiz_body, margins=(0, 6, 0, 0))

        self.quiz_badge_ready = QCheckBox("Show top-right badge with ready unanswered quizzes")
        self.quiz_badge_ready.setChecked(bool(c.get("quiz_badge_ready", True)))
        form.addRow(self.quiz_badge_ready)

        self.quiz_badge_generate = QCheckBox("Show bottom-left badge with flashcards sent to AI")
        self.quiz_badge_generate.setChecked(bool(c.get("quiz_badge_generate", True)))
        form.addRow(self.quiz_badge_generate)

        form.addRow(_section_heading("Quiz profiles", top_margin=4))

        self.quiz_profiles: list[dict] = quiz.get_quiz_profiles(c)
        profiles_wrap = QWidget()
        pw_lay = QVBoxLayout(profiles_wrap)
        pw_lay.setContentsMargins(0, 0, 0, 0)
        pw_lay.setSpacing(6)

        self.quiz_profiles_table = QTableWidget(0, 5)
        self.quiz_profiles_table.setHorizontalHeaderLabels(
            ["On", "Profile", "Language", "Card pool / Query", "Prompt"]
        )
        self.quiz_profiles_table.setAlternatingRowColors(True)
        self.quiz_profiles_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.quiz_profiles_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.quiz_profiles_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.quiz_profiles_table.verticalHeader().setVisible(False)
        self.quiz_profiles_table.setShowGrid(False)
        self.quiz_profiles_table.setMinimumHeight(135)
        self.quiz_profiles_table.setMaximumHeight(185)
        qhdr = self.quiz_profiles_table.horizontalHeader()
        qhdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        qhdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        qhdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        qhdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        qhdr.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        qhdr.setStretchLastSection(False)
        self.quiz_profiles_table.cellDoubleClicked.connect(
            lambda _r, col: self._edit_quiz_profile() if col > 0 else None
        )
        self.quiz_profiles_table.itemSelectionChanged.connect(self._sync_quiz_profile_buttons)
        pw_lay.addWidget(self.quiz_profiles_table)

        p_btns = QWidget()
        pb_lay = QHBoxLayout(p_btns)
        pb_lay.setContentsMargins(0, 0, 0, 0)
        pb_lay.setSpacing(6)
        self.quiz_prof_add_btn = QPushButton("Add profile…")
        self.quiz_prof_add_btn.clicked.connect(self._add_quiz_profile)
        self.quiz_prof_edit_btn = QPushButton("Edit…")
        self.quiz_prof_edit_btn.clicked.connect(self._edit_quiz_profile)
        self.quiz_prof_remove_btn = QPushButton("Remove")
        self.quiz_prof_remove_btn.clicked.connect(self._remove_quiz_profile)
        pb_lay.addWidget(self.quiz_prof_add_btn)
        pb_lay.addWidget(self.quiz_prof_edit_btn)
        pb_lay.addWidget(self.quiz_prof_remove_btn)
        pb_lay.addStretch(1)
        pw_lay.addWidget(p_btns)

        pw_lay.addWidget(
            _note_label(
                "Double-click a profile (or select and click Edit…) to edit its query, language, and prompt. "
                "Active profiles cannot overlap; if notes match multiple profiles later, the top row wins."
            )
        )
        form.addRow(profiles_wrap)

        form.addRow(_section_heading("LLM model"))

        self.quiz_llm_preset = QComboBox()
        for label, key, _url, _model in quiz.LLM_PRESETS:
            self.quiz_llm_preset.addItem(label, key)
        self.quiz_llm_preset.setCurrentIndex(
            max(0, self.quiz_llm_preset.findData(c.get("quiz_llm_preset") or "openrouter"))
        )
        form.addRow("Preset", self.quiz_llm_preset)

        self.quiz_llm_base_url = QLineEdit(
            c.get("quiz_llm_base_url") or DEFAULTS["quiz_llm_base_url"]
        )
        self.quiz_llm_base_url.setPlaceholderText("https://openrouter.ai/api/v1")
        form.addRow("Base URL", self.quiz_llm_base_url)

        key_row = QWidget()
        k_lay = QHBoxLayout(key_row)
        k_lay.setContentsMargins(0, 0, 0, 0)
        k_lay.setSpacing(6)
        self.quiz_llm_api_key = QLineEdit(c.get("quiz_llm_api_key") or "")
        self.quiz_llm_api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.quiz_llm_api_key.setPlaceholderText("API key (not required for local Ollama)")
        self.quiz_key_toggle = QPushButton("Show")
        self.quiz_key_toggle.clicked.connect(self._toggle_quiz_key)
        k_lay.addWidget(self.quiz_llm_api_key, 1)
        k_lay.addWidget(self.quiz_key_toggle)
        form.addRow("API Key", key_row)

        model_row = QWidget()
        m_lay = QHBoxLayout(model_row)
        m_lay.setContentsMargins(0, 0, 0, 0)
        m_lay.setSpacing(6)
        self.quiz_llm_model = QComboBox()
        self.quiz_llm_model.setEditable(True)
        cur_model = str(c.get("quiz_llm_model") or DEFAULTS["quiz_llm_model"]).strip()
        seen_models: list[str] = []
        for _lbl, _k, _u, default_m in quiz.LLM_PRESETS:
            if default_m and default_m not in seen_models:
                seen_models.append(default_m)
        if cur_model and cur_model not in seen_models:
            seen_models.insert(0, cur_model)
        for m in seen_models:
            self.quiz_llm_model.addItem(m)
        self.quiz_llm_model.setCurrentText(cur_model)

        self.quiz_load_models_btn = QPushButton("Load models")
        self.quiz_load_models_btn.clicked.connect(self._load_quiz_models)
        self.quiz_test_llm_btn = QPushButton("Test")
        self.quiz_test_llm_btn.clicked.connect(self._test_quiz_llm)
        m_lay.addWidget(self.quiz_llm_model, 1)
        m_lay.addWidget(self.quiz_load_models_btn)
        m_lay.addWidget(self.quiz_test_llm_btn)
        form.addRow("Model", model_row)

        self.quiz_llm_structured = QCheckBox(
            "Force structured JSON output via schema (experimental)"
        )
        self.quiz_llm_structured.setChecked(bool(c.get("quiz_llm_structured_output")))
        form.addRow(self.quiz_llm_structured)

        self.quiz_critique = QCheckBox(
            "Run automatic AI critique & revise pass (2nd LLM call, slower but higher quality)"
        )
        self.quiz_critique.setChecked(bool(c.get("quiz_critique_enabled", False)))
        form.addRow(self.quiz_critique)

        self.quiz_llm_status = _note_label()
        form.addRow("", self.quiz_llm_status)

        form.addRow(_section_heading("Quiz bank"))
        bank_row = QWidget()
        bk_lay = QHBoxLayout(bank_row)
        bk_lay.setContentsMargins(0, 0, 0, 0)
        bk_lay.setSpacing(8)
        self.quiz_bank_btn = QPushButton("Manage Quiz Bank…")
        self.quiz_bank_btn.clicked.connect(self._open_quiz_bank_from_settings)
        self.quiz_bank_summary = _note_label()
        bk_lay.addWidget(self.quiz_bank_btn)
        bk_lay.addWidget(self.quiz_bank_summary, 1)
        form.addRow(bank_row)
        self._refresh_quiz_bank_summary()

        outer.addWidget(self.quiz_body)
        outer.addStretch(1)

        self.quiz_enabled.toggled.connect(self._sync_quiz_widgets)
        self.quiz_llm_preset.currentIndexChanged.connect(self._on_quiz_preset_changed)
        self._refresh_quiz_profiles_table()
        return w

    def _sync_quiz_widgets(self, *_args) -> None:
        if not hasattr(self, "quiz_body"):
            return
        cover = self.break_screen.isChecked()
        on = cover and self.quiz_enabled.isChecked()
        self.quiz_enabled.setEnabled(cover)
        self.quiz_body.setEnabled(on)
        self._sync_quiz_profile_buttons()

    def _refresh_quiz_profiles_table(self, select_row: int | None = None) -> None:
        if not hasattr(self, "quiz_profiles_table"):
            return
        lang_labels = {val: lbl for lbl, val in quiz.QUIZ_LANGUAGES}
        self.quiz_profiles_table.setRowCount(len(self.quiz_profiles))
        for row, raw_p in enumerate(self.quiz_profiles):
            p = quiz.normalize_quiz_profile(raw_p, row + 1)
            self.quiz_profiles[row] = p

            cb_wrap = QWidget()
            cb_lay = QHBoxLayout(cb_wrap)
            cb_lay.setContentsMargins(0, 0, 0, 0)
            cb_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
            cb = QCheckBox()
            cb.setChecked(bool(p.get("enabled", True)))
            cb.toggled.connect(lambda checked, r=row, box=cb: self._toggle_quiz_profile_enabled(r, checked, box))
            cb_lay.addWidget(cb)
            self.quiz_profiles_table.setCellWidget(row, 0, cb_wrap)

            lang_txt = lang_labels.get(p["language"], p["language"])
            pool_txt = "All reviewed cards" if p["scope"] == "all" else (p["query"] or "(empty query)")
            prompt_src = p["prompt"] or "(Default NBME prompt)"
            prompt_preview = " ".join(prompt_src.split())
            if len(prompt_preview) > 56:
                prompt_preview = prompt_preview[:55].rstrip() + "…"

            for col, txt in enumerate((p["name"], lang_txt, pool_txt, prompt_preview), start=1):
                item = QTableWidgetItem(txt)
                self.quiz_profiles_table.setItem(row, col, item)

        if select_row is not None and 0 <= select_row < len(self.quiz_profiles):
            self.quiz_profiles_table.selectRow(select_row)
        self._sync_quiz_profile_buttons()

    def _selected_quiz_profile_row(self) -> int:
        if not hasattr(self, "quiz_profiles_table") or not self.quiz_profiles_table.selectionModel():
            return -1
        rows = self.quiz_profiles_table.selectionModel().selectedRows()
        return rows[0].row() if rows else -1

    def _sync_quiz_profile_buttons(self) -> None:
        if not hasattr(self, "quiz_prof_edit_btn"):
            return
        row = self._selected_quiz_profile_row()
        has_sel = 0 <= row < len(self.quiz_profiles)
        self.quiz_prof_edit_btn.setEnabled(has_sel)
        self.quiz_prof_remove_btn.setEnabled(has_sel)

    def _toggle_quiz_profile_enabled(self, row: int, checked: bool, box: QCheckBox) -> None:
        if not (0 <= row < len(self.quiz_profiles)):
            return
        if not checked:
            self.quiz_profiles[row]["enabled"] = False
            return
        cand = dict(self.quiz_profiles[row], enabled=True)
        col = getattr(mw, "col", None)
        if col is not None:
            try:
                _cnt, conflicts = quiz.check_profile_overlaps(
                    cand, self.quiz_profiles, col.find_notes, exclude_id=cand["id"]
                )
            except Exception as err:
                box.blockSignals(True)
                box.setChecked(False)
                box.blockSignals(False)
                QMessageBox.warning(self, "Invalid quiz profile query", f"Invalid query: {err}")
                return
            if conflicts:
                box.blockSignals(True)
                box.setChecked(False)
                box.blockSignals(False)
                QMessageBox.warning(
                    self,
                    "Quiz profile conflict",
                    QuizProfileDialog._format_conflicts(conflicts),
                )
                return
        self.quiz_profiles[row]["enabled"] = True

    def _add_quiz_profile(self) -> None:
        dlg = QuizProfileDialog(None, self.quiz_profiles, index=len(self.quiz_profiles) + 1, parent=self)
        if dlg.exec():
            self.quiz_profiles.append(dlg.result_profile())
            self._refresh_quiz_profiles_table(select_row=len(self.quiz_profiles) - 1)

    def _edit_quiz_profile(self) -> None:
        row = self._selected_quiz_profile_row()
        if not (0 <= row < len(self.quiz_profiles)):
            return
        dlg = QuizProfileDialog(
            self.quiz_profiles[row], self.quiz_profiles, index=row + 1, parent=self
        )
        if dlg.exec():
            self.quiz_profiles[row] = dlg.result_profile()
            self._refresh_quiz_profiles_table(select_row=row)

    def _remove_quiz_profile(self) -> None:
        row = self._selected_quiz_profile_row()
        if not (0 <= row < len(self.quiz_profiles)):
            return
        name = self.quiz_profiles[row].get("name") or f"Profile {row + 1}"
        ans = QMessageBox.question(
            self,
            "Remove quiz profile",
            f"Remove profile '{name}'?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        self.quiz_profiles.pop(row)
        next_sel = min(row, len(self.quiz_profiles) - 1) if self.quiz_profiles else None
        self._refresh_quiz_profiles_table(select_row=next_sel)

    def _on_quiz_preset_changed(self, *_args) -> None:
        key = self.quiz_llm_preset.currentData()
        for _lbl, pk, url, model in quiz.LLM_PRESETS:
            if pk == key:
                if url:
                    self.quiz_llm_base_url.setText(url)
                if model:
                    self.quiz_llm_model.setCurrentText(model)
                break

    def _toggle_quiz_key(self) -> None:
        hidden = self.quiz_llm_api_key.echoMode() == QLineEdit.EchoMode.Password
        self.quiz_llm_api_key.setEchoMode(
            QLineEdit.EchoMode.Normal if hidden else QLineEdit.EchoMode.Password
        )
        self.quiz_key_toggle.setText("Hide" if hidden else "Show")

    def _load_quiz_models(self) -> None:
        base_url = self.quiz_llm_base_url.text().strip()
        api_key = self.quiz_llm_api_key.text().strip()
        preset = str(self.quiz_llm_preset.currentData() or "custom")
        self.quiz_load_models_btn.setEnabled(False)
        self.quiz_llm_status.setText("Loading models…")

        def worker() -> None:
            models: list[str] = []
            err = ""
            try:
                models = quiz.fetch_models(base_url, api_key, preset=preset)
            except Exception as exc:
                err = str(exc)

            def done() -> None:
                if not self.isVisible():
                    return
                self.quiz_load_models_btn.setEnabled(True)
                if err:
                    self.quiz_llm_status.setText(f"Error: {err}")
                    return
                cur = self.quiz_llm_model.currentText().strip()
                self.quiz_llm_model.clear()
                for m in models:
                    self.quiz_llm_model.addItem(m)
                if cur:
                    self.quiz_llm_model.setCurrentText(cur)
                self.quiz_llm_status.setText(f"Loaded {len(models)} models.")

            _run_on_main(done)

        threading.Thread(target=worker, daemon=True).start()

    def _test_quiz_llm(self) -> None:
        base_url = self.quiz_llm_base_url.text().strip()
        api_key = self.quiz_llm_api_key.text().strip()
        model = self.quiz_llm_model.currentText().strip()
        preset = str(self.quiz_llm_preset.currentData() or "custom")
        self.quiz_test_llm_btn.setEnabled(False)
        self.quiz_llm_status.setText("Testing connection…")

        def worker() -> None:
            reply = ""
            err = ""
            try:
                reply = quiz.test_connection(base_url, api_key, model, preset=preset)
            except Exception as exc:
                err = str(exc)

            def done() -> None:
                if not self.isVisible():
                    return
                self.quiz_test_llm_btn.setEnabled(True)
                self.quiz_llm_status.setText(
                    f"Error: {err}" if err else f"Connection OK ({reply})"
                )

            _run_on_main(done)

        threading.Thread(target=worker, daemon=True).start()

    def _refresh_quiz_bank_summary(self) -> None:
        if not hasattr(self, "quiz_bank_summary"):
            return
        items = pomo.quiz_bank.all_items()
        unans = sum(1 for x in items if x.get("status") == "unanswered")
        wrong = sum(1 for x in items if x.get("status") == "wrong")
        self.quiz_bank_summary.setText(
            f"{len(items)} saved · {unans} unanswered · {wrong} wrong"
        )

    def _open_quiz_bank_from_settings(self) -> None:
        QuizBankDialog(self).exec()
        self._refresh_quiz_bank_summary()

    def _sound_tab(self, c: dict) -> QWidget:
        w = QWidget()
        form = _setup_form(w)
        self.sound = QComboBox()
        for label, value in SOUNDS:
            self.sound.addItem(label, value)
        self.sound.setCurrentIndex(max(0, self.sound.findData(c.get("sound") or "off")))
        self.sound_volume_row, self.sound_volume = _slider(0, 100, c.get("sound_volume", 40), " %")
        self.sound_during = QComboBox()
        self.sound_during.addItem("Breaks only", "breaks")
        self.sound_during.addItem("Focus sessions and breaks", "both")
        self.sound_during.setCurrentIndex(max(0, self.sound_during.findData(c.get("sound_during") or "breaks")))
        form.addRow("Background sound", self.sound)
        form.addRow("Volume", self.sound_volume_row)
        form.addRow("Play during", self.sound_during)
        note = _note_label(
            "Every sound is made on your computer as it plays, so it works offline and "
            "nothing is downloaded. It fades in and out with the timer, stays quiet while "
            "the timer is paused or during a prayer pause, and can be muted from the break "
            "screen.\n\nIf your cards have audio, \u201cBreaks only\u201d keeps it clear.\n\n"
            "While this window is open over the review screen, you\u2019ll hear the sound you pick."
        )
        form.addRow(note)
        self._sync_sound()
        return w

    def _sync_sound(self, *_args) -> None:
        on = self.sound.currentData() != "off"
        self.sound_volume_row.setEnabled(on)
        self.sound_during.setEnabled(on)

    def _sound_changed(self, *_args) -> None:
        self._sync_sound()
        self.preview()

    def _prayer_tab(self, c: dict) -> QWidget:
        w = QWidget()
        outer = QVBoxLayout(w)
        outer.setContentsMargins(16, 14, 16, 14)
        outer.setSpacing(8)

        self.prayer_on = QCheckBox("Pause my reviews at prayer times")
        self.prayer_on.setChecked(bool(c["prayer_breaks"]))
        intro = _note_label(
            "Off unless you turn it on. Times are calculated on this computer "
            "from your location, so nothing is sent anywhere."
        )
        outer.addWidget(self.prayer_on)
        outer.addWidget(intro)

        self.prayer_body = QWidget()
        form = _setup_form(self.prayer_body, margins=(0, 6, 0, 0))

        # location
        self.city = QComboBox()
        self.city.addItem("Choose a city…", "")
        for name, lat, lng in pt.CITIES:
            self.city.addItem(name, name)
        self.city.addItem("Custom location", "custom")
        self.lat = QDoubleSpinBox()
        self.lat.setRange(-90, 90)
        self.lat.setDecimals(4)
        self.lng = QDoubleSpinBox()
        self.lng.setRange(-180, 180)
        self.lng.setDecimals(4)
        if c.get("prayer_latitude") is not None and c.get("prayer_longitude") is not None:
            try:
                self.lat.setValue(float(c["prayer_latitude"]))
                self.lng.setValue(float(c["prayer_longitude"]))
            except (TypeError, ValueError):
                pass
        saved_city = c.get("prayer_city") or ""
        idx = self.city.findData(saved_city)
        if idx < 0 and PrayerGuard.location(c) is not None:
            idx = self.city.findData("custom")
        self.city.setCurrentIndex(max(0, idx))
        coords = QWidget()
        cl = QHBoxLayout(coords)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.addWidget(QLabel("Lat"))
        cl.addWidget(self.lat, 1)
        cl.addWidget(QLabel("Long"))
        cl.addWidget(self.lng, 1)

        # method
        self.method = QComboBox()
        for key, m in pt.METHODS.items():
            self.method.addItem(m["name"], key)
        self.method.setCurrentIndex(max(0, self.method.findData(c["prayer_method"])))
        self.asr = QComboBox()
        for key, (label, _f) in pt.ASR_METHODS.items():
            self.asr.addItem(label, key)
        self.asr.setCurrentIndex(max(0, self.asr.findData(c["prayer_asr"])))
        self.high_lat = QComboBox()
        for key, label in pt.HIGH_LAT_RULES.items():
            self.high_lat.addItem(label, key)
        self.high_lat.setCurrentIndex(max(0, self.high_lat.findData(c["prayer_high_latitude"])))

        # timing
        self.prayer_length = _spin(1, 90, c["prayer_break_minutes"], " min")
        self.prayer_delay = _spin(0, 60, c["prayer_delay_minutes"], " min after the adhan")
        self.heads_up = _spin(0, 30, c["prayer_heads_up_minutes"], " min before")
        self.heads_up.setSpecialValueText("Off")
        self.allow_end = QCheckBox("Show an \u201cI\u2019ve prayed\u201d button to end the pause early")
        self.allow_end.setChecked(bool(c["prayer_allow_end_early"]))

        form.addRow("Location", self.city)
        form.addRow("", coords)
        form.addRow("Calculation method", self.method)
        form.addRow("Asr", self.asr)
        form.addRow("Far north or south", self.high_lat)
        form.addRow("Pause for", self.prayer_length)
        form.addRow("Start the pause", self.prayer_delay)
        form.addRow("Heads-up", self.heads_up)
        form.addRow(self.allow_end)

        # per-prayer table: pause on/off, today's time, fine-tune
        table = QWidget()
        grid = QGridLayout(table)
        grid.setContentsMargins(0, 8, 0, 0)
        grid.setHorizontalSpacing(14)
        for col, text in enumerate(["Pause for", "Today", "Fine-tune"]):
            head = QLabel(text)
            head.setEnabled(False)
            grid.addWidget(head, 0, col)
        chosen = set(c.get("prayer_list") or [])
        tweaks = c.get("prayer_adjust") or {}
        self.prayer_checks, self.prayer_times, self.prayer_tweaks = {}, {}, {}
        for row, name in enumerate(pt.PRAYERS, start=1):
            box = QCheckBox(pt.NAMES[name][0])
            box.setChecked(name in chosen)
            when = QLabel("–")
            tweak = _spin(-30, 30, int(tweaks.get(name, 0) or 0), " min")
            grid.addWidget(box, row, 0)
            grid.addWidget(when, row, 1)
            grid.addWidget(tweak, row, 2)
            self.prayer_checks[name], self.prayer_times[name], self.prayer_tweaks[name] = box, when, tweak
            tweak.valueChanged.connect(self._refresh_times)
        self.location_hint = _note_label(
            "Choose a city or enter your coordinates to see today\u2019s times."
        )
        grid.addWidget(self.location_hint, len(pt.PRAYERS) + 1, 0, 1, 3)
        form.addRow(table)

        outer.addWidget(self.prayer_body)
        outer.addStretch(1)

        self.prayer_on.toggled.connect(self._sync_prayer_widgets)
        self.city.currentIndexChanged.connect(self._city_changed)
        for widget in (self.method, self.asr, self.high_lat):
            widget.currentIndexChanged.connect(self._refresh_times)
        for spin in (self.lat, self.lng):
            spin.valueChanged.connect(self._refresh_times)
        return w

    # ------------------------------------------------------------------ prayer helpers
    def _city_changed(self, *_args) -> None:
        name = self.city.currentData()
        for city, lat, lng in pt.CITIES:
            if city == name:
                self.lat.setValue(lat)
                self.lng.setValue(lng)
        self._sync_prayer_widgets()

    def _sync_prayer_widgets(self, *_args) -> None:
        self.prayer_body.setEnabled(self.prayer_on.isChecked())
        custom = self.city.currentData() == "custom"
        self.lat.setEnabled(custom)
        self.lng.setEnabled(custom)
        self._refresh_times()

    def _location(self):
        if not self.city.currentData():
            return None, None
        return round(self.lat.value(), 4), round(self.lng.value(), 4)

    def _refresh_times(self, *_args) -> None:
        values = self.values()
        times = dict(guard.times_for(datetime.now().astimezone().date(), values))
        has_place = bool(times)
        self.location_hint.setVisible(not has_place)
        for name, label in self.prayer_times.items():
            label.setText(clock(times[name]) if name in times else "–")

    # ------------------------------------------------------------------ telegram tab
    def _telegram_tab(self, c: dict) -> QWidget:
        w = QWidget()
        outer = QVBoxLayout(w)
        outer.setContentsMargins(16, 14, 16, 14)
        outer.setSpacing(8)

        self.tg_on = QCheckBox("Notify me on Telegram when a break ends")
        self.tg_on.setChecked(bool(c.get("telegram_enabled")))
        intro = _note_label(
            "Sends a message through your own Telegram bot(s) when a break finishes naturally "
            "(not when you click Skip break), so you can step away from your desk."
        )
        outer.addWidget(self.tg_on)
        outer.addWidget(intro)

        self.tg_body = QWidget()
        body_lay = QVBoxLayout(self.tg_body)
        body_lay.setContentsMargins(0, 6, 0, 0)
        body_lay.setSpacing(8)

        self.tg_bots: list[dict] = _get_telegram_bots(c)

        self.tg_list = QListWidget()
        self.tg_list.setMinimumHeight(160)
        self.tg_list.itemDoubleClicked.connect(lambda _item: self._edit_tg_bot())
        self.tg_list.currentRowChanged.connect(self._sync_telegram_widgets)
        body_lay.addWidget(self.tg_list)

        btn_row = QWidget()
        btn_lay = QHBoxLayout(btn_row)
        btn_lay.setContentsMargins(0, 0, 0, 0)
        self.tg_add_btn = QPushButton("Add bot…")
        self.tg_add_btn.clicked.connect(self._add_tg_bot)
        self.tg_edit_btn = QPushButton("Edit…")
        self.tg_edit_btn.clicked.connect(self._edit_tg_bot)
        self.tg_remove_btn = QPushButton("Remove")
        self.tg_remove_btn.clicked.connect(self._remove_tg_bot)
        btn_lay.addWidget(self.tg_add_btn)
        btn_lay.addWidget(self.tg_edit_btn)
        btn_lay.addWidget(self.tg_remove_btn)
        btn_lay.addStretch(1)
        body_lay.addWidget(btn_row)

        hint = _note_label(
            "Double-click a bot (or select it and click Edit…) to configure its token, Chat ID, "
            "message, heads-up, second reminder, and send timing relative to the end of the break."
        )
        body_lay.addWidget(hint)

        outer.addWidget(self.tg_body)
        outer.addStretch(1)

        self.tg_on.toggled.connect(self._sync_telegram_widgets)
        self._refresh_tg_list()
        return w

    @staticmethod
    def _format_bot_row(bot: dict, idx: int) -> str:
        name = bot.get("name") or f"Bot {idx}"
        status = "✓" if bot.get("enabled", True) else "✗"
        offset = int(bot.get("send_offset_seconds") or 0)
        if offset == 0:
            timing = "At break end (0s)"
        elif offset < 0:
            timing = f"{offset}s before break end"
        else:
            timing = f"+{offset}s after break end"
        chat = str(bot.get("chat_id") or "").strip()
        chat_part = f"Chat {chat}" if chat else "No Chat ID"
        extras = []
        if int(bot.get("heads_up_seconds") or 0) > 0:
            extras.append(f"heads-up {int(bot['heads_up_seconds'])}s")
        if int(bot.get("nag_minutes") or 0) > 0:
            extras.append(f"reminder {int(bot['nag_minutes'])}m")
        extra_str = f" · {', '.join(extras)}" if extras else ""
        return f"{status}  {name}  —  {timing} · {chat_part}{extra_str}"

    def _refresh_tg_list(self, select_row: int | None = None) -> None:
        cur = select_row if select_row is not None else self.tg_list.currentRow()
        self.tg_list.clear()
        for i, bot in enumerate(self.tg_bots):
            item = QListWidgetItem(self._format_bot_row(bot, i + 1))
            self.tg_list.addItem(item)
        if self.tg_bots:
            row = max(0, min(len(self.tg_bots) - 1, cur if cur >= 0 else 0))
            self.tg_list.setCurrentRow(row)
        self._sync_telegram_widgets()

    def _sync_telegram_widgets(self, *_args) -> None:
        on = self.tg_on.isChecked()
        self.tg_body.setEnabled(on)
        has_sel = 0 <= self.tg_list.currentRow() < len(self.tg_bots)
        self.tg_edit_btn.setEnabled(on and has_sel)
        self.tg_remove_btn.setEnabled(on and has_sel)

    def _add_tg_bot(self) -> None:
        next_idx = len(self.tg_bots) + 1
        default_bot = _normalize_bot({"name": f"Bot {next_idx}", "enabled": True}, next_idx)
        dlg = TelegramBotDialog(
            default_bot,
            next_idx,
            lambda extra: pomo._telegram_context(self.values(), extra),
            parent=self,
        )
        if dlg.exec():
            self.tg_bots.append(dlg.bot_data(next_idx))
            self._refresh_tg_list(len(self.tg_bots) - 1)

    def _edit_tg_bot(self) -> None:
        row = self.tg_list.currentRow()
        if not (0 <= row < len(self.tg_bots)):
            return
        dlg = TelegramBotDialog(
            self.tg_bots[row],
            row + 1,
            lambda extra: pomo._telegram_context(self.values(), extra),
            parent=self,
        )
        if dlg.exec():
            self.tg_bots[row] = dlg.bot_data(row + 1)
            self._refresh_tg_list(row)

    def _remove_tg_bot(self) -> None:
        row = self.tg_list.currentRow()
        if not (0 <= row < len(self.tg_bots)):
            return
        self.tg_bots.pop(row)
        self._refresh_tg_list(min(row, len(self.tg_bots) - 1))

    # ------------------------------------------------------------------ log tab
    @staticmethod
    def _fmt_duration(sec: int) -> str:
        sec = max(0, int(sec))
        h, rem = divmod(sec, 3600)
        m, s = divmod(rem, 60)
        if h:
            return f"{h}h {m:02d}m"
        if m:
            return f"{m}m {s:02d}s"
        return f"{s}s"

    @staticmethod
    def _fmt_tokens(n: int | None) -> str:
        if n is None:
            return "–"
        n = max(0, int(n))
        if n >= 10000:
            return f"{n / 1000.0:.1f}k"
        if n >= 1000:
            return f"{n / 1000.0:.2f}k".rstrip("0").rstrip(".")
        return str(n)

    @staticmethod
    def _fmt_cost(usd: float | None) -> str:
        if usd is None:
            return "–"
        v = max(0.0, float(usd))
        if v == 0.0:
            return "$0.00"
        if v < 0.01:
            return f"${v:.4f}"
        if v < 1.0:
            return f"${v:.4f}"
        return f"${v:.2f}"

    @staticmethod
    def _kpi_card(title: str) -> tuple[QFrame, QLabel, QLabel]:
        card = QFrame()
        card.setObjectName("pomoKpiCard")
        card.setStyleSheet(
            "QFrame#pomoKpiCard {"
            "  background-color: rgba(128, 128, 128, 0.08);"
            "  border: 1px solid rgba(128, 128, 128, 0.22);"
            "  border-radius: 8px;"
            "}"
        )
        lay = QVBoxLayout(card)
        lay.setContentsMargins(10, 7, 10, 7)
        lay.setSpacing(2)
        val = QLabel("–")
        val.setStyleSheet("font-size: 16px; font-weight: 600;")
        cap = QLabel(title)
        cap.setStyleSheet("color: #7a828e; font-size: 11px;")
        lay.addWidget(val)
        lay.addWidget(cap)
        return card, val, cap

    def _log_tab(self, _c: dict) -> QWidget:
        w = QWidget()
        outer = QVBoxLayout(w)
        outer.setContentsMargins(16, 12, 16, 10)
        outer.setSpacing(8)

        self._highlighted_cal_dates: set[str] = set()
        self._visible_log_entries: list[tuple[str, dict]] = []
        self._visible_break_entries: list[tuple[str, dict]] = []
        self._visible_call_entries: list[tuple[str, dict]] = []
        self._log_kpi_cache: dict[int, list[tuple[str, str]]] = {0: [], 1: [], 2: []}

        filter_row = QHBoxLayout()
        filter_row.setSpacing(6)
        filter_lbl = QLabel("Filter:")
        self.log_all_days_btn = QPushButton("All days")
        self.log_all_days_btn.setCheckable(True)
        self.log_all_days_btn.setChecked(True)
        self.log_date_edit = QDateEdit()
        self.log_date_edit.setCalendarPopup(True)
        self.log_date_edit.setDisplayFormat("dd MMM yyyy")
        today_qd = QDate.fromString(_study_day_key(), "yyyy-MM-dd")
        self.log_date_edit.setDate(today_qd if today_qd.isValid() else QDate.currentDate())
        self.log_today_btn = QPushButton("Today")
        self.log_filter_summary = _note_label()

        self.log_all_days_btn.clicked.connect(self._on_log_all_days)
        self.log_date_edit.dateChanged.connect(self._on_log_date_changed)
        self.log_today_btn.clicked.connect(self._on_log_today)

        filter_row.addWidget(filter_lbl)
        filter_row.addWidget(self.log_all_days_btn)
        filter_row.addWidget(self.log_date_edit)
        filter_row.addWidget(self.log_today_btn)
        filter_row.addSpacing(6)
        filter_row.addWidget(self.log_filter_summary, 1)
        outer.addLayout(filter_row)

        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(8)
        self._kpi_cards: list[tuple[QLabel, QLabel]] = []
        for title in ("Sessions", "Cards", "Focus time", "Avg retention"):
            card, val_lbl, cap_lbl = self._kpi_card(title)
            self._kpi_cards.append((val_lbl, cap_lbl))
            kpi_row.addWidget(card, 1)
        outer.addLayout(kpi_row)

        status_box = QFrame()
        status_box.setObjectName("pomoStatusBox")
        status_box.setStyleSheet(
            "QFrame#pomoStatusBox {"
            "  background-color: rgba(128, 128, 128, 0.06);"
            "  border: 1px solid rgba(128, 128, 128, 0.18);"
            "  border-radius: 8px;"
            "}"
        )
        sb_lay = QVBoxLayout(status_box)
        sb_lay.setContentsMargins(10, 7, 10, 7)
        sb_lay.setSpacing(2)
        self.log_status_label = _note_label()
        self.log_status_label.setStyleSheet("font-size: 12px;")
        sb_lay.addWidget(self.log_status_label)
        outer.addWidget(status_box)

        nav_row = QHBoxLayout()
        nav_row.setSpacing(0)
        seg_wrap = QFrame()
        seg_wrap.setObjectName("pomoLogSegWrap")
        seg_wrap.setStyleSheet(
            "QFrame#pomoLogSegWrap {"
            "  background-color: rgba(128, 128, 128, 0.10);"
            "  border: 1px solid rgba(128, 128, 128, 0.22);"
            "  border-radius: 7px;"
            "}"
            "QFrame#pomoLogSegWrap QPushButton {"
            "  border: none; border-radius: 5px; padding: 4px 14px; font-size: 12px;"
            "  background: transparent;"
            "}"
            "QFrame#pomoLogSegWrap QPushButton:checked {"
            "  background-color: #4d8257; color: #ffffff; font-weight: 600;"
            "}"
        )
        seg_lay = QHBoxLayout(seg_wrap)
        seg_lay.setContentsMargins(3, 3, 3, 3)
        seg_lay.setSpacing(2)
        self.log_page_sessions_btn = QPushButton("Sessions")
        self.log_page_breaks_btn = QPushButton("Breaks")
        self.log_page_calls_btn = QPushButton("Calls")
        self.log_page_group = QButtonGroup(self)
        self.log_page_group.setExclusive(True)
        for idx, btn in enumerate(
            (self.log_page_sessions_btn, self.log_page_breaks_btn, self.log_page_calls_btn)
        ):
            btn.setCheckable(True)
            btn.setMinimumWidth(btn.sizeHint().width() + 8)
            self.log_page_group.addButton(btn, idx)
            seg_lay.addWidget(btn)
        self.log_page_sessions_btn.setChecked(True)
        self.log_page_group.idClicked.connect(self._on_log_page_changed)
        nav_row.addWidget(seg_wrap)
        nav_row.addStretch(1)
        outer.addLayout(nav_row)

        self.log_stack = QStackedWidget()

        # Page 0: Sessions
        sess_page = QWidget()
        sp_lay = QVBoxLayout(sess_page)
        sp_lay.setContentsMargins(0, 2, 0, 0)
        sp_lay.setSpacing(6)

        self.log_table = QTableWidget(0, 8)
        self.log_table.setHorizontalHeaderLabels(
            ["Date", "#", "Time", "Duration", "Cards", "Retention", "Quizzes", "Break"]
        )
        self.log_table.setAlternatingRowColors(True)
        self.log_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.log_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.log_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.log_table.verticalHeader().setVisible(False)
        self.log_table.setShowGrid(False)
        hdr = self.log_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(7, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setStretchLastSection(False)
        self.log_table.itemSelectionChanged.connect(self._update_log_detail)
        sp_lay.addWidget(self.log_table, 1)

        self.log_empty_label = _note_label(
            "No completed focus sessions recorded for this view yet. Finished sessions "
            "persist permanently across days and Anki restarts."
        )
        sp_lay.addWidget(self.log_empty_label)

        self.log_detail_label = _note_label()
        sp_lay.addWidget(self.log_detail_label)

        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 2, 0, 0)
        btn_row.setSpacing(8)
        self.log_gen_quiz_btn = QPushButton("Generate quizzes…")
        self.log_gen_quiz_btn.clicked.connect(self._generate_quizzes_from_log)
        self.log_open_bank_btn = QPushButton("Open in Quiz Bank…")
        self.log_open_bank_btn.clicked.connect(self._open_bank_from_log)
        btn_row.addStretch(1)
        btn_row.addWidget(self.log_gen_quiz_btn)
        btn_row.addWidget(self.log_open_bank_btn)
        sp_lay.addLayout(btn_row)
        self.log_stack.addWidget(sess_page)

        # Page 1: Breaks
        brk_page = QWidget()
        bp_lay = QVBoxLayout(brk_page)
        bp_lay.setContentsMargins(0, 2, 0, 0)
        bp_lay.setSpacing(6)

        self.breaks_table = QTableWidget(0, 7)
        self.breaks_table.setHorizontalHeaderLabels(
            ["Date", "#", "Kind", "Target", "Actual", "Quiz / Paused", "Delta"]
        )
        self.breaks_table.setAlternatingRowColors(True)
        self.breaks_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.breaks_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.breaks_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.breaks_table.verticalHeader().setVisible(False)
        self.breaks_table.setShowGrid(False)
        bhdr = self.breaks_table.horizontalHeader()
        bhdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        bhdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        bhdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        bhdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        bhdr.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        bhdr.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        bhdr.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)
        bhdr.setStretchLastSection(False)
        bp_lay.addWidget(self.breaks_table, 1)

        self.breaks_empty_label = _note_label("No completed breaks recorded for this view yet.")
        bp_lay.addWidget(self.breaks_empty_label)
        self.log_stack.addWidget(brk_page)

        # Page 2: Calls
        calls_page = QWidget()
        cp_lay = QVBoxLayout(calls_page)
        cp_lay.setContentsMargins(0, 2, 0, 0)
        cp_lay.setSpacing(6)

        self.calls_table = QTableWidget(0, 7)
        self.calls_table.setHorizontalHeaderLabels(
            ["Date", "Time", "Type", "Model", "Tokens", "Cost", "Status"]
        )
        self.calls_table.setAlternatingRowColors(True)
        self.calls_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.calls_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.calls_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.calls_table.verticalHeader().setVisible(False)
        self.calls_table.setShowGrid(False)
        chdr = self.calls_table.horizontalHeader()
        chdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        chdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        chdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        chdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        chdr.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        chdr.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        chdr.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)
        chdr.setStretchLastSection(False)
        self.calls_table.itemSelectionChanged.connect(self._update_call_detail)
        cp_lay.addWidget(self.calls_table, 1)

        self.calls_empty_label = _note_label(
            "No AI quiz calls recorded for this view yet. API calls and real usage/costs will appear here automatically."
        )
        cp_lay.addWidget(self.calls_empty_label)

        self.calls_detail_label = _note_label()
        cp_lay.addWidget(self.calls_detail_label)
        self.log_stack.addWidget(calls_page)

        outer.addWidget(self.log_stack, 1)
        return w

    def _on_log_page_changed(self, page_idx: int) -> None:
        if hasattr(self, "log_stack") and 0 <= int(page_idx) < self.log_stack.count():
            self.log_stack.setCurrentIndex(int(page_idx))
            self._apply_log_kpis(int(page_idx))

    def _apply_log_kpis(self, page_idx: int | None = None) -> None:
        if not hasattr(self, "_kpi_cards"):
            return
        idx = int(page_idx) if page_idx is not None else (
            self.log_stack.currentIndex() if hasattr(self, "log_stack") else 0
        )
        specs = self._log_kpi_cache.get(idx) or []
        for slot, (val_lbl, cap_lbl) in enumerate(self._kpi_cards):
            if slot < len(specs):
                title, val = specs[slot]
                cap_lbl.setText(title)
                val_lbl.setText(val)

    def _on_log_all_days(self) -> None:
        self.log_all_days_btn.setChecked(True)
        self._refresh_log_tab()

    def _on_log_date_changed(self, *_args) -> None:
        self.log_all_days_btn.setChecked(False)
        self._refresh_log_tab()

    def _on_log_today(self) -> None:
        self.log_all_days_btn.setChecked(False)
        today_qd = QDate.fromString(_study_day_key(), "yyyy-MM-dd")
        self.log_date_edit.blockSignals(True)
        self.log_date_edit.setDate(today_qd if today_qd.isValid() else QDate.currentDate())
        self.log_date_edit.blockSignals(False)
        self._refresh_log_tab()

    def _highlight_log_calendar_dates(self, session_days: set[str]) -> None:
        try:
            cal = self.log_date_edit.calendarWidget()
            if cal is None:
                return
            plain = QTextCharFormat()
            for dk in list(self._highlighted_cal_dates):
                qd = QDate.fromString(dk, "yyyy-MM-dd")
                if qd.isValid():
                    cal.setDateTextFormat(qd, plain)
            fmt = QTextCharFormat()
            fmt.setFontWeight(QFont.Weight.Bold)
            fmt.setForeground(QColor("#4d8257"))
            for dk in session_days:
                qd = QDate.fromString(dk, "yyyy-MM-dd")
                if qd.isValid():
                    cal.setDateTextFormat(qd, fmt)
            self._highlighted_cal_dates = set(session_days)
        except Exception:
            pass

    def _refresh_log_tab(self, *_args) -> None:
        if not hasattr(self, "log_table"):
            return
        today_key = _study_day_key()
        rollover = _rollover_hour()
        s_map = pomo.history_store.sessions_by_day(rollover)
        b_map = pomo.history_store.breaks_by_day(rollover)
        c_map = pomo.history_store.api_calls_by_day(rollover)
        if pomo.today_log or today_key not in s_map:
            s_map[today_key] = [dict(x) for x in pomo.today_log]
        if pomo.today_breaks or today_key not in b_map:
            b_map[today_key] = [dict(x) for x in pomo.today_breaks]

        cal_days = (
            {d for d, lst in s_map.items() if lst}
            | {d for d, lst in b_map.items() if lst}
            | {d for d, lst in c_map.items() if lst}
        )
        self._highlight_log_calendar_dates(cal_days)

        show_all = self.log_all_days_btn.isChecked()
        filter_day = None if show_all else self.log_date_edit.date().toString("yyyy-MM-dd")

        sessions_flat: list[tuple[str, dict]] = []
        breaks_flat: list[tuple[str, dict]] = []
        calls_flat: list[tuple[str, dict]] = []
        if filter_day is None:
            for dk in sorted(s_map.keys(), reverse=True):
                for entry in reversed(s_map[dk]):
                    sessions_flat.append((dk, entry))
            for dk in sorted(b_map.keys(), reverse=True):
                for br in reversed(b_map[dk]):
                    breaks_flat.append((dk, br))
            for dk in sorted(c_map.keys(), reverse=True):
                for cl in reversed(c_map[dk]):
                    calls_flat.append((dk, cl))
            self.log_filter_summary.setText(f"Showing all days ({len(cal_days)} day(s))")
        else:
            for entry in reversed(s_map.get(filter_day) or []):
                sessions_flat.append((filter_day, entry))
            for br in reversed(b_map.get(filter_day) or []):
                breaks_flat.append((filter_day, br))
            for cl in reversed(c_map.get(filter_day) or []):
                calls_flat.append((filter_day, cl))
            self.log_filter_summary.setText(
                f"Showing {history.format_day_label(filter_day, today_key)}"
            )

        self._visible_log_entries = sessions_flat
        self._visible_break_entries = breaks_flat
        self._visible_call_entries = calls_flat

        every = max(1, int(self.cycle.value())) if hasattr(self, "cycle") else max(
            1, int(conf().get("sessions_before_long_break") or 4)
        )
        is_cards = self.card_mode.isChecked() if hasattr(self, "card_mode") else bool(conf().get("card_mode"))
        card_target = max(1, int(self.card_target.value())) if hasattr(self, "card_target") else max(
            1, int(conf().get("card_target") or 20)
        )

        logged_cards = sum(int(e.get("cards") or 0) for _d, e in sessions_flat)
        include_active = (filter_day is None or filter_day == today_key) and pomo.mode == FOCUS
        active_cards = (
            pomo.cards_done
            if (is_cards and include_active)
            else (sum(pomo.session.buttons) if include_active else 0)
        )
        total_cards = logged_cards + active_cards
        total_sec = sum(int(e.get("duration_sec") or 0) for _d, e in sessions_flat)
        pos_in_cycle = (
            every
            if (pomo.mode != FOCUS and pomo.completed > 0 and pomo.completed % every == 0)
            else (pomo.completed % every)
        )
        sessions_left_to_long = every - pos_in_cycle

        # Contextual KPIs (Proposta A)
        ret_num = 0.0
        ret_den = 0.0
        for _d, e in sessions_flat:
            if e.get("retention") is not None:
                w = max(1, int(e.get("cards") or 0))
                ret_num += float(e["retention"]) * w
                ret_den += w
        avg_ret_txt = f"{round(ret_num / ret_den)}%" if ret_den > 0 else "–"
        self._log_kpi_cache[0] = [
            ("Sessions", str(len(sessions_flat))),
            ("Cards", str(total_cards)),
            ("Focus time", self._fmt_duration(total_sec) if total_sec else "0m"),
            ("Avg retention", avg_ret_txt),
        ]

        tol = (
            max(0, int(self.break_on_time_tolerance.value()))
            if hasattr(self, "break_on_time_tolerance")
            else max(0, int(conf().get("break_on_time_tolerance_seconds", 10)))
        )
        if breaks_flat:
            on_time = sum(1 for _dk, b in breaks_flat if int(b.get("delta_sec") or 0) <= tol)
            avg_delta = round(sum(int(b.get("delta_sec") or 0) for _dk, b in breaks_flat) / len(breaks_flat))
            avg_quiz = round(sum(int(b.get("quiz_sec") or 0) for _dk, b in breaks_flat) / len(breaks_flat))
            d_sign = "+" if avg_delta > 0 else ""
            brk_kpis = [
                ("Breaks", str(len(breaks_flat))),
                (f"On time (\u2264{tol}s)", f"{on_time}/{len(breaks_flat)}"),
                ("Avg delta", f"{d_sign}{avg_delta}s"),
                ("Avg quiz time", f"{avg_quiz // 60}:{avg_quiz % 60:02d}" if avg_quiz > 0 else "0:00"),
            ]
        else:
            brk_kpis = [
                ("Breaks", "0"),
                (f"On time (\u2264{tol}s)", "0/0"),
                ("Avg delta", "–"),
                ("Avg quiz time", "–"),
            ]
        self._log_kpi_cache[1] = brk_kpis

        sum_tok = sum(int(cl.get("total_tokens") or 0) for _dk, cl in calls_flat)
        any_tok = any(cl.get("total_tokens") is not None for _dk, cl in calls_flat)
        sum_prompt = sum(int(cl.get("prompt_tokens") or 0) for _dk, cl in calls_flat if cl.get("prompt_tokens") is not None)
        sum_cached = sum(int(cl.get("cached_tokens") or 0) for _dk, cl in calls_flat if cl.get("cached_tokens") is not None)
        any_cached = any(cl.get("cached_tokens") is not None for _dk, cl in calls_flat)
        sum_cost = sum(float(cl.get("cost_usd") or 0.0) for _dk, cl in calls_flat if cl.get("cost_usd") is not None)
        any_cost = any(cl.get("cost_usd") is not None for _dk, cl in calls_flat)
        self._log_kpi_cache[2] = [
            ("Calls", str(len(calls_flat))),
            ("Total tokens", self._fmt_tokens(sum_tok) if any_tok else ("0" if not calls_flat else "–")),
            ("Cache hit", f"{round(100 * sum_cached / sum_prompt)}%" if (sum_prompt > 0 and any_cached) else "–"),
            ("Total cost", self._fmt_cost(sum_cost) if any_cost else "–"),
        ]
        self._apply_log_kpis()

        if pomo.mode == FOCUS:
            if is_cards:
                prog = f"{pomo.cards_done}/{card_target} cards (global across decks)"
            else:
                left = max(0, int(round(pomo.left())))
                prog = f"{left // 60}:{left % 60:02d} left ({sum(pomo.session.buttons)} cards so far)"
            next_kind = "Long break" if sessions_left_to_long == 1 else "Short break"
            when_long = "this session finishes the cycle" if sessions_left_to_long == 1 else f"Long break in {sessions_left_to_long} sessions"
            self.log_status_label.setText(
                f"Active focus session #{pomo.completed + 1}: {prog}. "
                f"Next break: {next_kind} ({when_long}). History persists across days & restarts."
            )
        else:
            break_lbl = PHASE_NAMES.get(pomo.mode, "Break")
            self.log_status_label.setText(
                f"Currently in {break_lbl}. Cycle progress: {pos_in_cycle}/{every}. "
                f"Next focus session will be #{pomo.completed + 1}. History persists across days & restarts."
            )

        bank_records = [
            (q.get("status"), {int(n) for n in (q.get("note_ids") or [])})
            for q in pomo.quiz_bank.all_items()
            if q.get("note_ids")
        ]

        # Populate Sessions table (Page 0)
        self.log_table.setRowCount(len(sessions_flat))
        has_rows = len(sessions_flat) > 0
        self.log_table.setVisible(has_rows)
        self.log_empty_label.setVisible(not has_rows)

        for row, (dk, entry) in enumerate(sessions_flat):
            date_txt = history.format_day_label(dk, today_key)
            num_txt = f"#{int(entry.get('num') or row + 1)}"
            started = str(entry.get("started_at") or "–")
            ended = str(entry.get("ended_at") or "–")
            time_txt = f"{started} \u2013 {ended}"
            dur_txt = self._fmt_duration(int(entry.get("duration_sec") or 0))
            cards_n = int(entry.get("cards") or 0)
            target_n = int(entry.get("target") or 0)
            cards_txt = (
                f"{cards_n}/{target_n}"
                if (entry.get("mode") == "cards" and target_n > 0)
                else str(cards_n)
            )
            ret = entry.get("retention")
            ret_txt = f"{int(ret)}%" if ret is not None else "–"
            sess_nids = {int(n) for n in (entry.get("note_ids") or [])}
            if sess_nids:
                total_q = sum(1 for _st, qn in bank_records if qn & sess_nids)
                pend_q = sum(1 for st, qn in bank_records if st == "unanswered" and (qn & sess_nids))
                q_txt = f"{pend_q}/{total_q}" if total_q > 0 else "0/0"
            else:
                q_txt = "–"
            brk = "Long" if entry.get("break_kind") == LONG else "Short"

            for col, text in enumerate((date_txt, num_txt, time_txt, dur_txt, cards_txt, ret_txt, q_txt, brk)):
                item = QTableWidgetItem(text)
                if col != 2:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.log_table.setItem(row, col, item)

        self.log_table.clearSelection()
        self._update_log_detail()

        # Populate Breaks table (Page 1)
        self.breaks_table.setRowCount(len(breaks_flat))
        has_breaks = len(breaks_flat) > 0
        self.breaks_table.setVisible(has_breaks)
        self.breaks_empty_label.setVisible(not has_breaks)
        for row, (dk, b) in enumerate(breaks_flat):
            date_txt = history.format_day_label(dk, today_key)
            num_txt = f"#{int(b.get('num') or row + 1)}"
            kind_txt = "Long" if b.get("kind") == LONG else "Short"
            t_sec = int(b.get("target_sec") or 0)
            a_sec = int(b.get("actual_sec") or 0)
            q_sec = int(b.get("quiz_sec") or 0)
            p_sec = int(b.get("paused_sec") or 0)
            d_sec = int(b.get("delta_sec") or 0)
            tgt_txt = f"{t_sec // 60}:{t_sec % 60:02d}"
            act_txt = f"{a_sec // 60}:{a_sec % 60:02d}"
            qp_parts = []
            if q_sec > 0:
                qp_parts.append(f"quiz {q_sec // 60}:{q_sec % 60:02d}")
            if p_sec > 0:
                qp_parts.append(f"paused {p_sec // 60}:{p_sec % 60:02d}")
            qp_txt = " · ".join(qp_parts) if qp_parts else "–"
            abs_d = abs(d_sec)
            d_txt = (
                "0:00"
                if d_sec == 0
                else (f"{'+' if d_sec > 0 else '-'}{abs_d // 60}:{abs_d % 60:02d}")
            )
            for col, text in enumerate((date_txt, num_txt, kind_txt, tgt_txt, act_txt, qp_txt, d_txt)):
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if col == 6:
                    if d_sec <= tol:
                        item.setForeground(QColor("#4d8257"))
                    elif d_sec <= max(60, tol):
                        item.setForeground(QColor("#b88418"))
                    else:
                        item.setForeground(QColor("#c4705a"))
                self.breaks_table.setItem(row, col, item)

        # Populate Calls table (Page 2)
        self.calls_table.setRowCount(len(calls_flat))
        has_calls = len(calls_flat) > 0
        self.calls_table.setVisible(has_calls)
        self.calls_empty_label.setVisible(not has_calls)
        for row, (dk, cl) in enumerate(calls_flat):
            date_txt = history.format_day_label(dk, today_key)
            time_txt = str(cl.get("time_str") or "–")
            ctype_txt = str(cl.get("call_type") or "generate").capitalize()
            model_txt = str(cl.get("model") or "–")
            pt = cl.get("prompt_tokens")
            ct = cl.get("completion_tokens")
            tot = cl.get("total_tokens")
            if pt is not None and ct is not None:
                tok_txt = f"{self._fmt_tokens(pt)}+{self._fmt_tokens(ct)}"
            elif tot is not None:
                tok_txt = self._fmt_tokens(tot)
            else:
                tok_txt = "–"
            cost_txt = self._fmt_cost(cl.get("cost_usd"))
            status_ok = cl.get("status") != "error"
            st_txt = "OK" if status_ok else "Error"
            for col, text in enumerate((date_txt, time_txt, ctype_txt, model_txt, tok_txt, cost_txt, st_txt)):
                item = QTableWidgetItem(text)
                if col != 3:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if col == 6:
                    item.setForeground(QColor("#4d8257" if status_ok else "#c4705a"))
                self.calls_table.setItem(row, col, item)

        self.calls_table.clearSelection()
        self._update_call_detail()

    def _update_call_detail(self, *_args) -> None:
        if not hasattr(self, "calls_detail_label"):
            return
        if not self._visible_call_entries:
            self.calls_detail_label.setText("")
            return
        rows = (
            sorted({idx.row() for idx in self.calls_table.selectionModel().selectedRows()})
            if self.calls_table.selectionModel()
            else []
        )
        idx = rows[0] if rows else 0
        if not (0 <= idx < len(self._visible_call_entries)):
            self.calls_detail_label.setText("")
            return
        dk, cl = self._visible_call_entries[idx]
        lbl = history.format_day_label(dk, _study_day_key())
        parts = [f"{lbl} {cl.get('time_str') or ''}"]
        if cl.get("provider"):
            parts.append(str(cl["provider"]))
        if cl.get("model"):
            parts.append(str(cl["model"]))
        if cl.get("prompt_tokens") is not None or cl.get("completion_tokens") is not None:
            p_s = f"{int(cl.get('prompt_tokens') or 0):,} in"
            if cl.get("cached_tokens"):
                p_s += f" ({int(cl['cached_tokens']):,} cached)"
            c_s = f"{int(cl.get('completion_tokens') or 0):,} out"
            if cl.get("reasoning_tokens"):
                c_s += f" ({int(cl['reasoning_tokens']):,} reasoning)"
            parts.append(f"{p_s} / {c_s}")
        if cl.get("elapsed_ms"):
            parts.append(f"{float(cl['elapsed_ms']) / 1000.0:.1f}s")
        if cl.get("cost_usd") is not None:
            parts.append(self._fmt_cost(cl["cost_usd"]))
        if cl.get("status") == "error" and cl.get("error"):
            parts.append(f"Error: {cl['error']}")
        self.calls_detail_label.setText(" · ".join(parts))

    def _log_target_entries(self) -> list[tuple[str, dict]]:
        rows = (
            sorted({idx.row() for idx in self.log_table.selectionModel().selectedRows()})
            if (hasattr(self, "log_table") and self.log_table.selectionModel())
            else []
        )
        if rows:
            return [
                self._visible_log_entries[r]
                for r in rows
                if 0 <= r < len(self._visible_log_entries)
            ]
        return list(self._visible_log_entries)

    def _update_log_detail(self, *_args) -> None:
        if not hasattr(self, "log_detail_label"):
            return
        targets = self._log_target_entries()
        has_any_nids = any(bool(e.get("note_ids")) for _d, e in targets)
        if hasattr(self, "log_gen_quiz_btn"):
            self.log_gen_quiz_btn.setEnabled(has_any_nids and bool(conf().get("quiz_enabled", True)))
        if hasattr(self, "log_open_bank_btn"):
            self.log_open_bank_btn.setEnabled(has_any_nids)
        if not self._visible_log_entries:
            self.log_detail_label.setText("")
            return
        rows = (
            sorted({idx.row() for idx in self.log_table.selectionModel().selectedRows()})
            if self.log_table.selectionModel()
            else []
        )
        today_key = _study_day_key()
        if len(rows) > 1:
            sel_cards = sum(int(e.get("cards") or 0) for _d, e in targets)
            sel_nids = {int(n) for _d, e in targets for n in (e.get("note_ids") or [])}
            self.log_detail_label.setText(
                f"{len(rows)} sessions selected · {sel_cards} cards · {len(sel_nids)} unique note(s)"
            )
            return
        idx = rows[0] if rows else 0
        if not (0 <= idx < len(self._visible_log_entries)):
            self.log_detail_label.setText("")
            return
        dk, e = self._visible_log_entries[idx]
        lbl = history.format_day_label(dk, today_key)
        per_card = f" · {int(e['per_card'])}s/card" if e.get("per_card") is not None else ""
        self.log_detail_label.setText(
            f"{lbl} #{int(e.get('num') or 1)}: "
            f"Again {int(e.get('again') or 0)} · Hard {int(e.get('hard') or 0)} · "
            f"Good {int(e.get('good') or 0)} · Easy {int(e.get('easy') or 0)} · "
            f"New {int(e.get('new') or 0)}{per_card}"
        )

    def _collect_log_target_nids(self) -> tuple[list[int], str]:
        targets = self._log_target_entries()
        nids: list[int] = []
        seen: set[int] = set()
        for _dk, e in targets:
            for raw_n in e.get("note_ids") or []:
                v = int(raw_n)
                if v not in seen:
                    seen.add(v)
                    nids.append(v)
        today_key = _study_day_key()
        if len(targets) == 1:
            dk, e = targets[0]
            lbl = f"{history.format_day_label(dk, today_key)} #{int(e.get('num') or 1)}"
        elif not self.log_all_days_btn.isChecked():
            dk = self.log_date_edit.date().toString("yyyy-MM-dd")
            lbl = f"{history.format_day_label(dk, today_key)} ({len(targets)} sessions)"
        else:
            lbl = f"{len(targets)} sessions"
        return nids, lbl

    def _generate_quizzes_from_log(self) -> None:
        nids, lbl = self._collect_log_target_nids()
        if not nids:
            tooltip("No flashcards recorded for these session(s).", period=2400)
            return
        ans = QMessageBox.question(
            self,
            "Generate & review quizzes",
            f"Generate / open Qbank quizzes for {lbl} ({len(nids)} unique flashcard(s))?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        dlg = QuizReviewDialog.from_note_ids(
            nids, title_label=lbl, parent=self, on_change=self._refresh_log_tab
        )
        _register_review_dialog(dlg)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _open_bank_from_log(self) -> None:
        nids, lbl = self._collect_log_target_nids()
        if not nids:
            tooltip("No flashcards recorded for these session(s).", period=2400)
            return
        QuizBankDialog(self, note_ids_filter=set(nids), filter_label=lbl).exec()
        self._refresh_log_tab()

    # ------------------------------------------------------------------ values
    def values(self) -> dict:
        lat, lng = self._location()
        first_bot = self.tg_bots[0] if self.tg_bots else {}
        norm_profiles = [
            quiz.normalize_quiz_profile(p, i + 1) for i, p in enumerate(self.quiz_profiles)
        ]
        primary_prof = next(
            (p for p in norm_profiles if p.get("enabled", True)),
            norm_profiles[0] if norm_profiles else {},
        )
        return dict(
            card_mode=self.card_mode.isChecked(),
            card_target=self.card_target.value(),
            menubar_counter=self.menubar_counter.isChecked(),
            focus_minutes=self.focus.value(),
            short_break_minutes=self.short.value(),
            long_break_minutes=self.long.value(),
            sessions_before_long_break=self.cycle.value(),
            position=self.position.currentData(),
            thread_position=self.thread_position.currentData(),
            custom_position=self._saved_custom_position,
            draggable=self.draggable.isChecked(),
            size=self.size.value(),
            idle_opacity=self.opacity.value(),
            focus_color=self.focus_color.value,
            break_color=self.break_color.value,
            overtime_color=self.overtime_color.value or DEFAULTS["overtime_color"],
            answer_feedback=self.answer_feedback.isChecked(),
            answer_feedback_target=self.answer_feedback_target.currentData(),
            glow_size=self.glow_size.value(),
            again_color=self.again_color.value or DEFAULTS["again_color"],
            hard_color=self.hard_color.value or DEFAULTS["hard_color"],
            good_color=self.good_color.value or DEFAULTS["good_color"],
            easy_color=self.easy_color.value or DEFAULTS["easy_color"],
            show_time=self.show_time.isChecked(),
            show_thread=self.show_thread.isChecked(),
            break_screen=self.break_screen.isChecked(),
            break_screen_shortcut=self.break_screen_shortcut.keySequence().toString(),
            break_zoom_in_shortcut=self.break_zoom_in_shortcut.keySequence().toString(),
            break_zoom_out_shortcut=self.break_zoom_out_shortcut.keySequence().toString(),
            break_zoom_reset_shortcut=self.break_zoom_reset_shortcut.keySequence().toString(),
            break_tolerance_seconds=self.break_tolerance.value(),
            break_on_time_tolerance_seconds=self.break_on_time_tolerance.value(),
            auto_sync_on_break=self.auto_sync_on_break.isChecked(),
            triple_space_skip=self.triple_space_skip.isChecked(),
            break_end_action=self.break_end_action.currentData(),
            chime=self.chime.isChecked(),
            focus_coach=self.coach_on.isChecked(),
            sound=self.sound.currentData(),
            sound_volume=self.sound_volume.value(),
            sound_during=self.sound_during.currentData(),
            auto_start_on_review=self.auto_review.isChecked(),
            auto_start_breaks=self.auto_breaks.isChecked(),
            auto_start_focus=self.auto_focus.isChecked(),
            pause_when_leaving_review=self.pause_leave.isChecked(),
            allow_pause=self.allow_pause.isChecked(),
            pause_penalty=self.penalty.isChecked(),
            pause_penalty_minutes=self.penalty_minutes.value(),
            shortcut=self.shortcut.keySequence().toString() or DEFAULTS["shortcut"],
            prayer_breaks=self.prayer_on.isChecked(),
            prayer_city=self.city.currentData() or "",
            prayer_latitude=lat,
            prayer_longitude=lng,
            prayer_method=self.method.currentData(),
            prayer_asr=self.asr.currentData(),
            prayer_high_latitude=self.high_lat.currentData(),
            prayer_list=[n for n in pt.PRAYERS if self.prayer_checks[n].isChecked()],
            prayer_break_minutes=self.prayer_length.value(),
            prayer_delay_minutes=self.prayer_delay.value(),
            prayer_heads_up_minutes=self.heads_up.value(),
            prayer_allow_end_early=self.allow_end.isChecked(),
            prayer_adjust={n: self.prayer_tweaks[n].value() for n in pt.PRAYERS},
            your_name=self.name.text().strip(),
            message_mode=self.message_mode.currentData(),
            message_types=[k for k, _l in messages.KINDS if self.message_boxes[k].isChecked()],
            custom_messages=[
                line.strip() for line in self.custom_messages.toPlainText().splitlines() if line.strip()
            ],
            break_games=self.games_on.isChecked(),
            break_stats=self.stats_on.isChecked(),
            telegram_enabled=self.tg_on.isChecked(),
            telegram_bots=[_normalize_bot(b, i + 1) for i, b in enumerate(self.tg_bots)],
            telegram_bot_token=str(first_bot.get("bot_token") or ""),
            telegram_chat_id=str(first_bot.get("chat_id") or ""),
            telegram_message=str(first_bot.get("message") or DEFAULTS["telegram_message"]),
            telegram_heads_up_seconds=int(first_bot.get("heads_up_seconds") or 0),
            telegram_heads_up_message=str(
                first_bot.get("heads_up_message") or DEFAULTS["telegram_heads_up_message"]
            ),
            telegram_nag_minutes=int(first_bot.get("nag_minutes") or 0),
            telegram_nag_message=str(
                first_bot.get("nag_message") or DEFAULTS["telegram_nag_message"]
            ),
            quiz_enabled=self.quiz_enabled.isChecked(),
            quiz_badge_ready=self.quiz_badge_ready.isChecked(),
            quiz_badge_generate=self.quiz_badge_generate.isChecked(),
            quiz_profiles=norm_profiles,
            quiz_critique_enabled=self.quiz_critique.isChecked(),
            quiz_language=str(primary_prof.get("language") or "it"),
            quiz_prompt=str(primary_prof.get("prompt") or ""),
            quiz_filter_scope=str(primary_prof.get("scope") or "all"),
            quiz_filter_query=str(primary_prof.get("query") or ""),
            quiz_llm_preset=self.quiz_llm_preset.currentData() or "openrouter",
            quiz_llm_base_url=self.quiz_llm_base_url.text().strip(),
            quiz_llm_api_key=self.quiz_llm_api_key.text().strip(),
            quiz_llm_model=self.quiz_llm_model.currentText().strip(),
            quiz_llm_structured_output=self.quiz_llm_structured.isChecked(),
        )

    def preview(self, *_args) -> None:
        pomo.push(preview=self.values())

    def reject(self) -> None:
        pomo.push()  # drop the preview
        super().reject()

    def save(self) -> None:
        old_len = Pomodoro.length(pomo.mode)
        old_card_mode = bool(conf().get("card_mode"))
        c = conf()
        c.update(self.values())
        mw.addonManager.writeConfig(ADDON, c)
        if pomo.mode != FOCUS:
            pomo.new_message(c)  # reflect new message choices right away

        if pomo.mode == FOCUS and bool(c.get("card_mode")) != old_card_mode:
            if c.get("card_mode"):
                pomo.running = False
                pomo.ticker.stop()
            else:
                pomo.total = Pomodoro.length(FOCUS)
                pomo.remaining = pomo.total

        # A phase that hasn't started yet picks up its new length right away;
        # a phase in progress keeps going and the change applies from the next one.
        if not pomo.running and abs(pomo.remaining - old_len) < 1:
            pomo.total = Pomodoro.length(pomo.mode)
            pomo.remaining = pomo.total

        act = _menu_actions.get("toggle")
        if act is not None:
            act.setShortcut(QKeySequence(c["shortcut"]))
        bs_act = _menu_actions.get("break_screen")
        if bs_act is not None:
            bs_act.setShortcut(QKeySequence(c.get("break_screen_shortcut") or ""))
        _sync_zoom_shortcuts(c)

        if c["prayer_breaks"] and PrayerGuard.location(c) is None:
            tooltip("Prayer pauses need a location. Choose one in Settings \u2192 Prayer times.", period=5000)

        self.accept()
        pomo._invalidate_break_caches()
        guard.check()
        pomo.push()


class InfoDialog(QDialog):
    """Minimal About / Info dialog displaying the current Steady Pomodoro build version."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent or mw)
        self.setWindowTitle("Steady Pomodoro — Info")
        self.setMinimumWidth(360)
        self.resize(390, 260)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 22, 24, 18)
        lay.setSpacing(10)

        title = QLabel("Steady Pomodoro")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet("font-size: 18px; font-weight: 700;")
        lay.addWidget(title)

        ver_wrap = QWidget()
        vw_lay = QHBoxLayout(ver_wrap)
        vw_lay.setContentsMargins(0, 2, 0, 2)
        vw_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.version_label = QLabel(f"v{ADDON_VERSION}")
        self.version_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.version_label.setStyleSheet(
            "font-size: 14px; font-weight: 600; color: #ffffff; "
            "background-color: #4d8257; border-radius: 12px; padding: 4px 14px;"
        )
        vw_lay.addWidget(self.version_label)
        lay.addWidget(ver_wrap)

        subtitle = QLabel("Quiet Pomodoro timer & AI Qbank quiz companion for Anki.")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        subtitle.setWordWrap(True)
        subtitle.setStyleSheet("font-size: 12px; opacity: 0.72;")
        lay.addWidget(subtitle)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setFrameShadow(QFrame.Shadow.Sunken)
        lay.addWidget(sep)

        try:
            from anki.buildinfo import version as anki_ver
        except Exception:
            anki_ver = "–"
        py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
        bank_cnt = len(getattr(pomo.quiz_bank, "_items", []) or [])
        meta = QLabel(
            f"Anki {anki_ver} · Python {py_ver}\n"
            f"Quiz Bank: {bank_cnt} saved · Package: {ADDON}"
        )
        meta.setAlignment(Qt.AlignmentFlag.AlignCenter)
        meta.setWordWrap(True)
        meta.setStyleSheet("font-size: 11px; opacity: 0.58; line-height: 1.4;")
        lay.addWidget(meta)

        gh_link = QLabel(
            '<a href="https://github.com/atturk/anki-SteadyPomodoro">'
            "github.com/atturk/anki-SteadyPomodoro</a>"
        )
        gh_link.setAlignment(Qt.AlignmentFlag.AlignCenter)
        gh_link.setOpenExternalLinks(True)
        gh_link.setStyleSheet("font-size: 11.5px;")
        lay.addWidget(gh_link)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        btns.rejected.connect(self.reject)
        btns.accepted.connect(self.accept)
        lay.addWidget(btns)


def open_info(*_args) -> None:
    InfoDialog(mw).exec()


def open_settings(*_args, tab: int | None = None) -> None:
    SettingsDialog(mw, initial_tab=tab).exec()


def open_quiz_bank(*_args) -> None:
    QuizBankDialog(mw).exec()


# --------------------------------------------------------------------------- wiring


def _setup_reviewer_locks() -> None:
    """Wraps Reviewer and AnkiQt methods so review actions are disabled during breaks."""
    reviewer_methods = (
        "onEnterKey",
        "_showAnswer",
        "_answerCard",
        "showContextMenu",
        "replayAudio",
        "on_pause_audio",
        "on_seek_backward",
        "on_seek_forward",
        "onRecordVoice",
        "onReplayRecorded",
        "bury_current_card",
        "bury_current_note",
        "suspend_current_card",
        "suspend_current_note",
        "delete_current_note",
        "toggle_mark_on_current_note",
        "set_flag_on_current_card",
        "on_set_due",
        "forget_current_card",
        "onOptions",
        "on_card_info",
        "on_previous_card_info",
        "on_create_copy",
        "toggle_auto_advance",
    )

    for method_name in reviewer_methods:
        if not hasattr(Reviewer, method_name):
            continue

        def _make_wrapper():
            def _wrapped(self, *args, **kwargs):
                _old = kwargs.pop("_old")
                if getattr(mw, "state", None) == "review" and pomo.is_break_covered():
                    return None
                return _old(self, *args, **kwargs)

            return _wrapped

        setattr(Reviewer, method_name, wrap(getattr(Reviewer, method_name), _make_wrapper(), "around"))

    if hasattr(Reviewer, "_linkHandler"):
        def _wrap_link_handler(self, url, *args, **kwargs):
            _old = kwargs.pop("_old")
            if getattr(mw, "state", None) == "review" and pomo.is_break_covered():
                u = str(url or "")
                # Only block user-initiated review actions; always let Anki internal
                # lifecycle/render bridge signals (statesMutated, qaPresented,
                # qaPaintPending, qaPaintRetry, repaintNeeded, updateToolbar, etc.) pass through.
                if u in ("ans", "edit", "more") or u.startswith(("ease", "play:")):
                    return None
            return _old(self, url, *args, **kwargs)

        Reviewer._linkHandler = wrap(Reviewer._linkHandler, _wrap_link_handler, "around")

    if hasattr(Reviewer, "nextCard"):
        def _wrap_next_card(self, *args, **kwargs):
            _old = kwargs.pop("_old")
            if (
                mw is not None
                and getattr(mw, "state", None) == "review"
                and (pomo._pending_natural_break or pomo.is_break_covered())
                and hasattr(mw, "moveToState")
            ):
                orig_move = mw.moveToState
                intercepted = [False]

                def _guarded_move(state, *m_args, **m_kwargs):
                    if state == "overview" and (
                        pomo._pending_natural_break or pomo.is_break_covered()
                    ):
                        intercepted[0] = True
                        return None
                    return orig_move(state, *m_args, **m_kwargs)

                mw.moveToState = _guarded_move
                try:
                    res = _old(self, *args, **kwargs)
                finally:
                    if getattr(mw, "moveToState", None) is _guarded_move:
                        mw.moveToState = orig_move
                if intercepted[0]:
                    pomo._consume_pending_natural_break()
                    pomo.push()
                return res
            return _old(self, *args, **kwargs)

        Reviewer.nextCard = wrap(Reviewer.nextCard, _wrap_next_card, "around")

    if mw is not None:
        anki_qt_cls = mw.__class__
        if hasattr(anki_qt_cls, "onEditCurrent"):
            def _wrap_edit(self, *args, **kwargs):
                _old = kwargs.pop("_old")
                if getattr(self, "state", None) == "review" and pomo.is_break_covered():
                    return None
                return _old(self, *args, **kwargs)

            anki_qt_cls.onEditCurrent = wrap(anki_qt_cls.onEditCurrent, _wrap_edit, "around")

        if hasattr(anki_qt_cls, "undo"):
            def _wrap_undo(self, *args, **kwargs):
                _old = kwargs.pop("_old")
                if getattr(self, "state", None) == "review" and pomo.is_break_covered():
                    if pomo.is_tolerance_active():
                        pomo._undo_in_flight = True
                        pomo.tolerance_timer.stop()
                        res = _old(self, *args, **kwargs)
                        QTimer.singleShot(
                            180,
                            lambda: pomo.revert_break_on_undo() if pomo._undo_in_flight else None,
                        )
                        return res
                    return None
                return _old(self, *args, **kwargs)

            anki_qt_cls.undo = wrap(anki_qt_cls.undo, _wrap_undo, "around")

        if hasattr(anki_qt_cls, "setStateShortcuts"):
            def _after_set_shortcuts(self, *_args, **_kwargs) -> None:
                _sync_reviewer_lock()

            anki_qt_cls.setStateShortcuts = wrap(
                anki_qt_cls.setStateShortcuts, _after_set_shortcuts, "after"
            )


def on_state_shortcuts_will_change(state: str, shortcuts: list) -> None:
    if state not in ("review", "overview"):
        return
    for i, item in enumerate(shortcuts):
        if not isinstance(item, tuple) or len(item) < 2:
            continue
        key, fn = item[0], item[1]
        if key == " " and callable(fn):
            def _wrap_space(_fn=fn):
                if pomo.is_break_covered() and not _praying():
                    if pomo.quiz_regen_modal_open:
                        return None
                    if pomo.quiz_open:
                        pomo.advance_quiz_on_space()
                    else:
                        pomo.register_break_space_press()
                    return None
                return _fn()

            shortcuts[i] = (key, _wrap_space, *item[2:])
        elif key in ("Return", "Enter") and callable(fn):
            def _wrap_return(_fn=fn):
                if pomo.is_break_covered() and not _praying():
                    if pomo.quiz_open and not pomo.quiz_regen_modal_open:
                        pomo._eval("window.SteadyPomo && SteadyPomo.confirmQuizOption()")
                    return None
                return _fn()

            shortcuts[i] = (key, _wrap_return, *item[2:])


gui_hooks.webview_will_set_content.append(on_webview_will_set_content)
gui_hooks.webview_did_receive_js_message.append(on_js_message)
gui_hooks.reviewer_did_show_question.append(on_show_question)
if hasattr(gui_hooks, "reviewer_did_show_answer"):
    gui_hooks.reviewer_did_show_answer.append(on_show_answer)
gui_hooks.state_did_change.append(on_state_change)
if hasattr(gui_hooks, "state_shortcuts_will_change"):
    gui_hooks.state_shortcuts_will_change.append(on_state_shortcuts_will_change)
if hasattr(gui_hooks, "reviewer_did_answer_card"):
    gui_hooks.reviewer_did_answer_card.append(on_did_answer)
if hasattr(gui_hooks, "reviewer_will_answer_card"):
    gui_hooks.reviewer_will_answer_card.append(on_will_answer)
if hasattr(gui_hooks, "state_did_undo"):
    gui_hooks.state_did_undo.append(on_state_did_undo)
gui_hooks.profile_will_close.append(on_profile_close)
if hasattr(gui_hooks, "profile_did_open"):
    gui_hooks.profile_did_open.append(on_profile_open)
if hasattr(gui_hooks, "theme_did_change"):
    gui_hooks.theme_did_change.append(on_theme_change)
if hasattr(gui_hooks, "overview_did_refresh"):
    gui_hooks.overview_did_refresh.append(
        lambda _ov=None: (
            setattr(pomo, "_need_bootstrap", True),
            QTimer.singleShot(30, pomo.push) if pomo.mode != FOCUS else None,
        )
    )
if getattr(getattr(mw, "web", None), "loadFinished", None) is not None:
    try:
        mw.web.loadFinished.connect(
            lambda _ok=True: (
                setattr(pomo, "_need_bootstrap", True),
                QTimer.singleShot(30, pomo.push) if pomo.mode != FOCUS else None,
            )
        )
    except Exception:
        pass

_setup_reviewer_locks()
mw.addonManager.setConfigAction(ADDON, open_settings)
setup_menu()
