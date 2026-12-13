from __future__ import annotations

import importlib.util
import json
import sys
import types
from pathlib import Path

from PyQt6 import QtCore, QtWidgets

ADDON_DIR = Path(__file__).resolve().parent.parent


def install_anki_mocks(cfg: dict) -> dict:
    anki_mod = types.ModuleType("anki")
    anki_hooks = types.ModuleType("anki.hooks")

    def _wrap(orig, fn, pos="after"):
        if pos == "around":
            def wrapper(self, *args, **kwargs):
                return fn(self, *args, _old=orig, **kwargs)

            return wrapper
        return orig

    anki_hooks.wrap = _wrap
    anki_mod.hooks = anki_hooks
    sys.modules["anki"] = anki_mod
    sys.modules["anki.hooks"] = anki_hooks

    aqt_mod = types.ModuleType("aqt")
    aqt_qt = types.ModuleType("aqt.qt")
    for mod in (QtWidgets, QtCore):
        for attr in dir(mod):
            if not attr.startswith("__"):
                setattr(aqt_qt, attr, getattr(mod, attr))
    from PyQt6 import QtGui

    for attr in dir(QtGui):
        if not attr.startswith("__"):
            setattr(aqt_qt, attr, getattr(QtGui, attr))

    class HookList(list):
        pass

    hooks_obj = types.SimpleNamespace(
        webview_will_set_content=HookList(),
        webview_did_receive_js_message=HookList(),
        reviewer_did_show_question=HookList(),
        reviewer_did_show_answer=HookList(),
        state_did_change=HookList(),
        state_shortcuts_will_change=HookList(),
        reviewer_did_answer_card=HookList(),
        reviewer_will_answer_card=HookList(),
        state_did_undo=HookList(),
        profile_will_close=HookList(),
        profile_did_open=HookList(),
        theme_did_change=HookList(),
        sync_will_start=lambda: None,
        sync_did_finish=lambda: None,
    )

    class DummyReviewer:
        def __init__(self):
            self.card = types.SimpleNamespace(id=999)
            self.state = "question"
            self._states_mutated = True
            self.blocked_link_calls = 0
            self.answer_buttons_shown = 0

        def onEnterKey(self):
            pass

        def _linkHandler(self, url):
            if url == "statesMutated":
                self._states_mutated = True
            else:
                self.blocked_link_calls += 1

        def _showAnswerButton(self):
            self.answer_buttons_shown += 1

        def _showEaseButtons(self):
            pass

    class DummyMenu(QtWidgets.QMenu):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)

    class DummyAddonManager:
        def __init__(self, c):
            self._c = c

        def getConfig(self, _name):
            return dict(self._c)

        def writeConfig(self, _name, new_c):
            self._c.clear()
            self._c.update(new_c)

        def setConfigAction(self, _name, _fn):
            pass

    class DummyNote:
        def __init__(self, nid: int, text: str):
            self.id = nid
            self._d = {"Text": text, "Extra": f"Extra info for note {nid}"}

        def keys(self):
            return list(self._d.keys())

        def __getitem__(self, k):
            return self._d[k]

    class DummyDecks:
        def current(self):
            return {"id": 1}

        def deck_and_child_ids(self, did):
            return [int(did)]

    class DummyDB:
        def __init__(self):
            self.last_ease = 3
            self.card_to_note: dict[int, int] = {}

        def first(self, sql, *args):
            if "from revlog r join cards c" in sql:
                return (10, 80000)
            return (self.last_ease, 1, 5000)

        def scalar(self, sql, cid):
            if "from cards" in sql:
                return self.card_to_note.get(cid, 5000 + int(cid))
            return 2

    class DummySched:
        day_cutoff = 1900000000

        def counts(self):
            return (10, 0, 15)

    class DummyCol:
        def __init__(self):
            self.db = DummyDB()
            self.decks = DummyDecks()
            self.sched = DummySched()
            self.allowed_query_nids: set[int] | None = None
            self.notes: dict[int, DummyNote] = {}

        def find_notes(self, query: str):
            if self.allowed_query_nids is not None:
                return sorted(self.allowed_query_nids)
            return sorted(self.notes.keys())

        def get_note(self, nid: int):
            if nid in self.notes:
                return self.notes[nid]
            return DummyNote(nid, f"Concept for note {nid}")

    class DummyMenuBar(QtWidgets.QMenuBar):
        pass

    class DummyTaskman(QtCore.QObject):
        _dispatch = QtCore.pyqtSignal(object)

        def __init__(self):
            super().__init__()
            self.calls = 0
            self._dispatch.connect(lambda fn: fn(), QtCore.Qt.ConnectionType.QueuedConnection)

        def run_on_main(self, fn):
            self.calls += 1
            self._dispatch.emit(fn)

    class DummyOverview:
        def __init__(self):
            self.last_eval = ""
            self.web = types.SimpleNamespace(eval=self._eval)

        def _eval(self, js):
            self.last_eval = js

    class DummyDeckBrowser:
        def __init__(self):
            self.web = types.SimpleNamespace(eval=lambda _js: None)

    class DummyMainWindow(QtWidgets.QWidget):
        def __init__(self):
            super().__init__()
            self.state = "review"
            self.taskman = DummyTaskman()
            self.col = DummyCol()
            self.reviewer = DummyReviewer()
            self.reviewer.web = types.SimpleNamespace(eval=lambda _js: None, setFocus=lambda: None)
            self.overview = DummyOverview()
            self.deckBrowser = DummyDeckBrowser()
            self.bottomWeb = types.SimpleNamespace(
                setEnabled=lambda _b: None,
                isEnabled=lambda: True,
                eval=lambda _js: None,
            )
            self.stateShortcuts = []
            self.addonManager = DummyAddonManager(cfg)
            self.form = types.SimpleNamespace(
                menuTools=DummyMenu("Tools"),
                menubar=DummyMenuBar(),
                actionUndo=types.SimpleNamespace(setEnabled=lambda _b: None),
            )
            self._menubar = self.form.menubar

        def menuBar(self):
            return self._menubar

        def moveToState(self, s):
            self.state = s

        def update_undo_actions(self):
            pass

    mw = DummyMainWindow()
    aqt_mod.mw = mw
    aqt_mod.gui_hooks = hooks_obj
    aqt_mod.qt = aqt_qt

    aqt_rev = types.ModuleType("aqt.reviewer")
    aqt_rev.Reviewer = DummyReviewer
    aqt_ov = types.ModuleType("aqt.overview")
    aqt_ov.Overview = DummyOverview
    aqt_db = types.ModuleType("aqt.deckbrowser")
    aqt_db.DeckBrowser = DummyDeckBrowser
    aqt_utils = types.ModuleType("aqt.utils")
    aqt_utils.showInfo = lambda *a, **kw: None
    aqt_utils.tooltip = lambda *a, **kw: None
    aqt_theme = types.ModuleType("aqt.theme")
    aqt_theme.theme_manager = types.SimpleNamespace(night_mode=False)

    sys.modules["aqt"] = aqt_mod
    sys.modules["aqt.qt"] = aqt_qt
    sys.modules["aqt.reviewer"] = aqt_rev
    sys.modules["aqt.overview"] = aqt_ov
    sys.modules["aqt.deckbrowser"] = aqt_db
    sys.modules["aqt.utils"] = aqt_utils
    sys.modules["aqt.theme"] = aqt_theme
    return {"mw": mw, "hooks": hooks_obj}


def load_addon_package():
    pkg_name = "steady_pomo_testpkg"
    pkg_spec = importlib.util.spec_from_file_location(
        pkg_name,
        ADDON_DIR / "__init__.py",
        submodule_search_locations=[str(ADDON_DIR)],
    )
    assert pkg_spec and pkg_spec.loader
    mod = importlib.util.module_from_spec(pkg_spec)
    sys.modules[pkg_name] = mod
    pkg_spec.loader.exec_module(mod)
    return mod


def check_widget_layout(slug: str, container: QtWidgets.QWidget) -> list[str]:
    issues: list[str] = []
    container.ensurePolished()
    container.adjustSize()
    QtWidgets.QApplication.processEvents()

    boxes: list[tuple[QtWidgets.QWidget, QtCore.QRect, str]] = []
    for child in container.findChildren(QtWidgets.QWidget):
        if not child.isVisibleTo(container):
            continue
        if isinstance(
            child,
            (
                QtWidgets.QLabel,
                QtWidgets.QCheckBox,
                QtWidgets.QPushButton,
                QtWidgets.QLineEdit,
                QtWidgets.QComboBox,
                QtWidgets.QSpinBox,
                QtWidgets.QDoubleSpinBox,
                QtWidgets.QPlainTextEdit,
                QtWidgets.QTableWidget,
                QtWidgets.QListWidget,
            ),
        ):
            tl = child.mapTo(container, QtCore.QPoint(0, 0))
            rect = QtCore.QRect(tl, child.size())
            if isinstance(child, QtWidgets.QLabel) and child.wordWrap():
                h_for_w = child.heightForWidth(max(40, rect.width()))
                if h_for_w > rect.height() + 4:
                    issues.append(
                        f"[{slug}] QLabel clipped: h={rect.height()} < need={h_for_w}: {child.text()[:60]!r}"
                    )
            if isinstance(child, (QtWidgets.QLineEdit, QtWidgets.QComboBox, QtWidgets.QPushButton, QtWidgets.QCheckBox)):
                if rect.height() < 16 or rect.width() < 16:
                    issues.append(f"[{slug}] Tiny widget {type(child).__name__}: {rect}")
            boxes.append((child, rect, child.objectName() or type(child).__name__))

    for i in range(len(boxes)):
        w1, r1, n1 = boxes[i]
        for j in range(i + 1, len(boxes)):
            w2, r2, n2 = boxes[j]
            if w1.isAncestorOf(w2) or w2.isAncestorOf(w1):
                continue
            inter = r1.intersected(r2)
            if inter.width() > 2 and inter.height() > 2:
                issues.append(f"[{slug}] Overlap ({inter.width()}x{inter.height()}) between {n1} and {n2}")
    return issues


def main() -> int:
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
    cfg = {
        "card_mode": True,
        "card_target": 25,
        "sessions_before_long_break": 4,
        "break_tolerance_seconds": 5,
        "auto_sync_on_break": False,
        "triple_space_skip": True,
        "break_end_action": "return",
        "break_screen": True,
        "quiz_enabled": True,
        "quiz_language": "it",
        "quiz_filter_scope": "all",
        "quiz_filter_query": "",
        "quiz_llm_preset": "openrouter",
        "quiz_llm_base_url": "https://openrouter.ai/api/v1",
        "quiz_llm_api_key": "test-key",
        "quiz_llm_model": "google/gemini-2.5-flash",
    }

    state_file = ADDON_DIR / "user_files" / "session_state.json"
    history_file = ADDON_DIR / "user_files" / "history.json"
    bank_file = ADDON_DIR / "user_files" / "quiz_bank.json"
    state_backup = state_file.read_bytes() if state_file.exists() else None
    history_backup = history_file.read_bytes() if history_file.exists() else None
    bank_backup = bank_file.read_bytes() if bank_file.exists() else None

    try:
        if state_file.exists():
            state_file.unlink()
        if history_file.exists():
            history_file.unlink()
        if bank_file.exists():
            bank_file.unlink()

        env = install_anki_mocks(cfg)
        mw = env["mw"]
        mod = load_addon_package()
        pomo = mod.pomo

        # 1. Seed 3 completed sessions (including note_ids) + 3 cards in session 4
        pomo.completed = 3
        pomo.today_log = [
            {"num": 1, "cycle_pos": 1, "cycle_len": 4, "started_at": "09:00", "ended_at": "09:20", "duration_sec": 1200, "mode": "cards", "cards": 25, "target": 25, "retention": 96, "per_card": 6, "again": 1, "hard": 2, "good": 18, "easy": 4, "new": 2, "note_ids": [101, 102], "break_kind": "short"},
            {"num": 2, "cycle_pos": 2, "cycle_len": 4, "started_at": "09:25", "ended_at": "09:44", "duration_sec": 1140, "mode": "cards", "cards": 25, "target": 25, "retention": 92, "per_card": 7, "again": 2, "hard": 3, "good": 17, "easy": 3, "new": 1, "note_ids": [103, 104], "break_kind": "short"},
            {"num": 3, "cycle_pos": 3, "cycle_len": 4, "started_at": "09:50", "ended_at": "10:12", "duration_sec": 1320, "mode": "cards", "cards": 25, "target": 25, "retention": 88, "per_card": 8, "again": 3, "hard": 2, "good": 16, "easy": 4, "new": 0, "note_ids": [105, 106], "break_kind": "short"},
        ]
        for cid, nid, ease in ((1001, 201, 3), (1002, 202, 1), (1003, 203, 4)):
            mw.col.db.last_ease = ease
            mw.col.db.card_to_note[cid] = nid
            mod.on_did_answer(None, type("DummyCard", (), {"id": cid})(), ease)
        pomo.save_state()

        # Simulate restart roundtrip
        pomo.completed = 0
        pomo.cards_done = 0
        pomo.today_log = []
        pomo.session.reset()
        pomo.load_state()
        assert pomo.completed == 3
        assert pomo.cards_done == 3
        assert pomo.session.note_ids == [201, 202, 203]
        print("PERSISTENCE_ROUNDTRIP_OK")

        # Complete session 4 -> triggers LONG break
        remaining_cards = 25 - pomo.cards_done
        for i in range(remaining_cards):
            cid = 2000 + i
            mw.col.db.last_ease = 3
            mw.col.db.card_to_note[cid] = 300 + (i % 5)  # notes 300..304
            mod.on_did_answer(None, type("DummyCard", (), {"id": cid})(), 3)
        mw.state = "review"
        mw.reviewer.card = type("DummyCard", (), {"id": 999})()
        mw.reviewer.state = "question"
        mw.reviewer._states_mutated = False
        mod.on_show_question(mw.reviewer.card)
        assert pomo.completed == 4
        assert pomo.mode == mod.LONG
        assert pomo.today_log[-1]["note_ids"] == [201, 202, 203, 300, 301, 302, 303, 304]

        # 2. Test _linkHandler passthrough
        mw.reviewer._linkHandler("statesMutated")
        assert mw.reviewer._states_mutated is True
        before_blocked = mw.reviewer.blocked_link_calls
        mw.reviewer._linkHandler("qaPresented:question:1:1")
        assert mw.reviewer.blocked_link_calls == before_blocked + 1
        mw.reviewer._linkHandler("ans")
        mw.reviewer._linkHandler("ease1")
        assert mw.reviewer.blocked_link_calls == before_blocked + 1
        print("LINK_HANDLER_OK")

        # 3. Test full Quiz controller flow (pre-filter + auto-pause + generation + answer + next + resume + recycle + delete)
        orig_gen = mod.quiz.generate_quizzes_for_notes
        orig_thread = mod.threading.Thread
        orig_single = mod.QTimer.singleShot

        class ImmediateThread:
            def __init__(self, target=None, daemon=None):
                self._target = target

            def start(self):
                if self._target:
                    self._target()

        generated_batches = []

        def fake_generate(notes, min_q, max_q, **_kw):
            generated_batches.append(([n["nid"] for n in notes], min_q, max_q))
            return [
                {
                    "question": "Generated USMLE vignette",
                    "options": ["Opt A", "Opt B", "Opt C", "Opt D", "Opt E"],
                    "correct_index": 2,
                    "explanation": "C is correct.",
                    "note_ids": [notes[0]["nid"]],
                }
            ]

        mod.quiz.generate_quizzes_for_notes = fake_generate
        mod.threading.Thread = ImmediateThread
        mod.QTimer.singleShot = lambda _ms, fn: fn() if callable(fn) else None

        try:
            # Query filter keeps only notes [101, 103, 300, 301]
            cfg["quiz_filter_scope"] = "query"
            cfg["quiz_filter_query"] = 'deck:"USMLE"'
            mw.col.allowed_query_nids = {101, 103, 300, 301}

            # Simulate running break timer -> start_quiz(session_nums=[1, 4])
            # Session 1 has [101, 102], Session 4 has [201,202,203,300..304] -> filtered = [101, 300, 301] (N=3, need 2..3)
            taskman_before_quiz = mw.taskman.calls
            pomo.running = True
            pomo.ends_at = 9999999999.0
            pomo.start_quiz(session_nums=[1, 4], force_new=False)
            app.processEvents()
            assert mw.taskman.calls > taskman_before_quiz, "start_quiz must marshal finish callback via taskman"

            assert pomo.running is False, "Break timer must auto-pause during quiz mode"
            assert pomo._quiz_paused_timer is True
            assert pomo.quiz_open is True
            assert len(generated_batches) == 1
            assert generated_batches[0] == ([101, 300, 301], 2, 3)

            # Before answering: payload MUST hide explanation & note_ids, and Space must NOT advance yet
            pl_full = pomo.payload()
            assert pl_full["break_on_time_tolerance"] == 10
            assert isinstance(pl_full["quiz_badge_meta"], dict)
            assert pl_full["quiz_badge_meta"]["show_ready"] is True
            assert pl_full["quiz_badge_meta"]["show_generate"] is True
            pl_unanswered = pl_full["quiz"]
            assert pl_unanswered["current"]["chosen"] is None
            assert pl_unanswered["current"]["note_ids"] == []
            assert pomo.advance_quiz_on_space() is False

            qid = pl_unanswered["current"]["id"]
            # Answer correctly -> bank records 'correct', payload exposes note_ids
            pomo.answer_quiz(qid, 2)
            pl_answered = pomo.payload()["quiz"]
            assert pl_answered["current"]["chosen"] == 2
            assert pl_answered["current"]["note_ids"] == [101]
            assert pomo.quiz_bank.get(qid)["status"] == "correct"

            # Space after answering on last question -> advances to Congratulations & resumes break timer
            taps_before = len(pomo._break_space_taps)
            assert pomo.advance_quiz_on_space() is True
            assert len(pomo._break_space_taps) == taps_before
            assert pomo.quiz_completed is True
            assert pomo.running is True, "Break timer must resume when quiz completes"

            # Delete confirmation flow / delete_quiz removes permanently
            pomo.prev_quiz()
            pomo.delete_quiz(qid)
            assert pomo.quiz_bank.get(qid) is None

            # Test recycling + close_quiz auto-resume
            pomo.close_quiz()
            assert pomo.quiz_open is False
            pomo.quiz_bank.add_items([
                {
                    "question": "Recyclable Q",
                    "options": ["A", "B", "C", "D", "E"],
                    "correct_index": 0,
                    "explanation": "Exp",
                    "note_ids": [300, 301],
                }
            ])
            # Filter to just 1 note [300] -> 1 recycled quiz satisfies ceil(1/2)=1 -> ZERO API calls!
            mw.col.allowed_query_nids = {300}
            pomo.running = True
            pomo.start_quiz(session_nums=[4], force_new=False)
            assert len(generated_batches) == 1, "Recycled quiz should skip LLM call when covering target"
            assert pomo.running is False
            rec_cur = pomo.payload()["quiz"]["current"]
            assert rec_cur["options"][rec_cur["correct_index"]] == "A"
            assert sorted(rec_cur["options"]) == ["A", "B", "C", "D", "E"]
            # Original stored item in bank keeps its structure while display copy was shuffled cleanly
            assert pomo.quiz_bank.get(rec_cur["id"])["correct_index"] == 0
            pomo.answer_quiz(rec_cur["id"], rec_cur["correct_index"])
            assert pomo.quiz_bank.get(rec_cur["id"])["status"] == "correct"
            pomo.close_quiz()
            assert pomo.running is True, "Closing quiz with X must resume break timer"

            # Manual pause -> yellow blinking state; start quiz -> green timer; manual resume during quiz -> hides green timer; re-pause -> yellow blinking
            pomo.pause(by_user=True)
            pl_paused = pomo.payload()
            assert pl_paused["break_paused_manual"] is True
            assert pl_paused["quiz_timer_visible"] is False

            pomo.start_quiz(session_nums=[4], force_new=False)
            pl_quiz_on = pomo.payload()
            assert pl_quiz_on["quiz_timer_visible"] is True
            assert pl_quiz_on["break_paused_manual"] is False

            # User manually restarts break timer while keeping quiz open
            pomo.start(by_user=True)
            pl_manual_resume = pomo.payload()
            assert pl_manual_resume["quiz_timer_visible"] is False
            assert pomo.running is True

            # User manually pauses again while quiz stays open -> yellow blinking
            pomo.pause(by_user=True)
            pl_repause = pomo.payload()
            assert pl_repause["break_paused_manual"] is True
            assert pl_repause["quiz_timer_visible"] is False
            pomo.close_quiz()

            # Menu toggle break screen + DeckBrowser auto-hide on 'D' + Overview injection
            mod._refresh_menu()
            bs_act = mod._menu_actions["break_screen"]
            assert bs_act.isEnabled() is True
            assert bs_act.text() == "Hide break screen"
            pomo.toggle_break_screen()
            assert pomo.break_screen_hidden is True
            assert bs_act.text() == "Show break screen"
            pomo.toggle_break_screen()
            assert pomo.break_screen_hidden is False

            # Simulate user pressing D to enter deckBrowser: hides visually on DeckBrowser WITHOUT losing break_screen_hidden state
            mw.state = "deckBrowser"
            mod.on_state_change("deckBrowser", "review")
            assert pomo.break_screen_hidden is False, "Pressing D must preserve open state"
            assert pomo.is_break_covered() is False, "Break cover must hide while on deckBrowser"
            assert pomo.payload()["break_screen"] is False

            # Returning to overview/review restores full break screen if it was open
            mw.state = "review"
            assert pomo.is_break_covered() is True
            assert pomo.payload()["break_screen"] is True

            # Manually minimize -> D to deckBrowser -> back to review stays minimized!
            pomo.toggle_break_screen()
            assert pomo.break_screen_hidden is True
            mw.state = "deckBrowser"
            mod.on_state_change("deckBrowser", "review")
            mw.state = "overview"
            mod.on_state_change("overview", "deckBrowser")
            assert pomo.break_screen_hidden is True
            assert pomo.is_break_covered() is False

            # Restore open break screen and verify Overview/DeckBrowser webviews receive overlay HTML via hook
            pomo.toggle_break_screen()
            assert pomo.break_screen_hidden is False
            wc_ov = types.SimpleNamespace(head="", body="")
            mod.on_webview_will_set_content(wc_ov, mw.overview)
            assert "sp-break" in wc_ov.body
            wc_db = types.SimpleNamespace(head="", body="")
            mod.on_webview_will_set_content(wc_db, mw.deckBrowser)
            assert "sp-break" in wc_db.body

            # Back to review, simulate background elapsed time & record break on skip
            mw.state = "review"
            pomo.break_started_wall -= 200
            pomo.break_quiz_sec = 40.0
            pomo.skip()
            assert pomo.mode == mod.FOCUS
            assert mod._menu_actions["break_screen"].isEnabled() is False
            assert len(pomo.today_breaks) >= 1
            last_brk = pomo.today_breaks[-1]
            assert last_brk["quiz_sec"] == 40
            assert last_brk["actual_sec"] >= 195
            assert last_brk["delta_sec"] == last_brk["non_quiz_actual_sec"] - last_brk["target_sec"]

            # Test completing deck simultaneously with focus block -> transitions into overview with break screen
            pomo.completed = 4
            pomo._pending_natural_break = True
            mw.state = "overview"
            mod.on_state_change("overview", "review")
            assert pomo.mode != mod.FOCUS
            assert pomo.break_screen_hidden is False
            assert "eta_time" in pomo.payload()["stats"]
            # Verify _bootstrap_ui_js() injects on pages bypassing webview_will_set_content (SvelteKit congrats)
            assert "if (!window.SteadyPomo" in mw.overview.last_eval
            assert "SteadyPomo.sync(" in mw.overview.last_eval

            # Verify card.start_timer() resets when break cover lifts (Hide break screen / Skip back to review)
            timer_resets = [0]
            mw.state = "review"
            mw.reviewer.card = types.SimpleNamespace(
                id=999, start_timer=lambda: timer_resets.__setitem__(0, timer_resets[0] + 1)
            )
            pomo.push()
            assert pomo.is_break_covered() is True
            before_resets = timer_resets[0]
            pomo.toggle_break_screen()
            assert pomo.is_break_covered() is False
            assert timer_resets[0] == before_resets + 1, "card.start_timer() must reset when break cover lifts"
            pomo.toggle_break_screen()
            # Mixed-session quiz arrival: current question at quiz_index==0 stays stable while new items merge into tail
            first_q = {
                "id": "q_cur_0",
                "question": "Recycled current Q",
                "options": ["A", "B", "C", "D", "E"],
                "correct_index": 0,
                "explanation": "Exp",
                "note_ids": [300],
                "status": "unanswered",
            }
            pomo.quiz_open = True
            pomo.quiz_gen_id += 1
            cur_gen_id = pomo.quiz_gen_id
            pomo.quiz_items = [first_q]
            pomo.quiz_index = 0
            pomo._on_quiz_generated(
                cur_gen_id,
                [
                    {"question": "Incoming 1", "options": ["A", "B", "C", "D", "E"], "correct_index": 1, "explanation": "E1", "note_ids": [301]},
                    {"question": "Incoming 2", "options": ["A", "B", "C", "D", "E"], "correct_index": 2, "explanation": "E2", "note_ids": [302]},
                ],
                "",
            )
            assert pomo.quiz_items[0]["id"] == "q_cur_0", "Current question must stay pinned on screen"
            assert sorted(q["question"] for q in pomo.quiz_items[1:]) == ["Incoming 1", "Incoming 2"]
            pomo.quiz_open = False
            pomo.quiz_items = []

            # Test steadypomo:togglebreakscreen JS message and skip() during overtime
            mod.on_js_message(None, "steadypomo:togglebreakscreen", None)
            assert pomo.break_screen_hidden is True
            mod.on_js_message(None, "steadypomo:togglebreakscreen", None)
            assert pomo.break_screen_hidden is False

            # Simulate overtime (break_expired=True) and skip from floating island -> dismisses cleanly & resets card timer
            pomo.break_expired = True
            pomo.expired_at = 1000.0
            pomo.running = False
            pomo.break_started_wall -= 100
            breaks_before = len(pomo.today_breaks)
            resets_before_skip = timer_resets[0]
            pomo.skip()
            assert pomo.mode == mod.FOCUS
            assert pomo.break_expired is False
            assert len(pomo.today_breaks) == breaks_before + 1
            assert timer_resets[0] == resets_before_skip + 1
            print("QUIZ_FLOW_OK")
        finally:
            mod.quiz.generate_quizzes_for_notes = orig_gen
            mod.threading.Thread = orig_thread
            mod.QTimer.singleShot = orig_single

        # 4. SettingsDialog layout & QuizBankDialog / QuizEditDialog checks
        dlg = mod.SettingsDialog(mw)
        dlg.show()
        app.processEvents()

        # Verify all 9 tabs exist and Quiz is at index 4, Log at index 8
        assert dlg.tabs.count() == 9, f"Expected 9 tabs, got {dlg.tabs.count()}"
        assert dlg.tabs.tabText(mod.QUIZ_TAB_INDEX) == "Quiz"
        assert dlg.tabs.tabText(mod.LOG_TAB_INDEX) == "Log"

        all_issues: list[str] = []
        tab_names = [
            "cards", "timer", "look", "breaks", "quiz",
            "sound", "prayer_times", "telegram", "log",
        ]
        for idx, slug in enumerate(tab_names):
            dlg.tabs.setCurrentIndex(idx)
            app.processEvents()
            page = dlg.tabs.currentWidget()
            inner = page.widget() if isinstance(page, QtWidgets.QScrollArea) else page
            all_issues.extend(check_widget_layout(slug, inner))

        # Verify _load_quiz_models and _test_quiz_llm dispatch back to main thread from a REAL worker thread
        orig_fetch = mod.quiz.fetch_models
        orig_test_conn = mod.quiz.test_connection
        mod.quiz.fetch_models = lambda _b, _k, preset="": ["google/gemini-2.5-flash", "openrouter/free"]
        mod.quiz.test_connection = lambda _b, _k, _m, preset="": "OK"
        try:
            dlg.tabs.setCurrentIndex(mod.QUIZ_TAB_INDEX)
            app.processEvents()

            calls_before = mw.taskman.calls
            dlg._load_quiz_models()
            for _ in range(80):
                app.processEvents()
                if dlg.quiz_load_models_btn.isEnabled():
                    break
                QtCore.QThread.msleep(10)
            assert dlg.quiz_load_models_btn.isEnabled(), "Load models button stayed disabled!"
            assert mw.taskman.calls > calls_before
            assert dlg.quiz_llm_status.text() == "Loaded 2 models."
            assert dlg.quiz_llm_model.count() >= 2

            calls_before = mw.taskman.calls
            dlg._test_quiz_llm()
            for _ in range(80):
                app.processEvents()
                if dlg.quiz_test_llm_btn.isEnabled():
                    break
                QtCore.QThread.msleep(10)
            assert dlg.quiz_test_llm_btn.isEnabled(), "Test button stayed disabled!"
            assert mw.taskman.calls > calls_before
            assert dlg.quiz_llm_status.text() == "Connection OK (OK)"
            print("SETTINGS_ASYNC_DISPATCH_OK")
        finally:
            mod.quiz.fetch_models = orig_fetch
            mod.quiz.test_connection = orig_test_conn

        # Verify break_screen_shortcut, break_on_time_tolerance, and quiz badge checkboxes save cleanly
        dlg.break_screen_shortcut.setKeySequence(mod.QKeySequence("Ctrl+Shift+B"))
        dlg.break_on_time_tolerance.setValue(15)
        dlg.quiz_badge_ready.setChecked(False)
        dlg.quiz_badge_generate.setChecked(True)
        vals = dlg.values()
        assert vals["break_screen_shortcut"] in ("Ctrl+Shift+B", "Meta+Shift+B", "Shift+Ctrl+B") or bool(vals["break_screen_shortcut"])
        assert vals["break_on_time_tolerance_seconds"] == 15
        assert vals["quiz_badge_ready"] is False
        assert vals["quiz_badge_generate"] is True
        dlg.save()
        assert mod.conf()["break_screen_shortcut"] == vals["break_screen_shortcut"]
        assert mod.conf()["break_on_time_tolerance_seconds"] == 15
        assert mod.conf()["quiz_badge_ready"] is False
        assert mod.conf()["quiz_badge_generate"] is True
        assert mod._menu_actions["break_screen"].shortcut().toString() == vals["break_screen_shortcut"]
        # Clear shortcut & tolerance back cleanly
        cfg["break_screen_shortcut"] = ""
        cfg["break_on_time_tolerance_seconds"] = 10
        cfg["quiz_badge_ready"] = True

        dlg.close()

        # Check QuizProfileDialog, QuizBankDialog & QuizEditDialog layout
        prof_dlg = mod.QuizProfileDialog(
            None,
            [],
            index=1,
            parent=dlg,
        )
        prof_dlg.show()
        app.processEvents()
        all_issues.extend(check_widget_layout("quiz_profile_dialog", prof_dlg))
        prof_dlg.close()

        # Verify v0.3.1 web assets, InfoDialog, multi-profile nid: scoping & caches, and stateShortcuts lock
        pomo_html = (ADDON_DIR / "web" / "pomo.html").read_text(encoding="utf-8")
        pomo_css = (ADDON_DIR / "web" / "pomo.css").read_text(encoding="utf-8")
        pomo_js = (ADDON_DIR / "web" / "pomo.js").read_text(encoding="utf-8")
        for needle in (
            "sp-q-reset",
            "sp-q-regen",
            "quizreset",
            "sp-q-regen-modal",
            "sp-q-regen-chip",
            "sp-q-regen-comment",
            "quizdelregenopen",
            "quizdelregensubmit",
            "sp-day-nav",
            "dayprev",
            "daytoday",
            "daynext",
        ):
            assert needle in pomo_html, f"Missing {needle} in pomo.html"
        for needle in (
            "#sp-q-regen-modal",
            ".sp-q-regen-card",
            ".sp-q-regen-chip.sp-on",
            "sp-quiz-in",
            "#sp-day-nav",
            ".sp-day-btn",
            ".sp-q-opt.sp-q-kb-focus",
            "--sp-zoom",
        ):
            assert needle in pomo_css, f"Missing {needle} in pomo.css"
        for needle in (
            "quizdelregen:",
            "quizregenmodal:",
            "quizreset:",
            "meta.nid_profiles",
            'e.target.tagName === "TEXTAREA"',
            "document.documentElement.appendChild(root)",
            "lastChartsSig",
            "lastRenderedQuizKey",
            "lastViewedDay",
            "lastClickedSessionNum",
            "ev.shiftKey",
            "viewed_day_label",
            "confirmQuizOption",
            "ArrowDown",
            "ArrowUp",
            "ArrowLeft",
            "ArrowRight",
            "--sp-zoom",
        ):
            assert needle in pomo_js, f"Missing {needle} in pomo.js"
        for needle in ("sp-q-reset", "sp-q-regen", "quizdelregenopen"):
            assert needle in mod.QuizReviewDialog._PANEL_HTML, f"Missing {needle} in QuizReviewDialog._PANEL_HTML"
        for needle in ("ArrowDown", "ArrowUp", "ArrowLeft", "ArrowRight", "--sp-zoom", "quizreset", "confirmOpt"):
            assert needle in mod.QuizReviewDialog._REVIEW_JS, f"Missing {needle} in QuizReviewDialog._REVIEW_JS"

        # Verify zoom shortcuts default to empty and adjust_break_zoom works cleanly
        assert mod.DEFAULTS["break_zoom_in_shortcut"] == ""
        assert mod.DEFAULTS["break_zoom_out_shortcut"] == ""
        assert mod.DEFAULTS["break_zoom_reset_shortcut"] == ""
        assert dlg.break_zoom_in_shortcut.keySequence().toString() == ""
        assert dlg.break_zoom_out_shortcut.keySequence().toString() == ""
        assert dlg.break_zoom_reset_shortcut.keySequence().toString() == ""
        try:
            assert pomo.adjust_break_zoom(0.1) == 1.1
            assert pomo.payload()["break_zoom"] == 1.1
            for _ in range(20):
                pomo.adjust_break_zoom(0.1)
            assert pomo.payload()["break_zoom"] == 2.0
            for _ in range(30):
                pomo.adjust_break_zoom(-0.1)
            assert pomo.payload()["break_zoom"] == 0.6
            assert pomo.adjust_break_zoom(None) == 1.0
            assert pomo.payload()["break_zoom"] == 1.0
        finally:
            cfg["break_zoom"] = 1.0

        # Verify Log tab 3-page structure (Sessions | Breaks | Calls), NO Clear/Reset Cycle buttons, and no clipped buttons
        from datetime import datetime, timedelta
        dlg.tabs.setCurrentIndex(mod.LOG_TAB_INDEX)
        now_ts = datetime.strptime(mod._study_day_key(), "%Y-%m-%d").replace(hour=14, minute=0).timestamp()
        pomo.history_store.add_api_call({
            "ts": now_ts,
            "call_type": "generate",
            "provider": "openrouter (Google)",
            "model": "google/gemini-2.5-flash",
            "prompt_tokens": 2000,
            "completion_tokens": 500,
            "total_tokens": 2500,
            "cached_tokens": 1000,
            "cost_usd": 0.0042,
            "cost_source": "openrouter",
            "elapsed_ms": 1400,
            "status": "ok",
        })
        dlg._refresh_log_tab()
        app.processEvents()
        assert not hasattr(dlg, "log_clear_btn"), "Clear today's log button must be removed"
        assert not hasattr(dlg, "log_reset_btn"), "Reset cycle button must be removed from Log tab"
        assert hasattr(dlg, "log_all_days_btn") and dlg.log_all_days_btn.isChecked()
        assert hasattr(dlg, "log_date_edit")
        assert dlg.log_table.columnCount() == 8
        assert dlg.breaks_table.columnCount() == 7
        assert dlg.calls_table.columnCount() == 7
        assert dlg.calls_table.rowCount() >= 1

        def _assert_log_buttons_unclipped(page_label: str) -> None:
            dlg_rect = dlg.rect()
            for btn in dlg.findChildren(QtWidgets.QPushButton):
                if not btn.isVisibleTo(dlg):
                    continue
                tl = btn.mapTo(dlg, QtCore.QPoint(0, 0))
                br = QtCore.QRect(tl, btn.size())
                assert dlg_rect.contains(br), f"[{page_label}] Button clipped outside dialog: {btn.text()!r} {br} not in {dlg_rect}"
                sh = btn.sizeHint()
                assert btn.width() >= sh.width(), f"[{page_label}] Button width truncated: {btn.text()!r} {btn.width()} < {sh.width()}"
                assert btn.height() >= sh.height(), f"[{page_label}] Button height truncated: {btn.text()!r} {btn.height()} < {sh.height()}"

        # Page 0: Sessions -> contextual KPIs + bottom action buttons visible
        dlg.log_page_sessions_btn.click()
        app.processEvents()
        assert dlg.log_stack.currentIndex() == 0
        assert dlg._kpi_cards[0][1].text() == "Sessions"
        assert dlg._kpi_cards[3][1].text() == "Avg retention"
        assert dlg.log_gen_quiz_btn.isVisibleTo(dlg)
        assert dlg.log_open_bank_btn.isVisibleTo(dlg)
        _assert_log_buttons_unclipped("log_sessions")

        # Page 1: Breaks -> action buttons hidden, Breaks KPIs active
        dlg.log_page_breaks_btn.click()
        app.processEvents()
        assert dlg.log_stack.currentIndex() == 1
        assert dlg._kpi_cards[0][1].text() == "Breaks"
        assert dlg._kpi_cards[1][1].text().startswith("On time")
        assert not dlg.log_gen_quiz_btn.isVisibleTo(dlg)
        assert not dlg.log_open_bank_btn.isVisibleTo(dlg)
        _assert_log_buttons_unclipped("log_breaks")

        # Page 2: Calls -> Calls KPIs active ($0.0042), real cost column rendered
        dlg.log_page_calls_btn.click()
        app.processEvents()
        assert dlg.log_stack.currentIndex() == 2
        assert dlg._kpi_cards[0][1].text() == "Calls"
        assert dlg._kpi_cards[3][1].text() == "Total cost"
        assert "$" in dlg._kpi_cards[3][0].text()
        assert not dlg.log_gen_quiz_btn.isVisibleTo(dlg)
        _assert_log_buttons_unclipped("log_calls")

        # Return to Sessions page cleanly
        dlg.log_page_sessions_btn.click()
        app.processEvents()

        # Seed a past-day session & break in HistoryStore and verify break-screen day navigation + all-day default pool
        past_dt = datetime.strptime(mod._study_day_key(), "%Y-%m-%d") - timedelta(days=2)
        past_ts = past_dt.replace(hour=15, minute=0, second=0, microsecond=0).timestamp()
        pomo.history_store.add_session({
            "started_ts": past_ts - 600,
            "ended_ts": past_ts,
            "started_at": "14:50",
            "ended_at": "15:00",
            "duration_sec": 600,
            "mode": "cards",
            "cards": 12,
            "target": 12,
            "retention": 92,
            "per_card": 5,
            "again": 1, "hard": 0, "good": 11, "easy": 0, "new": 0,
            "note_ids": [401, 402],
            "break_kind": "short",
        })
        dlg._refresh_log_tab()
        app.processEvents()
        assert dlg.log_table.rowCount() >= 4, "All days log must include historical sessions too"
        # Filter to Today via Today button -> hides 2-day-old session
        dlg._on_log_today()
        app.processEvents()
        assert dlg.log_all_days_btn.isChecked() is False
        today_rows = dlg.log_table.rowCount()
        dlg._on_log_all_days()
        app.processEvents()
        assert dlg.log_table.rowCount() > today_rows

        pomo.mode = mod.SHORT
        pomo.break_screen_hidden = False
        pl_today = pomo.payload()
        assert pl_today["can_prev_day"] is True
        assert pl_today["can_next_day"] is False
        assert pl_today["viewed_is_today"] is True
        assert pl_today["viewed_day_label"] == "Today"
        # Default pool when session_nums=None includes ALL sessions of Today
        all_today_nids = pomo._collect_quiz_note_ids(None)
        for expected_nid in (101, 102, 103, 104):
            assert expected_nid in all_today_nids, f"Default Today pool should contain all sessions (missing {expected_nid})"

        # Jump to previous day via JS command -> views 2 days ago, default pool has [401, 402]
        mod.on_js_message(None, "steadypomo:dayprev", None)
        app.processEvents()
        pl_past = pomo.payload()
        assert pl_past["viewed_is_today"] is False
        assert pl_past["can_next_day"] is True
        assert pomo._collect_quiz_note_ids(None) == [401, 402]
        mod.on_js_message(None, "steadypomo:daytoday", None)
        app.processEvents()
        assert pomo.payload()["viewed_is_today"] is True

        # Verify InfoDialog version, link, and zero layout issues
        info_dlg = mod.InfoDialog(mw)
        info_dlg.show()
        app.processEvents()
        assert mod.ADDON_VERSION in info_dlg.version_label.text()
        all_issues.extend(check_widget_layout("info_dialog", info_dlg))
        info_dlg.close()

        # Verify push() does NOT prepend _bootstrap_ui_js in 'review', and only once per load in 'overview'
        rev_evals = []
        ov_evals = []
        orig_rev_eval = mw.reviewer.web.eval
        orig_ov_eval = mw.overview.web.eval
        mw.reviewer.web.eval = lambda js: rev_evals.append(js)
        mw.overview.web.eval = lambda js: ov_evals.append(js)
        try:
            mw.state = "review"
            pomo.mode = mod.SHORT
            pomo.break_screen_hidden = False
            pomo.push()
            assert rev_evals and "document.getElementById('sp-injected-style')" not in rev_evals[-1]

            mod.on_state_change("overview", "review")
            mw.state = "overview"
            pomo.push()
            assert ov_evals and "document.documentElement.appendChild" in ov_evals[-1]
            pomo.push()
            assert "document.getElementById('sp-injected-style')" not in ov_evals[-1]
        finally:
            mw.reviewer.web.eval = orig_rev_eval
            mw.overview.web.eval = orig_ov_eval
            mw.state = "review"

        # State shortcut locking while regen modal is open
        class DummyShortcut:
            def __init__(self):
                self._enabled = True

            def isEnabled(self):
                return self._enabled

            def setEnabled(self, v):
                self._enabled = bool(v)

        dummy_sc = DummyShortcut()
        mw.stateShortcuts = [dummy_sc]
        mw.state = "review"
        pomo.mode = mod.SHORT
        pomo.break_screen_hidden = False
        mod.on_js_message(None, "steadypomo:quizregenmodal:1", None)
        assert pomo.quiz_regen_modal_open is True
        assert dummy_sc.isEnabled() is False, "mw.stateShortcuts must disable while typing in regen modal"
        mod.on_js_message(None, "steadypomo:quizregenmodal:0", None)
        assert pomo.quiz_regen_modal_open is False
        assert dummy_sc.isEnabled() is True, "mw.stateShortcuts must re-enable after regen modal closes"
        mw.stateShortcuts = []

        # Multi-profile start_quiz, badge meta & single-question delete_and_regenerate_quiz
        orig_find_notes = mw.col.find_notes
        orig_gen2 = mod.quiz.generate_quizzes_for_notes
        orig_regen_single = mod.quiz.regenerate_single_quiz

        try:
            find_calls = []

            def scoped_find_notes(q: str):
                find_calls.append(q)
                assert q.startswith("nid:"), f"Expected nid-scoped query, got: {q}"
                head, rest = q.split(" ", 1)
                pool = [int(x) for x in head[4:].split(",") if x]
                if "deck:USMLE" in rest:
                    return [x for x in pool if x in {101, 102}]
                if "deck:Bio" in rest:
                    return [x for x in pool if x in {300, 301}]
                return pool

            mw.col.find_notes = scoped_find_notes
            cfg["quiz_profiles"] = [
                {"id": "qp_u", "name": "USMLE", "enabled": True, "language": "en", "prompt": "USMLE PROMPT", "scope": "query", "query": "deck:USMLE"},
                {"id": "qp_b", "name": "Bio", "enabled": True, "language": "it", "prompt": "BIO PROMPT", "scope": "query", "query": "deck:Bio"},
            ]
            cfg["quiz_critique_enabled"] = True

            pomo._invalidate_break_caches()
            badge_meta = pomo._quiz_badge_meta(cfg)
            assert badge_meta["nid_profiles"]["101"] == "qp_u"
            assert badge_meta["nid_profiles"]["300"] == "qp_b"
            calls_after_first = len(find_calls)
            assert calls_after_first >= 1
            # Repeat _quiz_badge_meta hit cache -> 0 new find_notes calls!
            _ = pomo._quiz_badge_meta(cfg)
            assert len(find_calls) == calls_after_first, "Expected _profile_partition_cache hit"

            # Verify _break_stats_cache prevents repeated sched.counts() calls on consecutive pushes
            orig_counts = mw.col.sched.counts
            sched_calls = [0]

            def counted_sched():
                sched_calls[0] += 1
                return orig_counts()

            mw.col.sched.counts = counted_sched
            try:
                pomo._invalidate_break_caches()
                pomo.push()
                pomo.push()
                assert sched_calls[0] == 1, f"Expected break stats cache hit (got {sched_calls[0]} calls)"
            finally:
                mw.col.sched.counts = orig_counts

            prof_calls = []
            prof_lock = mod.threading.Lock()

            def fake_multi_gen(notes, min_q, max_q, **kw):
                with prof_lock:
                    prof_calls.append((sorted(n["nid"] for n in notes), kw.get("base_prompt"), kw.get("language"), kw.get("critique_pass")))
                return [{
                    "question": f"Q for {kw.get('base_prompt')}",
                    "options": ["A", "B", "C", "D", "E"],
                    "correct_index": 0,
                    "explanation": "Exp",
                    "note_ids": [notes[0]["nid"]],
                }]

            mod.quiz.generate_quizzes_for_notes = fake_multi_gen

            pomo.start_quiz(session_nums=[1, 4], force_new=True)
            for _ in range(100):
                app.processEvents()
                if not pomo.quiz_loading:
                    break
                QtCore.QThread.msleep(10)
            assert not pomo.quiz_loading, "Multi-profile start_quiz stayed loading"
            assert len(prof_calls) == 2
            assert ([101, 102], "USMLE PROMPT", "en", True) in prof_calls
            assert ([300, 301], "BIO PROMPT", "it", True) in prof_calls
            assert len(pomo.quiz_items) == 2

            # Answer first question (keep sibling score intact), delete & regenerate second question in-place
            first_id = pomo.quiz_items[0]["id"]
            second_old = pomo.quiz_items[1]
            pomo.answer_quiz(first_id, pomo.quiz_items[0]["correct_index"])
            pomo.quiz_index = 1

            regen_calls = []

            def fake_single_regen(notes, rejected, **kw):
                regen_calls.append((notes, rejected["id"], kw.get("feedback"), kw.get("base_prompt"), kw.get("language"), kw.get("critique_pass")))
                return {
                    "question": "Brand new single replacement Q",
                    "options": ["R1", "R2", "R3", "R4", "R5"],
                    "correct_index": 3,
                    "explanation": "Better explanation",
                    "note_ids": [n["nid"] for n in notes],
                }

            mod.quiz.regenerate_single_quiz = fake_single_regen
            mod.on_js_message(
                None,
                f"steadypomo:quizdelregen:{second_old['id']}:Hide%20answer%3A%20please",
                None,
            )
            for _ in range(100):
                app.processEvents()
                if not pomo.quiz_regenerating_id and pomo.quiz_items[1]["id"] != second_old["id"]:
                    break
                QtCore.QThread.msleep(10)
            assert len(regen_calls) == 1
            assert regen_calls[0][1] == second_old["id"]
            assert regen_calls[0][2] == "Hide answer: please"
            assert regen_calls[0][5] is True
            assert pomo.quiz_bank.get(second_old["id"]) is None, "Old quiz must be deleted from bank"
            assert pomo.quiz_index == 1
            assert pomo.quiz_items[0]["id"] == first_id
            assert pomo.quiz_answers[first_id] == pomo.quiz_items[0]["correct_index"]
            pomo.reset_quiz(first_id)
            assert first_id not in pomo.quiz_answers
            assert pomo.quiz_bank.get(first_id)["status"] == "unanswered"
            assert pomo.quiz_items[1]["question"] == "Brand new single replacement Q"
            assert pomo.quiz_items[1]["profile_id"] == second_old["profile_id"]
            pomo.close_quiz()
        finally:
            mw.col.find_notes = orig_find_notes
            mod.quiz.generate_quizzes_for_notes = orig_gen2
            mod.quiz.regenerate_single_quiz = orig_regen_single
            cfg["quiz_profiles"] = None
            cfg["quiz_critique_enabled"] = False
            cfg["quiz_filter_scope"] = "all"
            cfg["quiz_filter_query"] = ""

        pomo.quiz_bank.add_items([
            {
                "question": "Bank dialog sample clinical vignette?",
                "options": ["A", "B", "C", "D", "E"],
                "correct_index": 1,
                "explanation": "Explanation sample",
                "note_ids": [300],
            }
        ])
        bank_dlg = mod.QuizBankDialog(mw)
        bank_dlg.show()
        app.processEvents()
        all_issues.extend(check_widget_layout("quiz_bank_dialog", bank_dlg))
        assert bank_dlg.table.rowCount() >= 1
        assert not hasattr(bank_dlg, "reset_flt_btn"), "Reset filtered button must be removed"
        assert not hasattr(bank_dlg, "clear_flt_btn"), "Clear filtered button must be removed"
        assert hasattr(bank_dlg, "review_sel_btn")

        # Verify pre-filtered QuizBankDialog works
        filtered_bank_dlg = mod.QuizBankDialog(mw, note_ids_filter={300}, filter_label="Session #1")
        assert filtered_bank_dlg.ext_filter_bar.isVisibleTo(filtered_bank_dlg)
        assert filtered_bank_dlg.table.rowCount() >= 1
        filtered_bank_dlg.close()

        # Verify QuizReviewDialog bulk review (shuffled, updates QuizBank directly)
        rev_items = pomo.quiz_bank.all_items()[:2]
        rev_changes = [0]
        rev_dlg = mod.QuizReviewDialog.from_selected_quizzes(
            rev_items, parent=bank_dlg, on_change=lambda: rev_changes.__setitem__(0, rev_changes[0] + 1)
        )
        rev_dlg.show()
        app.processEvents()
        pl_rev = rev_dlg.state_payload()
        assert "break_zoom" in pl_rev and pl_rev["break_zoom"] == 1.0
        cur_rev = pl_rev["current"]
        assert cur_rev is not None
        assert "can_regen" in cur_rev
        rev_dlg.answer_quiz(cur_rev["id"], cur_rev["correct_index"])
        assert pomo.quiz_bank.get(cur_rev["id"])["status"] == "correct"
        assert rev_changes[0] >= 1
        rev_dlg.reset_quiz(cur_rev["id"])
        assert cur_rev["id"] not in rev_dlg.answers
        assert pomo.quiz_bank.get(cur_rev["id"])["status"] == "unanswered"
        rev_dlg.close()

        edit_dlg = mod.QuizEditDialog(pomo.quiz_bank.all_items()[0], bank_dlg)
        edit_dlg.show()
        app.processEvents()
        all_issues.extend(check_widget_layout("quiz_edit_dialog", edit_dlg))
        edit_dlg.close()
        bank_dlg.close()

        # Skip back to FOCUS cleanly if not already in FOCUS
        if pomo.mode != mod.FOCUS:
            pomo.skip()
        assert pomo.mode == mod.FOCUS

        if all_issues:
            print("LAYOUT_ISSUES_FOUND:")
            for issue in all_issues:
                print(" -", issue)
            return 2
        print("ALL_UI_INTEGRATION_CHECKS_PASSED")
        return 0
    finally:
        if state_backup is None:
            if state_file.exists():
                state_file.unlink()
        else:
            state_file.parent.mkdir(parents=True, exist_ok=True)
            state_file.write_bytes(state_backup)
        if history_backup is None:
            if history_file.exists():
                history_file.unlink()
        else:
            history_file.parent.mkdir(parents=True, exist_ok=True)
            history_file.write_bytes(history_backup)
        if bank_backup is None:
            if bank_file.exists():
                bank_file.unlink()
        else:
            bank_file.parent.mkdir(parents=True, exist_ok=True)
            bank_file.write_bytes(bank_backup)


if __name__ == "__main__":
    raise SystemExit(main())
