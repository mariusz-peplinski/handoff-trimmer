# handoff-trimmer

Turn a multi-megabyte AI coding-agent session transcript into a compact
Markdown handoff that a fresh session can actually read.

Coding agents like Claude Code and Codex CLI log everything to JSONL:
thinking blocks, encrypted reasoning, full tool outputs, base64 screenshots,
housekeeping records. A long session easily grows to 20–60 MB — tens of
millions of tokens, far beyond any context window. `trim_handoff.py` cuts
that down to a Markdown document of ~0.2–0.3% of the original token count
(see [TOKEN_COUNTS.md](TOKEN_COUNTS.md)), keeping what the next session
needs: the conversation flow, which tools were called, which files were
read and written (inline, in the order it happened), and any embedded
images.

## Requirements

Python 3. That's it — stdlib only, single file.

## Usage

```sh
python trim_handoff.py <transcript.jsonl> [-o out.md] [--keep-thinking N] \
                       [--max-message N] [--max-result N] [--jsonl trimmed.jsonl] \
                       [--no-assets]
```

The transcript format is auto-detected:

- **Claude Code**: `~/.claude/projects/<project>/<uuid>.jsonl`
- **Codex CLI**: `~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl`

By default the handoff lands next to the input as `<name>.handoff.md`.

## What you get

A Markdown file with:

- **Header** — session metadata: format, session id, working directory,
  git branch, original size, tool-call statistics.
- **`## Images`** — embedded images (generated images, pasted screenshots)
  extracted to a `<output>.assets/` directory, deduped by content hash,
  each with a description when the transcript has one (e.g. the generation
  prompt). Images that are just *views of files on disk* (an agent reading
  a `.png` it already had a path to) are not duplicated — the path appears
  inline at the tool call instead.
- **`## Conversation`** — the chronological user/assistant flow with tool
  calls inline under each message, so you can see which file was read or
  written after which instruction. Thinking/reasoning blocks are dropped
  except the last one (`--keep-thinking`); tool results are capped at 300
  chars (`--max-result`); housekeeping records are removed.

`--jsonl` additionally writes a trimmed transcript (same removals, long
strings capped, binary blobs stubbed) if you want a machine-readable
version — but the Markdown is the primary artifact.

## Example

```sh
python trim_handoff.py ~/.codex/sessions/2026/06/12/rollout-….jsonl
# format: codex | 1898 records | 58,742,511 -> 251,518 bytes (0.4%)
# extracted 3 embedded image(s) -> rollout-….handoff.assets/
```

Feed the resulting `.handoff.md` to your next session — e.g. paste it in
or point the agent at it — and it picks up where the previous one left off.

## Development

See [AGENTS.md](AGENTS.md) for conventions and how to verify changes
against real sample transcripts.

## License

MIT
