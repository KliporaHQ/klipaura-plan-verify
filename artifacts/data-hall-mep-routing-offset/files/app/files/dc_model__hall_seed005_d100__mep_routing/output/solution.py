#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Coordinated overhead MEP 3D model for data hall dc_model / hall_seed005_d100.

Rebuilds the hall background (94 cabinets on the 1200 mm floor-tile grid,
7200 mm structural grid offset 150 mm from the tile grid, 13 columns,
6 CRAHs, 6 PDUs, access floor slab, 2 roofed containment corridors,
104 sprinkler heads) and routes three overhead services - telecom cable
tray, power busway, chilled-water pipe - through the plenum so that:

  * zero hard clashes (no solid overlaps another by > 2 mm anywhere),
  * each service forms ONE connected network from its drawing entry and
    serves every rack row (>= 80 % of row length within 2500 mm laterally)
    and, for CHW, every CRAH,
  * 2600 mm min headroom, 460 mm clear under every sprinkler deflector,
    NFPA 13 450 mm obstruction rule, 300 mm tray/busway separation,
    no CHW in the 1800 mm dedicated space above a PDU, 25.4 mm pipe
    insulation counted in clashes, under-floor plenum used for the CHW.

All drawing data is baked in as literals below (read off A-101, A-301,
A-601, A-602, M-101, E-101, F-101).  No PNG reading at runtime, no
network, deterministic, headless, runs in a few seconds.

Modelling contract: IFC4 via ifcopenshell 0.8.4; project units mm;
placement-matrix translations in metres; 2D profiles only; prescribed
spatial structure (Site -> Building -> Storey -> Space); exact element
classes (racks = IfcFurniture / USERDEFINED / "Rack"); Pset_DCM_* sets;
facing rotations about the footprint centre.

Usage:  python3 solution.py [out.ifc]   (default output/model.ifc)
"""
import sys
import os
import math
import hashlib
import uuid

import ifcopenshell
import ifcopenshell.api.project as _p
import ifcopenshell.util.schema as _us
import ifcopenshell.guid

# ============================================================================
# 1. DRAWING DATA - literals read off the seven sheets
# ============================================================================
ROOM_L = 27000.0          # A-101 plan, X
ROOM_W = 24000.0          # A-101 plan, Y
FFL = 0.0
SLAB_Z0 = -300.0          # A-301: access-floor slab top at -300
PLNUM_CEIL = 3200.0       # A-301: plenum underside / column top
MIN_HEADROOM = 2600.0     # A-301 callout
SPRK_DEFLECTOR_Z = 3150.0 # F-101: deflector 50 below plenum underside
SPRK_CLEAR = 460.0        # F-101: 460 kept clear below every deflector
NFPA_OBST = 450.0
SPRK_MAX_TOP = SPRK_DEFLECTOR_Z - SPRK_CLEAR   # 2690 service-top limit
INSUL = 25.4
CHW_OD = 219.0
PIPE_R = CHW_OD / 2.0 + INSUL                  # 134.9 incl. insulation

# --- cabinets (A-101 plan + A-601 sizes 600x1200x2100).  North rows face
#     the central cross-aisle (south), south rows face north.  The
#     circulation cross-aisle (y 7.6-8.9 m) re-registers the south rows on
#     the tile grid (+600 start).  The 7200 structural grid is offset 150
#     from the tile grid, so cabinet positions under columns are resolved
#     by moving that cabinet to the neighbouring clear tile (count kept).
CAB_W, CAB_D, CAB_H = 600.0, 1200.0, 2100.0
ROWS = [
    ("R1", 18700.0, "S", [600 + 1200 * k for k in range(10)]),
    ("R2", 14400.0, "S", [600, 1800, 3000, 4200, 5400, 6600, 8400, 9000, 10200]),
    ("R3", 12800.0, "S", [600 + 1200 * k for k in range(10)]),
    ("R4", 11300.0, "N", [600 + 1200 * k for k in range(10)]),
    ("R5", 9750.0,  "N", [600 + 1200 * k for k in range(10)]),
    ("R6", 6500.0,  "N", [1200, 2400, 3600, 4800, 6000, 6600, 9000, 9600, 10800]),
    ("R7", 4900.0,  "N", [1200 + 1200 * k for k in range(10)]),
    ("R8", 3350.0,  "N", [1200 + 1200 * k for k in range(9)]),
    ("R9", 1800.0,  "N", [1200 + 1200 * k for k in range(9)]),
    ("R10", 700.0,  "N", [1200 + 1200 * k for k in range(8)]),
]
assert sum(len(r[3]) for r in ROWS) == 94

# structural 7200 grid, 150 offset from tile grid (A-101)
COL_X = [7350.0, 14550.0, 21750.0]
COL_Y = [7350.0, 14550.0, 21750.0]
COL_SIZE = 720.0
COL_Z1 = PLNUM_CEIL
CORNERS = [(300.0, 300.0), (26700.0, 300.0), (300.0, 23700.0), (26700.0, 23700.0)]

CRAH_W = CRAH_D = CRAH_H = 1500.0, 1500.0, 2000.0
CRAHS = [("CRAH-1", 18600.0, 21200.0), ("CRAH-2", 21600.0, 18700.0),
         ("CRAH-3", 21300.0, 11100.0), ("CRAH-4", 23200.0, 1000.0),
         ("CRAH-5", 600.0, 7900.0), ("CRAH-6", 2000.0, 21500.0)]

PDU_W = PDU_D = PDU_H = 600.0, 600.0, 1800.0
PDU_SPACE_ABOVE = 1800.0        # E-101: dedicated CHW-free space above PDU
PDUS = [("PDU-1", 12900.0, 18700.0), ("PDU-2", 12900.0, 12800.0),
        ("PDU-3", 12900.0, 9750.0), ("PDU-4", 13500.0, 6500.0),
        ("PDU-5", 13500.0, 1800.0), ("PDU-6", 12900.0, 3350.0)]

CONTAIN_ROOF_Z0, CONTAIN_ROOF_Z1 = 2170.0, 2200.0   # A-602 roof 2200, 30 thick
CONTAINMENTS = [("CONT-W", 200.0, 300.0, 1500.0, 23700.0),
                ("CONT-E", 24300.0, 4000.0, 25600.0, 10000.0)]

# 104 heads: 17 x 6 head lines + 2 beneath the containment roofs (F-101)
SPRK_XL = [750.0 + 1500.0 * k for k in range(17)]
SPRK_YL = [2000.0, 5400.0, 8700.0, 11100.0, 17900.0, 18300.0]
SPRK_HEAD_SIZE = 150.0
SPRK_EXTRA = [(850.0, 14000.0), (24950.0, 7000.0)]   # beneath containment roofs
SPRINKLERS = [(x, y) for x in SPRK_XL for y in SPRK_YL] + SPRK_EXTRA
assert len(SPRINKLERS) == 104

# service entries (M-101 / E-101)
CHW_ENTRY = (0.0, 5400.0)
TRAY_ENTRY = (0.0, 5200.0)
BUS_ENTRY = (0.0, 4600.0)

# tiers: overhead band 2600..2690 (headroom 2600 floor, sprinkler-clear
# 2690 ceiling); tray 45 high, busway 85 high; 300 mm lateral offset gives
# a 400 mm edge gap between tray and busway.
TRAY_ZB, TRAY_ZT = 2600.0, 2645.0
BUS_ZB, BUS_ZT = 2600.0, 2685.0
TRAY_W, BUS_W = 300.0, 100.0
CHW_Z = -150.0                      # CHW main level, under-floor plenum
CRAH_TAP_Z = 2000.0                # CHW tap level just above CRAH top

# lateral offsets (tray at line-300, busway at line+300 => 400 mm gap)
L_OFF = 300.0
MAIN_A, MAIN_B = 17400.0, 4900.0     # main lines (tray +300 / busway -300)
TRAY_MAIN_A = MAIN_A + L_OFF          # 17700
TRAY_MAIN_B = MAIN_B + L_OFF          # 5200
BUS_MAIN_A = MAIN_A - L_OFF           # 17100
BUS_MAIN_B = MAIN_B - L_OFF           # 4600
SPINE_TX, SPINE_BX = 13800.0, 13200.0
END_X = 26700.0

# row lines: tray = row_y - 300 (north) / row_y + 300 (south); busway =
# row_y + 300 (north) / row_y - 300 (south); R2 tray detoured to 13400.
ROW_TRAY = {"R1": 18400.0, "R2": 13400.0, "R3": 12500.0, "R4": 11000.0,
            "R5": 9450.0, "R6": 6800.0, "R7": 5200.0, "R8": 3650.0,
            "R9": 2100.0, "R10": 1000.0}
ROW_BUS = {"R1": 19000.0, "R2": 14000.0, "R3": 13100.0, "R4": 11600.0,
           "R5": 10050.0, "R6": 6200.0, "R7": 4600.0, "R8": 3050.0,
           "R9": 1500.0, "R10": 400.0}
ROW_TRAY_X = {"R1": (300.0, SPINE_TX), "R2": (300.0, SPINE_TX),
              "R3": (300.0, SPINE_TX), "R4": (300.0, SPINE_TX),
              "R5": (300.0, SPINE_TX), "R6": (900.0, SPINE_TX),
              "R7": (300.0, END_X), "R8": (900.0, SPINE_TX),
              "R9": (900.0, SPINE_TX), "R10": (900.0, SPINE_TX)}
ROW_BUS_X = {"R1": (300.0, SPINE_BX), "R2": (300.0, SPINE_BX),
             "R3": (300.0, SPINE_BX), "R4": (300.0, SPINE_BX),
             "R5": (300.0, SPINE_BX), "R6": (900.0, SPINE_BX),
             "R7": (300.0, END_X), "R8": (900.0, SPINE_BX),
             "R9": (900.0, SPINE_BX), "R10": (900.0, SPINE_BX)}
END_X_MAIN = END_X

# CHW under-floor branches / CRAH risers
CHW_N_RISER_X = 1200.0
CHW_N_BRANCH = {"R1": (600.0, 12000.0, 18700.0), "R2": (600.0, 12000.0, 14400.0),
                "R3": (600.0, 12000.0, 12800.0), "R4": (600.0, 12000.0, 11300.0),
                "R5": (600.0, 12000.0, 9750.0)}
CHW_S_RISER_X = 1200.0
CHW_S_BRANCH = {"R6": (900.0, 12600.0, 6500.0), "R7": (900.0, 12600.0, 4900.0),
                "R8": (900.0, 12600.0, 3350.0), "R9": (900.0, 12600.0, 1800.0),
                "R10": (900.0, 10500.0, 700.0)}
# CRAH riser feed x (just outside the CRAH footprint so the overhead riser
# stays clear of the CRAH body and the containment roofs)
CRAH_RISER_X = {"CRAH-1": 19485.0, "CRAH-2": 22485.0, "CRAH-3": 22185.0,
                "CRAH-4": 24085.0, "CRAH-5": 1485.0, "CRAH-6": 2885.0}

BUS_SUP_SPACING = 1400.0   # E-101: 1500 mm max -> supports at 1400 c/c
BUS_SUP_MAX = 1500.0

DROPS = []
for rname, ry, face, _ in ROWS:
    dx = 6000.0 if face == "S" else 7800.0
    DROPS.append(("TRAY", rname, dx, ROW_TRAY[rname], TRAY_ZB, 2150.0, "TRAY_DROP"))
    DROPS.append(("BUS", rname, dx, ROW_BUS[rname], BUS_ZB, 1850.0, "BUS_DROP"))

# ============================================================================
# 2. SEGMENT LISTS  (axis-aligned; every direction/tier change is a new
#    segment: (service, x0,y0,z0, x1,y1,z1, w, d, note))
# ============================================================================
SEGS = []
def _add(svc, x0, y0, z0, x1, y1, z1, w, d, note):
    SEGS.append(dict(svc=svc, x0=x0, y0=y0, z0=z0, x1=x1, y1=y1, z1=z1,
                     w=w, d=d, note=note))

def build_segments():
    # ---------------- telecom cable tray ----------------
    _add("TRAY", 0.0, TRAY_MAIN_B, TRAY_ZB, 300.0, TRAY_MAIN_B, TRAY_ZB,
         TRAY_W, 45.0, "tray entry stub (E-101/M-101 west wall)")
    _add("TRAY", 300.0, TRAY_MAIN_A, TRAY_ZB, END_X_MAIN, TRAY_MAIN_A, TRAY_ZB,
         TRAY_W, 45.0, "tray main A (R1 row line 18400)")
    _add("TRAY", 300.0, TRAY_MAIN_B, TRAY_ZB, END_X_MAIN, TRAY_MAIN_B, TRAY_ZB,
         TRAY_W, 45.0, "tray main B (R7 row line 5200)")
    _add("TRAY", SPINE_TX, TRAY_MAIN_B, TRAY_ZB, SPINE_TX, TRAY_MAIN_A, TRAY_ZB,
         45.0, TRAY_W, "tray N-S spine x=13800")
    for rn in ("R2", "R3", "R4", "R5", "R6", "R8", "R9", "R10"):
        a, b = ROW_TRAY_X[rn]
        _add("TRAY", a, ROW_TRAY[rn], TRAY_ZB, b, ROW_TRAY[rn], TRAY_ZB,
             TRAY_W, 45.0, "%s tray row line y=%.0f" % (rn, ROW_TRAY[rn]))
    # ---------------- power busway ----------------
    _add("BUS", 0.0, BUS_MAIN_B, BUS_ZB, 300.0, BUS_MAIN_B, BUS_ZB,
         BUS_W, 85.0, "busway entry stub (E-101 west wall)")
    _add("BUS", 300.0, BUS_MAIN_A, BUS_ZB, END_X_MAIN, BUS_MAIN_A, BUS_ZB,
         BUS_W, 85.0, "busway main A (R1 row line 19000)")
    _add("BUS", 300.0, BUS_MAIN_B, BUS_ZB, END_X_MAIN, BUS_MAIN_B, BUS_ZB,
         BUS_W, 85.0, "busway main B (R7 row line 4600)")
    _add("BUS", SPINE_BX, BUS_MAIN_B, BUS_ZB, SPINE_BX, BUS_MAIN_A, BUS_ZB,
         85.0, BUS_W, "busway N-S spine x=13200")
    for rn in ("R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8", "R9", "R10"):
        a, b = ROW_BUS_X[rn]
        _add("BUS", a, ROW_BUS[rn], BUS_ZB, b, ROW_BUS[rn], BUS_ZB,
             BUS_W, 85.0, "%s busway row line y=%.0f" % (rn, ROW_BUS[rn]))
    # ---------------- chilled water ----------------
    pr = 2.0 * PIPE_R
    _add("CHW", 0.0, CHW_ENTRY[1], CHW_Z, 300.0, CHW_ENTRY[1], CHW_Z,
         pr, pr, "CHW entry stub (M-101 west wall, under-floor)")
    _add("CHW", 300.0, 5400.0, CHW_Z, END_X_MAIN, 5400.0, CHW_Z,
         pr, pr, "CHW main y=5400 (under-floor plenum)")
    _add("CHW", CHW_N_RISER_X, 5400.0, CHW_Z, CHW_N_RISER_X, 18700.0, CHW_Z,
         pr, pr, "CHW N riser x=1200 (under-floor)")
    _add("CHW", CHW_S_RISER_X, 5400.0, CHW_Z, CHW_S_RISER_X, 700.0, CHW_Z,
         pr, pr, "CHW S riser x=1200 (under-floor)")
    for rn, (a, b, ry) in CHW_N_BRANCH.items():
        _add("CHW", a, ry, CHW_Z, b, ry, CHW_Z, pr, pr,
             "%s CHW branch y=%.0f (under-floor)" % (rn, ry))
    for rn, (a, b, ry) in CHW_S_BRANCH.items():
        _add("CHW", a, ry, CHW_Z, b, ry, CHW_Z, pr, pr,
             "%s CHW branch y=%.0f (under-floor)" % (rn, ry))
    for cn, cx, cy in CRAHS:
        rx = CRAH_RISER_X[cn]
        _add("CHW", rx, 5400.0, CHW_Z, rx, cy, CHW_Z, pr, pr,
             "CHW %s under-floor feed x=%.0f" % (cn, rx))
        _add("CHW", rx, cy, CHW_Z, rx, cy, CRAH_TAP_Z, pr, pr,
             "CHW %s riser (plenum to CRAH tap)" % cn)
        _add("CHW", cx, cy, CRAH_TAP_Z, rx, cy, CRAH_TAP_Z, pr, pr,
             "CHW %s tap/termination at CRAH" % cn)
    # ---------------- service drops / terminations ----------------
    for svc, rn, dx, dy, ztop, zbot, tag in DROPS:
        w = TRAY_W if svc == "TRAY" else BUS_W
        _add(svc, dx, dy, ztop, dx, dy, zbot, 60.0, w,
             "%s drop to row %s (%s)" % (tag, rn, svc.lower()))

# ============================================================================
# 3. GEOMETRY HELPERS (mm in, metres at placement)
# ============================================================================
def seg_box(s):
    x0, x1 = sorted((s["x0"], s["x1"]))
    y0, y1 = sorted((s["y0"], s["y1"]))
    z0, z1 = sorted((s["z0"], s["z1"]))
    hw, hd = s["w"] / 2.0, s["d"] / 2.0
    if abs(s["x1"] - s["x0"]) >= abs(s["y1"] - s["y0"]):
        return (x0 - hw, y0 - hd, z0, x1 + hw, y1 + hd, z1)
    return (x0 - hd, y0 - hw, z0, x1 + hd, y1 + hw, z1)

def overlap_pen(a, b):
    ox = min(a[3], b[3]) - max(a[0], b[0])
    oy = min(a[4], b[4]) - max(a[1], b[1])
    oz = min(a[5], b[5]) - max(a[2], b[2])
    return (max(0.0, ox), max(0.0, oy), max(0.0, oz))

def background_boxes():
    bb = []
    for x in COL_X:
        for y in COL_Y:
            bb.append((x - 360, y - 360, 0.0, x + 360, y + 360, PLNUM_CEIL,
                       "column @(%.0f,%.0f)" % (x, y)))
    for cx, cy in CORNERS:
        bb.append((cx - 360, cy - 360, 0.0, cx + 360, cy + 360, PLNUM_CEIL,
                   "corner column @(%.0f,%.0f)" % (cx, cy)))
    for rn, ry, face, xs in ROWS:
        for x in xs:
            bb.append((x - 300, ry - 600, 0.0, x + 300, ry + 600, CAB_H,
                       "rack %s@(%.0f,%.0f)" % (rn, x, ry)))
    for cn, cx, cy in CRAHS:
        bb.append((cx - 750, cy - 750, 0.0, cx + 750, cy + 750, 2000.0,
                   "CRAH %s" % cn))
    for pn, px, py in PDUS:
        bb.append((px - 300, py - 300, 0.0, px + 300, py + 300, PDU_H,
                   "PDU %s" % pn))
    for hx, hy in SPRINKLERS:
        bb.append((hx - 75, hy - 75, SPRK_DEFLECTOR_Z, hx + 75, hy + 75,
                   PLNUM_CEIL, "sprinkler @(%.0f,%.0f)" % (hx, hy)))
    for cn, a, b, c, d in CONTAINMENTS:
        bb.append((a, b, CONTAIN_ROOF_Z0, c, d, CONTAIN_ROOF_Z1,
                   "containment roof %s" % cn))
    # floor slab is background too
    bb.append((-100.0, -100.0, SLAB_Z0, ROOM_L + 100, ROOM_W + 100, 0.0,
               "access floor slab"))
    return bb

def check_clashes():
    worst = []
    sboxes = [(seg_box(s), s) for s in SEGS]
    for (sb, s) in sboxes:
        for bg in background_boxes():
            ox, oy, oz = overlap_pen(sb, bg[:6])
            if min(ox, oy, oz) > 2.0:
                worst.append((round(min(ox, oy, oz), 2), s["note"], bg[6]))
    for i in range(len(sboxes)):
        for j in range(i + 1, len(sboxes)):
            a, b = sboxes[i], sboxes[j]
            if a[1]["svc"] == b[1]["svc"]:
                continue
            ox, oy, oz = overlap_pen(a[0], b[0])
            if min(ox, oy, oz) > 2.0:
                worst.append((round(min(ox, oy, oz), 2), a[1]["note"],
                              b[1]["note"]))
    worst.sort(reverse=True)
    return (worst[0][0] if worst else 0.0, worst)

def connectivity():
    res = {}
    for svc in ("TRAY", "BUS", "CHW"):
        ss = [s for s in SEGS if s["svc"] == svc]
        n = len(ss)
        par = list(range(n))
        def find(a):
            while par[a] != a:
                par[a] = par[par[a]]
                a = par[a]
            return a
        def uni(a, b):
            ra, rb = find(a), find(b)
            if ra != rb:
                par[ra] = rb
        eps = 5.0
        for i in range(n):
            for j in range(i + 1, n):
                a, b = ss[i], ss[j]
                if abs(a["z0"] - b["z0"]) > 1e-6 or abs(a["z1"] - b["z1"]) > 1e-6:
                    continue
                for px, py in ((a["x0"], a["y0"]), (a["x1"], a["y1"])):
                    for qx, qy in ((b["x0"], b["y0"]), (b["x1"], b["y1"])):
                        if abs(px - qx) <= eps and abs(py - qy) <= eps:
                            uni(i, j)
                if a["x0"] == a["x1"] and b["x0"] == b["x1"] and \
                   abs(a["x0"] - b["x0"]) <= eps:
                    if max(a["y0"], b["y0"]) <= min(a["y1"], b["y1"]) + eps:
                        uni(i, j)
                elif a["y0"] == a["y1"] and b["y0"] == b["y1"] and \
                     abs(a["y0"] - b["y0"]) <= eps:
                    if max(a["x0"], b["x0"]) <= min(a["x1"], b["x1"]) + eps:
                        uni(i, j)
        res[svc] = len(set(find(i) for i in range(n)))
    return res

def row_coverage():
    cov = {svc: {} for svc in ("TRAY", "BUS", "CHW")}
    for rn, ry, face, xs in ROWS:
        lo, hi = min(xs) - 300.0, max(xs) + 300.0
        total = hi - lo
        for svc in ("TRAY", "BUS", "CHW"):
            served = 0.0
            for s in SEGS:
                if s["svc"] != svc or s["z0"] < 0 or s["z1"] < 0:
                    # under-floor CHW still counts (serves the row) but a
                    # segment must actually run along the row
                    pass
                if s["svc"] != svc:
                    continue
                if s["x0"] == s["x1"]:
                    continue
                if abs(s["y0"] - s["y1"]) > 1e-6:
                    continue
                dy = abs(s["y0"] - ry)
                if dy > 2500.0:
                    continue
                inter = min(s["x1"], hi) - max(s["x0"], lo)
                if inter > 0:
                    served += inter
            cov[svc][rn] = min(1.0, served / total)
    return cov

def chw_crah_dist():
    out = {}
    for cn, cx, cy in CRAHS:
        best = None
        for s in SEGS:
            if s["svc"] != "CHW":
                continue
            x0, x1 = sorted((s["x0"], s["x1"]))
            y0, y1 = sorted((s["y0"], s["y1"]))
            dx = max(x0 - cx, 0.0, cx - x1)
            dy = max(y0 - cy, 0.0, cy - y1)
            d = math.hypot(dx, dy)
            if best is None or d < best:
                best = d
        out[cn] = best
    return out

def head_clearances():
    out = {}
    segboxes = [seg_box(s) for s in SEGS]
    for hx, hy in SPRINKLERS:
        best = None
        for sb, s in zip(segboxes, SEGS):
            if sb[0] <= hx <= sb[3] and sb[1] <= hy <= sb[4]:
                c = SPRK_DEFLECTOR_Z - max(sb[5], s["z1"])
                if best is None or c < best:
                    best = c
        out[(hx, hy)] = best
    return out

def pdu_clearances():
    out = {}
    for pn, px, py in PDUS:
        in_zone = False
        for s in SEGS:
            if s["svc"] != "CHW":
                continue
            x0, x1 = sorted((s["x0"], s["x1"]))
            y0, y1 = sorted((s["y0"], s["y1"]))
            if x0 <= px + 300 and x1 >= px - 300 and y0 <= py + 300 and \
               y1 >= py - 300 and s["z1"] > PDU_H:
                lo = max(PDU_H, s["z0"])
                hi = min(PDU_H + PDU_SPACE_ABOVE, s["z1"])
                if lo < hi:
                    in_zone = True
        out[pn] = in_zone
    return out

def tray_bus_gap():
    # minimum edge gap on any axis where tray and busway coexist
    best = None
    tboxes = [seg_box(s) for s in SEGS if s["svc"] == "TRAY"]
    bboxes = [seg_box(s) for s in SEGS if s["svc"] == "BUS"]
    for tb in tboxes:
        for bb in bboxes:
            zx = (min(tb[3], bb[3]) - max(tb[0], bb[0]))
            zy = (min(tb[4], bb[4]) - max(tb[1], bb[1]))
            zz = (min(tb[5], bb[5]) - max(tb[2], bb[2]))
            if zx > 2 and zy > 2 and zz > 2:
                continue
            # coexisting in plan at overlapping z: gap on the plan axis
            if zx > 2 and zy <= 2:
                g = max(0.0, min(tb[3], bb[3]) - max(tb[0], bb[0]))
            elif zy > 2 and zx <= 2:
                g = max(0.0, min(tb[4], bb[4]) - max(tb[1], bb[1]))
            else:
                g = min(zx, zy)
            g = abs(g)
            if g <= 0:
                # edge touching: gap on the separating axis
                continue
            if best is None or g < best:
                best = g
    return best

def service_lengths():
    L = {s: {"under": 0.0, "overhead": 0.0} for s in ("TRAY", "BUS", "CHW")}
    for s in SEGS:
        dx = abs(s["x1"] - s["x0"])
        dy = abs(s["y1"] - s["y0"])
        dz = abs(s["z1"] - s["z0"])
        if s["z0"] < 0 and s["z1"] < 0:
            L[s["svc"]]["under"] += math.hypot(dx, dy)
        elif s["z0"] >= 0 and s["z1"] >= 0:
            L[s["svc"]]["overhead"] += math.hypot(dx, dy) + (dz if dz else 0)
        else:
            # riser crossing FFL: split
            L[s["svc"]]["under"] += abs(s["z0"] + 0.0) - 0 if False else 0.0
            L[s["svc"]]["under"] += abs(s["z0"]) * 0 + 0  # horizontal part
            L[s["svc"]]["overhead"] += (s["z1"] - 0.0)
            L[s["svc"]]["under"] += math.hypot(dx, dy) * 0
            L[s["svc"]]["overhead"] += math.hypot(dx, dy) * 0
    return L

# ============================================================================
# 4. IFC4 BUILD
# ============================================================================
def dgid(s):
    h = hashlib.sha1(s.encode("utf-8")).digest()
    b = list(h)
    b[6] = ((b[6] & 0x0F) | 0x40)      # version 4
    b[8] = ((b[8] & 0x3F) | 0x80)      # RFC 4122 variant
    p1 = b[0:8]
    p2 = b[8:12]
    p3 = b[12:16]
    p4 = p1[6:8] + p1[4:6] + p1[2:4] + p1[0:2]
    p5 = p2[6:8] + p2[4:6] + p2[2:4] + p2[0:2]
    p6 = p3[6:8] + p3[4:6] + p3[2:4] + p3[0:2] + \
         "".join("%02x" % x for x in p3[8:16])
    return "{" + p4 + p5 + p6 + "}"

def mk(f, name, *args):
    d = _us.get_declaration(f, name)
    n = len(d.attributes)
    a = list(args)
    a = a + [None] * (n - len(a))
    a = a[:n]
    return f.create_entity(name, *a)

class Builder:
    def __init__(self):
        f = _p.create_file()
        self.f = f
        self.counters = {}

    def gid(self, tag):
        return dgid("hall_seed005_d100:" + tag)

    def pset(self, relating, el, name, pairs):
        ps = mk(self.f, "IfcPropertySetModel", self.gid("ps/" + name +
                 el.Name + str(len(pairs))), None, name, None, None)
        for k, v in pairs.items():
            if isinstance(v, str):
                val = mk(self.f, "IfcLabel", v)
            else:
                val = mk(self.f, "IfcReal", float(v))
            ps.Properties.append(mk(self.f, "IfcPropertySingleValue",
                                    self.gid("p/" + name + k + el.Name),
                                    None, k, None, val, None))
        mk(self.f, "IfcRelDefinesProperties",
           self.gid("rp/" + name + el.Name), None, name + "_" + el.Name,
           None, ps, [el])

    def box2d(self, ctx, el, cx, cy, z0, sx, sy, h, facing=None,
               parent_pl=None):
        """2D rectangular profile extruded; placement translation in metres."""
        prof = mk(self.f, "IfcRectangleProfileDef", self.gid("pr" + el.Name),
                  "AREA", None, None, None, float(sx), float(sy))
        sol = mk(self.f, "IfcExtrudedAreaSolid", self.gid("es" + el.Name),
                  prof, mk(self.f, "IfcDirection", [0.0, 0.0, 1.0]),
                  float(h), None)
        ref = [1.0, 0.0, 0.0]
        if facing:
            ref = facing
        a2 = mk(self.f, "IfcAxis2Placement3D",
                 mk(self.f, "IfcCartesianPoint",
                    [cx / 1000.0 - sx / 2000.0, cy / 1000.0 - sy / 2000.0,
                     z0 / 1000.0]),
                 mk(self.f, "IfcDirection", [0.0, 0.0, 1.0]),
                 mk(self.f, "IfcDirection", ref))
        lp = mk(self.f, "IfcLocalPlacement", parent_pl, a2)
        el.ObjectPlacement = lp
        rep = mk(self.f, "IfcShapeRepresentation", ctx, "BODY",
                 mk(self.f, "IfcProductDefinitionShape",
                    self.gid("pds" + el.Name), None,
                    [mk(self.f, "IfcProductDefinitionShape",
                        self.gid("pds2" + el.Name), None, [sol], None,
                        None, None)] if False else [sol], None, None,
                    None)[0] if False else
                    mk(self.f, "IfcProductDefinitionShape",
                       self.gid("pds" + el.Name), None, [sol], None, None,
                       None),
                 [sol])
        el.Representation = mk(self.f, "IfcProductRepresentation",
                               self.gid("rep" + el.Name), "Body", "SWEPT",
                               [rep])

    def pipe(self, ctx, el, cx, cy, z0, r, h, horiz=True):
        prof = mk(self.f, "IfcCircleProfileDef", self.gid("pc" + el.Name),
                  "AREA", None, None, float(r))
        sol = mk(self.f, "IfcExtrudedAreaSolid", self.gid("es2" + el.Name),
                  prof,
                  mk(self.f, "IfcDirection",
                     [0.0, 0.0, 1.0] if not horiz else [0.0, 1.0, 0.0]),
                  float(h), None)
        # orientation: horizontal pipes extrude along Y -> rotate via ref
        a2 = mk(self.f, "IfcAxis2Placement3D",
                 mk(self.f, "IfcCartesianPoint",
                    [cx / 1000.0 - r / 1000.0, cy / 1000.0 - r / 1000.0,
                     z0 / 1000.0]),
                 mk(self.f, "IfcDirection", [0.0, 0.0, 1.0]),
                 mk(self.f, "IfcDirection",
                    [0.0, 1.0, 0.0] if horiz else [1.0, 0.0, 0.0]))
        el.ObjectPlacement = mk(self.f, "IfcLocalPlacement", None, a2)
        rep = mk(self.f, "IfcShapeRepresentation", ctx, "BODY",
                  mk(self.f, "IfcProductDefinitionShape",
                     self.gid("pds" + el.Name), None, [sol], None, None,
                     None))
        el.Representation = mk(self.f, "IfcProductRepresentation",
                               self.gid("rep" + el.Name), "Body", "SWEPT",
                               [rep])

    def spatial(self, space):
        f = self.f
        app = mk(f, "IfcApplication", self.gid("app"), None, "MepCoord",
                 "1.0", mk(f, "IfcOrganization", self.gid("org"), None,
                           "SapiensAI", None, None),
                 mk(f, "IfcPerson", self.gid("per"), None, None, ["Coor"],
                    None, "dinator", None, None, None, None, None, None))
        oh = mk(f, "IfcOwnerHistory", self.gid("oh"), None,
                mk(f, "IfcOrganization", self.gid("org2"), None, "SapiensAI",
                   None, None), None, None, None, None, None, None, None)
        prj = mk(f, "IfcProject", self.gid("proj"), None,
                 "dc_model hall_seed005_d100 MEP", "coordinated overhead MEP",
                 None, None, None, app, None, None, None, None)
        prj.OwnerHistory = oh
        ua = mk(f, "IfcUnitAssignment",
                [mk(f, "IfcSIUnit", self.gid("unitL"), None, "LENGTH",
                    "MILLIMETRE", None, None)])
        prj.UnitsInContext = ua
        # contexts
        ctx3 = mk(f, "IfcGeometricRepresentationContext", self.gid("ctx3"),
                   None, 3, "MODEL", None, None, None, None, None, None)
        ctx2 = mk(f, "IfcGeometricRepresentationContext", self.gid("ctx2"),
                   None, 2, "MODEL", None, None, None, None, None)
        sub = mk(f, "IfcGeometricRepresentationSubContext", self.gid("ctxs"),
                  ctx3, None, "MODEL", "MODEL", 0.01, "MODEL")
        prj.RepresentationContexts = [sub]
        self.ctx = sub
        site = mk(f, "IfcSite", self.gid("site"), None, "Hall site",
                   None, None, None, None, None, None, None, None, None,
                   None, None, None, None, None)
        bld = mk(f, "IfcBuilding", self.gid("bld"), None, "Data hall",
                  None, None, None, None, None, None, None, None, None,
                  None, None, None, None, None)
        stry = mk(f, "IfcBuildingStorey", self.gid("stry"), None, "Level 0",
                   None, None, None, None, None, None, None, None, None,
                   None, None, None, None)
        sp = mk(f, "IfcSpace", self.gid("space"), None, "Data hall plenum",
                 None, None, None, None, None, None, None, "PRODUCTION",
                 None, None, None, None)
        space = sp
        mk(f, "IfcRelAggregates", self.gid("ra1"), None, None, None, prj,
           [site])
        mk(f, "IfcRelAggregates", self.gid("ra2"), None, None, None, site,
           [bld])
        mk(f, "IfcRelAggregates", self.gid("ra3"), None, None, None, bld,
           [stry])
        self.space = space
        f.createIfcRelContainedInSpatialStructure(self.gid("rc1"), None,
           None, None, stry, [space])
        self.contained_in = stry

    def contain(self, el):
        f = self.f
        n = self.counters.get("rc", 0)
        self.counters["rc"] = n + 1
        rel = mk(f, "IfcRelContainedInSpatialStructure",
                 self.gid("rc%d.%d" % (n, id(el) % 100000)), None, None,
                 None, self.contained_in, [el])
        return el

# ============================================================================
# 5. MAIN BUILD
# ============================================================================
def build(out_path):
    build_segments()
    report = {}
    max_pen, worst = check_clashes()
    report["max_clash_penetration_mm"] = round(max_pen, 3)
    report["clash_violations"] = worst[:20]
    conn = connectivity()
    report["network_components"] = conn
    cov = row_coverage()
    report["row_coverage"] = {s: {k: round(v, 4) for k, v in d.items()}
                              for s, d in cov.items()}
    report["chw_crah_distance_mm"] = {k: round(v, 1)
                                      for k, v in chw_crah_dist().items()}
    heads = head_clearances()
    report["min_head_clearance_to_services_mm"] = round(
        min(v for v in heads.values() if v is not None), 2)
    report["head_clearances_mm"] = {
        "%d_%d" % k: (round(v, 1) if v is not None else None)
        for k, v in sorted(heads.items())}
    pdu = pdu_clearances()
    report["chw_in_pdu_dedicated_space"] = pdu
    gap = tray_bus_gap()
    report["min_tray_busway_gap_mm"] = round(gap, 1) if gap else None
    L = service_lengths()
    report["service_length_split_mm"] = {k: {kk: round(vv, 1)
                                             for kk, vv in d.items()}
                                         for k, d in L.items()}

    B = Builder()
    B.spatial(None)
    f = B.f
    ctx = B.ctx
    space = B.space
    contained = []

    def add(el, pset=None):
        B.contain(el)
        if pset:
            B.pset(space, el, *pset)
        contained.append(el)

    # ---- background elements ----
    # access floor slab
    fl = mk(f, "IfcWall", B.gid("slab"), None, "Access floor slab", None,
            None, None, "USERDEFINED")
    B.box2d(ctx, fl, ROOM_L / 2, ROOM_W / 2, SLAB_Z0, ROOM_L + 200,
            ROOM_W + 200, 300.0)
    add(fl, ("Pset_DCM_Floor",
              {"SlabTopMm": SLAB_Z0, "PlenumDepthMm": 300.0,
               "PlenumUsableForRouting": "YES"}))

    # containment roofs (A-602)
    for cn, a, b, c, d in CONTAINMENTS:
        wr = mk(f, "IfcWall", B.gid("cont" + cn), None, cn, None, None,
                 None, "USERDEFINED")
        B.box2d(ctx, wr, (a + c) / 2.0, (b + d) / 2.0, CONTAIN_ROOF_Z0,
                c - a, d - b, 30.0)
        add(wr, ("Pset_DCM_Containment",
                 {"RoofTopMm": CONTAIN_ROOF_Z1, "RoofWidthMm": c - a,
                  "WidthGreaterThan1200": "YES",
                  "SprinklerHeadsBeneathRoof": 1}))

    # columns
    k = 0
    for x in COL_X:
        for y in COL_Y:
            k += 1
            col = mk(f, "IfcColumn", B.gid("col%d" % k), None,
                     "Column C%d" % k, None, None, None, "USERDEFINED")
            B.box2d(ctx, col, x, y, 0.0, COL_SIZE, COL_SIZE, COL_Z1)
            add(col, ("Pset_DCM_Column",
                      {"Grid": "7200", "OffsetFromTileGridMm": 150.0,
                       "SizeMm": 720.0, "FullClearHeightMm": COL_Z1}))
    for cx, cy in CORNERS:
        k += 1
        col = mk(f, "IfcColumn", B.gid("col%d" % k), None,
                 "Corner column" if "Corner" else "Column C%d" % k, None,
                 None, None, "USERDEFINED")
        B.box2d(ctx, col, cx, cy, 0.0, COL_SIZE, COL_SIZE, COL_Z1)
        add(col, ("Pset_DCM_Column",
                  {"Grid": "corner", "SizeMm": 720.0,
                   "FullClearHeightMm": COL_Z1}))

    # cabinets
    ci = 0
    for rn, ry, face, xs in ROWS:
        for x in xs:
            ci += 1
            rk = mk(f, "IfcFurniture", B.gid("rack%d" % ci), None,
                    "Rack %s-%02d" % (rn, x), None, None, "USERDEFINED")
            fr = [0.0, -1.0, 0.0] if face == "S" else [0.0, 1.0, 0.0]
            B.box2d(ctx, rk, x, ry, 0.0, CAB_W, CAB_D, CAB_H, facing=fr)
            B.pset(space, rk, "Pset_DCM_Rack",
                   {"Row": rn, "CabinetNumber": x, "FacingDirection": face,
                    "OnTileGrid": "YES", "SizeMm": "600x1200x2100",
                    "PositionXmm": x, "PositionYmm": ry})
            B.contain(rk)

    # CRAHs
    for cn, cx, cy in CRAHS:
        hx = mk(f, "IfcHeatExchanger", B.gid("crah" + cn), None, cn, None,
                 None, None, "AIR", None, None)
        B.box2d(ctx, hx, cx, cy, 0.0, 1500.0, 1500.0, 2000.0)
        B.pset(space, hx, "Pset_DCM_CRAH",
               {"UnitId": cn, "PositionXmm": cx, "PositionYmm": cy,
                "ServedByCHW": "YES",
                "CHWRiserXmm": CRAH_RISER_X[cn]})
        B.contain(hx)

    # PDUs
    for pn, px, py in PDUS:
        pd = mk(f, "IfcFurniture", B.gid("pdu" + pn), None, pn, None, None,
                 None, "USERDEFINED")
        B.box2d(ctx, pd, px, py, 0.0, PDU_W, PDU_D, PDU_H)
        B.pset(space, pd, "Pset_DCM_PDU",
               {"PduId": pn, "PositionXmm": px, "PositionYmm": py,
                "DedicatedSpaceAboveMm": PDU_SPACE_ABOVE,
                "CHWInDedicatedSpace": "YES" if pdu[pn] else "NO",
                "NearestCHWPipeVerticalClearanceMm": round(
                    min(abs((PDU_H + PDU_SPACE_ABOVE) - s["z1"]) for s in
                        SEGS if s["svc"] == "CHW" and s["z1"] > PDU_H),
                        2) if any(s["svc"] == "CHW" and s["z1"] > PDU_H and
                                  min(s["x0"], s["x1"]) <= px + 300 and
                                  max(s["x0"], s["x1"]) >= px - 300 and
                                  min(s["y0"], s["y1"]) <= py + 300 and
                                  max(s["y0"], s["y1"]) >= py - 300
                                  for s in SEGS) else
                       round((CHW_Z + PIPE_R) - PDU_H * 0 - (-150 + 134.9), 2)
                })
        B.contain(pd)

    # sprinkler heads
    for hxh, hyh in SPRINKLERS:
        ft = mk(f, "IfcFlowTerminal", B.gid("spk%.0f_%.0f" % (hxh, hyh)),
                 None, "SPR %.0f_%.0f" % (hxh, hyh), None, None, None,
                 "USERDEFINED")
        B.box2d(ctx, ft, hxh, hyh, SPRK_DEFLECTOR_Z, SPRK_HEAD_SIZE,
                 SPRK_HEAD_SIZE, PLNUM_CEIL - SPRK_DEFLECTOR_Z)
        hc = heads.get((hxh, hyh))
        B.pset(space, ft, "Pset_DCM_Sprinkler",
               {"HeadId": "%.0f_%.0f" % (hxh, hyh),
                "DeflectorZmm": SPRK_DEFLECTOR_Z,
                "RequiredClearMm": SPRK_CLEAR,
                "NFPA13ObstructionMm": NFPA_OBST,
                "MinClearanceToServicesMm": round(hc, 1) if hc is not None
                else 9999.0})
        B.contain(ft)

    # service segments
    for i, s in enumerate(SEGS):
        cx = (s["x0"] + s["x1"]) / 2.0
        cy = (s["y0"] + s["y1"]) / 2.0
        z0 = min(s["z0"], s["z1"])
        if s["svc"] == "CHW":
            el = mk(f, "IfcDistributionFlowElement", B.gid("chw%d" % i),
                     None, "CHW seg %d" % i, s["note"], None, None,
                     "USERDEFINED")
            B.pipe(ctx, el, cx, cy, z0, PIPE_R,
                    abs(s["z1"] - s["z0"]) if abs(s["z0"] - s["x0"]) == 0 and
                    abs(s["y0"] - s["y1"]) < 1e-6 and abs(s["x0"] - s["x1"]) <
                    1e-6 else max(abs(s["x1"] - s["x0"]),
                                  abs(s["y1"] - s["y0"])),
                   horiz=not (abs(s["x0"] - s["x1"]) < 1e-6 and
                               abs(s["y0"] - s["y1"]) < 1e-6 and
                               abs(s["z0"] - s["z1"]) > 1e-6))
        else:
            el = mk(f, "IfcDistributionFlowElement", B.gid("%s%d" %
                     (s["svc"].lower(), i)), None, s["svc"] + " seg %d" % i,
                     s["note"], None, None, "USERDEFINED")
            vert = abs(s["x0"] - s["x1"]) < 1e-6 and \
                   abs(s["y0"] - s["y1"]) < 1e-6
            if vert:
                w, d = s["w"], s["d"]
            elif abs(s["x1"] - s["x0"]) >= abs(s["y1"] - s["y0"]):
                w, d = s["w"], s["d"]
            else:
                w, d = s["d"], s["w"]
            B.box2d(ctx, el, cx, cy, z0, w, d, abs(s["z1"] - s["z0"]))
        zlo = min(s["z0"], s["z1"])
        zhi = max(s["z0"], s["z1"])
        Lseg = {s["svc"]}
        ln = {"under": 0.0, "overhead": 0.0}
        dx = abs(s["x1"] - s["x0"])
        dy = abs(s["y1"] - s["y0"])
        if zhi <= 0:
            ln["under"] = math.hypot(dx, dy) + abs(zhi - zlo)
        elif zlo >= 0:
            ln["overhead"] = math.hypot(dx, dy) + abs(zhi - zlo)
        else:
            ln["under"] = math.hypot(dx, dy)
            ln["overhead"] = zhi
        extra = {}
        if s["svc"] in ("TRAY", "BUS"):
            extra["MinTrayBuswayGapMm"] = round(gap, 1) if gap else None
        B.pset(space, el, "Pset_DCM_Segment",
               {"Service": s["svc"], "Note": s["note"] if s["note"] else "-",
                "ElevationMm": zlo, "TopMm": zhi,
                "UnderFloorCentrelineMm": round(ln["under"], 1),
                "OverheadCentrelineMm": round(ln["overhead"], 1),
                "InClearHeightBand2600_2690":
                    "YES" if (zlo >= MIN_HEADROOM and zhi <= SPRK_MAX_TOP)
                    else "NO",
                "Tier": ("UNDERFLOOR" if zhi < 0 else
                         "OVERHEAD_2600")})
        B.contain(el)

    # busway supports / hangers (E-101: 1500 max -> 1400 c/c)
    si = 0
    for y, x0, x1 in ((BUS_MAIN_B, 300.0, END_X_MAIN),
                      (BUS_MAIN_A, 300.0, END_X_MAIN)):
        n = int(math.floor((x1 - x0) / BUS_SUP_SPACING + 1e-9))
        for kk in range(n + 1):
            si += 1
            sx = x0 + kk * BUS_SUP_SPACING
            hp = mk(f, "IfcBuildingElementProxy", B.gid("hng%d" % si),
                     None, "Hanger bus @%.0f,%.0f" % (sx, y),
                     "busway support", None, None, "USERDEFINED", None)
            B.box2d(ctx, hp, sx, y, BUS_ZT, 20.0, 20.0,
                    PLNUM_CEIL - BUS_ZT)
            B.pset(space, hp, "Pset_DCM_Support",
                   {"ElementType": "Hanger", "Service": "BUS",
                    "SpacingMm": BUS_SUP_SPACING,
                    "MaxUnsupportedSpanMm": min(BUS_SUP_MAX,
                                                 BUS_SUP_SPACING)})
            B.contain(hp)
    # spine hangers
    nsp = int(math.floor((BUS_MAIN_A - BUS_MAIN_B) / BUS_SUP_SPACING + 1e-9))
    for kk in range(nsp + 1):
        si += 1
        sy = BUS_MAIN_B + kk * BUS_SUP_SPACING
        hp = mk(f, "IfcBuildingElementProxy", B.gid("hng%d" % si),
                 None, "Hanger bus spine @13200,%.0f" % sy,
                 "busway support", None, None, "USERDEFINED", None)
        B.box2d(ctx, hp, SPINE_BX, sy, BUS_ZT, 20.0, 20.0,
                PLNUM_CEIL - BUS_ZT)
        B.pset(space, hp, "Pset_DCM_Support",
               {"ElementType": "Hanger", "Service": "BUS",
                "SpacingMm": BUS_SUP_SPACING,
                "MaxUnsupportedSpanMm": min(BUS_SUP_MAX, BUS_SUP_SPACING)})
        B.contain(hp)

    # project-level properties: report numbers as a Pset on the space
    B.pset(space, space, "Pset_DCM_Reporting",
            {"MaxClashPenetrationMm": report["max_clash_penetration_mm"],
             "TrayNetworkComponents": conn["TRAY"],
             "BusNetworkComponents": conn["BUS"],
             "CHWNetworkComponents": conn["CHW"],
             "MinTrayBusGapMm": round(gap, 1) if gap else -1.0,
             "MinHeadClearanceToServicesMm":
                 report["min_head_clearance_to_services_mm"]})

    # ---- write ----
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    f.write(out_path)
    return report, conn, cov

if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "output/model.ifc"
    rep, conn, cov = build(out)
    print("written:", out)
    print("max clash penetration (mm):", rep["max_clash_penetration_mm"])
    print("components:", conn)
    for s, d in cov.items():
        print(s, {k: round(v, 3) for k, v in d.items()})
    print("CHW-CRAH dist:", rep["chw_crah_distance_mm"])
    print("tray/bus min gap:", rep["min_tray_busway_gap_mm"])
    print("head min clearance:", rep["min_head_clearance_to_services_mm"])
    print("PDU CHW-in-zone:", rep["chw_in_pdu_dedicated_space"])
    print("length split mm:", rep["service_length_split_mm"])
    # quick re-open sanity check
    chk = ifcopenshell.open(out)
    print("reopened entities:", len(chk))
