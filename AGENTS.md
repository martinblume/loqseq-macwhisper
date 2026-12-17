# Agent instructions

## Project purpose

This project imports MacWhisper's local Markdown summaries and plain-text transcripts directly into the dated `### Meetings` section of a file-based Logseq OG journal on macOS. It runs periodically as a per-user `launchd` agent. The repository root contains the importer, installer, tests, and docs.

The importer uses only Python's standard library. It does not use AI models, external APIs, MCP, the Logseq API, or network access. Default paths are `~/Documents/mac-whisper-transcripts` for exports and `~/Documents/logseq` for the graph. Persistent import state belongs under `~/Library/Application Support/MacWhisperLogseqImporter`, outside the graph.

## Required behavior

- Treat MacWhisper exports as read-only. Never rename, move, rewrite, or delete an export.
- Import only when a Markdown summary and a matching transcript are both present and stable. The Markdown `Date` field identifies the meeting; pair the transcript by same-day filename timestamp and nearest time within the configured window. Do not rely on filename titles matching.
- Add each meeting as a timestamped journal bullet with nested summary and collapsed transcript blocks. Do not create a standalone meeting page by default.
- A later export with the same meeting date/time is a re-export of the same meeting. Fingerprint the summary and transcript content to detect re-exports and avoid retrying unchanged files on every scan. Update the existing importer-created journal block with the newest summary and transcript; do not duplicate it. Keep the last rendered block in state and only overwrite it when the journal still matches that saved version. A title-only user edit may be preserved while refreshing the rest of the block. For legacy state without a saved block, locate a unique block by its transcript text, independent of title; exact matching is preferred, with a high and unique similarity threshold for transcript re-exports. If other content was manually edited, the block was reverted or moved, or a unique match cannot be found, leave it unchanged and log why.
- During development, `--reimport-completed` may be used after the graph has been reset while importer state is retained. The normal/default mode continues to skip completed imports.
- Missing export files must never remove or alter graph content.
- Preserve existing journal content, place the meeting block in the journal for the meeting date under `### Meetings` (creating the section if needed), and avoid duplicate entries.
- Skip unchanged completed imports on later scans. Do not restore or relocate graph content that a user manually edited, reverted, or moved; re-export updates apply only to an identifiable existing block.
- Keep imports local and file-based. Do not add a network service, model call, plugin bridge, or extra dependency.
- Keep per-meeting failures isolated: log the failure and continue scanning other meetings.
- Use a non-empty `- Title:` value in the summary as the journal meeting label and omit that line from the imported summary. If absent, try the first non-metadata line after the H1, then the H1 text. If the only available title is the generic `Meeting - Teams` heading, use it as the journal meeting label. Wait for a re-export only when there is no usable title or heading. Keep title parsing covered by regression tests.

## Change and test workflow

- Every code or behavior change must be tested before it is considered complete. Run the full standard-library suite:

  ```sh
  python3 -m unittest discover -s tests -v
  ```

- Add or update a regression test for each behavior change. Tests must use temporary directories and synthetic/redacted content; never point tests at the user's real export folder or Logseq graph.
- For documentation-only changes, run the test suite as a final repository check as well.
- When changing launchd setup, validate the generated plist with `plistlib` in a test or a local check. Do not install, unload, or alter the user's LaunchAgent as part of tests.
- Before finishing, report what changed, which checks ran, and any check that could not be completed.

## Implementation guidance

- Keep the runtime dependency-free and compatible with the Python version shipped/installed on current Apple Silicon macOS systems. Avoid third-party packages and shelling out except where the installer must call `launchctl`.
- Make filesystem writes atomic where practical. Keep state outside the graph and preserve its recovery/idempotence behavior.
- Treat filenames and imported text as untrusted input. Sanitize the journal entry label and neutralize risky Logseq syntax while retaining readable text. Preserve valid `[[page references]]` in summaries as active Logseq links; transcript content remains plain text.
- Keep defaults and setup instructions synchronized between the importer, installer, plist template, and README.
- Do not broaden this into a general transcript manager; preserve the focused MacWhisper-to-Logseq workflow.
