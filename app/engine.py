import os
import tempfile
import wave
from dataclasses import dataclass
from pathlib import Path

import av
import numpy as np
import sherpa_onnx as so
from faster_whisper.audio import decode_audio

import asr
import echo
from review import review_track
from remote import label_remote, diarize_path, VoiceTimeline, clean_samples
from voice_timeline import realign_handoffs
from store import ROOT, apply_spellings, vocabulary

MODELS = ROOT / "modelos"
THREADS = min(6, max(1, (os.cpu_count() or 2) // 2))


def import_track(source, folder):
    temp = folder / "importando.tmp"
    with av.open(str(source)) as media, wave.open(str(temp), "wb") as out:
        if not media.streams.audio:
            raise ValueError("O arquivo selecionado não contém áudio.")
        out.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
        for frame in media.decode(audio=0):
            for chunk in resampler.resample(frame):
                out.writeframesraw(chunk.to_ndarray().tobytes())
        for chunk in resampler.resample(None):
            out.writeframesraw(chunk.to_ndarray().tobytes())
        if not out.tell():
            raise ValueError("A faixa de áudio está vazia.")
    temp.replace(folder / "arquivo.wav")


def diarize(samples, progress):
    config = so.OfflineSpeakerDiarizationConfig(
        segmentation=so.OfflineSpeakerSegmentationModelConfig(
            pyannote=so.OfflineSpeakerSegmentationPyannoteModelConfig(model=str(MODELS / "segmentacao.onnx")),
            num_threads=min(3, THREADS)),
        embedding=so.SpeakerEmbeddingExtractorConfig(model=str(MODELS / "nemo_en_titanet_small.onnx"),
                                                     num_threads=min(3, THREADS)),
        clustering=so.FastClusteringConfig(num_clusters=-1, threshold=0.75),
        min_duration_on=0.3, min_duration_off=0.4)
    if not config.validate():
        raise ValueError("Não foi possível carregar os modelos de separação de vozes.")
    engine = so.OfflineSpeakerDiarization(config)

    def report(done, total):
        progress(f"Separando vozes · {int(100 * done / max(total, 1))}%")
        return 0
    result = engine.process(samples, callback=report).sort_by_start_time()
    return [(s.start, s.end, f"voz-{s.speaker}") for s in result]


class Timeline:
    def __init__(self, turns):
        self.turns = turns
        self.index = 0

    def speaker(self, start, end):
        while self.index < len(self.turns) and self.turns[self.index][1] < start - 0.35:
            self.index += 1
        best, best_score = "incerta", -0.351
        for i in range(self.index, len(self.turns)):
            left, right, speaker = self.turns[i]
            if left > end + 0.35:
                break
            score = min(end, right) - max(start, left)
            if score > best_score:
                best, best_score = speaker, score
        return best


def utterances(segments, timeline, track, single_mic=False, fixed_key="", review=False):
    for seg in segments:
        words = seg.words or [seg]
        row = None
        for word in words:
            start, end = float(word.start), float(word.end)
            text = getattr(word, "word", None) or getattr(word, "text", "")
            if not text.strip():
                continue
            key = fixed_key or ("microfone" if single_mic else timeline.speaker(start, end))
            if track == "microfone" and not (single_mic or fixed_key):
                key = "mic-" + key
            if row and (key != row["key"] or start - row["end"] > 1.5 or
                        row["text"].rstrip().endswith((".", "?", "!"))):
                row["text"] = row["text"].strip()
                yield row
                row = None
            if row is None:
                row = dict(start=start, end=end, key=key, track=track, text=text)
            else:
                row["text"] += text
                row["end"] = max(end, row["end"])
            if hasattr(timeline,"overlaps") and timeline.overlaps(start,end):
                row["overlap"] = True
            if review and (getattr(word,"probability",1.) < .45 or seg.avg_logprob < -.85):
                row["weak"] = True
        if row:
            row["text"] = row["text"].strip()
            yield row


@dataclass
class Reading:
    track: str
    samples: np.ndarray
    windows: list
    rows: list
    missing_key: str
    language: str
    raw_reference: object = None
    clean_reference: object = None
    timeline: object = None


def process(folder, lang, progress, context=None):
    model = None
    context = context or {}
    terms, spellings = vocabulary(context.get("terms", []))
    # A meeting's explicit vocabulary takes precedence over past edits. Learned
    # spellings are output-only, so a past meeting cannot prompt speech into silence.
    explicit = {entry.casefold() for entry in terms}
    learned = {k:v for k,v in context.get("learned_spellings",{}).items() if k not in explicit or spellings.get(k)==v}
    readings = {}
    output_reference, render_samples = None, None
    results, longest, readable = [], 0, False
    for track in ("chamada", "microfone", "arquivo"):
        path = Path(folder) / (track + ".wav")
        if not path.is_file():
            continue
        with wave.open(str(path), "rb") as source:
            if not source.getnframes():
                continue
        samples = decode_audio(str(path), sampling_rate=16000)
        raw_samples = samples
        if track=="chamada":
            render_samples = samples
            output_reference = echo.reference(samples)
        if track=="microfone" and render_samples is not None and np.any(render_samples):
            progress("Reduzindo o eco no microfone…")
            samples = echo.clean_microphone(raw_samples,render_samples)
        duration = len(samples) / 16000
        longest = max(duration, longest)
        readable = True
        if duration < 0.15 or not np.any(samples):
            continue
        progress(f"Lendo faixa · {track}")
        windows = asr.speech_windows(samples,track)
        if not windows:
            continue
        if model is None:
            model = asr.load_model(MODELS / "whisper-turbo", THREADS, progress)
        language = asr.resolve_language(model,samples,windows,lang)
        segments = asr.decode(model, samples, windows, language, track, progress)
        fixed = ""
        if track=="microfone" and context.get("personal_mic",bool(context.get("remote"))):
            fixed="microfone"
        elif track=="chamada" and context.get("remote"):
            fixed="remoto"
        grouped = False
        voice_turns = None
        if segments and (not fixed or track=="chamada"):
            progress("Localizando mudanças de voz…")
            if samples is raw_samples:
                voice_turns = diarize_path(path,MODELS,THREADS,progress)
            else:
                with tempfile.TemporaryDirectory(prefix="vozes-") as cache:
                    clean_path = Path(cache) / "microfone.wav"
                    with wave.open(str(clean_path),"wb") as output:
                        output.setparams((1,2,16000,0,"NONE","not compressed"))
                        output.writeframes(np.clip(samples*32768,-32768,32767).astype("<i2").tobytes())
                    voice_turns = diarize_path(clean_path,MODELS,THREADS,progress)
        timeline = VoiceTimeline(voice_turns, samples) if voice_turns else None
        if timeline and fixed=="remoto" and len(timeline.supported)>1:
            # A one-to-one briefing is a hint; an extra remote speaker changes attribution.
            fixed = ""
        if timeline and not fixed:
            def decode_turn(left, right):
                interval = (round(left*asr.RATE), round(right*asr.RATE))
                progress("Conferindo a troca de voz no áudio…")
                reread = asr.decode(model, samples, [interval], language, track, lambda _: None)
                return [w for segment in reread for w in segment.words]
            segments = realign_handoffs(segments,timeline,decode_turn)
            rows = list(utterances(segments,timeline,track,review=True))
            grouped = True
        if track=="chamada" and not fixed and not grouped and segments:
            progress("Agrupando vozes na faixa da chamada…")
            rows=list(utterances(segments,Timeline([]),track,fixed_key="incerta",review=True))
            grouped=label_remote(rows,samples,MODELS/"nemo_en_titanet_small.onnx",min(3,THREADS))
        turns = diarize(samples, progress) if segments and not (fixed or grouped) else []
        single_mic = track == "microfone" and len({turn[2] for turn in turns}) <= 1
        if not grouped:
            rows = list(utterances(segments, Timeline(turns), track, single_mic, fixed, True))
        key = fixed or ("mic-incerta" if track=="microfone" else "incerta")
        if voice_turns:
            clean = clean_samples(voice_turns,samples)
            if fixed=="remoto" and len(clean)==1:
                clean = {"remoto": next(iter(clean.values()))}
            for row in rows:
                source_key = row["key"].removeprefix("mic-") if track=="microfone" else row["key"]
                if source_key in clean:
                    row["voice_samples"] = clean.pop(source_key)
        reading = Reading(track,samples,windows,rows,key,language)
        if not fixed:
            reading.timeline = timeline
        if track=="microfone" and output_reference is not None:
            reading.raw_reference = echo.reference(raw_samples)
            if samples is not raw_samples:
                reading.clean_reference = echo.reference(samples)
        readings[track] = reading
    if not readable:
        raise ValueError("Nenhuma faixa com áudio disponível. Confira os dispositivos selecionados.")
    initial = {name:[r.copy() for r in reading.rows] for name,reading in readings.items()}
    for name,reading in readings.items():
        peer = "microfone" if name=="chamada" else "chamada"
        review_track(reading.rows,reading.samples,reading.windows,reading.language,name,reading.missing_key,
                     terms,spellings,model,MODELS,THREADS,progress,other_rows=initial.get(peer,[]))
        # Review can discover voiced gaps after word diarization. Keep text confidence
        # separate from acoustic identity, and never name a gap spanning two voices.
        if reading.timeline is not None:
            for row in reading.rows:
                if row.get("raw_text") or row["key"] != reading.missing_key:
                    continue
                a, b = row["start"], row["end"]
                if reading.timeline.overlaps(a, b):
                    row["overlap"] = True
                speaker = reading.timeline.speaker(a, b, exclusive=True)
                row["key"] = ("mic-" if name == "microfone" else "") + speaker
        if name=="microfone" and "chamada" in readings and reading.raw_reference is not None:
            reading.rows = echo.remove_echo(reading.rows,readings["chamada"].rows,reading.raw_reference,
                                            output_reference,reading.clean_reference)
        if learned:
            for row in reading.rows:
                normalized = apply_spellings(row["text"],learned)
                if normalized != row["text"]:
                    row["text"] = normalized
                    row["adjudication"] = " ".join(filter(None, (row.get("adjudication"),"Grafia recuperada de uma revisão anterior deste projeto.")))
        results.extend(reading.rows)
    return results, longest
