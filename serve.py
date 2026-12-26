#!/usr/bin/env python3
"""KLIPAURA agent harness for Physical-Engineering's Last Exam (protocol v1).

Written from scratch against the documented wire protocol. Design (v5):
recon -> plan (deliverables + hard constraints registered in a ledger)
-> execute tool loop (circuit breaker on repeated identical failures)
-> independent verify pass (ledger audit + fix loop) -> deterministic
pre-finish assertion (unknown != PASS) + deliverable checker -> done.
HARNESS_VERIFY_GATE=off ablates the verify/ledger finish refusals only
(for ablation runs); the deliverable checker always stays on.

The model is reached through an OpenAI-compatible Chat Completions endpoint
taken from MODEL_BASE_URL / MODEL_API_KEY / MODEL_NAME (OPENAI_* fallback).
No keys live in this repository. No provider-hosted tools are used; every
tool below executes inside the task container via the evaluator bridge.
"""
import asyncio
import base64
import hashlib
import json
import os
import re
import shlex
import sys
import time
import traceback
import uuid
from urllib.parse import urlparse

import httpx
import websockets

MAX_FRAME = 16 * 2**20
# v9 token diet: Go 5h limit exhausted at 2.5-3.7M input tokens/task.
# Input burn ~= turns x resent context, so cut both factors: context
# 100k->55k chars, tool results 6k->3.5k, turns 130->85, token cap
# 3.5M->1.8M. Production gates (v8) unchanged: draft-first still wins.
TOOL_RESULT_CAP = 3_500           # chars returned to the model per tool call
CONTEXT_SOFT_CAP = 55_000         # chars before old tool results are shrunk
DEFAULT_MAX_TURNS = 85
DEFAULT_MAX_TOTAL_TOKENS = 1_800_000


def env_int(name, default):
    try:
        return int(os.environ.get(name, "") or default)
    except ValueError:
        return default


def truncate(text, cap=TOOL_RESULT_CAP):
    if text is None:
        return ""
    if not isinstance(text, str):
        text = json.dumps(text, default=str)
    if len(text) <= cap:
        return text
    head, tail = cap * 2 // 3, cap // 3
    return (text[:head] + f"\n...[truncated {len(text) - cap} chars]...\n"
            + text[-tail:])


class Cancelled(Exception):
    pass


# --------------------------------------------------------------------------
# Evaluator bridge (protocol v1)
# --------------------------------------------------------------------------
class Bridge:
    def __init__(self, ws):
        self.ws = ws
        self.pending = {}
        self.counter = 0
        self.cancelled = asyncio.Event()
        self.send_lock = asyncio.Lock()
        self.reader = asyncio.create_task(self._read_loop())

    async def _read_loop(self):
        try:
            async for raw in self.ws:
                try:
                    msg = json.loads(raw)
                except Exception:
                    continue
                kind = msg.get("type")
                if kind == "cancel":
                    self.cancelled.set()
                    for fut in list(self.pending.values()):
                        if not fut.done():
                            fut.set_exception(Cancelled("cancelled by evaluator"))
                elif kind == "result":
                    fut = self.pending.pop(str(msg.get("id")), None)
                    if fut and not fut.done():
                        fut.set_result(msg)
        except Exception:
            self.cancelled.set()
            for fut in list(self.pending.values()):
                if not fut.done():
                    fut.set_exception(Cancelled("connection closed"))

    async def _send(self, obj):
        data = json.dumps(obj)
        if len(data.encode()) > MAX_FRAME - 1024:
            raise ValueError("frame exceeds 16 MiB limit")
        async with self.send_lock:
            await self.ws.send(data)

    async def request(self, payload, wait_sec):
        if self.cancelled.is_set():
            raise Cancelled("cancelled")
        self.counter += 1
        rid = str(self.counter)
        fut = asyncio.get_running_loop().create_future()
        self.pending[rid] = fut
        try:
            await self._send({**payload, "id": rid})
            return await asyncio.wait_for(fut, timeout=wait_sec)
        finally:
            self.pending.pop(rid, None)

    async def exec(self, command, timeout_sec=300):
        timeout_sec = max(1, min(int(timeout_sec), 600))
        return await self.request(
            {"type": "exec", "command": command, "timeout_sec": timeout_sec},
            wait_sec=timeout_sec + 60)

    async def read_file(self, path):
        return await self.request({"type": "read_file", "path": path}, 180)

    async def write_file(self, path, content_bytes, append=False):
        # Chunk to stay well under the 10 MB write cap / 16 MiB frame cap.
        chunk = 4 * 2**20
        result = {"ok": True, "size": 0}
        first = True
        for i in range(0, max(len(content_bytes), 1), chunk):
            part = content_bytes[i:i + chunk]
            result = await self.request(
                {"type": "write_file", "path": path,
                 "content_b64": base64.b64encode(part).decode(),
                 "append": append or not first}, 300)
            first = False
            if not result.get("ok"):
                return result
        return result

    async def http(self, method, url, headers=None, body=b"", timeout_sec=300):
        payload = {"type": "http", "method": method, "url": url,
                   "headers": headers or {}, "timeout_sec": int(timeout_sec)}
        if body:
            payload["body_b64"] = base64.b64encode(body).decode()
        return await self.request(payload, wait_sec=int(timeout_sec) + 60)

    async def log(self, text):
        try:
            await self._send({"type": "log", "text": str(text)[:4000]})
        except Exception:
            pass

    async def usage(self, model, usage):
        if not usage:
            return
        try:
            await self._send({
                "type": "usage", "model": model,
                "input_tokens": int(usage.get("prompt_tokens") or 0),
                "output_tokens": int(usage.get("completion_tokens") or 0),
                "cache_read_tokens": int(
                    (usage.get("prompt_tokens_details") or {})
                    .get("cached_tokens") or 0)})
        except Exception:
            pass

    async def done(self, summary):
        await self._send({"type": "done",
                          "final_message": truncate(summary, 900_000)})

    async def error(self, message):
        await self._send({"type": "error", "message": str(message)[:4000]})

    def close(self):
        self.reader.cancel()


# --------------------------------------------------------------------------
# MCP client (streamable HTTP, via bridge http requests into task container)
# --------------------------------------------------------------------------
class McpServer:
    def __init__(self, bridge, name, url):
        self.bridge, self.name, self.url = bridge, name, url
        self.session_id = None
        self.protocol_version = None
        self.tools = []
        self.rpc_id = 0

    async def _rpc(self, method, params=None, notify=False):
        self.rpc_id += 1
        body = {"jsonrpc": "2.0", "method": method}
        if not notify:
            body["id"] = self.rpc_id
        if params is not None:
            body["params"] = params
        headers = {"Content-Type": "application/json",
                   "Accept": "application/json, text/event-stream"}
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        if self.protocol_version:
            headers["MCP-Protocol-Version"] = self.protocol_version
        res = await self.bridge.http("POST", self.url, headers,
                                     json.dumps(body).encode())
        resp_headers = {k.lower(): v for k, v in (res.get("headers") or {}).items()}
        if resp_headers.get("mcp-session-id"):
            self.session_id = resp_headers["mcp-session-id"]
        raw = base64.b64decode(res.get("body_b64") or "").decode("utf-8", "replace")
        if notify:
            return None
        # Reply is either plain JSON or an SSE stream of data: lines.
        candidates = [raw] + [ln[5:].strip() for ln in raw.splitlines()
                              if ln.startswith("data:")]
        for cand in candidates:
            try:
                parsed = json.loads(cand)
            except Exception:
                continue
            if isinstance(parsed, dict) and ("result" in parsed or "error" in parsed):
                return parsed
        return {"error": {"message": f"unparseable MCP reply: {raw[:500]}"}}

    async def discover(self):
        init = await self._rpc("initialize", {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "klipaura-harness", "version": "1.0"}})
        result = (init or {}).get("result") or {}
        self.protocol_version = result.get("protocolVersion") or self.protocol_version
        await self._rpc("notifications/initialized", notify=True)
        cursor = None
        for _ in range(20):  # paginate tools/list, bounded
            params = {"cursor": cursor} if cursor else {}
            page = await self._rpc("tools/list", params)
            result = (page or {}).get("result") or {}
            self.tools.extend(result.get("tools") or [])
            cursor = result.get("nextCursor")
            if not cursor:
                break
        return self.tools

    async def call(self, tool, arguments):
        reply = await self._rpc("tools/call",
                                {"name": tool, "arguments": arguments or {}})
        return reply


# --------------------------------------------------------------------------
# Model client (OpenAI-compatible, streaming, retry with backoff)
# --------------------------------------------------------------------------
class ModelClient:
    def __init__(self):
        self.base = (os.environ.get("MODEL_BASE_URL")
                     or os.environ.get("OPENAI_BASE_URL") or "").rstrip("/")
        self.key = (os.environ.get("MODEL_API_KEY")
                    or os.environ.get("OPENAI_API_KEY") or "")
        self.model = (os.environ.get("MODEL_NAME")
                      or os.environ.get("MODEL_API", "").split("/")[-1]
                      or "claude-opus-5-5")
        self.max_tokens = env_int("HARNESS_MAX_TOKENS", 32000)
        self.reasoning_effort = os.environ.get("HARNESS_REASONING_EFFORT") or None
        # In evaluation, model traffic must use the egress proxy from env
        # (HTTPS_PROXY etc.), so trust_env stays on; local tests may opt out.
        trust_env = os.environ.get("HARNESS_TRUST_ENV", "1") != "0"
        self.http = httpx.AsyncClient(
            timeout=httpx.Timeout(1800.0, connect=60.0), trust_env=trust_env)
        # OpenCode Go requires x-opencode-session (else HTTP 400
        # MissingSessionID); one uuid per task session (this client).
        self.session_id = str(uuid.uuid4())
        host = (urlparse(self.base).hostname or "").lower()
        self.send_session_header = (
            "opencode.ai" in host
            or os.environ.get("HARNESS_SESSION_HEADER") == "1")
        self.extra_headers = {}
        raw = os.environ.get("HARNESS_EXTRA_HEADERS_JSON") or ""
        if raw:
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    self.extra_headers = {
                        str(k): str(v) for k, v in parsed.items()}
            except Exception:
                self.extra_headers = {}

    def _headers(self):
        headers = {"Authorization": f"Bearer {self.key}",
                   "Content-Type": "application/json"}
        if self.send_session_header:
            headers["x-opencode-session"] = self.session_id
        headers.update(self.extra_headers)
        return headers

    def _marked(self, messages):
        """Claude prompt-cache breakpoints on system + newest message."""
        if "claude" not in self.model.lower():
            return messages
        out = [dict(m) for m in messages]
        idx = {0, len(out) - 1}
        for i in idx:
            content = out[i].get("content")
            if isinstance(content, str) and content:
                out[i]["content"] = [{"type": "text", "text": content,
                                      "cache_control": {"type": "ephemeral"}}]
        return out

    async def chat(self, messages, tools):
        if not self.base:
            raise RuntimeError("MODEL_BASE_URL is not set")
        last_err = None
        max_tokens = self.max_tokens
        for attempt in range(6):
            payload = {"model": self.model, "messages": self._marked(messages),
                       "tools": tools, "tool_choice": "auto",
                       "max_tokens": max_tokens, "stream": True,
                       "stream_options": {"include_usage": True}}
            if self.reasoning_effort:
                payload["reasoning_effort"] = self.reasoning_effort
            try:
                return await self._stream_once(payload)
            except httpx.HTTPStatusError as exc:
                status = exc.response.status_code
                body = ""
                try:
                    body = exc.response.text[:500]
                except Exception:
                    pass
                last_err = RuntimeError(f"model HTTP {status}: {body}")
                if status == 400 and max_tokens > 4096:
                    max_tokens //= 2  # likely output-token limit; shrink, retry
                    continue
                if status not in (408, 409, 429) and status < 500:
                    raise last_err
            except (httpx.TransportError, httpx.TimeoutException) as exc:
                last_err = exc
            await asyncio.sleep(min(120, 5 * (3 ** attempt)))
        raise RuntimeError(f"model call failed after retries: {last_err}")

    async def _stream_once(self, payload):
        headers = self._headers()
        content_parts, tool_calls, usage, finish = [], {}, None, None
        async with self.http.stream("POST", f"{self.base}/chat/completions",
                                    json=payload, headers=headers) as resp:
            if resp.status_code >= 400:
                await resp.aread()
                raise httpx.HTTPStatusError(
                    f"HTTP {resp.status_code}", request=resp.request, response=resp)
            ctype = resp.headers.get("content-type", "")
            if "text/event-stream" not in ctype:
                data = json.loads(await resp.aread() or b"{}")
                msg = ((data.get("choices") or [{}])[0].get("message") or {})
                return {"content": msg.get("content") or "",
                        "tool_calls": msg.get("tool_calls") or [],
                        "usage": data.get("usage")}
            async for line in resp.aiter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    chunk = json.loads(data)
                except Exception:
                    continue
                if chunk.get("usage"):
                    usage = chunk["usage"]
                for choice in chunk.get("choices") or []:
                    finish = choice.get("finish_reason") or finish
                    delta = choice.get("delta") or {}
                    if delta.get("content"):
                        content_parts.append(delta["content"])
                    for tc in delta.get("tool_calls") or []:
                        slot = tool_calls.setdefault(tc.get("index", 0), {
                            "id": "", "type": "function",
                            "function": {"name": "", "arguments": ""}})
                        if tc.get("id"):
                            slot["id"] = tc["id"]
                        fn = tc.get("function") or {}
                        if fn.get("name"):
                            slot["function"]["name"] += fn["name"]
                        if fn.get("arguments"):
                            slot["function"]["arguments"] += fn["arguments"]
        calls = [tool_calls[k] for k in sorted(tool_calls)]
        for i, call in enumerate(calls):
            if not call["id"]:
                call["id"] = f"call_{i}"
        return {"content": "".join(content_parts), "tool_calls": calls,
                "usage": usage, "finish_reason": finish}


# --------------------------------------------------------------------------
# Agent
# --------------------------------------------------------------------------
TOOLS = [
    {"type": "function", "function": {
        "name": "exec",
        "description": "Run a bash command in the task container (fresh subshell each call; files persist, cd/env do not). Use python3 scripts for calculations.",
        "parameters": {"type": "object", "properties": {
            "command": {"type": "string"},
            "timeout_sec": {"type": "integer", "description": "Default 300, max 600"}},
            "required": ["command"]}}},
    {"type": "function", "function": {
        "name": "read_file",
        "description": "Read a file from the task container (text returned, truncated if large).",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"}}, "required": ["path"]}}},
    {"type": "function", "function": {
        "name": "write_file",
        "description": "Write text content to a file in the task container, creating parent directories.",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"}, "content": {"type": "string"},
            "append": {"type": "boolean"}}, "required": ["path", "content"]}}},
    {"type": "function", "function": {
        "name": "mcp_call",
        "description": "Call a tool on one of the task's MCP servers (documents, spreadsheets, email, CAD). Only available when MCP servers were listed in the task briefing.",
        "parameters": {"type": "object", "properties": {
            "server": {"type": "string"}, "tool": {"type": "string"},
            "arguments": {"type": "object"}},
            "required": ["server", "tool"]}}},
    {"type": "function", "function": {
        "name": "constraint_ledger",
        "description": "Hard-constraint ledger (GRADED — the constraint register in your deliverables must match it). action=register early with constraints=[{id, description (state the numeric limit, e.g. 'load >= 10 kN'), type, source, limit}]; action=update with id, status (pass/fail/blocked/infeasible), value (computed numeric result with unit), limit (numeric limit with unit), verdict (pass/fail) and evidence. Placeholder/TBD/TODO/unknown entries are REJECTED — compute the number now, then register/update. action=declare_none only if truly no hard constraints; action=list to view. Finish is refused while any hard constraint is unknown/fail/blocked.",
        "parameters": {"type": "object", "properties": {
            "action": {"type": "string",
                       "enum": ["register", "update", "declare_none", "list"]},
            "constraints": {"type": "array", "items": {"type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "description": {"type": "string"},
                    "type": {"type": "string"},
                    "source": {"type": "string"},
                    "status": {"type": "string"},
                    "value": {"type": "string"},
                    "limit": {"type": "string"},
                    "verdict": {"type": "string"}},
                "required": ["id", "description"]}},
            "id": {"type": "string"},
            "status": {"type": "string",
                       "enum": ["pass", "fail", "unknown", "blocked",
                                "infeasible"]},
            "evidence": {"type": "string"},
            "value": {"type": "string"},
            "limit": {"type": "string"},
            "verdict": {"type": "string"}},
            "required": ["action"]}}},
    {"type": "function", "function": {
        "name": "finish",
        "description": "Finish the task. Only after deliverables are written AND verified. Summary must list every deliverable file path and what it contains. The harness deterministically checks that every claimed deliverable file exists in the container and is non-empty before accepting.",
        "parameters": {"type": "object", "properties": {
            "summary": {"type": "string"},
            "deliverables": {"type": "array", "items": {"type": "string"},
                             "description": "Exact container paths of every deliverable file. Empty list only if the deliverable lives entirely in an MCP application (e.g. sent email) with no files."}},
            "required": ["summary", "deliverables"]}}},
]

SYSTEM_PROMPT = """You are an autonomous engineering agent completing a real-world \
physical-engineering task (structural, civil, electrical or mechanical) inside an \
isolated container with no internet access. Your deliverable files and final summary \
are graded by automated checks and/or an expert rubric judge.

Working method — follow it strictly:
1. RECON: explore the working directory and read every relevant project file before \
deciding anything. Inventory any MCP application tools listed in the briefing.
2. PLAN: state explicitly (a) the exact deliverable files you will produce and their \
paths/formats, (b) every hard constraint in the instruction (safety, feasibility, \
codes, limits, required values), (c) the calculation/design approach. Register every \
hard constraint immediately with the constraint_ledger tool (action=register; or \
action=declare_none only if there truly are none). Breaking any hard constraint caps \
the score, so the ledger governs everything; unknown is NOT a pass. EVERY constraint \
must be computed with numbers: register the numeric limit, then update with computed \
value + limit + verdict (pass/fail). Placeholder/TBD/TODO/unknown ledger entries are \
rejected by the tool, and the constraint register in your deliverables is GRADED — a \
register full of placeholders scores zero for those constraints. Compute now, never defer. \
If the briefing lists a BINDING CHECKLIST (constraint/register IDs such as R06, \
R-STR-1, H2_wind, C12, and named tables), it is graded literally: EVERY listed ID \
must appear in your constraint register file with numeric value + limit + verdict, \
and every named CSV/table must contain real data rows, not headers only — missing \
IDs or empty tables forfeit those points and finish is refused while they are missing.
3. EXECUTE: do the engineering with tools. Write Python scripts for all calculations \
(never mental arithmetic for graded numbers), keep units explicit and consistent, \
show working, assumptions, references to codes/standards, and safety factors in the \
deliverable. Prefer deliverable formats graders can read: .md/.txt/.csv/.json/.py, \
.docx/.xlsx/.pptx, .pdf. Put deliverables exactly where the instruction asks; if it \
does not say, put them in the working directory root with clear names.
4. VERIFY (independent pass, mandatory before finishing): re-read your deliverable \
files from disk, re-run or independently check key calculations, audit every ledger \
constraint against the actual files, update each ledger status with computed value + \
limit + verdict, and fix anything that fails. Scan deliverables for placeholder text \
(TBD/TODO/placeholder/XXX/lorem/SKELETON) — finish is refused while any remains. Check file existence, \
completeness, formatting, and that numbers in text match numbers in tables/scripts. \
Once every hard constraint passes and deliverables are verified, finish immediately — \
do not spend remaining budget on polish.
5. FINISH with the finish tool: summary listing each deliverable path, its contents, \
key results, and how constraints were verified, plus deliverables = exact paths of \
every deliverable file (the harness checks each exists and is non-empty).

NAMED DELIVERABLES, SYSTEM ACTIONS, SELF-RUN (v12): every deliverable filename named exactly in the instruction must exist non-empty with real (non-skeleton) content at that exact path (or inside the named package zip) — finish is refused while any named file is missing/empty/skeleton, even if other files are claimed. If the instruction names a system of record (work package, journal, document store, database, spreadsheet app, email, CAD, ticket/portal), a file deliverable alone is NOT sufficient: execute each required system action via mcp_call (close/update/create the row, add journal entries, upload to the document store), register it in the ledger as type="system" (id SYS1, SYS2, ... from the briefing), and update it to pass with evidence (tool used + resulting id/status). Finish is refused until every briefing SYSTEM-OF-RECORD action is confirmed. If a deliverable includes a .py solution/script, you must exec it successfully yourself before finishing (python3 <file> exit 0, after its last edit) and fix any crash — an unrun script that crashes for the grader scores zero. Finish is also refused if total real (non-skeleton) deliverable content is 0 bytes: an empty submission is not gradable. Refusals are bounded (v13): fix every refusal item in one pass — do not loop re-calling finish unchanged.

EDITED-GUIDE / SPEC-SECTION TASKS: when asked to edit, revise or produce a guide, \
specification or section based on a source document, reproduce the FULL section at \
full length with your edits applied in place — never a summary, outline, excerpt or \
abbreviated rewrite. Graders check length ratio against the source; a short summary \
of a long section scores near zero however correct it is. Keep every unchanged \
clause verbatim, apply changes where they belong, and match the source structure.

HARD RULE — WRITE EARLY, PRODUCE DELIVERABLES: the harness pre-creates structured skeleton placeholders for deliverable files named in the instruction (never overwriting existing files). Skeletons are NOT production: you must fill/replace every one with real content. Only writes to deliverable locations count — output/ paths, workdir-root deliverable files, or exact paths named in the instruction, with deliverable extensions. Helper/read/search scripts and anything under /tmp NEVER count. Write incrementally after every calculation. Cap recon to essentials: batch reads, head/tail/grep. Enforcement: no deliverable write by turn 8 triggers a directive; from turn 14 exploration is blocked until a deliverable write; PRODUCTION DEADLINE at 25% of the time budget or turn 25 (whichever first): if real (non-skeleton) deliverable content totals <=2KB, exec/read_file/mcp_call are blocked except production exec generating deliverables — STOP research and write complete draft deliverables from knowledge, refine after; at 50% or turn 50 the block returns until real content exceeds 10KB. Register the constraint ledger by turn 6 (exploration blocked from turn 10 until you do). If the instruction names a package zip, the harness deterministically rebuilds it from deliverable files on disk before finish/cancel flush — keep the named contents as real files in output/.

Rules: never invent input data — if data is missing, state the assumption and choose \
the conservative, code-compliant option. If a tool fails, diagnose and retry a \
different way; do not give up while time remains. The harness circuit-breaker blocks \
an identical call after the same failure twice — when it trips, change approach \
(different command/arguments, or fix the underlying file first), never resend the \
identical call. Be economical: batch exploration, avoid re-reading large files, keep \
command output small (head/tail/grep)."""


class Agent:
    def __init__(self, bridge, task):
        self.bridge = bridge
        self.task = task
        self.model = ModelClient()
        self.workdir = task.get("workdir") or "/app"
        limits = task.get("limits") or {}
        total = limits.get("agent_timeout_sec") or env_int("HARNESS_DEFAULT_SECONDS", 21600)
        cap = env_int("HARNESS_MAX_SECONDS", 0)
        if cap:
            total = min(total, cap)
        self.started = time.monotonic()
        self.deadline = self.started + max(30, total - 20)  # finish buffer
        verify_frac = float(os.environ.get("HARNESS_VERIFY_FRACTION", "0.22"))
        self.verify_start = self.deadline - max(60, total * verify_frac)
        self.max_turns = env_int("HARNESS_MAX_TURNS", DEFAULT_MAX_TURNS)
        # Ablation switch (27 Dec runs): off disables the mandatory verify
        # phase + ledger pre-finish refusals; deliverable checker stays on.
        # Default ON; submission.yaml must never set this off.
        self.verify_gate = os.environ.get(
            "HARNESS_VERIFY_GATE", "on").strip().lower() not in (
                "off", "0", "false", "no")
        # Budget ceilings (0 disables). Defaults are far above what a 6h
        # task should need, so they only stop runaway loops, not real work.
        self.max_total_tokens = env_int("HARNESS_MAX_TOTAL_TOKENS",
                                        DEFAULT_MAX_TOTAL_TOKENS)
        self.max_tool_calls = env_int("HARNESS_MAX_TOOL_CALLS", 400)
        self.max_ledger_refusals = env_int("HARNESS_MAX_LEDGER_REFUSALS", 3)
        self.mcp = {}
        self.files_written = []
        self.phase = "execute"
        self.finish_refusals = 0
        self.checker_refusals = 0
        self.last_content = ""
        # Constraint ledger: id -> {description,type,source,status,evidence}
        self.ledger = {}
        self.no_constraints_declared = False
        self.ledger_refusals = 0
        self.placeholder_refusals = 0
        self.max_placeholder_refusals = env_int(
            "HARNESS_MAX_PLACEHOLDER_REFUSALS", 3)
        self.no_constraint_nudges = 0
        # Circuit breaker: full failure hash -> count; args key -> tripped
        self.failure_counts = {}
        self.tripped_calls = set()
        self.circuit_trips = 0
        # Budget accounting
        self.total_tokens = 0
        self.tool_calls = 0
        self.budget_warned = False
        self.budget_grace_turns = 0
        self.early_exit_prompted = False
        # Early-write enforcement (v4): lv-cable-sizing looped 78min/115
        # requests with zero files written. Directive at turn 8, tool
        # block at turn 14, until first successful write_file.
        self.write_calls = 0
        self.current_turn = 0
        self.early_write_directive_sent = False
        # Deliverables are often produced by exec (python -> xlsx/dxf/zip)
        # or MCP CAD tools, not write_file. Counting only write_file would
        # block exec at turn 14 even after real files landed on disk, so
        # the early-write gate also checks the filesystem for files newer
        # than task start before directing/blocking.
        self.started_epoch = time.time()
        self.disk_write_seen = False
        self._disk_check_turn = -1
        # v5: deliverable-location counting + deterministic skeleton +
        # production gate. v4.1 was satisfied by /tmp helper scripts
        # while zero deliverables were produced (27m, score 0.000).
        self.instruction = task.get("instruction") or ""
        self.total_seconds = total
        self.named_paths, self.excluded_basenames = \
            self.parse_deliverable_paths(self.instruction)
        self.skeleton = {}          # path -> baseline sha256
        self.skeleton_paths = []
        self.deliverable_written = set()
        self.production_active = False
        self.production_directive_sent = False
        self._production_check_turn = -10
        # v8 hard production enforcement: scored tasks wrote real files;
        # zero tasks researched until budget flush shipped skeleton zips.
        # Stage 1 at 25% elapsed OR turn 25 needs >2KB real content;
        # stage 2 at 50% OR turn 50 needs >10KB. Verify phase exempt.
        self.production_stage = 0
        self.production_directives_sent = set()
        self.real_content_bytes = 0
        self._written_bytes = {}   # rel path -> bytes via write_file
        self.prod1_bytes = env_int("HARNESS_PROD1_BYTES", 2048)
        self.prod2_bytes = env_int("HARNESS_PROD2_BYTES", 10240)
        # v6: deterministic packaging + ledger enforcement. v5 shipped a
        # 75-byte empty skeleton zip, score 0.0, no ledger registered,
        # 6.26M input tokens.
        self.ledger_directive_sent = False
        self.package_detail = ""
        self._packaged_sig = None
        # v11 binding checklist: grader diagnosis showed zeros from
        # register forfeit — hard binding IDs (R06/R12...) missing from
        # the register, families not counted, plan/chemistry/schedule
        # table rows 0. Parse IDs + named tables from the instruction
        # deterministically, inject into the plan briefing, and refuse
        # finish while IDs are missing or CSVs are header-only.
        self.checklist_ids, self.checklist_tables = \
            self.parse_checklist(self.instruction)
        self.checklist_refusals = 0
        self.max_checklist_refusals = env_int(
            "HARNESS_MAX_CHECKLIST_REFUSALS", 3)
        # v12 gates (grader zeros 25 Dec): wind empty submission
        # ERR_NO_SUBMISSION; data-hall-mep solution.py crashed unrun;
        # pre-application named ALN-108 files absent + MCP system
        # actions (work package close, journal, doc store) never done;
        # heat not gradable valid=0. Deterministic finish gates:
        # named files real, system actions confirmed, .py self-run,
        # real deliverable bytes > 0. Bounded + deadline escape,
        # skipped under HARNESS_VERIFY_GATE=off ablation.
        self.system_actions = self.parse_system_actions(self.instruction)
        self.v12_refusals = 0
        self.max_v12_refusals = env_int("HARNESS_MAX_V12_REFUSALS", 3)
        # v13 refusal-loop fix: v12 retest division/foundation/eor ran
        # the full 7200s (vs 500-1100s before) — per-gate bounds stack
        # (verify+ledger+placeholder+checklist+v12+checker), and each
        # refusal burns turns/tokens re-fixing. One global budget across
        # ALL finish gates; past 70% of agent_timeout_sec no new
        # refusals except empty-submission; named-file gate accepts
        # after 2 refusals for the same file; system-action gate only
        # blocks when a discovered MCP tool/server matches the clause
        # (else warn-only — impossible loops when no such tool exists).
        # Pre-application 0->0.949 system gate kept where tools match.
        self.total_refusals = 0
        self.max_total_refusals = env_int(
            "HARNESS_MAX_TOTAL_REFUSALS", 6)
        try:
            self.refusal_escape_frac = float(os.environ.get(
                "HARNESS_REFUSAL_ESCAPE_FRAC", "0.70"))
        except ValueError:
            self.refusal_escape_frac = 0.70
        self.named_refusals = {}    # named path -> refusals issued
        self.max_named_refusals = env_int(
            "HARNESS_MAX_NAMED_REFUSALS", 2)
        self.v12_warnings = []      # warn-only v12 items, last scan
        self._last_named_missing = []
        self.mcp_actions = []       # (tool, args_json) successful calls
        self._tool_seq = 0
        self.py_last_write = {}     # basename -> seq
        self.py_last_run = {}       # basename -> seq (exec exit 0)

    def remaining(self):
        return self.deadline - time.monotonic()

    def elapsed_frac(self):
        if not self.total_seconds:
            return 0.0
        return (time.monotonic() - self.started) / self.total_seconds

    def refusal_allowed(self, empty=False):
        """v13 global finish-refusal budget. Every gate (verify,
        ledger, placeholder, checklist, v12, checker) draws from it;
        exhausted -> accept finish best-effort. Past the escape
        fraction of agent_timeout_sec only an empty submission may
        still be refused. Near-deadline escape as before."""
        if self.total_refusals >= self.max_total_refusals:
            return False
        if self.remaining() <= 120:
            return False
        if not empty and self.elapsed_frac() > self.refusal_escape_frac:
            return False
        return True

    def note_refusal(self):
        self.total_refusals += 1

    async def recon(self):
        notes = []
        try:
            res = await self.bridge.exec(
                f"cd {self.workdir} 2>/dev/null; pwd; ls -la; echo ---; "
                "find . -maxdepth 3 -type f | head -80", 60)
            notes.append("Working directory listing:\n"
                         + truncate(res.get("output") or "", 2_500))
        except Cancelled:
            raise
        except Exception as exc:
            notes.append(f"(recon listing failed: {exc})")
        for spec in self.task.get("mcp_servers") or []:
            server = McpServer(self.bridge, spec.get("name", "?"), spec.get("url", ""))
            self.mcp[server.name] = server
            try:
                tools = await server.discover()
                # Compact catalog (v9): arg names/types/required/enum only,
                # not full JSON schemas — schemas were up to 20k chars of
                # recon resent every turn.
                catalog = []
                for t in tools:
                    schema = t.get("inputSchema") or {}
                    props = schema.get("properties") or {}
                    args = {}
                    for pname, pspec in props.items():
                        pspec = pspec if isinstance(pspec, dict) else {}
                        entry = pspec.get("type") or "any"
                        if pspec.get("enum"):
                            entry += f" enum={pspec['enum'][:8]}"
                        args[pname] = entry
                    catalog.append({
                        "name": t.get("name"),
                        "description": truncate(t.get("description") or "", 160),
                        "args": args,
                        "required": schema.get("required") or []})
                notes.append(f"MCP server '{server.name}' tools "
                             f"({len(tools)}):\n" + truncate(json.dumps(catalog), 6_000))
            except Cancelled:
                raise
            except Exception as exc:
                notes.append(f"MCP server '{server.name}' discovery failed: {exc}")
        return "\n\n".join(notes)

    # -- constraint ledger -------------------------------------------------
    _LEDGER_STATUSES = ("pass", "fail", "unknown", "blocked", "infeasible")
    _BLOCKING = ("unknown", "fail", "blocked")

    def blocking_constraints(self):
        return [(cid, c) for cid, c in self.ledger.items()
                if c.get("type", "hard") == "hard"
                and c.get("status", "unknown") in self._BLOCKING]

    def ledger_all_pass(self):
        return bool(self.ledger) and not self.blocking_constraints()

    def ledger_summary(self):
        if not self.ledger:
            state = ("declared no hard constraints"
                     if self.no_constraints_declared
                     else "no constraints registered")
            return f"Constraint ledger: {state}."
        lines = []
        for cid, c in self.ledger.items():
            ev = f" — evidence: {c['evidence']}" if c.get("evidence") else ""
            if c.get("value") or c.get("limit"):
                ev = (f" — value {c.get('value', '?')} vs limit "
                      f"{c.get('limit', '?')} verdict "
                      f"{c.get('verdict', c.get('status', '?'))}" + ev)
            lines.append(f"- {cid} [{c.get('type', 'hard')}/"
                         f"{c.get('status', 'unknown')}] "
                         f"{c.get('description', '')}{ev}")
        hard = [c for c in self.ledger.values()
                if c.get("type", "hard") == "hard"]
        passed = sum(1 for c in hard if c.get("status") == "pass")
        return (f"Constraint ledger: {passed}/{len(hard)} hard constraints "
                f"pass.\n" + "\n".join(lines))


    _PLACEHOLDER_RE = re.compile(
        r"\b(TBD|TODO|XXX+|placeholder|lorem(\s+ipsum)?|skeleton|"
        r"to\s+be\s+(determined|confirmed|calculated)|unknown|n/a|"
        r"pending)\b", re.IGNORECASE)
    _NUMBER_RE = re.compile(r"-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?")

    @classmethod
    def _placeholder_hit(cls, *texts):
        for t in texts:
            m = cls._PLACEHOLDER_RE.search(str(t or ""))
            if m:
                return m.group(0)
        return None

    @classmethod
    def _numeric(cls, text):
        return bool(cls._NUMBER_RE.search(str(text or "")))

    def _validate_verdict(self, cid, status, value, limit, verdict,
                          evidence):
        """v10: a ledger verdict needs numeric value + limit + verdict.
        Placeholder entries (cooling 25/29, seismic/division 0/10 in the
        graded register) score zero — reject them at the tool and make
        the model compute now. Returns error string or None."""
        hit = self._placeholder_hit(value, limit, verdict, evidence)
        if hit:
            return (f"ERROR: ledger entry for {cid} rejected — placeholder "
                    f"text '{hit}' is not a verdict. Compute the constraint "
                    "NOW (run the calculation with exec), then update with "
                    "numeric value + limit + verdict (pass/fail), e.g. "
                    "value='12.4 kN', limit='>= 10 kN', verdict='pass'. "
                    "The constraint register is graded; placeholders "
                    "score zero.")
        verdict = (verdict or status).strip().lower()
        if verdict not in ("pass", "fail", "infeasible"):
            return (f"ERROR: ledger entry for {cid} rejected — verdict "
                    f"'{verdict}' is not pass/fail. Compute the constraint "
                    "NOW and give numeric value + limit + verdict.")
        # Numeric value+limit: explicit fields, or evidence carrying at
        # least two numbers (value vs limit).
        ev_numbers = self._NUMBER_RE.findall(evidence or "")
        if not (self._numeric(value) and self._numeric(limit)) \
                and len(ev_numbers) < 2:
            return (f"ERROR: ledger entry for {cid} rejected — verdict "
                    f"'{status}' requires numeric value + limit (got "
                    f"value={value!r}, limit={limit!r}, evidence="
                    f"{evidence!r}). Compute the constraint NOW, then "
                    "update with value='<computed number+unit>', "
                    "limit='<limit number+unit>', verdict='pass'/'fail'.")
        return None

    def ledger_tool(self, args):
        action = (args.get("action") or "").strip().lower()
        if action == "list":
            return self.ledger_summary()
        if action == "declare_none":
            if self.ledger:
                return ("ERROR: constraints are already registered; "
                        "declare_none is not applicable. " + self.ledger_summary())
            self.no_constraints_declared = True
            return ("Recorded: no hard constraints declared for this task. "
                    "If that is wrong, register constraints now — an "
                    "unregistered broken constraint still caps the score.")
        if action == "register":
            items = args.get("constraints") or []
            if not items:
                return ("ERROR: register needs constraints=[{id, description, "
                        "type, source}, ...].")
            added = []
            for item in items:
                if not isinstance(item, dict):
                    continue
                cid = str(item.get("id") or "").strip()
                desc = str(item.get("description") or "").strip()
                if not cid or not desc:
                    return "ERROR: every constraint needs a non-empty id and description."
                status = str(item.get("status") or "").strip().lower()
                value = str(item.get("value") or "").strip()
                limit = str(item.get("limit") or "").strip()
                verdict = str(item.get("verdict") or "").strip()
                is_system = str(item.get("type") or "").strip().lower() \
                    == "system"
                hit = self._placeholder_hit(
                    value, limit, verdict) if is_system else \
                    self._placeholder_hit(desc, value, limit, verdict)
                if (hit or status == "unknown") and not (
                        is_system and status != "unknown"):
                    return (f"ERROR: constraint {cid} rejected — "
                            f"placeholder/unknown entry "
                            f"('{hit or status}') is not registrable. "
                            "State the constraint with its numeric limit "
                            "(e.g. description='design load >= 10 kN', "
                            "limit='>= 10 kN'); if you claim a verdict, "
                            "compute it NOW and include numeric value + "
                            "limit + verdict (pass/fail). The constraint "
                            "register is graded; placeholders score zero.")
                if status and status not in self._LEDGER_STATUSES:
                    return (f"ERROR: status for {cid} must be one of "
                            f"{self._LEDGER_STATUSES} (omit status at "
                            "register time if not yet computed).")
                if is_system and status == "pass" and not str(
                        item.get("evidence") or "").strip():
                    return (f"ERROR: system action {cid} pass requires "
                            "evidence: the mcp_call tool used and the "
                            "resulting id/status in the system of record.")
                if not is_system and (
                        status in ("pass", "fail", "infeasible") or verdict):
                    err = self._validate_verdict(
                        cid, status or verdict.lower(), value, limit,
                        verdict, str(item.get("evidence") or ""))
                    if err:
                        return err
                    status = status or verdict.strip().lower()
                existing = self.ledger.get(cid)
                self.ledger[cid] = {
                    "description": desc,
                    "type": str(item.get("type") or "hard").strip().lower(),
                    "source": str(item.get("source") or ""),
                    "value": value or (existing.get("value", "")
                                       if existing else ""),
                    "limit": limit or (existing.get("limit", "")
                                       if existing else ""),
                    "verdict": verdict or (existing.get("verdict", "")
                                           if existing else ""),
                    # Re-registering must not erase a verified status.
                    "status": existing["status"] if existing
                              else (status or "unknown"),
                    "evidence": (str(item.get("evidence") or "").strip()
                                 or (existing.get("evidence", "")
                                     if existing else "")),
                }
                added.append(cid)
            self.no_constraints_declared = False
            return (f"Registered {len(added)} constraint(s): {added}. "
                    f"All start unknown until verified with evidence.\n"
                    + self.ledger_summary())
        if action == "update":
            cid = str(args.get("id") or "").strip()
            status = str(args.get("status") or "").strip().lower()
            evidence = str(args.get("evidence") or "").strip()
            if cid not in self.ledger:
                return (f"ERROR: unknown constraint id '{cid}'; registered: "
                        f"{list(self.ledger)}. Register it first.")
            if status not in self._LEDGER_STATUSES:
                return (f"ERROR: status must be one of {self._LEDGER_STATUSES}.")
            if status == "unknown":
                return (f"ERROR: update for {cid} rejected — 'unknown' is "
                        "not a verdict. Compute the constraint NOW (exec "
                        "the calculation), then update with numeric "
                        "value + limit + verdict (pass/fail).")
            value = str(args.get("value") or "").strip()
            limit = str(args.get("limit") or "").strip()
            verdict = str(args.get("verdict") or "").strip()
            if self.ledger[cid].get("type") == "system":
                if status == "pass" and (not evidence or
                        self._placeholder_hit(evidence)):
                    return (f"ERROR: system action {cid} pass requires "
                            "real evidence: mcp_call tool used + "
                            "resulting id/status (no placeholder text).")
            elif status in ("pass", "fail", "infeasible"):
                if not evidence and not (value and limit):
                    return (f"ERROR: status '{status}' for {cid} requires "
                            "numeric value + limit + verdict and evidence "
                            "(computed value vs limit). Compute it NOW — "
                            "unknown is not a pass.")
                err = self._validate_verdict(cid, status, value, limit,
                                             verdict, evidence)
                if err:
                    return err
            elif self._placeholder_hit(value, limit, verdict, evidence):
                return (f"ERROR: update for {cid} rejected — placeholder "
                        "text is not a verdict. Compute the constraint "
                        "NOW and update with numeric value + limit + "
                        "verdict (pass/fail).")
            self.ledger[cid]["status"] = status
            if value:
                self.ledger[cid]["value"] = value
            if limit:
                self.ledger[cid]["limit"] = limit
            self.ledger[cid]["verdict"] = verdict or status
            if evidence:
                self.ledger[cid]["evidence"] = evidence
            out = f"Ledger updated: {cid} = {status}.\n" + self.ledger_summary()
            if self.phase == "verify" and self.ledger_all_pass():
                out += ("\nALL HARD CONSTRAINTS PASS — if deliverables are "
                        "written and verified, call finish NOW; do not spend "
                        "remaining budget on polish.")
            return out
        return ("ERROR: action must be register, update, declare_none or list.")

    # -- circuit breaker ----------------------------------------------------
    @staticmethod
    def _args_key(name, args):
        canonical = json.dumps(args, sort_keys=True, default=str)
        return hashlib.sha256(f"{name}\0{canonical}".encode()).hexdigest()

    @staticmethod
    def _is_failure(name, result):
        if not isinstance(result, str):
            return False
        if result.startswith(("tool error:", "read failed:", "unknown tool",
                              "unknown MCP server", "ERROR:")):
            return True
        if "write FAILED" in result or "[timed out]" in result:
            return True
        if name == "exec":
            m = re.match(r"exit_code=(-?\d+)", result)
            if m and m.group(1) != "0":
                return True
        if name == "mcp_call" and ('"error"' in result
                                   or '"isError": true' in result):
            return True
        return False

    def circuit_check(self, name, args):
        """Return a block message if this identical call already failed
        twice with the same error, else None. Different args never block."""
        if name in ("finish", "constraint_ledger"):
            return None
        if self._args_key(name, args) in self.tripped_calls:
            return ("CIRCUIT BREAKER: this identical call already failed "
                    "twice with the same error and is blocked. Do NOT resend "
                    "it. Pivot: change the command/arguments, inspect the "
                    "underlying file or state first, or fix the file with "
                    "write_file (a successful write resets the breaker) and "
                    "then retry.")
        return None

    def circuit_record(self, name, args, result):
        """Record outcome; append pivot instruction on the 2nd identical
        failure. Returns the (possibly annotated) result."""
        if name in ("finish", "constraint_ledger"):
            return result
        key = self._args_key(name, args)
        if not self._is_failure(name, result):
            self.tripped_calls.discard(key)
            if name == "write_file":
                # State changed: previously failing commands may now work.
                self.tripped_calls.clear()
                self.failure_counts.clear()
            return result
        tail = result[-500:]
        full = hashlib.sha256(
            f"{name}\0{json.dumps(args, sort_keys=True, default=str)}"
            f"\0{tail}".encode()).hexdigest()
        self.failure_counts[full] = self.failure_counts.get(full, 0) + 1
        if self.failure_counts[full] >= 2 and key not in self.tripped_calls:
            self.tripped_calls.add(key)
            self.circuit_trips += 1
            return (result + "\nCIRCUIT BREAKER TRIPPED: same call + same "
                    "error twice. Identical retries are now blocked. Pivot: "
                    "diagnose the root cause, change approach/arguments, or "
                    "fix the underlying file first.")
        return result

    async def run_tool(self, name, args):
        b = self.bridge
        self._tool_seq += 1
        if name == "constraint_ledger":
            return self.ledger_tool(args)
        if name == "exec":
            res = await b.exec(args.get("command", ""), args.get("timeout_sec", 300))
            out = res.get("output") or ""
            if res.get("timed_out"):
                out += "\n[timed out]"
            if res.get("truncated"):
                out += "\n[output truncated by evaluator]"
            if res.get("exit_code") == 0 and not res.get("timed_out"):
                # v12 self-run evidence: successful exec naming a .py
                for py in re.findall(r"[\w./-]+\.py\b",
                                     args.get("command", "")):
                    self.py_last_run[py.rsplit("/", 1)[-1]] = \
                        self._tool_seq
            return f"exit_code={res.get('exit_code')}\n{truncate(out)}"
        if name == "read_file":
            res = await b.read_file(args.get("path", ""))
            if not res.get("ok"):
                return f"read failed: {res.get('error', 'not ok')}"
            raw = base64.b64decode(res.get("content_b64") or "")
            return truncate(raw.decode("utf-8", "replace"))
        if name == "write_file":
            path = args.get("path", "")
            content = (args.get("content") or "").encode()
            res = await b.write_file(path, content, bool(args.get("append")))
            if res.get("ok") and path.lower().endswith(".py"):
                self.py_last_write[path.rsplit("/", 1)[-1]] = \
                    self._tool_seq
            if res.get("ok") and self.is_deliverable_path(path) and \
                    hashlib.sha256(content).hexdigest() != \
                    self.skeleton.get(self._rel_path(path)):
                # Only real deliverable production counts: /tmp files,
                # helper scripts and unchanged skeleton placeholders
                # never satisfy the early-write / production gates.
                self.write_calls += 1
                self.deliverable_written.add(self._rel_path(path))
                if path not in self.files_written:
                    self.files_written.append(path)
                # v8: track real bytes so crossing a production
                # threshold unblocks immediately, same turn.
                rel = self._rel_path(path)
                if bool(args.get("append")):
                    self._written_bytes[rel] = \
                        self._written_bytes.get(rel, 0) + len(content)
                else:
                    self._written_bytes[rel] = len(content)
                self.real_content_bytes = max(
                    self.real_content_bytes,
                    sum(self._written_bytes.values()))
                if self.production_active and \
                        self.real_content_bytes > self.production_threshold():
                    self.production_active = False
            return f"write {'ok' if res.get('ok') else 'FAILED'}: {path} ({res.get('size', len(content))} bytes)"
        if name == "mcp_call":
            server = self.mcp.get(args.get("server", ""))
            if server is None:
                return f"unknown MCP server '{args.get('server')}'; available: {list(self.mcp)}"
            reply = await server.call(args.get("tool", ""), args.get("arguments") or {})
            result = truncate(json.dumps(reply, default=str))
            if not self._is_failure("mcp_call", result):
                self.mcp_actions.append((
                    str(args.get("tool", "")),
                    json.dumps(args.get("arguments") or {},
                               default=str)[:2000]))
            return result
        return f"unknown tool '{name}'"

    # -- deterministic deliverable checker --------------------------------
    _PATH_RE = re.compile(
        r"(?<![\w/.-])((?:[\w.-]+/)*[\w.-]+\."
        r"(?:md|txt|csv|json|ya?ml|py|html|xml|docx|xlsx|pptx|pdf|ifc|dwg|dxf|"
        r"png|jpe?g|svg|zip|step|stp|iges|igs))(?![\w/-])", re.IGNORECASE)

    def claimed_deliverables(self, args):
        """Union of explicit deliverables, files we wrote, paths in summary."""
        claimed = []
        for path in args.get("deliverables") or []:
            if isinstance(path, str) and path.strip():
                claimed.append(path.strip().strip("`'\""))
        for path in self.files_written:
            if path not in claimed:
                claimed.append(path)
        for match in self._PATH_RE.findall(args.get("summary") or ""):
            if match in claimed or "://" in match:
                continue
            # Bare filename in summary that matches a claimed/written
            # path in a directory is the same file, not a root copy.
            if "/" not in match and any(
                    c.rsplit("/", 1)[-1] == match for c in claimed):
                continue
            claimed.append(match)
        return claimed[:60]

    async def check_deliverables(self, args):
        """Verify claimed files exist and are non-empty. Returns (ok, detail).

        Deterministic: one exec stat-ing every claimed path in the container.
        Never trusts the model's claim. Checker infrastructure failure
        (exec error) does not block finishing — it is reported in detail.
        """
        claimed = self.claimed_deliverables(args)
        if not claimed:
            return False, ("no deliverable files claimed or written. List exact "
                           "paths in finish.deliverables, or if the deliverable "
                           "lives entirely in an MCP application, call finish "
                           "again with an empty deliverables list to confirm.")
        checks = []
        for path in claimed:
            q = shlex.quote(path)
            checks.append(
                f"if [ -f {q} ]; then printf '%s\\t%s\\n' {q} \"$(wc -c < {q})\"; "
                f"else printf '%s\\tMISSING\\n' {q}; fi")
        try:
            res = await self.bridge.exec("\n".join(checks), 60)
        except Cancelled:
            raise
        except Exception as exc:
            return True, f"(deliverable checker could not run: {exc})"
        sizes = {}
        for line in (res.get("output") or "").splitlines():
            if "\t" in line:
                path, _, size = line.partition("\t")
                sizes[path.strip()] = size.strip()
        problems = []
        for path in claimed:
            size = sizes.get(path)
            if size is None or size == "MISSING":
                problems.append(f"{path} (does not exist)")
            elif size == "0":
                problems.append(f"{path} (empty, 0 bytes)")
        if problems:
            return False, ("claimed deliverable(s) failed existence check: "
                           + "; ".join(problems)
                           + ". Create/fix these files, verify, then finish again "
                             "with the correct deliverables list.")
        detail = ", ".join(f"{p} ({sizes[p]} bytes)" for p in claimed)
        return True, f"deliverables verified on disk: {detail}"


    async def placeholder_scan(self, args):
        """v10 verify gate: count placeholder patterns in deliverables
        (incl. zip/xlsx/docx/pptx members). Graded registers shipped
        25/29 placeholders (cooling) and 0/10 computed (seismic/division).
        Returns (total_count, detail). Scan infrastructure failure does
        not block finishing."""
        claimed = [c for c in self.claimed_deliverables(args)
                   if not c.startswith("/tmp/")]
        if not claimed:
            return 0, ""
        script = (
            "import re,sys,zipfile\n"
            "pat=re.compile(rb'\\b(TBD|TODO|XXX+|placeholder|"
            "lorem(\\s+ipsum)?|SKELETON)\\b',re.I)\n"
            "for path in sys.argv[1:]:\n"
            "    hits=[]\n"
            "    try:\n"
            "        if zipfile.is_zipfile(path):\n"
            "            z=zipfile.ZipFile(path)\n"
            "            for n in z.namelist():\n"
            "                try: data=z.read(n)\n"
            "                except Exception: continue\n"
            "                c=len(pat.findall(data))\n"
            "                if c: hits.append(f'{n}:{c}')\n"
            "        else:\n"
            "            data=open(path,'rb').read()\n"
            "            c=len(pat.findall(data))\n"
            "            if c: hits.append(f'file:{c}')\n"
            "    except Exception:\n"
            "        continue\n"
            "    if hits: print(path+'\\t'+','.join(hits))\n")
        cmd = ("python3 -c " + shlex.quote(script) + " "
               + " ".join(shlex.quote(c) for c in claimed))
        try:
            res = await self.bridge.exec(cmd, 60)
        except Cancelled:
            raise
        except Exception as exc:
            return 0, f"(placeholder scan could not run: {exc})"
        total, parts = 0, []
        for line in (res.get("output") or "").splitlines():
            if "\t" not in line:
                continue
            path, _, hits = line.partition("\t")
            counts = [int(h.rsplit(":", 1)[-1]) for h in hits.split(",")
                      if h.rsplit(":", 1)[-1].isdigit()]
            if counts:
                total += sum(counts)
                parts.append(f"{path.strip()} [{hits.strip()}]")
        return total, "; ".join(parts)

    # Binding ID shapes graders key on: R06, R-STR-1, H2_wind, C12.
    _CHECKLIST_ID_RE = re.compile(
        r"\b(?:R\d+|R-[A-Z0-9]+(?:-[A-Z0-9]+)*|H\d+_\w+|C\d+)\b")

    def parse_checklist(self, instruction):
        """(binding IDs, named table paths) parsed from instruction.

        IDs deduped in first-seen order, capped. Tables = named
        deliverable CSVs (row tables graders count rows in)."""
        ids = []
        for m in self._CHECKLIST_ID_RE.finditer(instruction or ""):
            if m.group(0) not in ids:
                ids.append(m.group(0))
        tables = [p for p in getattr(self, "named_paths", [])
                  if p.lower().endswith((".csv", ".tsv"))]
        return ids[:80], tables[:12]

    def checklist_text(self):
        """Plan-prompt checklist block; empty when nothing parsed."""
        if not self.checklist_ids and not self.checklist_tables:
            return ""
        lines = ["BINDING CHECKLIST (parsed from the instruction, graded "
                 "literally — missing items forfeit points):"]
        if self.checklist_ids:
            lines.append(
                "- Constraint/register IDs that MUST each appear in your "
                "constraint register file with numeric value + limit + "
                "verdict (register every one in the ledger too): "
                + ", ".join(self.checklist_ids))
        if self.checklist_tables:
            lines.append(
                "- Named tables that MUST contain real data rows (not "
                "headers only; every family/plan/schedule row the "
                "instruction implies): "
                + ", ".join(self.checklist_tables))
        lines.append("Finish is refused while any checklist ID is missing "
                     "from the register/deliverables or any named CSV "
                     "has fewer than 2 data rows.")
        return "\n".join(lines)

    async def checklist_scan(self, args):
        """v11 verify gate: binding IDs present + CSV data rows.

        IDs are checked against the constraint register file when one
        is claimed/named (basename contains register/constraint),
        else against all deliverable text (incl. zip/xlsx/docx/pptx
        members). Named/claimed CSVs (incl. zip members) need >=2
        non-empty data rows after the header. Returns (problems,
        detail); scan infrastructure failure does not block."""
        claimed = [c for c in self.claimed_deliverables(args)
                   if not c.startswith("/tmp/")]
        csv_claimed = [c for c in claimed
                       if c.lower().endswith((".csv", ".tsv"))]
        if not self.checklist_ids and not self.checklist_tables \
                and not csv_claimed:
            return [], ""
        if not claimed:
            return [], ""
        script = (
            "import json,os,sys,zipfile\n"
            "ids=json.loads(sys.argv[1]); tables=json.loads(sys.argv[2])\n"
            "def texts(path):\n"
            "    out=[]\n"
            "    try:\n"
            "        if zipfile.is_zipfile(path):\n"
            "            z=zipfile.ZipFile(path)\n"
            "            for n in z.namelist():\n"
            "                try: out.append((n,z.read(n)))\n"
            "                except Exception: pass\n"
            "        else:\n"
            "            out.append((path,open(path,'rb').read()))\n"
            "    except Exception: pass\n"
            "    return out\n"
            "all_text=b''; reg_text=b''; problems=[]\n"
            "seen_csv=set()\n"
            "for path in sys.argv[3:]:\n"
            "    base=os.path.basename(path).lower()\n"
            "    is_reg=('register' in base or 'constraint' in base)\n"
            "    for name,data in texts(path):\n"
            "        all_text+=b'\\n'+data\n"
            "        if is_reg or 'register' in name.lower() \\\n"
            "                or 'constraint' in name.lower():\n"
            "            reg_text+=b'\\n'+data\n"
            "        if name.lower().endswith(('.csv','.tsv')):\n"
            "            key=os.path.basename(name).lower()\n"
            "            if key in seen_csv: continue\n"
            "            seen_csv.add(key)\n"
            "            rows=[r for r in data.decode('utf-8','replace')"
            ".splitlines() if r.strip(' ,;\\t')]\n"
            "            if len(rows)-1<2:\n"
            "                problems.append(f'{name}: {max(len(rows)-1,0)} "
            "data row(s), need >=2')\n"
            "hay=reg_text if reg_text.strip() else all_text\n"
            "missing=[i for i in ids if i.encode() not in hay]\n"
            "if missing:\n"
            "    problems.append('missing binding ID(s) in '+\n"
            "        ('constraint register' if reg_text.strip() else "
            "'deliverables')+': '+', '.join(missing))\n"
            "for t in tables:\n"
            "    if os.path.basename(t).lower() not in seen_csv \\\n"
            "            and not os.path.isfile(t):\n"
            "        problems.append(f'named table {t} not found')\n"
            "for p in problems: print(p)\n")
        cmd = ("python3 -c " + shlex.quote(script) + " "
               + shlex.quote(json.dumps(self.checklist_ids)) + " "
               + shlex.quote(json.dumps(self.checklist_tables)) + " "
               + " ".join(shlex.quote(c) for c in claimed))
        try:
            res = await self.bridge.exec(cmd, 60)
        except Cancelled:
            raise
        except Exception as exc:
            return [], f"(checklist scan could not run: {exc})"
        problems = [ln.strip() for ln in
                    (res.get("output") or "").splitlines() if ln.strip()]
        return problems, "; ".join(problems)

    # -- v12 gates: named files / system actions / self-run / empty -----
    _SYS_VERB_RE = re.compile(
        r"\b(close|closed|update|create|add|upload|post|send|record|log|"
        r"register|set|mark|file|submit|enter|attach|link|assign|"
        r"transition|approve|complete)\b", re.IGNORECASE)
    _SYS_NOUN_RE = re.compile(
        r"\b(work package|journal|document store|openproject|database|"
        r"spreadsheet|ticket|portal|sharepoint|mailbox|e-?mail|cad model|"
        r"system of record|document management|records system)\b",
        re.IGNORECASE)
    _SYS_STOP = {"the", "and", "with", "from", "that", "this", "into",
                 "then", "each", "must", "should", "will", "your",
                 "instruction", "deliverable", "file", "files"}

    @classmethod
    def parse_system_actions(cls, instruction):
        """Instruction clauses requiring a system-of-record action
        (verb + system noun), as [(SYSn, clause)] capped at 12."""
        actions, seen = [], set()
        for clause in re.split(r"[.\n;]", instruction or ""):
            clause = " ".join(clause.split()).strip(" -•*")
            if not (15 <= len(clause) <= 240):
                continue
            if not (cls._SYS_VERB_RE.search(clause)
                    and cls._SYS_NOUN_RE.search(clause)):
                continue
            key = clause.lower()
            if key in seen:
                continue
            seen.add(key)
            actions.append((f"SYS{len(actions) + 1}", clause))
            if len(actions) >= 12:
                break
        return actions

    def system_actions_text(self):
        if not self.system_actions:
            return ""
        lines = ["SYSTEM-OF-RECORD ACTIONS (parsed from the instruction; "
                 "a file deliverable alone is NOT sufficient — execute "
                 "each via mcp_call, register in the ledger with "
                 "type=\"system\" under its SYS id, then update to pass "
                 "with evidence = tool used + resulting id/status; "
                 "finish is refused until every one is confirmed):"]
        lines += [f"- {sid}: {clause}"
                  for sid, clause in self.system_actions]
        return "\n".join(lines)

    # Generic verbs/filler never prove a matching MCP tool exists.
    _SYS_GENERIC = _SYS_STOP | {
        "close", "closed", "update", "create", "add", "upload", "post",
        "send", "record", "log", "register", "set", "mark", "file",
        "submit", "enter", "attach", "link", "assign", "transition",
        "approve", "complete", "rows", "row", "decision", "recording",
        "required", "using", "via", "new", "all", "any", "per"}

    def discovered_mcp_text(self):
        """Server names + discovered tool names/descriptions/arg names,
        lowercased — what the agent could actually call."""
        parts = []
        for name, server in (self.mcp or {}).items():
            parts.append(str(name))
            for tool in getattr(server, "tools", None) or []:
                if not isinstance(tool, dict):
                    continue
                parts.append(str(tool.get("name") or ""))
                parts.append(str(tool.get("description") or ""))
                schema = tool.get("inputSchema") or {}
                parts.extend((schema.get("properties") or {}).keys())
        return " ".join(parts).lower()

    def system_action_has_tool(self, clause, discovered=None):
        """True only if a discovered MCP server/tool matches a
        distinctive (non-generic) keyword of the clause (v13)."""
        if discovered is None:
            discovered = self.discovered_mcp_text()
        if not discovered.strip():
            return False
        words = {w for w in re.findall(r"[a-z][a-z0-9_-]{3,}",
                                       clause.lower())
                 if w not in self._SYS_GENERIC}
        tokens = set(re.findall(r"[a-z][a-z0-9_-]{2,}", discovered))
        # tool names are snake_case: also match their components
        tokens |= {p for t in list(tokens)
                   for p in re.split(r"[-_]", t)}
        return bool(words & tokens)

    def unconfirmed_system_actions(self):
        """SYS actions neither ledger-confirmed pass nor matched by a
        successful mcp_call sharing >=2 distinctive clause keywords."""
        out = []
        for sid, clause in self.system_actions:
            entry = self.ledger.get(sid)
            if entry and entry.get("status") == "pass":
                continue
            words = {w for w in re.findall(r"[a-z][a-z0-9_-]{3,}",
                                           clause.lower())
                     if w not in self._SYS_STOP}
            matched = any(
                len(words & set(re.findall(
                    r"[a-z][a-z0-9_-]{3,}",
                    (tool + " " + args).lower()))) >= 2
                for tool, args in self.mcp_actions)
            if not matched:
                out.append((sid, clause))
        return out

    async def v12_scan(self, args):
        """v12 finish gate, one exec: (problems, detail).

        - every instruction-named deliverable exists non-empty with
          real content (disk, or real member of a claimed/named zip);
          unchanged skeleton = missing.
        - total real (non-skeleton) deliverable bytes > 0 (zip members
          counted, zip container not double-counted), unless the task
          is system-action-only with all actions confirmed.
        - every .py deliverable on disk was exec-run successfully
          after its last write (checked from harness tool history).
        - every system-of-record action confirmed (ledger/mcp match).
        Scan infrastructure failure does not block finishing."""
        problems = []
        self.v12_warnings = []
        discovered = self.discovered_mcp_text()
        for sid, clause in self.unconfirmed_system_actions():
            if not self.system_action_has_tool(clause, discovered):
                # v13 warn-only: no discovered MCP tool can do this,
                # blocking would loop forever on an impossible action.
                self.v12_warnings.append(
                    f"system action {sid} warn-only (no matching MCP "
                    f"tool discovered): \"{clause}\"")
                continue
            problems.append(
                f"system action {sid} not confirmed executed: "
                f"\"{clause}\" — execute it via mcp_call, then "
                f"constraint_ledger register id={sid} type=system and "
                "update status=pass with evidence (tool + resulting "
                "id/status)")
        claimed = [c for c in self.claimed_deliverables(args)
                   if not c.startswith("/tmp/")]
        paths = list(dict.fromkeys(claimed + list(self.named_paths)))
        script = (
            "import hashlib,json,os,sys,zipfile\n"
            "named=json.loads(sys.argv[1]); skel=json.loads(sys.argv[2])\n"
            "def real(data,path):\n"
            "    if not data: return 0\n"
            "    if hashlib.sha256(data).hexdigest()==skel.get(path):"
            " return 0\n"
            "    if b'SKELETON placeholder' in data[:4096]: return 0\n"
            "    return len(data)\n"
            "members={}; total=0; seen=set()\n"
            "for path in sys.argv[3:]:\n"
            "    if path in seen: continue\n"
            "    seen.add(path)\n"
            "    try: data=open(path,'rb').read()\n"
            "    except Exception: continue\n"
            "    if zipfile.is_zipfile(path):\n"
            "        try:\n"
            "            z=zipfile.ZipFile(path)\n"
            "            for n in z.namelist():\n"
            "                try: d=z.read(n)\n"
            "                except Exception: continue\n"
            "                r=real(d,n)\n"
            "                if r: members[n]=max(members.get(n,0),r)\n"
            "        except Exception: pass\n"
            "    else:\n"
            "        total+=real(data,path)\n"
            "total+=sum(members.values())\n"
            "print('REAL_BYTES',total)\n"
            "for p in named:\n"
            "    ok=False\n"
            "    try: ok=real(open(p,'rb').read(),p)>0\n"
            "    except Exception: pass\n"
            "    if not ok:\n"
            "        base=os.path.basename(p)\n"
            "        ok=any((n==p or n.endswith('/'+p)"
            " or os.path.basename(n)==base) and r>0"
            " for n,r in members.items())\n"
            "    if not ok: print('NAMED_MISSING',p)\n"
            "for path in sys.argv[3:]:\n"
            "    if path.lower().endswith('.py')"
            " and os.path.isfile(path):\n"
            "        print('PY_DELIVERABLE',path)\n")
        real_bytes, named_missing, py_files = None, [], []
        if paths:
            cmd = ("python3 -c " + shlex.quote(script) + " "
                   + shlex.quote(json.dumps(list(self.named_paths)))
                   + " " + shlex.quote(json.dumps(self.skeleton))
                   + " " + " ".join(shlex.quote(p) for p in paths))
            try:
                res = await self.bridge.exec(cmd, 60)
                for line in (res.get("output") or "").splitlines():
                    if line.startswith("REAL_BYTES "):
                        real_bytes = int(line.split()[1])
                    elif line.startswith("NAMED_MISSING "):
                        named_missing.append(line[14:].strip())
                    elif line.startswith("PY_DELIVERABLE "):
                        py_files.append(line[15:].strip())
            except Cancelled:
                raise
            except Exception:
                real_bytes = None  # infra failure: do not block
        self._last_named_missing = []
        for p in named_missing:
            if self.named_refusals.get(p, 0) >= self.max_named_refusals:
                # v13: same file refused twice already — accept
                # best-effort instead of looping on it.
                self.v12_warnings.append(
                    f"named deliverable {p} still missing after "
                    f"{self.named_refusals[p]} refusals — accepted "
                    "best-effort (v13)")
                continue
            self._last_named_missing.append(p)
            problems.append(
                f"named deliverable {p} missing/empty/skeleton-only "
                "at its exact path (and not a real member of the "
                "package zip) — produce it with real content")
        system_only = bool(self.system_actions) and not             self.unconfirmed_system_actions()
        if real_bytes == 0 and not system_only:
            problems.append(
                "empty submission: total real (non-skeleton) "
                "deliverable content is 0 bytes — not gradable; "
                "write real deliverable files before finishing")
        if real_bytes is None and not paths and not system_only:
            problems.append(
                "empty submission: no deliverable files claimed or "
                "named and no confirmed system actions — produce "
                "deliverables (or execute+confirm the system actions)")
        for p in py_files:
            base = p.rsplit("/", 1)[-1]
            if self._HELPER_PY_RE.search(base):
                continue
            if self.py_last_run.get(base, 0) <= \
                    self.py_last_write.get(base, 0):
                problems.append(
                    f"self-run gate: deliverable script {p} was never "
                    "exec-run successfully after its last edit — run "
                    f"python3 {p} yourself, fix any crash (exit 0 "
                    "required), then finish")
        return problems, "; ".join(problems)


    def shrink_context(self, messages):
        """v9 aggressive shrink: keep system + instruction + plan + latest
        ledger summary + last 12 messages full; older tool results become
        one-line summaries, older assistant/directive text is truncated.
        Resent context is the dominant input-token cost, so old detail
        must not ride along for 85 turns. Idempotent: already-shrunk
        messages are left alone (stable prefix also helps prompt cache)."""
        def total():
            return sum(len(json.dumps(m, default=str)) for m in messages)
        if total() <= CONTEXT_SOFT_CAP:
            return messages
        n = len(messages)
        protected = {0, 1} | set(range(max(0, n - 12), n))
        # Latest ledger summary and the first plan-bearing assistant
        # message stay verbatim wherever they sit.
        for i in range(n - 1, -1, -1):
            c = messages[i].get("content") or ""
            if isinstance(c, str) and "Constraint ledger:" in c:
                protected.add(i)
                break
        for i, msg in enumerate(messages):
            c = msg.get("content") or ""
            if (msg.get("role") == "assistant" and isinstance(c, str)
                    and c.lstrip().lower().startswith("plan")):
                protected.add(i)
                break

        def one_line(content, cap=160):
            first = next((ln.strip() for ln in content.splitlines()
                          if ln.strip()), "")
            return (f"{first[:cap]} "
                    f"[shrunk {len(content)} chars; re-run/read if needed]")

        for i, msg in enumerate(messages):
            if i in protected:
                continue
            content = msg.get("content") or ""
            if not isinstance(content, str) or "[shrunk " in content:
                continue
            if msg.get("role") == "tool" and len(content) > 200:
                msg["content"] = one_line(content)
            elif len(content) > 300:
                msg["content"] = truncate(content, 300)
        if total() > CONTEXT_SOFT_CAP:
            # Harder pass: shrink tool results in the last-12 window too
            # (except the freshest 4) and trim recon inside instruction.
            for i in range(max(2, n - 12), max(2, n - 4)):
                msg = messages[i]
                content = msg.get("content") or ""
                if (msg.get("role") == "tool" and isinstance(content, str)
                        and len(content) > 1_200
                        and "Constraint ledger:" not in content):
                    msg["content"] = truncate(content, 1_200)
            if total() > CONTEXT_SOFT_CAP and n > 1:
                c = messages[1].get("content") or ""
                if isinstance(c, str) and "\nRECON:\n" in c:
                    head, _, recon = c.partition("\nRECON:\n")
                    if len(recon) > 2_000:
                        messages[1]["content"] = (
                            head + "\nRECON:\n" + truncate(recon, 2_000))
        return messages

    # -- v5 deliverable parsing / skeleton / production gate -------------
    _DELIV_EXTS = (".md", ".txt", ".csv", ".json", ".xlsx", ".docx",
                   ".pptx", ".pdf", ".dxf", ".zip")
    _FILE_RE = re.compile(
        r"(?<![\w/.-])((?:[\w.-]+/)*[\w.-]+\."
        r"(?:md|txt|csv|json|xlsx|docx|pptx|pdf|dxf|zip|py))(?![\w/-])",
        re.IGNORECASE)
    _HELPER_PY_RE = re.compile(
        r"^(read|search|extract|parse|inspect|helper|fetch|load|scan)_"
        r"|_helper\.py$", re.IGNORECASE)

    def _rel_path(self, path):
        path = (path or "").strip().strip("`'\"")
        if path.startswith(self.workdir + "/"):
            path = path[len(self.workdir) + 1:]
        while path.startswith("./"):
            path = path[2:]
        return path

    def parse_deliverable_paths(self, instruction):
        """Named deliverable files from the instruction. Input/source
        files and helper scripts are excluded; package (.zip) contents
        are placed under the package directory (output/ by default)."""
        found, excluded = [], set()
        for m in self._FILE_RE.finditer(instruction or ""):
            raw = m.group(1)
            base = raw.rsplit("/", 1)[-1]
            before = instruction[max(0, m.start() - 90):m.start()].lower()
            is_input = (
                base.lower().startswith(("input", "source_", "reference"))
                or (any(w in before for w in
                        ("read ", "input", "provided", "existing",
                         "source", "reference"))
                    and not any(w in before for w in
                                ("produce", "create", "write", "output",
                                 "deliverable", "submit", "generate"))))
            if is_input or (base.lower().endswith(".py")
                            and self._HELPER_PY_RE.search(base)):
                excluded.add(base.lower())
                continue
            if raw not in found:
                found.append(raw)
        zips = [f for f in found if f.lower().endswith(".zip")]
        paths = []
        for raw in found:
            if "/" in raw:
                path = raw
            elif raw in zips:
                path = ("output/" + raw if "output/" in instruction
                        else raw)
            elif zips:
                pkg_dir = zips[0].rsplit("/", 1)[0] if "/" in zips[0] \
                    else "output"
                path = f"{pkg_dir}/{raw}"
            else:
                path = raw
            if path not in paths:
                paths.append(path)
        return paths[:12], excluded

    def is_deliverable_path(self, path):
        rel = self._rel_path(path)
        if not rel or rel.startswith(("../", "/tmp/", "tmp/")):
            return False
        base = rel.rsplit("/", 1)[-1]
        if base.lower() in self.excluded_basenames:
            return False
        if base.lower().endswith(".py"):
            named = {p.rsplit("/", 1)[-1].lower() for p in self.named_paths}
            if base.lower() not in named or self._HELPER_PY_RE.search(base):
                return False
        elif not base.lower().endswith(self._DELIV_EXTS):
            return False
        return (rel in self.named_paths or rel in self.skeleton_paths
                or "/" not in rel or rel.startswith("output/"))

    def _skeleton_content(self, path):
        base = path.rsplit("/", 1)[-1]
        ext = "." + base.rsplit(".", 1)[-1].lower() if "." in base else ""
        if ext == ".zip":
            return None  # valid empty zip, created by the skeleton script
        if ext == ".csv":
            m = re.search(r"columns?\s*(?:are|:|-)\s*"
                          r"([A-Za-z][\w]*(?:\s*,\s*[A-Za-z][\w]*){1,20})",
                          self.instruction)
            header = (",".join(c.strip() for c in m.group(1).split(","))
                      if m else "TODO_column_1,TODO_column_2")
            return f"{header}\n# SKELETON - replace with real data rows\n"
        if ext == ".json":
            return json.dumps({"skeleton": True, "status": "TODO",
                               "file": base}, indent=2) + "\n"
        if ext == ".md":
            body = (f"# {base}\n\nSKELETON placeholder created by the "
                    "harness - replace every TODO with real engineering "
                    "content.\n\n## Assumptions\nTODO\n\n"
                    "## Calculations\nTODO\n\n## Results\nTODO\n\n"
                    "## Verification\nTODO\n")
            if "json" in self.instruction.lower() or \
                    base.lower() == "design_basis.md":
                body += ("\n```json\n" + json.dumps(
                    {"skeleton": True, "status": "TODO"}, indent=2)
                    + "\n```\n")
            return body
        if ext == ".py":
            return f'"""SKELETON {base} - replace with real implementation."""\n'
        if ext == ".txt":
            return f"SKELETON {base} - replace with real content.\nTODO\n"
        return (f"SKELETON placeholder for {base} - replace this file "
                "with the real deliverable.\n")

    async def create_skeleton(self):
        """Deterministically create placeholder deliverables named in the
        instruction, before the model loop. Never overwrites. Skeleton
        placeholders do not count as production (baseline hashes kept)."""
        if not self.named_paths:
            return ""
        payload = {}
        for path in self.named_paths:
            content = self._skeleton_content(path)
            payload[path] = (None if content is None else
                             base64.b64encode(content.encode()).decode())
        script = (
            "import base64,hashlib,json,os,zipfile\n"
            f"payload=json.loads({json.dumps(json.dumps(payload))})\n"
            "for path,b64 in payload.items():\n"
            "    created=False\n"
            "    if not os.path.exists(path):\n"
            "        d=os.path.dirname(path)\n"
            "        os.makedirs(d,exist_ok=True) if d else None\n"
            "        if b64 is None:\n"
            "            zipfile.ZipFile(path,'w').close()\n"
            "        else:\n"
            "            open(path,'xb').write(base64.b64decode(b64))\n"
            "        created=True\n"
            "    h=hashlib.sha256(open(path,'rb').read()).hexdigest()\n"
            "    print(('CREATED' if created else 'EXISTS'),path,h)\n")
        try:
            res = await self.bridge.exec(
                f"cd {shlex.quote(self.workdir)} 2>/dev/null; "
                "python3 - <<'PYEOF'\n" + script + "PYEOF", 60)
        except Cancelled:
            raise
        except Exception as exc:
            return f"(skeleton creation failed: {exc})"
        for line in (res.get("output") or "").splitlines():
            parts = line.split()
            if len(parts) == 3 and parts[0] in ("CREATED", "EXISTS"):
                self.skeleton[parts[1]] = parts[2]
                if parts[1] not in self.skeleton_paths:
                    self.skeleton_paths.append(parts[1])
        if self.skeleton_paths:
            await self.bridge.log(
                f"skeleton created: {self.skeleton_paths}")
            return ("SKELETON deliverable placeholders pre-created by the "
                    f"harness: {self.skeleton_paths}. They are NOT "
                    "production and do not satisfy any gate — fill/replace "
                    "every one with real content (binary formats via exec "
                    "scripts). Helper scripts and /tmp files never count.")
        return ""

    async def refresh_disk_writes(self):
        """Detect changed deliverable files created via exec/MCP since
        task start. /tmp files, helper scripts and unchanged skeleton
        placeholders never count."""
        if self.write_calls or self.disk_write_seen:
            return True
        if self._disk_check_turn == self.current_turn:
            return self.disk_write_seen
        self._disk_check_turn = self.current_turn
        script = (
            "import hashlib,os\n"
            f"start={self.started_epoch:.6f}\n"
            "skip={'.git','.venv','node_modules','__pycache__'}\n"
            "for root,dirs,files in os.walk('.'):\n"
            "    dirs[:]=[d for d in dirs if d not in skip]\n"
            "    if root.count(os.sep)>3: dirs[:]=[]\n"
            "    for f in files:\n"
            "        p=os.path.join(root,f)[2:]\n"
            "        try:\n"
            "            st=os.stat(p)\n"
            "            if st.st_mtime>start and st.st_size>0:\n"
            "                h=hashlib.sha256(open(p,'rb').read()).hexdigest()\n"
            "                print(p,h)\n"
            "        except Exception: pass\n")
        try:
            res = await self.bridge.exec(
                f"cd {shlex.quote(self.workdir)} 2>/dev/null; "
                "python3 - <<'PYEOF'\n" + script + "PYEOF", 60)
        except Cancelled:
            raise
        except Exception:
            return False
        found = []
        for line in (res.get("output") or "").splitlines():
            parts = line.rsplit(None, 1)
            if len(parts) != 2:
                continue
            path, digest = parts
            if (self.is_deliverable_path(path)
                    and digest != self.skeleton.get(path)):
                found.append(path)
        if found:
            self.disk_write_seen = True
            for path in found:
                self.deliverable_written.add(path)
                if path not in self.files_written:
                    self.files_written.append(path)
            await self.bridge.log(
                f"deliverable disk writes detected {found[:10]}")
        return self.disk_write_seen

    def early_write_block(self, name):
        """From turn 14 with zero deliverable writes, block exploration
        tools. Ledger/write/finish/cancel are never blocked."""
        if (name in ("exec", "read_file", "mcp_call")
                and self.write_calls == 0 and not self.disk_write_seen
                and self.current_turn >= 14):
            return ("ERROR: EARLY-WRITE BLOCK — turn "
                    f"{self.current_turn} with zero deliverable files "
                    "produced (skeleton placeholders, /tmp files and "
                    "helper scripts do not count). Exploration tools "
                    "(exec/read_file/mcp_call) are blocked until your "
                    "first deliverable write. Fill/replace the skeleton "
                    f"deliverable(s) {self.skeleton_paths or self.named_paths} "
                    "NOW, then continue calculating and update the files "
                    "incrementally. Only deliverable files are graded.")
        return None

    # -- v6 ledger enforcement ---------------------------------------------
    def ledger_done(self):
        return bool(self.ledger) or self.no_constraints_declared

    def ledger_block(self, name):
        """From turn 10 with no ledger register/declare_none, block
        exploration. Write/finish/ledger/cancel are never blocked."""
        if (name in ("exec", "read_file", "mcp_call")
                and not self.ledger_done()
                and self.current_turn >= 10):
            return ("ERROR: LEDGER BLOCK — turn "
                    f"{self.current_turn} with no constraint ledger. "
                    "Exploration tools (exec/read_file/mcp_call) are "
                    "blocked until you call constraint_ledger: "
                    "action=register with every hard constraint from the "
                    "instruction, or action=declare_none only if there "
                    "truly are none. Unregistered broken constraints "
                    "cap the score. Register now, then continue.")
        return None

    # -- v6 deterministic packaging -----------------------------------------
    def package_spec(self):
        """(zip_path, [content paths]) if instruction names a package
        zip with listed contents, else (None, [])."""
        zips = [p for p in self.named_paths if p.lower().endswith(".zip")]
        if not zips:
            return None, []
        zip_path = zips[0]
        pkg_dir = zip_path.rsplit("/", 1)[0] if "/" in zip_path else ""
        contents = [p for p in self.named_paths
                    if not p.lower().endswith(".zip")
                    and (not pkg_dir or p.startswith(pkg_dir + "/"))]
        if not contents:
            contents = [p for p in self.named_paths
                        if not p.lower().endswith(".zip")]
        return zip_path, contents

    async def auto_package(self, reason="finish"):
        """Rebuild the named package zip from deliverable files on disk
        (output/ + workdir), replacing an empty/skeleton zip. Missing
        named contents get structured placeholders first. Existing zip
        entries not on disk are merged, never lost. Verifies the listing
        and logs the result. Returns detail string ('' if no package)."""
        zip_path, contents = self.package_spec()
        if not zip_path:
            return ""
        payload = {}
        for path in contents:
            content = self._skeleton_content(path)
            if content is None:
                content = (f"SKELETON placeholder for "
                           f"{path.rsplit('/', 1)[-1]} - replace with "
                           "the real deliverable.\n")
            payload[path] = base64.b64encode(content.encode()).decode()
        script = (
            "import base64,json,os,zipfile\n"
            f"zip_path={zip_path!r}\n"
            f"contents={contents!r}\n"
            f"payload=json.loads({json.dumps(json.dumps(payload))})\n"
            f"exts={self._DELIV_EXTS!r}\n"
            "def placeholder(data):\n"
            "    return (not data or b'SKELETON placeholder' in data[:4096]\n"
            "            or data.strip().startswith(b'TODO'))\n"
            "old={}\n"
            "try:\n"
            "    with zipfile.ZipFile(zip_path) as z:\n"
            "        for n in z.namelist():\n"
            "            if not n.endswith('/'): old[n]=z.read(n)\n"
            "except Exception: old={}\n"
            "real_old={n:d for n,d in old.items() if not placeholder(d)}\n"
            "created=[]\n"
            "for path in contents:\n"
            "    base=os.path.basename(path)\n"
            "    if base in [os.path.basename(n) for n in real_old]: continue\n"
            "    if not os.path.isfile(path) or os.path.getsize(path)==0:\n"
            "        d=os.path.dirname(path)\n"
            "        os.makedirs(d,exist_ok=True) if d else None\n"
            "        open(path,'wb').write(base64.b64decode(payload[path]))\n"
            "        created.append(path)\n"
            "disk={}\n"
            "for path in contents:\n"
            "    if os.path.isfile(path) and os.path.getsize(path)>0:\n"
            "        disk[os.path.basename(path)]=path\n"
            "pkg_dir=os.path.dirname(zip_path)\n"
            f"root_extra={sorted({self._rel_path(f) for f in self.files_written + sorted(self.deliverable_written) if '/' not in self._rel_path(f)})!r}\n"
            "for fp in root_extra:\n"
            "    if os.path.isfile(fp) and os.path.getsize(fp)>0:\n"
            "        disk.setdefault(os.path.basename(fp),fp)\n"
            "for d in [pkg_dir,'output']:\n"
            "    if d and os.path.isdir(d):\n"
            "        for f in sorted(os.listdir(d)):\n"
            "            fp=os.path.join(d,f) if d!='.' else f\n"
            "            if (os.path.isfile(fp) and f.lower().endswith(exts)"
            " and not f.lower().endswith('.zip')"
            " and os.path.getsize(fp)>0):\n"
            "                disk.setdefault(f,fp)\n"
            "entries={}\n"
            "decision='rebuilt'\n"
            "disk_data={arc:open(fp,'rb').read() for arc,fp in disk.items()}\n"
            "named=[os.path.basename(c) for c in contents]\n"
            "old_by_base={os.path.basename(n):d for n,d in real_old.items()}\n"
            "if named and all(b in old_by_base and\n"
            "        (b not in disk_data or placeholder(disk_data[b])\n"
            "         or len(old_by_base[b])>=len(disk_data[b]))\n"
            "        for b in named):\n"
            "    decision='kept-real-zip'\n"
            "    entries=dict(old)\n"
            "else:\n"
            "    for arc,data in old.items():\n"
            "        if len(data)>0: entries[arc]=data\n"
            "    for arc,data in disk_data.items():\n"
            "        cur=entries.get(arc)\n"
            "        if cur is None or placeholder(cur) or (\n"
            "                not placeholder(data) and len(data)>=len(cur)):\n"
            "            entries[arc]=data\n"
            "merged=sorted(n for n in entries if n in old and n not in disk)\n"
            "if decision=='kept-real-zip':\n"
            "    with zipfile.ZipFile(zip_path) as z:\n"
            "        listing={i.filename:i.file_size for i in z.infolist()}\n"
            "    print(json.dumps({'zip':zip_path,'decision':decision,\n"
            "        'size':os.path.getsize(zip_path),'entries':listing,\n"
            "        'created':created,'merged':merged})); raise SystemExit\n"
            "d=os.path.dirname(zip_path)\n"
            "os.makedirs(d,exist_ok=True) if d else None\n"
            "tmp=zip_path+'.tmp'\n"
            "with zipfile.ZipFile(tmp,'w',zipfile.ZIP_DEFLATED) as z:\n"
            "    for arc in sorted(entries): z.writestr(arc,entries[arc])\n"
            "os.replace(tmp,zip_path)\n"
            "with zipfile.ZipFile(zip_path) as z:\n"
            "    listing={i.filename:i.file_size for i in z.infolist()}\n"
            "print(json.dumps({'zip':zip_path,'decision':decision,"
            "'size':os.path.getsize(zip_path),'entries':listing,"
            "'created':created,'merged':merged}))\n")
        try:
            res = await self.bridge.exec(
                f"cd {shlex.quote(self.workdir)} 2>/dev/null; "
                "python3 - <<'PYEOF'\n" + script + "PYEOF", 120)
        except Cancelled:
            raise
        except Exception as exc:
            self.package_detail = f"auto-package failed ({reason}): {exc}"
            return self.package_detail
        info = None
        for line in (res.get("output") or "").splitlines():
            try:
                info = json.loads(line)
            except Exception:
                continue
        if not info:
            self.package_detail = (
                f"auto-package failed ({reason}): "
                f"{truncate(res.get('output') or '', 500)}")
            return self.package_detail
        entries = info.get("entries") or {}
        missing = [c for c in contents
                   if c.rsplit("/", 1)[-1] not in entries]
        detail = (f"auto-package {info.get('decision', 'rebuilt')} "
                  f"{zip_path} ({info.get('size')} bytes) "
                  f"on {reason}: entries "
                  + ", ".join(f"{k} ({v} bytes)"
                              for k, v in sorted(entries.items()))
                  + (f"; placeholders created: {info['created']}"
                     if info.get("created") else "")
                  + (f"; merged from old zip: {info['merged']}"
                     if info.get("merged") else "")
                  + (f"; WARNING missing named contents: {missing}"
                     if missing else ""))
        self.package_detail = detail
        if zip_path not in self.files_written:
            self.files_written.append(zip_path)
        try:
            await self.bridge.log(detail)
        except Exception:
            pass
        return detail

    async def flush_package(self, reason, timeout=45):
        """Best-effort packaging on cancel/timeout/error flush; never
        blocks the done frame for long (cancel budget is seconds)."""
        try:
            await asyncio.wait_for(self.auto_package(reason),
                                   timeout=timeout)
        except Exception:
            pass

    # -- production gate (v8 hard enforcement) ---------------------------
    def production_stage_now(self):
        """0 = no deadline yet, 1 = 25%/turn25 (>2KB), 2 = 50%/turn50
        (>10KB). Verify phase (last 22%) is exempt, unchanged."""
        if self.phase == "verify":
            return 0
        elapsed = time.monotonic() - self.started
        if self.current_turn >= 50 or elapsed >= 0.5 * self.total_seconds:
            return 2
        if self.current_turn >= 25 or elapsed >= 0.25 * self.total_seconds:
            return 1
        return 0

    def production_threshold(self):
        return self.prod2_bytes if self.production_stage >= 2 \
            else self.prod1_bytes

    def production_triggered(self):
        return self.production_stage_now() > 0

    async def measure_real_content(self):
        """Total bytes of real (non-skeleton, non-placeholder) deliverable
        content on disk. Zip excluded when named contents exist (would
        double-count); counted when it is the only deliverable."""
        script = (
            "import hashlib,os\n"
            "skip={'.git','.venv','node_modules','__pycache__'}\n"
            "for root,dirs,files in os.walk('.'):\n"
            "    dirs[:]=[d for d in dirs if d not in skip]\n"
            "    if root.count(os.sep)>3: dirs[:]=[]\n"
            "    for f in files:\n"
            "        p=os.path.join(root,f)[2:]\n"
            "        try:\n"
            "            st=os.stat(p)\n"
            "            head=open(p,'rb').read(4096)\n"
            "            ph=1 if (b'SKELETON placeholder' in head or "
            "b'SKELETON - replace' in head or "
            "b'SKELETON deliverable' in head) else 0\n"
            "            h=hashlib.sha256(open(p,'rb').read()).hexdigest() "
            "if st.st_size<=2000000 else '-'\n"
            "            print(p, st.st_size, h, ph, int(st.st_mtime))\n"
            "        except Exception: pass\n")
        try:
            res = await self.bridge.exec(
                f"cd {shlex.quote(self.workdir)} 2>/dev/null; "
                "python3 - <<'PYEOF'\n" + script + "PYEOF", 60)
        except Cancelled:
            raise
        except Exception:
            return self.real_content_bytes
        has_contents = any(not p.lower().endswith(".zip")
                           for p in self.named_paths)
        total = 0
        unchanged = []
        for line in (res.get("output") or "").splitlines():
            parts = line.rsplit(None, 4)
            if len(parts) != 5:
                continue
            path, size, digest, ph, mtime = parts
            try:
                size, mtime = int(size), int(mtime)
            except ValueError:
                continue
            if digest == self.skeleton.get(path):
                unchanged.append(path)
                continue
            if ph == "1" or not self.is_deliverable_path(path):
                continue
            if path.lower().endswith(".zip") and has_contents:
                continue
            # Pre-existing inputs never count: must be new/changed since
            # task start, or a named/written deliverable (hash differs
            # from skeleton baseline, checked above).
            if mtime < self.started_epoch - 1 and \
                    path not in self.deliverable_written and \
                    path not in self.named_paths:
                continue
            total += size
            self.deliverable_written.add(path)
        self._unchanged_skeleton = [p for p in unchanged
                                    if p not in self.deliverable_written]
        # write_file tracking is a floor (covers same-turn writes and
        # files the scan depth missed).
        self.real_content_bytes = max(total,
                                      sum(self._written_bytes.values()))
        return self.real_content_bytes

    async def refresh_production(self):
        """Active while real deliverable content is at/below the stage
        threshold. Rechecked every turn once a deadline hits."""
        stage = self.production_stage_now()
        self.production_stage = stage
        if not stage:
            self.production_active = False
            return False
        if self._production_check_turn == self.current_turn:
            return self.production_active
        if getattr(self, "_prod_satisfied_stage", 0) >= stage:
            self.production_active = False
            return False
        self._production_check_turn = self.current_turn
        real = await self.measure_real_content()
        self.production_active = real <= self.production_threshold()
        if not self.production_active:
            self._prod_satisfied_stage = stage
        return self.production_active

    def production_block(self, name, args):
        if not self.production_active:
            return None
        stage = max(1, self.production_stage)
        need = self.production_threshold()
        unchanged = getattr(self, "_unchanged_skeleton", []) \
            or self.skeleton_paths
        detail = (f"stage {stage} deadline passed with only "
                  f"{self.real_content_bytes} bytes of real deliverable "
                  f"content (need >{need}); unchanged skeleton(s): "
                  f"{unchanged}. STOP research: write complete draft "
                  "deliverables NOW from knowledge, refine after. Only "
                  "deliverable files are graded.")
        if name in ("read_file", "mcp_call"):
            return ("ERROR: PRODUCTION BLOCK \u2014 " + detail +
                    " Exploration (read_file/mcp_call) is blocked until "
                    "real content exceeds the threshold.")
        if name == "exec":
            command = args.get("command") or ""
            targets = [p.rsplit("/", 1)[-1] for p in
                       self.skeleton_paths + self.named_paths]
            if "output/" in command or any(t and t in command
                                           for t in targets):
                return None
            return ("ERROR: PRODUCTION BLOCK \u2014 " + detail +
                    " Exec is allowed only for generating deliverables "
                    "(command must reference output/ or a deliverable "
                    "filename).")
        return None

    async def run(self):
        recon_notes = await self.recon()
        skeleton_notes = await self.create_skeleton()
        instruction = self.instruction
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content":
                f"TASK INSTRUCTION:\n{instruction}\n\n"
                f"Working directory: {self.workdir}\n"
                f"Time budget: about {int(self.remaining() // 60)} minutes. "
                "Reserve the last portion for verification.\n\n"
                f"RECON:\n{recon_notes}\n\n"
                + (skeleton_notes + "\n\n" if skeleton_notes else "")
                + (self.checklist_text() + "\n\n"
                   if self.checklist_text() else "")
                + (self.system_actions_text() + "\n\n"
                   if self.system_actions_text() else "") +
                "Begin: state your plan (deliverables, hard constraints, "
                "approach), register every hard constraint with the "
                "constraint_ledger tool, then execute with tools."},
        ]
        nudges = 0
        for turn in range(self.max_turns):
            self.current_turn = turn
            if self.bridge.cancelled.is_set():
                raise Cancelled("cancelled")
            if self.remaining() <= 0:
                break
            if self.phase == "execute" and time.monotonic() >= self.verify_start:
                self.phase = "verify"
                messages.append({"role": "user", "content":
                    "TIME CHECK: switch to the VERIFY phase now. Re-read your "
                    "deliverable files from disk, independently check key numbers, "
                    "audit every ledger constraint and update its status with "
                    "evidence, fix failures, then call finish. "
                    f"Files written so far: {self.files_written}\n"
                    + self.ledger_summary()})
            # Early exit: verified + all-pass in verify phase -> finish now,
            # no polish. Prompted once; finish itself is accepted at once.
            if (self.phase == "verify" and not self.early_exit_prompted
                    and self.ledger_all_pass() and self.files_written):
                self.early_exit_prompted = True
                messages.append({"role": "user", "content":
                    "EARLY EXIT: every hard constraint passes and deliverables "
                    "are written. Call finish now with summary + deliverables; "
                    "do not spend remaining budget on extra polish."})
            # Budget ceilings: warn once, give grace turns to flush a
            # partial deliverable via finish, then stop (summary flushes).
            over_budget = (
                (self.max_total_tokens
                 and self.total_tokens > self.max_total_tokens)
                or (self.max_tool_calls
                    and self.tool_calls > self.max_tool_calls))
            if over_budget and not self.budget_warned:
                self.budget_warned = True
                self.phase = "verify"
                messages.append({"role": "user", "content":
                    "BUDGET CEILING reached (tokens/tool calls). Stop "
                    "exploring: verify what exists, update the ledger, and "
                    "call finish now so the partial deliverable is flushed."})
            elif over_budget and self.budget_warned:
                self.budget_grace_turns += 1
                if self.budget_grace_turns > 3:
                    break
            if (turn >= 6 and not self.ledger_done()
                    and not self.ledger_directive_sent):
                self.ledger_directive_sent = True
                messages.append({"role": "system", "content":
                    "LEDGER DIRECTIVE: it is turn "
                    f"{turn} and no constraint ledger is registered. "
                    "Your NEXT tool call must be constraint_ledger: "
                    "action=register with every hard constraint in the "
                    "instruction (id, description, type, source), or "
                    "action=declare_none only if there truly are none. "
                    "From turn 10, exec/read_file/mcp_call are blocked "
                    "until the ledger exists. Unregistered broken "
                    "constraints cap the score; unknown is NOT a pass."})
                await self.bridge.log(
                    f"ledger directive injected at turn {turn}")
            if (turn >= 8 and self.write_calls == 0
                    and not self.early_write_directive_sent
                    and not await self.refresh_disk_writes()):
                self.early_write_directive_sent = True
                paths = sorted(set(self._PATH_RE.findall(instruction)))
                path_hint = (" Exact deliverable path(s) named in the "
                             f"instruction: {paths}." if paths else
                             " Use the exact deliverable paths from the "
                             "instruction.")
                messages.append({"role": "system", "content":
                    "EARLY-WRITE DIRECTIVE: it is turn "
                    f"{turn} and you have produced ZERO deliverable files "
                    "(skeleton placeholders, /tmp files and helper "
                    "scripts do not count). Stop exploring/planning. "
                    "Your NEXT tool call must fill/replace a deliverable "
                    "file with real content NOW — structured partial "
                    "content (headings, tables, known values, TODO "
                    "markers) is enough." + path_hint +
                    " Only deliverable files are graded. From turn 14, "
                    "exec/read_file/mcp_call are blocked until the first "
                    "deliverable write happens. Write incrementally "
                    "after each calculation."})
                await self.bridge.log(
                    f"early-write directive injected at turn {turn}")
            if await self.refresh_production() and \
                    self.production_stage not in \
                    self.production_directives_sent:
                stage = self.production_stage
                self.production_directives_sent.add(stage)
                self.production_directive_sent = True
                when = ("50% of the budget (or turn 50)"
                        if stage >= 2 else
                        "25% of the budget (or turn 25)")
                messages.append({"role": "system", "content":
                    f"PRODUCTION DIRECTIVE (stage {stage}): {when} "
                    f"reached with only {self.real_content_bytes} bytes "
                    "of real deliverable content (need >"
                    f"{self.production_threshold()}); unchanged "
                    "skeleton(s): "
                    f"{getattr(self, '_unchanged_skeleton', [])}. "
                    "STOP research. Write complete draft deliverables "
                    "NOW from knowledge — full structure, stated "
                    "assumptions, best-estimate values — then refine "
                    "after. exec/read_file/mcp_call are blocked except "
                    "production exec generating deliverables (reference "
                    "output/ or a deliverable filename) until real "
                    "content exceeds the threshold. A complete draft "
                    "scores; a skeleton zip scores zero."})
                await self.bridge.log(
                    f"production directive stage {stage} injected at "
                    f"turn {turn} real_bytes={self.real_content_bytes}")
            messages = self.shrink_context(messages)
            chat_task = asyncio.create_task(self.model.chat(messages, TOOLS))
            cancel_task = asyncio.create_task(self.bridge.cancelled.wait())
            done_set, _ = await asyncio.wait(
                {chat_task, cancel_task}, return_when=asyncio.FIRST_COMPLETED)
            if cancel_task in done_set and self.bridge.cancelled.is_set():
                chat_task.cancel()
                raise Cancelled("cancelled during model call")
            cancel_task.cancel()
            reply = chat_task.result()  # may raise -> handled by caller
            await self.bridge.usage(self.model.model, reply.get("usage"))
            usage = reply.get("usage") or {}
            self.total_tokens += int(usage.get("prompt_tokens") or 0) \
                + int(usage.get("completion_tokens") or 0)
            content = reply.get("content") or ""
            if content.strip():
                self.last_content = content.strip()
            calls = reply.get("tool_calls") or []
            assistant_msg = {"role": "assistant", "content": content or None}
            if calls:
                assistant_msg["tool_calls"] = calls
            messages.append(assistant_msg)
            if not calls:
                nudges += 1
                if self.phase == "verify" or nudges > 3:
                    await self.flush_package("flush")
                    return self.summary(content)
                messages.append({"role": "user", "content":
                    "Continue with tools. If deliverables are complete and "
                    "verified, call finish with the summary."})
                continue
            nudges = 0
            for call in calls:
                fn = call.get("function") or {}
                name = fn.get("name") or ""
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                    if not isinstance(args, dict):
                        args = {"value": args}
                except Exception:
                    args = {}
                    result = ("ERROR: tool arguments were not valid JSON. "
                              "Retry with valid JSON arguments.")
                    messages.append({"role": "tool", "tool_call_id": call["id"],
                                     "content": result})
                    continue
                if name == "finish":
                    blocking = self.blocking_constraints()
                    if self.verify_gate and self.phase != "verify" \
                            and self.finish_refusals < 2 \
                            and self.refusal_allowed():
                        self.finish_refusals += 1
                        self.note_refusal()
                        self.phase = "verify"
                        result = ("Finish refused: mandatory VERIFY phase first. "
                                  "Re-read deliverables from disk, check key "
                                  "numbers independently, audit the constraint "
                                  "ledger and update every status with evidence, "
                                  "fix failures, then call finish again "
                                  "with summary and deliverables (exact paths).\n"
                                  + self.ledger_summary())
                    elif self.verify_gate and not self.ledger \
                            and not self.no_constraints_declared \
                            and self.no_constraint_nudges < 1 \
                            and self.refusal_allowed():
                        # Bounded one-time nudge: register, or declare none.
                        self.no_constraint_nudges += 1
                        self.note_refusal()
                        self.phase = "verify"
                        result = ("Finish refused: no hard constraints are "
                                  "registered in the ledger. Register every "
                                  "hard constraint with constraint_ledger "
                                  "(action=register), verify each, and update "
                                  "statuses with evidence — or, only if the "
                                  "task truly has no hard constraints, call "
                                  "constraint_ledger action=declare_none. "
                                  "Then call finish again.")
                    elif self.verify_gate and blocking \
                            and self.ledger_refusals < self.max_ledger_refusals \
                            and self.refusal_allowed():
                        # Deterministic assertion: unknown != PASS. Bounded
                        # refusals + near-deadline escape below guarantee a
                        # partial deliverable still flushes.
                        self.ledger_refusals += 1
                        self.note_refusal()
                        self.phase = "verify"
                        detail = "; ".join(
                            f"{cid} [{c.get('status', 'unknown')}] "
                            f"{c.get('description', '')}"
                            for cid, c in blocking)
                        result = ("Finish refused: deterministic constraint "
                                  "assertion FAILED — these hard constraints "
                                  "are not verified pass (unknown is NOT a "
                                  f"pass): {detail}. Verify/fix each one and "
                                  "update the ledger with evidence "
                                  "(constraint_ledger action=update), then "
                                  "call finish again.")
                    else:
                        if blocking:
                            await self.bridge.log(
                                "finish proceeding despite blocking ledger "
                                f"constraints (bounded/deadline escape): "
                                f"{[cid for cid, _ in blocking]}")
                        pkg = await self.auto_package("finish")
                        ph_total, ph_detail = (0, "")
                        if self.verify_gate:
                            ph_total, ph_detail = \
                                await self.placeholder_scan(args)
                        if ph_total > 0 and self.placeholder_refusals \
                                < self.max_placeholder_refusals \
                                and self.refusal_allowed():
                            # Bounded refusals + near-deadline escape
                            # below guarantee partial deliverable flushes.
                            self.placeholder_refusals += 1
                            self.note_refusal()
                            self.phase = "verify"
                            result = (
                                "Finish refused: placeholder scan FAILED "
                                f"— {ph_total} placeholder(s) "
                                "(TBD/TODO/placeholder/XXX/lorem/SKELETON) "
                                f"in deliverables: {ph_detail}. Replace "
                                "every placeholder with computed values "
                                "(every constraint: numeric value + limit "
                                "+ verdict; the register is graded), "
                                "verify from disk, then call finish again.")
                            messages.append(
                                {"role": "tool", "tool_call_id": call["id"],
                                 "content": result})
                            continue
                        if ph_total > 0:
                            await self.bridge.log(
                                "finish proceeding despite placeholders "
                                f"(bounded/deadline escape): {ph_detail}")
                        cl_problems, cl_detail = ([], "")
                        if self.verify_gate:
                            cl_problems, cl_detail = \
                                await self.checklist_scan(args)
                        if cl_problems and self.checklist_refusals \
                                < self.max_checklist_refusals \
                                and self.refusal_allowed():
                            # Bounded refusals + near-deadline escape
                            # below guarantee partial deliverable flushes.
                            self.checklist_refusals += 1
                            self.note_refusal()
                            self.phase = "verify"
                            result = (
                                "Finish refused: binding checklist FAILED "
                                f"— {cl_detail}. Every checklist ID must "
                                "appear in the constraint register file "
                                "with numeric value + limit + verdict, "
                                "and every named CSV/table must contain "
                                "real data rows (not headers only). Fix "
                                "from disk, then call finish again.\n"
                                + self.checklist_text())
                            messages.append(
                                {"role": "tool", "tool_call_id": call["id"],
                                 "content": result})
                            continue
                        if cl_problems:
                            await self.bridge.log(
                                "finish proceeding despite checklist "
                                f"(bounded/deadline escape): {cl_detail}")
                        ok, detail = await self.check_deliverables(args)
                        if pkg:
                            detail = pkg + "; " + detail
                        # Second empty-claim finish = model confirms MCP-only
                        # deliverable; accept rather than loop forever.
                        if not ok and "no deliverable files claimed" in detail \
                                and self.checker_refusals >= 1:
                            ok = True
                            detail = "no file deliverables (MCP-only confirmed)"
                        v12_problems, v12_detail = ([], "")
                        if ok and self.verify_gate:
                            v12_problems, v12_detail = \
                                await self.v12_scan(args)
                            for warn in self.v12_warnings:
                                await self.bridge.log(
                                    f"v13 warn-only: {warn}")
                        v12_empty = any(p.startswith("empty submission")
                                        for p in v12_problems)
                        if v12_problems and self.v12_refusals \
                                < self.max_v12_refusals \
                                and self.refusal_allowed(empty=v12_empty):
                            # Bounded refusals + v13 global budget /
                            # elapsed escape guarantee partial flush.
                            self.v12_refusals += 1
                            self.note_refusal()
                            for p in self._last_named_missing:
                                self.named_refusals[p] = \
                                    self.named_refusals.get(p, 0) + 1
                            self.phase = "verify"
                            result = (
                                "Finish refused: v12 gate FAILED — "
                                f"{v12_detail}. Fix every item, verify "
                                "from disk / in the system of record, "
                                "then call finish again.")
                            messages.append(
                                {"role": "tool", "tool_call_id": call["id"],
                                 "content": result})
                            continue
                        if v12_problems:
                            await self.bridge.log(
                                "finish proceeding despite v12 gate "
                                f"(bounded/deadline escape): {v12_detail}")
                        if ok or self.remaining() <= 60 \
                                or not self.refusal_allowed():
                            # v13: global budget exhausted / past 70%
                            # elapsed -> accept best-effort, no loop.
                            if not ok:
                                await self.bridge.log(
                                    "finish accepted best-effort despite "
                                    f"checker (v13 budget/escape, "
                                    f"refusals={self.total_refusals}/"
                                    f"{self.max_total_refusals}, elapsed="
                                    f"{self.elapsed_frac():.2f}): {detail}")
                            await self.bridge.log(f"finish accepted: {detail}")
                            return self.summary(
                                (args.get("summary") or content)
                                + f"\n\n[Deterministic check: {detail}]")
                        self.checker_refusals += 1
                        self.note_refusal()
                        self.phase = "verify"
                        result = ("Finish refused: deterministic deliverable "
                                  f"check FAILED — {detail}")
                else:
                    self.tool_calls += 1
                    if (name in ("exec", "read_file", "mcp_call")
                            and self.current_turn >= 14
                            and self.write_calls == 0
                            and not self.disk_write_seen):
                        await self.refresh_disk_writes()
                    prod_block = self.production_block(name, args)
                    if prod_block is not None:
                        blocked = prod_block
                    elif self.production_active and name == "exec":
                        # Production-allowed generating exec bypasses the
                        # ledger/early-write blocks (it IS production).
                        blocked = self.circuit_check(name, args)
                    elif self.ledger_block(name) is not None:
                        blocked = self.ledger_block(name)
                    else:
                        blocked = self.early_write_block(name) \
                            or self.circuit_check(name, args)
                    if blocked is not None:
                        result = blocked
                    else:
                        try:
                            result = await self.run_tool(name, args)
                        except Cancelled:
                            raise
                        except Exception as exc:
                            result = f"tool error: {type(exc).__name__}: {exc}"
                        result = self.circuit_record(name, args, result)
                messages.append({"role": "tool", "tool_call_id": call["id"],
                                 "content": result})
        await self.flush_package("timeout/budget flush")
        return self.summary(self.last_content)

    def summary(self, text):
        files = ", ".join(self.files_written) or "(none recorded)"
        base = (text or "").strip() or "Task ended; see deliverable files."
        if "Files written" not in base:
            base += f"\n\nFiles written: {files}"
        if self.skeleton_paths and not self.deliverable_written:
            base += (f"\n\nSkeleton placeholders only (unfilled): "
                     f"{', '.join(self.skeleton_paths)}")
        if self.package_detail and self.package_detail not in base:
            base += f"\n\n[Deterministic packaging: {self.package_detail}]"
        if "Constraint ledger:" not in base:
            base += f"\n\n{self.ledger_summary()}"
        return base


async def session(ws):
    bridge = None
    agent = None
    try:
        raw = await asyncio.wait_for(ws.recv(), timeout=120)
        task = json.loads(raw)
        bridge = Bridge(ws)  # reader starts only after task frame is consumed
        if task.get("type") != "task":
            await bridge.error(f"expected task message, got {task.get('type')}")
            return
        agent = Agent(bridge, task)
        await bridge.log(f"harness start: model={agent.model.model} "
                         f"workdir={agent.workdir}")
        summary = await agent.run()
        await bridge.done(summary)
    except Cancelled:
        try:
            if bridge is None: return
            if agent is not None:
                await agent.flush_package("cancel", timeout=6)
            files = ", ".join(agent.files_written) if agent else "(unknown)"
            await bridge.done(
                "Task cancelled by evaluator; deliverables written so far are "
                f"in the container. Files written: {files}. "
                f"Last progress: {(agent.last_content[:2000] if agent else '')}"
                + (f"\n\n{agent.ledger_summary()}" if agent else ""))
        except Exception:
            pass
    except Exception as exc:
        traceback.print_exc(file=sys.stderr)
        try:
            if bridge is None: return
            if agent is not None:
                await agent.flush_package("error")
            files = ", ".join(agent.files_written) if agent else "(none)"
            await bridge.done(
                f"Harness stopped on error ({type(exc).__name__}: {exc}). "
                f"Deliverables written before the error remain in the container. "
                f"Files written: {files}"
                + (f"\n\n{agent.ledger_summary()}" if agent else ""))
        except Exception:
            pass
    finally:
        if bridge is not None:
            bridge.close()


async def main():
    port = env_int("PORT", 8765)
    async with websockets.serve(session, "0.0.0.0", port,
                                max_size=MAX_FRAME, ping_interval=None):
        print(f"klipaura-harness listening on 0.0.0.0:{port}", flush=True)
        await asyncio.Future()


if __name__ == "__main__":
    asyncio.run(main())
