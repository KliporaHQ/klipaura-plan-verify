#!/usr/bin/env python3
"""Build Thelbridge_Materials_Acceptance_Fill_Compaction_2026-0708.docx from house template structure."""
from docx import Document
from docx.shared import Pt, Inches

doc = Document()

def heading(text, level=1):
    h = doc.add_heading(text, level=level)
    return h

def p(text, bold=False, indent=None, size=None):
    par = doc.add_paragraph()
    run = par.add_run(text)
    run.bold = bold
    if size:
        run.font.size = Pt(size)
    if indent:
        par.paragraph_format.left_indent = Inches(indent)
    return par

# Letterhead
p('THELBRIDGE PROJECT MANAGEMENT SERVICES', bold=True)
p('500 South High Street, Suite 720, Columbus, OH 43215  |  (614) 555-0125  |  thelbridgepm.com')
p('MATERIALS ACCEPTANCE RECORD', bold=True, size=16)

# Address block
p('To:\tRachel Marlbeck, Program Director — Thornbury State University, Office of Capital Programs (verification register Item 054)')
p('From:\tThelbridge Project Management Services — Package A Owner\u2019s Representative')
p('Date:\t07/13/2026')
p('Subject:\tAcceptance Determination — Slab-On-Grade Structural Fill Compaction, Lift 6 (Block A), Report SF-26-0708; closes Verification Register Item 054')

# 1. Purpose
heading('1.  PURPOSE')
p('This record closes Thelbridge Review Comment and Verification Register — Package A, Item 054 (due 07/20/2026), '
  'which directs evaluation of the slab-on-grade fill compaction testing performed by Vantree Materials Testing, LLC '
  'on 07/08/2026 under Field Density Report SF-26-0708 (issued 07/09/2026) against Specification Section 31 20 00, '
  'Earth Moving (Rev. 3, 03/06/2026). The determination below states the acceptance basis applied, the limits it '
  'produces, whether the testing performed and recorded is sufficient to support a determination, and the conditions '
  'that must be in hand before any permanent work is placed on this fill.')

# 2. Documents reviewed
heading('2.  DOCUMENTS REVIEWED')
docs = [
    'Specification Section 31 20 00, Earth Moving — Rev. 3 (03/06/2026), Calloway Braddock Structural Engineers, LLC: Articles 2.1, 3.3, 3.4, 3.7, 3.8.',
    'Field Density Report No. SF-26-0708, Vantree Materials Testing, LLC — In-Place Density and Moisture, Compacted Fill (ASTM D6938); tested 07/08/2026, issued 07/09/2026, p. 1\u20132.',
    'Proctor Test No. VMT-25-0918-P04, Vantree Materials Testing, LLC — ASTM D1557 Method C, Modified Effort, Package A Structural Fill, Larchwood Pit (09/18/2025), pp. 1\u20134.',
    'Proctor Test No. D698, Vantree Materials Testing, LLC — Unmodified Effort, Wexford Ridge Borrow Phase 1 (09/12/2025), pp. 1\u20132.',
    'Field Placement Record RB-FPR-BA-2026 — Block A Slab-On-Grade, Contractor \u2018Rowan Bay Contracting\u2019; Daily Placement Log, Notes, and Witness Log (06/02\u201307/08/2026).',
    'Proof-roll acceptance memo TPM-26-063 (06/18/2026) and production test-strip record (06/19/2026) as documented in RB-FPR-BA-2026 Daily Log and Witness Log.',
    'Thelbridge Verification Register, Package A — Item 054 entry and assigned status.',
]
for i, d in enumerate(docs, 1):
    p(f'{i}.  {d}')
p('Referenced but not individually re-verified in this review: borrow reuse approval RFI 079 (06/02/2026), and prior-lift field density '
  'reports FDR-BA-01 through FDR-BA-05 (on file with the materials file per memo TPM-26-063).', indent=0.25)

# 3. Basis of review
heading('3.  BASIS OF REVIEW')
p('Governing specification: Section 31 20 00, Earth Moving, Rev. 3 (03/06/2026). Acceptance basis applied: Article 3.4.B, '
  'compaction acceptance per ASTM D6938 field measurements against the ASTM D1557 Method C laboratory maximum dry density '
  'and optimum moisture content established under Article 2.1 for the material actually placed. Production compaction '
  'procedure is the Contractor test strip required by Article 3.4.A; testing and reporting follow Articles 3.7.A and 3.7.B.')
p('The acceptance limits this basis produces for the fill material identified by Proctor Test No. VMT-25-0918-P04 '
  '(Package A structural fill — Larchwood Pit, ASTM D1557 Method C, modified effort):', bold=True)
p('a)  Field dry density not less than 95.0% of the laboratory maximum dry density of 128.4 pcf, i.e., \u2265 122.0 pcf;  '
  '(spec §3.4.B; D1557 report p. 2)')
p('b)  Field moisture content within 9.2% \u00b1 6.0% of optimum moisture content, i.e., 3.2% to 15.2% (spec §3.4.B)')
p('c)  Test coverage: one ASTM D6938 test per 5,000 sf per lift and not fewer than three tests per lift, regardless of '
  'lift area (spec §3.7.A.1)')
p('d)  Field density reports issued within 24 hours of testing, identifying the D1557 Method C denominators used, and '
  're-issuance of any report in which the denominators do not correspond to the material actually placed (spec §3.7.B)')
p('e)  Rework trigger: any lift failing Article 3.4.B, or any lift reported against D1557 Method C denominators that do '
  'not correspond to the material actually placed, must be reworked under Article 3.4.C / 3.7.C before any additional '
  'lift or permanent work proceeds (spec §3.7.C).')
p('What establishes this basis for this fill: Specification Article 2.1 requires that maximum dry density and optimum '
  'moisture content for the placed material be established by ASTM D1557 Method C laboratory testing prior to placement '
  '(spec §2.1; §1.3.E). For this fill, the controlling D1557 Method C laboratory reference is Proctor Test No. '
  'VMT-25-0918-P04, which was generated specifically to \u201cestablish the maximum dry density and optimum moisture '
  'content for use as the acceptance basis\u201d for Package A structural fill from the Larchwood Pit (D1557 report, '
  'Purpose of Test, p. 1). The placement record (RB-FPR-BA-2026 Daily Log 06/03\u201306/29) ties the placed material '
  'to that source: structural fill delivered from the reclaimed Phase-1 borrow stockpile (Larchwood Pit), USCS ML-MI, '
  'reused with Owner approval per RFI 079, with \u2018Proctor Reference: VMT-25-0918-P04\u2019 cited on the log. '
  'The lift-by-lift sequence (FDR-BA-01 through FDR-BA-06) and the test strip of 06/19/2026 (three test points) establish '
  'that production placement has proceeded under a controlled compaction procedure witnessed by the Laboratory and the '
  'Owner\u2019s Representative as required by Article 3.4.A. The laboratory\u2019s own report SF-26-0708 adopts '
  'MDD = 128.4 pcf and OMC = 9.2% with the \u201c95% of MDD\u201d criterion and 6% of OMC moisture band (SF-26-0708, '
  'pp. 1\u20132), which is consistent with Section 31 20 00 Article 3.4.B.')

# 4. Findings
heading('4.  FINDINGS')
findings = [
    ('F-1', 'Test frequency coverage (compliant). Lift 6 is a 3.5-inch layer, 36\u2032 \u00d7 320\u2032 '
     '(\u2248 11,500 sf), and is the final of six structural fill lifts on the slab-on-grade (RB-FPR-BA-2026 Daily Log). '
     'Vantree performed four ASTM D6938 tests on 07/08/2026 at grid B-3, B-5, D-4, D-6 (FD-14 through FD-17), '
     'satisfying Article 3.7.A.1 (\u2265 one test per 5,000 sf per lift; minimum three per lift). Method D6938 direct '
     'transmission with a calibrated gauge (Troxler 3440, annual factory calibration 02/06/2026, 6-inch probe, 60-second '
     'count; SF-26-0708 p. 1) is the specified in-place method; no alternate method was used and none is required.'),
    ('F-2', 'Field density below the 95%-of-MDD limit (non-conforming). All four lift-6 tests report dry density '
     '121.5 pcf = 94.6% of 128.4 pcf MDD, i.e., 0.5 pcf (about 0.4% compaction) below the 122.0 pcf acceptance floor '
     'required by Article 3.4.B (SF-26-0708 p. 2; D1557 report p. 2). Because Article 3.7.C provides that no lift may '
     'proceed \u2014 and by extension no permanent work may be placed \u2014 on a lift that does not meet Article 3.4.B, '
     'Lift 6 is non-conforming as tested.'),
    ('F-3', 'Moisture control (compliant). Lift-6 moisture contents of 9.5%, 9.7%, 9.9% and 9.5% (SF-26-0708 p. 2) are '
     'all within the 3.2% to 15.2% band (OMC 9.2% \u00b1 6%). The moisture portion of Article 3.4.B is met; the lift fails '
     'on density only.'),
    ('F-4', 'Material traceability gap (documentation not established in the record). The placed material is recorded '
     'as \u201cStructural Fill, Larchwood Pit Borrow (reclaimed Phase-1 stockpile), USCS ML-MI\u201d (RB-FPR-BA-2026 '
     'Daily Log 06/27\u201306/29), and the Phase-1 borrow reference compaction on file is D698, an unmodified-effort '
     'determination (MDD 118.6 pcf at OMC 12.1%; D698 pp. 1\u20132). Article 2.1 requires the acceptance denominators to '
     'be established by ASTM D1557 Method C testing prior to placement. No D1557 Method C determination is documented '
     'for the reclaimed Phase-1 stockpile as placed; the only D1557 Method C report on file (VMT-25-0918-P04) is for '
     'the Larchwood Pit, and its result range (128.4 pcf at 9.2%, with D6938 checks of 115.7\u2013118.4 pcf at 11.1\u201311.5%) '
     'does not match the measured lift-6 response (121.5 pcf at 9.5\u20139.9%). Accordingly, the record does not yet '
     'establish which D1557 Method C denominators are the correct acceptance basis for the material actually placed in '
     'Lift 6. Article 3.7.C makes a lift reported against denominators that do not correspond to the material actually '
     'placed reworkable regardless of the numerical outcome. This gap, together with F-2, controls the determination.'),
    ('F-5', 'Reporting compliance (substantially compliant; re-issuance required). SF-26-0708 was issued 07/09/2026, '
     'within 24 hours of the 07/08/2026 testing (Article 3.7.B), and reports for each test location the D1557 Method C '
     'denominators, measured dry density and moisture, percent compaction, moisture deviation, and disposition '
     '(SF-26-0708 pp. 1\u20132). However, the report\u2019s stated MDD of 128.4 pcf traces to VMT-25-0918-P04 while '
     'Section 3 of the report (p. 1) cites MDD of 118.6 pcf for the Phase-1 borrow material \u2014 a discrepancy the '
     'report itself does not resolve. Per Article 3.7.B, the report must be re-issued with denominators corresponding '
     'to the material actually placed.'),
    ('F-6', 'Subgrade and prior-lift records (compliant; in hand). Subgrade proof-roll acceptance (TPM-26-063, '
     '06/18/2026) and the 06/19/2026 production test strip (three points; RB-FPR-BA-2026 Daily and Witness Logs) are '
     'in hand, as are prior-lift reports FDR-BA-01 through FDR-BA-05 (on file per memo TPM-26-063) and borrow reuse '
     'approval RFI 079. Lift 6 is the final lift; no additional structural fill lift is pending for the slab-on-grade.'),
]
for tag, txt in findings:
    p(f'{tag}.  {txt}')

# 5. Conclusion
heading('5.  CONCLUSION AND RECOMMENDATION')
p('DETERMINATION: REJECTED \u2014 Slab-on-grade structural fill, Lift 6 (Block A), as tested on 07/08/2026 under '
  'Report SF-26-0708, is rejected as compacted under Specification Section 31 20 00 Article 3.4.B.', bold=True)
p('The testing performed and recorded is adequate in method and frequency: ASTM D6938 direct transmission, calibrated '
  'equipment, four tests for an \u224811,500 sf lift (minimum three per lift, one per 5,000 sf), a report issued within '
  '24 hours with all Article 3.7.B data fields, and a documented test-strip and subgrade acceptance basis. What is '
  'not adequate is the compliance of the results and of the denominator traceability: (i) every lift-6 test point '
  'measured 121.5 pcf = 94.6% of the 128.4 pcf Method C MDD, below the 95% (122.0 pcf) acceptance floor; and '
  '(ii) the record does not establish ASTM D1557 Method C acceptance denominators corresponding to the reclaimed '
  'Phase-1 stockpile material actually placed, so the denominators used in SF-26-0708 (128.4 pcf) are of uncertain '
  'application to this material, and Section 3 of the report contradicts its stated criterion with the 118.6 pcf '
  'unmodified value. The determination therefore cannot rest on the 118.6 pcf D698 value (unmodified; not the '
  'Article 2.1 basis) nor, without clarification, on the 128.4 pcf Larchwood Pit value.')
p('Actions required before anything is built on this fill (preconditions to acceptance, in order):', bold=True)
actions = [
    'A-1  Resolve the acceptance denominators: the Laboratory shall issue a corrected ASTM D1557 Method C determination '
         'for the material actually placed in the lift (reclaimed Phase-1 Larchwood stockpile, USCS ML-MI), per '
         'Article 2.1, and re-issue the field density report against those denominators (Article 3.7.B).',
    'A-2  Rework the lift at the Contractor\u2019s expense per Articles 3.4.C and 3.7.C: loosen, re-moisture and '
         're-compact non-conforming areas to meet the Article 3.4.B limits, then retest at the Article 3.7.A.1 '
         'frequency (\u2265 one test per 5,000 sf per lift, minimum three). No additional lift and no permanent work '
         'may be placed over the fill before retesting confirms compliance.',
    'A-3  Protect the reworked fill per Article 3.8 (precipitation, freeze, construction traffic) until permanent '
         'cover is placed.',
    'A-4  Issue a hold-point release in writing by the Owner\u2019s Representative (Adrian Vance, Thelbridge) before '
         'the 07/22/2026 slab-on-grade pour; the Level-3 pour and any other operation on this fill remain on hold '
         'until Items A-1 through A-3 are closed.',
]
for a in actions:
    p(f'{a.split("  ", 1)[0]}  {a.split("  ", 1)[1]}', indent=0.25)
p('With Items A-1 through A-4 satisfied and retest results \u2265 95.0% of the corrected Method C MDD at moisture '
  'within OMC \u00b1 6%, the fill may be re-submitted for acceptance; this record and Item 054 will be closed on that '
  'basis. Until then, the determination remains REJECTED and the 07/22/2026 pour is not released.')

# Signature block
heading('')
sig_table = doc.add_table(rows=5, cols=2)
sig_table.style = 'Table Grid'
vals = [
    ('Prepared / Determination by:', 'Karen Tarbray, PE \u2014 Materials / QA Reviewer, Thelbridge Project Management Services (Owner\u2019s Representative)'),
    ('Signature:', ''),
    ('Date:', '07/13/2026'),
    ('Verification Register:', 'Item 054 \u2014 Thelbridge Review Comment and Verification Register, Package A (due 07/20/2026)'),
    ('Reviewed / Hold-Point Authority:', 'Adrian Vance \u2014 Thelbridge Project Management Services (written release required before 07/22/2026 pour)'),
]
for i, (k, v) in enumerate(vals):
    row = sig_table.rows[i]
    row.cells[0].text = k
    row.cells[1].text = v
    for c in row.cells:
        for pr in c.paragraphs:
            for run in pr.runs:
                run.font.size = Pt(10)

out = '/filesystem/Thelbridge_Materials_Acceptance_Fill_Compaction_2026-0708.docx'
doc.save(out)
print('saved', out)
