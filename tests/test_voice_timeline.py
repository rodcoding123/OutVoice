import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from voice_timeline import VoiceTimeline, clean_samples


class VoiceTimelineTests(unittest.TestCase):
    def test_handoffs_and_simultaneous_speech_are_distinct(self):
        timeline = VoiceTimeline([(0, 4, "first"), (4, 9, "second"), (8, 12, "third")])
        self.assertFalse(timeline.overlaps(3.8, 4.2))
        self.assertEqual(timeline.speaker(3.8, 4.2), "incerta")
        self.assertEqual(timeline.speaker(4.2, 4.8), "second")
        self.assertTrue(timeline.overlaps(8.2, 8.8))
        self.assertEqual(timeline.speaker(8.2, 8.8), "incerta")

    def test_audition_excerpts_require_audible_exclusive_turns(self):
        rate = 16000
        audio = np.zeros(16 * rate, dtype=np.float32)
        time = np.arange(3 * rate) / rate
        tone = 0.06 * np.sin(2 * np.pi * 220 * time)
        audio[rate:4 * rate] = tone
        audio[7 * rate:10 * rate] = tone
        turns = [(0, 5, "reader"), (4, 7, "interruption"), (6, 11, "reader"),
                 (11, 16, "silent")]

        clips = clean_samples(turns, audio)
        self.assertEqual(set(clips), {"reader"})
        self.assertEqual(len(clips["reader"]), 2)
        for clip, (earliest, latest) in zip(clips["reader"], [(0, 4), (7, 11)]):
            self.assertLessEqual(earliest, clip["start"])
            self.assertLess(clip["start"], clip["end"])
            self.assertLessEqual(clip["end"], latest)
