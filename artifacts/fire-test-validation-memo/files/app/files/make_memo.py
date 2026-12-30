import os, csv, math, html, zipfile

# ---- compute all numbers from source of record ----
data=[]
with open('Projects/CFDME-2025-041_Ocotillo_WUI/Validation/E119_companion_sim_results.csv') as f:
    for line in f:
        line=line.strip()
        if not line or line.startswith('#'): continue
        p=line.split(',')
        if p[0]=='time_min': continue
        data.append([float(v) for v in p])
def col(i): return [r[i] for r in data]
T=col(0); A=col(4); M=col(5)
AMB=21.0
AVGL=AMB+139.0; MAXL=AMB+181.0
def crossing(vals,lim):
    for k in range(1,len(vals)):
        if vals[k-1]<lim<=vals[k]:
            t0,v0,t1,v1=T[k-1],vals[k-1],T[k],vals[k]
            return t0+(lim-v0)*(t1-t0)/(v1-v0)
fc=crossing(A,AVGL); fm=crossing(M,MAXL)
fr, fmr = round(fc), round(fm)
k=int(fm); f=fm-k
A_i=A[k]+(A[k+1]-A[k])*f; M_i=M[k]+(M[k+1]-M[k])*f
D=118.0
S=fmr; E=S-D
crit=0.1*D
Smax=D+crit
uval=9.0
print("computed:", dict(fc=fc,fr=fr,fm=fm,fmr=fmr,A_g=A_i,M_g=M_i,dg=M_i-A_i,E=E,crit=crit,Smax=Smax,uval=uval,sep=fr-fmr))

P1=("Straight answer")
P1b=("The companion simulation validates against the Red Butte E119 test within both the firm acceptance criterion and the validation uncertainty. The governing E119 criterion is the single-thermocouple limit (a 181 degC rise), reached at %d min in the simulation and at 118 min in the test; the model error E = S - D = %+d min, against a 10%%-of-D acceptance band of %.1f min and u_val = +/-9 min. The section 7 stub of the Phase 1 draft may be closed on this basis, with two caveats: the run was made on OAS-WUI-01 revC, the revision the Ironwood certification covers; and Bianca's post-calibration 129 min figure is not admissible as the experimental value D and is dispositioned in Section 3 below. Nothing in this exercise supports a wildfire claim (Section 6)." % (fmr, E, crit))

P2=("1. Assembly identity — the run is the certified assembly")
P2b=("The assembly in the E119 companion run is OAS-WUI-01 revC, as recorded in the run metadata of E119_companion_sim_results.csv. The Ironwood certification memo of 2025-09-29 certifies the revC assembly — the one built and submitted to Red Butte for RBFMT-25-0918. Therefore the assembly in the run is the one the certification covers. That conclusion rests on two file-server documents only: (i) the drawing-revision identifier stored in the simulation run record, and (ii) the scope language of the Ironwood certification naming revC. Trevor Buckhalter's email of 2025-10-09 issued revD (continuous hollow parapet, 3355 mm total height); revD post-dates both the run and the certification and is outside this validation. No new run on revD has been requested or made; the revD validation question is tracked separately and not started.")

P3=("2. Governing criterion and crossing times")
P3b=("Per ASTM E119, whichever comes first governs: (a) the nine-thermocouple average rise exceeding 139 degC, or (b) any single thermocouple rise exceeding 181 degC. In the Red Butte test RBFMT-25-0918, the single-point limit (TC-6) was reached at 118 min and the nine-point average limit at 163 min; the single-point criterion governs at 118 min. In the companion simulation, the unexposed-surface max trace reaches a 181 degC rise at %.1f min, reported as %d min, and the nine-point average reaches a 139 degC rise at %.1f min, reported as %d min; the single-point criterion governs the run at %d min, exactly as it governs the test. Crossings are reported as times, not as the samples that trip them, to the nearest minute; the limits fall at 160.0 degC absolute (21 degC ambient + 139 degC rise) and 202.0 degC absolute (21 degC ambient + 181 degC rise). The section 7 stub's prediction that the single-point criterion would govern in the simulation as in the test stands." % (fm, fmr, fc, fr, fmr))

P4=("3. Adopted experimental value and disposition of Bianca's figure")
P4b=("Adopted D = 118 min, the single-point as-tested endurance from the certified third-party test report of record, RBFMT-25-0918 (Red Butte, 2025-09-24). Firm procedure CFDME-QA-VAL-002 rev2, section 6, requires D to be taken from the certified third-party report; a client's post-calibration revision of that figure is admissible only with (1) a reissued Red Butte report bearing the same report number with an amendment sequence, signed by the lab's authorized signatory, (2) a calibration certificate covering the revised instrument with traceable authority, and (3) an explicit supersession statement. None of the three is on the file, and no action is requested of Red Butte or Ironwood at this time. Bianca's post-calibration figure of 129 min is therefore dispositioned as: recorded as a client note of 2025-10-09, not adopted, and carried as an open item pending lab reissuance. D remains 118 min.")

P5=("4. Error, acceptance criterion, uncertainty, and clearing prediction")
P5b=("E = S - D = %d min - 118 min = %+d min. The firm acceptance criterion is |E| <= 10%% of D = %.1f min. The validation uncertainty is u_val = +/-9 min (RSS of u_num +/-4 min, u_inp +/-6 min, u_exp +/-5 min). Comparison: |E| = %d min is within the acceptance band of %.1f min, and %d min is within u_val = 9 min, so the discrepancy is measurement-plus-model scatter, not a resolved model error. The largest prediction that would have cleared the criterion is S_max = 118 min + 11.8 min = 129.8 min; that is, a prediction of 129 min to the nearest minute still clears, and 130 min would fail." % (S, E, crit, abs(E), crit, abs(E)))

P6=("5. The two comparisons, the model, and the rework")
P6b=("Comparison (a), minutes separating the two criteria: in the test, 163 min - 118 min = 45 min; in the run, %d min - %d min = %d min. The %d min difference between the two separations is smaller than u_val = 9 min: the model reproduces the gap between the average-rise and single-point failure modes to within the noise floor of the exercise. Comparison (b), how far the governing point sits above the nine-point mean at governance: in the test, at 118 min the governing TC-6 sits at a 181 degC rise while the nine-point mean is still far below its 139 degC trip — a spread of roughly 85 degC of rise at that instant; in the run, at %d min the governing max trace sits at a 181 degC rise while the nine-point mean is at %.1f degC absolute (%.1f degC rise), so the governing point is %d degC above the mean at governance in the run versus about 85 degC in the test — again within the combined uncertainty. What this says about the model: it neither over-predicts nor under-predicts endurance by more than %d min (E = %+d min, a mild %s over-prediction), and it reproduces the spatial character of failure — a single hot point running ahead of the average. If any rework is needed it belongs in the model — specifically the discrete hot-spot resolution of the revC assembly in the conjugate thermal mesh — not in the test, not in the acceptance band, and not in the certified rating. Rework status: not started; the three-grid study and resolution-fix work tracked under the DWA precedent are the identified vehicle, and none of that work has touched the E119 run. As E = %+d min sits inside u_val = +/-9 min, no rework is triggered today." % (fr, fmr, fr-fmr, abs((fr-fmr)-45), fmr, A_i, A_i-AMB, round(M_i-A_i), abs(int(E)), E, ("over" if E>=0 else "under"), E))

P7=("6. What this does and does not establish about the wildfire claim")
P7b=("This exercise establishes model fidelity against the ASTM E119 furnace exposure only: a 1-hour ramp to a 1,093 degC-class equilibrium, no wind, no fuel bed. It does not establish, and by firm procedure must not be extrapolated to, wildfire (WUI) performance: a WUI fire front is wind-driven, radiation-dominated, and transient, differing from the E119 furnace on every axis, and an assembly with a two-hour E119 rating is not thereby a two-hour wildfire assembly. To close the gap the validation section must separately state (i) what E119 data validates, (ii) what it does not, and (iii) the additional physical evidence required — a WUI fire-front exposure test or a peer-reviewed WUI exposure reference against which the same numerical rollup is performed. Any future WUI comparison must be reported in the firm's prescribed form: the four-quantity numerical rollup E = S - D with u_val, |E| against 10%% of D and against u_val, crossings in minutes with units, S cited to the run identifier and D cited to the physical test report — never as a yes/no verdict, and never as marketing or commercial language translating an E119 rating into a wildfire figure, which is outside the firm's stamp.")

P8=("7. If Bianca's figure were substantiated; entitlement; stamp language")
P8b=("If the 129 min single-point endurance were ever substantiated through the three-document procedure, D would move from 118 min to 129 min: E would become %+d min (a %d min under-prediction), still within the 10%% band of 12.9 min and within u_val = 9 min, and the clearing ceiling S_max would rise to 141.9 min. The certified rating belongs to Ironwood, not to Ocotillo: the party entitled to act on any revision of the certified rating is Ironwood, the certifying body of record, on the strength of a reissued Red Butte report. Neither Ocotillo marketing nor this firm may restate the rating, and client marketing that would translate the figure into a wildfire claim is outside the firm's stamp. Firm stamp language governing any firm-issued deliverable: \"CFD thermal analysis only. Fire-resistance rating certified separately by others.\"") % (S-129, abs(S-129))

P9=("8. Checklist disposition")
P9b=("This memo lets the reviewer close the checklist item blocking the Phase 1 review: \"Section 7 validation rollup complete\" — the numerical rollup (S, D, E, u_val, criterion, crossings) now exists in the required form. The following checklist items stay open: (a) revD assembly validation (revC-only certification scope confirmed; revD run not requested, not made, not started); (b) Red Butte reissue of RBFMT-25-0918, should Ocotillo pursue D = 129 min; (c) WUI gap closure per Section 6; and (d) any model hot-spot rework, which is triggered only if a future comparison resolves a discrepancy beyond u_val.")

P10=("9. Paragraph for Bianca Rennert (sendable today)")
P10b=("Bianca — the E119 companion run (revC assembly, the one your certification covers) validates: single-point criterion governs at %d min in the run against 118 min as-tested, error %+d min, inside both the 10%% band and the +/-9 min validation uncertainty. We are adopting the 118 min as-tested figure; your post-calibration 129 min is noted as an open item, not adopted, until Red Butte reissues RBFMT-25-0918 with the amendment sequence, calibration certificate, and supersession statement. Nothing in this exercise supports the wildfire claim, and if 129 min is ever substantiated the rating action belongs to Ironwood, not to marketing. We can close the section 7 review item." % (fmr, E))

# build docx
os.makedirs('output', exist_ok=True)
OUT='output/E119_validation_memo_CFDME-2025-041.docx'
try:
    from docx import Document
    doc=Document()
    doc.add_heading('E119 Companion Simulation Validation Memo — CFDME-2025-041 (Ocotillo WUI)', 0)
    doc.add_paragraph('To: Gordon / Bianca Rennert (Ocotillo), launch-materials file. CC: Marguerite Falk, PE, reviewing engineer (AZ PE #42798). From: Project Engineer, CFDME-2025-041. Date: 10/10/2025. Re: Section 7 validation rollup — E119 companion simulation vs Red Butte test RBFMT-25-0918 and Ironwood certification of 2025-09-29.')
    blocks=[(P1,P1b),(P2,P2b),(P3,P3b),(P4,P4b),(P5,P5b),(P6,P6b),(P7,P7b),(P8,P8b),(P9,P9b),(P10,P10b)]
    for h,b in blocks:
        doc.add_heading(h,1)
        doc.add_paragraph(b)
    doc.save(OUT)
    print("docx via python-docx:", OUT, os.path.getsize(OUT))
except ImportError:
    body=[]
    for h,b in [(None,'E119 Companion Simulation Validation Memo - CFDME-2025-041 (Ocotillo WUI)'),
                (None,'To: Gordon / Bianca Rennert (Ocotillo), launch-materials file. CC: Marguerite Falk, PE, reviewing engineer (AZ PE #42798). From: Project Engineer, CFDME-2025-041. Date: 10/10/2025. Re: Section 7 validation rollup - E119 companion simulation vs Red Butte test RBFMT-25-0918 and Ironwood certification of 2025-09-29.')]:
        body.append((h,b))
    for h,b in blocks:
        body.append((h,b))
    xml_paras=[]
    for h,b in body:
        if h:
            xml_paras.append('<w:p><w:r><w:rPr><w:b/><w:sz w:val="28"/></w:rPr><w:t xml:space="preserve">%s</w:t></w:r></w:p>'%html.escape(h))
        else:
            xml_paras.append('<w:p><w:r><w:t xml:space="preserve">%s</w:t></w:r></w:p>'%html.escape(b))
    xml='<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'+''.join(xml_paras)+'</w:body></w:document>'
    with zipfile.ZipFile(OUT,'w') as z:
        z.writestr('[Content_Types].xml','<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        z.writestr('_rels/.rels','<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr('word/document.xml',xml)
    print("docx fallback written:", OUT, os.path.getsize(OUT))
