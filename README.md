# klipaura-plan-verify

Agent harness for *Physical-Engineering's Last Exam* (Kaggle / Google),
written from scratch against the documented protocol v1.

## Design

Scoring caps any task at 0.4 if a hard constraint breaks, so the harness is
built around an explicit constraint checklist and a mandatory verify gate:

1. **Recon** — deterministic workdir listing + MCP tool discovery
   (initialize → tools/list, paginated) before the first model call.
2. **Plan** — model states deliverable files/paths and the calculation
   approach, and registers every hard constraint in the **constraint
   ledger** (`constraint_ledger` tool: `register` with id/description/
   type/source, `update` with status + evidence, `declare_none`, `list`).
3. **Execute** — tool loop over the evaluator bridge (`exec`, `read_file`,
   `write_file`, MCP `tools/call` via `http` frames). Calculations are done
   by Python scripts in the task container, never mental arithmetic. A
   **circuit breaker** hashes tool name + canonical args + error tail: the
   same failure twice trips it, identical retries are blocked with a pivot
   instruction (different calls are never blocked; a successful
   `write_file` resets it, since state changed).
4. **Verify** — `finish` is refused until the verify phase: deliverables are
   re-read from disk, key numbers independently checked, every ledger
   constraint audited and updated with evidence, failures fixed. The last
   ~22% of the time budget is reserved for this phase. Once all hard
   constraints pass in verify, the model is prompted to finish immediately
   (early exit, no polish).
5. **Finish** — before accepting `finish`, two deterministic assertions run:
   (a) the **ledger assertion** refuses while any hard constraint is
   `unknown`/`fail`/`blocked` (unknown ≠ PASS), listing the exact blockers;
   if none were registered, one bounded refusal requires registration or an
   explicit `declare_none`. Refusals are bounded
   (`HARNESS_MAX_LEDGER_REFUSALS`, default 3) and a near-deadline escape
   always flushes a partial deliverable. (b) the **deliverable checker**
   stats every claimed deliverable (explicit `deliverables` list ∪ files
   written ∪ paths parsed from the summary) in the task container and
   refuses, with detail, if any claimed file is missing or empty. The
   model's claim is never trusted. The ledger summary is included in the
   `done` frame (including cancel/error flushes).

## Robustness

- Streaming Chat Completions with retry/backoff on 429/5xx/timeouts;
  partial streams discarded; `max_tokens` auto-halves on 400.
- Claude prompt-cache breakpoints on system + newest message.
- Malformed tool arguments, unknown tools, and tool errors are returned to
  the model as tool results — they never crash the server.
- Evaluator `cancel` (even mid-model-call) produces an immediate `done`
  with the best summary so far; any unexpected exception also ends with
  `done` so written deliverables are still graded.
- Time budgeting from `limits.agent_timeout_sec`; context shrinking of old
  tool results; usage frames reported per model call; frames capped well
  under 16 MiB (chunked writes); `ping_interval=None`.

## Configuration

Model endpoint comes only from environment (`MODEL_BASE_URL`,
`MODEL_API_KEY`, `MODEL_NAME`; `OPENAI_*` fallback). No keys in the repo.
Optional: `HARNESS_MAX_TURNS` (220), `HARNESS_MAX_TOKENS`,
`HARNESS_REASONING_EFFORT`, `HARNESS_VERIFY_FRACTION` (0.22),
`HARNESS_MAX_TOTAL_TOKENS` (30M cumulative, 0 disables),
`HARNESS_MAX_TOOL_CALLS` (1000, 0 disables) — budget ceilings warn once,
allow grace turns to flush a partial deliverable, then stop;
`HARNESS_MAX_LEDGER_REFUSALS` (3).

**Ablation switch:** `HARNESS_VERIFY_GATE=off` disables the mandatory
verify-phase and ledger pre-finish refusals (for the 27 Dec ablation runs)
while keeping the deterministic deliverable checker. Default is **on**, and
`submission.yaml` deliberately does not set it — the submitted harness
always runs gate-on.

## Tests

`tests/smoke_test.py` runs the harness against a mock evaluator and a
scripted mock model (zero credits): happy path incl. verify gate and
deterministic checker, cancel-during-model-call, mock MCP server
(initialize, tools/list pagination, tools/call success via SSE + error
handling), checker refusal of missing/empty claimed deliverables,
constraint-ledger unknown-blocks/pass-allows, circuit-breaker trip and
blocked identical retry, and the `HARNESS_VERIFY_GATE=off` ablation path.
