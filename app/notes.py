"""Notas extrativas. O texto e o responsável sempre remontam à fala original."""
import math
import re
from collections import Counter

from store import folded

DECISION = re.compile(r"\b(decidimos|ficou (?:decidido|definido|combinado)|fechamos|acordamos|aprovamos|esta aprovado|vamos (?:manter|seguir com|adotar)|we (?:decided|agreed|approved))\b")
FIRST = re.compile(r"\b((?:eu )?(?:vou|irei) (?:\w+ )?(?:enviar|mandar|entregar|preparar|fazer|revisar|agendar|marcar|atualizar|verificar|confirmar|ligar|cuidar|compartilhar|apresentar|escrever|trazer|resolver)|(?:eu )?(?:fico responsavel|me comprometo)|i (?:will|shall)|i['’]ll)\b")
TASK = re.compile(r"\b(precisamos|proximo passo|fica responsavel|ficou de|vai (?:enviar|entregar|preparar|revisar|atualizar)|temos que|we need to|action item)\b")
EN_DAY = r"(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|today|tomorrow)"
EN_DUE = rf"\b(?:(?:by|before|on|no later than)\s+)?(?:next\s+)?{EN_DAY}\b"
WHEN = re.compile(EN_DUE + r"|\b(?:at[ée]|antes de|no dia|by)\s+[^.,!?;]{1,40}?\b(?:segunda|ter[çc]a|quarta|quinta|sexta|s[áa]bado|domingo|hoje|amanh[ãa]|\d{1,2}(?:[/.-]\d{1,2})?(?:[/.-]\d{2,4})?)\b(?:-feira)?|\b(?:hoje|amanh[ãa]|(?:segunda|ter[çc]a|quarta|quinta|sexta)(?:-feira)?|\d{1,2}/\d{1,2}(?:/\d{2,4})?)\b", re.I)
STOP = set("para com uma que como por mas nao mais dos das pela pelo isso esse essa meu sua seu vamos entao aqui esta the and that this with have from".split())


def affirmative(pattern, phrase):
    return any(not re.search(r"\b(nao|nunca|not|never)\s+(?:nos\s+)?$", phrase[:m.start()])
               and not re.match(r"\s+(?:not|never)\b", phrase[m.end():])
               for m in pattern.finditer(phrase))


TEAM_COMMIT = re.compile(r"\b(?:we(?:['’]ll| will| shall)|vamos)\s+(?:be\s+)?(?:get back|follow up|send|deliver|share|schedule|confirm|enviar|entregar|retornar|agendar|confirmar)\b")


def pending_kind(*hypotheses, reason=""):
    for hypothesis in hypotheses:
        phrase = folded(hypothesis or "")
        if any(pattern.search(phrase) for pattern in (FIRST,TASK,TEAM_COMMIT)):
            return "Compromisso a conferir"
        if DECISION.search(phrase):
            return "Decisão a conferir"
        if WHEN.search(phrase):
            return "Data a conferir"
    if "valor ou prazo" in reason:
        return "Valor ou prazo a conferir"
    if "negação" in reason:
        return "Negação a conferir"
    if "responsável ou compromisso" in reason:
        return "Responsável a conferir"
    return ""


def extract(rows):
    result, docs = [], []
    for seq, row in enumerate(rows, 1):
        phrase = row["text"]
        clean = folded(phrase)
        due = WHEN.search(phrase)
        own = affirmative(FIRST, clean)
        if affirmative(DECISION, clean):
            result.append((seq, "Possível decisão", 0, due.group() if due else ""))
        if own or affirmative(TASK, clean) or affirmative(TEAM_COMMIT, clean):
            result.append((seq, "Possível tarefa", int(own), due.group() if due else ""))
        elif due:
            result.append((seq, "Data mencionada", 0, due.group()))
        docs.append(set(re.findall(r"[^\W\d_]{3,}", clean)) - STOP)

    # Seleciona trechos informativos, penalizando repetição de vocabulário.
    frequency = Counter(word for doc in docs for word in doc)
    used, chosen = set(), set()
    for _ in range(min(5, max(1, math.ceil(len(rows) / 10)))):
        def relevance(i):
            return sum(math.log1p(len(rows) / frequency[w]) for w in docs[i] - used) / math.sqrt(max(1, len(docs[i])))
        best = max((i for i in range(len(rows)) if i not in chosen), key=relevance, default=None)
        if best is None or not docs[best]:
            break
        result.append((best + 1, "Destaque", 0, ""))
        chosen.add(best)
        used.update(docs[best])
    return result
