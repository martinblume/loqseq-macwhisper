# Contributing

This repository is a local MacWhisper-to-Logseq importer for a file-based Logseq OG graph. It watches paired `.md` summary and `.txt` transcript exports and adds each meeting under `### Meetings` in the journal for its date. It does not create standalone meeting pages by default. Setup and behavior details are in [README.md](README.md); repository-specific agent instructions are in [AGENTS.md](AGENTS.md).

## Before changing behavior

Keep the importer local and standard-library-only. Read the required behavior in `AGENTS.md`, especially the protections for source exports, existing journal content, re-exports, and missing files. The current title precedence is summary `- Title:` line, first non-metadata line after the H1, then the H1 (including the generic `Meeting - Teams` heading). Use `--reimport-completed` only for repeat testing after resetting the graph; omit it for normal operation.

## Test every change

Run the complete suite from the repository root:

```sh
python3 -m unittest discover -s tests -v
```

Add regression tests for changed behavior. Tests should construct their own temporary export and graph folders and must not read or write the user's actual Documents folders. Do not install or unload the LaunchAgent while testing.

When reporting a change, state the tests run and their result. If a check cannot run, say why.
