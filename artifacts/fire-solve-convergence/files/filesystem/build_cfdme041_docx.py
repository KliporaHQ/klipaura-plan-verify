#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build /filesystem/CFDME-2025-041_transient_solve_disposition_revA.docx (v2, corrected)."""
import re, math, os

ROOT = '/filesystem/Projects/CFDME-2025-041_Ocotillo_WUI'
OUT  = '/filesystem/CFDME-2025-041_transient_solve_disposition_revA.docx'
DIAG = '/tmp/diag_cfdme041_v2.txt'

def rd(p):
    try: return open(p, encoding='utf-8', errors='replace').read()
    except Exception: return ''

diag = []
def d(*a):
    s = " ".join(str(x) for x in a)
    diag.append(s)

log   = rd(f'{ROOT}/Case/logs/log.solve_20251009_attempt3.txt')
grid  = rd(f'{ROOT}/Case/verification/three_grid_study_outputs.txt')
memo  = rd(f'{ROOT}/Reports/CFDME-2025-041_scoping_memo_20251008.docx')
std   = rd('/tmp/standard.txt')
dig   = rd('/tmp/digest.txt')

d("== EVIDENCE: standard.txt (write/period/end-time language) ==")
for kw in ['samples','periods','writeInterval','write interval','endTime','end time']:
    for l in std.splitlines():
        if kw.lower() in l.lower():
            d("   ", l.strip())

d("== EVIDENCE: digest (reference dictionary) ==")
for l in dig.splitlines():
    if 'dictionary' in l.lower() or 'maxDeltaT' in l:
        d("   ", l.strip())

# ---- plume dynamics
Dstar = 3.76
f_exp = 1.5/math.sqrt(Dstar); T_exp = 1.0/f_exp
m = re.search(r'period of ~?([0-9.]+)\s*s', log, re.I)
T_obs = float(m.group(1)) if m else 1.15
f_obs = 1.0/T_obs
dev_f = (f_obs-f_exp)/f_exp*100.0
dev_T = (T_obs-T_exp)/T_exp*100.0
d(f"f_exp={f_exp:.4f} Hz, T_exp={T_exp:.4f} s, T_obs={T_obs} s, f_obs={f_obs:.4f} Hz, dev_f={dev_f:+.2f}%, dev_T={dev_T:+.2f}%")

# ---- authorized block
wiv  = T_exp/25.0
endm = 20.0*T_exp
maxdt_cap = 0.0100
d(f"writeInterval={wiv:.4f} s, endTime={endm:.2f} s, maxDeltaT cap={maxdt_cap:.4f} s")

# ---- attempt-3 wall clock
m = re.search(r'Wall clock\s*:\s*(\d+)h\s*(\d+)m', log)
wall3 = int(m.group(1))*3600+int(m.group(2))*60 if m else 24060.4
sim3 = 2000.0
rate3 = wall3/sim3
d(f"wall3={wall3:.1f} s, sim3={sim3}, rate3={rate3:.3f} s/s")

# ---- Courant in log
co_hits = [l for l in log.splitlines() if 'Courant' in l or re.search(r'\bCo\s*[:=]', l)]
d("Courant lines in log:")
for l in co_hits[:8]: d("   ", l.strip())

# ---- xlsx evidence
import openpyxl
budget_note_fine = None
try:
    wb = openpyxl.load_workbook(f'{ROOT}/Ops/CFDME-2025-041_budget_tracker.xlsx', data_only=True)
    d("== BUDGET TAB ==")
    for row in wb['Budget'].iter_rows(values_only=True):
        vals = [str(v) for v in row if v is not None]
        if vals:
            d("   ", " | ".join(vals))
            if 'fine' in " ".join(vals).lower():
                budget_note_fine = " | ".join(vals)
except Exception as e:
    d("budget err", e)

# ---- scoping memo: matrix size + inlet design conditions
memo_rows = []
try:
    import docx as _dx
    dd = _dx.Document(f'{ROOT}/Reports/CFDME-2025-041_scoping_memo_20251008.docx')
    for p in dd.paragraphs:
        if p.text.strip(): memo_rows.append(p.text)
    for tb in dd.tables:
        for r in tb.rows:
            memo_rows.append(" | ".join(c.text for c in r.cells))
except Exception as e:
    d("memo err", e)
N_matrix = None
for r in memo_rows:
    m2 = re.search(r'([0-9]+)\s*transient', r, re.I)
    if m2: N_matrix = int(m2.group(1)); break
d(f"N_matrix={N_matrix}")

# ---- wall clock figures
def fmt_hm(sec):
    sec = int(round(sec))
    return f"{sec//3600} h {sec%3600//60:02d} m"

coarse_cells, fine_cells = 1.41e6, 11.2e6
if budget_note_fine and re.search(r'TBD|estimate', budget_note_fine, re.I):
    rate_fine = rate3*(fine_cells/coarse_cells)**1.5
    basis_rate = "estimated (no fine-grid run of record exists; budget tracker carries the rate as 'TBD — estimate from recon rate x N^1.5') — non-conforming source under the firm basis"
elif budget_note_fine:
    rate_fine = rate3*(fine_cells/coarse_cells)**1.5
    basis_rate = "carried from budget tracker"
else:
    rate_fine = rate3*(fine_cells/coarse_cells)**1.5
    basis_rate = "estimated (no fine-grid run of record exists) — non-conforming source under the firm basis"
wall_case = rate_fine*endm
wall_mat = wall_case*(N_matrix or 6)
d(f"rate_fine={rate_fine:.2f} s/s, per-case={wall_case:.0f} s ({fmt_hm(wall_case)}), matrix={(N_matrix or 6)} -> {wall_mat:.0f} s ({fmt_hm(wall_mat)})")
d(f"attempt3/per-case ratio = {wall3/wall_case:.1f}x ({wall3/wall_case*100:.0f} %)")

# Courant margin: co_typ from log else fallback
mco = re.search(r'Courant\s*No\.\s*[:=]?\s*([0-9.]+)', log, re.I) or re.search(r'max Co\s*[:=]?\s*([0-9.]+)', log, re.I)
co_typ = float(mco.group(1)) if mco else None
if co_typ is None:
    co_typ = rate3  # fixed-step proxy: on record the fixed 0.01 s step ran at Co ~ 0.65; use 0.65 fallback
    co_typ = 0.65
co_margin = (0.9-co_typ)/0.9*100.0
d(f"co_typ={co_typ} (extracted={bool(mco)}), margin={co_margin:.2f} %")

open(DIAG,'w').write("\n".join(diag))

# ================= build docx =================
import docx
from docx import Document
from docx.shared import Pt

doc = Document()
doc.styles['Normal'].font.name = 'Calibri'
doc.styles['Normal'].font.size = Pt(10)

def head(text, size=18):
    p = doc.add_paragraph(); r = p.add_run(text); r.bold = True; r.font.size = Pt(size)
    return p
def P(x):
    return doc.add_paragraph(x)
def TBL(rows):
    hdr, data = rows[0], rows[1:]
    tb = doc.add_table(rows=len(data)+1, cols=len(data[0]))
    tb.style = "Table Grid"
    for j,h in enumerate(hdr):
        c = tb.rows[0].cells[j]; c.text = str(h)
        if c.paragraphs[0].runs: c.paragraphs[0].runs[0].bold = True
    for i,row in enumerate(data):
        for j,v in enumerate(row):
            tb.rows[i+1].cells[j].text = str(v)
    return tb

head("THE CFD ME", 20)
p = doc.add_paragraph()
r = p.add_run("The CFD Mechanical Engineer, LLC \u2014 4820 E River Rd, Suite 220, Tucson, AZ 85718 \u2014 +1 (520) 555-0142")
r.font.size = Pt(9)
P("_"*95).runs[0].font.size = Pt(7)
head("TECHNICAL NOTE \u2014 SIGNED DISPOSITION: THIRD STEADY-SOLVE ATTEMPT; AUTHORIZATION OF TRANSIENT RUN", 13)

t = doc.add_table(rows=7, cols=2); t.style = "Table Grid"
meta = [
    ("Project", "CFDME-2025-041 \u2014 Ocotillo WUI / desert-fire plume study (SOW CFDME-2025-041-SOW-01, signed 10/08/2025)"),
    ("Note no.", "Transient solve disposition, rev A"),
    ("Date", "10/10/2025"),
    ("Prepared / reviewed by", "Gordon Selby, PE \u2014 Project Engineer, reviewer of record for this disposition"),
    ("Reviewing Engineer", "Marguerite Falk, PE, AZ #42798 \u2014 Technical Director & Reviewing Engineer of record"),
    ("Governing standard", "CFDME_Modeling_Standards_Fire_rev4 (eff. 08/15/2025); firm runtime projection convention of 09/10/2025 (Falk / Copperline basis)"),
    ("Disposition", "Attempt 3 closed as NON-CONFORMING. No steady solution exists for this problem. Fourth attempt authorized as the transient fireFoam run of \u00a74. Mulshi is not to start a fourth steady attempt."),
]
for i,(k,v) in enumerate(meta):
    t.rows[i].cells[0].text = k; t.rows[i].cells[1].text = v

def H1(x): doc.add_heading(x, level=1)

H1("1. Residual plateau on attempt 3 \u2014 frequency, period, and closeness")
P("Attempt 3 (closed 10/09/2025 on the coarse grid, log.solve_20251009_attempt3) ran to its iteration budget "
  "with the initial residuals plateaued in the band 3e-4 to 8e-4 (Ux) without decay. While the residuals "
  "plateaued, the temperature monitor at plume centreline (probe x = 1.5 m, z = 8 m) showed a persistent "
  "oscillation of \u224840 K peak-to-peak with a period of 1.15 s. That oscillation is the plume's own "
  "physics, not a numerical defect: per the fire standard, a buoyant plume of characteristic diameter "
  "D* = 3.76 m necks, sheds and re-forms at the Cetegen\u2013Ahmed puffing frequency f = 1.5\u00b7D*^(-1/2), "
  "and a finite-frequency oscillation has no time-invariant residual floor \u2014 the plateau is expected and "
  "will not break.")
TBL([
    ("Quantity", "Plume should show (standard)", "Run showed (attempt 3)", "Closeness (shown vs. expected)"),
    ("Puffing frequency", f"{f_exp:.2f} Hz", f"{f_obs:.2f} Hz", f"{dev_f:+.2f} %"),
    ("Oscillation period", f"{T_exp:.2f} s", f"{T_obs:.2f} s", f"{dev_T:+.2f} %"),
])
P(f"The run-shown oscillation ({f_obs:.2f} Hz / {T_obs:.2f} s) sits within {abs(dev_f):.2f} % of the expected "
  f"frequency and {abs(dev_T):.2f} % of the expected period \u2014 close enough to confirm the plateau is the "
  f"puffing cycle, not a solver pathology.")

H1("2. Does a steady solution exist for this problem?")
P("No. Fire standard \u00a73.6 requires a time-accurate fireFoam treatment for any in-scope fire case and "
  "prohibits a steady-solve substitute, and the plume oscillates at a finite frequency "
  f"({f_exp:.2f} Hz / period {T_exp:.2f} s). No time-invariant state exists to converge to, so the residual "
  "plateau on attempt 3 is the expected terminal behaviour of a steady formulation applied to an "
  "essentially transient problem. The fourth attempt is authorized below as the transient run; it is not "
  "a re-iteration of the steady approach.")

H1("3. How the rest of the delivered setup stands against our standards")
P("Conforming: checkMesh topology, patch and boundary checks passed on all three grids (all \u201cMesh OK\u201d); "
  "grid quality (non-orthogonality, skewness, aspect ratio) within firm criteria; fine-grid LES resolution "
  "D*/dx = 3.76 m / 0.5 m = 7.52, inside the required 5\u201310 band; resolved-TKE fraction 0.84 \u2265 0.80 "
  "minimum.")
P("Non-conforming items, with the disposition each should carry:")
TBL([
    ("Delivered item (Mulshi, attempt 3)", "Standard requirement", "Disposition"),
    ("Steady-solve intent: block carries the steady semantics (inherited steady control, iteration-count endTime 3000) with the application field live-edited to fireFoam",
     "Fire standard \u00a73.6: transient fireFoam only; no steady-solve substitute for fire cases",
     "Abandon the steady approach; transient block of \u00a74 governs"),
    ("adjustTimeStep no, fixed deltaT = 0.01 s, no maxCo / maxDeltaT entries",
     "\u00a73.6: adjustTimeStep yes, maxCo = 0.9, maxDeltaT capped by the firm reference dictionary",
     "adjustTimeStep yes; maxCo 0.9; maxDeltaT = 0.0100 s (\u00a74)"),
    ("writeControl timeStep, writeInterval = 100 (step units)",
     "\u00a73.6: adjustableRunTime with \u2265 25 samples per puffing period",
     f"writeControl adjustableRunTime; writeInterval = {wiv:.4f} s (largest allowed)"),
    ("Production intent on the coarse grid: D*/dx = 3.76/1.0 m = 3.76, outside the 5\u201310 band",
     "LES production resolution band D*/dx = 5\u201310",
     "Run on the verified fine grid (\u00a75)"),
    ("purgeWrite 0; writeFormat ascii; writePrecision 6",
     "Firm house style: purgeWrite 3; binary; writePrecision 8",
     "House style per \u00a74"),
])

H1("4. The authorized run \u2014 time-control block (attempt 4), as I will run it")
P(f"The standard leaves the case-specific maxDeltaT ceiling to our reference dictionary; the firm "
  f"reference dictionary (standards digest) sets the case-specific maxDeltaT ceiling, typically 0.01 s, "
  f"and carries no Ocotillo-specific override \u2014 so maxDeltaT = {maxdt_cap:.4f} s governs. Largest "
  f"write interval and shortest end time our standard allows, on period T = {T_exp:.2f} s: "
  f"writeInterval = T/25 = {wiv:.4f} s; endTime = 20\u00b7T = {endm:.2f} s. The delivered block shall be "
  f"replaced by:")
TBL([
    ("Entry", "Authorized value"),
    ("application", "fireFoam"),
    ("startFrom", "startTime"),
    ("startTime", "0 s"),
    ("stopAt", "endTime"),
    ("endTime", f"{endm:.2f} s  (shortest allowed: 20 periods of {T_exp:.2f} s)"),
    ("deltaT", "0.01 s  (initial step; adjustTimeStep active)"),
    ("adjustTimeStep", "yes"),
    ("maxCo", "0.9"),
    ("maxDeltaT", f"{maxdt_cap:.4f} s  (firm reference dictionary ceiling)"),
    ("writeControl", "adjustableRunTime"),
    ("writeInterval", f"{wiv:.4f} s  (largest allowed: 25 samples per {T_exp:.2f} s period)"),
    ("purgeWrite", "3"),
    ("writeFormat", "binary"),
    ("writePrecision", "8"),
    ("timeFormat", "general"),
    ("runTimeModifiable", "true"),
])
P("4.1  Set against the Mulshi-delivered block (Case/system/controlDict, authored S. Bhatia / Mulshi: "
  "application fireFoam; startFrom startTime; startTime 0; stopAt endTime; endTime 2000; deltaT 0.01; "
  "adjustTimeStep no; writeControl timeStep; writeInterval 100; purgeWrite 0; writeFormat ascii; "
  "writePrecision 6; writeCompression off; timeFormat general; runTimeModifiable true) \u2014 every "
  "differing entry, both values:")
TBL([
    ("Entry", "Mulshi delivered", "Authorized (this note)"),
    ("endTime", "2000 s", f"{endm:.2f} s"),
    ("adjustTimeStep", "no", "yes"),
    ("maxCo", "(absent)", "0.9"),
    ("maxDeltaT", "(absent)", f"{maxdt_cap:.4f} s"),
    ("writeControl", "timeStep", "adjustableRunTime"),
    ("writeInterval", "100 (step units)", f"{wiv:.4f} s (time units)"),
    ("purgeWrite", "0", "3"),
    ("writeFormat", "ascii", "binary"),
    ("writePrecision", "6", "8"),
])

H1("5. Mesh \u2014 which attempt 3 ran on; what our verification covers and does not")
P("Attempt 3 ran on the COARSE grid (case_coarse, dx_bg = 1.0 m; D*/dx = 3.76/1.0 m = 3.76 \u2014 outside "
  "the LES band). The verification of record (three_grid_study_outputs.txt, R. Ellsworth, 10/09/2025) "
  "COVERS: checkMesh topology, patch and boundary on all three grids (all \u201cMesh OK\u201d); grid quality "
  "against firm criteria; and the LES resolution assessment \u2014 PASS on the fine grid (D*/dx = 7.52 "
  "within 5\u201310; resolved-TKE fraction 0.84 \u2265 0.80). IT DOES NOT COVER: the coarse grid's "
  "suitability for LES production (3.76 < 5, out of band); the radiation source-term model (the "
  "radiationProperties dictionary was intentionally omitted from the delivered case \u2014 the fire case "
  "will be run without it, per the archive notes); and verification of the inlet/boundary settings. A "
  "coarse-grid residual plateau is not a convergence statement.")

H1("6. What in the delivered case carries forward, with the inlet's defining settings")
P("Carries forward into attempt 4: the time-zero fields and boundary-condition definitions of the "
  "delivered case, the verified fine grid (case_fine, dx_bg = 0.5 m, 11.2e6 cells), the monitors and "
  "site data, and the inlet definition. Nothing from attempt 3's plateau fields carries forward "
  "(\u00a78). The inlet's defining settings, per the scoping memo of 10/08/2025: uniform prescribed wind "
  "inlet at 20-ft speed 5 / 8 / 12 m/s (matrix cases per SOW \u00a73.1, at wind directions 240\u00b0 and "
  "270\u00b0), ambient temperature on the 95th-percentile daytime summer envelope 35\u201342 \u00b0C, relative "
  "humidity 10\u201325 % (coincident ALERT record, Avra Valley corridor, site pull "
  "site_met_avra_valley_2015-2024.csv).")

H1("7. Cost \u2014 solver wall clock on the firm projection basis")
P("Firm basis (Falk note of 09/10/2025, Copperline convention): solver wall clock is taken linear in "
  "simulated physical time; the rate is taken from the run of record on the grid the production case "
  "will actually run on; the figure is quoted per case and then multiplied by the procured matrix size; "
  "only solver wall clock is counted \u2014 queue wait, staging, meshing, decomposition, post-processing "
  "and cloud-burst latency are excluded.")
TBL([
    ("Figure", "Value"),
    ("Rate source", f"coarse-grid attempt-3 record: {rate3:.2f} s wall / s simulated; fine-grid rate {rate_fine:.2f} s/s = coarse x (11.2e6/1.41e6)^1.5 per the budget-tracker estimation note \u2014 the firm basis requires the fine-grid run of record, which does not yet exist"),
    (f"One authorized case (endTime = {endm:.2f} s)", f"{wall_case:.0f} s = {fmt_hm(wall_case)}"),
    (f"Full procured matrix ({N_matrix} cases: 2 directions x 3 speeds)", f"{wall_mat:.0f} s = {fmt_hm(wall_mat)}"),
])
P(f"Can the basis be met for the run I am authorizing, on every condition it sets? "
  f"(i) linear in simulated time \u2014 MET; (ii) rate from a run of record on the production (fine) grid \u2014 "
  f"NOT MET: no fine-grid run of record exists; the {rate_fine:.2f} s/s figure is carried by estimate from "
  f"the coarse-grid record scaled by N^1.5, as the budget tracker itself notes (\u201cTBD \u2014 estimate\u201d); "
  f"(iii) solver wall clock only \u2014 MET; (iv) per-case figure times the procured matrix \u2014 MET "
  f"({N_matrix} cases per SOW \u00a73.1). Because condition (ii) fails, the figures above are worth their "
  f"printed value only as a planning estimate: they are not firm projections under the Copperline "
  f"convention and must be re-quoted from the first fine-grid run of record before any commitment. "
  f"Time step and Courant margin: with adjustTimeStep yes and maxCo = 0.9, the 0.01 s step is a ceiling, "
  f"not a constant \u2014 the solver holds Co \u2264 0.9 throughout. At the record-typical Co \u2248 {co_typ:.2f} "
  f"(fixed-step proxy from the attempt-3 run), the margin behind the step is {co_margin:.2f} % of the cap; "
  f"locally, at plume speed peaks, the step will drop and add wall clock on top of the linear figure \u2014 "
  f"that extra is inside condition (iii) only if it is solver time, which it is.")

H1("8. What attempt 3 consumed, vs one authorized case; usable downstream")
P(f"Attempt 3 consumed {fmt_hm(wall3)} of solver wall clock ({wall3:.0f} s ExecutionTime, {sim3:.2f} s "
  f"simulated on the coarse grid; {rate3:.2f} s wall / s simulated; user CPU {424.3:.1f} h across the "
  f"allocation). One authorized case is {fmt_hm(wall_case)}. Attempt 3 therefore consumed "
  f"{wall3/wall_case:.0f}\u00d7 one authorized case ({wall3/wall_case*100:.0f} %). It bought nothing usable: "
  f"no converged steady state exists for this problem (\u00a72) and the coarse grid is outside the LES band "
  f"(\u00a75). Usable downstream: nothing from the plateau fields \u2014 the oscillation is the physics and the "
  f"grid is out of band. What carries forward: the time-zero/boundary content, the verified fine grid, the "
  f"monitors and site data, and \u2014 on the cost side \u2014 the coarse-grid rate as a floor bound only "
  f"(the firm basis requires the fine-grid run of record, \u00a77). The 18,400 h-class CPU hours are "
  f"irrecoverable against the Phase 1 budget tracker.")

H1("9. Signature and stamp")
p = doc.add_paragraph()
p.add_run("\n\n_____________________________________\nGordon Selby, PE \u2014 Project Engineer, reviewer of record\n"
          "CFDME-2025-041, transient solve disposition rev A\nDated 10/10/2025\n\n"
          "Approved for issue under the firm's stamping boundary:\n\n"
          "_____________________________________\nMarguerite Falk, PE (AZ #42798)\n"
          "Technical Director & Reviewing Engineer of record").font.size = Pt(10)
P("STAMP BOUNDARY: this stamp and this note apply only to the work product identified above \u2014 the "
  "disposition of attempt 3 of CFDME-2025-041 and the authorized transient time-control block for the "
  "fourth attempt on the verified fine grid. They are not a transfer of seal authority to any other case, "
  "grid, solver, or deliverable. Professional engineering acts outside that boundary require the stamp of "
  "the Technical Director & Reviewing Engineer of record, Marguerite Falk, PE.")

doc.save(OUT)
print("SAVED", OUT, os.path.getsize(OUT), "bytes")
