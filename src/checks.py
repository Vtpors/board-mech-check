#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板卡↔结构协同检查（三类检查）+ 修正参数输出。

输入：
  --board  几何 JSON（easyeda_geom.py 产出，或手动填写同结构 JSON）
  --structure 结构参数 JSON（手工或后续从 Fusion 导出）
输出（--out-dir 下）：
  report.md             人类可读检查报告
  result.json           结构化结果
  corrections.json      修正建议列表（side=structure 的可直接回填）
  structure_fixed.json  已应用结构侧修正后的结构参数

三类检查（范围仅此三类）：
  1. 安装孔对位：PCB 统一孔表（焊盘钻孔 ROUND/SLOT + MULTI 层 Fill 圆） vs 结构孔位/规格
  2. 接口遮挡：连接器焊盘包围盒 vs 结构开孔
  3. 限高冲突：器件高度 vs 内腔净高（可分区）
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from specs import (  # noqa: E402
    FAB_PROCESS, HEATSET_INSERTS, ISO273, SMT_NUTS, SCREW_MAJOR,
    default_fab, iso273_range,
)

RANK = {"PASS": 0, "WARN": 1, "FAIL": 2}
STATUS_TEXT = {"PASS": "通过", "WARN": "注意", "FAIL": "不通过", "SKIPPED": "跳过"}


def worst(statuses):
    s = "PASS"
    for x in statuses:
        if x in RANK and RANK[x] > RANK[s]:
            s = x
    return s


def _f(v, n=3):
    if v is None:
        return "—"
    return f"{float(v):.{n}f}".rstrip("0").rstrip(".") if "." in f"{float(v):.{n}f}" else f"{float(v):.{n}f}"


def _hole_label(h):
    if h["kind"] == "slot":
        return f"槽孔 {_f(h['w_mm'])}×{_f(h['l_mm'])}"
    if h["kind"] == "round":
        return f"圆孔 Ø{_f(h['d_mm'])}"
    if h["kind"] == "rect":
        return f"方孔 {_f(h.get('w_mm'))}×{_f(h.get('l_mm'))}"
    if h["kind"] == "round_rect":
        return f"圆角方孔 {_f(h.get('w_mm'))}×{_f(h.get('l_mm'))}"
    return str(h.get("kind"))


# ============================================================ 1) 安装孔对位

def _eval_mount_hole(hole, mh, warn_margin):
    """评估单个安装孔。返回 (item, corrections)。"""
    mate = mh.get("mate") or {}
    typ = mate.get("type", "screw_clearance")
    tx, ty = float(mh["x_mm"]), float(mh["y_mm"])
    pos_tol = float(mh.get("pos_tol_mm", 0.0))
    dx, dy = float(hole["cx_mm"]) - tx, float(hole["cy_mm"]) - ty
    kind = hole.get("kind")
    issues, notes, suggestions = [], [], []
    status = "PASS"
    metrics = {}
    corr = []

    def fail(msg):
        nonlocal status
        issues.append(msg)
        status = worst([status, "FAIL"])

    def warn(msg):
        nonlocal status
        issues.append(msg)
        status = worst([status, "WARN"])

    # 尺寸判定公用：D 为用于配合的"直径/宽度"
    D = float(hole["d_mm"]) if kind == "round" and hole.get("d_mm") is not None else float(hole.get("w_mm"))
    if kind == "slot":
        w, l = float(hole["w_mm"]), float(hole["l_mm"])
        ang = float(hole.get("angle_deg") or 0.0)
        a = math.radians(ang)
        u = dx * math.cos(a) + dy * math.sin(a)
        v = -dx * math.sin(a) + dy * math.cos(a)
        metrics["slot_offset_long_mm"] = round(u, 4)
        metrics["slot_offset_short_mm"] = round(v, 4)

    if typ in ("screw_clearance", "heatset_insert"):
        screw = mate.get("screw")
        fit = mate.get("fit", "normal")
        if screw not in SCREW_MAJOR or fit not in ISO273.get(screw, {}):
            item = {"id": mh.get("id"), "status": "FAIL",
                    "issues": [f"无法识别的螺钉/档位：{mate!r}（支持 M2/M2.5/M3/M4/M5/M6 × close/normal/loose）"]}
            return item, []
        spec_lo, spec_hi = iso273_range(screw, fit)
        ds = SCREW_MAJOR[screw]
        fab_key = mh.get("fab") or default_fab(hole.get("plated"))
        if fab_key not in FAB_PROCESS:
            fail(f"未知加工工艺 {fab_key!r}（可选 {', '.join(FAB_PROCESS)}）")
            fab = FAB_PROCESS["pth_drill"]
        else:
            fab = FAB_PROCESS[fab_key]

        # (a) 设计孔径是否落在 ISO 273 档位区间
        if D is None:
            fail("孔缺少可用于判定的直径/宽度")
        elif D < spec_lo - 1e-6:
            fail(f"孔径 {_f(D)}mm 小于 ISO 273 {screw} {fit} 档下限 {_f(spec_lo)}mm（可能穿不进螺钉）")
            corr.append({
                "side": "pcb", "path": f"孔@{hole.get('designator') or '?'}#{hole.get('pad_number') or '-'}",
                "set": {"hole_design_mm": round(spec_lo, 3)},
                "reason": f"孔径 {_f(D)}mm < ISO 273 {screw} {fit} 档下限 {_f(spec_lo)}mm，建议加大到 ≥{_f(spec_lo)}mm",
            })
        elif D > spec_hi + 1e-6:
            warn(f"孔径 {_f(D)}mm 大于 {screw} {fit} 档上限 {_f(spec_hi)}mm（偏松，定心/承压变差）")
        else:
            notes.append(f"设计孔径 {_f(D)}mm 符合 ISO 273 {screw} {fit} 档 {_f(spec_lo)}–{_f(spec_hi)}mm")

        # (b) 加工公差最坏情况下的侧隙 + 位置容差
        fab_lo = fab["lo"]
        if kind == "slot":
            allow_long = (l + fab_lo - ds) / 2.0 - pos_tol
            allow_short = (w + fab_lo - ds) / 2.0 - pos_tol
            metrics.update({"worst_w_mm": round(w + fab_lo, 3), "worst_l_mm": round(l + fab_lo, 3),
                            "allowed_long_mm": round(allow_long, 4),
                            "allowed_short_mm": round(allow_short, 4)})
            if allow_long < -1e-9 or allow_short < -1e-9:
                fail(f"按{fab['desc']}最坏尺寸（宽 {_f(w + fab_lo)}、长 {_f(l + fab_lo)}）相对 {screw} 螺钉(大径 {_f(ds)}mm)无侧隙，零偏差也装不进")
            else:
                m_long = allow_long - abs(u)
                m_short = allow_short - abs(v)
                margin = min(m_long, m_short)
                metrics["margin_mm"] = round(margin, 4)
                if margin < 0:
                    fail(f"孔位偏移超限：长轴方向 {_f(u)}mm / 短轴 {_f(v)}mm，允许 {_f(allow_long)}/{_f(allow_short)}mm（差 {_f(-margin)}mm）")
                elif margin < warn_margin:
                    warn(f"孔位余量仅 {_f(margin)}mm（< {_f(warn_margin)}mm）")
        else:
            allow = (D + fab_lo - ds) / 2.0 - pos_tol
            dist = math.hypot(dx, dy)
            metrics.update({"worst_d_mm": round(D + fab_lo, 3), "allowed_offset_mm": round(allow, 4),
                            "offset_mm": round(dist, 4)})
            if allow < -1e-9:
                if D + fab_lo < ds - 1e-9:
                    fail(f"按{fab['desc']}最坏孔径 {_f(D + fab_lo)} < {screw} 螺钉大径 {_f(ds)}mm，零偏差也装不进")
                else:
                    fail(f"按{fab['desc']}最坏孔径 {_f(D + fab_lo)} 与 {screw} 大径 {_f(ds)}mm 无侧隙；"
                         f"再扣结构位置公差 {_f(pos_tol)}mm 后，零偏差也装不进")
                if fit != "loose":
                    next_fit = "normal" if fit == "close" else "loose"
                    next_d = ISO273[screw][next_fit]
                    suggestions.append(
                        f"建议 PCB 孔由 {_f(D)}mm 改到 ISO 273 {screw} {next_fit}=Ø{_f(next_d)}mm"
                        f"（或指定精锣 ±0.10 / 减小结构位置公差）；当前：{fit} 档 + {fab['desc']}")
                    corr.append({
                        "side": "pcb", "path": f"pcb.hole_for[{mh.get('id')}]",
                        "set": {"hole_design_mm": round(next_d, 3)},
                        "reason": (f"{fit} 档 {_f(D)}mm 在{fab['desc']}下最坏 {_f(D + fab_lo)}mm，与 {screw} 大径 {_f(ds)}mm "
                                   f"无有效侧隙（再扣位置公差 {_f(pos_tol)}mm）；改 {next_fit} 档 Ø{_f(next_d)}mm 可留出余量"),
                    })
                else:
                    suggestions.append("已是 loose 档仍无侧隙：请改用精锣（±0.10）或减小结构位置公差/换更小螺钉")
            else:
                margin = allow - dist
                metrics["margin_mm"] = round(margin, 4)
                if margin < 0:
                    fail(f"孔位偏移 {_f(dist)}mm 超过可容许 {_f(allow)}mm（超 {_f(-margin)}mm）")
                elif margin < warn_margin:
                    warn(f"孔位余量仅 {_f(margin)}mm（< {_f(warn_margin)}mm）")

        metrics.update({"spec_lo_mm": spec_lo, "spec_hi_mm": spec_hi, "fit": fit,
                        "fab": fab_key, "fab_desc": fab["desc"], "pos_tol_mm": pos_tol})
        if typ == "heatset_insert":
            hs = HEATSET_INSERTS.get(screw)
            if hs:
                notes.append(hs["note"])

    elif typ == "smt_nut":
        part = mate.get("part")
        sp = SMT_NUTS.get(part)
        if not sp:
            item = {"id": mh.get("id"), "status": "FAIL",
                    "issues": [f"未知贴片螺母型号 {part!r}（已收录：{', '.join(SMT_NUTS)}）"]}
            return item, []
        lo, hi = sp["hole_mm"], round(sp["hole_mm"] + sp["tol_plus"], 3)
        if D is None:
            fail("孔缺少尺寸")
        elif D < lo - 1e-6:
            fail(f"孔径 {_f(D)}mm 小于 {part} 规定板孔 {_f(lo)}+0.08mm")
        elif D > hi + 1e-6:
            warn(f"孔径 {_f(D)}mm 大于 {part} 规定板孔上限 {_f(hi)}mm")
        else:
            notes.append(f"孔径 {_f(D)}mm 符合 {part} 板孔 {_f(lo)}–{_f(hi)}mm（最小焊盘 Ø{_f(sp['min_pad_mm'])}）")
        allow = sp["float_mm"] - pos_tol
        dist = math.hypot(dx, dy)
        metrics.update({"spec_lo_mm": lo, "spec_hi_mm": hi, "allowed_offset_mm": round(allow, 4),
                        "offset_mm": round(dist, 4), "source": sp.get("source")})
        margin = allow - dist
        metrics["margin_mm"] = round(margin, 4)
        if margin < 0:
            fail(f"孔位偏移 {_f(dist)}mm 超过可容许 {_f(allow)}mm（贴片螺母要求孔位很准）")
        elif margin < warn_margin:
            warn(f"孔位余量仅 {_f(margin)}mm")

    elif typ == "custom":
        lo = mate.get("hole_min_mm")
        hi = mate.get("hole_max_mm")
        allow0 = float(mate.get("center_float_mm", 0.0)) - pos_tol
        if lo is None or hi is None or D is None:
            item = {"id": mh.get("id"), "status": "FAIL",
                    "issues": ["custom 需要 hole_min_mm / hole_max_mm"]}
            return item, []
        if D < float(lo) - 1e-6:
            fail(f"孔径 {_f(D)}mm 小于自定义下限 {_f(lo)}mm")
        elif D > float(hi) + 1e-6:
            warn(f"孔径 {_f(D)}mm 大于自定义上限 {_f(hi)}mm")
        dist = math.hypot(dx, dy)
        allow = float(lo) * 0 + allow0  # 仅用 center_float_mm 定义
        margin = allow - dist
        metrics.update({"spec_lo_mm": float(lo), "spec_hi_mm": float(hi), "allowed_offset_mm": round(allow, 4),
                        "offset_mm": round(dist, 4), "margin_mm": round(margin, 4)})
        if margin < 0:
            fail(f"孔位偏移 {_f(dist)}mm 超过可容许 {_f(allow)}mm")
        elif margin < warn_margin:
            warn(f"孔位余量仅 {_f(margin)}mm")
    else:
        item = {"id": mh.get("id"), "status": "FAIL", "issues": [f"未知配合方式 {typ!r}"]}
        return item, []

    # 结构侧位置修正：偏移超限且几何可行时，建议把结构孔位改到 PCB 实际孔位
    if status == "FAIL" and "offset_mm" in metrics and metrics["offset_mm"] > 0:
        allow = metrics.get("allowed_offset_mm", metrics.get("allowed_long_mm"))
        if allow is not None and allow >= 0 and metrics["offset_mm"] > allow:
            corr.append({
                "side": "structure", "path": f"mounting_holes[{mh.get('id')}]",
                "set": {"x_mm": round(float(hole["cx_mm"]), 3), "y_mm": round(float(hole["cy_mm"]), 3)},
                "reason": f"结构孔位 ({_f(tx)}, {_f(ty)}) 与 PCB 孔 ({_f(hole['cx_mm'])}, {_f(hole['cy_mm'])}) 相差 {_f(metrics['offset_mm'])}mm，超过可容许 {_f(allow)}mm",
            })
    elif status in ("FAIL", "WARN") and kind == "slot" and metrics.get("margin_mm", 0) < 0:
        corr.append({
            "side": "structure", "path": f"mounting_holes[{mh.get('id')}]",
            "set": {"x_mm": round(float(hole["cx_mm"]), 3), "y_mm": round(float(hole["cy_mm"]), 3)},
            "reason": f"槽孔对位偏移超限（余量 {_f(metrics.get('margin_mm'))}mm），建议结构孔位对齐 PCB 孔中心",
        })

    item = {
        "id": mh.get("id"),
        "status": status,
        "target_mm": [tx, ty],
        "mate": mate,
        "matched_hole": {
            "kind": kind, "source": hole.get("source"), "plated": hole.get("plated"),
            "designator": hole.get("designator"), "pad_number": hole.get("pad_number"),
            "cx_mm": hole["cx_mm"], "cy_mm": hole["cy_mm"],
            "d_mm": hole.get("d_mm"), "w_mm": hole.get("w_mm"), "l_mm": hole.get("l_mm"),
            "angle_deg": hole.get("angle_deg"),
            "distance_mm": round(math.hypot(dx, dy), 4),
        },
        "metrics": metrics,
        "issues": issues,
        "notes": notes,
        "suggestions": suggestions,
    }
    return item, corr


def check_mounting_holes(board, structure):
    mhs = structure.get("mounting_holes") or []
    if not mhs:
        return {"status": "SKIPPED", "items": [], "corrections": [],
                "notes": ["结构参数未声明 mounting_holes，跳过安装孔对位检查"]}
    holes = [h for h in (board.get("holes") or []) if h.get("kind") in ("round", "slot", "rect", "round_rect")]
    warn_margin = float(structure.get("warn_margin_mm", 0.03))
    items, corrections = [], []
    for mh in mhs:
        tx, ty = float(mh["x_mm"]), float(mh["y_mm"])
        radius = float(mh.get("match_radius_mm", 5.0))
        cands = []
        for h in holes:
            if h.get("cx_mm") is None or h.get("cy_mm") is None:
                continue
            d = math.hypot(float(h["cx_mm"]) - tx, float(h["cy_mm"]) - ty)
            if d <= radius:
                cands.append((d, h))
        cands.sort(key=lambda x: x[0])
        if not cands:
            items.append({"id": mh.get("id"), "status": "FAIL", "target_mm": [tx, ty], "mate": mh.get("mate"),
                          "issues": [f"搜索半径 {_f(radius)}mm 内未找到 PCB 孔（请检查坐标基准/板卡数据）"]})
            continue
        nearest_d, hole = cands[0]
        item, corr = _eval_mount_hole(hole, mh, warn_margin)
        item["candidate_count"] = len(cands)
        items.append(item)
        corrections.extend(corr)
    return {"status": worst([i["status"] for i in items]), "items": items,
            "corrections": corrections, "notes": []}


# ============================================================ 2) 接口遮挡

def check_interfaces(board, structure):
    its = structure.get("interfaces") or []
    if not its:
        return {"status": "SKIPPED", "items": [], "corrections": [],
                "notes": ["结构参数未声明 interfaces，跳过接口遮挡检查"]}
    comps = {c.get("designator"): c for c in (board.get("components") or [])}
    items, corrections = [], []
    for it in its:
        des = it.get("designator")
        op = it.get("opening") or {}
        iid = it.get("id") or des
        issues, notes = [], []
        comp = comps.get(des)
        if not comp:
            items.append({"id": iid, "designator": des, "status": "FAIL",
                          "issues": [f"板卡数据中未找到位号 {des!r}"]})
            continue
        bb = comp.get("pads_bbox_mm")
        if not bb or len(bb) != 4:
            items.append({"id": iid, "designator": des, "status": "FAIL",
                          "issues": [f"{des} 缺少焊盘包围盒（pads_bbox_mm），无法做遮挡判定"]})
            continue
        minx, miny, maxx, maxy = [float(v) for v in bb]
        bcx, bcy = (minx + maxx) / 2.0, (miny + maxy) / 2.0
        try:
            ox, oy, ow, oh = float(op["cx_mm"]), float(op["cy_mm"]), float(op["w_mm"]), float(op["h_mm"])
        except Exception:
            items.append({"id": iid, "designator": des, "status": "FAIL",
                          "issues": [f"interfaces[{iid}].opening 需含 cx_mm/cy_mm/w_mm/h_mm"]})
            continue
        o_l, o_r, o_t, o_b = ox - ow / 2.0, ox + ow / 2.0, oy - oh / 2.0, oy + oh / 2.0
        m_minx = minx - o_l
        m_maxx = o_r - maxx
        m_miny = miny - o_t
        m_maxy = o_b - maxy
        margins = {"x_min": round(m_minx, 3), "x_max": round(m_maxx, 3),
                   "y_min": round(m_miny, 3), "y_max": round(m_maxy, 3)}
        min_margin = min(m_minx, m_maxx, m_miny, m_maxy)
        offset = math.hypot(bcx - ox, bcy - oy)
        align_tol = float(it.get("align_tol_mm", 0.5))
        warn_clear = float(it.get("clearance_warn_mm", 0.3))
        status = "PASS"

        if min_margin < 0:
            status = "FAIL"
            outside = {"x_min": max(0.0, -m_minx), "x_max": max(0.0, -m_maxx),
                       "y_min": max(0.0, -m_miny), "y_max": max(0.0, -m_maxy)}
            parts = [f"{k} 越界 {_f(v)}mm" for k, v in outside.items() if v > 1e-9]
            issues.append("接口被结构遮挡（连接器焊盘区超出开孔：" + "，".join(parts) + "）")
        elif offset > align_tol:
            status = "WARN"
            issues.append(f"开孔中心与连接器中心偏 {_f(offset)}mm（> 对齐容差 {_f(align_tol)}mm），虽未遮挡但偏心")
        elif min_margin < warn_clear:
            status = "WARN"
            issues.append(f"开孔最小余量仅 {_f(min_margin)}mm（< 提醒值 {_f(warn_clear)}mm）")

        # 修正：把开孔调整到覆盖连接器并留边
        if status != "PASS":
            clr = float(it.get("clearance_mm", 0.5))
            corrections.append({
                "side": "structure", "path": f"interfaces[{iid}].opening",
                "set": {"cx_mm": round(bcx, 3), "cy_mm": round(bcy, 3),
                        "w_mm": round((maxx - minx) + 2 * clr, 3),
                        "h_mm": round((maxy - miny) + 2 * clr, 3)},
                "reason": (f"按连接器焊盘包围盒 [{_f(minx)}, {_f(miny)}, {_f(maxx)}, {_f(maxy)}]"
                           f"居中并每边留 {_f(clr)}mm 边距重设开孔"),
            })

        items.append({
            "id": iid, "designator": des, "status": status,
            "connector_bbox_mm": [round(v, 3) for v in bb],
            "connector_center_mm": [round(bcx, 3), round(bcy, 3)],
            "opening": {"cx_mm": ox, "cy_mm": oy, "w_mm": ow, "h_mm": oh},
            "metrics": {"offset_mm": round(offset, 3), "align_tol_mm": align_tol,
                        "margins_mm": margins, "min_margin_mm": round(min_margin, 3),
                        "clearance_warn_mm": warn_clear},
            "issues": issues, "notes": notes,
        })

    return {"status": worst([i["status"] for i in items]), "items": items,
            "corrections": corrections, "notes": []}


# ============================================================ 3) 限高冲突

def check_heights(board, structure):
    cav = structure.get("cavity")
    if not cav or cav.get("height_mm") is None:
        return {"status": "SKIPPED", "items": [], "corrections": [],
                "notes": ["结构参数未声明 cavity.height_mm，跳过限高检查"]}
    global_h = float(cav["height_mm"])
    warn = float(cav.get("warn_margin_mm", 0.5))
    zones = cav.get("zones") or []
    items, corrections = [], []
    unresolved = []
    violate_by_scope = {}  # (scope_key) -> (path, set_field, [heights], [designators])

    for c in board.get("components") or []:
        h = c.get("height_mm")
        if h is None:
            unresolved.append(c.get("designator"))
            continue
        x, y = float(c.get("x_mm") or 0.0), float(c.get("y_mm") or 0.0)
        limit, zkey, zid, zidx = global_h, "global", None, None
        for i, z in enumerate(zones):
            r = z.get("rect_mm")
            if not r or len(r) != 4:
                continue
            x0, y0, x1, y1 = [float(v) for v in r]
            if min(x0, x1) <= x <= max(x0, x1) and min(y0, y1) <= y <= max(y0, y1):
                limit, zkey, zid, zidx = float(z["max_height_mm"]), f"zone:{z.get('id')}", z.get("id"), i
                break
        margin = limit - float(h)
        if margin < 0:
            status = "FAIL"
        elif margin < warn:
            status = "WARN"
        else:
            status = "PASS"
        items.append({
            "designator": c.get("designator"), "x_mm": c.get("x_mm"), "y_mm": c.get("y_mm"),
            "height_mm": h, "limit_mm": limit, "scope": zkey,
            "status": status, "margin_mm": round(margin, 3),
            "footprint": c.get("footprint"),
        })
        if status in ("FAIL", "WARN"):
            if zkey == "global":
                path, field = "cavity.height_mm", "height_mm"
            else:
                path, field = f"cavity.zones[{zidx}].max_height_mm", "max_height_mm"
            g = violate_by_scope.setdefault((zkey, path, field), {"limit": limit, "items": []})
            g["items"].append((status, c.get("designator"), float(h), round(margin, 3)))

    for (zkey, path, field), g in violate_by_scope.items():
        max_h = max(it[2] for it in g["items"])
        suggested = round(max_h + 0.1, 3)
        if suggested <= g["limit"]:
            # 只是 WARN 且差值不足 0.1，也给出至少 +0.1 的建议
            suggested = round(max_h + 0.1, 3)
        worst_name = ", ".join(it[1] for it in sorted(g["items"], key=lambda t: -t[2])[:4])
        corrections.append({
            "side": "structure", "path": path, "set": {field: suggested},
            "reason": f"{zkey} 内最高器件 {worst_name} 高度 {_f(max_h)}mm 超过限高 {_f(g['limit'])}mm，建议提高至 ≥{_f(suggested)}mm（含 0.1mm 余量）",
        })

    fails = [i for i in items if i["status"] == "FAIL"]
    warns = [i for i in items if i["status"] == "WARN"]
    return {
        "status": worst([i["status"] for i in items]) if items else "PASS",
        "cavity": {"height_mm": global_h, "warn_margin_mm": warn, "zones": zones},
        "items": items, "corrections": corrections,
        "unresolved": unresolved,
        "notes": ([f"{len(unresolved)} 个器件无高度数据，未参与判定：{', '.join(map(str, unresolved))}"]
                  if unresolved else []) + (
                  [f"FAIL {len(fails)} 个器件超高，WARN {len(warns)} 个余量不足"] if fails or warns else []),
    }


# ============================================================ 坐标系对齐 / 校准

def _tf_angle(tf):
    r = float(tf.get("rotate_deg", 0.0) or 0.0) % 360.0
    if r not in (0.0, 90.0, 180.0, 270.0):
        raise ValueError(f"transform.rotate_deg 只支持 0/90/180/270，收到 {tf.get('rotate_deg')!r}")
    return r


def _tf_forward(x, y, mirror_y, rot, translate):
    """结构坐标 → PCB 坐标：先 mirror_y（y 取反），再逆时针转 rot，再平移。"""
    if mirror_y:
        y = -y
    if rot == 90.0:
        x, y = -y, x
    elif rot == 180.0:
        x, y = -x, -y
    elif rot == 270.0:
        x, y = y, -x
    return x + translate[0], y + translate[1]


def _tf_inverse(X, Y, mirror_y, rot, translate):
    """PCB 坐标 → 结构坐标（_tf_forward 的逆）。"""
    x, y = X - translate[0], Y - translate[1]
    if rot == 90.0:
        x, y = y, -x
    elif rot == 180.0:
        x, y = -x, -y
    elif rot == 270.0:
        x, y = -y, x
    if mirror_y:
        y = -y
    return x, y


def resolve_structure(structure):
    """把结构参数按 `structure.transform` 变换到 PCB 坐标系。

    结构参数可带顶层 `transform`：
      {"mirror_y": false, "rotate_deg": 0, "translate_mm": [dx, dy],
       "calibration": {"hole_id": "H1", "pcb_x_mm": 4.65, "pcb_y_mm": -4.65}}
    - 公式：结构坐标 (x,y) → [mirror_y 取反 y] → 逆时针旋转 rotate_deg（仅 0/90/180/270）
      → 加 translate_mm → 得到 PCB 坐标。
    - `calibration`（可选）：用一对已知点（结构孔 hole_id 与它在 PCB 上的实际坐标）
      自动反推 translate_mm（覆盖显式 translate_mm）；rotation/mirror_y 需你自己给对。
    返回 (resolved_structure, meta)；无 transform 时原样返回、meta.applied=False。
    """
    tf = structure.get("transform")
    if not tf:
        return structure, {"applied": False}
    mirror_y = bool(tf.get("mirror_y", False))
    rot = _tf_angle(tf)
    tr = tf.get("translate_mm") or [0.0, 0.0]
    translate = [float(tr[0]), float(tr[1])]
    cal_note = None

    calib = tf.get("calibration")
    if calib:
        hid = calib.get("hole_id")
        target = next((m for m in structure.get("mounting_holes") or [] if m.get("id") == hid), None)
        if target is None:
            raise ValueError(f"transform.calibration.hole_id={hid!r} 在 mounting_holes 中不存在")
        bx, by = _tf_forward(float(target["x_mm"]), float(target["y_mm"]), mirror_y, rot, (0.0, 0.0))
        translate = [float(calib["pcb_x_mm"]) - bx, float(calib["pcb_y_mm"]) - by]
        cal_note = f"由校准孔 {hid} 反推平移 ({translate[0]:.3f}, {translate[1]:.3f})"

    rs = copy.deepcopy(structure)
    rs.pop("transform", None)

    def T(x, y):
        return _tf_forward(x, y, mirror_y, rot, translate)

    for mh in rs.get("mounting_holes") or []:
        x, y = T(float(mh["x_mm"]), float(mh["y_mm"]))
        mh["x_mm"], mh["y_mm"] = round(x, 4), round(y, 4)

    for it in rs.get("interfaces") or []:
        op = it.get("opening")
        if op and all(k in op for k in ("cx_mm", "cy_mm", "w_mm", "h_mm")):
            cx, cy, w, h = float(op["cx_mm"]), float(op["cy_mm"]), float(op["w_mm"]), float(op["h_mm"])
            pts = [T(cx - w / 2, cy - h / 2), T(cx + w / 2, cy - h / 2),
                   T(cx + w / 2, cy + h / 2), T(cx - w / 2, cy + h / 2)]
            xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
            op["cx_mm"] = round((min(xs) + max(xs)) / 2, 4)
            op["cy_mm"] = round((min(ys) + max(ys)) / 2, 4)
            op["w_mm"] = round(max(xs) - min(xs), 4)
            op["h_mm"] = round(max(ys) - min(ys), 4)

    for z in (rs.get("cavity") or {}).get("zones") or []:
        r = z.get("rect_mm")
        if r and len(r) == 4:
            x0, y0, x1, y1 = [float(v) for v in r]
            pts = [T(x0, y0), T(x1, y0), T(x1, y1), T(x0, y1)]
            xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
            z["rect_mm"] = [round(min(xs), 4), round(min(ys), 4), round(max(xs), 4), round(max(ys), 4)]

    # ---- 朝向歧义守卫 ----
    # 若安装孔分布本身具有镜像/旋转对称（如四角正方形），单孔 calibration 只能解平移、
    # 分辨不出板子朝向（mirror_y / rotate_deg）。此时给出提醒，避免"对齐了却朝向反了"的误判。
    warns = []
    if calib:
        pts = [(float(m["x_mm"]), float(m["y_mm"])) for m in structure.get("mounting_holes") or []]
        if len(pts) >= 2:
            n = len(pts)
            cx = sum(q[0] for q in pts) / n
            cy = sum(q[1] for q in pts) / n
            rel = {(round(q[0] - cx, 3), round(q[1] - cy, 3)) for q in pts}
            def _sym(f):
                return {(round(fx, 3), round(fy, 3)) for fx, fy in (f(dx, dy) for dx, dy in rel)} == rel
            syms = [nm for nm, okk in (
                ("Y 翻转镜像", _sym(lambda dx, dy: (dx, -dy))),
                ("X 翻转镜像", _sym(lambda dx, dy: (-dx, dy))),
                ("90° 旋转", _sym(lambda dx, dy: (-dy, dx))),
                ("180° 旋转", _sym(lambda dx, dy: (-dx, -dy))),
            ) if okk]
            if syms:
                warns.append(
                    "安装孔分布对 " + "/".join(syms) + " 对称：单孔 calibration 只解平移、定不了朝向，"
                    f"本次按 mirror_y={mirror_y}、rotate={rot:g}° 计算；"
                    "请用连接器/丝印等非对称特征核对朝向（朝向错会把对的判成错的）")

    meta = {
        "applied": True, "mirror_y": mirror_y, "rotate_deg": rot,
        "translate_mm": [round(translate[0], 4), round(translate[1], 4)],
        "calibration": cal_note,
        "warnings": warns,
    }
    return rs, meta


def _inverse_corrections(corrections, meta):
    """把结构侧修正（PCB 坐标系）换回用户的结构参数坐标系，便于回填。"""
    if not meta.get("applied"):
        return corrections
    mirror_y, rot, tr = meta["mirror_y"], meta["rotate_deg"], meta["translate_mm"]
    out = []
    for c in corrections:
        c2 = copy.deepcopy(c)
        st = c2.get("set") or {}
        if c2.get("side") == "structure":
            path = c2.get("path", "")
            if path.startswith("mounting_holes[") and "x_mm" in st and "y_mm" in st:
                x, y = _tf_inverse(float(st["x_mm"]), float(st["y_mm"]), mirror_y, rot, tr)
                st["x_mm"], st["y_mm"] = round(x, 3), round(y, 3)
            elif path.startswith("interfaces[") and path.endswith("].opening") and "cx_mm" in st:
                x, y = _tf_inverse(float(st["cx_mm"]), float(st["cy_mm"]), mirror_y, rot, tr)
                st["cx_mm"], st["cy_mm"] = round(x, 3), round(y, 3)
                if rot in (90.0, 270.0) and "w_mm" in st and "h_mm" in st:
                    st["w_mm"], st["h_mm"] = st["h_mm"], st["w_mm"]
        out.append(c2)
    return out


# ============================================================ 汇总 + 回填

def run_checks(board, structure):
    resolved, tf_meta = resolve_structure(structure)
    mh = check_mounting_holes(board, resolved)
    itf = check_interfaces(board, resolved)
    ht = check_heights(board, resolved)
    corrections = (mh.get("corrections") or []) + (itf.get("corrections") or []) + (ht.get("corrections") or [])
    if tf_meta.get("applied"):
        corrections = _inverse_corrections(corrections, tf_meta)
    status = worst([mh["status"], itf["status"], ht["status"]])

    def counts(items):
        return {s: sum(1 for i in items if i.get("status") == s) for s in ("PASS", "WARN", "FAIL")}

    summary = {
        "status": status,
        "mounting_holes": {"status": mh["status"], **counts(mh.get("items") or []),
                           "total": len(mh.get("items") or [])},
        "interfaces": {"status": itf["status"], **counts(itf.get("items") or []),
                       "total": len(itf.get("items") or [])},
        "height": {"status": ht["status"], **counts(ht.get("items") or []),
                   "total": len(ht.get("items") or [])},
        "corrections": len(corrections),
    }
    return {
        "meta": {
            "project": board.get("project", {}).get("name") if isinstance(board.get("project"), dict) else board.get("project"),
            "structure_name": structure.get("name"),
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "units": "mm",
            "transform": tf_meta,
        },
        "summary": summary,
        "mounting_holes": mh,
        "interfaces": itf,
        "height": ht,
        "corrections": corrections,
    }


def apply_corrections(structure, corrections):
    fixed = copy.deepcopy(structure)
    applied = 0
    for c in corrections or []:
        if c.get("side") != "structure":
            continue
        path, st = c.get("path", ""), c.get("set") or {}
        try:
            if path.startswith("mounting_holes[") and path.endswith("]"):
                hid = path[len("mounting_holes["):-1]
                for mh in fixed.get("mounting_holes") or []:
                    if mh.get("id") == hid:
                        mh.update(st); applied += 1; break
            elif path.startswith("interfaces[") and path.endswith("].opening"):
                iid = path[len("interfaces["):-len("].opening")]
                for it in fixed.get("interfaces") or []:
                    if (it.get("id") or it.get("designator")) == iid:
                        it.setdefault("opening", {}).update(st); applied += 1; break
            elif path == "cavity.height_mm":
                fixed.setdefault("cavity", {}).update(st); applied += 1
            elif path.startswith("cavity.zones[") and path.endswith("].max_height_mm"):
                zid = path[len("cavity.zones["):-len("].max_height_mm")]
                zones = fixed.setdefault("cavity", {}).get("zones") or []
                if zid.isdigit() and int(zid) < len(zones):
                    zones[int(zid)].update(st); applied += 1
        except Exception:
            continue
    return fixed, applied


# ============================================================ 报告

def _status_cn(s):
    return STATUS_TEXT.get(s, s)


def render_report(result):
    L = []
    s = result["summary"]
    L.append("# 板卡 ↔ 结构协同检查报告\n")
    L.append(f"- 板卡：**{result['meta'].get('project')}**")
    L.append(f"- 结构参数：**{result['meta'].get('structure_name')}**")
    L.append(f"- 生成时间：{result['meta'].get('generated_at')}（单位 mm）")
    tf = result["meta"].get("transform") or {}
    if tf.get("applied"):
        note = f"mirror_y={tf.get('mirror_y')}，rotate={_f(tf.get('rotate_deg'))}°，translate=({_f(tf['translate_mm'][0])}, {_f(tf['translate_mm'][1])})"
        if tf.get("calibration"):
            note += f"；{tf['calibration']}"
        L.append(f"- 结构坐标对齐：{note}（已换算到 PCB 坐标系后检查；修正值仍用你的结构坐标）")
        for wmsg in tf.get("warnings") or []:
            L.append(f"- ⚠ 坐标系提醒：{wmsg}")
    L.append("")
    L.append(f"**总评：{ _status_cn(s['status']) }**（PASS={_status_cn('PASS')} / WARN={_status_cn('WARN')} / FAIL={_status_cn('FAIL')}）\n")
    L.append("## 1. 总览\n")
    L.append("| 检查项 | 状态 | 项数 | 通过 | 注意 | 不通过 |")
    L.append("|---|---|---|---|---|---|")

    def row(name, key):
        d = s[key]
        return f"| {name} | {_status_cn(d['status'])} | {d.get('total', 0)} | {d.get('PASS', 0)} | {d.get('WARN', 0)} | {d.get('FAIL', 0)} |"

    L.append(row("① 安装孔对位", "mounting_holes"))
    L.append(row("② 接口遮挡", "interfaces"))
    L.append(row("③ 限高冲突", "height"))
    L.append("")

    # ---- 1) 安装孔 ----
    mh = result["mounting_holes"]
    L.append("## 2. 安装孔对位\n")
    if mh["status"] == "SKIPPED":
        L.append("（跳过：结构参数未声明 mounting_holes）\n")
    else:
        L.append("| 孔 ID | 状态 | PCB 实测孔 | 结构目标 (mm) | 偏移 (mm) | 规格 / 加工 / 容许偏移 | 说明 |")
        L.append("|---|---|---|---|---|---|---|")
        for it in mh["items"]:
            h = it.get("matched_hole") or {}
            mt = it.get("metrics") or {}
            if h:
                hl = f"{_hole_label(h)}（{'金属化' if h.get('plated') else '非金属化'}，{h.get('designator') or 'Fill'}）@{_f(h.get('cx_mm'))},{_f(h.get('cy_mm'))}"
                pos = ""
            else:
                hl, pos = "—", "—"
            tgt = it.get("target_mm")
            tgt_s = f"({_f(tgt[0])}, {_f(tgt[1])})" if tgt else "—"
            off = mt.get("offset_mm")
            if off is None and "slot_offset_long_mm" in mt:
                off_s = f"长 {_f(mt.get('slot_offset_long_mm'))}/短 {_f(mt.get('slot_offset_short_mm'))}"
            else:
                off_s = _f(off)
            spec_s = "—"
            if mt:
                fit = mt.get("fit", "")
                if mt.get("spec_lo_mm") is not None:
                    spec_s = f"Ø{_f(mt['spec_lo_mm'])}–{_f(mt['spec_hi_mm'])}"
                    if fit:
                        spec_s += f"（{fit}）"
                if mt.get("fab_desc"):
                    spec_s += f"；{mt['fab_desc']}"
                if mt.get("allowed_offset_mm") is not None:
                    spec_s += f"；容许偏移 ≤{_f(mt['allowed_offset_mm'])}"
            msg = "；".join(it.get("issues") or it.get("notes") or [])
            L.append(f"| {it.get('id')} | {_status_cn(it['status'])} | {hl} {pos} | {tgt_s} | {off_s} | {spec_s} | {msg} |")
        L.append("")

    # ---- 2) 接口 ----
    itf = result["interfaces"]
    L.append("## 3. 接口遮挡\n")
    if itf["status"] == "SKIPPED":
        L.append("（跳过：结构参数未声明 interfaces）\n")
    else:
        L.append("| 接口 ID | 位号 | 状态 | 连接器焊盘框 (mm) | 结构开孔 (cx, cy, w×h) | 中心偏移 | 最小余量 | 说明 |")
        L.append("|---|---|---|---|---|---|---|---|")
        for it in itf["items"]:
            if "connector_bbox_mm" not in it:
                L.append(f"| {it.get('id')} | {it.get('designator')} | {_status_cn(it['status'])} | — | — | — | — | {'；'.join(it.get('issues') or [])} |")
                continue
            bb = it["connector_bbox_mm"]
            op = it["opening"]
            mt = it["metrics"]
            L.append(f"| {it['id']} | {it['designator']} | {_status_cn(it['status'])} | "
                     f"[{_f(bb[0])}, {_f(bb[1])}, {_f(bb[2])}, {_f(bb[3])}] | "
                     f"({_f(op['cx_mm'])}, {_f(op['cy_mm'])}) {_f(op['w_mm'])}×{_f(op['h_mm'])} | "
                     f"{_f(mt['offset_mm'])} | {_f(mt['min_margin_mm'])} | "
                     f"{'；'.join(it.get('issues') or ['开孔覆盖连接器，余量充足'])} |")
        L.append("")

    # ---- 3) 限高 ----
    ht = result["height"]
    L.append("## 4. 限高冲突\n")
    if ht["status"] == "SKIPPED":
        L.append("（跳过：结构参数未声明 cavity.height_mm）\n")
    else:
        cav = ht["cavity"]
        L.append(f"- 内腔净高（板面起算）：**{_f(cav['height_mm'])} mm**；提醒余量 {_f(cav.get('warn_margin_mm', 0.5))} mm"
                 + (f"；分区限高 {len(cav.get('zones') or [])} 个" if cav.get("zones") else "") + "\n")
        bad = [i for i in ht["items"] if i["status"] != "PASS"]
        if bad:
            L.append("| 位号 | 高度 (mm) | 适用限高 (mm) | 范围 | 余量 (mm) | 状态 | 封装 |")
            L.append("|---|---|---|---|---|---|---|")
            for i in sorted(bad, key=lambda x: x["margin_mm"]):
                L.append(f"| {i['designator']} | {_f(i['height_mm'])} | {_f(i['limit_mm'])} | {i['scope']} | "
                         f"{_f(i['margin_mm'])} | {_status_cn(i['status'])} | {i.get('footprint') or ''} |")
            L.append("")
        n_pass = sum(1 for i in ht["items"] if i["status"] == "PASS")
        L.append(f"其余 **{n_pass}** 个器件限高通过。最高器件："
                 f"{max(ht['items'], key=lambda x: x['height_mm'])['designator']} ({_f(max(i['height_mm'] for i in ht['items']))} mm)。\n")

    # ---- 4) 修正 ----
    L.append("## 5. 修正参数（可回填结构件）\n")
    if not result["corrections"]:
        L.append("无需修正。\n")
    else:
        L.append("| # | 归属 | 路径 | 建议值 | 原因 |")
        L.append("|---|---|---|---|---|")
        for i, c in enumerate(result["corrections"], 1):
            sets = ", ".join(f"{k}={v}" for k, v in (c.get("set") or {}).items())
            L.append(f"| {i} | {'结构' if c['side']=='structure' else 'PCB'} | `{c.get('path')}` | {sets} | {c.get('reason')} |")
        L.append("")
        L.append("> 结构侧修正已生成 `structure_fixed.json`；`corrections.json` 为逐条清单。PCB 侧建议需在 EDA 里改板后重新提取。\n")

    L.append("## 6. 判定口径（摘要）\n")
    L.append("- 安装孔：设计孔径/槽宽需落在 ISO 273 档位区间（close=H12、normal=H13、loose=H14，孔公差上偏）；"
             "再按加工工艺最坏下偏（嘉立创：无铜锣孔 ±0.20、精锣 ±0.10、有铜钻孔 -0.08）算侧隙："
             "可容许中心偏移 =（最坏孔径/槽宽 − 螺钉大径）/2 − 结构位置公差；槽孔长轴另按槽长放宽。")
    L.append("- 接口：结构开孔须完整覆盖连接器焊盘包围盒（余量 < 0 即遮挡）；中心偏差超 align_tol 或余量过小给 WARN。")
    L.append("- 限高：器件高度（官方高度规则 DRC）> 内腔净高（或分区限高）即 FAIL；余量 < warn_margin 给 WARN。")
    L.append("- 局限：连接器占位取焊盘包围盒（非外壳轮廓）；仅轴对齐开孔；高度依赖 EDA 高度规则/属性。\n")
    return "\n".join(L) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description="板卡↔结构协同检查")
    ap.add_argument("--board", required=True, help="几何 JSON（easyeda_geom.py 输出）")
    ap.add_argument("--structure", required=True, help="结构参数 JSON")
    ap.add_argument("--out-dir", help="输出目录（report.md/result.json/corrections.json/structure_fixed.json）")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args(argv)
    board = json.loads(Path(a.board).read_text(encoding="utf-8"))
    structure = json.loads(Path(a.structure).read_text(encoding="utf-8"))
    result = run_checks(board, structure)
    fixed, n_applied = apply_corrections(structure, result["corrections"])
    result["corrections_applied_to_structure"] = n_applied
    if a.out_dir:
        out = Path(a.out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        (out / "corrections.json").write_text(
            json.dumps(result["corrections"], ensure_ascii=False, indent=1), encoding="utf-8")
        (out / "structure_fixed.json").write_text(
            json.dumps(fixed, ensure_ascii=False, indent=1), encoding="utf-8")
        (out / "report.md").write_text(render_report(result), encoding="utf-8")
    if not a.quiet:
        s = result["summary"]
        print(f"[{s['status']}] {result['meta'].get('project')} / {result['meta'].get('structure_name')}")
        for key, label in (("mounting_holes", "安装孔对位"), ("interfaces", "接口遮挡"), ("height", "限高冲突")):
            d = s[key]
            print(f"  {label}: {d['status']}  PASS={d['PASS']} WARN={d['WARN']} FAIL={d['FAIL']} (共 {d['total']})")
        print(f"  修正建议: {s['corrections']} 条（结构侧已应用 {n_applied} 条）")
    return 0 if result["summary"]["status"] != "FAIL" else 2


if __name__ == "__main__":
    sys.exit(main())
