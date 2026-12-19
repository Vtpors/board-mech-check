#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""离线回归：检查 data/geom_*.json 的关键期望（不依赖 EDA）。

覆盖：板框、器件、高度覆盖、统一孔表（焊盘钻孔 + MULTI 层 Fill 圆）、器件焊盘包围盒。
跑法：
    python tests/verify_boards.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"


def load(name: str) -> dict:
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def main() -> int:
    failures = []
    n = 0

    def check(name: str, cond: bool, detail=""):
        nonlocal n
        n += 1
        print(("  ok  " if cond else " FAIL ") + name + (f"  [{detail}]" if detail and not cond else ""))
        if not cond:
            failures.append((name, detail))

    print("== 555呼吸灯板 ==")
    d = load("geom_555.json")
    check("组件 22", d["component_count"] == 22, str(d["component_count"]))
    check("高度覆盖 22/22", d["heights"]["coverage"] == "22/22", d["heights"]["coverage"])
    check("板框 43.18 x 38.10 mm",
          [round(v, 2) for v in d["outline"]["size_mm"]] == [43.18, 38.10],
          str(d["outline"]["size_mm"]))
    check("无报错", not d["errors"], str(d["errors"]))
    check("高度规则已恢复", d["heights"].get("drc_restored") is True, str(d["heights"].get("drc_restored")))
    r1 = next(c for c in d["components"] if c["designator"] == "R1")
    check("R1 高度≈0.6mm", r1["height_mm"] is not None and abs(r1["height_mm"] - 0.61) < 0.05, str(r1["height_mm"]))
    # 统一孔表：6 个焊盘钻孔 = J1 4 槽孔 + J2 2 圆孔，全部金属化
    check("孔 6 个", len(d["holes"]) == 6, str(len(d["holes"])))
    check("4 槽孔 + 2 圆孔",
          sum(h["kind"] == "slot" for h in d["holes"]) == 4 and
          sum(h["kind"] == "round" for h in d["holes"]) == 2,
          str([h["kind"] for h in d["holes"]]))
    check("全部金属化", all(h["plated"] for h in d["holes"]), str([h["plated"] for h in d["holes"]]))
    check("孔归属 J1/J2",
          {h["designator"] for h in d["holes"]} == {"J1", "J2"},
          str({h["designator"] for h in d["holes"]}))
    check("器件焊盘包围盒全覆盖", all(c.get("pads_bbox_mm") for c in d["components"]),
          str([c["designator"] for c in d["components"] if not c.get("pads_bbox_mm")]))

    print("== 我的第一块电路板 ==")
    d = load("geom_firstboard.json")
    check("组件 5", d["component_count"] == 5, str(d["component_count"]))
    check("高度覆盖 5/5", d["heights"]["coverage"] == "5/5", d["heights"]["coverage"])
    check("板框 100 x 100 mm",
          [round(v, 2) for v in d["outline"]["size_mm"]] == [100.0, 100.0],
          str(d["outline"]["size_mm"]))
    check("孔 8 个（4 Fill + 4 焊盘）", len(d["holes"]) == 8, str(len(d["holes"])))
    m3 = [h for h in d["holes"] if h["source"] == "fill_circle"]
    check("4 个安装孔(Fill, 非金属化)", len(m3) == 4 and all(not h["plated"] for h in m3), str(len(m3)))
    check("安装孔全为 Ø3.2mm 圆孔",
          all(h["kind"] == "round" and abs(h["d_mm"] - 3.2) < 0.01 for h in m3),
          str([h.get("d_mm") for h in m3]))
    xs = sorted(round(h["cx_mm"], 2) for h in m3)
    ys = sorted(round(h["cy_mm"], 2) for h in m3)
    check("孔位 x=[4.65,4.65,95.35,95.35]", xs == [4.65, 4.65, 95.35, 95.35], str(xs))
    check("孔位 y=[-95.35,-95.35,-4.65,-4.65]", ys == [-95.35, -95.35, -4.65, -4.65], str(ys))
    usb_holes = [h for h in d["holes"] if h["source"] == "pad_hole"]
    check("USB1 焊盘孔 4 个（2 圆 0.7 + 2 槽 0.7×1.1）",
          len(usb_holes) == 4 and all(h["designator"] == "USB1" and h["plated"] for h in usb_holes),
          str([(h["kind"], h.get("d_mm"), h.get("w_mm"), h.get("l_mm")) for h in usb_holes]))
    slots = [h for h in usb_holes if h["kind"] == "slot"]
    check("USB 槽孔 0.7 x 1.1mm（横向）",
          len(slots) == 2 and all(abs(h["w_mm"] - 0.7) < 0.01 and abs(h["l_mm"] - 1.1) < 0.01 for h in slots),
          str([(h.get("w_mm"), h.get("l_mm")) for h in slots]))
    usb = next(c for c in d["components"] if c["designator"] == "USB1")
    bb = usb.get("pads_bbox_mm")
    check("USB1 包围盒 ≈ [92.67,-51.77,97.24,-44.49]",
          bb is not None and
          all(abs(a - b) < 0.05 for a, b in zip(bb, [92.6655, -51.7741, 97.2375, -44.4919])),
          str(bb))
    check("器件焊盘包围盒全覆盖", all(c.get("pads_bbox_mm") for c in d["components"]),
          str([c["designator"] for c in d["components"] if not c.get("pads_bbox_mm")]))
    check("高度规则已恢复", d["heights"].get("drc_restored") is True, str(d["heights"].get("drc_restored")))

    print("== 底盘PCB ==")
    d = load("geom_chassis.json")
    check("组件 55", d["component_count"] == 55, str(d["component_count"]))
    check("高度覆盖 55/55", d["heights"]["coverage"] == "55/55", d["heights"]["coverage"])
    check("板框 185 x 190 mm",
          [round(v, 2) for v in d["outline"]["size_mm"]] == [185.0, 190.0],
          str(d["outline"]["size_mm"]))
    check("板框折线 2 条（外框+内挖空）", len(d["outline"]["sources"]) == 2,
          str(len(d["outline"]["sources"])))
    conns = [c for c in d["components"] if c["designator"].startswith(("J_", "CN"))]
    check("接口 17 个", len(conns) == 17, str(len(conns)))
    check("无未解析高度", d["heights"]["unresolved"] == [], str(d["heights"]["unresolved"]))
    check("孔 156 个（154 圆 + 2 槽）",
          len(d["holes"]) == 156 and sum(h["kind"] == "slot" for h in d["holes"]) == 2,
          f'{len(d["holes"])}, slots={sum(h["kind"] == "slot" for h in d["holes"])}')
    check("孔全部归属到器件", all(h.get("designator") for h in d["holes"]),
          str(sum(1 for h in d["holes"] if not h.get("designator"))))
    f1_slots = [h for h in d["holes"] if h["designator"] == "F1"]
    check("F1 槽孔 0.7 x 1.8mm", len(f1_slots) == 2 and all(
        abs(h["w_mm"] - 0.7) < 0.01 and abs(h["l_mm"] - 1.8) < 0.01 for h in f1_slots),
        str(f1_slots))
    check("器件焊盘包围盒全覆盖", all(c.get("pads_bbox_mm") for c in d["components"]),
          str([c["designator"] for c in d["components"] if not c.get("pads_bbox_mm")]))
    check("高度规则已恢复", d["heights"].get("drc_restored") is True, str(d["heights"].get("drc_restored")))

    print("== 本地 .eprj3（我的第一块PCB，空板）==")
    d = load("geom_local_myfirstpcb.json")
    check("工程名 我的第一块PCB", d["project"]["name"] == "我的第一块PCB", str(d["project"]))
    check("工程路径来自 --path", str(d["project"].get("path") or "").endswith(".eprj3"), str(d["project"]))
    check("PCB1 空板：0 器件 / 0 孔", d["component_count"] == 0 and len(d["holes"]) == 0,
          f'{d["component_count"]}/{len(d["holes"])}')
    check("无报错 + 高度规则已恢复",
          not d["errors"] and d["heights"].get("drc_restored") is True,
          f'errors={d["errors"]} restored={d["heights"].get("drc_restored")}')

    print()
    print(f"{n - len(failures)}/{n} 通过")
    if failures:
        print("FAILED:", failures)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
