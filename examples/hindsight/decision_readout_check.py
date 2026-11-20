"""Run inside the decision image; no weights or GPU are required."""

import unittest
from types import SimpleNamespace

from hindsight_decision.typed import SlotMismatch, slot_rows


class ReadoutCheck(unittest.TestCase):
    def setUp(self):
        # The first colon belongs to context, while the next two are question slots.
        self.request = SimpleNamespace(
            ids=[10, 25, 20, 25, 30, 25, 40],
            questions=[SimpleNamespace(slot=3), SimpleNamespace(slot=5)],
        )

    def test_both_layouts_read_identical_question_logits(self):
        full_logits = [[token * 10 + column for column in range(3)] for token in range(7)]
        step_logits = [full_logits[token] for token in (1, 3, 5)]
        full = [full_logits[i] for i in slot_rows(self.request, 25, len(full_logits))]
        step = [step_logits[i] for i in slot_rows(self.request, 25, len(step_logits))]
        self.assertEqual(full, [[30, 31, 32], [50, 51, 52]])
        self.assertEqual(step, full)

    def test_unknown_layout_is_rejected(self):
        for row_count in (0, 2, 4, 6, 8):
            with self.subTest(rows=row_count), self.assertRaises(SlotMismatch):
                slot_rows(self.request, 25, row_count)

    def test_non_slot_question_is_rejected(self):
        invalid = SimpleNamespace(ids=self.request.ids, questions=[SimpleNamespace(slot=2)])
        for row_count in (3, 7):
            with self.subTest(rows=row_count), self.assertRaises(SlotMismatch):
                slot_rows(invalid, 25, row_count)

    def test_question_order_is_preserved(self):
        reversed_questions = SimpleNamespace(
            ids=self.request.ids,
            questions=[SimpleNamespace(slot=5), SimpleNamespace(slot=3)],
        )
        self.assertEqual(slot_rows(reversed_questions, 25, 7), [5, 3])
        self.assertEqual(slot_rows(reversed_questions, 25, 3), [2, 1])


if __name__ == "__main__":
    unittest.main()
