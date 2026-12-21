#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""checks.py / specs.py 的离线单元测试（不需要 EDA，不需要 data 文件）。

覆盖：
  - ISO 273 / ISO 286 区间与嘉立创工艺公差
  - 安装孔：圆孔/槽孔、close/normal、工艺最坏情况、WARN 余量、SMT 螺母、custom、修正参数
  - 接口遮挡：覆盖/遮挡/修正开孔
  - 限高：全局 + 分区、PASS/WARN/FAIL、修正
  - apply_corrections 回填
跑法：
    python tests/test_checks_unit.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import checks  # noqa: E402
from specs import iso273_range  # noqa: E402

passed = 0
failed = []


def ok(cond, name, detail=""):
    global passed
    if cond:
        passed += 1
        print(f"  ok  {name}")
    else:
        failed.append((name, detail))
        print(f" FAIL {name}  [{detail}]")


def hole_round(cx, cy, d, plated=False, source="fill_circle", **kw):
    h = {"kind": "round", "source": source, "plated": plated, "cx_mm": cx, "cy_mm": cy,
         "d_mm": d, "designator": None, "pad_number": None}
    h.update(kw)
    return h


def hole_slot(cx, cy, w, l, angle=0.0, plated=False, **kw):
    h = {"kind": "slot", "source": "pad_hole", "plated": plated, "cx_mm": cx, "cy_mm": cy,
         "w_mm": w, "l_mm": l, "angle_deg": angle, "designator": "X1", "pad_number": "1"}
    h.update(kw)
    return h


def run_mh(holes, mhs, warn_margin=0.03):
    board = {"holes": holes, "components": []}
    return checks.check_mounting_holes(board, {"mounting_holes": mhs, "warn_margin_mm": warn_margin})


print("== specs: ISO 273 / ISO 286 ==")
ok(iso273_range("M3", "close") == (3.2, 3.32), "M3 close = 3.20–3.32", iso273_range("M3", "close"))
ok(iso273_range("M3", "normal") == (3.4, 3.58), "M3 normal = 3.40–3.58", iso273_range("M3", "normal"))
ok(iso273_range("M3", "loose") == (3.6, 3.9), "M3 loose = 3.60–3.90", iso273_range("M3", "loose"))
ok(iso273_range("M2", "close") == (2.2, 2.3), "M2 close = 2.20–2.30", iso273_range("M2", "close"))

print("== 安装孔：圆孔 ==")
mh_base = {"id": "H1", "x_mm": 4.65, "y_mm": -4.65,
           "mate": {"type": "screw_clearance", "screw": "M3", "fit": "normal"},
           "fab": "npth_rout", "pos_tol_mm": 0.0, "match_radius_mm": 5.0}
r = run_mh([hole_round(4.65, -4.65, 3.4)], [mh_base])
it = r["items"][0]
ok(it["status"] == "PASS", "M3 normal + 3.4 孔 + 普锣 + 0 偏差 -> PASS（允许 0.10）", it)
ok(abs(it["metrics"]["allowed_offset_mm"] - 0.1) < 1e-9, "允许偏移 = (3.4-0.2-3.0)/2 = 0.10", it["metrics"])

r = run_mh([hole_round(4.74, -4.65, 3.4)], [mh_base])  # 偏 0.09
ok(r["items"][0]["status"] == "WARN", "偏 0.09（余量 0.01 < 0.03）-> WARN", r["items"][0])

r = run_mh([hole_round(4.77, -4.65, 3.4)], [mh_base])  # 偏 0.12
it = r["items"][0]
ok(it["status"] == "FAIL" and "0.12" in " ".join(it["issues"]), "偏 0.12 > 0.10 -> FAIL", it)
ok(any(c["side"] == "structure" and c["path"] == "mounting_holes[H1]" and
       abs(c["set"]["x_mm"] - 4.77) < 1e-6 for c in r["corrections"]),
   "偏移 FAIL 产生结构侧修正 x=4.77", r["corrections"])

# 设计孔径小于 normal 下限
r = run_mh([hole_round(4.65, -4.65, 3.2)], [mh_base])
it = r["items"][0]
ok(it["status"] == "FAIL" and "小于" in " ".join(it["issues"]), "M3 normal 用 3.2 孔 -> FAIL", it)
ok(any(c["side"] == "pcb" and c["set"]["hole_design_mm"] == 3.4 for c in r["corrections"]),
   "孔径过小给出 PCB 侧建议 3.4", r["corrections"])

# 3.2 配 close 正常；但普锣最坏 3.0 -> 零侧隙，加 pos_tol 后 FAIL
mh_close = dict(mh_base, mate={"type": "screw_clearance", "screw": "M3", "fit": "close"}, pos_tol_mm=0.0)
r = run_mh([hole_round(4.65, -4.65, 3.2)], [mh_close])
ok(r["items"][0]["status"] == "WARN", "3.2 close + 普锣 ±0.2 最坏 3.0 -> WARN(余量 0)", r["items"][0])
mh_close_pt = dict(mh_close, pos_tol_mm=0.03)
r = run_mh([hole_round(4.65, -4.65, 3.2)], [mh_close_pt])
ok(r["items"][0]["status"] == "FAIL", "3.2 close + 普锣 + pos_tol 0.03 -> FAIL(零偏差也装不进)", r["items"][0])
mh_close_prec = dict(mh_close, fab="npth_precision_rout")
r = run_mh([hole_round(4.65, -4.65, 3.2)], [mh_close_prec])
ok(r["items"][0]["status"] == "PASS" and abs(r["items"][0]["metrics"]["allowed_offset_mm"] - 0.05) < 1e-9,
   "3.2 close + 精锣 ±0.1 -> PASS（允许 0.05）", r["items"][0])

# 无孔
r = run_mh([hole_round(40, -40, 3.2)], [mh_base])
ok(r["items"][0]["status"] == "FAIL" and "未找到" in " ".join(r["items"][0]["issues"]), "搜索半径内无孔 -> FAIL", r["items"][0])

print("== 安装孔：槽孔 ==")
mh_slot = {"id": "H1", "x_mm": 10.0, "y_mm": -10.0,
           "mate": {"type": "screw_clearance", "screw": "M3", "fit": "normal"},
           "fab": "npth_precision_rout", "pos_tol_mm": 0.02, "match_radius_mm": 5.0}
# 槽 3.4x6.0 横向；孔心相对目标沿长轴偏 1.0、短轴 0.05
h = hole_slot(11.0, -10.05, 3.4, 6.0, angle=0.0)
r = run_mh([h], [mh_slot])
it = r["items"][0]
# allow_long=(5.9-3)/2-0.02=1.43; allow_short=(3.3-3)/2-0.02=0.13 -> margin=min(0.43,0.08)=0.08
ok(it["status"] == "PASS" and abs(it["metrics"]["margin_mm"] - 0.08) < 1e-9,
   "槽孔长轴可吸收 1.0mm 偏位 -> PASS（余量 0.08）", it["metrics"])
h = hole_slot(12.0, -10.05, 3.4, 6.0, angle=0.0)  # 长轴偏 2.0 > 1.43
r = run_mh([h], [mh_slot])
ok(r["items"][0]["status"] == "FAIL", "槽孔长轴偏 2.0 > 1.43 -> FAIL", r["items"][0])
h = hole_slot(10.0, -10.2, 3.4, 6.0, angle=0.0)  # 短轴偏 0.2 > 0.13
r = run_mh([h], [mh_slot])
ok(r["items"][0]["status"] == "FAIL", "槽孔短轴偏 0.2 > 0.13 -> FAIL", r["items"][0])
h = hole_slot(11.0, -10.0, 3.4, 6.0, angle=90.0)  # 竖槽；x 偏 1.0 变成短轴
r = run_mh([h], [mh_slot])
ok(r["items"][0]["status"] == "FAIL", "竖槽（90°）x 偏 1.0 落在短轴 -> FAIL", r["items"][0])

print("== 安装孔：SMT 螺母 / custom / heatset ==")
mh_smt = {"id": "H1", "x_mm": 5.0, "y_mm": -5.0,
          "mate": {"type": "smt_nut", "part": "SMTSO-M3"}, "pos_tol_mm": 0.0}
r = run_mh([hole_round(5.0, -5.0, 4.22, plated=True, source="pad_hole")], [mh_smt])
ok(r["items"][0]["status"] == "PASS", "SMTSO-M3 用 4.22 孔 -> PASS", r["items"][0])
r = run_mh([hole_round(5.0, -5.0, 3.2, plated=False)], [mh_smt])
ok(r["items"][0]["status"] == "FAIL", "SMTSO-M3 用 3.2 孔 -> FAIL", r["items"][0])
r = run_mh([hole_round(5.03, -5.0, 4.22, plated=True)], [mh_smt])
ok(r["items"][0]["status"] == "WARN", "SMTSO-M3 偏 0.03（余量 0.01）-> WARN", r["items"][0])

mh_custom = {"id": "H1", "x_mm": 0.0, "y_mm": 0.0,
             "mate": {"type": "custom", "hole_min_mm": 2.0, "hole_max_mm": 2.3, "center_float_mm": 0.2}}
r = run_mh([hole_round(0.1, 0.0, 2.2)], [mh_custom])
ok(r["items"][0]["status"] == "PASS", "custom 2.0–2.3 + 偏 0.1（浮 0.2）-> PASS", r["items"][0])

mh_hs = {"id": "H1", "x_mm": 1.0, "y_mm": -1.0,
         "mate": {"type": "heatset_insert", "screw": "M3"}, "fab": "npth_precision_rout", "pos_tol_mm": 0.0}
r = run_mh([hole_round(1.0, -1.0, 3.4)], [mh_hs])
it = r["items"][0]
ok(it["status"] == "PASS" and any("热熔螺母" in n for n in it["notes"]), "heatset_insert M3 -> PASS + 结构侧提示", it)

print("== 接口遮挡 ==")
comp = {"designator": "USB1", "x_mm": 2.0, "y_mm": -3.0, "pads_bbox_mm": [0.0, -6.0, 4.0, 0.0]}
board = {"components": [comp], "holes": []}
st = {"interfaces": [{"id": "IF1", "designator": "USB1",
                      "opening": {"cx_mm": 2.0, "cy_mm": -3.0, "w_mm": 8.0, "h_mm": 10.0},
                      "align_tol_mm": 0.5, "clearance_warn_mm": 0.3}]}
r = checks.check_interfaces(board, st)
ok(r["items"][0]["status"] == "PASS", "开孔 8×10 覆盖焊盘框 4×6 -> PASS", r["items"][0])

st2 = {"interfaces": [{"id": "IF1", "designator": "USB1",
                       "opening": {"cx_mm": 10.0, "cy_mm": -3.0, "w_mm": 8.0, "h_mm": 10.0},
                       "clearance_mm": 0.5}]}
r = checks.check_interfaces(board, st2)
it = r["items"][0]
ok(it["status"] == "FAIL" and "遮挡" in " ".join(it["issues"]), "开孔偏 8mm -> 遮挡 FAIL", it)
c = r["corrections"][0] if r["corrections"] else {}
ok(c.get("path") == "interfaces[IF1].opening" and c.get("set", {}).get("cx_mm") == 2.0
   and c.get("set", {}).get("w_mm") == 5.0 and c.get("set", {}).get("h_mm") == 7.0,
   "修正开孔居中且每边留 0.5 -> cx=2, w=5, h=7", c)

print("== 限高冲突 ==")
comps = [
    {"designator": "A", "x_mm": 5, "y_mm": -5, "height_mm": 3.0, "footprint": "PA"},
    {"designator": "B", "x_mm": 20, "y_mm": -5, "height_mm": 4.5, "footprint": "PB"},
    {"designator": "C", "x_mm": 20, "y_mm": -8, "height_mm": 4.8, "footprint": "PC"},
    {"designator": "D", "x_mm": 5, "y_mm": -8, "height_mm": None, "footprint": "PD"},
]
board = {"components": comps}
st = {"cavity": {"height_mm": 5.0, "warn_margin_mm": 0.5,
                 "zones": [{"id": "Z1", "rect_mm": [0, -10, 10, 0], "max_height_mm": 2.0}]}}
r = checks.check_heights(board, st)
by = {i["designator"]: i for i in r["items"]}
ok(by["A"]["status"] == "FAIL" and by["A"]["scope"] == "zone:Z1", "A 在 Z1 限高 2.0（3.0 超高）-> FAIL", by["A"])
ok(by["B"]["status"] == "PASS", "B 4.5 < 5.0 余量 0.5 -> PASS", by["B"])
ok(by["C"]["status"] == "WARN", "C 4.8 余量 0.2 < 0.5 -> WARN", by["C"])
ok(r["unresolved"] == ["D"], "D 无高度 -> unresolved", r["unresolved"])
paths = {c["path"]: c["set"] for c in r["corrections"]}
ok(paths.get("cavity.zones[0].max_height_mm") == {"max_height_mm": 3.1}, "Z1 修正 max_height → 3.1", paths)
ok(paths.get("cavity.height_mm") == {"height_mm": 4.9}, "全局修正 height → 4.9（4.8+0.1）", paths)

print("== apply_corrections ==")
st = {"mounting_holes": [{"id": "H2", "x_mm": 6.65, "y_mm": -95.35}],
      "interfaces": [{"id": "IF1", "opening": {"cx_mm": 30, "cy_mm": -111, "w_mm": 13, "h_mm": 12}}],
      "cavity": {"height_mm": 10.0, "zones": [{"id": "Z1", "max_height_mm": 2.0}]}}
corr = [
    {"side": "structure", "path": "mounting_holes[H2]", "set": {"x_mm": 4.65}},
    {"side": "structure", "path": "interfaces[IF1].opening", "set": {"cx_mm": 8.304, "w_mm": 13.15}},
    {"side": "structure", "path": "cavity.height_mm", "set": {"height_mm": 12.11}},
    {"side": "structure", "path": "cavity.zones[0].max_height_mm", "set": {"max_height_mm": 3.1}},
    {"side": "pcb", "path": "x", "set": {"hole_design_mm": 3.4}},
]
fixed, n = checks.apply_corrections(st, corr)
ok(n == 4, "应用 4 条结构侧修正（pcb 侧忽略）", n)
ok(fixed["mounting_holes"][0]["x_mm"] == 4.65 and fixed["mounting_holes"][0]["y_mm"] == -95.35, "H2 只改 x，保留 y")
ok(fixed["interfaces"][0]["opening"]["cx_mm"] == 8.304 and fixed["interfaces"][0]["opening"]["h_mm"] == 12, "开孔字段合并")
ok(fixed["cavity"]["height_mm"] == 12.11 and fixed["cavity"]["zones"][0]["max_height_mm"] == 3.1, "腔高与分区更新")
ok(st["cavity"]["height_mm"] == 10.0, "原结构参数未被修改（深拷贝）")

print("== 坐标系变换 / 校准 ==")
st0 = {"mounting_holes": [{"id": "H1", "x_mm": 1.0, "y_mm": -2.0}],
       "interfaces": [{"id": "IF1", "opening": {"cx_mm": 3.0, "cy_mm": -4.0, "w_mm": 5.0, "h_mm": 6.0}}],
       "cavity": {"zones": [{"id": "Z1", "rect_mm": [0, -10, 10, 0]}]}}
rs, meta = checks.resolve_structure(st0)
ok(meta["applied"] is False and rs is st0, "无 transform: applied=False、原样返回", meta)

st2 = {"transform": {"rotate_deg": 90, "translate_mm": [100, 200]}, **st0}
rs, meta = checks.resolve_structure(st2)
h = rs["mounting_holes"][0]
ok((h["x_mm"], h["y_mm"]) == (102.0, 201.0), "旋转90+平移：(1,-2)->(102,201)", h)
op = rs["interfaces"][0]["opening"]
ok((op["cx_mm"], op["cy_mm"], op["w_mm"], op["h_mm"]) == (104.0, 203.0, 6.0, 5.0),
   "开孔旋转90后 w/h 互换", op)
z = rs["cavity"]["zones"][0]["rect_mm"]
ok(z == [100.0, 200.0, 110.0, 210.0], "分区矩形旋转后 bbox [100,200,110,210]", z)

st3 = {"transform": {"mirror_y": True, "translate_mm": [0, -10]},
       "mounting_holes": [{"id": "H1", "x_mm": 2.0, "y_mm": 3.0}]}
rs, meta = checks.resolve_structure(st3)
ok((rs["mounting_holes"][0]["x_mm"], rs["mounting_holes"][0]["y_mm"]) == (2.0, -13.0),
   "mirror_y + 平移：(2,3)->(2,-13)", rs["mounting_holes"][0])

st4 = {"transform": {"calibration": {"hole_id": "H1", "pcb_x_mm": 4.65, "pcb_y_mm": -4.65}},
       "mounting_holes": [{"id": "H1", "x_mm": 10.0, "y_mm": 20.0}]}
rs, meta = checks.resolve_structure(st4)
ok(rs["mounting_holes"][0]["x_mm"] == 4.65 and rs["mounting_holes"][0]["y_mm"] == -4.65,
   "校准孔把 H1 对齐到 PCB 点", rs["mounting_holes"][0])
ok(meta["translate_mm"] == [-5.35, -24.65], "校准反推平移 = (-5.35, -24.65)", meta)

board = {"holes": [hole_round(4.65, -4.65, 3.4)], "components": []}
st5 = {"mounting_holes": [{"id": "H1", "x_mm": 10.0, "y_mm": 20.0,
                           "mate": {"type": "screw_clearance", "screw": "M3", "fit": "normal"},
                           "fab": "npth_rout", "pos_tol_mm": 0.0}],
       "transform": {"calibration": {"hole_id": "H1", "pcb_x_mm": 4.65, "pcb_y_mm": -4.65}}}
r = checks.run_checks(board, st5)
ok(r["summary"]["mounting_holes"]["status"] == "PASS" and r["meta"]["transform"]["applied"],
   "校准坐标系后检查 PASS，meta 记录 transform", r["summary"])

st_sym = {"mounting_holes": [
    {"id": "H1", "x_mm": 0.0, "y_mm": 0.0}, {"id": "H2", "x_mm": 10.0, "y_mm": 0.0},
    {"id": "H3", "x_mm": 0.0, "y_mm": 10.0}, {"id": "H4", "x_mm": 10.0, "y_mm": 10.0}],
    "transform": {"calibration": {"hole_id": "H1", "pcb_x_mm": 1.0, "pcb_y_mm": 2.0}}}
rs_sym, meta_sym = checks.resolve_structure(st_sym)
ok(any("对称" in w for w in meta_sym.get("warnings") or []), "四角对称孔+calibration → 朝向歧义提醒", meta_sym.get("warnings"))
st_ns = {"mounting_holes": [
    {"id": "H1", "x_mm": 0.0, "y_mm": 0.0}, {"id": "H2", "x_mm": 10.0, "y_mm": 1.0},
    {"id": "H3", "x_mm": 0.0, "y_mm": 10.0}],
    "transform": {"calibration": {"hole_id": "H1", "pcb_x_mm": 1.0, "pcb_y_mm": 2.0}}}
_, meta_ns = checks.resolve_structure(st_ns)
ok(not meta_ns.get("warnings"), "非对称孔位 → 不产生朝向提醒", meta_ns.get("warnings"))

board = {"holes": [hole_round(4.77, -4.65, 3.4)], "components": []}
st6 = {"mounting_holes": [{"id": "H1", "x_mm": 5.0, "y_mm": 0.0,
                           "mate": {"type": "screw_clearance", "screw": "M3", "fit": "normal"},
                           "fab": "npth_rout", "pos_tol_mm": 0.0}],
       "transform": {"translate_mm": [-0.35, -4.65]}}
r = checks.run_checks(board, st6)
ok(r["summary"]["mounting_holes"]["status"] == "FAIL", "平移坐标下 PCB 孔偏 0.12 -> FAIL", r["summary"])
cset = next(c["set"] for c in r["corrections"] if c.get("path") == "mounting_holes[H1]")
ok(cset == {"x_mm": 5.12, "y_mm": 0.0}, "修正值已反变换回结构坐标 (5.12, 0)", cset)
fixed, n = checks.apply_corrections(st6, r["corrections"])
ok(n == 1 and fixed["mounting_holes"][0]["x_mm"] == 5.12 and "transform" in fixed,
   "structure_fixed 用结构坐标应用修正且保留 transform", fixed["mounting_holes"][0])

print()
print(f"{passed}/{passed + len(failed)} 通过")
if failed:
    print("FAILED:", failed)
    sys.exit(1)
