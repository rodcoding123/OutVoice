import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from model_setup import ModelSetup


class ModelSetupTests(unittest.TestCase):
    def test_archive_download_and_extraction_estimates_and_existing_models(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "scripts").mkdir()
            asset = {"bundle": "core", "path": "whisper-turbo/model.bin", "bytes": 80}
            archive = {"bundle": "english", "archive": "zip", "bytes": 30, "files": [
                {"path": "parakeet-v2/encoder.int8.onnx", "bytes": 37},
                {"path": "parakeet-v2/tokens.txt", "bytes": 4, "also_accept_installed": {"bytes": 5}},
            ]}
            (root / "scripts/models.lock.json").write_text(json.dumps([asset, archive]), encoding="utf-8")
            setup = ModelSetup(root)
            result = setup.status()
            self.assertEqual((result["download"], result["installedBytes"], result["required"]), (110, 121, 151))
            self.assertFalse(result["coreReady"])

            def install_sample(path, size):
                target = root / "modelos" / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(bytes(size))

            install_sample(asset["path"], 80)
            install_sample(archive["files"][1]["path"], 5)
            result = setup.status()
            self.assertEqual((result["download"], result["required"]), (30, 67))
            self.assertTrue(result["coreReady"])
            self.assertFalse(result["ready"])
            install_sample(archive["files"][0]["path"], 37)
            self.assertTrue(setup.status()["ready"])
            self.assertEqual(setup.status()["download"], 0)
