#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""离线回归：检查 data/geom_*.json 的关键期望（不依赖 EDA）。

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
    # 取样：R1 高度 0.6mm 左右
    r1 = next(c for c in d["components"] if c["designator"] == "R1")
    check("R1 高度≈0.6mm", r1["height_mm"] is not None and abs(r1["height_mm"] - 0.61) < 0.05, str(r1["height_mm"]))

    print("== 我的第一块电路板 ==")
    d = load("geom_firstboard.json")
    check("组件 5", d["component_count"] == 5, str(d["component_count"]))
    check("高度覆盖 5/5", d["heights"]["coverage"] == "5/5", d["heights"]["coverage"])
    check("板框 100 x 100 mm",
          [round(v, 2) for v in d["outline"]["size_mm"]] == [100.0, 100.0],
          str(d["outline"]["size_mm"]))
    check("4 个圆孔", len(d["holes"]) == 4, str(len(d["holes"])))
    check("圆孔全为 Ø3.2mm", all(abs(h["d_mm"] - 3.2) < 0.01 for h in d["holes"]),
          str([h["d_mm"] for h in d["holes"]]))
    # 孔位：四角 (4.65, 95.35) 附近
    xs = sorted(round(h["cx_mm"], 2) for h in d["holes"])
    ys = sorted(round(h["cy_mm"], 2) for h in d["holes"])
    check("孔位 x=[4.65,4.65,95.35,95.35]", xs == [4.65, 4.65, 95.35, 95.35], str(xs))
    check("孔位 y=[-95.35,-95.35,-4.65,-4.65]", ys == [-95.35, -95.35, -4.65, -4.65], str(ys))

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

    print()
    print(f"{n - len(failures)}/{n} 通过")
    if failures:
        print("FAILED:", failures)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
