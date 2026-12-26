#!/usr/bin/env python3
"""Smoke tests: mock evaluator + scripted mock model, zero credits.

Test 1 happy path: recon -> exec -> write -> finish refused (verify gate)
  -> read verify -> finish (deterministic checker exec) -> done.
Test 2 cancel during slow model call -> done frame.
Test 3 MCP: mock MCP server via evaluator http handling — initialize,
  notifications/initialized, tools/list pagination (2 pages), tools/call
  success (SSE reply) + tools/call error handled gracefully.
Test 4 deterministic checker: finish claiming missing + empty files is
  refused with detail; model fixes files; finish accepted.
Test 5 constraint ledger: registered hard constraint left unknown blocks
  finish (unknown != PASS) with exact list; pass+evidence allows finish;
  ledger summary lands in the done frame.
Test 6 circuit breaker: identical failing exec twice trips the breaker;
  third identical call is blocked without reaching the evaluator; a
  different call still runs.
Test 8 early-write: model that never writes gets directive at turn 8,
  exploration blocked at turn 14, then writes and finishes.
Test 9 exec-write: deliverable created via exec (not write_file) must
  not trigger the early-write directive or block.
Test 10 v5: /tmp helper scripts do not satisfy the early-write gate;
  deterministic skeleton created (csv header + design_basis JSON stub);
  production gate at turn 40 blocks reads/non-generating exec until
  skeletons are filled.
Test 7 ablation: HARNESS_VERIFY_GATE=off allows immediate finish (no
  verify/ledger refusal) while the deterministic checker still runs.
Test 18 v12: named deliverable missing + unconfirmed system actions
  (work package/journal) + unrun crashing solution.py refuse finish;
  self-run fix + named file + SYS ledger confirmations allow finish.
Test 19 v12 empty submission: skeleton-only deliverable refused as
  empty (0 real bytes) after placeholder refusals are exhausted.
Test 20 v13: system action with NO matching MCP tool is warn-only;
  named deliverable accepted after 2 refusals for the same file.
Test 21 v13 global refusal budget: cap 2 across gates, then finish
  accepted best-effort despite placeholder/empty problems.
Test 22 v13 elapsed escape: past escape fraction, placeholder finish
  accepted with no refusal.
Test 23 v13 elapsed escape exception: empty submission still refused
  past escape fraction, then real content accepted.
"""
import asyncio
import base64
import json
import os
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import websockets

HARNESS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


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


SCRIPT1 = [
    ("exec", {"command": "cat input.txt"}, "Plan: deliverable report.md; constraint: load >= 10 kN."),
    ("exec", {"command": "python3 -c \"print(6*2)\""}, "Calculating."),
    ("write_file", {"path": "report.md",
                    "content": "# Report\nDesign load = 12 kN (>= 10 kN required). OK.\n"},
     "Writing deliverable."),
    ("finish", {"summary": "Wrote report.md", "deliverables": ["report.md"]}, "Done early."),
    ("read_file", {"path": "report.md"}, "Verifying from disk."),
    ("finish", {"summary": "Deliverable: report.md with design load 12 kN, "
                            "verified against >=10 kN constraint.",
                "deliverables": ["report.md"]}, "Verified."),
]

SCRIPT_MCP = [
    ("mcp_call", {"server": "apps", "tool": "get_load", "arguments": {}},
     "Plan: query MCP app for required load; deliverable report.md."),
    ("mcp_call", {"server": "apps", "tool": "explode", "arguments": {}},
     "Trying second MCP tool."),
    ("exec", {"command": "python3 -c \"print(15*1.2)\""}, "MCP error noted; calculating with safety factor."),
    ("write_file", {"path": "report.md",
                    "content": "# Report\nRequired 15 kN (MCP), design load = 18 kN. OK.\n"},
     "Writing deliverable."),
    ("finish", {"summary": "Wrote report.md", "deliverables": ["report.md"]}, "Done early."),
    ("read_file", {"path": "report.md"}, "Verifying from disk."),
    ("finish", {"summary": "Deliverable: report.md, design load 18 kN vs 15 kN required via MCP.",
                "deliverables": ["report.md"]}, "Verified."),
]

SCRIPT_CHECKER = [
    ("exec", {"command": "rm -f calc.xlsx"},
     "Removing skeleton calc.xlsx (checker scenario)."),
    ("constraint_ledger", {"action": "declare_none"},
     "Plan: no hard constraints beyond producing the three files."),
    ("write_file", {"path": "report.md", "content": "# Report\nLoad 12 kN.\n"},
     "Plan: deliverables report.md, calc.xlsx, notes.txt."),
    ("write_file", {"path": "notes.txt", "content": ""}, "Writing notes (empty)."),
    ("finish", {"summary": "All done", "deliverables": ["report.md"]}, "Done early."),
    ("read_file", {"path": "report.md"}, "Verifying."),
    ("finish", {"summary": "Deliverables: report.md, calc.xlsx, notes.txt",
                "deliverables": ["report.md", "calc.xlsx", "notes.txt"]},
     "Claiming all three."),
    ("write_file", {"path": "calc.xlsx", "content": "fake-xlsx-bytes"},
     "Checker refused; creating missing calc.xlsx."),
    ("write_file", {"path": "notes.txt", "content": "Assumptions documented.\n"},
     "Filling empty notes.txt."),
    ("finish", {"summary": "Deliverables: report.md, calc.xlsx, notes.txt — all verified.",
                "deliverables": ["report.md", "calc.xlsx", "notes.txt"]},
     "Fixed; finishing."),
]


SCRIPT_LEDGER = [
    ("constraint_ledger",
     {"action": "register", "constraints": [
         {"id": "C1", "description": "design load >= 10 kN",
          "type": "hard", "source": "instruction"}]},
     "Plan: deliverable report.md; registering hard constraint C1."),
    ("write_file", {"path": "report.md",
                    "content": "# Report\nDesign load = 12 kN (>= 10 kN). OK.\n"},
     "Writing deliverable."),
    ("finish", {"summary": "Wrote report.md", "deliverables": ["report.md"]},
     "Done early."),
    ("read_file", {"path": "report.md"}, "Verifying from disk."),
    ("finish", {"summary": "Deliverable: report.md, load 12 kN.",
                "deliverables": ["report.md"]},
     "Finishing with C1 still unknown (must be refused)."),
    ("constraint_ledger",
     {"action": "update", "id": "C1", "status": "pass",
      "evidence": "report.md states 12 kN >= 10 kN required"},
     "Ledger refused; recording verified pass with evidence."),
    ("finish", {"summary": "Deliverable: report.md, load 12 kN, C1 verified.",
                "deliverables": ["report.md"]}, "Verified; finishing."),
]

_FAIL_CMD = "python3 -c \"import sys; sys.stderr.write('boom'); sys.exit(3)\""
SCRIPT_CIRCUIT = [
    ("exec", {"command": _FAIL_CMD}, "Plan: run calc; deliverable report.md."),
    ("exec", {"command": _FAIL_CMD}, "Retrying identical failing command."),
    ("exec", {"command": _FAIL_CMD},
     "Third identical call (must be blocked by circuit breaker)."),
    ("exec", {"command": "python3 -c \"print(6*2)\""},
     "Pivoting to a different command."),
    ("write_file", {"path": "report.md",
                    "content": "# Report\nDesign load = 12 kN. OK.\n"},
     "Writing deliverable."),
    ("finish", {"summary": "Wrote report.md", "deliverables": ["report.md"]},
     "Done early."),
    ("read_file", {"path": "report.md"}, "Verifying from disk."),
    ("finish", {"summary": "Deliverable: report.md, load 12 kN.",
                "deliverables": ["report.md"]}, "Verified."),
    # repeat of last entry absorbs the one-time no-constraints nudge
]

SCRIPT_ABLATION = [
    ("write_file", {"path": "report.md",
                    "content": "# Report\nDesign load = 12 kN. OK.\n"},
     "Plan: deliverable report.md; ablation run, finishing immediately."),
    ("finish", {"summary": "Deliverable: report.md, load 12 kN.",
                "deliverables": ["report.md"]}, "Early finish (ablation)."),
]


SCRIPT_EARLY_WRITE = (
    [("constraint_ledger", {"action": "declare_none"},
      "No hard constraints; exploring first.")]
    + [("exec", {"command": f"echo recon-{i}"}, f"Exploring {i}.")
       for i in range(15)]  # turns 1-15; turn-15 exec must be blocked
    + [
        ("write_file", {"path": "report.md",
                        "content": "# Report\nDesign load = 12 kN.\n"},
         "Writing skeleton/deliverable now."),
        ("finish", {"summary": "Wrote report.md", "deliverables": ["report.md"]},
         "Done early."),
        ("read_file", {"path": "report.md"}, "Verifying from disk."),
        ("finish", {"summary": "Deliverable: report.md, load 12 kN.",
                    "deliverables": ["report.md"]}, "Verified."),
    ]
)


SCRIPT_EXEC_WRITE = (
    [("constraint_ledger", {"action": "declare_none"},
      "No hard constraints beyond the deliverable.")]
    + [("exec", {"command": "printf '# Report\\nDesign load = 12 kN.\\n' "
                           "> report.md"},
      "Plan: deliverable report.md, written via exec script.")]
    + [("exec", {"command": f"echo calc-{i}"}, f"Calculating {i}.")
       for i in range(15)]  # turns 1-15, past directive/block thresholds
    + [
        ("constraint_ledger", {"action": "declare_none"},
         "No hard constraints beyond the deliverable."),
        ("finish", {"summary": "Wrote report.md", "deliverables": ["report.md"]},
         "Done early."),
        ("read_file", {"path": "report.md"}, "Verifying from disk."),
        ("finish", {"summary": "Deliverable: report.md, load 12 kN.",
                    "deliverables": ["report.md"]}, "Verified."),
    ]
)

SCRIPT_V5 = (
    [("write_file", {"path": "/tmp/read_schedule.py",
                     "content": "# helper reader\n"},
      "Plan: read specs first with a helper script.")]
    + [("write_file", {"path": f"/tmp/helper_{i}.py",
                       "content": "# helper\n"},
        f"Still exploring via helpers {i}.") for i in range(39)]
    # turn 40: production gate must block this read
    + [("read_file", {"path": "spec.txt"}, "Reading spec again."),
       ("exec", {"command": "cat spec.txt"}, "Exec-reading spec."),
       ("exec", {"command": "cat output/wire_schedule.csv "
                            "output/design_basis.md"},
        "Inspecting skeleton deliverables."),
       ("write_file", {"path": "output/wire_schedule.csv",
                       "content": "circuit_id,load_kw\nC1,12\n"},
        "Filling wire schedule."),
       ("write_file", {"path": "output/design_basis.md",
                       "content": "# Design basis\nLoad 12 kW.\n\n"
                                  "```json\n{\"load_kw\": 12}\n```\n"},
        "Filling design basis."),
       ("exec", {"command": "python3 -m zipfile -c output/submission.zip "
                            "output/wire_schedule.csv "
                            "output/design_basis.md"},
        "Packaging submission.zip."),
       ("constraint_ledger", {"action": "declare_none"},
        "No hard constraints beyond the package."),
       ("finish", {"summary": "Package output/submission.zip written.",
                   "deliverables": ["output/submission.zip"]},
        "Done early."),
       ("read_file", {"path": "output/design_basis.md"},
        "Verifying from disk."),
       ("finish", {"summary": "Deliverable: output/submission.zip with "
                             "wire_schedule.csv and design_basis.md.",
                   "deliverables": ["output/submission.zip"]},
        "Verified.")]
)


SCRIPT_V6_PACKAGE = [
    ("constraint_ledger",
     {"action": "register", "constraints": [
         {"id": "C1", "description": "design load >= 10 kN",
          "type": "hard", "source": "instruction"}]},
     "Plan: output/submission.zip with report.md and data.csv."),
    ("write_file", {"path": "output/report.md",
                    "content": "# Report\nDesign load = 12 kN (>= 10 kN).\n"},
     "Writing real report."),
    ("write_file", {"path": "output/data.csv",
                    "content": "item,load_kn\nbeam,12\ncolumn,9\n"},
     "Writing real data."),
    ("finish", {"summary": "Package output/submission.zip ready.",
                "deliverables": ["output/submission.zip"]},
     "Done early (skeleton zip still empty)."),
    ("read_file", {"path": "output/report.md"}, "Verifying from disk."),
    ("constraint_ledger",
     {"action": "update", "id": "C1", "status": "pass",
      "evidence": "output/report.md states 12 kN >= 10 kN required"},
     "Ledger verified."),
    ("finish", {"summary": "Deliverable: output/submission.zip with "
                           "report.md and data.csv, load 12 kN.",
                "deliverables": ["output/submission.zip"]},
     "Verified; harness must auto-package."),
]

SCRIPT_LEDGER_BLOCK = (
    [("exec", {"command": f"echo explore-{i}"}, f"Exploring {i}.")
     for i in range(12)]  # turns 0-11; turns 10-11 ledger-blocked
    + [
        ("constraint_ledger",
         {"action": "register", "constraints": [
             {"id": "C1", "description": "design load >= 10 kN",
              "type": "hard", "source": "instruction"}]},
         "Registering ledger after block."),
        ("exec", {"command": "echo after-ledger"}, "Exploration unblocked."),
        ("write_file", {"path": "report.md",
                        "content": "# Report\nDesign load = 12 kN.\n"},
         "Writing deliverable."),
        ("finish", {"summary": "Wrote report.md",
                    "deliverables": ["report.md"]}, "Done early."),
        ("read_file", {"path": "report.md"}, "Verifying from disk."),
        ("constraint_ledger",
         {"action": "update", "id": "C1", "status": "pass",
          "evidence": "report.md states 12 kN >= 10 kN required"},
         "Ledger verified."),
        ("finish", {"summary": "Deliverable: report.md, load 12 kN.",
                    "deliverables": ["report.md"]}, "Verified."),
    ]
)


SCRIPT_V7 = [
    ("constraint_ledger",
     {"action": "register", "constraints": [
         {"id": "C1", "description": "design load >= 10 kN",
          "type": "hard", "source": "instruction"}]},
     "Plan: output/submission.zip with report.md and data.csv."),
    ("write_file", {"path": "output/report.md", "content": "small\n"},
     "Writing small disk report."),
    ("exec", {"command": "python3 -c \"import zipfile; z=zipfile.ZipFile('output/submission.zip','w'); z.writestr('report.md','# Report\\nDesign load = 12 kN.\\n'+'detail '*200); z.writestr('data.csv','item,load_kn\\nbeam,12\\n'+'row,1\\n'*100); z.close()\""},
     "Building real zip myself."),
    ("finish", {"summary": "Package output/submission.zip ready.",
                "deliverables": ["output/submission.zip"]}, "Done early."),
    ("read_file", {"path": "output/report.md"}, "Verifying."),
    ("constraint_ledger",
     {"action": "update", "id": "C1", "status": "pass",
      "evidence": "zip report states 12 kN >= 10 kN"},
     "Ledger verified."),
    ("finish", {"summary": "Deliverable: output/submission.zip, load 12 kN.",
                "deliverables": ["output/submission.zip"]},
     "Verified; real zip must be preserved."),
]


SCRIPT_V8 = (
    [("constraint_ledger", {"action": "declare_none"},
      "Plan: output/report.md and output/data.csv.")]
    + [("write_file", {"path": f"/tmp/helper_{i}.py",
                       "content": "# helper\n"},
        f"Researching via helpers {i}.") for i in range(24)]  # turns 1-24
    # turn 25: stage-1 production deadline, zero real content
    + [("read_file", {"path": "input.txt"}, "Reading input again."),
       ("exec", {"command": "cat input.txt"}, "Exec-reading input."),
       ("write_file", {"path": "output/report.md",
                       "content": "# Report\nDesign load = 12 kN.\n"
                                  + "detail " * 400},
        "Writing complete draft report (>2KB)."),
       ("read_file", {"path": "input.txt"}, "Unblocked read.")]
    + [("write_file", {"path": f"/tmp/helper_b{i}.py",
                       "content": "# helper\n"},
        f"More research {i}.") for i in range(21)]  # turns 29-49
    # turn 50: stage-2 escalation, real content ~2.8KB <= 10KB
    + [("read_file", {"path": "input.txt"}, "Reading input yet again."),
       ("write_file", {"path": "output/data.csv",
                       "content": "item,load_kn\n" + "beam,12\n" * 1200},
        "Writing data.csv (total real content >10KB)."),
       ("read_file", {"path": "input.txt"}, "Unblocked again."),
       ("finish", {"summary": "Drafts written.",
                   "deliverables": ["output/report.md", "output/data.csv"]},
        "Done early."),
       ("read_file", {"path": "output/report.md"}, "Verifying."),
       ("finish", {"summary": "Deliverables: output/report.md and "
                             "output/data.csv, load 12 kN.",
                   "deliverables": ["output/report.md", "output/data.csv"]},
        "Verified.")]
)


SCRIPT_V10 = [
    ("constraint_ledger",
     {"action": "register", "constraints": [
         {"id": "C1", "description": "design load TBD",
          "type": "hard", "source": "instruction"}]},
     "Plan: report.md; registering placeholder constraint (must reject)."),
    ("constraint_ledger",
     {"action": "register", "constraints": [
         {"id": "C1", "description": "design load >= 10 kN",
          "type": "hard", "source": "instruction", "limit": ">= 10 kN"}]},
     "Registering C1 with numeric limit."),
    ("write_file", {"path": "report.md",
                    "content": "# Report\nConstraint register: C1 value TBD "
                               "limit 10 kN verdict TODO\n"},
     "Writing draft with placeholders."),
    ("finish", {"summary": "Wrote report.md", "deliverables": ["report.md"]},
     "Done early."),
    ("read_file", {"path": "report.md"}, "Verifying from disk."),
    ("constraint_ledger",
     {"action": "update", "id": "C1", "status": "pass",
      "evidence": "value TBD vs limit 10 kN"},
     "Placeholder verdict (must reject)."),
    ("constraint_ledger",
     {"action": "update", "id": "C1", "status": "pass",
      "value": "12.4 kN", "limit": ">= 10 kN", "verdict": "pass",
      "evidence": "report calc: 12.4 kN >= 10 kN required"},
     "Computed verdict with numbers."),
    ("finish", {"summary": "Deliverable: report.md, load 12.4 kN.",
                "deliverables": ["report.md"]},
     "Finishing with placeholders in file (must refuse)."),
    ("write_file", {"path": "report.md",
                    "content": "# Report\nConstraint register: C1 value "
                               "12.4 kN limit >= 10 kN verdict pass\n"},
     "Replacing placeholders with computed values."),
    ("finish", {"summary": "Deliverable: report.md, load 12.4 kN, C1 pass.",
                "deliverables": ["report.md"]},
     "Verified; finishing."),
]


SCRIPT_V11 = [
    ("constraint_ledger", {"action": "declare_none"},
     "Plan: register + plan tables per binding checklist."),
    ("write_file", {"path": "output/constraint_register.csv",
                    "content": "id,value,limit,verdict\n"
                               "R06,12.4 kN,>= 10 kN,pass\n"
                               "C3,0.8,<= 1.0,pass\n"},
     "Writing register missing R12 and H2_wind."),
    ("write_file", {"path": "output/plan.csv",
                    "content": "item,qty\n"},
     "Writing header-only plan table."),
    ("finish", {"summary": "Wrote tables.",
                "deliverables": ["output/constraint_register.csv",
                                 "output/plan.csv"]},
     "Done early."),
    ("read_file", {"path": "output/constraint_register.csv"},
     "Verifying from disk."),
    ("finish", {"summary": "Deliverables: output/constraint_register.csv "
                           "and output/plan.csv.",
                "deliverables": ["output/constraint_register.csv",
                                 "output/plan.csv"]},
     "Finishing with missing IDs + empty table (must refuse)."),
    ("write_file", {"path": "output/constraint_register.csv",
                    "content": "id,value,limit,verdict\n"
                               "R06,12.4 kN,>= 10 kN,pass\n"
                               "R12,3.1 mm,<= 5 mm,pass\n"
                               "H2_wind,1.42 kPa,<= 1.50 kPa,pass\n"
                               "C3,0.8,<= 1.0,pass\n"},
     "Register now carries every binding ID with numbers."),
    ("write_file", {"path": "output/plan.csv",
                    "content": "item,qty\nbeam,4\ncolumn,6\nslab,2\n"},
     "Plan table now has data rows."),
    ("finish", {"summary": "Deliverables: output/constraint_register.csv "
                           "and output/plan.csv, all IDs registered.",
                "deliverables": ["output/constraint_register.csv",
                                 "output/plan.csv"]},
     "Verified; finishing."),
]


SCRIPT_V12 = [
    ("constraint_ledger", {"action": "declare_none"},
     "Plan: ALN-108.pdf + solution.py + system actions."),
    ("write_file", {"path": "output/solution.py",
                    "content": "load = 1.5 + 'kN'\nprint(load)\n"},
     "Writing solution.py (crashes: float + str, never run)."),
    ("write_file", {"path": "report.md",
                    "content": "# Report\nLoad 12 kN.\n"},
     "Writing an unnamed report instead of the named PDF."),
    ("finish", {"summary": "Wrote report.md", "deliverables": ["report.md"]},
     "Done early."),
    ("read_file", {"path": "report.md"}, "Verifying from disk."),
    ("finish", {"summary": "Deliverable: report.md, load 12 kN.",
                "deliverables": ["report.md"]},
     "Finishing without named PDF/system actions/self-run (must refuse)."),
    ("exec", {"command": "python3 output/solution.py"},
     "Self-running solution.py (crashes)."),
    ("write_file", {"path": "output/solution.py",
                    "content": "load = 1.5 + 2.5\nprint(load)\n"},
     "Fixing solution.py crash."),
    ("exec", {"command": "python3 output/solution.py"},
     "Self-running fixed solution.py (exit 0)."),
    ("write_file", {"path": "output/ALN-108.pdf",
                    "content": "%PDF-fake ALN-108 capacity response, "
                               "design load 12 kN verified.\n"},
     "Producing the named ALN-108.pdf."),
    ("constraint_ledger",
     {"action": "register", "constraints": [
         {"id": "SYS1", "description": "Close the OpenProject work package",
          "type": "system"},
         {"id": "SYS2", "description": "Add journal rows recording the decision",
          "type": "system"}]},
     "Registering system-of-record actions."),
    ("constraint_ledger",
     {"action": "update", "id": "SYS1", "status": "pass",
      "evidence": "mcp update_work_package -> work package 42 Closed"},
     "Confirming work package closed."),
    ("constraint_ledger",
     {"action": "update", "id": "SYS2", "status": "pass",
      "evidence": "mcp create_journal -> journal rows 7 and 8 created"},
     "Confirming journal rows added."),
    ("finish", {"summary": "Deliverables: output/ALN-108.pdf, "
                            "output/solution.py (self-run exit 0), "
                            "report.md; SYS1/SYS2 confirmed.",
                "deliverables": ["output/ALN-108.pdf",
                                 "output/solution.py", "report.md"]},
     "All v12 gates satisfied; finishing."),
]

SCRIPT_V12_EMPTY = [
    ("constraint_ledger", {"action": "declare_none"},
     "Plan: report.md only."),
    ("finish", {"summary": "Wrote report.md", "deliverables": ["report.md"]},
     "Done early (skeleton only)."),
    ("read_file", {"path": "report.md"}, "Verifying from disk."),
    ("finish", {"summary": "Deliverable: report.md.",
                "deliverables": ["report.md"]}, "Skeleton finish 1."),
    ("finish", {"summary": "Deliverable: report.md.",
                "deliverables": ["report.md"]}, "Skeleton finish 2."),
    ("finish", {"summary": "Deliverable: report.md.",
                "deliverables": ["report.md"]}, "Skeleton finish 3."),
    ("finish", {"summary": "Deliverable: report.md.",
                "deliverables": ["report.md"]},
     "Skeleton finish 4 (placeholder bound exhausted; v12 empty gate)."),
    ("write_file", {"path": "report.md",
                    "content": "# Report\nDesign load = 12 kN (>= 10 kN).\n"},
     "Writing real report content."),
    ("finish", {"summary": "Deliverable: report.md, load 12 kN.",
                "deliverables": ["report.md"]}, "Real content; finishing."),
]


SCRIPT_V13_NAMED_WARN = [
    ("constraint_ledger", {"action": "declare_none"},
     "Plan: report.md; named PDF + system action, no MCP tools."),
    ("write_file", {"path": "report.md",
                    "content": "# Report\nDesign load = 12 kN (>= 10 kN).\n"},
     "Writing real report, not the named PDF."),
    ("finish", {"summary": "Wrote report.md", "deliverables": ["report.md"]},
     "Done early."),
    ("read_file", {"path": "report.md"}, "Verifying from disk."),
    ("finish", {"summary": "Deliverable: report.md, load 12 kN.",
                "deliverables": ["report.md"]},
     "Named PDF missing: v12 refusal 1 (SYS warn-only)."),
    ("finish", {"summary": "Deliverable: report.md, load 12 kN.",
                "deliverables": ["report.md"]},
     "Named PDF still missing: v12 refusal 2."),
    ("finish", {"summary": "Deliverable: report.md, load 12 kN.",
                "deliverables": ["report.md"]},
     "Same named file refused twice: v13 accepts best-effort."),
]

SCRIPT_V13_BUDGET = [
    ("constraint_ledger", {"action": "declare_none"},
     "Plan: report.md only."),
    ("finish", {"summary": "Wrote report.md", "deliverables": ["report.md"]},
     "Done early (skeleton only): verify refusal = global 1."),
    ("read_file", {"path": "report.md"}, "Verifying from disk."),
    ("finish", {"summary": "Deliverable: report.md.",
                "deliverables": ["report.md"]},
     "Skeleton finish: placeholder refusal = global 2 (cap)."),
    ("finish", {"summary": "Deliverable: report.md.",
                "deliverables": ["report.md"]},
     "Budget exhausted: v13 accepts best-effort."),
]

SCRIPT_V13_ESCAPE = [
    ("constraint_ledger", {"action": "declare_none"},
     "Plan: report.md only."),
    ("write_file", {"path": "report.md",
                    "content": "# Report\nDesign load = TBD kN.\n"},
     "Writing report with placeholder."),
    ("finish", {"summary": "Deliverable: report.md.",
                "deliverables": ["report.md"]},
     "Past escape fraction: accepted, no refusal."),
]

SCRIPT_V13_ESCAPE_EMPTY = [
    ("constraint_ledger", {"action": "declare_none"},
     "Plan: report.md only."),
    ("finish", {"summary": "Deliverable: report.md.",
                "deliverables": ["report.md"]},
     "Skeleton only past escape: empty refusal still issued."),
    ("write_file", {"path": "report.md",
                    "content": "# Report\nDesign load = 12 kN (>= 10 kN).\n"},
     "Writing real report content."),
    ("finish", {"summary": "Deliverable: report.md, load 12 kN.",
                "deliverables": ["report.md"]},
     "Real content; finishing."),
]


class MockModel(BaseHTTPRequestHandler):
    script = SCRIPT1
    delay = 0
    counter = 0
    bodies = []
    req_headers = []
    lock = threading.Lock()

    def log_message(self, *a):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length)
        if type(self).delay:
            import time; time.sleep(type(self).delay)
        with type(self).lock:
            i = type(self).counter
            type(self).counter += 1
            type(self).bodies.append(raw.decode("utf-8", "replace"))
            type(self).req_headers.append(dict(self.headers))
        name, args, content = type(self).script[min(i, len(type(self).script) - 1)]
        body = sse_tool_call(f"call_{i}", name, args, content).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def start_model(script=SCRIPT1, delay=0):
    cls = type("M", (MockModel,), {"counter": 0, "delay": delay,
                                   "script": script, "bodies": [], "req_headers": [],
                                   "lock": threading.Lock()})
    server = ThreadingHTTPServer(("127.0.0.1", 0), cls)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, server.server_address[1], cls


def start_harness(model_port, harness_port, extra_env=None):
    env = {**os.environ, "PORT": str(harness_port),
           "MODEL_BASE_URL": f"http://127.0.0.1:{model_port}/v1",
           "MODEL_API_KEY": "test-key", "MODEL_NAME": "mock-model",
           "HARNESS_TRUST_ENV": "0", **(extra_env or {})}
    return subprocess.Popen(
        [sys.executable, os.path.join(HARNESS_DIR, "serve.py")],
        env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


# ---------------- mock MCP server (inside mock evaluator) ----------------
MCP_LOG = []


def mock_mcp(msg):
    """Handle one evaluator http request to the mock MCP server."""
    body = json.loads(base64.b64decode(msg.get("body_b64") or "") or b"{}")
    method = body.get("method")
    headers = msg.get("headers") or {}
    MCP_LOG.append({"method": method, "params": body.get("params"),
                    "session": headers.get("Mcp-Session-Id"),
                    "proto": headers.get("MCP-Protocol-Version")})
    rid = body.get("id")

    def reply(payload, status=200, extra_headers=None, sse=False):
        raw = (f"event: message\ndata: {json.dumps(payload)}\n\n" if sse
               else json.dumps(payload))
        return {"type": "result", "id": msg["id"], "ok": True, "status": status,
                "headers": {"Content-Type": "text/event-stream" if sse else "application/json",
                            **(extra_headers or {})},
                "body_b64": base64.b64encode(raw.encode()).decode(),
                "truncated": False}

    if method == "initialize":
        return reply({"jsonrpc": "2.0", "id": rid, "result": {
            "protocolVersion": "2025-03-26", "capabilities": {"tools": {}},
            "serverInfo": {"name": "mock-apps", "version": "1.0"}}},
            extra_headers={"Mcp-Session-Id": "sess-123"})
    if method == "notifications/initialized":
        return {"type": "result", "id": msg["id"], "ok": True, "status": 202,
                "headers": {}, "body_b64": "", "truncated": False}
    if method == "tools/list":
        cursor = (body.get("params") or {}).get("cursor")
        if not cursor:
            return reply({"jsonrpc": "2.0", "id": rid, "result": {
                "tools": [{"name": "get_load",
                           "description": "Returns required design load",
                           "inputSchema": {"type": "object", "properties": {}}}],
                "nextCursor": "page2"}})
        return reply({"jsonrpc": "2.0", "id": rid, "result": {
            "tools": [{"name": "explode",
                       "description": "Always errors (test tool)",
                       "inputSchema": {"type": "object", "properties": {}}}]}})
    if method == "tools/call":
        tool = (body.get("params") or {}).get("name")
        if tool == "get_load":
            return reply({"jsonrpc": "2.0", "id": rid, "result": {
                "content": [{"type": "text", "text": "required load = 15 kN"}],
                "isError": False}}, sse=True)  # exercise SSE parsing
        return reply({"jsonrpc": "2.0", "id": rid, "error": {
            "code": -32000, "message": "explode tool failed: simulated CAD error"}})
    return reply({"jsonrpc": "2.0", "id": rid,
                  "error": {"code": -32601, "message": f"unknown {method}"}})


async def wait_ready(proc, port):
    import socket
    for _ in range(100):
        if proc.poll() is not None:
            raise RuntimeError(f"harness exited early: {proc.stdout.read()}")
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return
        except OSError:
            await asyncio.sleep(0.2)
    raise RuntimeError(f"harness on {port} never became ready")


async def run_evaluator(harness_port, workdir, cancel_after=None,
                        mcp_servers=None, instruction=None):
    frames, requests = [], []
    async with websockets.connect(f"ws://127.0.0.1:{harness_port}",
                                  max_size=16 * 2**20) as ws:
        await ws.send(json.dumps({
            "type": "task", "protocol": 1, "session": "smoke",
            "instruction": instruction or (
                "Read input.txt. Produce report.md stating a design "
                "load of at least 10 kN with calculation."),
            "workdir": workdir,
            "limits": {"agent_timeout_sec": 300, "exec_timeout_sec": 600,
                       "max_output_bytes": 100000, "max_write_bytes": 10000000},
            "mcp_servers": mcp_servers or []}))
        if cancel_after:
            async def canceller():
                await asyncio.sleep(cancel_after)
                await ws.send(json.dumps({"type": "cancel", "reason": "timeout"}))
            asyncio.create_task(canceller())
        while True:
            raw = await asyncio.wait_for(ws.recv(), timeout=60)
            msg = json.loads(raw)
            frames.append(msg)
            kind = msg.get("type")
            if kind in ("done", "error"):
                return frames, requests
            if kind in ("log", "usage"):
                continue
            requests.append(kind)
            rid = msg["id"]
            if kind == "http":
                reply = mock_mcp(msg)
            elif kind == "exec":
                p = subprocess.run(["bash", "-c", msg["command"]], cwd=workdir,
                                   capture_output=True, text=True, timeout=60)
                reply = {"type": "result", "id": rid, "exit_code": p.returncode,
                         "output": p.stdout + p.stderr,
                         "truncated": False, "timed_out": False}
            elif kind == "read_file":
                path = os.path.join(workdir, msg["path"])
                if os.path.isfile(path):
                    data = open(path, "rb").read()
                    reply = {"type": "result", "id": rid, "ok": True,
                             "content_b64": base64.b64encode(data).decode(),
                             "size": len(data), "truncated": False}
                else:
                    reply = {"type": "result", "id": rid, "ok": False,
                             "error": "no such file"}
            elif kind == "write_file":
                path = os.path.join(workdir, msg["path"])
                os.makedirs(os.path.dirname(path) or workdir, exist_ok=True)
                data = base64.b64decode(msg["content_b64"])
                with open(path, "ab" if msg.get("append") else "wb") as fh:
                    fh.write(data)
                reply = {"type": "result", "id": rid, "ok": True, "size": len(data)}
            else:
                reply = {"type": "result", "id": rid, "ok": False,
                         "error": f"unsupported {kind}"}
            await ws.send(json.dumps(reply))


async def main():
    failures = []

    # ---- Test 1: happy path + verify gate + deterministic checker ----
    model, mport, _ = start_model()
    proc = start_harness(mport, 18765)
    await wait_ready(proc, 18765)
    try:
        with tempfile.TemporaryDirectory() as workdir:
            open(os.path.join(workdir, "input.txt"), "w").write("required >= 10 kN\n")
            frames, requests = await run_evaluator(18765, workdir)
            report_path = os.path.join(workdir, "report.md")
            report = open(report_path).read() if os.path.exists(report_path) else ""
        done = [f for f in frames if f["type"] == "done"]
        usage = [f for f in frames if f["type"] == "usage"]
        print("TEST1 requests:", requests)
        print("TEST1 report.md:", repr(report))
        print("TEST1 done:", done[0]["final_message"] if done else None)
        print("TEST1 usage frames:", len(usage))
        # last exec = deterministic deliverable checker
        # recon + skeleton + 2 model execs + write + read + placeholder
        # scan + v12 scan + checker
        if requests != ["exec", "exec", "exec", "exec", "write_file",
                        "read_file", "exec", "exec", "exec"]:
            failures.append(f"test1 unexpected request sequence {requests}")
        if "12 kN" not in report:
            failures.append("test1 report.md missing calculation")
        if not done or "report.md" not in done[0]["final_message"]:
            failures.append("test1 done frame missing/incorrect")
        if not done or "deliverables verified on disk" not in done[0]["final_message"]:
            failures.append("test1 deterministic check detail missing from done")
        if not usage:
            failures.append("test1 no usage frames")
    finally:
        proc.terminate(); model.shutdown()

    # ---- Test 2: cancel during slow model call ----
    model, mport, _ = start_model(delay=30)
    proc = start_harness(mport, 18766)
    await wait_ready(proc, 18766)
    try:
        with tempfile.TemporaryDirectory() as workdir:
            frames, requests = await run_evaluator(18766, workdir, cancel_after=3)
        done = [f for f in frames if f["type"] == "done"]
        print("TEST2 requests:", requests)
        print("TEST2 done:", done[0]["final_message"][:120] if done else None)
        if not done or "cancelled" not in done[0]["final_message"]:
            failures.append("test2 cancel did not produce done frame")
    finally:
        proc.terminate(); model.shutdown()

    # ---- Test 3: MCP discovery (pagination) + call + error handling ----
    MCP_LOG.clear()
    model, mport, model_cls = start_model(script=SCRIPT_MCP)
    proc = start_harness(mport, 18767)
    await wait_ready(proc, 18767)
    try:
        with tempfile.TemporaryDirectory() as workdir:
            frames, requests = await run_evaluator(
                18767, workdir,
                mcp_servers=[{"name": "apps",
                              "url": "http://127.0.0.1:8000/mcp/",
                              "transport": "streamable-http"}],
                instruction="Use the apps MCP tools to get the required load. "
                            "Produce report.md with design load and safety factor.")
            report = open(os.path.join(workdir, "report.md")).read()
        done = [f for f in frames if f["type"] == "done"]
        methods = [e["method"] for e in MCP_LOG]
        bodies = "\n".join(model_cls.bodies)
        print("TEST3 requests:", requests)
        print("TEST3 MCP methods:", methods)
        print("TEST3 MCP sessions:", [e["session"] for e in MCP_LOG])
        print("TEST3 done:", done[0]["final_message"] if done else None)
        if methods != ["initialize", "notifications/initialized",
                       "tools/list", "tools/list",
                       "tools/call", "tools/call"]:
            failures.append(f"test3 MCP method sequence wrong: {methods}")
        if MCP_LOG[1]["session"] != "sess-123":
            failures.append("test3 Mcp-Session-Id not echoed after initialize")
        if "get_load" not in bodies or "explode" not in bodies:
            failures.append("test3 paginated tool catalog not shown to model")
        if "required load = 15 kN" not in bodies:
            failures.append("test3 MCP SSE result not returned to model")
        if "simulated CAD error" not in bodies:
            failures.append("test3 MCP error not returned gracefully to model")
        if "18 kN" not in report or not done:
            failures.append("test3 report/done incorrect")
    finally:
        proc.terminate(); model.shutdown()

    # ---- Test 4: deterministic checker refuses missing + empty claims ----
    model, mport, model_cls = start_model(script=SCRIPT_CHECKER)
    proc = start_harness(mport, 18768)
    await wait_ready(proc, 18768)
    try:
        with tempfile.TemporaryDirectory() as workdir:
            frames, requests = await run_evaluator(
                18768, workdir,
                instruction="Produce report.md, calc.xlsx and notes.txt.")
        done = [f for f in frames if f["type"] == "done"]
        bodies = "\n".join(model_cls.bodies)
        print("TEST4 requests:", requests)
        print("TEST4 done:", done[0]["final_message"] if done else None)
        if "deterministic deliverable check FAILED" not in bodies:
            failures.append("test4 checker refusal not sent to model")
        if "calc.xlsx (does not exist)" not in bodies:
            failures.append("test4 missing-file detail not sent to model")
        if "notes.txt (empty, 0 bytes)" not in bodies:
            failures.append("test4 empty-file detail not sent to model")
        if not done or "deliverables verified on disk" not in done[0]["final_message"]:
            failures.append("test4 final finish not accepted after fixes")
        # checker execs: refused finish + accepted finish = at least 2 stat execs
        if requests.count("exec") < 3:  # recon + 2 checker runs
            failures.append(f"test4 expected >=3 execs, got {requests}")
    finally:
        proc.terminate(); model.shutdown()

    # ---- Test 5: constraint ledger unknown blocks, pass allows ----
    model, mport, model_cls = start_model(script=SCRIPT_LEDGER)
    proc = start_harness(mport, 18769)
    await wait_ready(proc, 18769)
    try:
        with tempfile.TemporaryDirectory() as workdir:
            frames, requests = await run_evaluator(18769, workdir)
        done = [f for f in frames if f["type"] == "done"]
        bodies = "\n".join(model_cls.bodies)
        print("TEST5 requests:", requests)
        print("TEST5 done:", done[0]["final_message"] if done else None)
        if "deterministic constraint assertion FAILED" not in bodies:
            failures.append("test5 ledger refusal not sent to model")
        if "C1 [unknown] design load >= 10 kN" not in bodies:
            failures.append("test5 exact blocking constraint not listed")
        if not done or "Constraint ledger: 1/1 hard constraints pass" \
                not in done[0]["final_message"]:
            failures.append("test5 ledger summary missing from done frame")
        if not done or "deliverables verified on disk" not in done[0]["final_message"]:
            failures.append("test5 finish not accepted after ledger pass")
    finally:
        proc.terminate(); model.shutdown()

    # ---- Test 6: circuit breaker blocks 3rd identical failing call ----
    model, mport, model_cls = start_model(script=SCRIPT_CIRCUIT)
    proc = start_harness(mport, 18770)
    await wait_ready(proc, 18770)
    try:
        with tempfile.TemporaryDirectory() as workdir:
            frames, requests = await run_evaluator(18770, workdir)
        done = [f for f in frames if f["type"] == "done"]
        bodies = "\n".join(model_cls.bodies)
        print("TEST6 requests:", requests)
        print("TEST6 done:", done[0]["final_message"][:200] if done else None)
        if "CIRCUIT BREAKER TRIPPED" not in bodies:
            failures.append("test6 breaker trip message not sent to model")
        if "identical call already failed" not in bodies:
            failures.append("test6 blocked-retry message not sent to model")
        # execs: recon + skeleton + 2 failing + 1 pivot + placeholder
        # scan + v12 scan + checker. Blocked 3rd call must NOT appear.
        if requests.count("exec") != 8:
            failures.append(f"test6 expected 8 execs (blocked call excluded), "
                            f"got {requests}")
        if not done or "deliverables verified on disk" not in done[0]["final_message"]:
            failures.append("test6 finish not accepted after pivot")
    finally:
        proc.terminate(); model.shutdown()

    # ---- Test 7: ablation HARNESS_VERIFY_GATE=off allows early finish ----
    model, mport, model_cls = start_model(script=SCRIPT_ABLATION)
    proc = start_harness(mport, 18771,
                         extra_env={"HARNESS_VERIFY_GATE": "off"})
    await wait_ready(proc, 18771)
    try:
        with tempfile.TemporaryDirectory() as workdir:
            frames, requests = await run_evaluator(18771, workdir)
        done = [f for f in frames if f["type"] == "done"]
        bodies = "\n".join(model_cls.bodies)
        print("TEST7 requests:", requests)
        print("TEST7 done:", done[0]["final_message"] if done else None)
        if requests != ["exec", "exec", "write_file", "exec"]:
            failures.append(f"test7 unexpected request sequence {requests} "
                            "(early finish or checker broken)")
        if "Finish refused" in bodies:
            failures.append("test7 verify/ledger refusal leaked into ablation")
        if not done or "deliverables verified on disk" not in done[0]["final_message"]:
            failures.append("test7 checker detail missing (checker must stay on)")
    finally:
        proc.terminate(); model.shutdown()

    # ---- Test 8: early-write directive + tool block, then write+finish ----
    model, mport, model_cls = start_model(script=SCRIPT_EARLY_WRITE)
    proc = start_harness(mport, 18772)
    await wait_ready(proc, 18772)
    try:
        with tempfile.TemporaryDirectory() as workdir:
            open(os.path.join(workdir, "input.txt"), "w").write("required >= 10 kN\n")
            frames, requests = await run_evaluator(18772, workdir)
            report = open(os.path.join(workdir, "report.md")).read()
        done = [f for f in frames if f["type"] == "done"]
        bodies = "\n".join(model_cls.bodies)
        print("TEST8 requests:", requests)
        print("TEST8 done:", done[0]["final_message"][:200] if done else None)
        if "EARLY-WRITE DIRECTIVE" not in bodies:
            failures.append("test8 early-write directive not sent to model")
        if "EARLY-WRITE BLOCK" not in bodies:
            failures.append("test8 early-write tool block not sent to model")
        # execs: recon + skeleton + turns 0-13 (14) + disk-write checks
        # at directive/block (2) + placeholder + v12 scans + checker = 21.
        if requests.count("exec") != 21:
            failures.append(f"test8 expected 21 execs (blocked excluded), "
                            f"got {requests}")
        if "12 kN" not in report or not done:
            failures.append("test8 report/done incorrect after write")
        if not done or "deliverables verified on disk" not in done[0]["final_message"]:
            failures.append("test8 finish not accepted after writing")
    finally:
        proc.terminate(); model.shutdown()

    # ---- Test 9: exec-created deliverable must not trip early-write ----
    model, mport, model_cls = start_model(script=SCRIPT_EXEC_WRITE)
    proc = start_harness(mport, 18773)
    await wait_ready(proc, 18773)
    try:
        with tempfile.TemporaryDirectory() as workdir:
            open(os.path.join(workdir, "input.txt"), "w").write(
                "required >= 10 kN\n")
            frames, requests = await run_evaluator(18773, workdir)
            report = open(os.path.join(workdir, "report.md")).read()
        done = [f for f in frames if f["type"] == "done"]
        bodies = "\n".join(model_cls.bodies)
        print("TEST9 requests:", requests)
        print("TEST9 done:", done[0]["final_message"][:200] if done else None)
        if "EARLY-WRITE" in bodies:
            failures.append("test9 early-write gate fired despite "
                            "exec-created report.md")
        if "12 kN" not in report or not done:
            failures.append("test9 report/done incorrect")
        if not done or "deliverables verified on disk" not in done[0]["final_message"]:
            failures.append("test9 finish not accepted")
        if not done or "report.md" not in done[0]["final_message"]:
            failures.append("test9 exec-written file missing from summary")
    finally:
        proc.terminate(); model.shutdown()

    # ---- Test 10: v5 tmp helpers / skeleton / production gate ----
    model, mport, model_cls = start_model(script=SCRIPT_V5)
    proc = start_harness(mport, 18774)
    await wait_ready(proc, 18774)
    try:
        with tempfile.TemporaryDirectory() as workdir:
            open(os.path.join(workdir, "spec.txt"), "w").write("spec\n")
            frames, requests = await run_evaluator(
                18774, workdir,
                instruction="Produce output/submission.zip containing "
                            "wire_schedule.csv (columns: circuit_id, "
                            "load_kw) and design_basis.md with a fenced "
                            "json block.")
            csv_final = open(os.path.join(
                workdir, "output/wire_schedule.csv")).read()
            zip_exists = os.path.isfile(os.path.join(
                workdir, "output/submission.zip"))
        done = [f for f in frames if f["type"] == "done"]
        bodies = "\n".join(model_cls.bodies)
        print("TEST10 requests:", requests)
        print("TEST10 done:", done[0]["final_message"][:300] if done else None)
        if "SKELETON deliverable placeholders" not in bodies:
            failures.append("test10 skeleton note not sent to model")
        if "circuit_id,load_kw" not in bodies:
            failures.append("test10 skeleton csv header not created")
        if "SKELETON placeholder" not in bodies:
            failures.append("test10 design_basis JSON stub not created")
        if "EARLY-WRITE DIRECTIVE" not in bodies:
            failures.append("test10 /tmp helpers wrongly satisfied "
                            "early-write gate (no directive)")
        if "PRODUCTION DIRECTIVE" not in bodies:
            failures.append("test10 production directive not sent")
        if bodies.count("PRODUCTION BLOCK") < 2:
            failures.append("test10 production gate did not block both "
                            "read_file and non-generating exec")
        if "C1,12" not in csv_final or not zip_exists:
            failures.append("test10 deliverables not filled/packaged")
        if not done or "deliverables verified on disk" \
                not in done[0]["final_message"]:
            failures.append("test10 finish not accepted after production")
    finally:
        proc.terminate(); model.shutdown()

    # ---- Test 11: v6 auto-package replaces empty skeleton zip ----
    model, mport, model_cls = start_model(script=SCRIPT_V6_PACKAGE)
    proc = start_harness(mport, 18775)
    await wait_ready(proc, 18775)
    try:
        with tempfile.TemporaryDirectory() as workdir:
            frames, requests = await run_evaluator(
                18775, workdir,
                instruction="Produce output/submission.zip containing "
                            "report.md and data.csv stating a design "
                            "load of at least 10 kN.")
            import zipfile as _zf
            zpath = os.path.join(workdir, "output/submission.zip")
            zsize = os.path.getsize(zpath) if os.path.isfile(zpath) else 0
            with _zf.ZipFile(zpath) as z:
                znames = z.namelist()
                zreport = (z.read("report.md").decode()
                           if "report.md" in znames else "")
                zdata = (z.read("data.csv").decode()
                         if "data.csv" in znames else "")
        done = [f for f in frames if f["type"] == "done"]
        print("TEST11 requests:", requests)
        print("TEST11 zip:", zsize, znames)
        print("TEST11 done:", done[0]["final_message"][:300] if done else None)
        if zsize <= 75:
            failures.append(f"test11 zip still skeleton-sized ({zsize} bytes)")
        if "report.md" not in znames or "data.csv" not in znames:
            failures.append(f"test11 zip missing named contents {znames}")
        if "12 kN" not in zreport or "beam,12" not in zdata:
            failures.append("test11 zip contents are not the real files")
        if not done or "auto-package rebuilt output/submission.zip" \
                not in done[0]["final_message"]:
            failures.append("test11 auto-package detail missing from done")
        if not done or "deliverables verified on disk" \
                not in done[0]["final_message"]:
            failures.append("test11 finish not accepted after packaging")
    finally:
        proc.terminate(); model.shutdown()

    # ---- Test 12: v6 ledger directive + block, then register+finish ----
    model, mport, model_cls = start_model(script=SCRIPT_LEDGER_BLOCK)
    proc = start_harness(mport, 18776)
    await wait_ready(proc, 18776)
    try:
        with tempfile.TemporaryDirectory() as workdir:
            open(os.path.join(workdir, "input.txt"), "w").write(
                "required >= 10 kN\n")
            frames, requests = await run_evaluator(18776, workdir)
            report = open(os.path.join(workdir, "report.md")).read()
        done = [f for f in frames if f["type"] == "done"]
        bodies = "\n".join(model_cls.bodies)
        print("TEST12 requests:", requests)
        print("TEST12 done:", done[0]["final_message"][:200] if done else None)
        if "LEDGER DIRECTIVE" not in bodies:
            failures.append("test12 ledger directive not sent to model")
        if "LEDGER BLOCK" not in bodies:
            failures.append("test12 ledger tool block not sent to model")
        # execs: recon + skeleton + turns 0-9 (10) + early-write disk
        # check (1) + after-ledger exec (1) + placeholder scan (1)
        # + v12 scan (1) + checker (1) = 17. Blocked turns excluded.
        if requests.count("exec") != 17:
            failures.append(f"test12 expected 17 execs (blocked excluded), "
                            f"got {requests}")
        if "12 kN" not in report or not done:
            failures.append("test12 report/done incorrect after ledger")
        if not done or "Constraint ledger: 1/1 hard constraints pass" \
                not in done[0]["final_message"]:
            failures.append("test12 ledger summary missing from done frame")
    finally:
        proc.terminate(); model.shutdown()

    # ---- Test 13: v7 opencode session header + real zip preserved ----
    os.environ["MODEL_BASE_URL"] = "https://opencode.ai/zen/go/v1"
    os.environ["HARNESS_TRUST_ENV"] = "0"
    try:
        import importlib.util as _ilu
        _spec = _ilu.spec_from_file_location(
            "serve_v7", os.path.join(HARNESS_DIR, "serve.py"))
        _mod = _ilu.module_from_spec(_spec); _spec.loader.exec_module(_mod)
        _hdrs = _mod.ModelClient()._headers()
        if not _hdrs.get("x-opencode-session"):
            failures.append("test13 opencode host did not set session header")
    finally:
        os.environ.pop("MODEL_BASE_URL", None)
        os.environ.pop("HARNESS_TRUST_ENV", None)
    model, mport, model_cls = start_model(script=SCRIPT_V7)
    proc = start_harness(mport, 18777, extra_env={
        "HARNESS_SESSION_HEADER": "1",
        "HARNESS_EXTRA_HEADERS_JSON": '{"x-test-extra": "yes"}'})
    await wait_ready(proc, 18777)
    try:
        with tempfile.TemporaryDirectory() as workdir:
            frames, requests = await run_evaluator(
                18777, workdir,
                instruction="Produce output/submission.zip containing "
                            "report.md and data.csv stating a design "
                            "load of at least 10 kN.")
            import zipfile as _zf
            zpath = os.path.join(workdir, "output/submission.zip")
            with _zf.ZipFile(zpath) as z:
                zreport = z.read("report.md").decode()
                zdata = z.read("data.csv").decode()
        done = [f for f in frames if f["type"] == "done"]
        sent = [h.get("x-opencode-session") or h.get("X-Opencode-Session")
                for h in model_cls.req_headers]
        extra = [h.get("x-test-extra") or h.get("X-Test-Extra")
                 for h in model_cls.req_headers]
        print("TEST13 session headers:", sent)
        print("TEST13 done:", done[0]["final_message"][:300] if done else None)
        if not sent or not all(sent) or len(set(sent)) != 1:
            failures.append(f"test13 session header missing/unstable {sent}")
        if not extra or not all(v == "yes" for v in extra):
            failures.append(f"test13 extra header missing {extra}")
        if len(zreport) < 1000 or "12 kN" not in zreport or len(zdata) < 500:
            failures.append("test13 real zip was shrunk/overwritten")
        if not done or "kept-real-zip" not in done[0]["final_message"]:
            failures.append("test13 kept-real-zip decision not logged in done")
    finally:
        proc.terminate(); model.shutdown()



    # ---- Test 14: v8 hard production deadlines (stage1/stage2) ----
    model, mport, model_cls = start_model(script=SCRIPT_V8)
    proc = start_harness(mport, 18778)
    await wait_ready(proc, 18778)
    try:
        with tempfile.TemporaryDirectory() as workdir:
            open(os.path.join(workdir, "input.txt"), "w").write(
                "required >= 10 kN\n")
            frames, requests = await run_evaluator(
                18778, workdir,
                instruction="Produce output/report.md and output/data.csv "
                            "stating a design load of at least 10 kN.")
            rsize = os.path.getsize(os.path.join(workdir, "output/report.md"))
            dsize = os.path.getsize(os.path.join(workdir, "output/data.csv"))
        done = [f for f in frames if f["type"] == "done"]
        bodies = "\n".join(model_cls.bodies)
        print("TEST14 requests:", requests)
        print("TEST14 sizes:", rsize, dsize)
        print("TEST14 done:", done[0]["final_message"][:200] if done else None)
        if "PRODUCTION DIRECTIVE (stage 1)" not in bodies:
            failures.append("test14 stage-1 directive not sent")
        if "PRODUCTION DIRECTIVE (stage 2)" not in bodies:
            failures.append("test14 stage-2 directive not sent")
        if "STOP research" not in bodies:
            failures.append("test14 STOP-research wording missing")
        if bodies.count("PRODUCTION BLOCK") < 3:
            failures.append("test14 production block count <3 "
                            f"({bodies.count('PRODUCTION BLOCK')})")
        if rsize <= 2048 or rsize + dsize <= 10240:
            failures.append(f"test14 deliverable sizes too small {rsize} {dsize}")
        if not done or "deliverables verified on disk" \
                not in done[0]["final_message"]:
            failures.append("test14 finish not accepted after production")
    finally:
        proc.terminate(); model.shutdown()

    # ---- Test 15: v9 token diet constants + aggressive shrink (unit) ----
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "serve_v9", os.path.join(HARNESS_DIR, "serve.py"))
    serve = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(serve)
    if (serve.TOOL_RESULT_CAP, serve.CONTEXT_SOFT_CAP,
            serve.DEFAULT_MAX_TURNS,
            serve.DEFAULT_MAX_TOTAL_TOKENS) != (3_500, 55_000, 85, 1_800_000):
        failures.append("test15 v9 caps wrong")
    msgs = [
        {"role": "system", "content": "SYS " + "s" * 500},
        {"role": "user", "content": "TASK do it\nRECON:\n" + "r" * 9_000},
        {"role": "assistant", "content": "Plan: deliverables output/a.md; "
                                         "constraints C1. " + "p" * 400},
        {"role": "tool", "tool_call_id": "t0",
         "content": "Constraint ledger: C1 hard unknown\n" + "L" * 1_000},
    ]
    for i in range(30):
        msgs.append({"role": "assistant", "content": f"step {i} " + "a" * 900})
        msgs.append({"role": "tool", "tool_call_id": f"t{i+1}",
                     "content": f"exit_code=0\noutput {i}\n" + "x" * 3_400})
    before = sum(len(json.dumps(m)) for m in msgs)
    out = serve.Agent.shrink_context(object(), msgs)
    after = sum(len(json.dumps(m)) for m in out)
    print("TEST15 shrink:", before, "->", after)
    if after > serve.CONTEXT_SOFT_CAP:
        failures.append(f"test15 shrink above cap: {after}")
    if "Plan: deliverables" not in out[2]["content"] or \
            len(out[2]["content"]) < 400:
        failures.append("test15 plan not preserved")
    if "Constraint ledger: C1" not in out[3]["content"] or \
            len(out[3]["content"]) < 1_000:
        failures.append("test15 ledger not preserved")
    if "[shrunk " not in out[5]["content"] or "\n" in out[5]["content"]:
        failures.append("test15 old tool result not one-line summary")
    if len(out[-1]["content"]) < 3_400:
        failures.append("test15 last-12 message not kept full")
    # Idempotent: second shrink changes nothing.
    snapshot = json.dumps(out)
    serve.Agent.shrink_context(object(), out)
    if json.dumps(out) != snapshot:
        failures.append("test15 shrink not idempotent")

    # ---- Test 16: v10 numeric ledger + placeholder finish gate ----
    model, mport, model_cls = start_model(script=SCRIPT_V10)
    proc = start_harness(mport, 18779)
    await wait_ready(proc, 18779)
    try:
        with tempfile.TemporaryDirectory() as workdir:
            frames, requests = await run_evaluator(18779, workdir)
            report = open(os.path.join(workdir, "report.md")).read()
        done = [f for f in frames if f["type"] == "done"]
        bodies = "\n".join(model_cls.bodies)
        print("TEST16 requests:", requests)
        print("TEST16 done:", done[0]["final_message"][:300] if done else None)
        if bodies.count("rejected") < 2:
            failures.append("test16 placeholder ledger entries not rejected")
        if "Compute the constraint NOW" not in bodies:
            failures.append("test16 compute-now directive missing")
        if "placeholder scan FAILED" not in bodies:
            failures.append("test16 placeholder finish refusal missing")
        if "report.md" not in bodies.split("placeholder scan FAILED")[-1]:
            failures.append("test16 placeholder detail lacks file list")
        if "TBD" in report or "12.4 kN" not in report:
            failures.append("test16 final report still has placeholders")
        if not done or "Constraint ledger: 1/1 hard constraints pass" \
                not in done[0]["final_message"]:
            failures.append("test16 ledger summary missing from done")
        if not done or "deliverables verified on disk" \
                not in done[0]["final_message"]:
            failures.append("test16 finish not accepted after fix")
    finally:
        proc.terminate(); model.shutdown()

    # ---- Test 17: v11 binding checklist IDs + CSV data rows ----
    model, mport, model_cls = start_model(script=SCRIPT_V11)
    proc = start_harness(mport, 18780)
    await wait_ready(proc, 18780)
    try:
        with tempfile.TemporaryDirectory() as workdir:
            frames, requests = await run_evaluator(
                18780, workdir,
                instruction="Produce output/constraint_register.csv and "
                            "output/plan.csv. Binding constraints R06, "
                            "R12, H2_wind and C3 must each be registered "
                            "with value, limit and verdict; plan.csv "
                            "lists every item row.")
            register = open(os.path.join(
                workdir, "output/constraint_register.csv")).read()
            plan = open(os.path.join(workdir, "output/plan.csv")).read()
        done = [f for f in frames if f["type"] == "done"]
        bodies = "\n".join(model_cls.bodies)
        print("TEST17 requests:", requests)
        print("TEST17 done:", done[0]["final_message"][:300] if done else None)
        if "BINDING CHECKLIST" not in bodies:
            failures.append("test17 checklist not injected into briefing")
        for cid in ("R06", "R12", "H2_wind", "C3"):
            if cid not in bodies.split("verdict (register every one in the ledger too):")[1][:300]:
                failures.append(f"test17 checklist missing {cid}")
        if "binding checklist FAILED" not in bodies:
            failures.append("test17 checklist finish refusal missing")
        refusal = bodies.split("binding checklist FAILED")[-1]
        if "R12" not in refusal or "H2_wind" not in refusal:
            failures.append("test17 refusal does not list missing IDs")
        if "data row" not in refusal:
            failures.append("test17 refusal does not flag header-only CSV")
        if "R12" not in register or "H2_wind" not in register:
            failures.append("test17 final register missing binding IDs")
        if plan.count("\n") < 3:
            failures.append("test17 final plan.csv lacks data rows")
        if not done or "deliverables verified on disk" \
                not in done[0]["final_message"]:
            failures.append("test17 finish not accepted after fix")
    finally:
        proc.terminate(); model.shutdown()

    # ---- Test 18: v12 named/system/self-run gates ----
    model, mport, model_cls = start_model(script=SCRIPT_V12)
    proc = start_harness(mport, 18781)
    await wait_ready(proc, 18781)
    try:
        with tempfile.TemporaryDirectory() as workdir:
            frames, requests = await run_evaluator(
                18781, workdir,
                # v13: system gate blocks only with matching MCP tool;
                # server name matches OpenProject/journal clauses.
                mcp_servers=[{"name": "openproject-journal",
                              "url": "http://127.0.0.1:8000/mcp/",
                              "transport": "streamable-http"}],
                instruction="Produce output/ALN-108.pdf and "
                            "output/solution.py stating a design load "
                            "of at least 10 kN. Close the OpenProject "
                            "work package. Add journal rows recording "
                            "the decision.")
        done = [f for f in frames if f["type"] == "done"]
        bodies = "\n".join(model_cls.bodies)
        print("TEST18 requests:", requests)
        print("TEST18 done:", done[0]["final_message"][:300] if done else None)
        if "SYSTEM-OF-RECORD ACTIONS" not in bodies:
            failures.append("test18 system actions not in briefing")
        if "SYS1: Close the OpenProject work package" not in bodies:
            failures.append("test18 SYS1 clause missing from briefing")
        if "v12 gate FAILED" not in bodies:
            failures.append("test18 v12 finish refusal missing")
        refusal = bodies.split("v12 gate FAILED")[-1]
        if "output/ALN-108.pdf" not in refusal:
            failures.append("test18 refusal does not name missing PDF")
        if "system action SYS1 not confirmed" not in refusal:
            failures.append("test18 refusal does not flag SYS1")
        if "system action SYS2 not confirmed" not in refusal:
            failures.append("test18 refusal does not flag SYS2")
        if "self-run gate" not in refusal:
            failures.append("test18 refusal does not flag unrun .py")
        if not done or "deliverables verified on disk" \
                not in done[0]["final_message"]:
            failures.append("test18 finish not accepted after v12 fixes")
    finally:
        proc.terminate(); model.shutdown()

    # ---- Test 19: v12 empty-submission hard block ----
    model, mport, model_cls = start_model(script=SCRIPT_V12_EMPTY)
    proc = start_harness(mport, 18782)
    await wait_ready(proc, 18782)
    try:
        with tempfile.TemporaryDirectory() as workdir:
            frames, requests = await run_evaluator(18782, workdir)
            report = open(os.path.join(workdir, "report.md")).read()
        done = [f for f in frames if f["type"] == "done"]
        bodies = "\n".join(model_cls.bodies)
        print("TEST19 requests:", requests)
        print("TEST19 done:", done[0]["final_message"][:300] if done else None)
        if "empty submission:" not in bodies:
            failures.append("test19 empty-submission refusal missing")
        if "0 bytes" not in bodies:
            failures.append("test19 refusal lacks 0-real-bytes detail")
        if "12 kN" not in report or not done:
            failures.append("test19 real report/done incorrect")
        if not done or "deliverables verified on disk" \
                not in done[0]["final_message"]:
            failures.append("test19 finish not accepted after real content")
    finally:
        proc.terminate(); model.shutdown()


    # ---- Test 20: v13 warn-only system + named 2-refusal accept ----
    model, mport, model_cls = start_model(script=SCRIPT_V13_NAMED_WARN)
    proc = start_harness(mport, 18783)
    await wait_ready(proc, 18783)
    try:
        with tempfile.TemporaryDirectory() as workdir:
            frames, requests = await run_evaluator(
                18783, workdir,
                instruction="Produce output/ALN-108.pdf stating a design "
                            "load of at least 10 kN. Close the "
                            "OpenProject work package.")
        done = [f for f in frames if f["type"] == "done"]
        bodies = "\n".join(model_cls.bodies)
        logs = "\n".join(str(f) for f in frames if f["type"] == "log")
        print("TEST20 requests:", requests)
        print("TEST20 done:", done[0]["final_message"][:300] if done else None)
        # bodies resend history, so count via the v13 accept warning
        if "v12 gate FAILED" not in bodies:
            failures.append("test20 named refusal missing")
        if "still missing after 2 refusals" not in logs:
            failures.append("test20 named not accepted after 2 refusals")
        if "system action SYS1 not confirmed" in bodies:
            failures.append("test20 SYS blocked without matching MCP tool")
        if "warn-only" not in logs:
            failures.append("test20 warn-only system action not logged")
        if not done:
            failures.append("test20 finish not accepted after 2 refusals")
    finally:
        proc.terminate(); model.shutdown()

    # ---- Test 21: v13 global refusal budget ----
    model, mport, model_cls = start_model(script=SCRIPT_V13_BUDGET)
    proc = start_harness(mport, 18784,
                         extra_env={"HARNESS_MAX_TOTAL_REFUSALS": "2"})
    await wait_ready(proc, 18784)
    try:
        with tempfile.TemporaryDirectory() as workdir:
            frames, requests = await run_evaluator(18784, workdir)
        done = [f for f in frames if f["type"] == "done"]
        bodies = "\n".join(model_cls.bodies)
        print("TEST21 requests:", requests)
        # bodies resend history; assert gate types: verify+placeholder
        # refused (cap=2), empty/v12 gate never refused after cap.
        if "mandatory VERIFY" not in bodies \
                or "placeholder scan FAILED" not in bodies:
            failures.append("test21 first two gate refusals missing")
        if "empty submission:" in bodies or "v12 gate FAILED" in bodies:
            failures.append("test21 refusal issued past global cap")
        if not done:
            failures.append("test21 finish not accepted at budget cap")
    finally:
        proc.terminate(); model.shutdown()

    # ---- Test 22: v13 elapsed escape (non-empty) ----
    model, mport, model_cls = start_model(script=SCRIPT_V13_ESCAPE)
    proc = start_harness(mport, 18785,
                         extra_env={"HARNESS_REFUSAL_ESCAPE_FRAC": "0"})
    await wait_ready(proc, 18785)
    try:
        with tempfile.TemporaryDirectory() as workdir:
            frames, requests = await run_evaluator(18785, workdir)
        done = [f for f in frames if f["type"] == "done"]
        bodies = "\n".join(model_cls.bodies)
        print("TEST22 requests:", requests)
        if "Finish refused" in bodies:
            failures.append("test22 refusal issued past escape fraction")
        if not done:
            failures.append("test22 finish not accepted past escape")
    finally:
        proc.terminate(); model.shutdown()

    # ---- Test 23: v13 elapsed escape still refuses empty ----
    model, mport, model_cls = start_model(script=SCRIPT_V13_ESCAPE_EMPTY)
    proc = start_harness(mport, 18786,
                         extra_env={"HARNESS_REFUSAL_ESCAPE_FRAC": "0"})
    await wait_ready(proc, 18786)
    try:
        with tempfile.TemporaryDirectory() as workdir:
            frames, requests = await run_evaluator(18786, workdir)
        done = [f for f in frames if f["type"] == "done"]
        bodies = "\n".join(model_cls.bodies)
        print("TEST23 requests:", requests)
        if "empty submission:" not in bodies:
            failures.append("test23 empty not refused past escape")
        if not done or "12 kN" not in done[0]["final_message"]:
            failures.append("test23 real finish not accepted")
    finally:
        proc.terminate(); model.shutdown()

    if failures:
        print("SMOKE FAIL:", failures)
        sys.exit(1)
    print("SMOKE PASS: happy path + verify gate + cancel + MCP + deterministic "
          "checker + constraint ledger + circuit breaker + ablation switch "
          "+ early-write enforcement + exec-write detection "
          "+ v5 skeleton/production gate + v6 auto-package/ledger block "
          "+ v7 opencode header/real-zip guard "
          "+ v8 hard production deadlines + v9 token diet shrink "
          "+ v10 numeric ledger/placeholder gate "
          "+ v11 binding checklist IDs/CSV rows "
          "+ v12 named/system/self-run/empty gates "
          "+ v13 global refusal budget/elapsed escape/warn-only system")


if __name__ == "__main__":
    asyncio.run(main())
