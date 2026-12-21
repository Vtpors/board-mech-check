#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""STEP → structure.json 自动生成（step_to_structure.py）的测试。

用真实外壳 STEP（case4）+ 板卡几何（我的第一块电路板）验证整条「外壳 STEP → 自动结构参数 → 检查」闭环：
  python tests/test_step_to_structure.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import checks  # noqa: E402
import step_to_structure as s2s  # noqa: E402

STEP = ROOT / "cases" / "case4_enclosure_step" / "enclosure.step"
BOARD = ROOT / "data" / "geom_firstboard.json"
MANUAL = ROOT / "cases" / "case4_enclosure_step" / "structure.json"

n_ok = 0
fails = []


def ok(cond, name, extra=""):
    global n_ok
    if cond:
        n_ok += 1
        print(f"  ok  {name}")
    else:
        fails.append(name)
        print(f"  FAIL {name}  {extra}")


def near(a, b, tol=1e-3):
    return abs(float(a) - float(b)) <= tol


def main():
    board = json.loads(BOARD.read_text(encoding="utf-8"))

    # ---------------- 1) 特征识别（只看 STEP） ----------------
    print("== 特征识别（analyze） ==")
    an = s2s.analyze(STEP)
    ok(an["outer"] == [[-1.5, 106.5], [-1.5, 104.5], [0.0, 15.0]], "外包框 108×106×15", an["outer"])
    ok(near(an["floor_z"], 1.5), "底板内表面 z=1.5", an["floor_z"])
    ok(an["open_top"] and near(an["top_z"], 15.0), "顶面识别为开口（口沿 z=15）", (an["open_top"], an["top_z"]))
    ok([round(v, 2) for v in an["cavity_xy"]] == [0.0, 105.0, 0.0, 103.0], "内腔 XY = [0,105]×[0,103]", an["cavity_xy"])

    pil = an["pillars"]
    ok(len(pil) == 4, "识别到 4 个螺柱", len(pil))
    centers = [(round(p["cx"], 2), round(p["cy"], 2)) for p in pil]
    ok(centers == [(7.15, 6.15), (97.85, 6.15), (7.15, 96.85), (97.85, 96.85)], "螺柱中心（按 y,x 排序）", centers)
    ok(all(near(p["hole_d"], 3.4, 0.01) for p in pil), "柱孔 Ø3.4", [p["hole_d"] for p in pil])
    ok(all(near(p["od"], 6.0, 0.01) for p in pil), "柱外径 Ø6.0", [p["od"] for p in pil])
    ok(all(near(p["z1"], 6.5, 0.01) for p in pil), "柱顶 z=6.5", [p["z1"] for p in pil])
    ok(all(any(near(b[0], 3.2, 0.01) for b in p["base_holes"]) for p in pil), "底板穿孔 Ø3.2 也被识别（base_holes）",
       [p["base_holes"] for p in pil])

    win = an["windows"]
    ok(len(win) == 1, "识别到 1 个侧壁开窗", len(win))
    w = win[0]
    ok(w["wall_axis"] == "x" and w["wall_side"] == "max" and near(w["wall_pos"], 106.5),
       "开窗在右壁 x=106.5", w)
    ok(near(w["span_mm"][0], 47.602, 0.01) and near(w["span_mm"][1], 59.102, 0.01),
       "窗沿 Y 范围 47.602~59.102（弧线极值已吸附到平面值）", w["span_mm"])
    ok(near(w["z_mm"][0], 7.13, 0.01) and near(w["z_mm"][1], 13.63, 0.01), "窗 Z 范围 7.13~13.63", w["z_mm"])

    # ---------------- 2) ISO 273 反推螺钉档位 ----------------
    print("== infer_mate（ISO 273 反推） ==")
    m34 = s2s.infer_mate(3.4)
    ok(m34["screw"] == "M3" and m34["fit"] == "normal" and m34["exact"] and not m34["ambiguous"],
       "Ø3.4 → M3 normal（唯一落档）", m34)
    m32 = s2s.infer_mate(3.2)
    ok(m32["screw"] == "M3" and m32["fit"] == "close" and m32["exact"] and m32["ambiguous"],
       "Ø3.2 同时落 M3 close / M2.5 loose → 取大螺钉 M3 close 并标歧义", m32)
    ok(s2s.infer_mate(3.6)["screw"] == "M3" and s2s.infer_mate(3.6)["fit"] == "loose", "Ø3.6 → M3 loose")
    m335 = s2s.infer_mate(3.35)
    ok(m335["exact"] and m335["screw"] == "M2.5" and m335["fit"] == "loose", "Ø3.35 → M2.5 loose（区间上端）", m335)
    m338 = s2s.infer_mate(3.38)
    ok((not m338["exact"]) and m338["screw"] == "M3" and m338["fit"] == "normal",
       "Ø3.38 不在任何档位 → 不标 exact，按最近 M3 normal", m338)

    # ---------------- 3) 自动生成 + 对齐 ----------------
    print("== 自动生成（generate） ==")
    r = s2s.generate(STEP, board_path=BOARD)
    st = r["structure"]
    ok([m["id"] for m in st["mounting_holes"]] == ["H1", "H2", "H3", "H4"], "生成 H1~H4")
    ok(all(m["mate"] == {"type": "screw_clearance", "screw": "M3", "fit": "normal"}
           and m["fab"] == "npth_rout" and near(m["pos_tol_mm"], 0.05)
           for m in st["mounting_holes"]), "安装孔默认 M3 normal / 普锣 / 位置公差 0.05")
    ok(near(st["cavity"]["height_mm"], 6.9), "内腔净高 = 15 − 6.5 − 1.6 = 6.9（开口外壳按口沿）", st["cavity"])
    tf = st.get("transform") or {}
    ok(tf.get("mirror_y") is False and float(tf.get("rotate_deg", -1)) == 0.0
       and [round(v, 3) for v in tf.get("translate_mm", [])] == [-2.5, -101.5],
       "自动对齐 = 无镜像/不旋转/平移(-2.5,-101.5)（与手工核对一致）", tf)
    ok(r["match"]["ambiguous"] is False and "消歧" in (r["match"].get("how") or ""),
       "对称孔位（8 个朝向并列）已用开窗↔连接器消歧", r["match"].get("how"))
    its = st.get("interfaces") or []
    ok(len(its) == 1 and its[0]["designator"] == "USB1", "开窗匹配到 USB1", its)
    op = its[0]["opening"]
    ok(near(op["cx_mm"], 97.4515, 0.01) and near(op["cy_mm"], 53.352, 0.01),
       "开孔中心 (97.4515, 53.352)（结构坐标）", op)
    ok(near(op["h_mm"], 11.5, 0.01) and near(op["w_mm"], 5.572, 0.01),
       "开孔 h=11.5（实测窗宽）/ w=5.572（焊盘 4.572 + 2×0.5）", op)
    asm = "\n".join(st["assumptions"])
    ok("Ø3.2" in asm and "板厚按 1.6" in asm and "开口外壳" in asm, "假设里写明：底板 Ø3.2 / 板厚 1.6 / 开口外壳")

    r2 = s2s.generate(STEP, board_path=BOARD)
    ok(r2["structure"] == st, "重复生成结果一致（确定性）")

    # ---------------- 4) 对照路径：无板 / 关消歧 ----------------
    print("== 对照路径 ==")
    r_nb = s2s.generate(STEP)
    st_nb = r_nb["structure"]
    ok("transform" not in st_nb and "interfaces" not in st_nb, "不给板卡：不生成 transform / interfaces")
    ok(any("未生成接口项" in n for n in st_nb["auto_notes"]), "不给板卡：提醒有开窗但未生成接口项")
    ok(any("未识别到板卡" in n for n in st_nb["auto_notes"]) is False and len(st_nb["mounting_holes"]) == 4,
       "不给板卡：仍能自动写出 4 个安装孔")

    r_nd = s2s.generate(STEP, board_path=BOARD, disambiguate=False)
    ok(r_nd["match"]["ambiguous"] is True, "关消歧：8 朝向并列 → ambiguous=True")
    ok(any("无法自动确定" in n for n in r_nd["structure"]["auto_notes"]), "关消歧：提醒朝向无法自动确定")
    ok(r_nd["structure"]["transform"] == tf, "关消歧：默认取 mirror_y=False / rot=0（恰好是对的）")

    # ---------------- 5) 闭环：自动结构参数 → 三类检查 ----------------
    print("== 闭环：自动结构参数 → checks.run_checks ==")
    res = checks.run_checks(board, st)
    s = res["summary"]
    ok(s["status"] == "PASS", "总评 PASS", s["status"])
    ok(s["mounting_holes"]["PASS"] == 4 and s["interfaces"]["PASS"] == 1 and s["height"]["PASS"] == 5,
       "安装孔 4/4、接口 1/1、限高 5/5", s)
    ok(len(res["corrections"]) == 0, "0 条修正", res["corrections"])

    manual = json.loads(MANUAL.read_text(encoding="utf-8"))
    res_m = checks.run_checks(board, manual)
    sm = res_m["summary"]
    ok(sm["status"] == "PASS" and sm["mounting_holes"]["PASS"] == 4 and sm["interfaces"]["PASS"] == 1
       and sm["height"]["PASS"] == 5, "手工 case4 参数结论一致（PASS 4/4/1/1/5/5）", sm)
    # 自动 vs 手工：孔坐标一致；开孔中心/窗宽一致；内腔高不同（开口 6.9 vs 手工保守 5.53）但都 PASS
    mh_m = {m["id"]: (m["x_mm"], m["y_mm"]) for m in manual["mounting_holes"]}
    mh_a = {m["id"]: (m["x_mm"], m["y_mm"]) for m in st["mounting_holes"]}
    ok(all(near(mh_a[k][0], mh_m[k][0], 0.01) and near(mh_a[k][1], mh_m[k][1], 0.01) for k in mh_m),
       "自动 vs 手工：4 个孔位一致", (mh_a, mh_m))
    it_m = checks.run_checks(board, st)["interfaces"]["items"][0]
    ok(near(it_m["metrics"]["offset_mm"], 0.017, 0.01), "接口中心偏差 0.017mm（同手工）", it_m["metrics"])
    ok(near(it_m["metrics"]["min_margin_mm"], 0.5, 0.01),
       "开孔最小余量 0.5mm（垂直墙方向按边距 0.5，沿墙方向实测余量 2.09+）", it_m["metrics"])
    ok(near(st["cavity"]["height_mm"], 6.9) and near(manual["cavity"]["height_mm"], 5.53),
       "内腔高差异已说明：自动 6.9（STEP 为开口口沿）/ 手工 5.53（取窗顶 13.63 更保守），均 PASS", "")

    # ---------------- 6) 错误处理 ----------------
    print("== 错误处理 ==")
    try:
        s2s.generate(STEP, board_path=BOARD, fab="bogus")
        ok(False, "未知 fab 应报错")
    except ValueError:
        ok(True, "未知 fab → ValueError")

    print()
    print(f"{n_ok}/{n_ok + len(fails)} 通过")
    if fails:
        print("FAILED:", fails)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
