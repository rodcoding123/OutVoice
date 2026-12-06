"""Bounded, provisional transcription alongside the original two-track recording."""
from collections import deque
import threading
import time


class LiveAudio:
    def __init__(self, load_decoder, chunk_seconds=4):
        self.chunk_seconds = chunk_seconds
        self.changed = threading.Condition()
        self.buffers = {}
        self.pending = deque(maxlen=8)
        self.rows = deque(maxlen=180)
        self.queued = self.finished = self.dropped = 0
        self.closed = False
        self.error = ""
        self.ready = False
        self.thread = threading.Thread(target=self._work, args=(load_decoder,), daemon=True)
        self.thread.start()

    def _queue(self, track, rate, start, data):
        if len(data) < rate * .25 * 2:
            return
        self.queued += 1
        if len(self.pending) == self.pending.maxlen:
            self.dropped += 1
        self.pending.append((self.queued, track, rate, start, data))
        self.changed.notify_all()

    def feed(self, track, rate, frame, pcm):
        with self.changed:
            if self.closed or self.error:
                return
            previous_rate, start, data = self.buffers.get(track, (rate, frame, bytearray()))
            if rate != previous_rate or frame != start + len(data) // 2:
                self._queue(track, previous_rate, start / previous_rate, bytes(data))
                start, data = frame, bytearray()
            data.extend(pcm)
            size = round(rate * self.chunk_seconds) * 2
            while len(data) >= size:
                self._queue(track, rate, start / rate, bytes(data[:size]))
                del data[:size]
                start += size // 2
            self.buffers[track] = rate, start, data

    def snapshot(self, at, timeout=5):
        with self.changed:
            for track, (rate, frame, data) in list(self.buffers.items()):
                length = min(len(data), max(0, round(at * rate) - frame) * 2)
                self._queue(track, rate, frame / rate, bytes(data[:length]))
                self.buffers[track] = rate, frame + length // 2, data[length:]
            target = self.queued
            start_dropped = self.dropped
            finished = self.changed.wait_for(lambda: self.finished >= target or self.closed or self.error,
                                             timeout=timeout)
            if self.error:
                raise RuntimeError(self.error)
            return list(self.rows), bool(finished and not self.closed and not start_dropped and not self.dropped)

    def _work(self, load_decoder):
        try:
            decode = load_decoder()
            with self.changed:
                self.ready = True
            while True:
                with self.changed:
                    self.changed.wait_for(lambda: self.pending or self.closed)
                    if self.closed:
                        return
                    index, *chunk = self.pending.popleft()
                rows = decode(*chunk)
                with self.changed:
                    if self.closed:
                        return
                    self.rows.extend(rows)
                    self.finished = index
                    self.changed.notify_all()
        except Exception:
            with self.changed:
                if not self.closed:
                    self.error = "Não foi possível iniciar ou transcrever o áudio ao vivo."
                self.changed.notify_all()

    def close(self):
        with self.changed:
            self.closed = True
            self.pending.clear()
            self.buffers.clear()
            self.rows.clear()
            self.changed.notify_all()


def whisper_decoder(model_dir, lang, loaded=None):
    import av
    import numpy as np
    from asr import RATE, VAD_PROFILES, get_speech_timestamps, load_model

    model = load_model(model_dir, 4, lambda _: None)
    if loaded:
        loaded.set()

    def decode(track, rate, start, pcm):
        resampler = av.AudioResampler(format="s16", layout="mono", rate=RATE)
        frame = av.AudioFrame.from_ndarray(np.frombuffer(pcm, dtype="<i2").reshape(1, -1),
                                           format="s16", layout="mono")
        frame.sample_rate = rate
        chunks = resampler.resample(frame) + resampler.resample(None)
        if not chunks:
            return []
        audio = np.concatenate([chunk.to_ndarray().ravel() for chunk in chunks]).astype(np.float32) / 32768
        spans = get_speech_timestamps(audio, VAD_PROFILES[track])
        if not spans:
            return []
        segments, _ = model.transcribe(audio, language=None if lang == "auto" else lang, beam_size=1,
                                       temperature=0, condition_on_previous_text=False, vad_filter=False)
        rows = []
        for segment in segments:
            has_voice = any(span["start"] / RATE < segment.end and span["end"] / RATE > segment.start for span in spans)
            if has_voice and segment.avg_logprob >= -1.0 and segment.no_speech_prob < .65 and segment.text.strip():
                rows.append({"track": track, "start": start + segment.start,
                             "end": start + min(segment.end, len(pcm) / (2 * rate)),
                             "text": segment.text.strip()})
        return rows

    return decode
