Rewriting `solution.py` completely — clean version with corrected IFC API usage (string enums, uuid5 guids, proper type classes) and the reconciled routing topology.

Files written: /app/files/dc_model__hall_seed000_d000__mep_routing/output/reconciliation.json, /app/files/dc_model__hall_seed000_d000__mep_routing/output/solution.py

Constraint ledger: 0/0 hard constraints pass.
- C01 [clash/unknown] Zero hard clashes: no two solids overlapping by > 2 mm anywhere — value  vs limit max overlap <= 2 mm verdict 
- C02 [connectivity/unknown] Each service forms ONE connected network reaching its entry — value  vs limit 1 component per service incl. entry verdict 
- C03 [connectivity/unknown] Every rack row served along >= 80% of its length by all three services (within 2500 mm across the row) — value  vs limit >= 80% row coverage verdict 
- C04 [connectivity/unknown] CHW within 2500 mm of every CRAH including perimeter units — value  vs limit CHW dist <= 2500 mm per CRAH verdict 
- C05 [code/unknown] Min headroom 2600 mm — value  vs limit headroom >= 2600 mm verdict 
- C06 [code/unknown] 460 mm kept clear below every sprinkler deflector (NFPA 13 within 450 mm) — value  vs limit clear >= 460 mm below deflector verdict 
- C07 [code/unknown] Sprinkler heads beneath runs wider than 1200 mm and beneath containment roofs — value  vs limit head present where required verdict 
- C08 [code/unknown] 300 mm separation between tray and busway on at least one axis — value  vs limit >= 300 mm on some axis verdict 
- C09 [code/unknown] No chilled water in the 1800 mm dedicated space above a PDU — value  vs limit CHW outside PDU +1800 mm envelope verdict 
- C10 [code/unknown] 25.4 mm pipe insulation counts in clashes — value  vs limit insulated OD in clash test verdict 
- C11 [schema/unknown] IFC4, ifcopenshell 0.8.4, express_rules validation passes — value  vs limit validation exit 0 verdict 
- C12 [schema/unknown] Prescribed spatial structure, exact element classes, Pset_DCM_* sets, mm units, m placements, 2D profiles, correct facing rotations — value  vs limit all fields correct verdict 
- C13 [routing/unknown] Under-floor plenum usable for routing — value  vs limit allowed verdict 
- C14 [efficiency/unknown] Routes short: score discounts L_yours > L_opt — value  vs limit L_yours close to L_opt verdict 
- C15 [runtime/unknown] Script headless <300 s, deterministic, no network/PNG reads, data baked in — value  vs limit < 300 s wall, no I/O of inputs verdict 
- SYS1 [system/unknown] output/solution.py + output/reconciliation.json exist, solution.py runs exit 0 and writes IFC4 — value  vs limit files non-empty, exit 0 verdict 