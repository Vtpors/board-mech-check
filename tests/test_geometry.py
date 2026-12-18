#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""几何内核单元测试（纯 Python，不需要 EDA）。"""
from __future__ import annotations

import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from geometry import (  # noqa: E402
    Circle, Ellipse, Polygon, RoundedRect, bbox_of, point_in_polygon,
    shape_from_easyeda_source,
)
from easyeda_geom import parse_len_mm  # noqa: E402


def approx(a, b, tol=1e-6):
    return abs(a - b) <= tol


def main() -> int:
    fails = []
    n = 0

    def eq(name, cond):
        nonlocal n
        n += 1
        print(("  ok  " if cond else " FAIL ") + name)
        if not cond:
            fails.append(name)

    # Polygon
    sq = Polygon([(0, 0), (10, 0), (10, 10), (0, 10)])
    eq("polygon area=100", approx(sq.area(), 100.0))
    eq("polygon contains center", sq.contains(5, 5))
    eq("polygon not contains outside", not sq.contains(15, 5))
    eq("polygon boundary distance", approx(sq.distance_to_boundary(5, 5), 5.0))

    # Circle
    c = Circle(0, 0, 10)
    eq("circle area", approx(c.area(), math.pi * 100, 1e-6))
    eq("circle contains", c.contains(3, 4))
    eq("circle not contains", not c.contains(10, 10))
    eq("circle boundary distance", approx(c.distance_to_boundary(0, 0), 10.0))

    # Ellipse
    e = Ellipse(0, 0, 20, 10)
    eq("ellipse contains (19,0)", e.contains(19, 0))
    eq("ellipse not contains (0,11)", not e.contains(0, 11))
    eq("ellipse area ≈ π·20·10", approx(e.area(), math.pi * 200, 1e-6))

    # EasyEDA 'R' 源 → RoundedRect（x,y 左上、向下延伸）
    s = shape_from_easyeda_source(["R", 0, 0, 100, 50, 0, 0])
    bb = s.bbox()
    eq("R bbox", approx(bb.minx, 0) and approx(bb.maxy, 0) and approx(bb.maxx, 100) and approx(bb.miny, -50))
    eq("R area", approx(s.area(), 100 * 50))

    # 圆角矩形：area 应接近 10000 - (4-π)r²
    s = shape_from_easyeda_source(["R", 0, 0, 100, 100, 0, 5])
    expect_area = 10000 - (4 - math.pi) * 25
    eq("rounded rect area", abs(s.area() - expect_area) < 1.0)
    eq("rounded rect contains center", s.contains(50, -50))

    # CIRCLE 源
    cc = shape_from_easyeda_source(["CIRCLE", 10, -20, 3])
    eq("circle source", isinstance(cc, Circle) and approx(cc.area(), math.pi * 9, 1e-6))

    # bbox_of
    b = bbox_of([Circle(0, 0, 1), Circle(10, 10, 1)])
    eq("bbox_of union", approx(b.minx, -1) and approx(b.maxx, 11))

    # 长度解析
    eq("51.2mil = 1.30048mm", approx(parse_len_mm("51.2mil"), 1.30048, 1e-5))
    eq("10.5mm", approx(parse_len_mm("10.5mm"), 10.5))
    eq("bad -> None", parse_len_mm("abc") is None)

    print(f"\n{n - len(fails)}/{n} 通过")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
