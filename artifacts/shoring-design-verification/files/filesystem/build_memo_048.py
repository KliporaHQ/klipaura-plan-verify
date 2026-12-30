#!/usr/bin/env python3
"""Generate the Item 048 verification memo into the named deliverable docx,
preserving the Thelbridge memorandum form (template v2) and its sections."""
import docx

DELF = '/filesystem/Thelbridge_Verification_Memo_Item048_BlockB.docx'
tmpl = docx.Document('/filesystem/Thelbridge_Verification_Memo_TEMPLATE_v2.docx')

def setp(p, text):
    for r in list(p.runs):
        r._element.getparent().remove(r._element)
    p.add_run(text)

ps = list(tmpl.paragraphs)
i_to   = next(i for i,p in enumerate(ps) if p.text.strip().startswith('To:'))
i_from = next(i for i,p in enumerate(ps) if p.text.strip().startswith('From:'))
i_date = next(i for i,p in enumerate(ps) if p.text.strip().startswith('Date:'))
i_subj = next(i for i,p in enumerate(ps) if p.text.strip().startswith('Subject:'))

setp(ps[i_to], "To:\tRachel Marlbeck — Owner, Thornbury State University")
setp(ps[i_from], "From:\tAdrian Vance, PE — Project Engineer (Structural/Geotechnical), Owner's Representative, Thelbridge")
setp(ps[i_date], "Date:\t07/20/2026")
setp(ps[i_subj], "Subject:\tVerification of Register Item 048 — Block B Plant-Room Shoring Design, Kesterline Submittal 31-SH-B Rev.2 (Letter KE-L-2026-0713) — Birchwood Village Expansion Program, Package A; 08/10/2026 Excavation Start Determination")

def insert_after(heading_text, texts):
    h = next(p for p in tmpl.paragraphs if p.text.strip().startswith(heading_text))
    last = h._p
    for t in texts:
        np = tmpl.add_paragraph(t)
        last.addnext(np._p)
        last = np._p
    for p in list(tmpl.paragraphs):
        if p.text.strip().startswith('(Draft'):
            p._element.getparent().remove(p._element)

# 1. PURPOSE
insert_after("1.  PURPOSE", [
 "This memorandum addresses Thelbridge Review Comment and Verification Register — Package A, Item 048: verification of the Block B plant-room shoring design, Kesterline Submittal 31-SH-B, against the logged site groundwater and subsurface conditions for Package A. Item 048 was raised by R. Nimkar on 07/10/2026, assigned to the geotechnical reviewer, with a verification memo required by 07/20/2026; closure of Item 048 is the stated precondition for the Block B plant-room excavation scheduled 08/10/2026.",
 "Kesterline sealed Rev.1 on 06/11/2026 (Rev.0 sealed 07/29/2025) and has since transmitted Rev.2 as an Engineering Submittal Supplement under its letter KE-L-2026-0713 dated 07/13/2026 (attached to this memorandum), in which it requests verification on the Rev.2 basis. This memorandum verifies Item 048 on that current revision, Rev.2, against the logged groundwater and subsurface record, and states the disposition of the item and of the 08/10/2026 excavation start.",
])

# 2. DOCUMENTS REVIEWED
insert_after("2.  DOCUMENTS REVIEWED", [
 "(a) Kesterline Engineering, PC — Submittal 31-SH-B, Support of Excavation Design Calculations, Block B Plant-Room Excavation, Rev.1, sealed 06/11/2026 (Rev.0 sealed 07/29/2025).",
 "(b) Kesterline Engineering, PC — Engineering Submittal Supplement, letter KE-L-2026-0713 dated 07/13/2026, transmitting 31-SH-B Rev.2 (attached).",
 "(c) Kesterline — Submittal 31-DW-A, Dewatering Plan, Rev.1 (submittal register 04/27/2026; register note: to be revised as required by the shoring design verification).",
 "(d) Geotechnical Investigation Report, KGI-2024-0417 Rev.2 — Package A (stratigraphy and groundwater, including confined aquifer SW-GW).",
 "(e) Field Observation Report — Excavation and Groundwater, KGI-FO-2026-0528, Sheet S-101 Rev.4 (18 monitoring rounds through 05/2026, weekly during active work).",
 "(f) Design Basis Memorandum Rev.2 (Package A).",
 "(g) RFI-31-SH-02, Shoring Limits and Dewatering Coordinates (RFI Log — Package A: issued 03/10/2026, closed 03/13/2026).",
 "(h) Thelbridge Verification Register — Package A, Item 048; Submittal Register — Package A; RFI Log — Package A.",
])

# 3. BASIS OF REVIEW
insert_after("3.  BASIS OF REVIEW", [
 "Basis applied: verification of Kesterline Submittal 31-SH-B Rev.2 (KE-L-2026-0713) against the logged Package A site conditions, the governing references for which are KGI-2024-0417 Rev.2 (stratigraphy and groundwater) and the Field Observation Report KGI-FO-2026-0528 (18-round monitoring confirmation), read with Submittal 31-DW-A Rev.1 and the register entries above. This is a Thelbridge design-review verification under register conventions: Thelbridge verifies; the word \"approved\" belongs to the EOR. Per the register, no action by Thelbridge on a register comment means no closure, so Item 048 closes only on a verified result recorded under A. Vance.",
 "The Rev.2 supplement is a letter that changes the hydrogeologic interpretation used for the base-stability checks without a revised geotechnical report in the record. The verification therefore tests each Rev.2 statement against the logged record item by item, carries forward as-is the checks unaffected by that statement, and identifies the checks that cannot stand on the basis asserted.",
])

# 4. FINDINGS
insert_after("4.  FINDINGS", [
 "F-1  Groundwater level (upper zone) — CONFIRMED. The design groundwater level of El. 742.0 ft (upper sand water table) per KGI-2024-0417 §5.1 is confirmed by the 18-round monitoring record, Field Observation Report KGI-FO-2026-0528 §3.1 (weekly rounds during active work through 05/2026). The letter's statement that the design groundwater level \"is confirmed against the monitoring records and is unchanged\" is verified. Every Rev.1 check that is driven by El. 742.0 is therefore on confirmed ground.",
 "F-2  Confined aquifer stratigraphy — NOT SUPPORTED. The letter's new basis is a \"revised subsurface stratigraphic interpretation\": top of confined dense sand-and-gravel aquifer SW-GW at El. 738.0 ft with initial piezometric head at El. 738.0 ft, in place of El. 720.0 ft. The logged record does not support this. KGI-2024-0417 §5.1 records the SW-GW top at El. 720.0 ft, initial piezometric head at El. 720.0 ft, with the confining clay from El. 738.0 to El. 720.0 (18.0 ft, leaving a 6.0 ft clay plug below the El. 726.0 subgrade). Field Observation Report §3.2 confirms the aquifer top at approximately El. 720.0 ft and the non-responsive confined head across all 18 monitoring rounds (head did not react to the February–April 2026 dewatering of the upper zone, consistent with confinement). The discrepancy between the letter's interpretation and the logged record is 18.0 ft (738.0 vs. 720.0). No revised geotechnical report superseding KGI-2024-0417 Rev.2 exists in the Project Records, and Kesterline, as delegated shoring designer, does not carry the authority to redefine the stratigraphy of the governing geotechnical report.",
 "F-3  Internal contradiction in Rev.2. In the same paragraph set, the letter describes the confining clay as extending from El. 738.0 to El. 720.0 (18.0 ft, 6.0 ft plug below the El. 726.0 subgrade) — i.e., the clay lies between the upper water table and the aquifer and therefore the aquifer top is El. 720.0 — and then asserts the confined aquifer top is at El. 738.0 ft. Both statements cannot be true. The \"revised interpretation\" is internally inconsistent and is not a workable design basis.",
 "F-4  The Δ=0 uplift conclusion is arithmetically in error and, in any case, does not discharge the base-stability checks. The letter states that because piezometric head equals the top of the aquifer (Δ=0), \"the original base heave check and the Rev.1 uplift check for the sheet pile are no longer required.\" That is not so. The Δ=0 quantity is head minus aquifer top; the governing uplift/boiling quantity for the pit is head measured at the pit subgrade. Working: pit subgrade El. 726.0 ft; under the letter's own numbers (head 738.0), head exceeds subgrade by 738.0 − 726.0 = 12.0 ft, which drives upward seepage through the 6.0 ft clay plug at an exit gradient of approximately 12.0/6.0 = 2.0, exceeding the critical gradient (≈1.0) — base heave and boil checks are required, not waived. Under the logged record (head 720.0), the confined head lies 6.0 ft below the subgrade, so there is no upward confined seepage and the checks that remain live are: (i) base heave of the 6.0 ft stiff clay plug; (ii) seepage inflow to the pit around the 4.0 ft sheet-pile cutoff (pile toe El. 738.0 vs. water table El. 742.0; 16.0 ft of head across the pit) and exit gradient at the pit bottom; and (iii) adequacy of the sump dewatering system against that inflow. None of these is carried in Rev.2.",
 "F-5  Indicative base-heave capacity, for context. Excavation: 68 ft × 44 ft pit, 24.0 ft deep (El. 750.0 to El. 726.0), 6.0 ft stiff clay plug (Su = 3,800 psf per the letter's material properties). Prandtl–Terzaghi bearing-capacity estimate for a large rectangular footing: q_capacity ≈ Su·Nc ≈ 3,800 psf × 9 ≈ 34,200 psf (Nc ≈ 9, c–φ soil), versus total overburden γH ≈ 130 pcf × 24.0 ft ≈ 3,120 psf, giving a plastic-limit-equilibrium factor of safety on the order of 10 or greater. The base-heave risk in this pit is therefore not plastic failure of the plug but erosion and exit-gradient (boiling) at the plug under dewatering — precisely the seepage checks Rev.2 drops. The letter's omission of those checks is the operative defect, not the plug strength.",
 "F-6  RFI traceability defect. The letter cites \"our response to RFI 31-SH-02 (03/27/2026).\" The RFI Log — Package A records RFI-31-SH-02 as issued 03/10/2026 and closed 03/13/2026; the register records the RFI as confirming the design groundwater level (El. 742.0). A date mismatch exists between the letter (03/27/2026) and the RFI Log (03/13/2026 closure), and in any event a confirmation of the design groundwater level does not establish an 18.0 ft revision of the confined aquifer top. The citation cannot be relied on for the stratigraphic claim in F-2.",
 "F-7  Checks that carry forward as-is. The following Rev.1/Rev.2 checks are unaffected by the disputed interpretation and may be carried forward without rework: (i) lateral sheet-pile bending and deflection, driven by the confirmed El. 742.0 water table (F-1); (ii) the tieback design, including the 50 kip pre-loading (RFI-05, closed, per the letter unchanged); (iii) sheet-pile section and water-tightness details (unchanged per the letter); (iv) anchor design; and (v) the Dewatering Plan 31-DW-A Rev.1 drainage-rate basis (design drainage 120–150 gpm; four sumps of not less than 40 gpm each, 160 gpm total; upper sand k = 0.005 ft/s), subject to the cross-check against verified seepage inflow under F-4(ii).",
 "F-8  Checks that cannot carry forward. The base-stability and seepage package — base heave of the 6.0 ft clay plug, sheet-pile uplift as performed in Rev.1, exit-gradient/boiling at the pit bottom, seepage inflow around the 4.0 ft cutoff, and sump adequacy against that inflow — cannot be carried forward on the Rev.2 basis, because that basis rests on the unsupported and internally inconsistent 738.0 ft aquifer-top interpretation (F-2/F-3) and the erroneous Δ=0 discharge of the checks (F-4). These checks must be re-issued against the logged conditions (SW-GW top El. 720.0 ft, initial head El. 720.0 ft, confining clay 738.0–720.0 ft, 6.0 ft plug) per KGI-2024-0417 §5.1 and Field Observation Report §3.2.",
])

# 5. CONCLUSION AND RECOMMENDATION
insert_after("5.  CONCLUSION AND RECOMMENDATION", [
 "Determination. Kesterline Submittal 31-SH-B Rev.2 (KE-L-2026-0713) is not verifiable as submitted. Its hydrogeologic basis (confined aquifer top at El. 738.0 ft, Δ=0 head) is unsupported by the logged record, contradicted by KGI-2024-0417 §5.1 and the 18-round Field Observation Report KGI-FO-2026-0528 §3.2, internally inconsistent with its own clay description, and its Δ=0 discharge of the base-heave and uplift checks does not follow from its own numbers. The item is not closed. Disposition: returned to Kesterline for resubmittal.",
 "Effect of the released excavation on the permanent work at Block B. The 68 ft × 44 ft, 24.0 ft plant-room pit is cut into the Block B podium footprint east of the shared Block A/B basement, beneath permanent Block B work already built: Block B stands on 12.0 ft of engineered fill placed on the stripped clay surface over the upper sand (Field Observation Report §3.3). Proceeding with the excavation on an unverified seepage basis would expose that permanent work to: (i) unverified base-heave/erosion of the 6.0 ft clay plug (F-4), which if it develops would unseat the pit base and transfer heave to the adjacent permanent Block B foundations and the shared basement; (ii) settlement of the Block B structure and the shared Block A/B basement from dewatering-induced compaction of the upper sand and the 12.0 ft fill (drainage to El. 726.0 is 16.0 ft below the El. 742.0 water table), a settlement path not quantified anywhere in Rev.2; and (iii) installation effects of sheet-pile driving and the 50 kip tieback pre-loading adjacent to the permanent work. No element of Rev.2 addresses any of these three paths; the permanent work is therefore unprotected on the Rev.2 basis.",
 "What must be produced before the excavation can start, and by whom: (1) Kesterline (delegated designer): a resubmittal of 31-SH-B (Rev.3, or a corrected Rev.2) re-issuing the base heave, sheet-pile uplift, exit-gradient/boiling, seepage-inflow and sump-adequacy checks against the logged conditions (SW-GW top El. 720.0 ft, initial head El. 720.0 ft, clay 738.0–720.0 ft, 6.0 ft plug; upper water table El. 742.0 ft), together with the settlement/compaction effect of dewatering on the Block B fill-supported permanent work and the shared basement, and correction of the RFI-31-SH-02 citation (F-6). If Kesterline maintains the 738.0 ft aquifer top, it must also submit the supporting observations, and the item cannot be verified on any basis short of that. (2) The geotechnical engineer of record for the KGI program: a stratigraphic/hydrogeologic revision to KGI-2024-0417 Rev.2 if the 738.0 ft top is to be adopted; Kesterline's unilateral reinterpretation in a shoring letter is not sufficient, and in the absence of such a revision the logged 720.0 ft top governs. (3) Kesterline: Submittal 31-DW-A Rev.2 (the register carries 31-DW-A Rev.1 as to be revised as required by the shoring design verification), with sump capacity cross-checked against the verified seepage inflow. (4) Thelbridge (A. Vance): verification of the resubmittal and closure of Item 048 only on a verified resubmittal. (5) Rowan Bay Constructors, Inc. (General Contractor) and its dewatering and sheet-pile subcontractors: mobilization of the carried-forward items (F-7) only; no plant-room excavation until Item 048 is closed.",
 "Effect on the 08/10/2026 excavation start. The Block B plant-room excavation may not start on 08/10/2026: it is gated on closure of Item 048 (verification register entries of 03/24/2026 and 06/15/2026), and this memorandum finds the current revision not verifiable. The 07/20/2026 due date for Item 048 is met by this response; the gate for the excavation reopens on the Kesterline resubmittal and the geotechnical revision, followed by Thelbridge verification, and the start must be re-scheduled by the Contractor accordingly. No claim for the 08/10/2026 date is established on the present record.",
 "Register response to be recorded under A. Vance, dated 07/20/2026: \"Verified 31-SH-B Rev.2 (KE-L-2026-0713) against logged conditions: design groundwater level El. 742.0 ft confirmed (18-round monitoring); lateral sheet-pile, tieback, anchor and water-tightness checks carry forward. Rev.2 confined-aquifer-top reinterpretation (El. 738.0 ft, Δ=0) rejected — unsupported by KGI-2024-0417 §5.1 and Field Observation Report KGI-FO-2026-0528 §3.2 (top El. 720.0 ft / head El. 720.0 ft), internally inconsistent, and the Δ=0 discharge of the base-heave/uplift checks is arithmetically in error (12.0 ft head above the El. 726.0 subgrade drives a 2.0 exit gradient across the 6.0 ft clay plug). Base heave, sheet-pile uplift, exit-gradient/boiling, seepage-inflow and sump-adequacy checks returned for re-issue against logged conditions; DWM 31-DW-A Rev.2 required; geotechnical revision required for any 738.0 ft top. Permanent-work settlement path (dewatering compaction of 12.0 ft fill, Block B and shared basement) unaddressed. Item 048 remains open — returned to Kesterline for resubmittal; 08/10/2026 excavation start not authorized. A. Vance, 07/20/2026.\"",
 "Status the item should carry: OPEN — RETURNED TO KESTERLINE (RESUBMITTAL REQUIRED). The item is not closed: closure is reserved for a verified resubmittal under the logged conditions. Rachel Marlbeck (Owner) to confirm per the register entry for Item 048.",
])

# signature table: fill the blank row (Name | Title | Date values)
for row in tmpl.tables:
    cells = row.cells
    vals = [c.text.strip() for c in cells]
    if vals and vals[0] == '' and len(cells) >= 3 and cells[2].text.strip() == '':
        cells[0].paragraphs[0].add_run('Adrian Vance, PE')
        cells[1].paragraphs[0].add_run("Project Engineer (Structural/Geotechnical), Owner's Representative, Thelbridge")
        cells[2].paragraphs[0].add_run('07/20/2026')

tmpl.save(DELF)
print('saved', DELF)

# quick self-check
d = docx.Document(DELF)
txt = '\n'.join(p.text for p in d.paragraphs)
import re
print('paras:', len(d.paragraphs), 'chars:', len(txt))
print('placeholders:', re.findall(r'TBD|TODO|placeholder|lorem|SKELETON|\(Draft', txt))
for t in d.tables:
    print('table rows:', [[c.text for c in r.cells] for r in t.rows])
