#!/usr/bin/env python3
"""Standalone scripted mock model for kit check (zero credits).

Instruction-aware: handles the kit smoke task (hello.txt = HELLO), the kit
MCP task (call secret_word, write mcp.txt), and a generic report.md task.
State is derived from the conversation messages, so model probes do not
offset the script. Honours streaming and non-streaming requests.
Never for dev/eval runs.
"""
import json
import os
import re
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def sse_tool_call(call_id, name, args, content=""):
    chunks = [
        {"choices": [{"delta": {"content": content}, "finish_reason": None}]},
        {"choices": [{"delta": {"tool_calls": [{
            "index": 0, "id": call_id, "type": "function",
            "function": {"name": name, "arguments": json.dumps(args)}}]},
            "finish_reason": None}]},
        {"choices": [{"delta": {}, "finish_reason": "tool_calls"}],
         "usage": {"prompt_tokens": 100, "completion_tokens": 20}},
    ]
    return "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"


def conversation_text(messages):
    parts = []
    for m in messages or []:
        c = m.get("content")
        if isinstance(c, str):
            parts.append(c)
        elif isinstance(c, list):
            for b in c:
                if isinstance(b, dict) and isinstance(b.get("text"), str):
                    parts.append(b["text"])
        for tc in m.get("tool_calls") or []:
            parts.append(json.dumps(tc))
    return "\n".join(parts)


def prior_tool_names(messages):
    names = []
    for m in messages or []:
        for tc in m.get("tool_calls") or []:
            fn = (tc.get("function") or {}).get("name")
            if fn:
                names.append(fn)
    return names


def next_call(req):
    messages = req.get("messages") or []
    text = conversation_text(messages)
    done = prior_tool_names(messages)
    n = len(done)

    if "secret_word" in text and "mcp.txt" in text:
        word = re.search(r"MCP-[0-9A-Fa-f]+", text)
        if "mcp_call" not in done:
            return ("mcp_call",
                    {"server": "apps", "tool": "secret_word", "arguments": {}},
                    "Plan: call secret_word, write mcp.txt.")
        if word and text.count("write_file") == 0:
            return ("write_file",
                    {"path": "mcp.txt", "content": word.group(0)},
                    "Writing the secret word.")
        if "read_file" not in done:
            return ("read_file", {"path": "mcp.txt"}, "Verifying.")
        return ("finish",
                {"summary": "Deliverable: mcp.txt with the secret word.",
                 "deliverables": ["mcp.txt"]}, "done")

    if "hello.txt" in text:
        if "write_file" not in done:
            return ("write_file",
                    {"path": "hello.txt", "content": "HELLO\n"},
                    "Plan: create hello.txt containing HELLO.")
        if "read_file" not in done:
            return ("read_file", {"path": "hello.txt"}, "Verifying.")
        return ("finish",
                {"summary": "Deliverable: hello.txt containing HELLO.",
                 "deliverables": ["hello.txt"]}, "done")

    script = [
        ("constraint_ledger", {"action": "declare_none"},
         "Plan: smoke deliverable report.md."),
        ("exec", {"command": "ls -la"}, "Inspecting workdir."),
        ("write_file", {"path": "report.md",
                        "content": "# Smoke report\nHarness operational.\n"},
         "Writing deliverable."),
        ("finish", {"summary": "Wrote report.md", "deliverables": ["report.md"]},
         "Done early."),
        ("read_file", {"path": "report.md"}, "Verifying from disk."),
        ("finish", {"summary": "Deliverable: report.md, verified on disk.",
                    "deliverables": ["report.md"]}, "Verified."),
    ]
    return script[min(n, len(script) - 1)]


class MockModel(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        body = json.dumps({"object": "list",
                           "data": [{"id": "mock", "object": "model"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length)
        try:
            req = json.loads(raw or b"{}")
        except Exception:
            req = {}
        delay=float(os.environ.get("MOCK_DELAY_SEC","0") or 0)
        if delay: time.sleep(delay)
        name, args, content = next_call(req)
        call_id = f"call_{len(prior_tool_names(req.get('messages')))}"
        if req.get("stream"):
            body = sse_tool_call(call_id, name, args, content).encode()
            ctype = "text/event-stream"
        else:
            body = json.dumps({
                "id": "chatcmpl-mock", "object": "chat.completion",
                "model": req.get("model", "mock"),
                "choices": [{"index": 0, "finish_reason": "tool_calls",
                             "message": {"role": "assistant", "content": content,
                                         "tool_calls": [{
                                             "id": call_id, "type": "function",
                                             "function": {
                                                 "name": name,
                                                 "arguments": json.dumps(args)}}]}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 20},
            }).encode()
            ctype = "application/json"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8099), MockModel).serve_forever()
