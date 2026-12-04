import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))


@unittest.skipUnless(all(importlib.util.find_spec(d) for d in ("av", "sherpa_onnx")),
                     "Requires the audio runtime.")
class RemoteAudioTests(unittest.TestCase):
    def test_capture_rate_reaches_identity_check_with_correct_crop_and_rate(self):
        import remote

        primary = [(0.25, 1.5, "voz-0")]
        for rate in (16000, 44100, 48000):
            with self.subTest(rate=rate), tempfile.TemporaryDirectory() as tmp:
                models = Path(tmp)
                package = models / "nemotron-diarization"
                (package / "bin").mkdir(parents=True)
                (package / "bin/nemo-speech.exe").touch()
                (package / "Nemotron-3-Diarization.q8_0.gguf").touch()
                (models / "nemo_en_titanet_small.onnx").touch()
                audio = models / "chamada.wav"
                samples = np.zeros(rate * 2, dtype="<i2")
                samples[rate // 4:rate * 3 // 2] = 8192
                with wave.open(str(audio), "wb") as wav:
                    wav.setparams((1, 2, rate, 0, "NONE", "not compressed"))
                    wav.writeframes(samples.tobytes())

                with (patch.object(remote, "_native_turns", return_value=primary),
                      patch.object(remote, "audit_windows", return_value=primary),
                      patch.object(remote, "_extractor"),
                      patch.object(remote, "_embedding", return_value=np.ones(3)) as embed,
                      patch.object(remote, "choose_turns", return_value=primary) as choose):
                    self.assertIs(remote.diarize_path(audio, models, 1, lambda _: None), primary)
                choose.assert_called_once()
                embed.assert_called_once()
                clip = embed.call_args.args[1]
                self.assertEqual(len(clip), 20000)
                np.testing.assert_allclose(clip, 0.25, atol=0.001)
