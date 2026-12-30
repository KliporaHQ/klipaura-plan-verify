Budget reached. I'll build the final DXF content and the zip in one production pass.

Files written: output/submission.zip

Skeleton placeholders only (unfilled): output/submission.zip, output/design_record.json, output/diaphragm_plan.dxf, output/seismic_calculations.xlsx, output/constraint_register.xlsx, output/design_basis.md

[Deterministic packaging: auto-package rebuilt output/submission.zip (1108 bytes) on timeout/budget flush: entries constraint_register.xlsx (97 bytes), design_basis.md (253 bytes), design_record.json (75 bytes), diaphragm_plan.dxf (91 bytes), seismic_calculations.xlsx (98 bytes)]

Constraint ledger: 0/1 hard constraints pass.
- H01_risk_category [code/unknown] Seismic importance factor Ie = 1.25 for Risk Category III (ASCE 7-22 Sec 11.5.1, Table 1.5-2) per SDC-02 Rev2 Sec 2; cover-sheet Risk Cat II superseded — value  vs limit Ie = 1.25 verdict 
- H02_ground_motion [code/unknown] Design ground motion SDS = 0.44, SD1 = 0.24, SDC D from USGS ASCE 7-22 Site Class D parcel output (supersedes 2019 ASCE 7-16 Parcel 4B values SDS 0.407 / SD1 0.149) — value  vs limit SDS = 0.44, SD1 = 0.24 verdict 
- H03_sfrs_selection [hard/unknown] Precast concrete shear wall SFRS with R, Omega0, Cd and height limit taken from ASCE 7-22 Table 12.2-1 (UFC 3-301-01 Table 3-1) and permitted in SDC D — value  vs limit R = 4 (bearing wall system), Omega0 = 2.5, Cd = 4, height unlimited in SDC D for intermediate precast verdict 
- H04_diaphragm_envelope [analysis/unknown] Diaphragm, collector and wall line design forces shall be the envelope of the flexible, rigid and semi-rigid distributions per DAP-2; semirigid uses erected geometry — value  vs limit 3 distributions enveloped verdict 
- H05_budget_cap [economic/unknown] Installed cost of the delegated lateral scope shall not exceed the PROC-114 capital cap; computed package cost from PROC-114 unit rates — value  vs limit cost <= 485000 USD verdict 
- H06_format_consistency [code/unknown] Package shall be consistently LRFD or ASD throughout; if ASD, seismic load effects are 0.7E with allowable capacities — value  vs limit 1 format (LRFD) throughout, all values labelled verdict 
- H07_wall_anchor_capacity [capacity/unknown] Wall-to-diaphragm anchorage design capacity per ASCE 7-22 Sec 12.11.1/12.11.2.1 (Fp = 0.4 SDS Ie Wp with amplification and Omega0) shall exceed demand at every wall line — value  vs limit phi*capacity >= 1.0E demand at every anchor verdict 
- H08_parapet_transfer [code/unknown] Weight of the wall cantilevering above the roof deck (parapet) shall be transferred to the diaphragm and included in the diaphragm design force and the wall line anchorage — value  vs limit wall weight above deck included in Wpx and in anchorage force verdict 