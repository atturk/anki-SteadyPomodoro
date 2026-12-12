from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ADDON_DIR = Path(__file__).resolve().parent.parent


def _load_module(name: str):
    spec = importlib.util.spec_from_file_location(name, ADDON_DIR / f"{name}.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


quiz = _load_module("quiz")
stats = _load_module("stats")
history = _load_module("history")


class DummyNote:
    def __init__(self, nid: int, fields_dict: dict[str, str]):
        self.id = nid
        self._d = fields_dict

    def keys(self):
        return list(self._d.keys())

    def __getitem__(self, k):
        return self._d[k]


class DummyCol:
    def __init__(self, rev_map: dict[int, tuple], card_to_note: dict[int, int]):
        class DB:
            def __init__(self):
                self._rev_map = rev_map
                self._card_to_note = card_to_note

            def first(self, _sql, cid):
                return self._rev_map.get(cid)

            def scalar(self, sql, cid):
                if "from cards" in sql:
                    return self._card_to_note.get(cid)
                return 2

        self.db = DB()


class TestQuizModule(unittest.TestCase):
    def test_clean_field_and_extract_note(self):
        raw = "<style>.x{color:red}</style><div>{{c1::Furosemide::loop diuretic}} causes <b>hypokalemia</b> [sound:a.mp3]</div>"
        self.assertEqual(quiz.clean_field_text(raw), "Furosemide causes hypokalemia")

        note = DummyNote(
            1001,
            {
                "Text": "Loop diuretics inhibit {{c1::NKCC2}} in the thick ascending limb.",
                "Extra": "<p>Leads to metabolic alkalosis &amp; hypokalemia.</p>",
                "Lecture Notes": "Should be ignored when Text+Extra exist.",
            },
        )
        payload = quiz.extract_note_payload(note, max_chars=700)
        assert payload is not None
        self.assertEqual(payload["nid"], 1001)
        self.assertIn("NKCC2", payload["text"])
        self.assertIn("metabolic alkalosis & hypokalemia", payload["text"])
        self.assertNotIn("Should be ignored", payload["text"])

        long_note = DummyNote(1002, {"Front": "A" * 900, "Back": "B" * 200})
        short = quiz.extract_note_payload(long_note, max_chars=120)
        assert short is not None
        self.assertLessEqual(len(short["text"]), 120)
        self.assertTrue(short["text"].endswith("…"))

    def test_prompt_caching_layout_and_languages(self):
        notes_a = [{"nid": 1, "text": "Concept A"}]
        notes_b = [{"nid": 2, "text": "Concept B"}, {"nid": 3, "text": "Concept C"}]

        sys_it_1 = quiz.build_system_prompt("", language="it")
        sys_it_2 = quiz.build_system_prompt("", language="it")
        self.assertEqual(sys_it_1, sys_it_2)
        self.assertIn("Italian", sys_it_1)
        self.assertNotIn("Concept A", sys_it_1)

        sys_en = quiz.build_system_prompt("", language="en")
        self.assertIn("English", sys_en)
        self.assertIn("NEVER refer to options by letter", sys_en)
        sys_auto = quiz.build_system_prompt("", language="auto")
        self.assertIn("same language", sys_auto)

        user_prompt = quiz.build_user_prompt(notes_b, 1, 2)
        self.assertIn("[Note ID: 2]", user_prompt)
        self.assertIn("[Note ID: 3]", user_prompt)
        self.assertIn("between 1 and 2", user_prompt)
        self.assertNotIn("Concept A", user_prompt)

    def test_parse_quizzes_response(self):
        fenced = """```json
        {
          "quizzes": [
            {
              "question": "A 60-year-old man presents with edema. Next step?",
              "options": ["A) Metoprolol", "B) Digoxin", "C) Furosemide", "D) Morphine", "E) Amlodipine"],
              "correct_index": "C",
              "explanation": "Furosemide treats acute congestion.",
              "note_ids": [101, "102"]
            }
          ]
        }
        ```"""
        parsed = quiz.parse_quizzes_response(fenced, shuffle=False)
        self.assertEqual(len(parsed), 1)
        q = parsed[0]
        self.assertEqual(q["correct_index"], 2)
        self.assertEqual(q["options"], ["Metoprolol", "Digoxin", "Furosemide", "Morphine", "Amlodipine"])
        self.assertEqual(q["note_ids"], [101, 102])

        # With default shuffle=True, correct option text stays pointed to by correct_index
        parsed_shuffled = quiz.parse_quizzes_response(fenced)
        qs = parsed_shuffled[0]
        self.assertEqual(qs["options"][qs["correct_index"]], "Furosemide")
        self.assertEqual(sorted(qs["options"]), sorted(["Metoprolol", "Digoxin", "Furosemide", "Morphine", "Amlodipine"]))

    def test_shuffle_quiz_options_preserves_answer_and_varies_index(self):
        import random

        orig = {
            "id": "q_bias",
            "question": "Which agent blocks NKCC2?",
            "options": ["Furosemide", "Metoprolol", "Lisinopril", "Amlodipine", "Spironolactone"],
            "correct_index": 0,
            "explanation": "Furosemide inhibits NKCC2.",
            "note_ids": [55],
        }
        rng = random.Random(42)
        seen_indices = set()
        for _ in range(30):
            shuffled = quiz.shuffle_quiz_options(orig, rng=rng)
            self.assertEqual(shuffled["options"][shuffled["correct_index"]], "Furosemide")
            self.assertEqual(sorted(shuffled["options"]), sorted(orig["options"]))
            seen_indices.add(shuffled["correct_index"])
        # Original dict must remain untouched
        self.assertEqual(orig["correct_index"], 0)
        self.assertEqual(orig["options"][0], "Furosemide")
        self.assertGreater(len(seen_indices), 1)

    def test_shuffle_quizzes_preserves_items_and_varies_order(self):
        import json
        import random

        items = [
            {"id": f"q{i}", "question": f"Q{i}", "options": ["A", "B", "C", "D", "E"], "correct_index": 0, "note_ids": [i]}
            for i in range(5)
        ]
        rng = random.Random(123)
        orders = set()
        for _ in range(25):
            sh = quiz.shuffle_quizzes(items, rng=rng)
            self.assertEqual(sorted(x["id"] for x in sh), ["q0", "q1", "q2", "q3", "q4"])
            orders.add(tuple(x["id"] for x in sh))
        self.assertGreater(len(orders), 1)
        # Input list order unchanged
        self.assertEqual([x["id"] for x in items], ["q0", "q1", "q2", "q3", "q4"])

        raw_multi = json.dumps({
            "quizzes": [
                {
                    "question": f"Stem {i}",
                    "options": ["A", "B", "C", "D", "E"],
                    "correct_index": 0,
                    "explanation": "Exp",
                    "note_ids": [100 + i],
                }
                for i in range(6)
            ]
        })
        unshuffled = quiz.parse_quizzes_response(raw_multi, shuffle=False)
        self.assertEqual([q["question"] for q in unshuffled], [f"Stem {i}" for i in range(6)])
        parsed_orders = set()
        for _ in range(15):
            parsed = quiz.parse_quizzes_response(raw_multi, shuffle=True)
            self.assertEqual(sorted(q["question"] for q in parsed), [f"Stem {i}" for i in range(6)])
            parsed_orders.add(tuple(q["question"] for q in parsed))
        self.assertGreater(len(parsed_orders), 1)

    def test_verify_and_repair_note_ids(self):
        notes = [
            {"nid": 11, "text": "Asthma is treated with SABA acutely."},
            {"nid": 22, "text": "ACE inhibitors cause cough via bradykinin."},
        ]
        # Case 1: All IDs valid -> repair must NOT be called
        valid_quizzes = [
            {"question": "Q1", "options": ["a", "b", "c", "d", "e"], "correct_index": 0, "explanation": "exp", "note_ids": [22]}
        ]
        called = []
        res1, did_rep1 = quiz.verify_and_repair_note_ids(
            valid_quizzes, notes, repair_caller=lambda s, u: (called.append((s, u)), "{}")[1]
        )
        self.assertFalse(did_rep1)
        self.assertEqual(called, [])
        self.assertEqual(res1[0]["note_ids"], [22])

        # Case 2: Hallucinated ID 999 -> repair MUST be called with pool and fix to valid ID 11
        bad_quizzes = [
            {"question": "Q2", "options": ["a", "b", "c", "d", "e"], "correct_index": 1, "explanation": "exp", "note_ids": [999]}
        ]

        def fake_repair(sys_msg, user_msg):
            called.append((sys_msg, user_msg))
            self.assertIn("Asthma", user_msg)
            self.assertIn("999", user_msg)
            return json.dumps({"assignments": [{"index": 0, "note_ids": [11]}]})

        res2, did_rep2 = quiz.verify_and_repair_note_ids(bad_quizzes, notes, repair_caller=fake_repair)
        self.assertTrue(did_rep2)
        self.assertEqual(len(called), 1)
        self.assertEqual(res2[0]["note_ids"], [11])

    def test_quiz_bank_recycling_edit_reset_delete(self):
        with tempfile.TemporaryDirectory() as tmp:
            bank_path = str(Path(tmp) / "quiz_bank.json")
            bank = quiz.QuizBank(bank_path)
            saved = bank.add_items(
                [
                    {
                        "question": "Vignette 1",
                        "options": ["A1", "B1", "C1", "D1", "E1"],
                        "correct_index": 1,
                        "explanation": "Exp 1",
                        "note_ids": [10],
                    },
                    {
                        "question": "Vignette 2",
                        "options": ["A2", "B2", "C2", "D2", "E2"],
                        "correct_index": 3,
                        "explanation": "Exp 2",
                        "note_ids": [20],
                    },
                ]
            )
            self.assertEqual(len(saved), 2)
            q1_id, q2_id = saved[0]["id"], saved[1]["id"]

            # Pool [10, 30, 40, 50] -> q1 recycles & covers note 10, uncovered = [30, 40, 50]
            rec, uncov, lo, hi = bank.plan_quiz_session([10, 30, 40, 50], force_new=False)
            self.assertEqual([q["id"] for q in rec], [q1_id])
            self.assertEqual(uncov, [30, 40, 50])
            self.assertEqual((lo, hi), (2, 3))

            # Even when recycled >= ceil(N/2), uncovered notes are STILL returned for generation (v0.4.1)
            many_pool = list(range(100, 136))  # 36 notes; cover first 24 with 19 quizzes, leave 12 uncovered
            extra_bank = quiz.QuizBank(str(Path(tmp) / "bank_36.json"))
            extra_bank.add_items([
                {
                    "question": f"Ready Q{i}",
                    "options": ["A", "B", "C", "D", "E"],
                    "correct_index": 0,
                    "explanation": "Exp",
                    "note_ids": [100 + i] + ([119 + (i % 5)] if i < 5 else []),
                }
                for i in range(19)
            ])
            r36, u36, l36, h36 = extra_bank.plan_quiz_session(many_pool, force_new=False)
            self.assertEqual(len(r36), 19)
            self.assertEqual(u36, list(range(124, 136)))
            self.assertEqual((l36, h36), (6, 12))

            # Pool [10, 20] -> both recycled -> zero uncovered generation needed!
            rec2, uncov2, lo2, hi2 = bank.plan_quiz_session([10, 20], force_new=False)
            self.assertEqual({q["id"] for q in rec2}, {q1_id, q2_id})
            self.assertEqual(uncov2, [])
            self.assertEqual((lo2, hi2), (0, 0))

            # force_new=True ignores recycled and regenerates for full pool
            rec3, uncov3, lo3, hi3 = bank.plan_quiz_session([10, 20], force_new=True)
            self.assertEqual(rec3, [])
            self.assertEqual(uncov3, [10, 20])
            self.assertEqual((lo3, hi3), (1, 2))

            # Answer wrong -> no longer recyclable; Reset wrong -> back in recyclable pool!
            bank.mark_answered(q1_id, False)
            self.assertEqual(bank.find_recyclable({10}), [])
            reset_cnt = bank.reset_items(status_filter="wrong")
            self.assertEqual(reset_cnt, 1)
            self.assertEqual([q["id"] for q in bank.find_recyclable({10})], [q1_id])

            # Edit & reload persistence check
            bank.update_item(q2_id, {"question": "Updated Vignette 2", "note_ids": [20, 25]})
            bank2 = quiz.QuizBank(bank_path)
            self.assertEqual(bank2.get(q2_id)["question"], "Updated Vignette 2")
            self.assertEqual(bank2.get(q2_id)["note_ids"], [20, 25])

            # Delete
            self.assertEqual(bank2.delete_items([q1_id]), 1)
            self.assertIsNone(bank2.get(q1_id))

    def test_stats_note_ids_and_undo(self):
        col = DummyCol(
            rev_map={
                101: (3, 1, 4000),
                102: (3, 1, 5000),  # same note as 101 (sibling card)
                103: (1, 1, 6000),  # different note
            },
            card_to_note={101: 9001, 102: 9001, 103: 9002},
        )
        st = stats.SessionStats()
        st.record(col, 101)
        st.record(col, 102)
        st.record(col, 103)
        self.assertEqual(st.note_ids, [9001, 9002])

        # Roundtrip
        st2 = stats.SessionStats()
        st2.from_dict(st.to_dict())
        self.assertEqual(st2.note_ids, [9001, 9002])

        # Undo 103 -> note 9002 removed, 9001 kept
        st2.undo()
        self.assertEqual(st2.note_ids, [9001])
        # Undo 102 (sibling) -> 9001 still kept because 101 remains!
        st2.undo()
        self.assertEqual(st2.note_ids, [9001])
        # Undo 101 -> empty
        st2.undo()
        self.assertEqual(st2.note_ids, [])

    def test_finish_line_deck_eta_and_quiz_avg(self):
        from datetime import datetime

        class EtaDB:
            def first(self, sql, *args):
                if "from revlog r join cards c" in sql:
                    # 20 reviews today in current deck averaging 10s each
                    return (20, 200000)
                return (3, 1, 5000)

        class EtaDecks:
            def current(self):
                return {"id": 42}

            def deck_and_child_ids(self, did):
                return [42, 43]

        class EtaSched:
            day_cutoff = 1900000000

            def counts(self):
                return (10, 0, 30)  # 40 cards remaining -> 2 sessions at 20 cards/session

        col = type("EtaCol", (), {"db": EtaDB(), "decks": EtaDecks(), "sched": EtaSched()})()
        ref = datetime(2026, 12, 6, 15, 0, 0)
        # completed=3, cycle=4 -> next completed+1 = 4 -> 1 long break (900s) + avg_quiz (120s)
        # Plus current break remaining 60s + focus 40 * 10s = 400s
        # Total = 400 + 60 + (900 + 120) = 1480s = 24m 40s -> ~15:24 (rounded 25m)
        res = stats.finish_line(
            col,
            {"per_card": 5},
            1500.0,
            card_mode=True,
            card_target=20,
            completed=3,
            cycle=4,
            short_break_sec=300.0,
            long_break_sec=900.0,
            current_break_remaining=60.0,
            avg_quiz_sec_today=120.0,
            now=ref,
        )
        self.assertEqual(res["left"], 40)
        self.assertEqual(res["sessions_left"], 2)
        self.assertEqual(res["deck_per_card"], 10.0)
        self.assertEqual(res["eta_time"], "15:24")
        self.assertEqual(res["eta_minutes"], 25)

    def test_default_prompt_anti_giveaway_and_no_letter_example(self):
        self.assertIn("word repeats", quiz.DEFAULT_QUIZ_PROMPT.lower())
        self.assertIn("2-step", quiz.DEFAULT_QUIZ_PROMPT.lower())
        ex_marker = quiz.DEFAULT_QUIZ_PROMPT.split("Explanation:", 1)[1]
        for bad in ("A)", "B)", "C)", "D)", "E)"):
            self.assertNotIn(bad, ex_marker)

    def test_single_regen_prompt_and_regenerate_single_quiz(self):
        notes = [{"nid": 701, "text": "Mitral stenosis causes left atrial enlargement and AFib."}]
        rejected = {
            "id": "q_bad",
            "question": "Echo shows left atrial dilation. What favors AFib?",
            "options": ["Atrial dilation", "Aortic stenosis", "AV block", "Pericarditis", "VSD"],
            "correct_index": 0,
            "explanation": "Bad giveaway",
            "note_ids": [701],
        }
        up = quiz.build_single_regen_prompt(notes, rejected, feedback="Answer is in the stem")
        self.assertIn("Echo shows left atrial dilation", up)
        self.assertIn("Answer is in the stem", up)
        self.assertIn("[Note ID: 701]", up)
        self.assertIn("Previous correct option: Atrial dilation", up)

        orig_call_llm = quiz.call_llm
        seen_calls = []

        def fake_call_llm(**kwargs):
            seen_calls.append(kwargs)
            return json.dumps({
                "quizzes": [
                    {
                        "question": "A 42-year-old woman with diastolic rumble at the apex develops palpitations. Where is a thrombus most likely to form?",
                        "options": [
                            "Left atrial appendage",
                            "Right ventricle",
                            "Coronary sinus",
                            "Pulmonary vein",
                            "Descending aorta",
                        ],
                        "correct_index": 0,
                        "explanation": "Left atrial appendage is the main site of stasis.",
                        "note_ids": [999],
                    }
                ]
            })

        # Second call from repair_caller if 999 -> fallback/repair
        def fake_call_llm_with_repair(**kwargs):
            seen_calls.append(kwargs)
            if "Valid Note IDs" in kwargs["user_prompt"]:
                return json.dumps({"assignments": [{"index": 0, "note_ids": [701]}]})
            return fake_call_llm(**kwargs)

        quiz.call_llm = fake_call_llm_with_repair
        try:
            res = quiz.regenerate_single_quiz(
                notes,
                rejected,
                feedback="Hide dilation in stem",
                base_url="https://example.com/v1",
                api_key="k",
                model="m",
                base_prompt="",
                language="en",
            )
            self.assertEqual(res["options"][res["correct_index"]], "Left atrial appendage")
            self.assertEqual(res["note_ids"], [701])
            self.assertIn("Hide dilation in stem", seen_calls[0]["user_prompt"])
            self.assertIn("Strictly follow NBME", seen_calls[0]["system_prompt"])
        finally:
            quiz.call_llm = orig_call_llm

    def test_critique_pass_and_fallback(self):
        notes = [{"nid": 11, "text": "Furosemide inhibits NKCC2."}]
        orig_call_llm = quiz.call_llm
        calls = []

        def fake_call_pass(**kwargs):
            calls.append(kwargs)
            if len(calls) == 1:
                return json.dumps({
                    "quizzes": [{
                        "question": "First draft?",
                        "options": ["Furosemide", "Lisinopril", "Metoprolol", "Digoxin", "Amlodipine"],
                        "correct_index": 0,
                        "explanation": "Furosemide acts on NKCC2.",
                        "note_ids": [11],
                    }]
                })
            return json.dumps({
                "quizzes": [{
                    "question": "Revised vignette testing loop diuretic target?",
                    "options": ["NKCC2", "NCC", "ENaC", "SGLT2", "Na/K ATPase"],
                    "correct_index": 0,
                    "explanation": "Loop diuretics inhibit NKCC2.",
                    "note_ids": [11],
                }]
            })

        quiz.call_llm = fake_call_pass
        try:
            res = quiz.generate_quizzes_for_notes(
                notes, 1, 1,
                base_url="https://example.com/v1", api_key="k", model="m",
                base_prompt="", language="en", critique_pass=True,
            )
            self.assertEqual(len(calls), 2)
            self.assertEqual(res[0]["question"], "Revised vignette testing loop diuretic target?")
            self.assertEqual(res[0]["options"][res[0]["correct_index"]], "NKCC2")
        finally:
            quiz.call_llm = orig_call_llm

        # Critique failure falls back cleanly to pass-1 verified quizzes
        calls.clear()

        def fake_critique_fail(**kwargs):
            calls.append(kwargs)
            if len(calls) == 1:
                return json.dumps({
                    "quizzes": [{
                        "question": "Pass 1 kept safely?",
                        "options": ["Opt1", "Opt2", "Opt3", "Opt4", "Opt5"],
                        "correct_index": 0,
                        "explanation": "Opt1",
                        "note_ids": [11],
                    }]
                })
            raise RuntimeError("Critique timeout")

        quiz.call_llm = fake_critique_fail
        try:
            res2 = quiz.generate_quizzes_for_notes(
                notes, 1, 1,
                base_url="https://example.com/v1", api_key="k", model="m",
                base_prompt="", language="en", critique_pass=True,
            )
            self.assertEqual(res2[0]["question"], "Pass 1 kept safely?")
        finally:
            quiz.call_llm = orig_call_llm

    def test_quiz_profiles_migration_overlaps_and_partitioning(self):
        # Legacy migration when quiz_profiles is absent/None
        legacy = {
            "quiz_language": "en",
            "quiz_prompt": "Custom USMLE prompt",
            "quiz_filter_scope": "query",
            "quiz_filter_query": "deck:USMLE",
        }
        migrated = quiz.get_quiz_profiles(legacy)
        self.assertEqual(len(migrated), 1)
        self.assertEqual(migrated[0]["id"], "qp_default")
        self.assertEqual(migrated[0]["language"], "en")
        self.assertEqual(migrated[0]["prompt"], "Custom USMLE prompt")
        self.assertEqual(migrated[0]["scope"], "query")
        self.assertEqual(migrated[0]["query"], "deck:USMLE")

        # Explicit empty list preserved (e.g. user deleted all rows)
        self.assertEqual(quiz.get_quiz_profiles({"quiz_profiles": []}), [])

        # Overlap & 'all' exclusivity checks
        note_map = {
            "deck:USMLE": [1, 2, 3],
            "deck:Bio": [4, 5],
            "tag:overlap": [3, 4],
            "": [1, 2, 3, 4, 5, 6],
        }
        find_fn = lambda q: note_map[q]

        p_usmle = {"id": "qp_1", "name": "USMLE", "enabled": True, "scope": "query", "query": "deck:USMLE", "language": "it", "prompt": "U"}
        p_bio = {"id": "qp_2", "name": "Bio", "enabled": True, "scope": "query", "query": "deck:Bio", "language": "it", "prompt": "B"}
        p_ov = {"id": "qp_3", "name": "Overlap", "enabled": True, "scope": "query", "query": "tag:overlap", "language": "it", "prompt": "O"}
        p_all = {"id": "qp_4", "name": "All", "enabled": True, "scope": "all", "query": "", "language": "it", "prompt": "A"}

        cnt, conflicts = quiz.check_profile_overlaps(p_bio, [p_usmle], find_fn)
        self.assertEqual((cnt, conflicts), (2, []))

        cnt2, conflicts2 = quiz.check_profile_overlaps(p_ov, [p_usmle, p_bio], find_fn)
        self.assertEqual(cnt2, 2)
        self.assertEqual(len(conflicts2), 2)
        self.assertEqual(conflicts2[0]["overlap"], 1)

        # Disabled profile does not fail on overlap
        p_ov_off = dict(p_ov, enabled=False)
        cnt_off, conflicts_off = quiz.check_profile_overlaps(p_ov_off, [p_usmle, p_bio], find_fn)
        self.assertEqual((cnt_off, conflicts_off), (2, []))

        # 'all' conflicts when another enabled profile exists, even with 0 note overlap
        _, all_conflicts = quiz.check_profile_overlaps(p_all, [p_usmle], find_fn)
        self.assertTrue(all_conflicts and all_conflicts[0]["all_conflict"])

        # Editing existing profile excludes itself
        cnt_self, c_self = quiz.check_profile_overlaps(p_usmle, [p_usmle, p_bio], find_fn, exclude_id="qp_1")
        self.assertEqual((cnt_self, c_self), (3, []))

        # Invalid/empty query raises ValueError
        with self.assertRaises(ValueError):
            quiz.check_profile_overlaps({"id": "x", "name": "X", "scope": "query", "query": ""}, [], find_fn)

        # Runtime partitioning (first row wins if post-save overlap occurs)
        groups = quiz.partition_notes_by_profiles([3, 4, 2, 99, 5], [p_usmle, p_ov, p_bio], find_fn)
        self.assertEqual([(g[0]["id"], g[1]) for g in groups], [
            ("qp_1", [3, 2]),
            ("qp_3", [4]),
            ("qp_2", [5]),
        ])

        # QuizBank preserves profile_id and provides zero-copy unanswered_note_ids()
        with tempfile.TemporaryDirectory() as tmp:
            b = quiz.QuizBank(str(Path(tmp) / "bank.json"))
            saved = b.add_items([
                {
                    "question": "Test?",
                    "options": ["A", "B", "C", "D", "E"],
                    "correct_index": 0,
                    "explanation": "E",
                    "note_ids": [1],
                    "profile_id": "qp_2",
                },
                {
                    "question": "Test 2?",
                    "options": ["A", "B", "C", "D", "E"],
                    "correct_index": 1,
                    "explanation": "E2",
                    "note_ids": [2, 3],
                    "profile_id": "qp_1",
                },
            ])
            self.assertEqual(saved[0]["profile_id"], "qp_2")
            b.mark_answered(saved[1]["id"], True)
            self.assertEqual(b.unanswered_note_ids(), [[1]])
            b2 = quiz.QuizBank(str(Path(tmp) / "bank.json"))
            self.assertEqual(b2.get(saved[0]["id"])["profile_id"], "qp_2")

    def test_scoped_nid_partitioning_and_chunking(self):
        self.assertEqual(quiz.build_scoped_query("deck:USMLE OR tag:high", [10, 20]), "nid:10,20 (deck:USMLE OR tag:high)")
        queries_seen = []

        def fake_scoped_find(q: str):
            queries_seen.append(q)
            if q.startswith("nid:"):
                head, rest = q.split(" ", 1)
                pool = [int(x) for x in head[4:].split(",") if x]
                if "deck:USMLE" in rest:
                    return [x for x in pool if x % 2 == 0]
                return []
            raise AssertionError(f"Unscoped query called in scope_to_pool mode: {q}")

        pool_450 = list(range(1, 451))  # forces 3 chunks (200 + 200 + 50)
        p_even = {"id": "qp_e", "name": "Even", "enabled": True, "scope": "query", "query": "deck:USMLE"}
        p_all = {"id": "qp_all", "name": "Rest", "enabled": True, "scope": "all", "query": ""}

        groups = quiz.partition_notes_by_profiles(
            pool_450, [p_even, p_all], fake_scoped_find, scope_to_pool=True
        )
        self.assertEqual(len(queries_seen), 3, "Expected 3 chunks of <=200 nids and 0 queries for 'all'")
        self.assertEqual(len(groups), 2)
        self.assertEqual(groups[0][0]["id"], "qp_e")
        self.assertEqual(groups[0][1], [x for x in pool_450 if x % 2 == 0])
        self.assertEqual(groups[1][0]["id"], "qp_all")
        self.assertEqual(groups[1][1], [x for x in pool_450 if x % 2 == 1])

    def test_history_store_rollover_rebucketing_migration_and_labels(self):
        from datetime import datetime

        # Rollover hour tests: 2026-12-12 01:30 AM local
        ts_0130 = datetime(2026, 12, 12, 1, 30, 0).timestamp()
        self.assertEqual(history.study_day_for_ts(ts_0130, rollover_hour=4), "2026-12-11")
        self.assertEqual(history.study_day_for_ts(ts_0130, rollover_hour=0), "2026-12-12")

        self.assertEqual(history.format_day_label("2026-12-12", "2026-12-12"), "Today")
        self.assertEqual(history.format_day_label("2026-12-11", "2026-12-12"), "Yesterday")
        self.assertEqual(history.format_day_label("2026-12-10", "2026-12-12"), "10 Dec")

        with tempfile.TemporaryDirectory() as tmp:
            hpath = str(Path(tmp) / "history.json")
            st = history.HistoryStore(hpath)
            ts_dec10 = datetime(2026, 12, 10, 15, 0, 0).timestamp()
            st.add_session({"started_ts": ts_dec10 - 600, "ended_ts": ts_dec10, "cards": 12, "note_ids": [1, 2]})
            st.add_session({"started_ts": ts_0130 - 600, "ended_ts": ts_0130, "cards": 10, "note_ids": [3, 4]})
            st.add_break({"started_ts": ts_dec10, "ended_ts": ts_dec10 + 180, "actual_sec": 180, "target_sec": 180})

            # Rollover 4 -> Dec 10 + Dec 11
            by_day_4 = st.sessions_by_day(rollover_hour=4)
            self.assertEqual(list(by_day_4.keys()), ["2026-12-10", "2026-12-11"])
            self.assertEqual(by_day_4["2026-12-10"][0]["num"], 1)
            self.assertEqual(by_day_4["2026-12-11"][0]["note_ids"], [3, 4])

            # Changing Anki rollover hour to 0 dynamically moves 01:30 AM session to Dec 12!
            by_day_0 = st.sessions_by_day(rollover_hour=0)
            self.assertEqual(list(by_day_0.keys()), ["2026-12-10", "2026-12-12"])

            # Reload persistence + pop_last_session + migrate_legacy_day deduplication
            st2 = history.HistoryStore(hpath)
            self.assertEqual(len(st2.sessions), 2)
            st2.migrate_legacy_day(
                "2026-12-10",
                [
                    {"ended_at": "15:00", "cards": 12, "note_ids": [1, 2]},  # duplicate -> skipped
                    {"ended_at": "17:00", "cards": 8, "note_ids": [5]},      # new -> migrated
                ],
                [],
                rollover_hour=4,
            )
            self.assertEqual(len(st2.sessions_by_day(4)["2026-12-10"]), 2)
            popped = st2.pop_last_session()
            assert popped is not None
            self.assertEqual(popped["note_ids"], [3, 4])

    def test_llm_call_logging_and_history_api_calls(self):
        from datetime import datetime

        with tempfile.TemporaryDirectory() as tmp:
            hpath = str(Path(tmp) / "history.json")
            st = history.HistoryStore(hpath)
            recorded_ids = []

            def _on_call(rec):
                saved = st.add_api_call(rec)
                recorded_ids.append(saved["id"])
                return saved["id"]

            def _on_upd(cid, upd):
                st.update_api_call(cid, upd)

            quiz.set_llm_call_logger(_on_call, _on_upd)
            orig_http = quiz._http_json
            seen_payloads = []
            try:
                # 1. OpenRouter inline cost + cached tokens
                def fake_or(url, headers, payload=None, timeout=90):
                    seen_payloads.append((url, payload))
                    return {
                        "id": "gen-or-123",
                        "model": "google/gemini-2.5-flash",
                        "provider": "Google AI Studio",
                        "choices": [{"message": {"content": "OK"}}],
                        "usage": {
                            "prompt_tokens": 200,
                            "completion_tokens": 50,
                            "total_tokens": 250,
                            "cost": 0.0042,
                            "prompt_tokens_details": {"cached_tokens": 120},
                        },
                    }

                quiz._http_json = fake_or
                out = quiz.call_llm(
                    base_url="https://openrouter.ai/api/v1",
                    api_key="or-key",
                    model="google/gemini-2.5-flash",
                    system_prompt="sys",
                    user_prompt="usr",
                    preset="openrouter",
                    call_type="generate",
                )
                self.assertEqual(out, "OK")
                self.assertEqual(seen_payloads[-1][1].get("usage"), {"include": True})
                or_call = st.api_calls[-1]
                self.assertEqual(or_call["cost_usd"], 0.0042)
                self.assertEqual(or_call["cost_source"], "openrouter")
                self.assertEqual(or_call["cached_tokens"], 120)
                self.assertEqual(or_call["provider"], "openrouter (Google AI Studio)")

                # 2. Ollama local -> $0.00
                quiz._http_json = lambda url, headers, payload=None, timeout=90: {
                    "model": "llama3.2",
                    "choices": [{"message": {"content": "OK"}}],
                    "usage": {"prompt_tokens": 80, "completion_tokens": 20, "total_tokens": 100},
                }
                quiz.call_llm(
                    base_url="http://localhost:11434/v1",
                    api_key="",
                    model="llama3.2",
                    system_prompt="sys",
                    user_prompt="usr",
                    preset="ollama",
                    call_type="test",
                )
                self.assertEqual(st.api_calls[-1]["cost_usd"], 0.0)
                self.assertEqual(st.api_calls[-1]["cost_source"], "local")

                # 3. Direct OpenAI -> real tokens, cost_usd None (no estimate)
                quiz._http_json = lambda url, headers, payload=None, timeout=90: {
                    "model": "gpt-4.1-mini",
                    "choices": [{"message": {"content": "OK"}}],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 30, "total_tokens": 130},
                }
                quiz.call_llm(
                    base_url="https://api.openai.com/v1",
                    api_key="oa-key",
                    model="gpt-4.1-mini",
                    system_prompt="sys",
                    user_prompt="usr",
                    preset="openai",
                    call_type="critique",
                )
                self.assertIsNone(st.api_calls[-1]["cost_usd"])
                self.assertEqual(st.api_calls[-1]["cost_source"], "unavailable")
                self.assertEqual(st.api_calls[-1]["total_tokens"], 130)

                # Update + reload persistence + day bucketing
                ts_old = datetime(2026, 12, 10, 12, 0, 0).timestamp()
                added_old = st.add_api_call({
                    "ts": ts_old, "call_type": "generate", "provider": "openrouter",
                    "model": "m", "prompt_tokens": 10, "completion_tokens": 5, "cost_usd": None,
                })
                self.assertTrue(st.update_api_call(added_old["id"], {"cost_usd": 0.0019, "cost_source": "openrouter"}))
                st_reloaded = history.HistoryStore(hpath)
                self.assertEqual(len(st_reloaded.api_calls), 4)
                by_day = st_reloaded.api_calls_by_day(4)
                self.assertEqual(by_day["2026-12-10"][0]["cost_usd"], 0.0019)
            finally:
                quiz._http_json = orig_http
                quiz.set_llm_call_logger(None, None)


if __name__ == "__main__":
    unittest.main()
