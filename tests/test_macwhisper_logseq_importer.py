import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
import plistlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import macwhisper_logseq_importer as importer
import install_launch_agent as launch_agent


SAMPLE_MD = """# Meeting - Teams

- Title: RDM Data Model - central bank integration

**Date:** 15. December 2026 at 16:16

**Duration:** 12m 2s

---

- Participants: [[Marcin]], [[Martin]]
- Summary:
\t- First summary item
- Key points:
\t- Transaction flow
\t\t- Commit before the response
- **Decisions:**
\t- Use one transaction
- Open questions:
\t- Which collection?
- Action items:
\t- TODO Implement the first version
"""


class ImporterTests(unittest.TestCase):
    def test_launch_agent_records_custom_export_and_graph_paths(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            export_dir = root / "Whisper exports"
            graph_dir = root / "My Logseq graph"
            plist = launch_agent.build_plist(export_dir, graph_dir, "/usr/bin/python3")
            round_trip = plistlib.loads(plistlib.dumps(plist))
            self.assertEqual(
                round_trip["ProgramArguments"],
                [
                    "/usr/bin/python3",
                    str(launch_agent.PROGRAM),
                    "--export-dir",
                    str(export_dir.resolve()),
                    "--graph-dir",
                    str(graph_dir.resolve()),
                ],
            )
            testing_plist = launch_agent.build_plist(
                export_dir, graph_dir, "/usr/bin/python3", reimport_completed=True
            )
            self.assertEqual(testing_plist["ProgramArguments"][-1], "--reimport-completed")

    def test_extracts_title_date_and_nested_summary(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "anything.md"
            path.write_text(SAMPLE_MD, encoding="utf-8")
            summary = importer.parse_summary_export(path)
            self.assertEqual(summary.title, "RDM Data Model - central bank integration")
            self.assertEqual(summary.meeting_datetime, datetime(2026, 12, 15, 16, 16))
            self.assertIn("\t\t- Commit before the response", summary.summary_text)
            self.assertIn("\t- Decisions", summary.summary_text)
            self.assertNotIn("Participants", summary.summary_text)
            self.assertNotIn("Title:", summary.summary_text)

    def test_title_fallback_uses_post_heading_title_then_generic_heading(self):
        without_explicit_title = SAMPLE_MD.replace("- Title: RDM Data Model - central bank integration\n\n", "")
        titled = without_explicit_title.replace("# Meeting - Teams\n", "# Meeting - Teams\n\nCentral bank integration\n")
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "meeting.md"
            path.write_text(titled, encoding="utf-8")
            self.assertEqual(importer.parse_title(titled), "Central bank integration")
            path.write_text(without_explicit_title, encoding="utf-8")
            self.assertEqual(importer.parse_summary_export(path).title, "Meeting - Teams")

    def test_informative_heading_is_fallback_title(self):
        markdown = SAMPLE_MD.replace("- Title: RDM Data Model - central bank integration\n\n", "")
        markdown = markdown.replace("# Meeting - Teams", "# Quarterly Planning")
        self.assertEqual(importer.parse_title(markdown), "Quarterly Planning")

    def test_pairs_by_date_and_nearest_time_not_title_and_uses_latest_reexport(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            old_md = root / "Old title 2026-12-15 16_16_21.md"
            new_md = root / "AI title changed 2026-12-15 16_16_21 (1).md"
            txt = root / "Different transcript label 2026-12-15 16_16_49.txt"
            old_md.write_text(SAMPLE_MD, encoding="utf-8")
            new_md.write_text(SAMPLE_MD.replace("First summary item", "Updated summary item"), encoding="utf-8")
            txt.write_text("Transcript line", encoding="utf-8")
            os.utime(old_md, ns=(1_000_000_000, 1_000_000_000))
            os.utime(new_md, ns=(2_000_000_000, 2_000_000_000))
            pairs, errors = importer.find_pairs([old_md, new_md, txt], None)
            self.assertEqual(errors, [])
            self.assertEqual(len(pairs), 1)
            self.assertEqual(pairs[0].summary.path, new_md)
            self.assertEqual(pairs[0].transcript_path, txt)

    def test_tied_transcript_candidates_are_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            md = root / "Meeting.md"
            md.write_text(SAMPLE_MD, encoding="utf-8")
            one = root / "A 2026-12-15 16_15_00.txt"
            two = root / "B 2026-12-15 16_17_00.txt"
            one.write_text("A", encoding="utf-8")
            two.write_text("B", encoding="utf-8")
            pairs, errors = importer.find_pairs([md, one, two], None)
            self.assertEqual(pairs, [])
            self.assertTrue(any("Ambiguous transcript match" in error for error in errors))

    def test_render_escapes_logseq_markup_and_preserves_transcript_lines(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            md = root / "Meeting.md"
            txt = root / "Meeting 2026-12-15 16_16_21.txt"
            summary_md = SAMPLE_MD.replace(
                "TODO Implement the first version",
                "[[Katerina]]: Implement the first version",
            )
            md.write_text(summary_md, encoding="utf-8")
            txt.write_text("# heading\n\nname:: [[Page]]\n#tag", encoding="utf-8")
            summary = importer.parse_summary_export(md)
            entry = importer.render_meeting_entry(importer.ImportPair(summary, txt))
            self.assertIn("\t\t\t- [[Katerina]]: Implement the first version", entry)
            self.assertIn("＃ heading", entry)
            self.assertIn("name∷ [［Page］]", entry)
            self.assertIn("＃tag", entry)
            self.assertIn("\t\t  collapsed:: true", entry)
            self.assertIn("\t\t\t- name∷ [［Page］]", entry)

    def test_commit_is_idempotent_and_preserves_existing_journal(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            graph = root / "graph"
            (graph / "pages").mkdir(parents=True)
            journals = graph / "journals"
            journals.mkdir()
            journal = journals / "2026_12_15.md"
            journal.write_text("- Existing note\n", encoding="utf-8")
            md = root / "Meeting.md"
            txt = root / "Meeting 2026-12-15 16_16_21.txt"
            md.write_text(SAMPLE_MD, encoding="utf-8")
            txt.write_text("Transcript line", encoding="utf-8")
            pair = importer.ImportPair(importer.parse_summary_export(md), txt)
            state_path = root / "outside-graph" / "state.json"
            state = {"version": 1, "observed": {}, "meetings": {}}

            self.assertTrue(importer.commit_pair(pair, state, state_path, graph, False))
            self.assertFalse(importer.commit_pair(pair, state, state_path, graph, False))
            self.assertIn("- Existing note", journal.read_text(encoding="utf-8"))
            journal_content = journal.read_text(encoding="utf-8")
            self.assertIn("### Meetings\n\t- RDM Data Model - central bank integration (16:16)", journal_content)
            self.assertIn("\t\t- Summary", journal_content)
            self.assertIn("\t\t- Transcript", journal_content)
            self.assertNotIn("[[Meeting 2026-12-15", journal_content)
            self.assertEqual(list((graph / "pages").iterdir()), [])
            self.assertEqual(journal_content.count("RDM Data Model - central bank integration (16:16)"), 1)

    def test_newer_export_updates_unchanged_imported_meeting_block(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            graph = root / "graph"
            (graph / "pages").mkdir(parents=True)
            journals = graph / "journals"
            journals.mkdir()
            journal = journals / "2026_12_15.md"
            journal.write_text(
                "### Meetings\n\t- Existing meeting\n"
                "- ### Notes\n\t- Keep existing note\n"
                "- ### Tasks\n\t- Keep existing task\n",
                encoding="utf-8",
            )
            md = root / "Meeting.md"
            txt = root / "Meeting 2026-12-15 16_16_21.txt"
            md.write_text(SAMPLE_MD, encoding="utf-8")
            txt.write_text("Transcript line", encoding="utf-8")
            first_pair = importer.ImportPair(importer.parse_summary_export(md), txt)
            state_path = root / "outside-graph" / "state.json"
            state = {"version": 1, "observed": {}, "meetings": {}}

            self.assertTrue(importer.commit_pair(first_pair, state, state_path, graph, False))
            md.write_text(
                SAMPLE_MD.replace("RDM Data Model - central bank integration", "Updated meeting title")
                .replace("First summary item", "Regenerated summary item"),
                encoding="utf-8",
            )
            newer_pair = importer.ImportPair(importer.parse_summary_export(md), txt)
            self.assertTrue(importer.commit_pair(newer_pair, state, state_path, graph, False))

            journal_content = journal.read_text(encoding="utf-8")
            self.assertIn("Updated meeting title (16:16)", journal_content)
            self.assertIn("Regenerated summary item", journal_content)
            self.assertNotIn("First summary item", journal_content)
            self.assertNotIn("RDM Data Model - central bank integration (16:16)", journal_content)
            self.assertEqual(journal_content.count("(16:16)"), 1)
            self.assertIn("\n- ### Notes\n\t- Keep existing note\n", journal_content)
            self.assertIn("\n- ### Tasks\n\t- Keep existing task\n", journal_content)

    def test_newer_export_does_not_replace_a_manually_edited_block(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            graph = root / "graph"
            (graph / "pages").mkdir(parents=True)
            journals = graph / "journals"
            journals.mkdir()
            journal = journals / "2026_12_15.md"
            journal.write_text("### Meetings\n", encoding="utf-8")
            md = root / "Meeting.md"
            txt = root / "Meeting 2026-12-15 16_16_21.txt"
            md.write_text(SAMPLE_MD, encoding="utf-8")
            txt.write_text("Transcript line", encoding="utf-8")
            first_pair = importer.ImportPair(importer.parse_summary_export(md), txt)
            state_path = root / "outside-graph" / "state.json"
            state = {"version": 1, "observed": {}, "meetings": {}}
            importer.commit_pair(first_pair, state, state_path, graph, False)

            edited = journal.read_text(encoding="utf-8").replace("First summary item", "My manual note")
            journal.write_text(edited, encoding="utf-8")
            md.write_text(SAMPLE_MD.replace("First summary item", "Regenerated summary item"), encoding="utf-8")
            newer_pair = importer.ImportPair(importer.parse_summary_export(md), txt)

            self.assertFalse(importer.commit_pair(newer_pair, state, state_path, graph, False))
            self.assertEqual(journal.read_text(encoding="utf-8"), edited)
            self.assertIn("last_attempted_export", state["meetings"][first_pair.summary.meeting_id])
            self.assertFalse(importer.commit_pair(newer_pair, state, state_path, graph, False))
            self.assertEqual(journal.read_text(encoding="utf-8"), edited)

    def test_newer_export_does_not_recreate_a_deleted_meeting_block(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            graph = root / "graph"
            (graph / "journals").mkdir(parents=True)
            journal = graph / "journals" / "2026_12_15.md"
            journal.write_text("### Meetings\n", encoding="utf-8")
            md = root / "Meeting.md"
            txt = root / "Meeting 2026-12-15 16_16_21.txt"
            md.write_text(SAMPLE_MD, encoding="utf-8")
            txt.write_text("Transcript line", encoding="utf-8")
            first_pair = importer.ImportPair(importer.parse_summary_export(md), txt)
            state_path = root / "outside-graph" / "state.json"
            state = {"version": 1, "observed": {}, "meetings": {}}
            importer.commit_pair(first_pair, state, state_path, graph, False)

            journal.write_text("### Meetings\n\t- Keep this journal note\n", encoding="utf-8")
            md.write_text(SAMPLE_MD.replace("First summary item", "Regenerated summary item"), encoding="utf-8")
            newer_pair = importer.ImportPair(importer.parse_summary_export(md), txt)

            self.assertFalse(importer.commit_pair(newer_pair, state, state_path, graph, False))
            journal_content = journal.read_text(encoding="utf-8")
            self.assertEqual(journal_content, "### Meetings\n\t- Keep this journal note\n")
            self.assertNotIn("Regenerated summary item", journal_content)

    def test_newer_export_does_not_move_a_meeting_back_from_a_topic_page(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            graph = root / "graph"
            (graph / "journals").mkdir(parents=True)
            (graph / "pages").mkdir()
            journal = graph / "journals" / "2026_12_15.md"
            journal.write_text("### Meetings\n", encoding="utf-8")
            topic_page = graph / "pages" / "RDM.md"
            topic_page.write_text("# RDM\n", encoding="utf-8")
            md = root / "Meeting.md"
            txt = root / "Meeting 2026-12-15 16_16_21.txt"
            md.write_text(SAMPLE_MD, encoding="utf-8")
            txt.write_text("Transcript line", encoding="utf-8")
            first_pair = importer.ImportPair(importer.parse_summary_export(md), txt)
            state_path = root / "outside-graph" / "state.json"
            state = {"version": 1, "observed": {}, "meetings": {}}
            importer.commit_pair(first_pair, state, state_path, graph, False)
            imported_block = state["meetings"][first_pair.summary.meeting_id]["rendered_entry"]

            journal.write_text("### Meetings\n", encoding="utf-8")
            topic_page.write_text("# RDM\n" + imported_block + "\n", encoding="utf-8")
            md.write_text(SAMPLE_MD.replace("First summary item", "Regenerated summary item"), encoding="utf-8")
            newer_pair = importer.ImportPair(importer.parse_summary_export(md), txt)
            moved_page_content = topic_page.read_text(encoding="utf-8")

            self.assertFalse(importer.commit_pair(newer_pair, state, state_path, graph, False))
            self.assertEqual(journal.read_text(encoding="utf-8"), "### Meetings\n")
            self.assertEqual(topic_page.read_text(encoding="utf-8"), moved_page_content)
            self.assertIn("First summary item", moved_page_content)
            self.assertNotIn("Regenerated summary item", moved_page_content)
            self.assertIn("last_attempted_export", state["meetings"][first_pair.summary.meeting_id])

    def test_title_only_edit_is_preserved_while_newer_summary_updates(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            graph = root / "graph"
            (graph / "journals").mkdir(parents=True)
            journal = graph / "journals" / "2026_12_15.md"
            journal.write_text("### Meetings\n", encoding="utf-8")
            md = root / "Meeting.md"
            txt = root / "Meeting 2026-12-15 16_16_21.txt"
            md.write_text(SAMPLE_MD, encoding="utf-8")
            txt.write_text("Transcript line", encoding="utf-8")
            first_pair = importer.ImportPair(importer.parse_summary_export(md), txt)
            state_path = root / "outside-graph" / "state.json"
            state = {"version": 1, "observed": {}, "meetings": {}}
            importer.commit_pair(first_pair, state, state_path, graph, False)

            journal.write_text(
                journal.read_text(encoding="utf-8").replace(
                    "\t- RDM Data Model - central bank integration (16:16)",
                    "\t- My manually chosen title",
                ),
                encoding="utf-8",
            )
            md.write_text(SAMPLE_MD.replace("First summary item", "Regenerated summary item"), encoding="utf-8")
            newer_pair = importer.ImportPair(importer.parse_summary_export(md), txt)

            self.assertTrue(importer.commit_pair(newer_pair, state, state_path, graph, False))
            journal_content = journal.read_text(encoding="utf-8")
            self.assertIn("\t- My manually chosen title", journal_content)
            self.assertIn("Regenerated summary item", journal_content)
            self.assertNotIn("First summary item", journal_content)

    def test_newer_export_updates_legacy_import_by_transcript_not_title(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            graph = root / "graph"
            (graph / "journals").mkdir(parents=True)
            journal = graph / "journals" / "2026_12_15.md"
            journal.write_text(
                "### Meetings\n"
                "\t- My manually chosen title\n"
                "\t\t- Summary\n"
                "\t\t\t- First summary item\n"
                "\t\t- Transcript\n"
                "\t\t  collapsed:: true\n"
                "\t\t\t- Transcript line\n",
                encoding="utf-8",
            )
            md = root / "Meeting.md"
            txt = root / "Meeting 2026-12-15 16_16_21.txt"
            md.write_text(SAMPLE_MD.replace("First summary item", "Regenerated summary item"), encoding="utf-8")
            txt.write_text("Transcript line", encoding="utf-8")
            pair = importer.ImportPair(importer.parse_summary_export(md), txt)
            state_path = root / "outside-graph" / "state.json"
            state = {
                "version": 1,
                "observed": {},
                "meetings": {
                    pair.summary.meeting_id: {
                        "status": "complete",
                        "title": pair.summary.title,
                        "journal_file": "journals/2026_12_15.md",
                    }
                },
            }

            self.assertTrue(importer.commit_pair(pair, state, state_path, graph, False))
            journal_content = journal.read_text(encoding="utf-8")
            self.assertIn("\t- My manually chosen title", journal_content)
            self.assertIn("Regenerated summary item", journal_content)
            self.assertNotIn("First summary item", journal_content)
            self.assertEqual(journal_content.count("My manually chosen title"), 1)

    def test_legacy_import_uses_unique_high_similarity_transcript_match(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            graph = root / "graph"
            (graph / "journals").mkdir(parents=True)
            journal = graph / "journals" / "2026_12_15.md"
            md = root / "Meeting.md"
            txt = root / "Meeting 2026-12-15 16_16_21.txt"
            transcript = "\n".join(f"transcript line {index:02d}" for index in range(40))
            md.write_text(SAMPLE_MD, encoding="utf-8")
            txt.write_text(transcript, encoding="utf-8")
            old_pair = importer.ImportPair(importer.parse_summary_export(md), txt)
            old_entry = importer.render_meeting_entry(old_pair)
            old_entry = old_entry.replace(
                "\t- RDM Data Model - central bank integration (16:16)",
                "\t- My manually chosen title",
            ).replace("transcript line 20", "slightly edited old transcript line")
            journal.write_text("### Meetings\n" + old_entry + "\n", encoding="utf-8")

            md.write_text(SAMPLE_MD.replace("First summary item", "Regenerated summary item"), encoding="utf-8")
            newer_pair = importer.ImportPair(importer.parse_summary_export(md), txt)
            state_path = root / "outside-graph" / "state.json"
            state = {
                "version": 1,
                "observed": {},
                "meetings": {
                    newer_pair.summary.meeting_id: {
                        "status": "complete",
                        "title": newer_pair.summary.title,
                        "journal_file": "journals/2026_12_15.md",
                    }
                },
            }

            self.assertTrue(importer.commit_pair(newer_pair, state, state_path, graph, False))
            journal_content = journal.read_text(encoding="utf-8")
            self.assertIn("\t- My manually chosen title", journal_content)
            self.assertIn("Regenerated summary item", journal_content)
            self.assertNotIn("slightly edited old transcript line", journal_content)

    def test_meeting_entry_stays_inside_meetings_before_logseq_heading_blocks(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            journal = root / "2026_12_15.md"
            journal.write_text(
                "### Meetings\n"
                "\t- Existing meeting\n"
                "- ### Tasks\n"
                "\t- Keep this task\n"
                "- ### Notes\n"
                "\t- Keep this note\n",
                encoding="utf-8",
            )
            entry = "\t- New meeting (16:16)\n\t\t- Summary\n\t\t\t- Details"

            importer.ensure_journal_entry(journal, entry)
            content = journal.read_text(encoding="utf-8")
            self.assertIn("\t- Existing meeting\n" + entry + "\n- ### Tasks", content)
            self.assertLess(content.index(entry), content.index("- ### Tasks"))
            self.assertLess(content.index("- ### Tasks"), content.index("- ### Notes"))

    def test_completed_import_is_not_recreated_after_manual_revert(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            graph = root / "graph"
            (graph / "pages").mkdir(parents=True)
            journals = graph / "journals"
            journals.mkdir()
            meeting_link = "- [[Meeting 2026-12-15 Meeting - Teams]]"
            old_journal = journals / "2026_12_16.md"
            old_journal.write_text(f"### Notes\n{meeting_link}\n", encoding="utf-8")
            summary_path = root / "Meeting.md"
            transcript_path = root / "Meeting 2026-12-15 16_16_21.txt"
            summary_path.write_text(SAMPLE_MD, encoding="utf-8")
            transcript_path.write_text("Transcript line", encoding="utf-8")
            pair = importer.ImportPair(importer.parse_summary_export(summary_path), transcript_path)
            state_path = root / "outside-graph" / "state.json"
            state = {
                "version": 1,
                "observed": {},
                "meetings": {
                    pair.summary.meeting_id: {
                        "status": "complete",
                        "page_file": "Meeting 2026-12-15 Meeting - Teams.md",
                        "page_name": "Meeting 2026-12-15 Meeting - Teams",
                        "journal_file": "journals/2026_12_16.md",
                        "journal_link": meeting_link,
                    }
                },
            }

            self.assertFalse(importer.commit_pair(pair, state, state_path, graph, False))
            self.assertEqual(old_journal.read_text(encoding="utf-8"), f"### Notes\n{meeting_link}\n")
            self.assertFalse((journals / "2026_12_15.md").exists())
            self.assertEqual(list((graph / "pages").iterdir()), [])

    def test_reimport_completed_adds_entry_after_graph_reset_without_duplicates(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            graph = root / "graph"
            (graph / "pages").mkdir(parents=True)
            journals = graph / "journals"
            journals.mkdir()
            journal = journals / "2026_12_15.md"
            journal.write_text("### Meetings\n", encoding="utf-8")
            summary_path = root / "Meeting.md"
            transcript_path = root / "Meeting 2026-12-15 16_16_21.txt"
            summary_path.write_text(SAMPLE_MD, encoding="utf-8")
            transcript_path.write_text("Transcript line", encoding="utf-8")
            pair = importer.ImportPair(importer.parse_summary_export(summary_path), transcript_path)
            state_path = root / "outside-graph" / "state.json"
            state = {
                "version": 1,
                "observed": {},
                "meetings": {
                    pair.summary.meeting_id: {
                        "status": "complete",
                        "title": pair.summary.title,
                        "journal_file": "journals/2026_12_15.md",
                    }
                },
            }

            self.assertTrue(importer.commit_pair(pair, state, state_path, graph, False, reimport_completed=True))
            first_result = journal.read_text(encoding="utf-8")
            self.assertTrue(importer.commit_pair(pair, state, state_path, graph, False, reimport_completed=True))
            self.assertEqual(journal.read_text(encoding="utf-8"), first_result)
            self.assertEqual(first_result.count("RDM Data Model - central bank integration (16:16)"), 1)

if __name__ == "__main__":
    unittest.main()
