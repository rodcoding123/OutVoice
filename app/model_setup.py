"""Model catalog and background installation for the Windows desktop."""
from collections import deque
import json
from pathlib import Path
import shutil
import subprocess
import threading

from paths import PYTHON
from store import ROOT


CATALOG = (
    ("Whisper large-v3-turbo", "Transcrição em vários idiomas", "CTranslate2 FP16 · GPU quando disponível, CPU INT8",
     ("whisper-turbo/",)),
    ("Parakeet TDT 0.6B v2", "Segunda leitura de trechos em inglês", "ONNX INT8 · CPU",
     ("parakeet-v2/", "LICENCA-Parakeet")),
    ("Nemotron 3 Diarization", "Quem falou e quando houve sobreposição", "GGUF Q8_0 · CPU",
     ("nemotron-diarization/",)),
    ("TitaNet-S", "Compara amostras da mesma voz ao longo da reunião", "ONNX · CPU",
     ("nemo_en_titanet", "LICENCA-TitaNet")),
    ("pyannote segmentation 3.0", "Separação alternativa de vozes", "ONNX · CPU",
     ("segmentacao.onnx", "LICENCA-segmentacao")),
)


def present(root, entry):
    path = root / entry["path"]
    try:
        size = path.stat().st_size
    except FileNotFoundError:
        return False
    return path.is_file() and size in (entry["bytes"], entry.get("also_accept_installed", {}).get("bytes"))


def requirements(assets, root):
    missing, entries = set(), []
    download = missing_bytes = scratch = 0
    core_ready = True
    for asset in assets:
        files = asset.get("files", [asset])
        entries.extend(files)
        pending = [file for file in files if not present(root, file)]
        if pending:
            if asset["bundle"] == "core":
                core_ready = False
            missing.update(file["path"] for file in pending)
            download += asset["bytes"]
            missing_bytes += sum(file["bytes"] for file in pending)
            if "archive" in asset:
                scratch = max(scratch, asset["bytes"])
    return entries, missing, core_ready, download, missing_bytes, scratch


class ModelSetup:
    def __init__(self, directory=ROOT):
        self.directory = Path(directory)
        self.root = self.directory / "modelos"
        self.script = self.directory / "scripts/fetch-models.py"
        self.assets = json.loads(self.script.with_name("models.lock.json").read_bytes())
        self.voice_assets = [asset for asset in self.assets if asset["bundle"] != "summary"]
        self.summary_assets = [asset for asset in self.assets if asset["bundle"] == "summary"]
        self.process = None
        self.messages = deque(maxlen=1)

    def status(self):
        entries, missing, core_ready, download, missing_bytes, scratch = requirements(self.voice_assets, self.root)
        summary_entries, summary_missing, _, summary_download, summary_bytes, summary_scratch = requirements(
            self.summary_assets, self.root)
        # A direct download becomes its destination with a same-volume move.
        # For archives, allow the largest pending archive in addition to installed files.
        required = missing_bytes + scratch
        free = shutil.disk_usage(self.directory).free
        models = []
        for name, purpose, config, prefixes in CATALOG:
            files = [e for e in entries if e["path"].startswith(prefixes)]
            models.append({"name": name, "purpose": purpose, "config": config,
                           "bytes": sum(e["bytes"] for e in files),
                           "installed": bool(files) and not any(e["path"] in missing for e in files)})
        code = self.process.poll() if self.process else None
        running = self.process is not None and code is None
        detail = next(iter(tuple(self.messages)), "")
        progress = None
        if detail.startswith("{"):
            try:
                progress = json.loads(detail)
                detail = "Baixando " + progress["file"]
            except (json.JSONDecodeError, KeyError):
                progress = None
        summary = {"available": bool(summary_entries), "installed": bool(summary_entries) and not summary_missing,
                   "bytes": sum(e["bytes"] for e in summary_entries), "download": summary_download,
                   "withVoiceRequired": missing_bytes + summary_bytes + max(scratch, summary_scratch)}
        return {"models": models, "summary": summary, "coreReady": core_ready,
                "ready": not missing and not running,
                "running": running, "download": download, "installedBytes": sum(e["bytes"] for e in entries),
                "required": required, "free": free, "detail": detail, "progress": progress,
                "failed": code is not None and code != 0}

    def start(self, include_summary=False):
        status = self.status()
        if status["running"]:
            return status
        if include_summary and not status["summary"]["available"]:
            raise ValueError("O bundle de resumo não está disponível nesta instalação.")
        if status["ready"] and (not include_summary or status["summary"]["installed"]):
            return status
        required = status["summary"]["withVoiceRequired"] if include_summary else status["required"]
        if required > status["free"]:
            raise ValueError("Não há espaço livre suficiente para baixar e extrair os modelos.")
        bundles = [] if status["ready"] else ["--bundle", "all"]
        if include_summary and not status["summary"]["installed"]:
            bundles += ["--bundle", "summary"]
        self.messages.clear()
        self.process = subprocess.Popen(
            [str(PYTHON), "-I", "-B", "-X", "utf8", "-u", str(self.script), "--progress", *bundles],
            cwd=self.directory, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        threading.Thread(target=self._read_log, args=(self.process,), daemon=True).start()
        return self.status()

    def _read_log(self, process):
        with process.stdout:
            for line in process.stdout:
                self.messages.append(line.strip())
        process.wait()
