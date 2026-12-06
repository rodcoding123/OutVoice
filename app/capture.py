import queue
import threading
import time
import wave
from contextlib import ExitStack

import numpy as np
import pyaudiowpatch as pa


def devices():
    with pa.PyAudio() as audio:
        api = audio.get_host_api_info_by_type(pa.paWASAPI)
        mics = [d for d in audio.get_device_info_generator()
                if d["hostApi"] == api["index"] and d["maxInputChannels"] and not d["isLoopbackDevice"]]
        outputs = list(audio.get_loopback_device_info_generator())
        try:
            default_out = audio.get_default_wasapi_loopback()["index"]
        except (OSError, LookupError):
            default_out = None
        mics.sort(key=lambda d: d["index"] != api["defaultInputDevice"])
        outputs.sort(key=lambda d: d["index"] != default_out)
        return mics, outputs


class Track:
    def __init__(self, path, device):
        self.device = device
        self.rate = int(device["defaultSampleRate"])
        self.channels = int(device["maxInputChannels"])
        self.path = path
        self.blocks = queue.Queue(maxsize=512)
        self.error = None
        self.overflows = 0
        self.frames = 0
        self.meter_db = -100.
        self.meter_time = 0.
        self.origin = 0.0
        self.live = None
        self.thread = threading.Thread(target=self.write, daemon=True)
        self.thread.start()

    def receive(self, data, count, timing, status):
        end = time.perf_counter() - self.origin
        delay = timing["current_time"] - timing["input_buffer_adc_time"]
        if 0 < delay < 1:
            end += count / self.rate - delay
        if status & pa.paInputOverflow:
            self.overflows += 1
        try:
            self.blocks.put_nowait((end, data))
        except queue.Full:
            self.error = "O disco não acompanhou a gravação. Há uma lacuna na faixa."
        return None, pa.paContinue

    def write(self):
        try:
            with wave.open(str(self.path), "wb") as out:
                out.setparams((1, 2, self.rate, 0, "NONE", "not compressed"))
                cursor = 0
                while True:
                    block = self.blocks.get()
                    if block is None:
                        break
                    end, data = block
                    raw = np.frombuffer(data, dtype="<i2").reshape(-1, self.channels)
                    missing = round(end * self.rate) - len(raw) - cursor
                    if missing > self.rate * 0.1:
                        # O loopback pode parar de entregar pacotes durante o silêncio.
                        while missing > 0:
                            n = min(missing, self.rate)
                            out.writeframes(bytes(n * 2))
                            cursor += n
                            missing -= n
                    mono = raw[:, 0] if self.channels == 1 else raw.mean(axis=1).astype("<i2")
                    if len(mono):
                        power = np.mean(np.square(mono.astype(np.float32) / 32768.0))
                        now = time.monotonic()
                        level = 10 * np.log10(max(power, 1e-10))
                        self.meter_db = max(level, self.meter_db - 25 * (now - self.meter_time))
                        self.meter_time = now
                    pcm = mono.tobytes()
                    out.writeframes(pcm)
                    live = self.live
                    if live is not None:
                        live.feed(self.path.stem, self.rate, cursor, pcm)
                    cursor += len(raw)
                    self.frames += len(raw)
        except Exception as exc:
            self.error = str(exc)

    def close(self):
        while self.thread.is_alive():
            try:
                self.blocks.put(None, timeout=0.2)
                break
            except queue.Full:
                continue
        self.thread.join()


class Recorder:
    def __init__(self, folder, mic, output):
        self.stack = ExitStack()
        self.tracks, self.streams = [], []
        try:
            audio = self.stack.enter_context(pa.PyAudio())
            for name, device in (("microfone", mic), ("chamada", output)):
                track = Track(folder / (name + ".wav"), device)
                self.tracks.append(track)
                self.stack.callback(track.close)
                stream = audio.open(format=pa.paInt16, channels=track.channels, rate=track.rate,
                                    input=True, input_device_index=device["index"], frames_per_buffer=1024,
                                    stream_callback=track.receive, start=False)
                self.stack.callback(stream.close)
                self.streams.append(stream)
            self.started = time.perf_counter()
            for track, stream in zip(self.tracks, self.streams):
                track.origin = self.started
                stream.start_stream()
        except BaseException:
            self.stack.close()
            raise

    def health(self):
        for track, stream in zip(self.tracks, self.streams):
            if track.error:
                return track.error
            try:
                if not stream.is_active():
                    return f"Dispositivo desconectado: {track.device['name']}"
            except OSError as exc:
                return str(exc)
        return ""

    def levels(self):
        levels = []
        for label, track in zip(("Microfone", "Saída da chamada"), self.tracks):
            db = track.meter_db - 25 * max(0., time.monotonic() - track.meter_time)
            value = "sem sinal perceptível" if db < -65 else f"{db:.0f} dBFS"
            levels.append(f"{label} · {value}")
        return "\n".join(levels)

    def stop(self):
        issues = []
        try:
            for stream in self.streams:
                try:
                    if stream.is_active():
                        stream.stop_stream()
                except OSError as exc:
                    issues.append(str(exc))
        finally:
            try:
                self.stack.close()
            except OSError as exc:
                issues.append(str(exc))
        for t in self.tracks:
            if t.error:
                issues.append(t.error)
            if t.overflows:
                issues.append(f"Perda de pacotes em {t.device['name']}.")
            if not t.frames:
                issues.append(f"Nenhuma amostra recebida de {t.device['name']}.")
        return " ".join(issues)
