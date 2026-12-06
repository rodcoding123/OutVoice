import sys
import asyncio
import importlib.util
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from answer_assist import claude_send, codex_prefetched_reply, codex_reply, excerpt, provider_arguments, reply_prompt
from live_audio import LiveAudio


class AssistTests(unittest.TestCase):
    @unittest.skipUnless(importlib.util.find_spec("mcp"), "MCP runtime not installed")
    def test_local_mcp_returns_the_frozen_excerpt(self):
        from assist_mcp import read_excerpt

        snapshot = {"ate_segundos": 10, "falas": [{"text": "The original question."}]}
        self.assertEqual(asyncio.run(read_excerpt(snapshot)), snapshot)

    def test_prepared_claude_uses_streaming_and_has_no_remote_tools(self):
        options = provider_arguments("claude", "claude.exe", "session", None, streaming=True)
        self.assertEqual(options[options.index("--input-format") + 1], "stream-json")
        self.assertNotIn("--allowedTools", options)
        self.assertIn('{"mcpServers": {}}', options)
        events = []
        stream = type("Stream", (), {"send": staticmethod(events.append)})()
        claude_send(stream, "question")
        self.assertEqual(events[0]["message"]["content"], [{"type": "text", "text": "question"}])

    def test_prepared_codex_reads_mcp_before_starting_one_turn(self):
        calls = []
        class Stream:
            def call(self, method, params):
                calls.append((method, params))
                if method == "mcpServer/tool/call":
                    return {"structuredContent": {"falas": [{"text": "Original question?"}]}}
                return {"turn": {"id": "turn"}}

            def next(self):
                return next(events)

        events = iter([
            {"method": "item/agentMessage/delta", "params": {"turnId": "turn", "delta": "Answer."}},
            {"method": "turn/completed", "params": {"turn": {"id": "turn", "status": "completed"}}},
        ])
        self.assertEqual(codex_prefetched_reply(Stream(), "fork", "en", "", lambda _: None), "Answer.")
        self.assertEqual([name for name, _ in calls], ["mcpServer/tool/call", "turn/start"])
        self.assertEqual(calls[1][1]["input"], [])
        self.assertIn("Original question?", calls[1][1]["toolOutput"]["output"])

    def test_replay_exposes_only_bounded_past_and_omits_hidden_metadata(self):
        def row(start, end, text, **extra):
            return dict(start=start, end=end, text=text, track="chamada", **extra)

        data = excerpt([row(4, 5, "old"), row(18, 19, "question", speaker="A", speaker_confirmed=True, secret="x"),
                        row(19, 21, "still speaking"), row(21, 22, "answer")], at=20, seconds=10)
        self.assertEqual([line["text"] for line in data], ["question"])
        self.assertTrue(data[0]["speaker_confirmed"])
        self.assertNotIn("secret", data[0])

    def test_echo_dedup_leaves_short_backchannels_and_the_source_track(self):
        rows = [{"start": 9., "end": 12., "track": track, "text": text} for track, text in (
            ("chamada", "Does this tool work in other languages?"),
            ("microfone", "this tool work in other languages"),
            ("microfone", "Yes, it does."))]
        kept = excerpt(rows, at=12, live=True)
        self.assertEqual([row["text"] for row in kept], [rows[0]["text"], rows[2]["text"]])

    def test_live_buffer_flushes_recent_audio_on_both_tracks(self):
        began = threading.Event()

        def decode(track, rate, start, pcm):
            began.set()
            return [dict(track=track, start=start, end=start + len(pcm) / 2 / rate, text=track)]

        audio = LiveAudio(lambda: decode)
        try:
            for track in ("microfone", "chamada"):
                audio.feed(track, 8000, 0, bytes(8000))
            rows, complete = audio.snapshot(0.5, timeout=2)
            self.assertTrue(began.is_set() and complete)
            self.assertEqual({row["track"] for row in rows}, {"microfone", "chamada"})
        finally:
            audio.close()

    def test_provider_arguments_limit_tools_and_keep_meeting_out_of_the_command_line(self):
        config = {"command": "python.exe", "args": ["assist_mcp.py", "excerpt.json"]}
        codex = provider_arguments("codex", "codex.exe", "session", config)
        claude = provider_arguments("claude", "claude.exe", "session", config)
        self.assertIn("app-server", codex)
        self.assertIn("--fork-session", claude)
        self.assertIn("--strict-mcp-config", claude)
        self.assertIn("mcp__outvoice_live__ler_trecho", claude)
        self.assertIn("ler_trecho", reply_prompt("en", "example"))

    def test_codex_only_displays_answer_after_successful_mcp_read(self):
        class Stream:
            def send(self, message):
                pass

            def call(self, method, params):
                if method == "thread/fork":
                    self.fork = params
                    return {"thread": {"id": "fork"}}
                if method == "turn/start":
                    self.turn = params
                    return {"turn": {"id": "turn"}}

            def next(self):
                return next(self.events)

        stream = Stream()
        stream.events = iter([
            {"method": "item/agentMessage/delta", "params": {"turnId": "turn", "delta": "Unverified"}},
            {"method": "item/completed", "params": {"turnId": "turn", "item": {
                "type": "mcpToolCall", "server": "outvoice_live", "tool": "ler_trecho", "status": "completed"}}},
            {"method": "item/agentMessage/delta", "params": {"turnId": "turn", "delta": "Reply"}},
            {"method": "turn/completed", "params": {"turn": {"id": "turn", "status": "completed"}}},
        ])
        output = []
        self.assertEqual(codex_reply(stream, "original", "question", output.append), "Reply")
        self.assertEqual(output, ["Reply"])
        self.assertTrue(stream.fork["ephemeral"])
        self.assertEqual(stream.turn["sandboxPolicy"], {"type": "readOnly"})


if __name__ == "__main__":
    unittest.main()
