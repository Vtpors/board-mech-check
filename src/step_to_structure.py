#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""STEP 外壳 → structure.json 草稿（自动特征识别，纯文本解析，不依赖任何 CAD 库）。

把「拿到结构件 STEP → 人工量数 → 手写 structure.json」这一步自动化，和 easyeda_geom.py 的板卡侧对称：

    python src/step_to_structure.py cases/case4_enclosure_step/enclosure.step \
        --board data/geom_firstboard.json -o cases/case4_enclosure_step/structure_auto.json

识别流程（只认轴对齐的平面 + 竖直圆柱——Fusion 导出的塑料壳/机加工外壳基本都是这类）：
  1) 外包框 + 所有轴对齐平面的坐标集合（把圆角的弧线极值「吸附」到精确平面值）
  2) 内腔：法向 +z 的水平面里面积最大的当底板内表面 → 内腔 XY 与 z；内腔高度 =
     顶盖内表面 z（法向 −z、覆盖内腔）或 口沿 z（开口外壳） − 螺柱顶 z − 板厚（假设）
  3) 螺柱：同一 (x,y) 上竖直圆柱成对出现（外圆=柱外径，内圆=柱孔）→ H1..Hn / 孔直径 / 柱顶 z；
     没有螺柱时退化为「底板上的竖直通孔」
  4) 侧壁开窗：外壁面（位于外包框最外侧面）上的内环 → 沿墙范围 + z 范围
  5) 自动对齐（给了 --board 时）：把螺柱孔图案与板卡安装孔图案按 8 种朝向（mirror_y × 0/90/180/270）
     逐一匹配平移，取匹配数最多者；孔位对称导致多个朝向并列时，用「开窗 ↔ 连接器位置」消歧
  6) 接口项：窗配最近的连接器 → 沿墙方向用实测窗范围；垂直墙方向（2D 投影）按连接器焊盘包围盒 + 边距

输出的是「草稿」：所有假设都写进 structure.assumptions / auto_notes，请人工核对后再拿去检查。
（本工具不改 STEP、不写回 Fusion；structure_fixed.json 里的修正值仍按 transform 反变换回 STEP 坐标。）
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from checks import _tf_forward, _tf_inverse  # noqa: E402
from specs import FAB_PROCESS, iso273_range  # noqa: E402
from step_measure import _nums, _ref, parse_step  # noqa: E402

SCREWS = ("M2", "M2.5", "M3", "M4", "M5", "M6")
FITS = ("close", "normal", "loose")


# ============================================================ STEP 读取：面 / 环 / 圆弧

def _norm(v):
    l = math.sqrt(sum(i * i for i in v)) or 1.0
    return tuple(i / l for i in v)


def _raw_point(ents, pid):
    """CARTESIAN_POINT / DIRECTION 的 (x,y,z)。"""
    return tuple(_nums(ents[pid][1][1])[:3])


def _placement(ents, pl_id):
    """AXIS2_PLACEMENT_3D → (原点, x 轴, y 轴, z 轴)。z 轴 = 平面法向 / 圆柱轴向。"""
    a = ents[pl_id][1]
    pt = _raw_point(ents, _ref(a[1]))
    z = _norm(_raw_point(ents, _ref(a[2]))) if _ref(a[2]) else (0.0, 0.0, 1.0)
    x = _raw_point(ents, _ref(a[3])) if len(a) > 3 and _ref(a[3]) else (1.0, 0.0, 0.0)
    d = sum(x[i] * z[i] for i in range(3))
    x = _norm(tuple(x[i] - d * z[i] for i in range(3)))
    y = (z[1] * x[2] - z[2] * x[1], z[2] * x[0] - z[0] * x[2], z[0] * x[1] - z[1] * x[0])
    return pt, x, y, z


def _edge_points(ents, ec_id):
    """EDGE_CURVE → 采样点：两端顶点 + 圆弧的 4 个主轴极值点（覆盖圆角矩形/长圆孔的 y/z 极值）。"""
    t, a = ents[ec_id]
    pts = []
    if t != "EDGE_CURVE":
        return pts
    for vi in (a[1], a[2]):
        v = ents[_ref(vi)]
        pts.append(_raw_point(ents, _ref(v[1][1])))
    cv_t, cv_a = ents[_ref(a[3])]
    if cv_t == "CIRCLE":
        c, xd, yd, _ = _placement(ents, _ref(cv_a[1]))
        r = float(cv_a[2])
        for vec in (xd, yd):
            for sgn in (-1.0, 1.0):
                pts.append(tuple(c[k] + sgn * r * vec[k] for k in range(3)))
    return pts


def extract_faces(ents):
    """解析所有 ADVANCED_FACE：平面(n,d) / 圆柱(center,axis,radius) + 每个环的包围盒。"""
    faces = []
    for fid, (t, a) in ents.items():
        if t != "ADVANCED_FACE":
            continue
        brefs = [int(x) for x in re.findall(r"#(\d+)", a[1])]
        sref = _ref(a[2])
        stype, sa = ents[sref]
        loops = []
        for b in brefs:
            bt, ba = ents[b]
            loop_id = _ref(ba[1])
            _, la = ents[loop_id]
            oe_ids = [int(x) for x in re.findall(r"#(\d+)", la[1])]
            pts = []
            for oe in oe_ids:
                _, oa = ents[oe]
                pts += _edge_points(ents, _ref(oa[3]))
            if not pts:
                continue
            xs = [p[0] for p in pts]; ys = [p[1] for p in pts]; zs = [p[2] for p in pts]
            loops.append({"outer": bt == "FACE_OUTER_BOUND",
                          "bbox": [min(xs), max(xs), min(ys), max(ys), min(zs), max(zs)],
                          "n_edges": len(oe_ids)})
        face = {"id": fid, "kind": stype, "loops": loops}
        if stype == "PLANE":
            pt, _, _, n = _placement(ents, _ref(sa[1]))
            face["normal"] = n
            face["coord"] = sum(n[i] * pt[i] for i in range(3))  # d = n·p
            face["point"] = pt
        elif stype == "CYLINDRICAL_SURFACE":
            c, _, _, ax = _placement(ents, _ref(sa[1]))
            face["center"] = c
            face["axis"] = ax
            face["radius"] = float(sa[2])
        faces.append(face)
    return faces


# ============================================================ 小工具

def _axis_aligned(n, tol=1e-3):
    """轴对齐法向 → (轴 0/1/2, 正负号)；否则 None。"""
    ax = [i for i in range(3) if abs(n[i]) > 1 - tol]
    if len(ax) != 1:
        return None
    for i in range(3):
        if i != ax[0] and abs(n[i]) > tol:
            return None
    k = ax[0]
    return k, (1 if n[k] > 0 else -1)


def _outer_bbox(face):
    for lp in face["loops"]:
        if lp["outer"]:
            return lp["bbox"]
    return face["loops"][0]["bbox"] if face["loops"] else None


def _inner_bboxes(face):
    return [lp["bbox"] for lp in face["loops"] if not lp["outer"]]


def _xy_area(bb):
    return max(0.0, bb[1] - bb[0]) * max(0.0, bb[3] - bb[2])


def _covers(bb, cav, eps=0.05):
    return (bb[0] <= cav[0] + eps and bb[2] <= cav[2] + eps
            and bb[1] >= cav[1] - eps and bb[3] >= cav[3] - eps)


def _same_xy(bb, cav, eps=0.25):
    return all(abs(bb[i] - cav[i]) <= eps for i in range(4))


def _inside_xy(inner, outer, eps=0.05):
    return (inner[0] >= outer[0] - eps and inner[2] >= outer[2] - eps
            and inner[1] <= outer[1] + eps and inner[3] <= outer[3] + eps)


def _snap(v, vals, tol=0.06):
    """把弧形极值吸附到最近的精确平面坐标（Fusion 圆弧有 0.01 级舍入误差）。"""
    if not vals:
        return v
    best = min(vals, key=lambda c: abs(c - v))
    return best if abs(best - v) <= tol else v


# ============================================================ 特征识别

def analyze(step_path):
    """识别 STEP 中的外壳几何特征（不涉及板卡）。"""
    step_path = Path(step_path)
    ents = parse_step(str(step_path))
    faces = extract_faces(ents)
    pts = [tuple(_nums(ents[i][1][1])[:3]) for i, (t, a) in ents.items() if t == "CARTESIAN_POINT"]
    if not pts:
        raise ValueError(f"STEP 里没有 CARTESIAN_POINT：{step_path}")
    xs = [p[0] for p in pts]; ys = [p[1] for p in pts]; zs = [p[2] for p in pts]
    outer = [[min(xs), max(xs)], [min(ys), max(ys)], [min(zs), max(zs)]]
    outer_xy = [outer[0][0], outer[0][1], outer[1][0], outer[1][1]]

    coord_sets = {"x": [], "y": [], "z": []}
    horiz = []
    for f in faces:
        if f["kind"] != "PLANE":
            continue
        aa = _axis_aligned(f["normal"])
        if not aa:
            continue
        k, sign = aa
        coord = f["coord"] / sign
        coord_sets["xyz"[k]].append(round(coord, 4))
        if k == 2:
            horiz.append({"face": f, "z": coord, "sign": sign,
                          "outer": _outer_bbox(f), "inner": _inner_bboxes(f)})
    for k in coord_sets:
        coord_sets[k] = sorted(set(coord_sets[k]))

    # ---------- 内腔：底板内表面（法向 +z、在外包框内、面积最大的水平面） ----------
    floor_cands = [h for h in horiz if h["sign"] > 0 and h["z"] > outer[2][0] + 0.01
                   and h["outer"] and _inside_xy(h["outer"][:4], outer_xy, 0.02)
                   and _xy_area(h["outer"][:4]) < _xy_area(outer_xy) - 1.0]
    if not floor_cands:
        raise ValueError("STEP 中未找到底板内表面（法向 +z 的内腔底面）——可能不是封闭/半封闭外壳，暂不支持自动识别")
    floor = max(floor_cands, key=lambda h: _xy_area(h["outer"][:4]))
    floor_z = floor["z"]
    cavity = floor["outer"][:4]  # [xmin, xmax, ymin, ymax]（与 bbox 顺序一致）

    # 顶盖内表面（法向 −z、覆盖内腔、取最低者）；找不到 → 开口外壳，取口沿 z
    down = [h for h in horiz if h["sign"] < 0 and h["z"] > floor_z + 1e-6
            and h["outer"] and _covers(h["outer"][:4], cavity)]
    open_top = False
    if down:
        top_z = min(h["z"] for h in down)
    else:
        rim = [h for h in horiz if h["sign"] > 0 and h["z"] > floor_z + 1e-6
               and h["outer"] and _covers(h["outer"][:4], cavity)
               and any(_same_xy(ib, cavity) for ib in h["inner"])]
        open_top = True
        top_z = max(h["z"] for h in rim) if rim else outer[2][1]

    # ---------- 螺柱 / 底板通孔：竖直圆柱按 (x,y) 分组 ----------
    groups = {}
    for f in faces:
        if f["kind"] != "CYLINDRICAL_SURFACE" or abs(f["axis"][2]) < 0.99:
            continue
        bb = _outer_bbox(f)
        if not bb:
            continue
        key = (round(f["center"][0], 2), round(f["center"][1], 2))
        groups.setdefault(key, []).append({"r": f["radius"], "z0": bb[4], "z1": bb[5]})

    pillars, plain_holes = [], []
    for (cx, cy), items in groups.items():
        segs = {}
        for c in items:
            rk = round(c["r"], 3)
            if rk in segs:
                segs[rk] = [min(segs[rk][0], c["z0"]), max(segs[rk][1], c["z1"])]
            else:
                segs[rk] = [c["z0"], c["z1"]]
        rads = sorted(segs, reverse=True)
        pillar = None
        for i, ro in enumerate(rads):
            for ri in rads[i + 1:]:
                if ro - ri < 0.2:
                    continue
                zr = segs[ro]
                if (abs(zr[0] - segs[ri][0]) < 0.05 and abs(zr[1] - segs[ri][1]) < 0.05
                        and zr[1] > floor_z + 0.05):
                    pillar = {
                        "cx": cx, "cy": cy, "od": 2 * ro, "hole_d": 2 * ri,
                        "z0": zr[0], "z1": zr[1],
                        "base_holes": sorted(
                            {(round(2 * r, 2), round(a, 2), round(b, 2))
                             for r, (a, b) in segs.items() if r < ri - 0.1 or b <= floor_z + 0.05}),
                    }
                    break
            if pillar:
                break
        if pillar:
            pillars.append(pillar)
        else:
            # 没有螺柱：底板上直接开的竖直通孔（半径 1.0~3.5，从底面起、不超过内腔底面）
            cand = [(r, z) for r, z in segs.items()
                    if 1.0 <= r <= 3.5 and z[0] <= outer[2][0] + 0.05 and z[1] <= floor_z + 0.05]
            if len(segs) == 1 and cand:
                r, z = cand[0]
                plain_holes.append({"cx": cx, "cy": cy, "hole_d": 2 * r, "z0": z[0], "z1": z[1]})
    pillars.sort(key=lambda p: (round(p["cy"], 2), round(p["cx"], 2)))
    plain_holes.sort(key=lambda p: (round(p["cy"], 2), round(p["cx"], 2)))

    # ---------- 侧壁开窗：外壁面（在最外侧面）上的内环 ----------
    windows = []
    for f in faces:
        if f["kind"] != "PLANE":
            continue
        aa = _axis_aligned(f["normal"])
        if not aa or aa[0] not in (0, 1):
            continue
        k, sign = aa
        coord = f["coord"] / sign
        ext = outer[k]
        if abs(coord - ext[0]) > 0.01 and abs(coord - ext[1]) > 0.01:
            continue
        side = "min" if abs(coord - ext[0]) <= 0.01 else "max"
        along = 1 - k  # x 墙沿 y 展开；y 墙沿 x 展开
        for bb in _inner_bboxes(f):
            a0 = _snap(bb[2 * along], coord_sets["xyz"[along]])
            a1 = _snap(bb[2 * along + 1], coord_sets["xyz"[along]])
            z0 = _snap(bb[4], coord_sets["z"])
            z1 = _snap(bb[5], coord_sets["z"])
            if (a1 - a0) < 1.0 or (z1 - z0) < 1.0:
                continue
            windows.append({
                "wall_axis": "x" if k == 0 else "y", "wall_side": side,
                "wall_pos": round(coord, 4),
                "span_axis": "y" if k == 0 else "x",
                "span_mm": [round(a0, 3), round(a1, 3)],
                "z_mm": [round(z0, 3), round(z1, 3)],
            })
    windows.sort(key=lambda w: (w["wall_axis"], w["wall_side"], w["span_mm"][0]))

    return {
        "outer": outer, "coord_sets": coord_sets,
        "floor_z": floor_z, "top_z": top_z, "open_top": open_top, "cavity_xy": cavity,
        "pillars": pillars, "plain_holes": plain_holes, "windows": windows,
    }


# ============================================================ 板卡对齐 + 接口

def infer_mate(d_mm):
    """按 ISO 273 档位反推螺钉规格/配合档。

    注意：档位区间跨螺钉会重叠（如 Ø3.2 同时落在 M3 close 3.20~3.32 与 M2.5 loose 3.10~3.35 里），
    此时按「取大螺钉」处理（设计上 Ø3.2 孔通常是 M3 过孔而非 M2.5 松孔），并标 ambiguous 提醒人工核对；
    不在任何区间内则取最近的档位并标 exact=False。
    """
    matches, best = [], None
    for s in SCREWS:
        for fit in FITS:
            lo, hi = iso273_range(s, fit)
            if lo - 1e-6 <= d_mm <= hi + 1e-6:
                matches.append((SCREWS.index(s), s, fit))
            mid = (lo + hi) / 2.0
            dist = abs(d_mm - mid)
            if best is None or dist < best[0]:
                best = (dist, s, fit)
    if matches:
        matches.sort(reverse=True)
        _, s, fit = matches[0]
        return {"screw": s, "fit": fit, "exact": True, "ambiguous": len(matches) > 1,
                "options": [f"{m[1]} {m[2]}" for m in matches]}
    _, s, fit = best
    return {"screw": s, "fit": fit, "exact": False, "ambiguous": False, "options": []}


def _board_mount_candidates(board):
    """板卡上可当安装孔的孔：圆孔、非器件焊盘孔（designator 为空）。"""
    out = []
    for h in board.get("holes") or []:
        if h.get("designator") or h.get("kind") != "round":
            continue
        d, cx, cy = h.get("d_mm"), h.get("cx_mm"), h.get("cy_mm")
        if d is None or cx is None or cy is None:
            continue
        out.append({"x": float(cx), "y": float(cy), "d": float(d)})
    return out


def _tf_probe_key(c):
    """把 transform 作用在 3 个探针点上的结果（用于判断两个候选是否等价）。"""
    return tuple(round(v, 4) for pt in ((0.0, 0.0), (1.0, 0.0), (0.0, 1.0))
                 for v in _tf_forward(pt[0], pt[1], c["mirror_y"], c["rotate_deg"], c["translate_mm"]))


def _window_connector_score(cand, windows, board):
    """候选 transform 的「开窗↔连接器」吻合度（越小越好），返回 (总代价, 沿墙中心偏差之和)。

    代价 = 每个窗：沿墙方向 |窗中心 − 连接器中心| + 垂直墙方向「窗所在墙面到连接器包围盒」的间隙。
    只比沿墙中心会分不清「东墙」与「西墙」（镜像+180° 旋转后窗会跑到板的另一侧）；
    加上墙面间隙后，窗必须落在连接器所在的那一侧墙上，朝向就唯一了。
    """
    comps = [c for c in (board.get("components") or [])
             if c.get("pads_bbox_mm") and len(c["pads_bbox_mm"]) == 4]
    if not windows or not comps:
        return None
    mirror, rot, tr = cand["mirror_y"], float(cand["rotate_deg"]), cand["translate_mm"]
    total, along_sum = 0.0, 0.0
    for w in windows:
        if w["wall_axis"] == "x":
            P = [_tf_forward(w["wall_pos"], a, mirror, rot, tr) for a in w["span_mm"]]
        else:
            P = [_tf_forward(a, w["wall_pos"], mirror, rot, tr) for a in w["span_mm"]]
        axis = 0 if abs(P[0][0] - P[1][0]) > abs(P[0][1] - P[1][1]) else 1
        perp = 1 - axis
        ctr = (P[0][axis] + P[1][axis]) / 2.0      # 窗中心（沿墙方向，PCB 坐标）
        wall_perp = (P[0][perp] + P[1][perp]) / 2.0  # 窗所在墙面（垂直墙方向，PCB 坐标）
        best = None
        for comp in comps:
            bb = comp["pads_bbox_mm"]
            bc = (bb[0] + bb[2]) / 2.0 if axis == 0 else (bb[1] + bb[3]) / 2.0
            lo, hi = (bb[0], bb[2]) if perp == 0 else (bb[1], bb[3])
            gap = 0.0 if lo <= wall_perp <= hi else min(abs(wall_perp - lo), abs(wall_perp - hi))
            along = abs(bc - ctr)
            cost = along + gap
            if best is None or cost < best[0]:
                best = (cost, along)
        total += best[0]
        along_sum += best[1]
    return total, along_sum


def match_board(an, board, disambiguate=True, match_tol=1.0):
    """螺柱孔图案 ↔ 板卡安装孔图案：8 种朝向逐一试平移；对称时用开窗↔连接器消歧。"""
    holes = _board_mount_candidates(board)
    pillars = an["pillars"]
    if not pillars or not holes:
        return None
    p0 = pillars[0]
    cands = []
    for mirror in (False, True):
        for rot in (0.0, 90.0, 180.0, 270.0):
            fx0, fy0 = _tf_forward(p0["cx"], p0["cy"], mirror, rot, (0.0, 0.0))
            best_o = None
            for h in holes:
                if abs(h["d"] - p0["hole_d"]) > 1.0:
                    continue
                t = (h["x"] - fx0, h["y"] - fy0)
                used, cnt, err = set(), 0, 0.0
                for p in pillars:
                    X, Y = _tf_forward(p["cx"], p["cy"], mirror, rot, t)
                    nb = None
                    for j, h2 in enumerate(holes):
                        if j in used or abs(h2["d"] - p["hole_d"]) > 1.0:
                            continue
                        dist = math.hypot(X - h2["x"], Y - h2["y"])
                        if dist <= match_tol and (nb is None or dist < nb[0]):
                            nb = (dist, j)
                    if nb:
                        used.add(nb[1]); cnt += 1; err += nb[0]
                if best_o is None or (cnt, -err) > (best_o["matched"], -best_o["err_mm"]):
                    best_o = {"mirror_y": mirror, "rotate_deg": rot,
                              "translate_mm": [round(t[0], 3), round(t[1], 3)],
                              "matched": cnt, "err_mm": round(err, 3)}
            if best_o:
                cands.append(best_o)
    if not cands:
        return None
    top = max(c["matched"] for c in cands)
    cands = [c for c in cands if c["matched"] == top]
    cands.sort(key=lambda c: c["err_mm"])
    uniq, seen = [], set()
    for c in cands:
        k = _tf_probe_key(c)
        if k in seen:
            continue
        seen.add(k); uniq.append(c)
    cands = uniq

    info = {"candidates": len(cands), "matched": top, "of": len(pillars),
            "ambiguous": len(cands) > 1, "how": None, "window_score_mm": None}
    chosen = cands[0]
    if len(cands) > 1 and disambiguate:
        scored = []
        for c in cands:
            sc = _window_connector_score(c, an["windows"], board)
            if sc is not None:
                scored.append((round(sc[0], 3), round(sc[1], 3), c))
        if len(scored) == len(cands):
            scored.sort(key=lambda x: x[0])
            if scored[0][0] + 0.5 < scored[1][0]:
                chosen = scored[0][2]
                info["ambiguous"] = False
                info["how"] = ("开窗↔连接器位置消歧（窗所在墙面正对连接器一侧，"
                               f"窗中心与最近连接器中心偏差 {scored[0][1]:.3f}mm）")
                info["window_score_mm"] = scored[0][1]
    info["transform"] = {"mirror_y": chosen["mirror_y"], "rotate_deg": chosen["rotate_deg"],
                         "translate_mm": chosen["translate_mm"]}
    info["err_mm"] = chosen["err_mm"]
    return info


def build_interfaces(an, transform, board, clearance=0.5, max_offset=8.0):
    """每个侧壁开窗 → 最近的连接器 → 生成 structure.interfaces 项（坐标在结构/STEP 坐标系）。"""
    comps = [c for c in (board.get("components") or [])
             if c.get("pads_bbox_mm") and len(c["pads_bbox_mm"]) == 4]
    mirror, rot, tr = transform["mirror_y"], float(transform["rotate_deg"]), transform["translate_mm"]
    out, notes = [], []
    for i, w in enumerate(an["windows"]):
        if w["wall_axis"] == "x":
            P = [_tf_forward(w["wall_pos"], a, mirror, rot, tr) for a in w["span_mm"]]
        else:
            P = [_tf_forward(a, w["wall_pos"], mirror, rot, tr) for a in w["span_mm"]]
        axis = 0 if abs(P[0][0] - P[1][0]) > abs(P[0][1] - P[1][1]) else 1
        span = sorted([P[0][axis], P[1][axis]])
        ctr = (span[0] + span[1]) / 2.0
        best = None
        for comp in comps:
            bb = comp["pads_bbox_mm"]
            bc = (bb[0] + bb[2]) / 2.0 if axis == 0 else (bb[1] + bb[3]) / 2.0
            dist = abs(bc - ctr)
            if best is None or dist < best[0]:
                best = (dist, comp)
        if best is None or best[0] > max_offset:
            notes.append(
                f"侧壁开窗（{w['wall_axis']}={w['wall_pos']}，沿 {w['span_axis']} "
                f"{w['span_mm'][0]}~{w['span_mm'][1]}，z {w['z_mm'][0]}~{w['z_mm'][1]}）"
                f"未匹配到距离 ≤ {max_offset}mm 的连接器，未生成接口项——请手动补 interfaces")
            continue
        dist, comp = best
        bb = comp["pads_bbox_mm"]
        if axis == 0:  # 窗沿 PCB x 展开；垂直墙方向为 y
            cx_pcb, w_pcb = ctr, span[1] - span[0]
            cy_pcb, h_pcb = (bb[1] + bb[3]) / 2.0, (bb[3] - bb[1]) + 2 * clearance
        else:          # 窗沿 PCB y 展开；垂直墙方向为 x
            cy_pcb, h_pcb = ctr, span[1] - span[0]
            cx_pcb, w_pcb = (bb[0] + bb[2]) / 2.0, (bb[2] - bb[0]) + 2 * clearance
        scx, scy = _tf_inverse(cx_pcb, cy_pcb, mirror, rot, tr)
        w_st, h_st = (h_pcb, w_pcb) if rot in (90.0, 270.0) else (w_pcb, h_pcb)
        out.append({
            "id": f"IF{i + 1}", "designator": comp.get("designator"),
            "opening": {"cx_mm": round(scx, 4), "cy_mm": round(scy, 4),
                        "w_mm": round(w_st, 3), "h_mm": round(h_st, 3)},
            "align_tol_mm": 0.5, "clearance_warn_mm": 0.3, "clearance_mm": clearance,
        })
        notes.append(
            f"开窗 → {comp.get('designator')}：沿墙方向实测窗宽 {span[1] - span[0]:.3f}mm、"
            f"窗中心与连接器中心偏差 {dist:.3f}mm；垂直墙方向按焊盘包围盒 + 每边 {clearance}mm 边距生成")
    return out, notes


# ============================================================ 生成 structure.json 草稿

def generate(step_path, board_path=None, board_thickness=1.6, pos_tol=0.05, fab="npth_rout",
             clearance=0.5, match_radius=5.0, disambiguate=True, match_tol=1.0):
    if fab not in FAB_PROCESS:
        raise ValueError(f"未知 fab: {fab}（可选：{', '.join(sorted(FAB_PROCESS))}）")
    step_path = Path(step_path)
    an = analyze(step_path)
    board = json.loads(Path(board_path).read_text(encoding="utf-8")) if board_path else None

    pillars, plain = an["pillars"], an["plain_holes"]
    src = pillars if pillars else plain
    seat_z = max(p["z1"] for p in pillars) if pillars else an["floor_z"]
    cav_h = round(an["top_z"] - (seat_z + board_thickness), 3)

    assumptions, notes = [], []

    mhs, base_smaller = [], []
    for i, p in enumerate(src):
        hole_d = round(p["hole_d"], 3)
        mate = infer_mate(hole_d)
        if not mate["exact"]:
            notes.append(f"H{i + 1}: 柱孔 Ø{hole_d} 不在 ISO 273 标准档位区间内，按最近的 {mate['screw']} {mate['fit']} 处理——请核对")
        elif mate.get("ambiguous"):
            notes.append(f"H{i + 1}: 柱孔 Ø{hole_d} 同时落在 {' / '.join(mate['options'])} 区间内，"
                         f"按大螺钉 {mate['screw']} {mate['fit']} 处理——请核对实际螺钉规格")
        if pillars:
            for (bd, _z0, _z1) in p.get("base_holes") or []:
                if abs(bd - hole_d) > 0.05:
                    base_smaller.append(bd)
        mhs.append({
            "id": f"H{i + 1}", "x_mm": round(p["cx"], 3), "y_mm": round(p["cy"], 3),
            "mate": {"type": "screw_clearance", "screw": mate["screw"], "fit": mate["fit"]},
            "fab": fab, "pos_tol_mm": pos_tol, "match_radius_mm": match_radius,
        })

    if pillars:
        ods = sorted({round(p["od"], 2) for p in pillars})
        hds = sorted({round(p["hole_d"], 2) for p in pillars})
        tops = sorted({round(p["z1"], 2) for p in pillars})
        notes.append(
            f"识别到 {len(pillars)} 个螺柱：柱外径 Ø{'/'.join(str(v) for v in ods)}、"
            f"柱孔 Ø{'/'.join(str(v) for v in hds)}、柱顶 z={'/'.join(str(v) for v in tops)}"
            f"（底板内表面 z={round(an['floor_z'], 2)}）")
        if len(tops) > 1:
            notes.append(f"各螺柱顶面高度不一致 {tops}：内腔净高按最高柱顶 z={round(seat_z, 2)} 计算，请核对板子是否同时落在所有柱上")
    elif plain:
        notes.append(f"未识别到螺柱：把底板上的 {len(plain)} 个竖直通孔当作安装孔（板直接贴底板）")
    else:
        notes.append("⚠ 未识别到螺柱或底板安装孔：mounting_holes 为空，只能做限高检查")

    if base_smaller:
        bs = "/".join(str(v) for v in sorted(set(base_smaller)))
        assumptions.append(
            f"注意：底板上的穿孔 Ø{bs} 比柱内孔小（Ø{round(src[0]['hole_d'], 2)}）——若螺钉要穿过底板，"
            "需确认底板孔是否也要放大；本草稿只按螺柱孔直径判螺钉过孔配合")

    assumptions.append(
        f"板厚按 {board_thickness} mm 假设（模型里没有板）：内腔净高 = 顶/口沿 z {round(an['top_z'], 3)} − "
        f"{'螺柱顶' if pillars else '底板内表面'} z {round(seat_z, 3)} − 板厚 {board_thickness} = {cav_h} mm")
    if an["open_top"]:
        assumptions.append(
            f"STEP 中未找到覆盖内腔的顶盖内表面（开口外壳，口沿 z={round(an['top_z'], 3)}）：内腔净高按口沿高度算；"
            "若上方另有顶盖/机壳，请把顶盖内表面高度填进 cavity.height_mm（会更严格）")
    assumptions.append(
        f"安装孔工艺按 {fab}（{FAB_PROCESS[fab]['desc']}），结构位置公差 {pos_tol} mm；"
        "fit 档位由柱孔直径按 ISO 273 自动匹配（区间见 src/specs.py）")

    transform = None
    minfo = None
    if board is not None:
        if src:
            minfo = match_board(an, board, disambiguate=disambiguate, match_tol=match_tol)
        if minfo:
            transform = minfo["transform"]
            msg = (f"对齐：螺柱孔图案匹配到板卡安装孔 {minfo['matched']}/{minfo['of']} 个；"
                   f"{minfo['candidates']} 个朝向候选并列（对称孔位）")
            if minfo["how"]:
                msg += f"；{minfo['how']}"
            elif minfo["ambiguous"]:
                msg += "；⚠ 朝向无法自动确定（对称孔位且无开窗/连接器可消歧），暂取 mirror_y=False, rotate=0°——请用非对称特征核对"
            notes.append(msg)
            notes.append(
                f"transform = mirror_y:{transform['mirror_y']}, rotate_deg:{transform['rotate_deg']:g}, "
                f"translate_mm:{transform['translate_mm']}（孔位匹配残差 {minfo['err_mm']} mm）")
        elif src:
            notes.append("⚠ 螺柱孔与板卡安装孔匹配不上（孔径差 > 1.0mm 或距离 > 1.0mm），未生成 transform——"
                         "请手动核对结构坐标系与装配朝向")

    interfaces = []
    if board is not None and transform and an["windows"]:
        interfaces, if_notes = build_interfaces(an, transform, board, clearance=clearance)
        notes += if_notes
        if interfaces:
            assumptions.append(
                f"接口开窗：沿墙方向取 STEP 实测窗范围；垂直墙方向（2D 投影，无物理意义）"
                f"按连接器焊盘包围盒 + 每边 {clearance} mm 边距生成")
    elif an["windows"]:
        notes.append(f"检测到 {len(an['windows'])} 个侧壁开窗，但未生成接口项（需要给 --board 且对齐成功才能匹配连接器）")

    proj = board.get("project") if isinstance(board, dict) else None
    st = {
        "name": f"{step_path.stem}_auto",
        "board": proj.get("name") if isinstance(proj, dict) else proj,
        "source": f"由 src/step_to_structure.py 自动识别自 {step_path.name}（几何自动识别，假设见 assumptions；请人工核对）",
        "coordinate_note": "坐标为 STEP 模型坐标（mm）；transform（mirror_y / rotate_deg / translate_mm）由螺柱孔图案匹配"
                           " + 开窗↔连接器消歧自动得出；结构侧修正值会按 transform 反变换回 STEP 坐标。",
        "warn_margin_mm": 0.03,
        "cavity": {"height_mm": cav_h, "warn_margin_mm": 0.5},
        "mounting_holes": mhs,
    }
    if interfaces:
        st["interfaces"] = interfaces
    if transform:
        st["transform"] = transform
    st["assumptions"] = assumptions
    st["auto_notes"] = notes
    return {"structure": st, "match": minfo, "analysis": an}


def main(argv=None):
    ap = argparse.ArgumentParser(description="STEP 外壳 → structure.json 草稿（自动识别螺柱/开窗/内腔 + 对齐板卡）")
    ap.add_argument("step_file", help="结构件 STEP（平面+圆柱，Fusion 导出的外壳）")
    ap.add_argument("--board", help="板卡几何 JSON（data/geom_*.json）；给了才能自动对齐并生成 transform / interfaces")
    ap.add_argument("-o", "--out", help="输出 structure.json 路径（不给则只打印摘要）")
    ap.add_argument("--board-thickness", type=float, default=1.6, help="板厚假设 mm（默认 1.6）")
    ap.add_argument("--pos-tol", type=float, default=0.05, help="结构位置公差假设 mm（默认 0.05）")
    ap.add_argument("--fab", default="npth_rout", choices=sorted(FAB_PROCESS), help="无铜安装孔工艺假设")
    ap.add_argument("--clearance", type=float, default=0.5, help="开窗修正/生成时每边边距 mm（默认 0.5）")
    ap.add_argument("--no-disambiguate", action="store_true", help="不用开窗↔连接器消歧（对照用）")
    a = ap.parse_args(argv)

    r = generate(a.step_file, board_path=a.board, board_thickness=a.board_thickness,
                 pos_tol=a.pos_tol, fab=a.fab, clearance=a.clearance,
                 disambiguate=not a.no_disambiguate)
    st = r["structure"]
    if a.out:
        Path(a.out).write_text(json.dumps(st, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"== {st['name']} ==")
    print(f"内腔净高: {st['cavity']['height_mm']} mm")
    print(f"安装孔: {len(st['mounting_holes'])} 个"
          + (" -> " + ", ".join(f"{m['id']}({m['x_mm']},{m['y_mm']}) {m['mate']['screw']} {m['mate']['fit']}"
                               for m in st["mounting_holes"]) if st["mounting_holes"] else ""))
    if st.get("interfaces"):
        print("接口: " + ", ".join(f"{it['id']}={it['designator']} opening={it['opening']}" for it in st["interfaces"]))
    if st.get("transform"):
        print("transform:", json.dumps(st["transform"], ensure_ascii=False))
    print("假设 / 提醒:")
    for s in st["assumptions"] + st["auto_notes"]:
        print("  -", s)
    if a.out:
        print(f"已写出: {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
