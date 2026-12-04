import sys
import unittest
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import Mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import voice_timeline


@dataclass
class Word:
    start: float
    end: float
    word: str
    probability: float = .95


@dataclass
class Segment:
    words: list


class HandoffAlignmentTests(unittest.TestCase):
    def setUp(self):
        # The demo's first handoff: Whisper's "I" starts on the tail of
        # "testing", spans the pause and ends inside the other voice's turn.
        self.audio = np.zeros(12 * 16000, dtype=np.float32)
        self.turns = [(0., 2.43, "a"), (3.07, 5.29, "b"), (5.89, 7.95, "b"), (8.8,11.4,"a")]
        for left, right in [(0.,2.36),(3.21,5.14),(6.04,7.82)]:
            self.audio[int(left*16000):int(right*16000)] = .06
        self.primary = [Segment([Word(1.8,2.22," testing"),Word(2.22,3.30," i")]),
                        Segment([Word(3.30,3.48," will"),Word(3.48,3.72," send")])]
        self.isolated = [Word(3.07,3.33," I"),Word(3.33,3.51," will")]

    def run_alignment(self, words, turns=None):
        timeline = voice_timeline.VoiceTimeline(turns or self.turns, self.audio)
        decoder = Mock(return_value=words)
        result = voice_timeline.realign_handoffs(self.primary, timeline, decoder)
        return result[0].words[1], decoder

    def test_opening_word_is_retimed_only_after_a_matching_isolated_read(self):
        word, decoder = self.run_alignment(self.isolated)
        args = decoder.call_args.args
        self.assertEqual(args[0], 3.07)
        self.assertLessEqual(args[1], 7.95)
        self.assertEqual((word.start, word.end, word.word), (3.07, 3.30, " i"))
        self.assertEqual(self.primary[0].words[1].start, 2.22)

    def test_all_three_demo_handoffs_keep_the_scripted_speaker_sequence(self):
        # Native turn boundaries and original Whisper word intervals from the
        # generated 16.4-second demo. Use silence between turns, as in the WAV.
        turns = [(0,2.43,"a"),(3.07,5.29,"b"),(5.89,7.95,"b"),
                 (8.58,9.17,"a"),(9.81,12.44,"a"),(13.07,15.79,"b")]
        audio = np.zeros(16*16000, dtype=np.float32)
        for left, right, _ in turns:
            audio[int(left*16000):int(right*16000)] = .06
        timeline = voice_timeline.VoiceTimeline(turns,audio)
        cases = [
            (Word(2.22,3.30,"I"), Word(3.30,3.48,"will"), 3.07,"b"),
            (Word(7.80,8.98,"Great"), Word(8.98,10.06,"I"), 8.58,"a"),
            (Word(12.34,13.36,"Let"), Word(13.36,13.57,"us"), 13.07,"b"),
        ]
        for entry, following, onset, key in cases:
            with self.subTest(word=entry.word):
                self.assertEqual(timeline.speaker(entry.start,entry.end), "incerta")
                read = Mock(return_value=[Word(onset,entry.end,entry.word),following])
                result, = voice_timeline.realign_handoffs([Segment([entry,following])],timeline,read)
                self.assertEqual([timeline.speaker(w.start,w.end) for w in result.words], [key,key])

    def test_conflicting_weak_late_or_empty_read_leaves_word_unassigned(self):
        for words in ([], [Word(3.07,3.33,"We"),self.isolated[1]],
                      [self.isolated[0],Word(3.33,3.51,"might")],
                      [Word(3.07,3.33,"I",.2),self.isolated[1]],
                      [Word(3.07,3.84,"I"),Word(3.84,4.12,"will")]):
            with self.subTest(words=words):
                word, decoder = self.run_alignment(words)
                decoder.assert_called_once()
                self.assertEqual(word, self.primary[0].words[1])

    def test_overlap_fast_handoff_and_audible_gap_do_not_trigger_a_read(self):
        for other in ([*self.turns,(2.25,3.26,"guest")],
                      [(0.,3.06,"a"),*self.turns[1:]]):
            _, decoder = self.run_alignment(self.isolated,other)
            decoder.assert_not_called()
        self.audio[int(2.43*16000):int(3.07*16000)] = .08
        _, decoder = self.run_alignment(self.isolated)
        decoder.assert_not_called()

    def test_decoder_never_receives_the_next_guests_audio(self):
        turns = [*self.turns[:2],(5.30,5.88,"guest"),*self.turns[2:]]
        _, decoder = self.run_alignment(self.isolated,turns)
        self.assertLessEqual(decoder.call_args.args[1],5.30)
