from bisect import bisect_left, bisect_right
from difflib import SequenceMatcher
from functools import lru_cache
import hashlib
import re

import numpy as np
import sherpa_onnx
from faster_whisper.vad import get_vad_model

from store import apply_spellings, folded
from asr import RATE, resolve_language, speech_windows


MISSING = "[Fala a conferir]"
SAMPLE = "amostra de controle"
WEAK = "baixa confiança"
TECH = "vocabulário técnico"
OWNER = "responsável ou compromisso"
NEG = "negação"
NUMBER = "valor ou prazo"
UNREAD = "fala sem leitura"

EN_NUMBERS = dict(zip(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split(),
    map(str, range(20))))
EN_NUMBERS.update(dict(zip("twenty thirty forty fifty sixty seventy eighty ninety".split(), map(str, range(20, 100, 10)))))
NEGATIVE = re.compile(r"\b(?:not|never|no|neither|nor|without|cannot|nao|nunca|sem|nem|nenhum)\b")
QUANTITY = re.compile(
    r"[+-]?(?:\d+(?:[.,:/-]\d+)*|[.,]\d+)|[$€£%]|\b(?:hundred|thousand|million|percent|half|"
    r"dois|duas|tres|quatro|cinco|seis|sete|oito|nove|dez|cem|mil|metade|"
    r"weeks?|days?|months?|hours?|minutes?|semanas?|dias?|meses|horas?|minutos?|"
    r"monday|tuesday|wednesday|thursday|friday|saturday|sunday|tomorrow|today|"
    r"january|february|march|april|may(?=\s+\d)|june|july|august|september|october|november|december|"
    r"segunda|terca|quarta|quinta|sexta|sabado|domingo|amanha|hoje|janeiro|fevereiro|marco|abril|"
    r"maio|junho|julho|agosto|setembro|outubro|novembro|dezembro)\b")
COMMITMENT = re.compile(
    r"\b(?:i|we|they|he|she|you|our team|my team|the team)\s+(?:will|shall|can|must|should|"
    r"need to|have to|(?:am|are|is)\s+(?:going to|responsible)|own(?:s)?|plan to)|"
    r"\b(?:vou|vamos|irei|iremos|responsavel|responsaveis|me comprometo|action item|follow[ -]?up|"
    r"get back to|gets back to|send|deliver|assignee|owner|deadline|due date|retornar|enviar|entregar)\b")
PRONOUN = re.compile(r"\b(?:i|we|they|he|she|you|my|our|your|their|eu|nos|voce|voces|ele|ela|eles|elas)\b")
SUBJECT = re.compile(r"\b(\w+)\s+(?:will|shall|must|is responsible for|owns|vai (?:enviar|revisar|entregar))\b")
MODAL = re.compile(r"\b(i|we|you|they|he|she|(?:our|my|the) team)\s+"
                   r"(will|shall|can|could|would|may|might|must|should|plan to|intend to|agreed to)\b")
TECHNICAL = re.compile(r"\b(?:tech(?:nical)?|stack|framework|library|pipeline|deploy(?:ment)?|"
                       r"server|database|codebase|backend|frontend|application|software|repositorio|banco de dados|"
                       r"tecnologia|tecnic[oa]|linguagem|biblioteca)\b")
TECH_CASE = re.compile(r"(?<!\w)(?:[A-Z]{2,}\d*|[A-Za-z]+[A-Z][a-z]+|[A-Za-z]+\d+[A-Za-z]+)(?!\w)")


def comparable_words(text):
    value = folded(text).replace("’", "'").replace("−", "-")
    # Keep negative and positive quantities, dates, units and language-name suffixes.
    for contracted, full in (("can't", "can not"), ("cannot", "can not"), ("won't", "will not"),
                             ("n't", " not"), ("'ll", " will"), ("'re", " are"), ("'ve", " have"),
                             ("i'm", "i am"), ("okay", "ok")):
        value = value.replace(contracted, full)
    tokens = re.findall(r"[+-]?(?:\d+(?:[.,:/-]\d+)*|[.,]\d+)|[^\W\d_]+(?:'[\w]+)?|[%$€£+#]", value)
    # Fold only unambiguous, whole English numeral words. Keep their order and multiplicity.
    return [EN_NUMBERS.get(token, token) for token in tokens]


def normalized(text):
    return " ".join(comparable_words(text))


def same_reading(left, right, lang="en"):
    if normalized(left) == normalized(right):
        return True
    if lang != "en":
        return False
    def without_hesitation(text):
        text = re.sub(r"\b(?:uh+|umm*|erm|uhm)\b", " ", folded(text), flags=re.I)
        text = re.sub(r"\b(i|we|and|okay|can you|do you|i mean)(?:[\s,]+\1\b)+", r"\1", text)
        return normalized(text)
    reduced = without_hesitation(left)
    return bool(reduced) and reduced == without_hesitation(right)


def add_reason(row, reason):
    if reason and reason not in row.get("review", ""):
        row["review"] = " ".join(filter(None, (row.get("review"), reason)))


def missing_row(start, end, track, key):
    return dict(start=start, end=end, text=MISSING, raw_text="", track=track, key=key,
                risk=UNREAD, review="O áudio contém possível fala sem leitura confirmada.")


def mark_rows(rows, candidates, windows, track, key, terms, spellings=None):
    """Compare the same portion of the original track without promoting a prompted guess."""
    words = sorted((w for seg in candidates for w in seg.words), key=lambda w: (w.start+w.end)/2)
    centers = [(w.start+w.end)/2 for w in words]
    for row in rows:
        row.setdefault("raw_text", row["text"])
        weak = row.pop("weak", False)
        if weak:
            add_reason(row, "Palavra com baixa confiança. Ouça o trecho.")
        if not terms:
            continue
        left = bisect_left(centers, row["start"]-.01)
        right = bisect_left(centers, row["end"]+.01)
        other = "".join(w.word for w in words[left:right]).strip()
        row["contextual"] = other
        primary = apply_spellings(row["text"], spellings)
        if not same_reading(primary, apply_spellings(other, spellings)):
            add_reason(row, "As leituras com e sem glossário divergiram.")
            row["alternative"] = other
        elif other:
            if not weak:
                row["text"] = primary
            for term in terms:
                if term in other:
                    pattern = r"(?<!\w)" + re.escape(term) + r"(?!\w)"
                    row["text"] = re.sub(pattern, lambda _: term, row["text"], flags=re.I)

    def missing(start, end, alternate):
        return dict(missing_row(start, end, track, key), alternative=alternate, contextual=alternate)
    # Include speech found only in the prompted read without reporting its text as a fact.
    ends = [r["end"] for r in rows]
    additions = []
    for seg in candidates:
        i = bisect_left(ends, seg.start+.04)
        if i == len(rows) or rows[i]["start"] >= seg.end-.04:
            additions.append(missing(seg.start, seg.end, seg.text.strip()))
    rows.extend(additions)
    rows.sort(key=lambda r: r["start"])
    ends = [r["end"] for r in rows]
    for a,b in windows:
        start,end = a/RATE,b/RATE
        i = bisect_left(ends, start+.01)
        if i == len(ends) or rows[i]["start"] >= end:
            rows.append(missing(start,end,""))
    rows.sort(key=lambda r: r["start"])


def mark_gaps(rows, samples, windows, track, key):
    """Keep detector-confirmed speech without a primary hypothesis on the original clock."""
    rows.sort(key=lambda r: r["start"])
    additions = []
    first = 0
    for a, b in windows:
        while first < len(rows) and rows[first]["end"] * RATE <= a:
            first += 1
        end_of_speech = a
        i = first
        while i < len(rows) and rows[i]["start"] * RATE < b:
            start = int(rows[i]["start"] * RATE)
            if start - end_of_speech >= RATE * .9:
                for x, y in speech_windows(samples[end_of_speech:start], track):
                    additions.append(missing_row((end_of_speech+x)/RATE, (end_of_speech+y)/RATE, track, key))
            end_of_speech = max(end_of_speech, int(rows[i]["end"] * RATE))
            i += 1
        if i == first:
            additions.append(missing_row(a/RATE, b/RATE, track, key))
        elif b - end_of_speech >= RATE * .9:
            for x, y in speech_windows(samples[end_of_speech:b], track):
                additions.append(missing_row((end_of_speech+x)/RATE, (end_of_speech+y)/RATE, track, key))
    rows.extend(additions)
    rows.sort(key=lambda r: r["start"])


@lru_cache(maxsize=1)
def independent_model(directory, threads):
    model = directory / "parakeet-v2"
    return sherpa_onnx.OfflineRecognizer.from_transducer(
        encoder=str(model/"encoder.int8.onnx"), decoder=str(model/"decoder.int8.onnx"),
        joiner=str(model/"joiner.int8.onnx"), tokens=str(model/"tokens.txt"),
        num_threads=threads, provider="cpu", model_type="nemo_transducer")


def read_independent(recognizer, clip):
    stream = recognizer.create_stream()
    stream.accept_waveform(RATE, clip)
    recognizer.decode_stream(stream)
    return stream.result.text.strip()


def independent_words(recognizer, samples, start):
    """Combine SentencePiece fragments before deciding which utterance owns the word."""
    stream = recognizer.create_stream()
    stream.accept_waveform(RATE, samples)
    recognizer.decode_stream(stream)
    result = stream.result
    words = []
    boundary = True
    for piece, stamp in zip(result.tokens, result.timestamps):
        token = piece.strip()
        if not token:
            boundary = True
            continue
        time = start + stamp
        # Some tokens are just a comma or full stop. Keep the punctuation, but its
        # late emission cannot move the acoustic timestamp of a preceding word.
        if not words or piece[0].isspace() or boundary:
            words.append([time, time, token])
        else:
            words[-1][2] += token
            if any(c.isalnum() for c in token):
                words[-1][1] = time
        boundary = False
    return words


def wide_whisper_words(model, samples, start, lang):
    segments, _ = model.transcribe(samples, language=lang, word_timestamps=True, vad_filter=False,
                                   temperature=0, beam_size=5, condition_on_previous_text=False,
                                   repetition_penalty=1.03)
    return [(start+w.start, start+w.end, w.word.strip()) for s in segments
            if s.avg_logprob >= -1.2 and s.compression_ratio <= 2.4 and
            not (s.no_speech_prob > .70 and s.avg_logprob < -.8) for w in (s.words or ())]


def timed_text(words, left, right):
    selected = [word for a,b,word in words if left <= (a+b)/2 < right]
    return re.sub(r"\s+([.,!?;:])", r"\1", " ".join(selected)).strip()


def wide_readings(rows, indexes, samples, model, recognizer, lang, progress):
    """Decode both acoustic families on the same wider track intervals, then crop by word time."""
    length = len(samples)/RATE
    batches = []
    for i in indexes:
        row = rows[i]
        left = max(0., row["start"]-3.2)
        right = min(length, row["end"]+3.2)
        if batches and left <= batches[-1][1] and right-batches[-1][0] <= 20.:
            batches[-1][1] = max(batches[-1][1],right)
            batches[-1][2].append(i)
        else:
            batches.append([left, right, [i]])
    for n,(start,end,group) in enumerate(batches,1):
        progress(f"Conferindo palavras no contexto acústico · {rows[group[0]]['track']} · {n}/{len(batches)}")
        a, b = int(start*RATE), int(end*RATE)
        part = samples[a:b]
        pk = independent_words(recognizer, part, a/RATE)
        wh = wide_whisper_words(model, part, a/RATE, lang)
        for i in group:
            row = rows[i]
            # Whisper timestamps are midpoints and TDT timestamps follow token emissions.
            # Split free margins at neighboring utterances' halfway points, so that two
            # adjacent speakers/turns can never both claim the same word in a window.
            left = max(row["start"]-.18, (rows[i-1]["end"]+row["start"])/2 if i else 0.)
            right = min(row["end"]+.20,(rows[i+1]["start"]+row["end"])/2 if i+1 < len(rows) else length)
            row["whisper_wide"] = timed_text(wh, left, right)
            row["independent_wide"] = timed_text(pk, left, right)


def nearby_terms(text, terms):
    """Boost only terms supported by a phrase or a similar spoken form nearby."""
    if not terms or not text:
        return []
    words = re.findall(r"\w+", folded(text))
    joined = " " + " ".join(words) + " "
    selected = []
    for term in terms:
        pieces = re.findall(r"\w+", folded(term))
        if not pieces:
            continue
        phrase = " ".join(pieces)
        if " " + phrase + " " in joined:
            selected.append((2., term))
        else:
            limit = len(pieces)
            if len(phrase) < 4:
                continue
            similar = max((SequenceMatcher(None, phrase, " ".join(words[i:i+limit])).ratio()
                           for i in range(len(words)-limit+1)), default=0)
            if similar >= .78:
                selected.append((similar, term))
    return [term for _, term in sorted(selected, key=lambda pair: -pair[0])[:6]]


def signals(text):
    clean = normalized(text)
    subjects = SUBJECT.findall(clean)
    if COMMITMENT.search(clean):
        subjects += PRONOUN.findall(clean)
    for actor, modal in MODAL.findall(clean):
        subjects.append(actor+" "+modal)
    if subjects and re.search(r"\b(if|unless|provided that|se|contanto que)\b",clean):
        subjects.append("condicional")
    periods = re.findall(r"(?<=\d)\s*([ap])\.?\s*m\b", folded(text))
    return {NUMBER: QUANTITY.findall(clean)+[p+"m" for p in periods], NEG: NEGATIVE.findall(clean),
            OWNER: subjects}


def triggers(row, matched_terms):
    text = row["raw_text"]
    if not text:
        return [UNREAD]
    current = signals(text)
    reasons = [WEAK] if row.get("weak") else []
    reasons.extend(label for label in (NUMBER, NEG) if current[label])
    if current[OWNER] or COMMITMENT.search(normalized(text)):
        reasons.append(OWNER)
    if matched_terms or TECHNICAL.search(folded(text)) or TECH_CASE.search(text):
        reasons.append(TECH)
    if (row.get("review") or row.get("overlap")) and not reasons:
        reasons.append("conferência de áudio ou falante")
    return reasons


QUESTION = re.compile(r"^(?:(?:okay|ok|so|and|entao|e)[,\s]+)*(?:what|which|when|where|why|how|"
                      r"who|can you|do you|could you|are you|did you|o que|qual|quais|quando|onde|como|quem)\b")
COMMON = set("this that there those have they your were with from about then isso para voce como mais".split())


class NearbyTurns:
    """Prior raw utterances may guide decoding. A prompt is never an alternative hypothesis."""
    def __init__(self, rows):
        eligible = []
        for row in rows:
            text = row.get("raw_text", row.get("text", "")).strip()
            if (not text or text == MISSING or row.get("weak") or row.get("overlap") or
                    row.get("review") or row.get("review_reason") or row.get("pending")):
                continue
            clean = folded(text)
            tokens = set(re.findall(r"\b\w{4,}\b", clean)) - COMMON
            question = "?" in text or bool(QUESTION.search(clean))
            eligible.append((row["end"], row["start"], text, tokens, question))
        self.turns = sorted(eligible, key=lambda item: item[0])
        self.ends = [turn[0] for turn in self.turns]

    def prompt(self, row):
        start = row["start"]
        lo, hi = bisect_left(self.ends, start-8.), bisect_right(self.ends, start)
        tokens = set(re.findall(r"\b\w{4,}\b", folded(row["raw_text"]))) - COMMON
        best = None
        for end, prior_start, text, prior_tokens, question in self.turns[lo:hi]:
            if prior_start >= start:
                continue
            # A recent direct question may precede a backchannel such as "okay".
            relevance = end + min(3., 1.5*len(tokens & prior_tokens)) + (2. if question else 0.)
            if best is None or (relevance, end) > best[:2]:
                best = (relevance, end, text)
        return " ".join(best[2].split()[-18:]) if best else ""


def clip_for_row(rows, i, samples):
    row = rows[i]
    start, end = row["start"], row["end"]
    # Natural margin is limited by neighbouring utterances; silence padding feeds the frontend.
    left = max(0., start-.22, min(start, rows[i-1]["end"]) if i else 0.)
    right = min(len(samples)/RATE, end+.28, max(end, rows[i+1]["start"]) if i+1 < len(rows) else end+.28)
    return np.pad(samples[int(left*RATE):int(right*RATE)], (2400, 3200))


def read_contextual(model, clip, lang, previous, scoped_terms):
    segments, _ = model.transcribe(clip, language=lang, initial_prompt=previous or None,
                                   hotwords=", ".join(scoped_terms) or None, vad_filter=False,
                                   temperature=0, beam_size=5, condition_on_previous_text=False,
                                   repetition_penalty=1.03, word_timestamps=True)
    return " ".join(s.text.strip() for s in segments if s.words and s.avg_logprob >= -1.2
                    and s.compression_ratio <= 2.4 and not (s.no_speech_prob > .70 and s.avg_logprob < -.8)
                    and np.mean([w.probability for w in s.words]) >= .38).strip()


def strong_gap_voice(samples):
    """An empty model result requires sustained speech evidence from the unpadded interval."""
    if len(samples) < 3*512 or not np.any(samples):
        return False
    padded = np.pad(samples, (0, (-len(samples)) % 512))
    probabilities = np.asarray(get_vad_model()(padded)).ravel()
    return bool(np.any((probabilities[:-2] >= .90) & (probabilities[1:-1] >= .90) &
                       (probabilities[2:] >= .90)))


# A new content word (e.g. tests vs. tags) can change a decision even if no rule knows its meaning.
INCIDENTAL = set("a an the uh um erm hmm ah well like and so actually basically".split())
ORDINARY_CAPITALS = set(
    "a an the i we he she it they you my our your their this that these those there then so and but "
    "in on at to from of for if when what who which why how yes yeah yep no okay ok good great "
    "thanks thank hello hi bye well right sure just also basically actually perfect correct "
    "all it's that's i'm we're i'll we've can could would do did have has let's".split())


def sensitive_name(text):
    # Capitalization is evidence of a possible name, even when the three ASR outputs agree.
    capitalized = re.findall(r"(?<!\w)[A-ZÀ-Ý][\w'’]+", text)
    if any(folded(word).replace("’","'") not in ORDINARY_CAPITALS for word in capitalized):
        return True
    return bool(re.search(r"\b(?:my name is|meu nome e|chamo-me|is called|by name|nome de|"
                          r"hi|hey|hello|obrigad[oa]|thanks|thank you)\s*,?\s+(?!you\b|so\b|for\b|"
                          r"pela?\b|por\b|very\b|everyone\b|guys\b|again\b)\w+", folded(text)))


def incidental_change(primary, contextual):
    a, b = comparable_words(primary), comparable_words(contextual)
    if not a or not b:
        return False
    changed = [word for op, x, y, i, j in SequenceMatcher(None, a, b, autojunk=False).get_opcodes()
               if op != "equal" for word in a[x:y]+b[i:j]]
    return len(changed) <= 3 and all(word in INCIDENTAL for word in changed)


def evaluate(row, readings, reasons, spellings, lang="en"):
    """Store every model hypothesis. Only normalize an agreed written form."""
    original = row["raw_text"]
    primary = apply_spellings(original, spellings)
    weak = row.pop("weak", False)
    disagreements = []
    details = set()
    for name, text in readings:
        row[name] = text
        other = apply_spellings(text, spellings)
        if same_reading(primary, other, lang):
            continue
        disagreements.append((name, text))
        if original and other:
            left, right = signals(primary), signals(other)
            for label in (NEG, NUMBER, OWNER):
                if left[label] != right[label]:
                    details.add(label)
    for label in (NEG, NUMBER, OWNER):
        if label in details and label not in reasons:
            reasons.append(label)
    row["risk"] = ", ".join(reasons)
    protected = (set(reasons).intersection({TECH, NUMBER, NEG, OWNER, UNREAD}) or row.get("review") or
                 row.get("overlap") or any(sensitive_name(text) for text in (primary, *(t for _,t in readings))))
    complete = bool(original and row.get("independent") and row.get("contextual"))
    if weak and not (complete and not disagreements and not protected):
        add_reason(row, "Palavra com baixa confiança. Ouça o trecho.")
    if disagreements:
        row["alternative"] = next((text for _, text in disagreements if text), "")
        if details:
            affected = ", ".join(label for label in (NEG, NUMBER, OWNER) if label in details)
            add_reason(row, "As leituras divergem sobre " + affected + ".")
        elif (original and not (complete and not protected and len(disagreements) == 1 and
              disagreements[0][0] == "contextual" and incidental_change(primary, disagreements[0][1]))):
            add_reason(row, "Os reconhecedores divergem na leitura deste trecho.")
    elif original and not row.get("review") and any(text for _, text in readings):
        row["text"] = primary


PERIOD = re.compile(r"(?<!\w)([01]?\d)[:.]([0-5]\d)\s*([ap])\.?m\b\.?", re.I)
MERIDIEM = re.compile(r"(?<![a-z])([ap])\.?\s*m\.?(?![a-z])", re.I)
ACKNOWLEDGMENTS = {"ok", "yeah", "yeah yeah", "uh huh", "uh", "um", "hmm"}


def has_clock(text, hour, minute):
    words = normalized(text)
    return bool(re.search(rf"(?<!\d)0?{hour}(?:[:.]|\s+)?{minute}(?!\d)", words))


def shared_clock(row):
    """Remove unsupported precision only when two aligned acoustic families retain the clock value."""
    text = row["raw_text"]
    matches = list(PERIOD.finditer(text))
    if len(matches) != 1:
        return ""
    m = matches[0]
    hour, minute = str(int(m[1])), m[2]
    views = [row["whisper_wide"], row["independent_wide"]]
    if not all(has_clock(view,hour,minute) and not MERIDIEM.search(view) for view in views):
        return ""
    # Keep a qualifier if either narrow alternative actually heard it in this utterance.
    if any(MERIDIEM.search(row.get(name,"") or "") for name in ("independent","contextual")):
        return ""
    return text[:m.start()] + hour + ":" + minute + text[m.end():]


def acoustic_words(text):
    words = []
    for word in comparable_words(text):
        if word in {"uh","um","erm","uhm"}:
            continue
        if words and word == words[-1] and word in {"the","a","and","i","we","it","do","to","you"}:
            continue
        words.append(word)
    return words


def anchors_match(before, after):
    if not before or not after:
        return False
    matching = SequenceMatcher(None,before,after,autojunk=False)
    return matching.ratio() >= .55 and (
        (before[0] == after[0] and before[-1] == after[-1]) or
        sum(s.size for s in matching.get_matching_blocks()) >= min(len(before),len(after)) - 1)


def supported_insertion(row):
    """Recover a dropped linking word without adopting unrelated changes elsewhere in a reading."""
    raw = row["raw_text"]
    spans = list(re.finditer(r"\b[\w]+(?:['’][\w]+)*\b",raw))
    a = [folded(m[0]) for m in spans]
    b = re.findall(r"\b[\w]+(?:['’][\w]+)*\b",folded(row["independent_wide"]))
    reads = [" "+" ".join(acoustic_words(row.get(name,"") or ""))+" " for name in
             ("whisper_wide","independent","contextual")]
    for op,x,y,j,k in SequenceMatcher(None,a,b,autojunk=False).get_opcodes():
        if op != "insert" or k-j != 1 or not 0<x<len(spans) or b[j] not in {"as","of","to","in","on","at","for","the","an","a"}:
            continue
        # At least two neighboring words anchor the insertion to this utterance. Both wide
        # families and a narrow recording must contain the same local phrase.
        for left in range(max(0,j-2),j+1):
            phrase = b[left:left+3]
            removed = b[left:j] + b[j+1:left+3]
            anchor = x-(j-left)
            if len(phrase)!=3 or anchor<0 or a[anchor:anchor+2]!=removed:
                continue
            target = " "+" ".join(phrase)+" "
            if target in reads[0] and any(target in s for s in reads[1:]):
                pos = spans[x].start()
                return raw[:pos]+b[j]+" "+raw[pos:]
    return ""


def nearby_repetition(row, candidate, rows, i):
    """A repeated phrase is contextual support, never a substitute for another model at this time."""
    before, after = acoustic_words(row["raw_text"]), acoustic_words(candidate)
    if row["key"].endswith("incerta") or len(before) != len(after) or len(after) < 4:
        return False
    delta = [j for j,(a,b) in enumerate(zip(before,after)) if a != b]
    if len(delta) != 1:
        return False
    pos = delta[0]
    phrase = after[max(0,min(pos-2,len(after)-4)):][:4]
    for step in (-1,1):
        j = i + step
        while 0 <= j < len(rows) and abs(rows[j]["start"]-row["start"]) <= 50:
            other = rows[j]
            if other["key"] == row["key"] and not other.get("overlap") and other.get("raw_text"):
                quoted = " "+" ".join(phrase)+" "
                raw = " "+" ".join(acoustic_words(other["raw_text"]))+" "
                independent = " "+" ".join(acoustic_words(other.get("independent","") or ""))+" "
                if quoted in raw and quoted in independent:
                    return True
            j += step
    return False


def broad_conflict(row, label):
    risks = [value for value in (row.get("risk") or "").split(", ") if value]
    if label not in risks:
        risks.append(label)
    row["risk"] = ", ".join(risks)
    add_reason(row, "As leituras em contexto divergem sobre "+label+".")


def adjudicate(rows, i):
    row = rows[i]
    raw = row["raw_text"]
    wh = row["whisper_wide"]
    pk = row["independent_wide"]
    if not wh or not pk or row.get("overlap"):
        return
    if not raw:
        if (normalized(wh) in ACKNOWLEDGMENTS and same_reading(wh,pk) and
                same_reading(wh,row.get("independent","")) and same_reading(wh,row.get("contextual",""))):
            for neighbor in (i-1,i+1):
                if 0 <= neighbor < len(rows):
                    other = rows[neighbor]
                    tokens = comparable_words(other["raw_text"])
                    heard = comparable_words(wh)
                    edge = tokens[-len(heard):] if neighbor < i else tokens[:len(heard)]
                    if min(abs(other["end"]-row["start"]),abs(row["end"]-other["start"])) < .35 and (
                            edge == heard or (tokens and len(set(heard))==1 and heard[0]==(tokens[-1] if neighbor<i else tokens[0]))):
                        return
            row["text"] = wh
            row["adjudication"] = "Interjeição recuperada por dois modelos na janela ampla e no recorte."
        return
    sig = signals(raw)
    for view in (wh,pk):
        other = signals(view)
        if sig[NEG] != other[NEG] or (sig[OWNER] and other[OWNER] and set(sig[OWNER]) != set(other[OWNER])):
            label = NEG if sig[NEG] != other[NEG] else OWNER
            broad_conflict(row,label)
            return
    if set(signals(wh)[OWNER]) == set(signals(pk)[OWNER]) and set(sig[OWNER]) != set(signals(wh)[OWNER]):
        broad_conflict(row,OWNER)
        return
    clock = shared_clock(row)
    if clock:
        row["text"] = clock
        row["adjudication"] = "Os dois modelos recuperaram o horário sem indicar a.m. ou p.m."
        add_reason(row, "Confirme o período do horário no áudio.")
        return
    if signals(wh)[NUMBER] == signals(pk)[NUMBER] and sig[NUMBER] != signals(wh)[NUMBER]:
        broad_conflict(row,NUMBER)
        return
    if not row.get("review"):
        return
    inserted = supported_insertion(row)
    if inserted and not sig[NEG] and not sig[OWNER] and not sig[NUMBER]:
        row["text"] = inserted
        row["adjudication"] = "Palavra de ligação recuperada em três leituras, com a mesma sequência vizinha nas duas janelas amplas."
        return
    a, b = acoustic_words(raw), acoustic_words(wh)
    if a == b:
        return
    # Time, ownership and polarity differences stay pending. A proper name or an acronym
    # introduced by a hypothesis needs explicit spelling evidence in the meeting glossary.
    if sig != signals(wh) or sensitive_name(wh) or TECH_CASE.search(wh):
        return
    # Articles can vary at a clipped boundary. Other words must occur in order
    # and with the same multiplicity, including qualifications and prepositions.
    heard = acoustic_words(row.get("independent",""))
    articles = {"a","an","the"}
    narrow_support = [w for w in b if w not in articles] == [w for w in heard if w not in articles]
    if (b == acoustic_words(pk) and anchors_match(a,b) and
            (same_reading(wh,row.get("contextual","")) or same_reading(pk,row.get("independent",""))
             or (a[0]==b[0] and a[-1]==b[-1] and narrow_support))):
        row["text"] = wh
        row["adjudication"] = "Whisper e Parakeet concordam nas palavras alinhadas ao trecho. O recorte também sustenta a correção."
    elif same_reading(wh,row.get("contextual","")) and nearby_repetition(row,wh,rows,i):
        row["alternative"] = wh
        row["adjudication"] = "Duas leituras do Whisper coincidem com uma expressão repetida pela mesma voz. O Parakeet diverge neste trecho."


def review_track(rows, samples, windows, lang, track, missing_key, terms, spellings, model,
                 model_dir, threads, progress, other_rows=()):
    if not windows:
        return
    lang = resolve_language(model, samples, windows, lang)
    mark_gaps(rows, samples, windows, track, missing_key)
    for row in rows:
        row.setdefault("raw_text", "" if row["text"] == MISSING else row["text"])
    nearby = NearbyTurns([*rows, *(row for row in other_rows if row.get("track") != track)])
    plans = []
    for row in rows:
        previous = nearby.prompt(row)
        direct_terms = nearby_terms(row["raw_text"], terms)
        scoped = list(dict.fromkeys(direct_terms + nearby_terms(previous, terms)))[:6]
        reasons = triggers(row, direct_terms)
        plans.append((reasons, previous, scoped))
    if lang == "en":
        clean = [i for i, (why, _, _) in enumerate(plans) if not why]
        # Stable, distributed selection independent of Python's randomized process hash.
        def rank(i):
            r = rows[i]
            return hashlib.sha256(f"{track}|{r['start']:.2f}|{r['raw_text']}".encode()).digest()
        for i in sorted(clean, key=rank)[:(len(clean)+19)//20]:
            plans[i][0].append(SAMPLE)
    # Spend a bounded contextual budget on glossary/weak passages first. Unprompted
    # independent checks still cover every English risk and the audit sample.
    candidates = [i for i, (why, previous, scoped) in enumerate(plans)
                  if why and why != [SAMPLE] and (scoped or previous) and (lang == "en" or terms)]
    candidates.sort(key=lambda i: (not bool(plans[i][2]), WEAK not in plans[i][0],
                                   UNREAD not in plans[i][0], i))
    limit = max(1, (len(rows)+2)//3)
    contextual = set(candidates[:limit])
    selected = [i for i, (why, _, _) in enumerate(plans) if why and (lang == "en" or i in contextual)]
    recognizer = independent_model(model_dir, threads) if lang == "en" and selected else None
    for i, row in enumerate(rows):
        reasons, previous, scoped = plans[i]
        readings = []
        if (recognizer and reasons) or i in contextual:
            progress(f"Conferindo leituras · {track} · {i+1}/{len(rows)}")
            clip = clip_for_row(rows, i, samples)
            if recognizer and reasons:
                readings.append(("independent", read_independent(recognizer, clip)))
            if i in contextual:
                readings.append(("contextual", read_contextual(model, clip, lang, previous, scoped)))
        evaluate(row, readings, reasons, spellings, lang)
    if recognizer and model is not None:
        wide = [i for i in selected if rows[i].get("review") or any(x in plans[i][0] for x in (NEG,OWNER,NUMBER))]
        wide_readings(rows, wide, samples, model, recognizer, lang, progress)
        for i in wide:
            adjudicate(rows, i)
    # Keep every recovered hypothesis. Display an entirely wordless interval only when
    # a fresh pass over the exact gap independently confirms a sustained speech signal.
    rows[:] = [row for row in rows if row["raw_text"] or row.get("independent") or row.get("contextual")
               or row.get("independent_wide") or row.get("whisper_wide")
               or strong_gap_voice(samples[int(row["start"]*RATE):int(row["end"]*RATE)])]
