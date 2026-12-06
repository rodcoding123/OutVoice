import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from store import Library


@unittest.skipUnless(sys.platform == "win32", "Windows desktop service")
class DesktopAssistBindingTests(unittest.TestCase):
    def setUp(self):
        from desktop_service import DesktopService

        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.library = Library(directory.name)
        self.library.initialize()
        self.service = DesktopService(self.library)
        self.service.assist = Mock()
        self.service.assist.status.return_value = {}
        self.service.assist.preparation.return_value = None
        self.language_model = Mock(error="", ready=True)
        decoder = patch("desktop_service.LiveAudio", return_value=self.language_model)
        self.addCleanup(decoder.stop)
        decoder.start()
        self.recorder = Mock()
        self.recorder.stop.return_value = ""
        self.recorder.tracks = [SimpleNamespace(live=None,meter_db=-100.,meter_time=0.) for _ in range(2)]
        self.recorder.started = time.perf_counter()
        self.capture = SimpleNamespace(Recorder=Mock(return_value=self.recorder),
                                       devices=lambda: ([{"index": 2}], [{"index": 3}]))
        modules = patch.dict(sys.modules, {"capture": self.capture})
        self.addCleanup(modules.stop)
        modules.start()
        self.binding = self.library.save_assist_binding("Mara7el", "Eye", "claude",
                                                        "12345678-1234-1234-1234-123456789abc", True)

    def test_recording_uses_the_saved_project_after_capture_opens(self):
        plan = self.library.prepare_call("Demo", "en", "", [], client="mara7el", project="eye")
        mid = self.service.start("Demo", "en", mic=2, output=3, planId=plan["id"])["id"]
        self.service.assist.prepare.assert_called_once_with(mid, self.binding["session"], "claude", True)
        self.service.assist.start.assert_not_called()
        self.assertTrue(all(t.live is self.language_model for t in self.recorder.tracks))
        self.assertEqual(self.service.meeting(mid)["assistBinding"], self.binding)
        self.service.stop_capture(process=False)
        self.service.assist.discard_preparation.assert_called_once_with(mid)
        self.assertIsNone(self.service.active_binding)

    def test_explicit_link_works_without_a_briefing_and_can_be_skipped(self):
        self.service.start("Unlinked", "en", mic=2, output=3, assistBindingId="")
        self.service.assist.prepare.assert_not_called()
        self.service.stop_capture(process=False)
        mid = self.service.start("Linked", "en", mic=2, output=3, assistBindingId=self.binding["id"])["id"]
        self.service.assist.prepare.assert_called_once_with(mid, self.binding["session"], "claude", True)

    def test_failed_capture_keeps_briefing_and_starts_no_preparation(self):
        plan = self.library.prepare_call("Demo", "en", "", [], client="Mara7el", project="Eye")
        self.capture.Recorder.side_effect = OSError("Unavailable")
        with self.assertRaises(OSError):
            self.service.start("Demo", "en", mic=2, output=3, planId=plan["id"])
        self.service.assist.prepare.assert_not_called()
        self.assertEqual(self.library.next_call()["id"], plan["id"])
        self.assertIsNone(self.service.active_binding)

    def test_preparation_failure_does_not_interrupt_recording(self):
        self.service.assist.prepare.side_effect = RuntimeError("Cannot start provider")
        mid = self.service.start("Linked", "en", mic=2, output=3, assistBindingId=self.binding["id"])["id"]
        self.assertEqual(self.library.meeting(mid)["state"], "gravando")
        self.assertEqual(self.service.status()["boundAssist"], {"state": "error", "provider": "claude"})
        self.recorder.stop.assert_not_called()
