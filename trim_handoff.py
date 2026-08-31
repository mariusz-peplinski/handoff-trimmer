#!/usr/bin/env python3
"""Trim Codex CLI / Claude Code session transcripts (.jsonl) into a compact
handoff document for the next session.

Usage:
    python trim_handoff.py <transcript.jsonl> [-o out.md] [--keep-thinking N]
                           [--max-result N] [--jsonl trimmed.jsonl]

Reads a Codex rollout file (~/.codex/sessions/.../rollout-*.jsonl) or a
Claude Code transcript (~/.claude/projects/<proj>/<uuid>.jsonl), drops the
bulk (thinking blocks, encrypted reasoning, full tool outputs, housekeeping
records) and writes a barebones Markdown handoff: conversation flow with
file reads/writes inline in chronological order, and the final assistant
message. Embedded images that are not views of on-disk files (generated
images, pasted screenshots) are extracted to a <output>.assets/ directory
next to the markdown and listed in an "Images" section.

Stdlib only.
"""

import argparse
import base64
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def load_jsonl(path):
    records = []
    with open(path, encoding="utf-8") as f:
        for i, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                print(f"warning: skipping unparsable line {i}", file=sys.stderr)
    return records


def detect_format(records):
    for r in records[:50]:
        t = r.get("type")
        if t in ("session_meta", "response_item", "event_msg", "turn_context"):
            return "codex"
        if t in ("assistant", "user", "attachment") and ("message" in r or "uuid" in r):
            return "claude"
    return "unknown"


def truncate(text, limit, note=True):
    if text is None:
        return ""
    if len(text) <= limit:
        return text
    if not note:
        return text[:limit]
    return f"{text[:limit]}\n[... truncated, {len(text):,} chars total]"


def first_lines(text, n, limit):
    lines = text.splitlines()
    kept = "\n".join(lines[:n])[:limit]
    if len(lines) > n:
        kept += f"\n[... {len(lines) - n} more lines, {len(text):,} chars total]"
    elif len("\n".join(lines[:n])) > limit:
        kept += f"\n[... truncated, {len(text):,} chars total]"
    return kept


# ---------------------------------------------------------------------------
# embedded image extraction
# ---------------------------------------------------------------------------

MEDIA_EXT = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp",
             "image/gif": ".gif", "image/svg+xml": ".svg"}


def sniff_ext(raw):
    if raw.startswith(b"\x89PNG"):
        return ".png"
    if raw.startswith(b"\xff\xd8"):
        return ".jpg"
    if raw.startswith(b"RIFF") and raw[8:12] == b"WEBP":
        return ".webp"
    if raw.startswith(b"GIF8"):
        return ".gif"
    return ".bin"


class AssetStore:
    """Saves embedded (base64) images to a `<output>.assets/` dir next to the
    markdown, deduped by content hash. Only images that are NOT views of an
    on-disk file belong here — file views stay as path references inline."""

    def __init__(self, out_path, enabled=True):
        self.enabled = enabled
        stem = out_path.with_suffix("")  # strip .md
        self.dir = stem.parent / (stem.name + ".assets")
        self.seen = {}     # sha1[:8] -> filename
        self.images = []   # (filename, description), one per unique image

    def rel(self, filename):
        return f"{self.dir.name}/{filename}"

    def save(self, data_b64, media_type, description):
        if not self.enabled or not data_b64:
            return None
        try:
            raw = base64.b64decode(data_b64)
        except Exception:
            return None
        h = hashlib.sha1(raw).hexdigest()[:8]
        if h in self.seen:
            return self.seen[h]
        ext = MEDIA_EXT.get(media_type, "") or sniff_ext(raw)
        name = f"img-{h}{ext}"
        self.dir.mkdir(exist_ok=True)
        (self.dir / name).write_bytes(raw)
        self.seen[h] = name
        self.images.append((name, description))
        return name

    def save_data_url(self, url, description):
        if not isinstance(url, str) or not url.startswith("data:"):
            return None
        try:
            head, data = url.split(",", 1)
        except ValueError:
            return None
        return self.save(data, head[5:].split(";")[0], description)


# ---------------------------------------------------------------------------
# tool-call summarisation (shared vocabulary across both formats)
# ---------------------------------------------------------------------------

def summarize_tool_input(name, args):
    """Return a one-liner (or short block) describing a tool call."""
    if not isinstance(args, dict):
        return truncate(str(args), 200)

    # shell-like
    for key in ("command", "cmd"):
        if key in args:
            cmd = args[key]
            if isinstance(cmd, list):
                cmd = " ".join(str(c) for c in cmd)
            return f"`{truncate(str(cmd), 300)}`"

    # path-like (Read, Glob, Grep, LS...)
    if name in ("Read", "Glob", "Grep", "LS", "NotebookRead") or "pattern" in args:
        bits = []
        for k in ("file_path", "path", "pattern", "glob", "type"):
            if k in args:
                bits.append(f"{k}={args[k]}")
        return " ".join(bits) or truncate(json.dumps(args, ensure_ascii=False), 200)

    # file-writing tools: never keep the full content
    if name in ("Write", "Edit", "MultiEdit", "NotebookEdit") or "file_path" in args:
        fp = args.get("file_path", "?")
        if "content" in args:
            n_lines = str(args["content"]).count("\n") + 1
            return f"{fp} (full write, {n_lines} lines, {len(args['content']):,} chars)"
        if "edits" in args:  # MultiEdit
            return f"{fp} ({len(args['edits'])} edits)"
        if "old_string" in args:
            return (f"{fp} (edit: replaced {len(args.get('old_string', '')):,} chars "
                    f"with {len(args.get('new_string', '')):,} chars)")
        return str(fp)

    # apply_patch / codex custom tool: list affected files
    if name in ("apply_patch",) or "*** Begin Patch" in str(args.get("input", "")):
        text = str(args.get("input", args))
        files = [ln.split(":", 1)[-1].strip() for ln in text.splitlines()
                 if ln.startswith("*** " ) and "Patch" not in ln]
        return "patch touching: " + (", ".join(files) if files else "?")

    if name in ("WebFetch", "FetchURL"):
        return str(args.get("url", truncate(json.dumps(args, ensure_ascii=False), 150)))
    if name == "WebSearch":
        return f"query: {args.get('query', '?')}"

    return truncate(json.dumps(args, ensure_ascii=False), 200)


def summarize_patch_text(text):
    """Codex apply_patch payloads arrive as raw patch text."""
    files = []
    for ln in text.splitlines():
        if ln.startswith("*** ") and "Patch" not in ln:
            files.append(ln.split(":", 1)[-1].strip())
    return "patch touching: " + (", ".join(files) if files else "?")


# ---------------------------------------------------------------------------
# claude code transcripts
# ---------------------------------------------------------------------------

CLAUDE_DROP_TYPES = {
    "mode", "permission-mode", "atis-latch", "last-prompt", "ai-title",
    "frame-link", "file-history-delta", "file-history-snapshot",
    "queue-operation", "artifact-autoreact-ledger", "artifact-comment-monitor",
    "system",
}


def trim_claude(records, args, assets):
    out = []            # markdown lines
    files_touched = Counter()
    tool_counter = Counter()
    thinking_seen = 0
    tool_calls = {}     # tool_use id -> (name, input), to identify file-backed image results
    thinking_total = sum(
        1 for r in records if r.get("type") == "assistant"
        for b in (r.get("message", {}).get("content") or [])
        if isinstance(b, dict) and b.get("type") == "thinking"
    )

    meta = {"cwd": None, "gitBranch": None, "sessionId": None}
    for r in records:
        if r.get("cwd") and not meta["cwd"]:
            meta["cwd"] = r["cwd"]
        if r.get("gitBranch") and not meta["gitBranch"]:
            meta["gitBranch"] = r["gitBranch"]
        if r.get("sessionId") and not meta["sessionId"]:
            meta["sessionId"] = r["sessionId"]

    for r in records:
        t = r.get("type")
        if t in CLAUDE_DROP_TYPES:
            continue
        if t == "attachment":
            continue  # injected context dumps; the assistant replies carry the signal
        if t not in ("user", "assistant"):
            continue

        content = r.get("message", {}).get("content")
        if isinstance(content, str):
            role = "User" if t == "user" else "Assistant"
            out.append(f"\n### {role}\n\n{truncate(content, args.max_message)}")
            continue
        if not isinstance(content, list):
            continue

        text_parts, tool_lines = [], []
        for b in content:
            if not isinstance(b, dict):
                continue
            bt = b.get("type")
            if bt == "thinking" or bt == "redacted_thinking":
                thinking_seen += 1
                if thinking_seen > thinking_total - args.keep_thinking and b.get("thinking"):
                    text_parts.append(f"> [final thinking block]\n> " +
                                      truncate(b["thinking"], 800).replace("\n", "\n> "))
            elif bt == "text":
                text_parts.append(truncate(b.get("text", ""), args.max_message))
            elif bt == "image":
                src = b.get("source", {})
                if src.get("type") == "base64":
                    fname = assets.save(src.get("data", ""), src.get("media_type", ""),
                                        "image pasted by user")
                    text_parts.append(f"[pasted image]({assets.rel(fname)})"
                                      if fname else "[pasted image — not extracted]")
            elif bt == "tool_use":
                name = b.get("name", "?")
                tool_counter[name] += 1
                inp = b.get("input", {})
                if b.get("id"):
                    tool_calls[b["id"]] = (name, inp)
                summary = summarize_tool_input(name, inp)
                tool_lines.append(f"- **{name}** {summary}")
                if isinstance(inp, dict) and inp.get("file_path"):
                    files_touched[inp["file_path"]] += 1
            elif bt == "tool_result":
                raw = b.get("content", "")
                img_items = []
                if isinstance(raw, list):
                    img_items = [c for c in raw if isinstance(c, dict) and c.get("type") == "image"]
                    raw = " ".join(str(c.get("text", "")) for c in raw if isinstance(c, dict))
                raw = str(raw)
                if b.get("is_error"):
                    tool_lines.append(f"  - ERROR: {first_lines(raw, 5, args.max_result)}")
                elif args.max_result > 0 and raw.strip():
                    tool_lines.append(f"  - result: {first_lines(raw, 2, args.max_result)}")
                for img in img_items:
                    src = img.get("source", {})
                    name, inp = tool_calls.get(b.get("tool_use_id"), ("?", {}))
                    if isinstance(inp, dict) and inp.get("file_path"):
                        continue  # view of an on-disk file; the path is already inline above
                    if src.get("type") == "base64":
                        fname = assets.save(src.get("data", ""), src.get("media_type", ""),
                                            f"image returned by {name}")
                        if fname:
                            tool_lines.append(f"  - [image returned by {name}]({assets.rel(fname)})")

        role = "User" if t == "user" else "Assistant"
        if t == "user" and not text_parts:
            # pure tool_result carrier: fold results under the preceding tool call
            out.extend(tool_lines)
        elif text_parts or tool_lines:
            out.append(f"\n### {role}\n")
            out.extend(text_parts)
            if tool_lines:
                out.append("")
                out.extend(tool_lines)

    return out, files_touched, tool_counter, meta


# ---------------------------------------------------------------------------
# codex cli transcripts
# ---------------------------------------------------------------------------

def codex_message_text(payload):
    parts = []
    for c in payload.get("content") or []:
        if isinstance(c, dict) and c.get("type") in ("input_text", "output_text"):
            parts.append(c.get("text", ""))
    return "\n".join(p for p in parts if p)


def trim_codex(records, args, assets):
    out = []
    files_touched = Counter()
    tool_counter = Counter()
    reasoning_seen = 0
    call_args = {}      # call_id -> parsed args, to identify file-backed image outputs
    reasoning_total = sum(1 for r in records
                          if r.get("type") == "response_item"
                          and r.get("payload", {}).get("type") == "reasoning")

    meta = {"cwd": None, "sessionId": None, "gitBranch": None}
    for r in records:
        if r.get("type") == "session_meta":
            p = r.get("payload", {})
            meta["cwd"] = p.get("cwd")
            meta["sessionId"] = p.get("id")

    for r in records:
        if r.get("type") != "response_item":
            continue
        p = r.get("payload", {})
        pt = p.get("type")

        if pt == "reasoning":
            reasoning_seen += 1
            if reasoning_seen > reasoning_total - args.keep_thinking:
                summ = " ".join(s.get("text", "") for s in p.get("summary") or [])
                if summ.strip():
                    out.append(f"\n### Assistant (final reasoning)\n\n> " +
                               truncate(summ, 800).replace("\n", "\n> "))
            continue

        if pt == "message":
            role = p.get("role", "?")
            if role in ("developer", "system"):
                continue
            text = codex_message_text(p)
            for c in p.get("content") or []:
                if isinstance(c, dict) and c.get("type") == "input_image":
                    fname = assets.save_data_url(c.get("image_url", ""), "image attached to message")
                    if fname:
                        text += f"\n\n[attached image]({assets.rel(fname)})"
            if not text.strip():
                continue
            # skip injected context blobs (env context, AGENTS.md echoes, skill listings)
            head = text[:300]
            if ("<environment_context>" in head or "<user_instructions>" in head
                    or "<permissions instructions>" in head
                    or head.lstrip().startswith(("# AGENTS.md instructions", "<INSTRUCTIONS>"))):
                continue
            label = {"user": "User", "assistant": "Assistant"}.get(role, role)
            out.append(f"\n### {label}\n\n{truncate(text, args.max_message)}")
            continue

        if pt in ("function_call", "custom_tool_call"):
            name = p.get("name", "?")
            tool_counter[name] += 1
            raw_args = p.get("arguments", p.get("input", ""))
            try:
                parsed = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
            except json.JSONDecodeError:
                parsed = raw_args
            if p.get("call_id"):
                call_args[p["call_id"]] = parsed if isinstance(parsed, dict) else {}
            if isinstance(parsed, dict):
                summary = summarize_tool_input(name, parsed)
                if parsed.get("file_path"):
                    files_touched[parsed["file_path"]] += 1
                if parsed.get("workdir"):
                    pass
            else:
                summary = summarize_patch_text(str(raw_args)) if "*** Begin Patch" in str(raw_args) \
                    else truncate(str(raw_args), 200)
                for f in [ln.split(":", 1)[-1].strip() for ln in str(raw_args).splitlines()
                          if ln.startswith("*** ") and "Patch" not in ln]:
                    files_touched[f] += 1
            out.append(f"- **{name}** {summary}")
            continue

        if pt in ("function_call_output", "custom_tool_call_output"):
            raw = p.get("output", "")
            if isinstance(raw, dict):
                raw = raw.get("output", json.dumps(raw))
            img_urls = []
            if isinstance(raw, list):
                parts = []
                for item in raw:
                    if isinstance(item, dict) and isinstance(item.get("text"), str):
                        parts.append(item["text"])
                    elif isinstance(item, dict) and item.get("type") == "input_image":
                        img_urls.append(item.get("image_url", ""))
                    elif isinstance(item, dict):
                        parts.append(f"[{item.get('type', 'blob')}]")
                raw = " ".join(parts)
            raw = str(raw)
            if args.max_result > 0 and raw.strip():
                out.append(f"  - result: {first_lines(raw, 2, args.max_result)}")
            for url in img_urls:
                src_args = call_args.get(p.get("call_id"), {})
                if isinstance(src_args, dict) and src_args.get("path"):
                    continue  # view of an on-disk file; the path is already inline above
                fname = assets.save_data_url(url, "image returned by tool call")
                if fname:
                    out.append(f"  - [image returned by tool call]({assets.rel(fname)})")
            continue

        if pt == "image_generation_call":
            tool_counter["image_generation"] += 1
            prompt = truncate(p.get("revised_prompt", ""), 200)
            fname = assets.save(p.get("result", ""), "",
                                (p.get("revised_prompt") or "generated image")
                                .replace("\n", "; ")[:160])
            out.append(f"- **image_generation** {prompt}")
            if fname:
                out.append(f"  - [generated image]({assets.rel(fname)})")
            continue

        if pt == "web_search_call":
            q = (p.get("action") or {}).get("query", "?")
            tool_counter["web_search"] += 1
            out.append(f"- **web_search** query: {q}")
            continue

    return out, files_touched, tool_counter, meta


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("transcript", help="path to a .jsonl transcript")
    ap.add_argument("-o", "--output", help="markdown output path (default: <name>.handoff.md next to input)")
    ap.add_argument("--keep-thinking", type=int, default=1,
                    help="how many trailing thinking/reasoning blocks to keep (default: 1)")
    ap.add_argument("--max-message", type=int, default=6000,
                    help="max chars kept per user/assistant message (default: 6000)")
    ap.add_argument("--max-result", type=int, default=300,
                    help="max chars kept per tool result; 0 drops them entirely (default: 300)")
    ap.add_argument("--jsonl", help="also write a trimmed .jsonl (housekeeping + thinking removed)")
    ap.add_argument("--no-assets", action="store_true",
                    help="do not extract embedded images to a <output>.assets/ directory")
    ns = ap.parse_args()

    path = Path(ns.transcript)
    records = load_jsonl(path)
    if not records:
        sys.exit("no records found")

    fmt = detect_format(records)
    if fmt == "unknown":
        sys.exit("unrecognized transcript format (neither codex nor claude)")

    out_path = Path(ns.output) if ns.output else path.with_suffix(".handoff.md")
    assets = AssetStore(out_path, enabled=not ns.no_assets)

    trimmer = trim_codex if fmt == "codex" else trim_claude
    body, files_touched, tool_counter, meta = trimmer(records, ns, assets)

    header = [
        f"# Session handoff — {path.name}",
        "",
        f"- source format: **{fmt}**",
        f"- source file: `{path}`",
        f"- session id: `{meta.get('sessionId') or '?'}`",
        f"- cwd: `{meta.get('cwd') or '?'}`"
        + (f" (branch `{meta['gitBranch']}`)" if meta.get("gitBranch") else ""),
        f"- original size: {path.stat().st_size:,} bytes / {len(records)} records",
        f"- tool calls: {sum(tool_counter.values())} "
        f"({', '.join(f'{k}×{v}' for k, v in tool_counter.most_common(8))})",
    ]
    if assets.images:
        header += ["", "## Images", "",
                   f"> Embedded images extracted to `{assets.dir.name}/`. Images that were "
                   "views of on-disk files are not duplicated — the file path appears inline "
                   "at the tool call that read them.", ""]
        header += [f"- [{name}]({assets.rel(name)}) — {desc}" for name, desc in assets.images]
    header += ["", "## Conversation", ""]
    header += [
        "> Trimmed: thinking blocks dropped"
        + (f" except the last {ns.keep_thinking}" if ns.keep_thinking else "")
        + f"; tool results capped at {ns.max_result} chars; housekeeping records removed."
        + " Files read/written appear inline, in order, as tool calls under each message.",
    ]

    text = "\n".join(header) + "\n" + "\n".join(body) + "\n"
    out_path.write_text(text, encoding="utf-8")

    if ns.jsonl:
        def trim_str(s, limit):
            return s if len(s) <= limit else s[:limit] + f"... [trimmed, {len(s):,} chars total]"

        trimmed = []
        reasoning_seen = 0
        reasoning_total = sum(1 for r in records
                              if r.get("type") == "response_item"
                              and r.get("payload", {}).get("type") == "reasoning")
        for r in records:
            t = r.get("type")
            if fmt == "claude":
                if t in CLAUDE_DROP_TYPES or t == "attachment":
                    continue
                # duplicated tool results / file snapshots live outside message.content
                r.pop("toolUseResult", None)
                content = r.get("message", {}).get("content")
                if isinstance(content, list):
                    kept = []
                    for b in content:
                        if not isinstance(b, dict):
                            kept.append(b)
                            continue
                        bt = b.get("type")
                        if bt in ("thinking", "redacted_thinking"):
                            continue
                        if bt == "tool_result":
                            c = b.get("content")
                            if isinstance(c, str):
                                b["content"] = trim_str(c, ns.max_result)
                            elif isinstance(c, list):
                                kept_items = []
                                for item in c:
                                    if isinstance(item, dict) and item.get("type") != "text":
                                        kept_items.append({"type": "text",
                                                           "text": f"[{item.get('type', 'blob')} removed by handoff-trimmer]"})
                                    elif isinstance(item, dict) and isinstance(item.get("text"), str):
                                        item["text"] = trim_str(item["text"], ns.max_result)
                                        kept_items.append(item)
                                    else:
                                        kept_items.append(item)
                                b["content"] = kept_items
                        if bt == "tool_use" and isinstance(b.get("input"), dict):
                            for k in ("content", "old_string", "new_string", "edits", "prompt"):
                                v = b["input"].get(k)
                                if isinstance(v, str) and len(v) > 500:
                                    b["input"][k] = f"[trimmed: {len(v):,} chars — see handoff md]"
                                elif k == "edits" and isinstance(v, list):
                                    b["input"][k] = f"[trimmed: {len(v)} edits — see handoff md]"
                        kept.append(b)
                    r["message"]["content"] = kept
            else:  # codex
                if t in ("event_msg", "turn_context"):
                    continue
                pt = r.get("payload", {}).get("type")
                if pt == "reasoning":
                    reasoning_seen += 1
                    if reasoning_seen <= reasoning_total - ns.keep_thinking:
                        continue
                    r["payload"].pop("encrypted_content", None)
                    r["payload"].pop("content", None)
                if pt in ("function_call_output", "custom_tool_call_output"):
                    o = r["payload"].get("output")
                    if isinstance(o, str):
                        r["payload"]["output"] = trim_str(o, ns.max_result)
                    elif isinstance(o, dict) and isinstance(o.get("output"), str):
                        o["output"] = trim_str(o["output"], ns.max_result)
                    elif isinstance(o, list):
                        kept_items = []
                        for item in o:
                            if isinstance(item, dict) and item.get("type") != "input_text":
                                kept_items.append({"type": "text",
                                                   "text": f"[{item.get('type', 'blob')} removed by handoff-trimmer]"})
                            elif isinstance(item, dict) and isinstance(item.get("text"), str):
                                item["text"] = trim_str(item["text"], ns.max_result)
                                kept_items.append(item)
                            else:
                                kept_items.append(item)
                        r["payload"]["output"] = kept_items
                if pt == "image_generation_call":
                    if isinstance(r["payload"].get("result"), str):
                        r["payload"]["result"] = "[image data removed by handoff-trimmer]"
                if pt in ("custom_tool_call",) and isinstance(r["payload"].get("input"), str):
                    r["payload"]["input"] = trim_str(r["payload"]["input"], ns.max_result)
                if t == "session_meta":
                    p = r.get("payload", {})
                    for k in ("base_instructions", "instructions"):
                        p.pop(k, None)
            trimmed.append(r)
        with open(ns.jsonl, "w", encoding="utf-8") as f:
            for r in trimmed:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(f"trimmed jsonl: {ns.jsonl} ({Path(ns.jsonl).stat().st_size:,} bytes)")

    print(f"format: {fmt} | {len(records)} records | {path.stat().st_size:,} -> "
          f"{out_path.stat().st_size:,} bytes ({100 * out_path.stat().st_size / path.stat().st_size:.1f}%)")
    print(f"wrote {out_path}")
    if assets.images:
        print(f"extracted {len(assets.images)} embedded image(s) -> {assets.dir}/")


if __name__ == "__main__":
    main()
