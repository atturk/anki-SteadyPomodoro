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

            # Pool [10, 30, 40, 50] -> min_total = 2, q1 recycles & covers note 10, uncovered = [30, 40, 50]
            rec, uncov, lo, hi = bank.plan_quiz_session([10, 30, 40, 50], force_new=False)
            self.assertEqual([q["id"] for q in rec], [q1_id])
            self.assertEqual(uncov, [30, 40, 50])
            self.assertEqual((lo, hi), (1, 3))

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


if __name__ == "__main__":
    unittest.main()
