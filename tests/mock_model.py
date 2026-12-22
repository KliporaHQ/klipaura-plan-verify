#!/usr/bin/env python3
"""Standalone scripted mock model for kit check (zero credits).

Serves OpenAI-compatible streaming chat completions on port 8099 with a
fixed tool-call script: declare no constraints, inspect, write report.md,
finish (refused by verify gate), verify, finish. Used only for local
kit-check smoke stages; never for dev/eval runs.
"""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SCRIPT = [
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
_counter = [0]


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
        i = min(_counter[0], len(SCRIPT) - 1)
        _counter[0] += 1
        name, args, content = SCRIPT[i]
        if req.get("stream"):
            body = sse_tool_call(f"call_{i}", name, args, content).encode()
            ctype = "text/event-stream"
        else:
            # Kit model probe expects plain JSON when not streaming.
            body = json.dumps({
                "id": "chatcmpl-mock", "object": "chat.completion",
                "model": req.get("model", "mock"),
                "choices": [{"index": 0, "finish_reason": "tool_calls",
                             "message": {"role": "assistant", "content": content,
                                         "tool_calls": [{
                                             "id": f"call_{i}", "type": "function",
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
