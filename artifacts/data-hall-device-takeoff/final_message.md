I have the type marks (R1-R8, J1, P1, F1-F6, D1). Now I must read the PNG drawings. Let me build an OCR pipeline using matplotlib's own font rendering for template matching.

Files written: output/submission.zip

Skeleton placeholders only (unfilled): output/submission.zip, output/takeoff.csv, output/locations.csv, output/bom.csv, output/register.csv, output/basis.md

[Deterministic packaging: auto-package rebuilt output/submission.zip (880 bytes) on timeout/budget flush: entries basis.md (190 bytes), bom.csv (69 bytes), locations.csv (69 bytes), register.csv (69 bytes), takeoff.csv (69 bytes)]

Constraint ledger: 0/16 hard constraints pass.
- E-01 [hard/unknown] Quantity reported for every device type mark must be EXACTLY the drawing-derived quantity (no tolerance on counts)
- E-02 [hard/unknown] Every type mark with at least one instance in the set must appear in takeoff.csv
- E-03 [hard/unknown] No type mark may carry a quantity it does not have; legend entries with zero instances carry quantity 0 or are absent
- E-04 [hard/unknown] A symbol on a plan and not in the legend carries no quantity anywhere in the deliverable
- E-04b [soft/unknown] Every symbol on a plan not in the legend named in basis.md with its sheet and grid bay
- E-05 [hard/unknown] A device drawn on both sides of a match line counted once; general note 2 states which side is scheduled
- E-06 [hard/unknown] Every device required by a keyed note provided whether or not drawn; census of geometry on another sheet
- E-07 [hard/unknown] Where an addendum postdates a sheet revision, its deletions out and additions in the count
- E-08 [hard/unknown] Devices shown only on an enlarged plan counted; parent plan draws area without devices
- E-09 [soft/unknown] Every (sheet, type mark) total in locations.csv exactly the derived one
- E-10 [soft/unknown] Per-condition counts in locations.csv agree with per-condition attribution in bom.csv for every (type mark, condition) pair
- E-11 [hard/unknown] Every device assigned the condition its location gives it; per-condition counts exact
- E-12 [hard/unknown] Assembly of catalogue items attributed to each (type mark, condition) pair must be one the specification permits for that condition
- E-13 [hard/unknown] Damp/wet device: receptacle UL listed for wet locations with integral GFCI AND gasketed weather-resistant extra-duty while-in-use hood (hood not in catalogue: state in basis, carry no line)
- E-14 [hard/unknown] Box in fire-rated assembly carries listed intumescent firestop pad; boxes on opposite faces of common wall 300 mm separation
- E-15 [soft/unknown] Mounting height per E-002 (460 mm AFF to centre of device) stated in basis
- E-16 [soft/unknown] Isolated-ground device carries one insulated equipment grounding conductor per device in addition to its assembly
- E-17 [soft/unknown] Emergency-branch device takes a separate box (no sharing with normal-branch device)
- E-18 [soft/unknown] Every purchase quantity not less than required quantity plus Owner spare stock of 5 percent (no tolerance in deficient direction)
- E-19 [soft/unknown] Every purchase quantity a whole number of cartons at the price list carton quantity
- E-20 [hard/unknown] Unit price on every bill line is the price list rate for the band the item's own REQUIRED quantity lands in (1-24, 25-99, 100+), before spare stock and carton rounding
- E-21 [soft/unknown] Every bill line extended = quantity x unit price; stated basket total = sum of attribution extended prices within $1.00 or 0.1 percent
- E-22 [soft/unknown] basis.md states counting conventions with clause, sheets each type counted from, governing issue and why, unresolved symbols
- H1-DEVICE-CENSUS [hard/unknown] Symbol census across all device plans must be completed from the E-001 legend; total device count = drawn symbols + keyed-note-required + enlarged-plan-only, no double count
- H2-BOM-SCHEMA [hard/unknown] bom.csv must contain attribution rows (for_type_mark = type mark) and purchase rows (for_type_mark = (PURCHASE), condition = (STOCK)), one per catalogue item
- H3-TOTAL-EXACT [hard/unknown] The basket total must be the sum of attribution extended prices and match the basis-stated total
- SYS1-ZIP [system/unknown] Deliverable package output/submission.zip containing takeoff.csv, locations.csv, bom.csv, register.csv, basis.md, each non-empty with real content