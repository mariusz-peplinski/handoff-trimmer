# Token counts — handoff-trimmer

Measured 2026-09-01 on two real sessions of the author's: an 18 MB Claude
Code transcript and a 59 MB Codex CLI rollout. They contain private work
and are not in the repo; only the numbers are published. The synthetic
example in `examples/` is the reproducible one (see the README). Tokenized
with
[tiktoken](https://github.com/openai/tiktoken) 0.14.0:

- `o200k_base` — the encoding used by the GPT-4o / GPT-5 family (Codex CLI)
- `cl100k_base` — older GPT-4 encoding, shown as a second data point

Neither is Claude's actual tokenizer (Anthropic does not publish it), so
treat the Claude numbers as an approximation — real Claude token counts are
typically within ~10–15% of these.

## Results

| file | bytes | o200k tokens | cl100k tokens |
|---|---:|---:|---:|
| claude-session.jsonl | 18,195,475 | 11,762,272 | 12,318,813 |
| claude-session.handoff.md | 101,835 | 34,653 | 35,490 |
| claude-session.trimmed.jsonl | 857,916 | 323,525 | 327,674 |
| codex-session.jsonl | 58,742,511 | 38,872,226 | 40,577,118 |
| codex-session.handoff.md | 251,518 | 71,891 | 71,624 |
| codex-session.trimmed.jsonl | 805,839 | 262,228 | 263,787 |

## Compression ratios (o200k tokens)

| session | handoff.md vs original | trimmed.jsonl vs original |
|---|---:|---:|
| claude-session | 0.29% (339× smaller) | 2.75% (36× smaller) |
| codex-session | 0.18% (541× smaller) | 0.67% (148× smaller) |

## Caveats

- The raw JSONL token counts are inflated by base64 image data (base64
  tokenizes very poorly). The Codex sample contains ~37 MB of embedded
  images, so its compression ratio is a best case; sessions without images
  will land closer to the Claude sample's numbers.
- Both handoff markdowns fit comfortably in any current model's context
  window (~35k / ~72k tokens), while the originals (~12M / ~39M tokens)
  exceed every one of them by two orders of magnitude.
- Regenerate with: `pip install tiktoken`, then count with
  `tiktoken.get_encoding("o200k_base").encode(text, disallowed_special=())`.
