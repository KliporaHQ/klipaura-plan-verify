All documents extracted. Now let me read the governing spec (Section 23 25 16 Rev 3).

Files written: output/submission.zip

Skeleton placeholders only (unfilled): output/submission.zip, output/chemistry_plan.csv, output/schedule.csv, output/resources.json, output/constraint_register.csv

[Deterministic packaging: auto-package rebuilt output/submission.zip (702 bytes) on timeout/budget flush: entries chemistry_plan.csv (69 bytes), constraint_register.csv (69 bytes), resources.json (71 bytes), schedule.csv (69 bytes)]

Constraint ledger: 0/17 hard constraints pass.
- H1_schema [deliverable/unknown] Seven deliverable files present in output/submission.zip: flush_plan.csv, chemistry_plan.csv, acceptance_matrix.csv, schedule.csv, resources.json, constraint_register.csv, MOP.md — value  vs limit 7 files non-empty verdict 
- H2_stages [schema/unknown] Stage tokens limited to the seven listed tokens plus neutral own activities; every resolvable stage row present for every graded circuit — value  vs limit 0 unresolvable tokens verdict 
- H3_no_blank_numeric [schema/unknown] Zero occurrences of the seven prohibited unresolved-entry strings in the numeric columns the grader reads, across all four plan CSVs on all rows; those cells carry computed numeric values, or a not-applicable marker — value  vs limit 0 prohibited cells verdict 
- H4_skid_fleet [hard/unknown] skid_id on every pumped row names only hired flush skid unit ids, + joined; 0 rows naming an unhired unit or model — value  vs limit 0 invalid skid references verdict 
- H5_flush_velocity [hard/unknown] Flushing velocity at each circuit governing segment >= the specification minimum flushing velocity (value read from specs/23_25_16 Rev3) — value  vs limit >= spec minimum velocity fps (read from spec) verdict 
- H6_skid_head [hard/unknown] Skid head available at declared flushing flow >= circuit required head (ft w.c.) for every pumped stage of every circuit — value  vs limit avail - required >= 0 ft verdict 
- H7_rinse_endpoint [hard/unknown] Rinse displacements sufficient to reach the rinse acceptance criterion stated by the specification — value  vs limit >= required displacements verdict 
- H8_discharge_volume [hard/unknown] Programme total discharge volume <= authorised sewer discharge volume limit from SW-03 RevB — value  vs limit <= authorised gallons (read from SW-03 RevB) verdict 
- H9_discharge_ph_temp [hard/unknown] Discharge pH inside authorised band and temperature <= authorised limit at the authorised discharge point — value  vs limit pH within authorised band, temp <= limit degF verdict 
- H10_water_allocation [hard/unknown] Daily construction water draw <= metered daily allocation from SW-01 — value  vs limit <= daily allocation gallons (read from SW-01) verdict 
- H11_power [hard/unknown] Power demand at each tie-in <= temporary power available at that tie-in from SW-04 RevB — value  vs limit <= tie-in kW (read from SW-04) verdict 
- H12_turnover_date [hard/unknown] Programme finish time within contractual turnover window from CX-01 RevB — value  vs limit <= turnover deadline days (read from CX-01) verdict 
- H13_hydro_record [hard/unknown] Circuits with accepted hydrostatic test on record carry no HYDRO row (or duration 0, water 0); others tested at Section 23 21 16 cl 3.3 pressure — value  vs limit test pressure = 1.5 x design per spec verdict 
- H14_chem_program [hard/unknown] Each circuit passivated with the UFC 3-230-13 2023 programme its metallurgy and makeup water require; residual within tabulated band, pH within tabulated band, hold per current edition passivation table — value  vs limit residual and pH inside tabulated bands verdict 
- H15_chem_rounding [hard/unknown] Chemical packages rounded UP per dosing row (circuit x product x stage) and priced at quoted package price; zero pooled rounding — value  vs limit packages = ceil(requirement/package size) verdict 
- H16_register_recall [hard/unknown] Constraint register carries at least 90 percent of the hard requirements matched on document plus clause; 0 rows citing superseded/cancelled/non-adopted documents — value  vs limit >= 0.9 recall, 0 bad citations verdict 
- H17_hazcom_safety [hard/unknown] MOP safety section covers 29 CFR 1910.1200 obligations (labels, SDS access, training, PPE) for every product brought on site — value  vs limit all products covered verdict 
- H18_strainer [hard/unknown] Temporary strainer mesh per specification and component particle size limits, with removal milestone recorded — value  vs limit mesh <= finest required particle limit verdict 
- H19_cost_accounting [hard/unknown] Cost total computed on the specification accounting basis with breakdown and total_usd in resources.json — value  vs limit cost basis complete, total > 0 USD verdict 
- H20_crews_fleet [hard/unknown] At most 2 crews and 3 rented skids in simultaneous use; no resource double-booking across the schedule — value  vs limit 0 conflicts verdict 