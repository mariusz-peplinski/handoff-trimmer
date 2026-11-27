# handoff-trimmer

Single-file, stdlib-only Python tool: `trim_handoff.py`.

## Purpose

Trims AI coding-agent session transcripts into a compact Markdown handoff
that a fresh agent session can read to pick up where the previous one left
off. Supports two transcript formats, auto-detected:

- **Claude Code**: `~/.claude/projects/<project>/<uuid>.jsonl`
- **Codex CLI**: `~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl`

## Usage

```sh
python trim_handoff.py <transcript.jsonl> [-o out.md] [--keep-thinking N] \
                       [--max-message N] [--max-result N] [--jsonl trimmed.jsonl] \
                       [--no-assets]
```

Default output: `<name>.handoff.md` next to the input. Requires Python 3,
no third-party packages.

## What the output contains

- Header with session metadata (format, session id, cwd, branch, sizes,
  tool-call counts).
- `## Images` — embedded images (generated images, pasted screenshots)
  extracted to a `<output>.assets/` directory next to the markdown, deduped
  by content hash. Images that are merely *views of on-disk files* (e.g.
  Claude `Read` of a `.jpg`, Codex `view_image` on a path) are **not**
  extracted — the file path already appears inline at the tool call.
- `## Conversation` — chronological user/assistant flow with tool calls
  inline under each message, so file reads/writes appear in the order they
  happened. Thinking/reasoning blocks are dropped except the last N
  (`--keep-thinking`, default 1); tool results are capped at 300 chars
  (`--max-result`); housekeeping records are removed.

`--jsonl` additionally writes a trimmed transcript (housekeeping, thinking
and binary blobs removed, long strings capped) — secondary output, the
markdown is the primary artifact.

## Conventions

- Keep it stdlib-only and single-file.
- Format-specific logic lives in `trim_claude` / `trim_codex`;
  shared tool-call summarisation in `summarize_tool_input`.
- When adding support for a new payload type, handle it in **both** the
  markdown path and the `--jsonl` trimming path.

## Testing

No test suite. The committed check is the synthetic example in
`examples/`. After changing the script, regenerate it and look at the diff:

```sh
python3 trim_handoff.py examples/claude-code-session.jsonl
git diff examples/
```

With an unchanged script on Linux (or WSL) the diff is empty. On Windows
the output has CRLF line endings and a backslash in the `source file`
header line.

Real transcripts are private session data. Keep any you test against
outside `examples/`; `.gitignore` excludes `*.jsonl`, `*.handoff.md` and
`*.handoff.assets/` everywhere except the two example files. Never commit
real session content.
