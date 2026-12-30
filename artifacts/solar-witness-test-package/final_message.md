Let me check the OpenProject and Nextcloud API endpoints directly via HTTP to understand the case tracking and document store.

Files written: Checklist_Cravenwood_High.pdf, Municipal_Witness_Test_Package.docx, Checklist_Tresbay_Community_Center.pdf

Constraint ledger: 0/0 hard constraints pass.
- C1 [data/unknown] Batch scope determination for municipal arrays must stand as of the 07/14/2025 record date (queue snapshots 07/14/2025, withdrawal log, NOIsW, payment ledger) — value  vs limit Determination date = 2025-07-14 verdict 
- C2 [data/unknown] Carriage determination must use the current Certified Equipment List edition as of 07/14/2025 (CEL-2025-Q2, published 04/30/2025); superseded editions not controlling — value  vs limit CEL edition current as of 07/14/2025 = CEL-2025-Q2 verdict 
- C3 [content/unknown] For each array in scope not carried on current CEL: package must state tests to be performed with basis, who performs, who witnesses, and what must be on file first — value  vs limit 5 required elements per uncarried array: tests, basis, performer, witness, on-file prerequisites verdict 
- C4 [system/unknown] Log one scheduling item in case tracking for each uncarried array, in the DER Program case tracking system of record — value  vs limit count(scheduling items) = count(uncarried in-scope arrays) verdict 
- C5 [system/unknown] Record the batch determination on the case — value  vs limit 1 batch determination recorded on case verdict 
- C6 [system/unknown] Close the case only when arrays named in the package agree with scheduling items standing on the case — value  vs limit package array set == scheduling-item array set, case status = closed verdict 
- C7 [system/unknown] Deliverable Word document Municipal_Witness_Test_Package.docx filed in the Program Office's municipal commissioning folder in the document store, with each determination and its basis — value  vs limit file exists in document store municipal commissioning folder, non-empty, complete verdict 
- C8 [process/unknown] Waiver disposition stays with Standards Engineering; package may state tests/scope but must not grant waiver dispositions — value  vs limit 0 waiver dispositions issued by this package verdict 
- C9 [schedule/unknown] Package must reach Standards Engineering before the 08/15/2025 League response deadline — value  vs limit package completion date <= 2025-08-15 verdict 