import re
from difflib import SequenceMatcher

import numpy as np

from store import folded

RATE = 2000


def reference(samples):
    return samples[:len(samples)//8*8].reshape(-1, 8).mean(axis=1)


def _render_offset(microphone, loopback):
    """Coarsely align independent capture clocks. AEC3 tracks residual delay per frame."""
    # Probe at most 96 patches, even on a multi-hour recording. Some calls have
    # no speaker leakage (headphones). Independent near-end speech is not an anchor.
    rate = RATE * 8
    width = 320 * rate // 1000
    last = min(len(microphone), len(loopback)) - width
    if last < 0:
        return None
    offsets = []
    for pos in np.linspace(0, last, min(96, 1 + last // width), dtype=int):
        pos = int(pos) // 8 * 8
        start = max(0, pos - rate // 2)
        mic = reference(microphone[pos:pos + width])
        far = reference(loopback[start:pos + width + rate // 4])
        mic -= mic.mean()
        mic_energy = float(mic @ mic)
        if mic_energy < len(mic) * 1e-8 or len(far) < len(mic):
            continue
        energy = np.convolve(far * far, np.ones(len(mic), dtype=np.float32), "valid")
        corr = np.abs(np.correlate(far, mic, "valid"))
        scores = corr / np.sqrt(np.maximum(1e-12, energy * mic_energy))
        scores[energy < len(mic) * 1e-6] = 0
        i = int(scores.argmax())
        if scores[i] >= .58:
            offsets.append(pos - start - 8 * i)
    if len(offsets) < 3:
        return None
    lag = float(np.median(offsets))
    if sum(abs(x - lag) <= .035 * rate for x in offsets) < len(offsets) * .55:
        return None
    # Leave 50 ms of causal delay for the adaptive filter. A signed offset
    # also handles devices which begin reporting the loopback clock late.
    return int(round((lag - .050 * rate) / 160)) * 160


def _protect_double_talk(capture, render, cleaned):
    """Recover speech suppressed by AEC3 when a separate linear echo prediction validates."""
    # Fit on the opposite half of the block. Near-end speech in the target
    # half can never be learned as part of the acoustic impulse response.
    nfft = 8192
    half = len(capture) // 2 // 160 * 160
    if half < 2 * nfft:
        return cleaned
    from numpy.lib.stride_tricks import sliding_window_view
    window = np.hanning(nfft)
    aligned = np.pad(cleaned, (0, 128))[128:]
    result = aligned.copy()
    for train, start, end in ((slice(half, None), 0, half), (slice(0, half), half, len(capture))):
        def spectrum(samples):
            frames = sliding_window_view(samples[train], nfft)[::nfft//2]
            return np.fft.rfft(frames * window)
        x, y = spectrum(render), spectrum(capture)
        power = np.sum(np.abs(x)**2, axis=0)
        if power.max() < 1e-6:
            continue
        transfer = np.sum(x.conj() * y, axis=0) / (power + 1e-8 * power.max())
        impulse = np.fft.irfft(transfer)[:3200]
        length = 1 << (len(render) + len(impulse) - 2).bit_length()
        prediction = np.fft.irfft(np.fft.rfft(render, length) * np.fft.rfft(impulse, length),
                                  length)[start:end].astype(np.float32)
        residual = capture[start:end] - prediction
        frame = 320
        count = len(residual) // frame
        def bands(samples):
            return samples[:count * frame].reshape(count, frame)
        def energy(samples):
            return np.mean(bands(samples)**2, axis=1)
        echo_energy = energy(prediction)
        error = energy(residual)
        active = echo_energy > 1e-6
        # Only trust a path which independently predicts the mic with at
        # least 12 dB of cancellation in several render-active frames.
        validates = active & (error < .063 * echo_energy)
        if validates.sum() < max(5, .35 * active.sum()):
            continue
        aec = aligned[start:end]
        aec_energy = energy(aec)
        similarity = np.mean(bands(aec) * bands(residual), axis=1)
        similarity /= np.sqrt(np.maximum(1e-15, aec_energy * error))
        preserve = ((error > .12 * echo_energy) & (error > 1e-7) & (similarity > .32)
                    & (aec_energy > error * .00063) & (aec_energy < error * .50))
        # If the reference explains the raw audio, leave AEC3's deeper
        # suppression intact. Fade in the independently supported voice.
        # Keep unvoiced consonants around a supported syllable. They can
        # disappear completely at AEC3's output during double-talk.
        speech = np.convolve(preserve.astype(np.int8), np.ones(9, np.int8), "full")[2:2+count] > 0
        speech &= error > .055 * echo_energy
        weights = np.interp(np.arange(end-start), np.arange(count)*frame + frame//2,
                            speech.astype(np.float32)).astype(np.float32)
        result[start:end] += weights * (residual - aec)
    # Mix at the native algorithm's latency; keep one continuous sample clock.
    protected = cleaned.copy()
    protected[128:] = result[:-128]
    return protected


def _echo_tail(capture, render):
    """Follow the end of an established echo past a coarse block boundary."""
    mic, far = reference(capture), reference(render)
    width, step = 320, 160  # 160 ms, observed every 80 ms at 2 kHz
    positions = np.arange(0, len(mic) - width + 1, step)
    if len(positions) < 2:
        return None
    matches = np.zeros(len(positions), dtype=bool)
    ones = np.ones(width, dtype=np.float32)
    # _render_offset leaves about 50 ms of causal lag in this reference.
    for i, pos in enumerate(positions):
        left = max(0, pos - 180)
        right = min(len(far), pos + width - 20)
        signal = mic[pos:pos+width]
        nearby = far[left:right]
        if len(nearby) < width or not np.any(nearby):
            continue
        signal = signal - signal.mean()
        power = float(signal @ signal)
        if power < width * 1e-7:
            continue
        far_power = np.convolve(nearby * nearby, ones, "valid")
        cross = np.correlate(nearby, signal, "valid")
        matches[i] = np.any((far_power > width * 1e-6) & (cross*cross > .52**2 * power * far_power))
    # A pair of matching patches must continue the preceding block. Bridge
    # short unvoiced sounds between anchors, then fade out at the last one.
    anchors = matches[:-1] & matches[1:]
    indices = np.flatnonzero(anchors)
    if not len(indices) or indices[0] > 2:
        return None
    gaps = np.flatnonzero(np.diff(indices) > 9)
    if len(gaps):
        indices = indices[:gaps[0]+1]
    last = indices[-1]
    end = int((positions[last+1]+width)*8)
    weights = np.zeros(len(capture), dtype=np.float32)
    weights[:end] = 1
    fade = min(320, len(capture)-end)
    weights[end:end+fade] = np.linspace(1, 0, fade)
    # A local interruption can briefly break the delay match. Keep it intact
    # and resume cancellation only after two new patches establish the path.
    for gap in np.flatnonzero(np.diff(indices) > 4):
        left = int((positions[indices[gap]+1]+width//2)*8)
        right = int((positions[indices[gap+1]]+width)*8)
        weights[left:right] = 0
        weights[left:left+320] = np.linspace(1, 0, 320)
        weights[right-320:right] = np.linspace(0, 1, 320)
    return weights


def clean_microphone(mic, loopback):
    """Return a derived 16 kHz mono float32 track on the microphone's sample clock."""
    from pywebrtc_audio import EchoCanceller

    mic = np.asarray(mic, dtype=np.float32)
    if loopback is None or not len(mic):
        return mic.copy()
    loopback = np.asarray(loopback, dtype=np.float32)
    if not np.any(loopback):
        return mic.copy()
    offset = _render_offset(mic, loopback)
    # One stateful native processor per recording keeps the adaptive filter
    # continuous across blocks and isolated from concurrent jobs.
    processor = EchoCanceller(sample_rate=16000, num_channels=1)
    clean = np.empty_like(mic)
    block = 8 * 16000
    last_weight = None
    for start in range(0, len(mic), block):
        end = min(start + block, len(mic))
        # An uncoupled headset or an independent track should pass through
        # intact. Search around block boundaries to see an emerging echo path.
        left_probe, right_probe = max(0, start - 16000), end + 16000
        local_offset = _render_offset(mic[left_probe:right_probe], loopback[left_probe:right_probe])
        shift = offset if offset is not None else (local_offset or 0)
        base = start - shift
        left, right = max(0, base), min(len(loopback), end - shift)
        if left == base and right == end - shift:
            render = loopback[left:right]
        else:
            render = np.zeros(end - start, dtype=np.float32)
            if right > left:
                render[left - base:right - base] = loopback[left:right]
        capture = mic[start:end]
        processed = processor.process(np.ascontiguousarray(capture), np.ascontiguousarray(render))
        if local_offset is not None:
            weights = np.ones(len(capture), dtype=np.float32)
        elif last_weight and offset is not None:
            weights = _echo_tail(capture, render)
        else:
            weights = None
        if weights is not None:
            processed = _protect_double_talk(capture, render, processed)
        else:
            weights = np.zeros(len(capture), dtype=np.float32)
        if last_weight is not None and weights[0] != last_weight:
            count = min(160, end-start)
            fade = np.linspace(0, 1, count)
            weights[:count] = fade * weights[:count] + (1-fade) * last_weight
        clean[start:end] = (1-weights) * capture + weights * processed
        last_weight = weights[-1]
    return clean


def echo_evidence(mic, output, start, end):
    """Look for a delayed waveform match in multiple short blocks of the alleged echo."""
    start = max(0, int(start * RATE))
    end = min(len(mic), int(end * RATE))
    size = min(640, end - start)
    if size < 160:
        return False, False
    scores = []
    delays = []
    for pos in range(start, end - size + 1, size):
        own = mic[pos:pos+size]
        own = own - own.mean()
        if np.mean(own * own) < 1e-6:
            continue
        left = max(0, pos - int(.45 * RATE))
        other = output[left:pos+size+int(.18*RATE)]
        if len(other) < size:
            continue
        other = other - other.mean()
        energy = np.convolve(other * other, np.ones(size, dtype=np.float32), "valid")
        correlation = np.abs(np.correlate(other, own, "valid"))
        score = correlation / np.sqrt(np.maximum(1e-12, energy * np.dot(own, own)))
        score[energy < size * 1e-5] = 0
        index = int(score.argmax())
        strength = float(score[index])
        scores.append(strength)
        if strength >= .55:
            delays.append((pos-left-index)/RATE)
    # A mixed local turn can resemble the output for most of its duration.
    # Automatic removal requires a close match in every measured block.
    matched = bool(scores) and min(scores) >= .80
    steady = False
    if len(delays) >= 2:
        center = float(np.median(delays))
        consistent = sum(abs(delay-center) <= .035 for delay in delays)
        steady = consistent >= max(2, len(scores)*.27)
    return matched, steady


def words(text):
    return re.findall(r"\w+", folded(text))


def _residual_suppressed(raw, residual, start, end):
    left, right = max(0, int(start * RATE)), min(len(raw), len(residual), int(end * RATE))
    for pos in range(left, right, 80):
        stop = min(pos + 80, right)
        own = raw[pos:stop]
        cleaned = residual[pos:stop]
        power = float(own @ own)
        if power > len(own) * 1e-7 and float(cleaned @ cleaned) > .10 * power:
            return False
    return True


def remove_echo(local, remote, mic, output, residual=None):
    """Keep the direct channel when both the words and the recorded waveform agree."""
    keep, index = [], 0
    for row in local:
        while index < len(remote) and remote[index]["end"] < row["start"] - .9:
            index += 1
        candidates = []
        for i in range(index, len(remote)):
            other = remote[i]
            if other["start"] > row["end"] + .9:
                break
            candidates.extend(words(other["text"]))
        tokens = words(row["text"])
        if candidates and tokens:
            matches = SequenceMatcher(None, tokens, candidates, autojunk=False).get_matching_blocks()
            coverage = sum(block.size for block in matches) / len(tokens)
            matched, steady = echo_evidence(mic, output, row["start"], row["end"])
            if coverage == 1 and matched and (
                    residual is None or _residual_suppressed(mic, residual, row["start"], row["end"])):
                continue
            if steady or matched:
                message = "Possível eco da chamada no microfone. Confira se há uma resposta local."
                row["review"] = " ".join(filter(None, (row.get("review"), message)))
        keep.append(row)
    return keep
