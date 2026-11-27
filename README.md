# handoff-trimmer

Turns a Claude Code or Codex CLI session transcript into a short Markdown
handoff that a fresh agent session can read in one go.

![One Read call in the raw transcript next to the same call in the handoff, and the sizes of the whole example session](docs/before-after.png)

Coding agents log every session to a JSONL file: each message, every
thinking block, full tool outputs (Claude Code stores each one twice),
base64 images and bookkeeping records. When a session runs out of context,
or you want to carry on in a clean one, that file is far too big to hand
over. `trim_handoff.py` keeps the conversation and the trail of tool calls
and drops the rest.

- One Python file, standard library only.
- Detects Claude Code and Codex CLI transcripts automatically.
- Keeps the order of events: every file read, edit and command appears
  under the message that triggered it, with the first lines of its output.
- Keeps user prompts and assistant replies (up to 6,000 characters each)
  and the last thinking block.
- Saves pasted screenshots and generated images to a folder next to the
  handoff and links them, instead of dropping them.
- Can also write a trimmed JSONL (`--jsonl`) if you want something
  machine-readable.

## Example

[`examples/claude-code-session.jsonl`](examples/claude-code-session.jsonl)
is a synthetic Claude Code session written for this repo: a made-up
Express/TypeScript project, two prompts, 26 tool calls. The handoff next to
it, [`examples/claude-code-session.handoff.md`](examples/claude-code-session.handoff.md),
is the unedited output of:

```sh
python3 trim_handoff.py examples/claude-code-session.jsonl --jsonl trimmed.jsonl
```

| File | Bytes | Lines |
|---|---:|---:|
| `claude-code-session.jsonl` (input) | 123,472 | 68 |
| `trimmed.jsonl` (`--jsonl` output) | 60,389 | 64 |
| `claude-code-session.handoff.md` | 10,316 | 273 |

The handoff is 8.4% of the input. The sample is small: the files it reads
are 20 to 80 lines long and it has no images. The bigger the tool outputs
and images in a session, the more there is to cut. On two real sessions
(an 18 MB Claude Code transcript and a 59 MB Codex CLI rollout with about
37 MB of embedded images; neither is published) the handoffs came to 0.56%
and 0.43% of the original size, and 0.29% and 0.18% of the tokens as
counted with tiktoken in [TOKEN_COUNTS.md](TOKEN_COUNTS.md).

A failing test run with 168 lines of Jest output becomes this in the
handoff; the assistant's next message, which says what failed, is kept in
full:

```
- **Bash** `npx jest test/pagination.test.ts test/orders.list.test.ts 2>&1`
  - ERROR: Exit code 1
FAIL test/pagination.test.ts
  parsePage
    ✓ reads limit and offset (3 ms)
    ✓ clamps limit to MAX_LIMIT (1 ms)
[... 164 more lines, 4,946 chars total]
```

## Requirements

Python 3, no third-party packages. Tested with Python 3.12 and 3.13 on
Linux (WSL) and Windows.

## Install

```sh
git clone https://github.com/mariusz-peplinski/handoff-trimmer.git
cd handoff-trimmer
python3 trim_handoff.py --help
```

On Windows use `python` instead of `python3`.

## Usage

```sh
python3 trim_handoff.py <transcript.jsonl> [-o OUT.md] [--keep-thinking N]
                        [--max-message N] [--max-result N]
                        [--jsonl OUT.jsonl] [--no-assets]
```

Transcripts live here:

- Claude Code: `~/.claude/projects/<project>/<session-id>.jsonl`
- Codex CLI: `~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl`

| Option | Default | Effect |
|---|---|---|
| `-o`, `--output` | `<name>.handoff.md` next to the input | Where to write the Markdown handoff. |
| `--keep-thinking N` | `1` | How many of the last thinking blocks (Claude) or reasoning summaries (Codex) to keep. `0` drops all. |
| `--max-message N` | `6000` | Character limit per user or assistant message. |
| `--max-result N` | `300` | Character limit per tool result. `0` drops them (Claude Code errors still leave an `ERROR:` marker). |
| `--jsonl PATH` | off | Also write a trimmed JSONL (details below). |
| `--no-assets` | off | Do not extract embedded images. |

The `--jsonl` output keeps the original record structure. It drops the same
bookkeeping records, all Claude thinking blocks and Codex reasoning except
the last `--keep-thinking` (summary only), cuts tool results to
`--max-result`, and replaces images inside tool results and Codex generated
images with placeholders. Images pasted into a message stay in full.

The script prints the record count and the size reduction. Embedded images
go to a folder named after the output (`x.handoff.md` gets
`x.handoff.assets/`) and are listed in an `## Images` section at the top of
the handoff.

To continue the work, start a new session and point the agent at the
handoff file, or paste it in.

The handoff contains whatever was in the session: commands, file paths,
excerpts of file contents and command output. Nothing is redacted, so read
it before you share it.

## How it decides what to cut

The handoff starts with a header (format, session id, working directory,
git branch, original size, tool-call counts), then the conversation in
order.

| In the transcript | In the handoff |
|---|---|
| User prompts and assistant replies | Kept, each cut at `--max-message` characters. |
| Thinking blocks (Claude), reasoning (Codex) | Dropped, except the last `--keep-thinking`, cut at 800 characters. Codex encrypted reasoning is always dropped. |
| Tool calls | One line each: the shell command, the file path, or a summary. `Write` shows line and character counts instead of the content, `Edit` shows how many characters it replaced, Codex `apply_patch` lists the files it touched. |
| Tool results | First 2 lines, at most `--max-result` characters, plus the total size. Claude Code errors keep 5 lines. |
| Claude Code `toolUseResult` (a second copy of each tool result) | Ignored. |
| Injected context: Claude Code `attachment` records, Codex environment context, AGENTS.md echoes, developer messages | Dropped. |
| Bookkeeping: `system`, `file-history-snapshot` and similar records, Codex `event_msg` and `turn_context` | Dropped. |
| Base64 images (pasted, generated, or returned by a tool) | Saved to `x.handoff.assets/img-<hash>.<ext>` and linked. Images that are just a view of a file on disk are not copied; the path is already in the tool line. |

Tool output keeps its first lines, not its last. When a long output has the
interesting part at the end, the handoff relies on the assistant's next
message to say what happened.

The JSONL formats are internal to Claude Code and Codex CLI and change
between versions. Record types the script does not know are skipped. A file
it cannot identify as either format is rejected with an error.

## Development

There is no test suite. To check a change, regenerate the example and diff
it against the committed output:

```sh
python3 trim_handoff.py examples/claude-code-session.jsonl
git diff --stat examples/
```

On Linux (tested under WSL) an unchanged script reproduces the committed
file byte for byte. On Windows the output has CRLF line endings and the
`source file` header line uses backslashes, so sizes there come out
slightly larger.

Keep the script single-file and stdlib-only. When you add support for a new
record or payload type, handle it in both the Markdown path and the
`--jsonl` path. [AGENTS.md](AGENTS.md) has the same notes for coding agents.

## License

MIT. See [LICENSE](LICENSE).
