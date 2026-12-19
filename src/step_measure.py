#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""STEP 测量小工具（只认“解析几何”的简单 B-rep：平面/圆柱/圆/点）。

用途：拿到结构件 STEP 后，先把关键几何量出来（模型包围盒、圆孔/圆柱的位置与半径、平面位置），
      再人工/半自动写成 structure.json（孔位、开窗、内腔高）。不依赖任何 CAD 库，纯文本解析。

用法：
    python src/step_measure.py "D:/xxx/外壳.step"
    python src/step_measure.py "D:/xxx/外壳.step" --json out.json

限制：只处理平面 + 圆柱面 + 圆（Fusion 导出的机加工/打印件基本都是这类）；NURBS/自由曲面会忽略。
实测对象：cases/case4_enclosure_step/enclosure.step（Fusion 导出的外壳，见该目录 measurements.json）。
"""
from __future__ import annotations

import argparse
import json
import math
import re
from collections import Counter


def _split_args(s: str):
    out, depth, cur, instr = [], 0, "", False
    for ch in s:
        if ch == "'":
            instr = not instr
        if not instr:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
            elif ch == "," and depth == 0:
                out.append(cur.strip()); cur = ""; continue
        cur += ch
    if cur.strip():
        out.append(cur.strip())
    return out


def _ref(x):
    m = re.match(r"^#(\d+)$", x.strip())
    return int(m.group(1)) if m else None


def _nums(x):
    return [float(v) for v in x.strip().strip("() ").split(",") if v.strip() != ""]


def parse_step(path):
    s = open(path, encoding="utf-8", errors="ignore").read()
    data = s.split("DATA;", 1)[1].rsplit("ENDSEC;", 1)[0]
    recs = re.findall(r"#(\d+)\s*=\s*(.*?);\s*(?=#\d+\s*=|$)", data, flags=re.S)
    ents = {}
    for id_, rec in recs:
        m = re.match(r"([A-Z0-9_]+)\s*\((.*)\)\s*$", rec.strip(), flags=re.S)
        if m:
            ents[int(id_)] = (m.group(1), _split_args(m.group(2)))
    return ents


def measure(path):
    ents = parse_step(path)
    # 单位判断（当前只接受 mm 值）
    text = open(path, encoding="utf-8", errors="ignore").read()
    unit_mm = "SI_UNIT(.MILLI.,.METRE.)" in text

    pts = []
    for id_, (t, a) in ents.items():
        if t == "CARTESIAN_POINT":
            pts.append(_nums(a[1]))
    xs = [p[0] for p in pts]; ys = [p[1] for p in pts]; zs = [p[2] for p in pts]

    def point(id_):
        return _nums(ents[id_][1][1])

    def direction(id_):
        return _nums(ents[id_][1][1])

    def norm(v):
        l = math.sqrt(sum(i * i for i in v)) or 1.0
        return tuple(i / l for i in v)

    def placement(id_):
        a = ents[id_][1]
        pt = point(_ref(a[1]))
        z = norm(direction(_ref(a[2]))) if _ref(a[2]) else (0.0, 0.0, 1.0)
        x = direction(_ref(a[3])) if len(a) > 3 and _ref(a[3]) else (1.0, 0.0, 0.0)
        d = sum(x[i] * z[i] for i in range(3))
        x = norm(tuple(x[i] - d * z[i] for i in range(3)))
        y = (z[1] * x[2] - z[2] * x[1], z[2] * x[0] - z[0] * x[2], z[0] * x[1] - z[1] * x[0])
        return pt, x, y, z

    circles, cyls, planes, solids = [], [], [], []
    for id_, (t, a) in ents.items():
        if t == "CIRCLE":
            pl = placement(_ref(a[1]))
            circles.append({"r_mm": round(float(a[2]), 4),
                            "center_mm": [round(v, 4) for v in pl[0]],
                            "axis": [round(v, 3) for v in pl[3]]})
        elif t == "CYLINDRICAL_SURFACE":
            pl = placement(_ref(a[1]))
            cyls.append({"r_mm": round(float(a[2]), 4),
                         "center_mm": [round(v, 4) for v in pl[0]],
                         "axis": [round(v, 3) for v in pl[3]]})
        elif t == "PLANE":
            pl = placement(_ref(a[1]))
            n = pl[3]
            d = round(sum(pl[0][i] * n[i] for i in range(3)), 3)
            planes.append({"normal": [round(v, 3) for v in n], "d_mm": d,
                           "point_mm": [round(v, 4) for v in pl[0]]})
        elif t == "MANIFOLD_SOLID_BREP":
            solids.append(id_)

    # 圆柱面按半径分组（便于识别：孔、柱子、窗口圆角）
    cyl_by_r = [{"r_mm": r, "count": c, "centers_mm": sorted(
        {tuple(x["center_mm"]) for x in cyls if x["r_mm"] == r})}
        for r, c in sorted(Counter(x["r_mm"] for x in cyls).items())]

    # 平面去重（按 法向+d）
    seen, uniq_planes = set(), []
    for p in planes:
        key = (tuple(p["normal"]), p["d_mm"])
        if key in seen:
            continue
        seen.add(key); uniq_planes.append(p)

    return {
        "file": path.replace("\\", "/"),
        "unit_is_mm": unit_mm,
        "bbox_mm": [[round(min(xs), 3), round(max(xs), 3)],
                    [round(min(ys), 3), round(max(ys), 3)],
                    [round(min(zs), 3), round(max(zs), 3)]],
        "size_mm": [round(max(xs) - min(xs), 3), round(max(ys) - min(ys), 3), round(max(zs) - min(zs), 3)],
        "solid_count": len(solids),
        "circle_count": len(circles),
        "circle_radii_mm": dict(sorted(Counter(c["r_mm"] for c in circles).items())),
        "cylinders_by_radius": cyl_by_r,
        "planes_unique": uniq_planes,
        "note": "圆/圆柱坐标为 STEP 世界坐标（Fusion 模型坐标），单位 mm；本脚本不做特征识别，需人工判读",
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="STEP 几何测量（解析几何简版）")
    ap.add_argument("step_file")
    ap.add_argument("--json", help="把测量结果另存为 JSON")
    a = ap.parse_args(argv)
    m = measure(a.step_file)
    if a.json:
        open(a.json, "w", encoding="utf-8").write(json.dumps(m, ensure_ascii=False, indent=1))
    print(f"file: {m['file']}")
    print(f"unit_is_mm: {m['unit_is_mm']} | solids: {m['solid_count']} | circles: {m['circle_count']}")
    print(f"bbox(mm): x{m['bbox_mm'][0]} y{m['bbox_mm'][1]} z{m['bbox_mm'][2]}")
    print(f"size(mm): {m['size_mm']}")
    print("circle radii counts:", m["circle_radii_mm"])
    print("cylinders by radius:")
    for g in m["cylinders_by_radius"]:
        print(f"  r={g['r_mm']:<7} n={g['count']:<3} centers={g['centers_mm']}")
    print("planes (normal, d=dot(n,p)):")
    for p in m["planes_unique"]:
        print(f"  n={p['normal']}  d={p['d_mm']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
