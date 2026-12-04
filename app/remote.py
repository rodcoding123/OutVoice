"""Local speaker diarization and the embedding fallback for recorded calls."""
import json
import math
import os
import subprocess
from pathlib import Path

import numpy as np
import sherpa_onnx as so

from voice_timeline import VoiceTimeline, clean_samples


def diarize_path(path, models, threads, progress):
    """Return overlapping speaker turns, or None so the caller can use sherpa.

    Use the streaming state machine with long offline-style chunks. Full-file
    attention exceeds the native model's positional limit on longer meetings.
    """
    package = Path(models).resolve() / "nemotron-diarization"
    executable = package / "bin" / "nemo-speech.exe"
    model = package / "Nemotron-3-Diarization.q8_0.gguf"
    if not executable.is_file() or not model.is_file():
        progress("Separando vozes com o modelo alternativo local…")
        return None
    progress("Identificando vozes e sobreposições com Nemotron…")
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
               "--preset", "v3-offline", "--pad-onset", "0.12", "--pad-offset", "0.06",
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
        progress("Nemotron indisponível nesta faixa. Usando a separação local alternativa…")
        return None


def unit(v):
    return v/max(1e-8,float(np.linalg.norm(v)))


def prototypes(vectors):
    """Average-linkage on a bounded set of anchors. Singletons cannot identify a person."""
    similarity=vectors@vectors.T
    np.fill_diagonal(similarity,-np.inf)
    clusters=[[i] for i in range(len(vectors))]
    while len(clusters)>1:
        i,j=np.unravel_index(np.argmax(similarity),similarity.shape)
        if similarity[i,j]<.43:
            break
        a,b=sorted((int(i),int(j)))
        counts=(len(clusters[a]),len(clusters[b]))
        with np.errstate(invalid="ignore"):
            merged=(similarity[a]*counts[0]+similarity[b]*counts[1])/sum(counts)
        similarity[a,:]=merged
        similarity[:,a]=merged
        similarity[a,a]=-np.inf
        similarity=np.delete(np.delete(similarity,b,axis=0),b,axis=1)
        clusters[a]+=clusters.pop(b)
    return np.asarray([unit(vectors[c].mean(axis=0)) for c in clusters if len(c)>=2])


def identify(vector, centers, minimum=.51):
    if vector is None or not len(centers):
        return None
    scores=centers@vector
    ranked=np.argsort(scores)
    best=int(ranked[-1])
    if scores[best]<minimum or (len(ranked)>1 and scores[best]-scores[ranked[-2]]<.12):
        return None
    return best


def label_remote(rows,samples,model,threads):
    anchors=[i for i,r in enumerate(rows) if r["end"]-r["start"]>=1.9 and r["text"]!="[Fala a conferir]"]
    if len(anchors)<6:
        return False
    extractor=so.SpeakerEmbeddingExtractor(so.SpeakerEmbeddingExtractorConfig(model=str(model),num_threads=threads))
    def embed(start,end):
        part=samples[int(start*16000):int(end*16000)]
        if len(part)<12800:
            return None
        stream=extractor.create_stream()
        stream.accept_waveform(16000,part)
        stream.input_finished()
        if extractor.is_ready(stream):
            return unit(np.asarray(extractor.compute(stream),dtype=np.float32))
        return None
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
