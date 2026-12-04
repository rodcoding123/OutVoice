import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from excerpts import BLOCK_BUDGET, MAX_TURNS, distinct_citations, select_citations, transcript_blocks
from store import Library


class ExcerptTests(unittest.TestCase):
    def test_bounded_blocks_keep_every_turn_and_never_select_outside_the_block(self):
        rows = [{"seq": i, "speaker": "Pessoa", "text": "frase de decisão 👍 " * (230 if i == 2 else 4)}
                for i in range(1, 22)]
        rows.append({"seq": 99, "speaker": "", "text": "[Fala a conferir]"})
        blocks = list(transcript_blocks(rows))
        self.assertGreater(len(blocks), 3)
        self.assertEqual({seq for block in blocks for seq, _, _ in block}, set(range(1, 22)))
        self.assertTrue(all(len(block) <= MAX_TURNS and sum(len(line.encode("utf-8"))+11 for _, line, _ in block) <= BLOCK_BUDGET
                            for block in blocks))
        notified = []

        def client(_path, body):
            ids = body["response_format"]["json_schema"]["schema"]["properties"]["ids"]["items"]["enum"]
            content = json.dumps({"ids": [ids[0], ids[0], 99, True, "m99"]})
            return {"choices": [{"message": {"content": content}}]}

        selected = select_citations(client, blocks, lambda i, n: notified.append((i, n)), lambda: False)
        self.assertEqual(selected, sorted({block[0][0] for block in blocks}))
        self.assertEqual(notified[-1], (len(blocks), len(blocks)))
        with self.assertRaises(InterruptedError):
            select_citations(client, blocks, lambda *_: None, lambda: True)

    def test_a_standalone_question_is_context_without_becoming_a_citation(self):
        rows = [{"seq": 4, "speaker": "Lia", "text": "Vamos publicar na sexta?"},
                {"seq": 7, "speaker": "Sam", "text": "Sexta está descartada."}]
        def client(_path, body):
            params = body["response_format"]["json_schema"]["schema"]["properties"]["ids"]
            self.assertEqual(params["items"]["enum"], ["m2"])
            self.assertIn("Vamos publicar na sexta?", body["messages"][0]["content"])
            return {"choices": [{"message": {"content": '{"ids":["m1","m2"]}'}}]}
        self.assertEqual(select_citations(client, list(transcript_blocks(rows)),
                                          lambda *_: None, lambda: False), [7])

    def test_repeated_statements_from_the_same_voice_keep_one_citation(self):
        statement = "O contrato segue pendente até o jurídico confirmar o aditivo."
        rows = [{"seq":seq, "key":key, "text":text} for seq,key,text in
                [(1,"a",statement), (2,"a",statement.upper()), (3,"b",statement), (4,"a","Sim"), (5,"a","Sim")]]
        self.assertEqual(distinct_citations(rows, [2, 1, 3, 4, 5]), [1, 3, 4, 5])

    def test_citations_use_literal_current_source_and_mark_selection_stale_after_edits(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib = Library(tmp)
            lib.initialize()
            self.assertFalse(lib.summary_enabled())
            lib.set_summary_enabled(True)
            self.assertTrue(Library(tmp).summary_enabled())
            mid = lib.create("Demo", "pt", "processando")
            lib.save(mid, [{"start": 1.25, "end": 2.5, "key": "voz-0", "track": "chamada",
                            "text": "Ainda não foi aprovado."}], 3)
            rows = lib.rows(mid)
            lib.save_summary(mid, rows, [1, 1, 52])
            result = lib.summary(mid)
            self.assertEqual(result["rows"], rows)
            lib.rename(mid, "voz-0", "Clara")
            cite, = lib.summary(mid)["rows"]
            self.assertEqual((cite["speaker"], cite["start"], cite["text"]),
                             ("Clara", 1.25, "Ainda não foi aprovado."))
            lib.edit_accepted(mid, 1, expected=rows[0]["text"], new_text="Ainda falta aprovação.")
            self.assertEqual(lib.summary(mid), {"state": "stale", "rows": []})
            with self.assertRaisesRegex(ValueError, "transcrição mudou"):
                lib.save_summary(mid, rows, [1])
            lib.set_summary_enabled(False)
            self.assertFalse(Library(tmp).summary_enabled())
