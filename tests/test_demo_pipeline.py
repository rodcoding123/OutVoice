"""Opt-in integration regression against the shipped English demo and local ASR models."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))


@unittest.skipUnless(sys.platform == "win32" and os.getenv("OUTVOICE_TEST_DEMO") == "1",
                     "Requires Windows speech voices and the full local model bundle.")
class DemoPipelineTests(unittest.TestCase):
    def test_four_scripted_turns_keep_their_opening_words_and_speakers(self):
        from store import Library
        from worker import run

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            wav = folder / "demo.wav"
            env = dict(os.environ, OUTVOICE_TEST_WAV=str(wav))
            command = "& ./examples/make-demo.ps1 -Destination $env:OUTVOICE_TEST_WAV -PassThru | ConvertTo-Json"
            proc = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
                                  cwd=ROOT, env=env, capture_output=True, check=True)
            expected_count = json.loads(proc.stdout)["VoiceCount"]
            library = Library(folder/"library")
            library.initialize()
            meeting = library.create("Generated speaker regression", "en", "importando")
            self.assertEqual(run(library, meeting, wav), 0, library.meeting(meeting)["detail"])
            rows = library.rows(meeting, limit=-1)

        words = [(token, row["key"]) for row in rows for token in re.findall(r"\w+", row["text"].casefold())]
        self.assertTrue(words)
        self.assertNotIn("incerta", {key for _,key in words})
        self.assertEqual(len({key for _, key in words}), expected_count)
        # Find the four scripted turns independently of ASR row boundaries. In
        # particular, the "I" that commits to Friday belongs with "will send".
        def phrase_owner(phrase):
            tokens = phrase.split()
            matches = [words[i:i+len(tokens)] for i in range(len(words))
                       if [w for w,_ in words[i:i+len(tokens)]] == tokens]
            self.assertEqual(len(matches), 1, phrase)
            keys = {key for _,key in matches[0]}
            self.assertEqual(len(keys), 1, f"Speaker change inside {phrase!r}")
            return keys.pop()

        owners = [phrase_owner(text) for text in
                  ("ready for testing", "i will send", "great i will invite", "let us review")]
        self.assertEqual(owners, [owners[0], owners[1], owners[0], owners[1]])
        self.assertEqual(len(set(owners)), expected_count)
