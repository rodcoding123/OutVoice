"""Audit repeated speaker identities using independent, unlabeled acoustic examples."""

from collections import Counter
from itertools import permutations

import numpy as np

from voice_timeline import VoiceTimeline


def unit(v):
    return v / max(1e-8, float(np.linalg.norm(v)))


def prototypes(vectors):
    """Average-linkage on a bounded set of anchors. Singletons cannot identify a person."""
    similarity = vectors @ vectors.T
    np.fill_diagonal(similarity, -np.inf)
    clusters = [[i] for i in range(len(vectors))]
    while len(clusters) > 1:
        i, j = np.unravel_index(np.argmax(similarity), similarity.shape)
        if similarity[i, j] < 0.43:
            break
        a, b = sorted((int(i), int(j)))
        counts = (len(clusters[a]), len(clusters[b]))
        with np.errstate(invalid="ignore"):
            merged = (similarity[a] * counts[0] + similarity[b] * counts[1]) / sum(counts)
        similarity[a, :] = merged
        similarity[:, a] = merged
        similarity[a, a] = -np.inf
        similarity = np.delete(np.delete(similarity, b, axis=0), b, axis=1)
        clusters[a] += clusters.pop(b)
    return np.asarray([unit(vectors[c].mean(axis=0)) for c in clusters if len(c) >= 2])


def identify(vector, centers, minimum=0.51):
    if vector is None or not len(centers):
        return None
    scores = centers @ vector
    ranked = np.argsort(scores)
    best = int(ranked[-1])
    if scores[best] < minimum or (len(ranked) > 1 and scores[best] - scores[ranked[-2]] < 0.12):
        return None
    return best


def audit_windows(turns):
    """One crop per exclusive span, evenly sampled so a long call has bounded cost."""
    timeline = VoiceTimeline(turns)
    if not 2 <= len(timeline.supported) <= 8:
        return []
    windows = []
    for start, end, keys in timeline.spans:
        if len(keys) != 1 or end - start < 1.1:
            continue
        key = next(iter(keys))
        if key in timeline.supported:
            center = (start + end) / 2
            windows.append((max(start, center - 2.5), min(end, center + 2.5), key))
    if len(windows) < max(8, 3 * len(timeline.supported)):
        return []
    if len(windows) > 96:
        return [windows[i] for i in np.linspace(0, len(windows) - 1, 96, dtype=int)]
    return windows


def _agreement(groups, labels, keys):
    # Slots have no intrinsic identity. Score the best one-to-one assignment
    # on the same acoustic examples for both passes (at most eight slots).
    votes = Counter(zip(groups, labels))
    best = max(permutations(keys), key=lambda order: sum(votes[g, k] for g, k in enumerate(order)))
    return {i for i, (group, label) in enumerate(zip(groups, labels)) if best[group] == label}


def choose_turns(first, windows, vectors, replay):
    """Prefer the original timeline unless independent acoustic evidence favors a replay."""
    examples = [
        (w, v) for w, v in zip(windows, vectors) if v is not None and np.all(np.isfinite(v))
    ]
    keys = sorted(VoiceTimeline(first).supported)
    if not 2 <= len(keys) <= 8 or len(examples) < max(8, 3 * len(keys)):
        return first
    centers = prototypes(np.asarray([v for _, v in examples]))
    if len(centers) != len(keys):
        return first
    labels = [identify(v, centers, 0.60) for _, v in examples]
    # Verify each example against OTHER turns. Its own vector would otherwise
    # inflate its agreement with its cluster, especially in short recordings.
    sums = np.zeros_like(centers)
    for (_, v), group in zip(examples, labels):
        if group is not None:
            sums[group] += v
    evidence, groups = [], []
    for (window, v), group in zip(examples, labels):
        if group is None:
            continue
        independent = centers.copy()
        independent[group] = unit(sums[group] - v)
        if identify(v, independent, 0.57) == group:
            evidence.append(window)
            groups.append(group)
    if any(groups.count(g) < 3 for g in range(len(keys))):
        return first
    original = _agreement(groups, [w[2] for w in evidence], keys)
    if len(evidence) - len(original) < max(3, 0.15 * len(evidence)):
        return first
    second = replay()
    if not second:
        return first
    candidate = VoiceTimeline(second)
    if len(candidate.supported) != len(keys):
        return first
    alternate = _agreement(
        groups,
        [candidate.speaker(a, b, exclusive=True) for a, b, _ in evidence],
        sorted(candidate.supported),
    )
    if not original <= alternate or len(alternate) < max(len(original) + 3, 0.85 * len(evidence)):
        return first
    # The embeddings describe exclusive speech. They cannot justify deleting
    # a simultaneous speaker from the original overlap regions.
    for a, b, voices in VoiceTimeline(first).spans:
        if len(voices) > 1 and b - a >= 0.12:
            _, simultaneous, _ = candidate._activity(a, b)
            if simultaneous < 0.80 * (b - a):
                return first
    return second
