# MacWhisper exports to Logseq OG

This project runs a local Python importer on macOS to copy paired MacWhisper `.md` summaries and `.txt` transcripts into a file-based Logseq OG graph. `launchd` schedules regular scans. The importer uses Python's standard library and does not call AI models, APIs, MCP servers, or network services.

For project rules and test requirements, see [AGENTS.md](AGENTS.md) and [CONTRIBUTING.md](CONTRIBUTING.md).

## How it reads the supplied export format

- The journal entry title comes first from a `- Title: ...` line in the Markdown summary. That line is used as the meeting bullet label and omitted from the nested summary. If absent, the importer tries the first non-metadata line after the H1, then the H1 text itself. If the only available title is MacWhisper's generic `Meeting - Teams` heading, it uses that label rather than skipping the meeting.
- The canonical meeting identity and journal date come from the Markdown `**Date:**` line. The sample resolves to `2026-12-15 16:16`.
- The summary is the Markdown bullet content under `Summary` and the other top-level summary sections, such as `Key points`, `Decisions`, `Open questions`, and `Action items`. The `Participants` line and export metadata are left out.
- The transcript is the `.txt` file; each non-empty source line becomes one Logseq block.

The `.txt` transcript has no title or date in its contents. The importer parses its date/time from the filename and pairs it with the Markdown `Date` line: same calendar day, nearest timestamp within five minutes. It ignores title text when pairing. If there is no unique transcript match, it logs the ambiguity and leaves that meeting unimported.

If multiple `.md` exports have the same `Date` value, the importer chooses the most recently modified stable version. A `(1)` or `(2)` filename suffix does not make a new meeting. The state key is the normalized `Date` value, so a later re-export updates the existing meeting block instead of adding a duplicate. The importer saves its last rendered block in state and replaces it only if the journal still matches that version. A title-only user edit is preserved while the summary and transcript refresh; other manual edits, moved blocks, and reverted blocks are left alone. For older state files without a saved block, it locates a unique block by its transcript text, independent of the title. Missing or trashed export files never cause Logseq content to be deleted or changed.

By default, no meeting page is created. The importer adds a timestamped meeting bullet, its summary, and a collapsed transcript directly under `### Meetings` in the journal for the meeting date. If the journal has no `### Meetings` section, it adds one. Other journal content is preserved. If you later decide a meeting belongs on an existing topic page, move the journal block there manually in Logseq.

Summary and transcript text are copied into the journal. Valid `[[page references]]` in summaries remain active Logseq links (for example, `[[Katerina]]`). Other syntax that could be parsed as a property, heading, tag, block reference, or macro is neutralized. Transcript text is treated as plain text, so page references in transcripts are neutralized. Source exports are read only and never moved or changed.

## Install

1. Confirm Python 3 is available: `python3 --version`.
2. In Terminal, go to this project folder. Preview the current exports:

   ```sh
   cd /Users/Martin.Blume/dev/private/logseq-macwhisper
   python3 macwhisper_logseq_importer.py --dry-run
   ```

   This previews currently pairable exports without waiting for the two stable scans. It does not write state or touch the graph. The defaults are `~/Documents/mac-whisper-transcripts` and `~/Documents/logseq`; the graph folder must contain `pages/` and `journals/`. Override either path for a one-time run with `--export-dir` or `--graph-dir`:

   ```sh
   python3 macwhisper_logseq_importer.py \
     --export-dir "$HOME/Documents/MacWhisper Exports" \
     --graph-dir "$HOME/Documents/Work Logseq" \
     --dry-run
   ```

3. Set up regular background runs with the included LaunchAgent installer:

   ```sh
   cd /Users/Martin.Blume/dev/private/logseq-macwhisper
   python3 install_launch_agent.py \
     --export-dir "$HOME/Documents/mac-whisper-transcripts" \
     --graph-dir "$HOME/Documents/logseq"
   ```

   Replace the two paths with your actual folders. These values are saved in the generated plist, so later scheduled runs use them even when Terminal is closed. Re-run the installer with new paths to update them. If omitted, the defaults are `~/Documents/mac-whisper-transcripts` and `~/Documents/logseq`.

   The installer writes `~/Library/LaunchAgents/com.local.macwhisper-logseq-importer.plist` and loads it for your macOS user. `launchd` starts the importer when the agent loads or you log in, then runs it every 30 seconds. Each export must be unchanged across two scans before import, giving MacWhisper time to finish writing both files. You do not need to keep Terminal open.

   Check whether the agent is loaded:

   ```sh
   launchctl print gui/$(id -u)/com.local.macwhisper-logseq-importer
   ```

   Check its output and errors:

   ```sh
   tail -f ~/Library/Logs/MacWhisperLogseqImporter.log ~/Library/Logs/MacWhisperLogseqImporter.err
   ```

4. To stop automatic runs and remove the LaunchAgent:

   ```sh
   cd /Users/Martin.Blume/dev/private/logseq-macwhisper
   python3 install_launch_agent.py --uninstall
   ```

   Run the installer again to load it later. The plist template is included at `launchd/com.local.macwhisper-logseq-importer.plist.template`; normally the installer generates the personalized plist for you.

## macOS folder access

The LaunchAgent needs read access to `~/Documents/mac-whisper-transcripts` and write access to the Logseq graph. If the `--dry-run` command gets `Operation not permitted`, grant Documents access to the app running Python in **System Settings → Privacy & Security → Files & Folders**. If launchd logs the same error, macOS may require granting access to the Python executable recorded in the generated plist under **Privacy & Security → Full Disk Access**. Do not change directory `chmod` settings to work around macOS privacy controls.

## Tests

Run the standard-library tests with:

```sh
cd /Users/Martin.Blume/dev/private/logseq-macwhisper
python3 -m unittest discover -s tests -v
```

## State and recovery

The durable state file is `~/Library/Application Support/MacWhisperLogseqImporter/state.json`, outside the graph. It records file stability, imported meeting IDs, source content fingerprints, and the last generated meeting block across launchd runs, restarts, and export replacement. Unchanged exports are skipped. A newer stable export updates the existing block only if its imported content still matches the saved version. A manually changed title is kept while the nested summary and transcript update; other manual edits or reverted blocks are left alone. Legacy records without a saved block are matched using exact transcript text or a high, unique similarity match; unsuccessful matches are retried only when the export or journal changes.

While testing, if you reset the graph between runs but keep the state folder, install the LaunchAgent with `--reimport-completed`:

```sh
python3 install_launch_agent.py \
  --export-dir "$HOME/Documents/mac-whisper-transcripts" \
  --graph-dir "$HOME/Documents/logseq" \
  --reimport-completed
```

This makes completed meetings eligible for import again when the graph was reset. Identical journal entries are still deduplicated. Remove the flag by reinstalling the agent without it once testing is complete; normal runs then skip completed meetings.

### Reimport after reverting an import

Reverting journal edits in Logseq does not reset importer state. The importer will continue to skip meetings marked complete. Before switching from the earlier page-based importer, remove any generated meeting pages and revert their journal links. To reimport after reverting all prior imports, stop the LaunchAgent and move its state folder aside as a backup, then reinstall it:

```sh
cd /Users/Martin.Blume/dev/private/logseq-macwhisper
python3 install_launch_agent.py --uninstall
mv "$HOME/Library/Application Support/MacWhisperLogseqImporter" \
  "$HOME/Library/Application Support/MacWhisperLogseqImporter.backup-$(date +%Y%m%d-%H%M%S)"
python3 install_launch_agent.py \
  --export-dir "$HOME/Documents/mac-whisper-transcripts" \
  --graph-dir "$HOME/Documents/logseq"
```

This makes the importer treat available exports as new. Do this only after reverting the prior imported journal entries and removing old standalone meeting pages created by the earlier version. The current importer creates inline journal entries and does not delete old pages. The LaunchAgent runs on load and every 30 seconds; each export must be stable across two scans before import.
