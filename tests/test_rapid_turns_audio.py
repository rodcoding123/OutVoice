"""Integration regression using OpenSLR LibriSpeech test-clean and local OutVoice models.

From the repository root in PowerShell, with the project Python environment active:

    $env:OUTVOICE_TEST_LIBRISPEECH = 'D:/corpora/test-clean.tar.gz'
    $env:OUTVOICE_TEST_MODELS = 'D:/OutVoice/modelos'
    python -m unittest discover -s tests -p test_rapid_turns_audio.py -v

The model directory defaults to modelos/ in the repository.
"""
from collections import Counter
import csv
import hashlib
import io
import os
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
import wave

import numpy as np


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
RATE = 16000
UTTERANCES = (
    ("6930-75918-0006", "6930-75918-0005", "6930-75918-0004"),
    ("1320-122617-0003", "1320-122617-0012", "1320-122617-0026"),
    ("5639-40744-0032", "5639-40744-0002", "5639-40744-0030"),
)
WAV_SHA256 = "784ca3ab9a815fdef9cc2ba15cd37eda812e18ae867733a92b3b89054f31f80f"


def read_utterances(archive):
    from faster_whisper.audio import decode_audio

    needed = {utterance for reader in UTTERANCES for utterance in reader}
    excerpts = {}
    with tarfile.open(archive, "r|gz") as tar:
        for member in tar:
            path = Path(member.name)
            if path.suffix != ".flac" or path.stem not in needed:
                continue
            signal = decode_audio(io.BytesIO(tar.extractfile(member).read()))
            power = np.mean(signal[:len(signal)//320*320].reshape(-1, 320)**2, axis=1)
            audible = np.flatnonzero(power > max(.00002, .025 * np.percentile(power, 90)))
            clip = signal[audible[0]*320:(audible[-1]+1)*320][:round(6.5*RATE)]
            clip *= .078 / max(.001, np.sqrt(np.mean(clip**2)))
            excerpts[path.stem] = clip
            if len(excerpts) == len(needed):
                break
    if excerpts.keys() != needed:
        raise ValueError(f"Missing test-clean utterances: {sorted(needed - excerpts.keys())}")
    return excerpts


def write_fixture(path, excerpts):
    # Integer sample offsets preserve the byte-for-byte recording from the benchmark.
    pieces = [np.zeros(RATE // 2, dtype="f")]
    end = len(pieces[0])
    reference = []
    for i in range(36):
        utterance = UTTERANCES[i % 3][(i // 3) % 3]
        offset = (i // 9) * 6240
        length = (25280, 40480, 52320, 33920, 22240)[i % 5]
        gap = (5280, 7840, 10400, 12960, 15520)[i % 5]
        clip = excerpts[utterance][offset:offset+length].copy()
        clip[:80] *= np.linspace(0, 1, 80)
        clip[-80:] *= np.linspace(1, 0, 80)
        start = end + gap
        end = start + len(clip)
        reference.append((start, end, utterance.split("-")[0]))
        pieces.extend((np.zeros(gap, dtype="f"), clip))
    pieces.append(np.zeros(RATE // 2, dtype="f"))
    signal = np.concatenate(pieces)
    pcm = np.clip(signal * 32768, -32768, 32767).astype("<i2")
    with wave.open(str(path), "wb") as output:
        output.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        output.writeframes(pcm.tobytes())
    return signal, pcm.astype(np.float32) / 32768, reference


@unittest.skipUnless(sys.platform == "win32" and os.getenv("OUTVOICE_TEST_LIBRISPEECH"),
                     "Set OUTVOICE_TEST_LIBRISPEECH to the local test-clean archive on Windows.")
class RapidTurnsAudioTests(unittest.TestCase):
    def test_three_readers_keep_their_identities_across_36_short_turns(self):
        from remote import diarize_path
        from voice_timeline import VoiceTimeline

        models = Path(os.getenv("OUTVOICE_TEST_MODELS", ROOT / "modelos"))
        for asset in ("nemo_en_titanet_small.onnx", "nemotron-diarization/bin/nemo-speech.exe",
                      "nemotron-diarization/Nemotron-3-Diarization.q8_0.gguf"):
            self.assertTrue((models / asset).is_file(), f"Missing local model asset {models / asset}")
        excerpts = read_utterances(os.environ["OUTVOICE_TEST_LIBRISPEECH"])
        with tempfile.TemporaryDirectory() as tmp:
            audio = Path(tmp) / "rapid-turns.wav"
            signal, samples, reference = write_fixture(audio, excerpts)
            self.assertEqual(hashlib.sha256(audio.read_bytes()).hexdigest(), WAV_SHA256)
            segments = diarize_path(audio, models, 3, lambda _: None)
        self.assertTrue(segments, "The native diarizer returned no speech")
        keys = sorted({key for _, _, key in segments})
        self.assertEqual(len(keys), 3)
        blocks = signal[:len(signal)//160*160].reshape(-1, 160)
        audible = np.mean(blocks**2, axis=1) >= .006**2
        centers = np.arange(len(blocks)) * 160 + 80
        active = np.zeros((len(keys), len(blocks)), dtype=bool)
        for a, b, key in segments:
            active[keys.index(key)] |= (centers >= round(a * RATE)) & (centers < round(b * RATE))

        # Every clip contains only one known reader. Infer its opaque ID on
        # first appearance and require the same, distinct ID on every reappearance.
        readers = {}
        total_covered = 0
        for index, (a, b, reader) in enumerate(reference, 1):
            with self.subTest(turn=index, reader=reader):
                frames = np.flatnonzero(audible & (centers >= a) & (centers < b))
                self.assertGreater(len(frames), 0)
                present = np.flatnonzero(active[:, frames].any(axis=1))
                self.assertEqual(len(present), 1, f"Detected IDs {[keys[i] for i in present]}")
                key = keys[present[0]]
                self.assertEqual(readers.setdefault(reader, key), key)
                covered = frames[active[present[0], frames]]
                self.assertGreaterEqual(len(covered) / len(frames), .80)
                # The first and last supported audible frames must be within 350 ms of speech.
                self.assertLessEqual(covered[0] - frames[0], 35)
                self.assertLessEqual(frames[-1] - covered[-1], 35)
                total_covered += len(covered)
        self.assertEqual(len(set(readers.values())), 3)
        self.assertGreaterEqual(total_covered / audible.sum(), .95)

        # Freeze only the accepted ASR word times. Score the returned anonymous
        # IDs against the independently established reader-to-ID mapping above.
        timeline = VoiceTimeline(segments, samples)
        baseline = Counter()
        correct_words = 0
        words_path = Path(__file__).parent / "fixtures" / "rapid_turn_words.csv"
        with words_path.open(encoding="utf-8", newline="") as file:
            for row in csv.DictReader(file):
                a, b = float(row["start"]), float(row["end"])
                expected = readers[row["reader"]]
                actual = timeline.speaker(a, b)
                baseline[row["baseline"]] += 1
                with self.subTest(word_start=a, word_end=b, baseline=row["baseline"]):
                    self.assertIn(actual, (expected, "incerta"))
                    if row["baseline"] in ("correct", "wrong"):
                        self.assertEqual(actual, expected)
                correct_words += actual == expected
        self.assertEqual(baseline, {"correct": 133, "wrong": 95, "unassigned": 37})
        self.assertGreaterEqual(correct_words, 256)
