"""Local speaker diarization and the embedding fallback for recorded calls."""
import json
import math
import os
import subprocess
import wave
from pathlib import Path

import av
import numpy as np
import sherpa_onnx as so

from voice_timeline import VoiceTimeline, clean_samples
from speaker_consistency import audit_windows, choose_turns, identify, prototypes, unit


def diarize_path(path, models, threads, progress):
    """Return overlapping speaker turns, or None so the caller can use sherpa.

    Start with the long-chunk preset. Repeated identity conflicts between
    clean voice samples can trigger a second pass with shorter chunks.
    """
    package = Path(models).resolve() / "nemotron-diarization"
    executable = package / "bin" / "nemo-speech.exe"
    model = package / "Nemotron-3-Diarization.q8_0.gguf"
    if not executable.is_file() or not model.is_file():
        progress("Separando vozes com o modelo alternativo local…")
        return None
    progress("Identificando vozes e sobreposições com Nemotron…")
    turns = _native_turns(path, model, executable, threads, "v3-offline")
    if turns is None:
        progress("Nemotron indisponível nesta faixa. Usando a separação local alternativa…")
        return None
    windows = audit_windows(turns)
    embedding_model = Path(models) / "nemo_en_titanet_small.onnx"
    if not windows or not embedding_model.is_file():
        return turns

    def replay():
        progress("Conferindo identidades de voz com janelas mais curtas…")
        return _native_turns(path, model, executable, threads, "v3-streaming")

    try:
        # Read just the selected crops, including when the microphone has been
        # echo-cleaned into a temporary WAV. No voiceprints leave this call.
        with wave.open(str(path), "rb") as src:
            if (src.getnchannels(), src.getsampwidth()) != (1, 2):
                return turns
            extractor = _extractor(embedding_model, threads)
            vectors = [_embedding(extractor, _read_embedding_crop(src, start, end))
                       for start, end, _ in windows]
        return choose_turns(turns,windows,vectors,replay)
    except (OSError, EOFError, wave.Error, ValueError, RuntimeError, av.error.FFmpegError):
        # Optional cross-check: a missing/corrupt secondary runtime must not
        # invalidate a successful primary diarization.
        return turns


def _read_embedding_crop(src, start, end):
    rate = src.getframerate()
    first = min(src.getnframes(), round(start * rate))
    src.setpos(first)
    clip = np.frombuffer(src.readframes(round(end * rate) - first), dtype="<i2")
    if rate != 16000 and len(clip):
        # Resample this crop on its own so native turns stay on the original clock.
        frame = av.AudioFrame.from_ndarray(clip.reshape(1, -1), format="s16", layout="mono")
        frame.sample_rate = rate
        resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
        frames = resampler.resample(frame) + resampler.resample(None)
        clip = np.concatenate([frame.to_ndarray().ravel() for frame in frames]) if frames else clip[:0]
    return clip.astype(np.float32) / 32768


def _native_turns(path, model, executable, threads, preset):
    path = Path(path).resolve()
    try:
        # All staged filenames are ASCII. Relative arguments also work when the
        # installation and data share a non-ANSI username on Windows.
        model_arg = os.path.relpath(model, path.parent)
    except ValueError:  # The library can be on a different Windows drive.
        model_arg = str(model)
    # Modest padding preserves quick handoffs without stretching the preceding
    # speaker into the first word of the next turn.
    command = [str(executable), "diarize", path.name,
               "--model", model_arg, "--device", "cpu",
               "--preset", preset, "--pad-onset", "0.12", "--pad-offset", "0.06",
               "--min-duration-on", "0.24",
               "--format", "json"]
    try:
        result = subprocess.run(
            command, cwd=path.parent, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            env={**os.environ, "OMP_NUM_THREADS": str(max(1, threads))})
        # The native CLI includes the input filename in the local ANSI code page
        # on Windows. Numeric timestamps and speaker IDs are always ASCII.
        segments = json.loads(result.stdout.decode("utf-8", errors="replace"))["segments"]
        if not isinstance(segments, list):
            raise ValueError("invalid native result")
        turns = []
        for segment in segments:
            a, b = float(segment["start"]), float(segment["end"])
            key = int(segment["speaker"])
            if not (math.isfinite(a) and math.isfinite(b) and 0 <= a < b and 1 <= key <= 8):
                raise ValueError("invalid native turn")
            turns.append((a, b, f"voz-{key - 1}"))
        return sorted(turns)
    except (OSError, subprocess.SubprocessError, KeyError, ValueError, TypeError):
        return None


def _extractor(model, threads):
    config = so.SpeakerEmbeddingExtractorConfig(model=str(model),num_threads=min(3,threads))
    return so.SpeakerEmbeddingExtractor(config)


def _embedding(extractor, part):
    if len(part) < 12800:
        return None
    stream = extractor.create_stream()
    stream.accept_waveform(16000,part)
    stream.input_finished()
    if extractor.is_ready(stream):
        return unit(np.asarray(extractor.compute(stream),dtype=np.float32))
    return None


def label_remote(rows,samples,model,threads):
    anchors=[i for i,r in enumerate(rows) if r["end"]-r["start"]>=1.9 and r["text"]!="[Fala a conferir]"]
    if len(anchors)<6:
        return False
    extractor = _extractor(model,threads)
    def embed(start,end):
        return _embedding(extractor, samples[int(start*16000):int(end*16000)])
    if len(anchors)>96:
        anchors=[anchors[i] for i in np.linspace(0,len(anchors)-1,96,dtype=int)]
    known={i:embed(rows[i]["start"],rows[i]["end"]) for i in anchors}
    vectors=[v for v in known.values() if v is not None]
    if len(vectors)<6:
        return False
    centers=prototypes(np.array(vectors))
    if not len(centers):
        return False
    for i,row in enumerate(rows):
        a,b=row["start"],row["end"]
        vector=known[i] if i in known else embed(a,b)
        group=identify(vector,centers,.57 if b-a<1.9 else .51)
        if group is not None and b-a>=4:
            # A change of voice within a sentence must not inherit the louder speaker.
            first=identify(embed(a,a+1.8),centers)
            last=identify(embed(b-1.8,b),centers)
            if any(part is not None and part!=group for part in (first,last)):
                group=None
        row["key"]="incerta" if group is None else f"voz-{group}"
    return True
