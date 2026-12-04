"""Word attribution and audition excerpts on the recorded track's 16 kHz clock."""
from bisect import bisect_right
from collections import defaultdict
from dataclasses import replace
from math import isfinite
import re

import numpy as np


class VoiceTimeline:
    def __init__(self, turns, samples=None):
        # Sweep all endpoints once. A word may straddle a change without being
        # overlapped. Disjoint spans let us distinguish those two cases.
        by_voice = defaultdict(list)
        events = defaultdict(list)
        for start, end, key in turns:
            if isfinite(start) and isfinite(end) and end > start >= 0:
                by_voice[key].append(end - start)
                events[start].append((key, 1))
                events[end].append((key, -1))
        # One short activation can be a cough, leakage or a spurious 3rd voice.
        # Retain its activity when checking overlap, but abstain on its identity.
        self.supported = {key for key, lengths in by_voice.items()
                          if max(lengths) >= 3.2 or sum(t >= 1.1 for t in lengths) >= 2}
        self.spans = []
        active = defaultdict(int)
        last = 0.
        for point in sorted(events):
            if active and point > last:
                voices = frozenset(active)
                if self.spans and self.spans[-1][1] == last and self.spans[-1][2] == voices:
                    self.spans[-1] = (self.spans[-1][0], point, voices)
                else:
                    self.spans.append((last, point, voices))
            for key, delta in events[point]:
                active[key] += delta
                if not active[key]:
                    del active[key]
            last = point
        self.ends = [end for _, end, _ in self.spans]
        self.rms_sum = None
        if samples is not None:
            # Whisper word bounds may include the entire pause before a syllable.
            # Keep a 10 ms RMS integral to measure the audible part of such a word.
            blocks = samples[:len(samples)//160*160].reshape(-1,160)
            rms = np.sqrt(np.einsum("ij,ij->i", blocks, blocks) / 160)
            self.rms_sum = np.concatenate(([0.], np.cumsum(rms, dtype=np.float64)))

    def _rms_integral(self, seconds):
        pos = min(max(0., seconds * 100), len(self.rms_sum)-1)
        frame = int(pos)
        total = self.rms_sum[frame]
        if pos > frame:
            total += (pos-frame) * (self.rms_sum[frame+1]-total)
        return total

    def _audible_word(self, start, end, active_seconds):
        # Only reached when exactly one known voice touches this interval. Require
        # both direct temporal support and most of the audible energy inside it.
        if self.rms_sum is None or not .16 <= end-start <= 2.5:
            return False
        if active_seconds < max(.14, .20 * (end-start)):
            return False
        total = self._rms_integral(end)-self._rms_integral(start)
        if total <= .0015 * (end-start) * 100:
            return False
        inside = 0.
        for i in range(bisect_right(self.ends, start), len(self.spans)):
            a,b,_ = self.spans[i]
            if a >= end:
                break
            inside += self._rms_integral(min(b,end))-self._rms_integral(max(a,start))
        return inside >= .85 * total

    def _activity(self, start, end):
        if not (isfinite(start) and isfinite(end)) or end < start:
            return {}, 0., 0.
        # Some recognizers emit point timestamps for punctuation/very short words.
        if end - start < .06:
            center = (start + end) / 2
            start, end = max(0., center - .03), center + .03
        totals, simultaneous = defaultdict(float), 0.
        for i in range(bisect_right(self.ends, start), len(self.spans)):
            a, b, voices = self.spans[i]
            if a >= end:
                break
            duration = min(b, end) - max(a, start)
            if len(voices) > 1:
                simultaneous += duration
            for key in voices:
                totals[key] += duration
        return totals, simultaneous, end - start

    def overlaps(self, start, end):
        _, overlap, duration = self._activity(start, end)
        return bool(overlap and overlap >= min(.12, .30 * duration))

    def speaker(self, start, end, exclusive=False):
        totals, overlap, duration = self._activity(start, end)
        if not totals or overlap >= min(.12, .30 * duration):
            return "incerta"
        best = max(totals, key=totals.get)
        second = max((value for key, value in totals.items() if key != best), default=0.)
        if best not in self.supported or second > .45 * totals[best] or (exclusive and len(totals) != 1):
            return "incerta"
        if totals[best] >= .52 * duration:
            return best
        if len(totals) == 1 and self._audible_word(start, end, totals[best]):
            return best
        return "incerta"

    def handoff_window(self, start, end):
        """Find an isolated incoming turn when a word crosses two turns and a quiet pause."""
        if self.rms_sum is None or not .45 <= end-start <= 2.5:
            return None
        i = bisect_right(self.ends, start)
        if i+1 >= len(self.spans):
            return None
        old_start, old_end, previous = self.spans[i]
        onset, turn_end, incoming = self.spans[i+1]
        if not (old_start <= start < old_end and onset < end <= turn_end):
            return None
        if (len(previous) != 1 or len(incoming) != 1 or previous == incoming
                or not self.supported.issuperset(previous | incoming) or onset-old_end < .30):
            return None
        if self.speaker(start, end) != "incerta":
            return None
        # An uncovered stretch in the model output can contain a third voice.
        # Check that it is actually quiet relative to the incoming audio.
        rms = self._rms_integral
        speech_level = (rms(end)-rms(onset)) / (100*(end-onset))
        gap_level = (rms(onset)-rms(old_end)) / (100*(onset-old_end))
        if speech_level < .0015 or gap_level > .12 * speech_level:
            return None
        limit = onset + 3.2
        for j in range(i+2, len(self.spans)):
            a, b, voices = self.spans[j]
            if a >= limit or voices != incoming or a-turn_end > .8:
                break
            if a > turn_end and (rms(a)-rms(turn_end)) > 100*(a-turn_end)*.12*speech_level:
                break
            turn_end = b
        return onset, min(turn_end,limit), next(iter(incoming))


def _same_timed_word(original, reread):
    # The second word and both end times guard against matching a repeated
    # word elsewhere in the isolated turn. Punctuation can change in a crop.
    token = re.findall(r"\w+", original.word.casefold())
    return (bool(token) and token == re.findall(r"\w+", reread.word.casefold())
            and reread.probability >= .65 and abs(original.end-reread.end) <= .22)


def realign_handoffs(segments, timeline, decode_window):
    """Tighten a boundary only when an unprompted read of the incoming turn confirms it."""
    positioned = [(i,j,w) for i,s in enumerate(segments) for j,w in enumerate(s.words or ())]
    replacements = {}
    for (i, j, word), (_, _, following) in zip(positioned, positioned[1:]):
        window = timeline.handoff_window(word.start, word.end)
        if window is None:
            continue
        left, right, speaker = window
        if (following.start < word.end-.01 or following.end > right
                or timeline.speaker(following.start, following.end, exclusive=True) != speaker):
            continue
        reread = decode_window(left, right)
        if len(reread) < 2:
            continue
        start = reread[0].start
        if (not _same_timed_word(word, reread[0]) or not _same_timed_word(following, reread[1])
                or not left <= start < word.end-.04
                or timeline.speaker(start, word.end, exclusive=True) != speaker):
            continue
        if i not in replacements:
            replacements[i] = list(segments[i].words)
        replacements[i][j] = replace(word, start=start)
    return [replace(s, words=replacements[i]) if i in replacements else s
            for i,s in enumerate(segments)]


def clean_samples(turns, samples):
    """Select up to two distinct, exclusive, audible excerpts per supported voice."""
    timeline = VoiceTimeline(turns)
    candidates = defaultdict(list)
    for segment_id, (a, b, voices) in enumerate(timeline.spans):
        if len(voices) != 1:
            continue
        key = next(iter(voices))
        if key not in timeline.supported:
            continue
        # Remove boundary padding that often contains a breath or the previous speaker.
        a, b = a + .18, min(b, len(samples) / 16000) - .18
        if b - a < 1.35:
            continue
        length = min(5.5, b - a)
        # Inspect multiple positions even on one long monologue.
        offsets = np.linspace(a, b - length, num=min(18, 1 + int((b - a - length) / 1.5)))
        windows = [(start, start + length) for start in offsets]
        if 3.2 <= b - a <= 12:
            middle = .5 * (a + b)
            windows.extend(((a, middle - .12), (middle + .12, b)))
        for start, end in windows:
            length = end - start
            clip = samples[round(start * 16000):round(end * 16000)]
            count = len(clip) // 320
            if not count:
                continue
            power = np.mean(clip[:count * 320].reshape(-1, 320) ** 2, axis=1)
            loud = float(np.percentile(power, 85))
            occupied = float(np.mean(power > max(1e-7, loud * .011)))
            if loud < 1e-6 or occupied < .4 or np.mean(np.abs(clip) > .995) > .025:
                continue
            score = min(length, 4.) / 4 + occupied + .1 * min(1., loud / .001)
            candidates[key].append((score, segment_id, float(start), float(end)))

    result = {}
    for key, choices in candidates.items():
        choices.sort(reverse=True)
        picks = choices[:1]
        # Prefer distinct turns, or two non-overlapping slices of a monologue.
        for first in choices:
            independent = [c for c in choices if c[3] + .12 <= first[2] or c[2] >= first[3] + .12]
            if independent:
                picks = [first, max(independent, key=lambda c: (c[1] != first[1], c[0]))]
                break
        result[key] = [dict(start=round(c[2], 3), end=round(c[3], 3))
                       for c in sorted(picks, key=lambda c: c[2])]
    return result
