import ctypes
import os
from dataclasses import replace
from functools import lru_cache
from pathlib import Path

import ctranslate2
import numpy as np
from faster_whisper import WhisperModel
from faster_whisper.vad import VadOptions, get_speech_timestamps, get_vad_model

RATE = 16000
VAD_PROFILES = {
    "microfone": VadOptions(threshold=.48, neg_threshold=.30, min_speech_duration_ms=80,
                            min_silence_duration_ms=320, speech_pad_ms=220, max_speech_duration_s=22),
    "chamada": VadOptions(threshold=.54, neg_threshold=.36, min_speech_duration_ms=96,
                          min_silence_duration_ms=380, speech_pad_ms=180, max_speech_duration_s=22),
    "arquivo": VadOptions(threshold=.6, neg_threshold=.45, min_speech_duration_ms=160,
                          min_silence_duration_ms=420, speech_pad_ms=220, max_speech_duration_s=22),
}


@lru_cache(maxsize=1)
def windows_blas():
    """Use installed CUDA libraries only within this worker process."""
    roots = [Path.home() / "AppData/Local/Programs/Ollama/lib/ollama/cuda_v12",
             Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Ollama/lib/ollama/cuda_v12"]
    if os.environ.get("CUDA_PATH"):
        roots.insert(0, Path(os.environ["CUDA_PATH"]) / "bin")
    for root in roots:
        names = ("cublasLt64_12.dll", "cublas64_12.dll")
        if not all((root / n).is_file() for n in names):
            continue
        try:
            with os.add_dll_directory(str(root)):
                return tuple(ctypes.WinDLL(str(root / n)) for n in names)
        except OSError:
            continue
    return ()


def load_model(directory, threads, progress):
    options = dict(model_size_or_path=str(directory), local_files_only=True, cpu_threads=threads)
    try:
        if ctranslate2.get_cuda_device_count():
            windows_blas()
            model = WhisperModel(device="cuda", compute_type="float16", **options)
            # Listing a GPU does not guarantee that its inference libraries can be loaded.
            mel_bins = model.feature_extractor.mel_filters.shape[0]
            model.encode(np.zeros((mel_bins, 3000), dtype=np.float32))
            return model
    except (OSError, RuntimeError):
        progress("Usando transcrição local na CPU…")
    return WhisperModel(device="cpu", compute_type="int8", **options)


def _microphone_voice(power, probabilities):
    if power >= 10 ** (-30 / 10):
        threshold, frames = .50, 2
    elif power >= 10 ** (-36 / 10):
        threshold, frames = .85, 2
    else:
        threshold, frames = .94, 4
    if len(probabilities) < frames:
        return False
    runs = np.convolve((probabilities >= threshold).astype(np.int8), np.ones(frames, np.int8), "valid")
    return bool(np.any(runs == frames))


def confirmed_voice(clip, track="arquivo", core=None):
    count = len(clip) // 320
    if not count:
        return False
    frames = clip[:count * 320].reshape(-1, 320)
    power = np.percentile(np.mean(frames * frames, axis=1), 90)
    if track != "microfone" and power >= 10 ** (-43 / 10):
        return True
    # Quiet but clear speech can pass even below the ordinary room-noise level.
    if power < 10 ** (-70 / 10):
        return False
    padded = np.pad(clip, (0, (-len(clip)) % 512))
    probabilities = np.asarray(get_vad_model()(padded)).reshape(-1)
    if track == "microfone":
        if core is not None:
            probabilities = probabilities[core]
        return _microphone_voice(power, probabilities)
    if track == "arquivo":
        return np.count_nonzero(probabilities >= .94) >= 5
    # Two adjacent high-confidence frames can carry a quiet one-syllable
    # reply. Require continuity here because this bypasses the room-noise floor.
    return bool(np.any((probabilities[1:] >= .86) & (probabilities[:-1] >= .86)))


def _short_replies(samples, spans):
    """Recheck isolated mic activity with fresh Silero state after a long quiet stretch."""
    frame = 320
    count = len(samples) // frame
    if count < 3:
        return []
    frames = samples[:count * frame].reshape(count, frame)
    activity = np.einsum("ij,ij->i", frames, frames) / frame > 1e-5
    for span in spans:
        activity[span["start"] // frame:(span["end"] + frame-1) // frame] = False
    active = np.flatnonzero(activity)
    if not len(active):
        return []
    recovered = []
    for group in np.split(active, np.flatnonzero(np.diff(active) > 6) + 1):
        if len(group) < 3 or group[-1] - group[0] > 65:
            continue
        start = max(0, (int(group[0])-11) * frame)
        end = min(len(samples), (int(group[-1])+12) * frame)
        clip = samples[start:end]
        # Only confirm on the candidate itself; padding may contain an
        # already-detected adjacent turn and must not validate a room click.
        left = (group[0]*frame - start)//512
        right = ((group[-1]+1)*frame - start + 511)//512
        if confirmed_voice(clip, "microfone", slice(left,right)):
            recovered.append(dict(start=start, end=end))
    return recovered


def speech_windows(samples, track="arquivo"):
    if not len(samples):
        return []
    spans = get_speech_timestamps(samples, VAD_PROFILES[track])
    spans = [span for span in spans if confirmed_voice(samples[span["start"]:span["end"]], track)]
    if track == "microfone":
        spans = sorted([*spans, *_short_replies(samples, spans)], key=lambda span: span["start"])
    windows = []
    for span in spans:
        a, b = span["start"], span["end"]
        # Keep nearby phrases in context. Preserve each original clock, including pauses.
        if windows and a - windows[-1][1] < 1.1 * RATE and b - windows[-1][0] <= 24 * RATE:
            windows[-1] = (windows[-1][0], max(windows[-1][1], b))
        else:
            windows.append((a, b))
    return windows


def resolve_language(model, samples, windows, lang):
    if lang != "auto" or not windows:
        return lang
    parts, remaining = [], 30 * RATE
    for a, b in sorted(windows, key=lambda pair: pair[1] - pair[0], reverse=True):
        part = samples[a:min(b, a + remaining)]
        parts.append(part)
        remaining -= len(part)
        if not remaining:
            break
    language, _, _ = model.detect_language(audio=np.concatenate(parts))
    return language


def decode(model, samples, windows, lang, track, progress, hotwords=None):
    lang = resolve_language(model, samples, windows, lang)
    result = []
    for a, b in windows:
        step = "Conferindo vocabulário" if hotwords else "Transcrevendo"
        progress(f"{step} · {track} · {int(100 * a / len(samples))}%")
        segments, _ = model.transcribe(samples[a:b], language=lang, word_timestamps=True,
                                       temperature=0, beam_size=5, condition_on_previous_text=False,
                                       vad_filter=False, repetition_penalty=1.03, hotwords=hotwords)
        for seg in segments:
            if not seg.words or seg.avg_logprob < -1.2 or seg.compression_ratio > 2.4:
                continue
            confidence = np.mean([w.probability for w in seg.words])
            if confidence < .38 or (seg.no_speech_prob > .70 and seg.avg_logprob < -.8):
                continue
            words = [replace(w, start=min(b/RATE, max(a/RATE, a/RATE + w.start)),
                             end=min(b/RATE, max(a/RATE, a/RATE + w.end))) for w in seg.words]
            result.append(replace(seg, start=words[0].start, end=words[-1].end, words=words))
    return result
