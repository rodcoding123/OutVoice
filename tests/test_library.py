import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from store import Library


def speech(start, text, key="voz-0", **evidence):
    return dict(start=start, end=start + 1, track="arquivo", key=key, text=text, **evidence)


class LibraryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.library = Library(self.directory)
        self.library.initialize()

    def test_assist_bindings_persist_and_resolve_only_within_the_chosen_client(self):
        session = "12345678-1234-1234-1234-123456789abc"
        default = self.library.save_assist_binding("Mará", "", "codex", session, prime=True)
        project = self.library.save_assist_binding("Mará", "Eye", "claude", session, prime=True)
        self.library.save_assist_binding("Other client", "Eye", "codex", session)
        reopened = Library(self.directory)
        self.assertFalse(default["prime"])
        self.assertTrue(project["prime"])
        self.assertEqual(reopened.assist_binding_for("mara", "EYE"), project)
        self.assertEqual(reopened.assist_binding_for("Mará", "Another project"), default)
        self.assertIsNone(reopened.assist_binding_for("Unlinked client", "Eye"))
        self.assertIsNone(reopened.assist_binding_for("", "Eye"))
        replacement = reopened.save_assist_binding("Mará", "Eye", "codex", session)
        self.assertEqual(replacement["id"], project["id"])
        self.assertEqual(reopened.assist_binding_for("Mará", "Eye")["provider"], "codex")
        reopened.remove_assist_binding(project["id"])
        self.assertEqual(reopened.assist_binding_for("Mará", "Eye"), default)
        self.assertIsNone(reopened.assist_binding(project["id"]))

    def test_reopening_preserves_chronology_and_searchable_speaker_assignments(self):
        mid = self.library.create("Reading session", "en", "processando")
        self.library.save(mid, [
            speech(4, "Second café example.", "incerta"),
            speech(1, "First café example.", "incerta"),
        ], 6)
        self.library.assign(mid, 2, "Facilitator")

        reopened = Library(self.directory)
        self.assertEqual([record["id"] for record in reopened.meetings(ready_only=True)], [mid])
        self.assertEqual(reopened.meeting(mid)["duration"], 6)
        first, second = reopened.rows(mid)
        self.assertEqual((first["seq"], first["start"], first["speaker_confirmed"]), (1, 1, 0))
        self.assertEqual((second["seq"], second["start"], second["speaker_confirmed"]), (2, 4, 1))
        self.assertEqual(
            [(hit["meeting_id"], hit["seq"], hit["text"])
             for hit in reopened.search("CAFE", speaker="facilitator")],
            [(mid, 2, "Second café example.")],
        )

    def test_groups_migrate_old_meetings_and_filter_before_pagination(self):
        first = self.library.create("First call", "en", "pronta")
        with self.library.connect(True) as db:
            db.execute("ALTER TABLE meeting DROP COLUMN conversation_group")
        self.library.initialize()
        second = self.library.create("Second call", "en", "pronta")
        other = self.library.create("Other call", "en", "pronta")
        self.assertEqual(self.library.meeting(first)["conversation_group"], "")
        self.assertEqual(self.library.set_group(first, " Leads  técnicos "), "Leads técnicos")
        self.assertEqual(self.library.set_group(second, "leads tecnicos"), "Leads técnicos")
        self.library.set_group(other, "Marketing")
        reopened = Library(self.directory)
        self.assertEqual([m["id"] for m in reopened.meetings(0, 1, True, "LEADS TECNICOS")], [second])
        self.assertEqual([m["id"] for m in reopened.meetings(1, 1, True, "leads técnicos")], [first])
        reopened.set_group(first, "")
        self.assertEqual([m["id"] for m in reopened.meetings(group="")], [first])
        self.assertEqual(reopened.meeting(first)["title"], "First call")

    def test_action_note_uses_reviewed_quote_deadline_and_confirmed_owner(self):
        mid = self.library.create("Schedule", "en", "processando")
        self.library.save(mid, [
            speech(1, "I will send the sample on Thursday.", review="Check the date."),
        ], 3)
        self.assertEqual(self.library.notes(mid), [])
        pending, = self.library.notes(mid, include_pending=True)
        self.assertTrue(pending["text_pending"])
        self.assertIsNone(pending["owner"])

        quote = "I will send the sample by Friday."
        self.library.confirm_speech(mid, 1, quote)
        def action():
            note, = [item for item in self.library.notes(mid) if item["deadline"]]
            return note

        self.assertIsNone(action()["owner"])
        self.library.rename(mid, "voz-0", "Coordinator")
        note = action()
        self.assertEqual((note["seq"], note["text"], note["owner"], note["deadline"]),
                         (1, quote, "Coordinator", "by Friday"))
        self.assertEqual(note["raw_text"], "I will send the sample on Thursday.")
        self.assertEqual(self.library.search("Thursday", mid=mid), [])
        self.assertEqual(self.library.search("Friday", mid=mid)[0]["seq"], 1)

    def test_dismissing_and_restoring_updates_transcript_search_and_pending_notes(self):
        mid = self.library.create("Reading practice", "en", "processando")
        self.library.save(mid, [
            speech(1, "I will read the appendix.", review="Check for background speech."),
            speech(4, "End of practice."),
        ], 6)

        def visible_state():
            return (
                [row["seq"] for row in self.library.rows(mid)],
                [row["seq"] for row in self.library.search("appendix", mid=mid)],
                [row["seq"] for row in self.library.notes(mid, include_pending=True)
                 if row["text_pending"]],
                self.library.pending_count(mid),
            )

        self.assertEqual(visible_state(), ([1, 2], [1], [1], 1))
        self.library.dismiss_review(mid, 1)
        self.assertEqual(visible_state(), ([2], [], [], 0))
        self.library.restore_last(mid)
        self.assertEqual(visible_state(), ([1, 2], [1], [1], 1))

    def test_spelling_learned_in_review_is_scoped_and_frozen_per_meeting(self):
        def start_meeting(client="Example studio", project="Gardens", lang="en", teach=False):
            plan = self.library.prepare_call("Vocabulary exercise", lang, "", [], client, project)
            if teach:
                self.library.add_terms(plan["id"], ["Quartzleaf"], category="product")
            mid = self.library.create(plan["title"], lang, "processando")
            self.library.use_plan(mid, plan["id"])
            return mid

        source = start_meeting(teach=True)
        previous = start_meeting()
        self.library.save(source, [speech(0, "Open Quarzleaf.", review="Check spelling.")], 2)
        self.library.confirm_speech(source, 1, "Open Quartzleaf.")

        def spellings(mid):
            return self.library.call_context(mid).get("learned_spellings", {})

        self.assertEqual(spellings(start_meeting()), {"quarzleaf": "Quartzleaf"})
        self.library.prepare_processing(previous)
        self.assertEqual(spellings(previous), {})
        for scope in ({"client": "Example lab"}, {"project": "Ponds"}, {"lang": "es"}):
            with self.subTest(scope=scope):
                self.assertEqual(spellings(start_meeting(**scope)), {})
