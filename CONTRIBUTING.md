# Contributing

This repository is a local MacWhisper-to-Logseq importer for a file-based Logseq OG graph. It watches paired `.md` summary and `.txt` transcript exports, creates a meeting page, and links it from the current daily journal. Setup and behavior details are in [README.md](README.md); repository-specific agent instructions are in [AGENTS.md](AGENTS.md).

## Before changing behavior

Keep the importer local and standard-library-only. Read the required behavior in `AGENTS.md`, especially the protections for source exports, existing graph pages, journal content, re-exports, and missing files. The AI-generated title's location in the export is still unverified; the current implementation uses the Markdown H1.

## Test every change

Run the complete suite from the repository root:

```sh
python3 -m unittest discover -s tests -v
```

Add regression tests for changed behavior. Tests should construct their own temporary export and graph folders and must not read or write the user's actual Documents folders. Do not install or unload the LaunchAgent while testing.

When reporting a change, state the tests run and their result. If a check cannot run, say why.
