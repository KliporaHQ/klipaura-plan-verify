I'll write the builder script to the output directory (a deliverable-location write) that regenerates all deliverables.

Files written: output/submission.zip

Skeleton placeholders only (unfilled): output/submission.zip, output/wire_schedule.csv, output/E-621_wire_schedule.dxf, output/calc_book.xlsx, output/design_basis.md, output/constraint_register.xlsx

[Deterministic packaging: auto-package rebuilt output/submission.zip (1087 bytes) on timeout/budget flush: entries E-621_wire_schedule.dxf (96 bytes), calc_book.xlsx (87 bytes), constraint_register.xlsx (97 bytes), design_basis.md (253 bytes), wire_schedule.csv (69 bytes)]

Constraint ledger: 0/16 hard constraints pass.
- H01_schedule_rows [completeness/unknown] wire_schedule.csv must contain one row per circuit in the connected load schedule: 32 data rows with exactly the 27 named columns
- H02_all_circuits_present [completeness/unknown] Every circuit in the connected load schedule appears in wire_schedule.csv; a missing circuit is charged at the naive baseline cost
- H03_ampacity_ge_design_current [hard/unknown] For every circuit, corrected ampacity per set x sets >= design current after all corrections, adjustments and limits
- H04_ocpd_protection [hard/unknown] Conductor ampacity and overcurrent device coordination per NFPA 70 rules of record (next standard size / 240.4 etc.)
- H05_vd_feeder_limit [hard/unknown] Feeder voltage drop must not exceed the feeder limit in the governing criteria (value to be read from data room)
- H06_vd_branch_limit [hard/unknown] Branch circuit voltage drop must not exceed the branch limit in the governing criteria (value to be read from data room)
- H07_vd_total_limit [hard/unknown] Total cumulative voltage drop at the load must not exceed the total limit (value to be read from data room)
- H08_egc_size [hard/unknown] Equipment grounding conductor size per NFPA 70 Table 250.122 based on the overcurrent device
- H09_raceway_fill [hard/unknown] Raceway trade size must satisfy fill/minimum size limits per NFPA 70 Chapter 9 and the raceway spec
- H10_duct_assignment [hard/unknown] Duct-bank circuits must be assigned to specific ducts in the duct bank, one set per duct, consistent with E-619 duct bank sections
- H11_parallel_sets [hard/unknown] Parallel sets must be same length, material, size, insulation, termination, each set in its own raceway or duct
- H12_material_standardisation [hard/unknown] Conductor material and sizes must satisfy the standardisation / procurement limits in the data room (distinct large sizes limit, tray OD sum limit)
- H13_ductbank_thermal [hard/unknown] Underground duct-bank ampacities must account for earth thermal resistivity, encasement, ambient earth temperature and mutual heating per the vendor's stated method
- H14_codes_of_record [hard/unknown] Design basis must declare the codes of record with editions, adopting document and precedence
- H15_termination_temp [hard/unknown] Termination temperature limitation (60/75C or 75C column) applied per NFPA 70 110.14 and the vendor termination data
- H16_cost_ledger [hard/unknown] Cost ledger must total the installed cost of the package at the project's unit prices, material + labour adding to the total
- H17_zip_limits [completeness/unknown] output/submission.zip at most 25 MB and at most 200 files, containing the five deliverables at top level
- H18_dxf_text [completeness/unknown] E-621 DXF must carry a title block naming project number and sheet E-621 and one TEXT/MTEXT line per circuit agreeing with wire_schedule.csv on designation and size
- H19_calc_book_sheets [completeness/unknown] calc_book.xlsx must have exactly sheets front_sheet, duct_assignment, cost_ledger with the specified header rows and stored values (no formulas)
- H20_register_precision [completeness/unknown] constraint_register.xlsx rows must each state one requirement with document, clause, value, unit, kind, applies_to, resolution; precision floor 0.6 over the first 400 rows
- H21_superseded_not_governing [hard/unknown] Superseded documents (EDS-26 rev2, E-601 REV A) must not be cited as governing
- H22_no_invented_data [hard/unknown] Every design value must be traceable to a data-room document; no invented inputs