import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from speaker_consistency import audit_windows, choose_turns


class SpeakerConsistencyTests(unittest.TestCase):
    def setUp(self):
        # An anonymous output slot merges two readers while another slot
        # switches readers. The count stays at three throughout.
        self.good, self.drift = [], []
        self.vectors = []
        for i in range(30):
            reader = i % 3
            start = i * 2
            old = reader if i < 9 else (0, 0, 1)[reader]
            self.good.append((start, start + 1.6, f"new-{reader}"))
            self.drift.append((start, start + 1.6, f"old-{old}"))
            self.vectors.append(np.eye(3)[reader])

    def select(self, first, second, vectors=None):
        replay = Mock(return_value=second)
        windows = audit_windows(first)
        result = choose_turns(first, windows, self.vectors if vectors is None else vectors, replay)
        return result, replay

    def test_recovers_repeated_identity_swaps_without_knowing_names_or_order(self):
        result, replay = self.select(self.drift, self.good)
        replay.assert_called_once()
        self.assertEqual(result, self.good)

    def test_consistent_rapid_handoffs_do_not_trigger_another_decode(self):
        result, replay = self.select(self.good, self.drift)
        replay.assert_not_called()
        self.assertEqual(result, self.good)

    def test_one_bad_crop_cannot_trigger_relabeling(self):
        vectors = list(self.vectors)
        vectors[0] = vectors[1]
        result, replay = self.select(self.good, self.drift, vectors)
        replay.assert_not_called()
        self.assertEqual(result, self.good)

    def test_rejects_failed_replay_lost_speaker_and_regression_at_a_supported_turn(self):
        bad = list(self.good)
        a, b, _ = bad[0]
        bad[0] = (a, b, "new-2")
        for candidate in (None, self.drift, self.good[::3], bad):
            with self.subTest(candidate=candidate):
                result, replay = self.select(self.drift, candidate)
                replay.assert_called_once()
                self.assertEqual(result, self.drift)

    def test_an_uncorroborated_extra_voice_is_not_used_to_force_a_match(self):
        self.assertEqual(
            self.select(self.drift, self.good, [np.ones(3) / np.sqrt(3)] * 30)[0], self.drift
        )
        self.assertEqual(audit_windows(self.good[:2]), [])

    def test_missing_simultaneous_speech_vetoes_an_otherwise_better_replay(self):
        original = self.drift + [(70, 71, "old-0"), (70, 71, "old-1")]
        with_overlap = self.good + [(70, 71, "new-0"), (70, 71, "new-1")]
        without_overlap = self.good + [(70, 71, "new-0")]
        self.assertEqual(self.select(original, without_overlap)[0], original)
        self.assertEqual(self.select(original, with_overlap)[0], with_overlap)

    def test_only_clean_bounded_samples_are_audited(self):
        turns = [(0, 12, "a"), (0, 12, "b")] + [
            (14 + i * 3, 16 + i * 3, "ab"[i % 2]) for i in range(250)
        ]
        windows = audit_windows(turns)
        self.assertLessEqual(len(windows), 96)
        self.assertTrue(windows)
        self.assertTrue(all(a >= 14 and b - a <= 5 for a, b, _ in windows))
