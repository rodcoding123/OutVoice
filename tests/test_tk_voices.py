import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from store import Library


@unittest.skipUnless(sys.platform == "win32", "The Tk desktop app runs on Windows.")
class VoiceViewTests(unittest.TestCase):
    def open_meeting(self, keys):
        import tkinter as tk
        from main import App

        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        library = Library(Path(directory.name))
        library.initialize()
        mid = library.create("Ensaio", "pt", "processando")
        library.save(mid, [
            dict(start=i, end=i+1, key=key, text=f"Fala {i}",
                 track="microfone" if key.startswith("mic-") else "arquivo")
            for i, key in enumerate(keys, 1)
        ], len(keys)+1)
        if "remoto" in keys:
            library.rename(mid, "remoto", "Ana")
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        return App(root, library)

    def test_only_identified_voices_appear_in_voice_list(self):
        app = self.open_meeting(["voz-0", "incerta", "remoto", "mic-incerta", "voz-1"])
        self.assertEqual(app.voice_tree.get_children(), ("voz-0", "remoto", "voz-1"))
        self.assertEqual(app.voice_tree.set("remoto", "who"), "Ana")
        self.assertEqual(len(app.speech_tree.get_children()), 5)
        app.speech_tree.selection_set("2")
        with patch("main.ask_name", return_value="Ana"):
            app.fix_segment()
        self.assertEqual(set(app.voice_tree.get_children()), {"voz-0", "remoto", "voz-1"})
        self.assertEqual(app.voice_tree.set("remoto", "count"), "2")
        self.assertEqual(app.speech_tree.set("4", "who"), "Microfone a conferir")

    def test_assigning_an_uncertain_utterance_creates_only_one_voice(self):
        app = self.open_meeting(["incerta", "mic-incerta"])
        self.assertEqual(app.voice_tree.get_children(), ())
        app.speech_tree.selection_set("2")
        with patch("main.ask_name", return_value="Bia") as dialog:
            app.fix_segment()
        self.assertEqual(dialog.call_args.args[-1], "")
        voice, = app.voice_tree.get_children()
        self.assertEqual(app.voice_tree.set(voice, "who"), "Bia")
        self.assertEqual(app.voice_tree.set(voice, "count"), "1")
        self.assertEqual(app.speech_tree.set("1", "who"), "Voz a conferir")
