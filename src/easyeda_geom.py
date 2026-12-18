#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从嘉立创EDA专业版工程提取板卡几何（板框 / 孔 / 器件 / 高度）。

用法（Windows，需嘉立创EDA专业版桌面客户端 4.1.128+ 且已登录）：
    python easyeda_geom.py --list                       # 列出账号下云端工程
    python easyeda_geom.py --uuid <工程UUID> --out data/geom_xxx.json
    python easyeda_geom.py --name 底盘PCB --out data/geom_chassis.json

输出 JSON 里长度统一换算为 mm（EDA 原始坐标为 mil）。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from geometry import shape_from_easyeda_source, bbox_of  # noqa: E402

EXE = os.environ.get("LCEDA_PRO_EXE", r"D:/嘉立创 eda/lceda-pro/lceda-pro.exe")
MIL2MM = 0.0254


# ------------------------------------------------------------------ CLI 基础

def _run(args, timeout=900):
    """调一次 lceda-pro 可执行文件，解析 stdout 里的 JSON 信封。"""
    p = subprocess.run([EXE] + list(args), capture_output=True, timeout=timeout)
    out = (p.stdout or b"").decode("utf-8", "replace").strip()
    i = out.find("{")
    if i < 0:
        err = (p.stderr or b"").decode("utf-8", "replace")[:300]
        raise RuntimeError(f"CLI 没有返回 JSON: stdout={out[:300]!r} stderr={err!r}")
    return json.loads(out[i:])


def open_session():
    d = _run(["open"], timeout=60)
    if not d.get("ok"):
        raise RuntimeError(f"open 失败: {d}")
    return d["value"]["sessionId"]


def close_session(sid):
    try:
        _run(["session", "close", "--session", sid, "--destroy"], timeout=60)
    except Exception:
        pass


def invoke(sid, js_path, args=None, timeout_ms=420000):
    cmd = ["invoke", "--session", sid, "--timeout", str(timeout_ms), "--code-file", str(js_path)]
    if args is not None:
        cmd += ["--args", json.dumps(args, ensure_ascii=True)]
    d = _run(cmd, timeout=max(120, timeout_ms / 1000 + 120))
    if not d.get("ok"):
        raise RuntimeError(f"invoke 失败: {d.get('error')}")
    return d["value"]


# ------------------------------------------------------------------ 工具函数

def parse_len_mm(s):
    """把 '51.2mil' / '10.5mm' 转成 mm 浮点；解析不了返回 None。"""
    if not isinstance(s, str):
        return None
    m = re.match(r"^\s*([-+]?\d+(?:\.\d+)?)\s*(mil|mm|cm|in)?\s*$", s.strip(), re.I)
    if not m:
        return None
    v = float(m.group(1))
    u = (m.group(2) or "mm").lower()
    return v * {"mm": 1.0, "mil": 0.0254, "cm": 10.0, "in": 25.4}[u]


def _num(x):
    try:
        return round(float(x), 4)
    except Exception:
        return x


# ------------------------------------------------------------------ 主流程

def extract(project_uuid: str, out_path: str | None = None, verbose: bool = True) -> dict:
    sid = open_session()
    try:
        raw = invoke(sid, HERE / "collect_geom.js", {"projectUuid": project_uuid})
    finally:
        close_session(sid)

    errors = list(raw.get("errors") or [])
    result = {
        "project": raw.get("project"),
        "pcb": raw.get("pcb"),
        "units": {"source": "mil", "output": "mm"},
        "errors": errors,
    }
    if not raw.get("pcb"):
        if verbose:
            print("[warn] 没有取到 PCB：", errors)
        return result

    # ---- 板框（板框层 11 的折线） ----
    outline_sources = []
    for pl in raw.get("polylines") or []:
        if pl.get("layer") == 11 and pl.get("source"):
            outline_sources.append(pl["source"])
    shapes = []
    for s in outline_sources:
        try:
            shapes.append(shape_from_easyeda_source(s))
        except Exception as e:  # noqa
            errors.append(f"outline source unsupported {s!r}: {e}")
    outline = {"sources": outline_sources, "shape_count": len(shapes)}
    if shapes:
        bx = bbox_of(shapes)
        outline["bbox_mm"] = [_num(bx.minx * MIL2MM), _num(bx.miny * MIL2MM),
                              _num(bx.maxx * MIL2MM), _num(bx.maxy * MIL2MM)]
        outline["size_mm"] = [_num(bx.width * MIL2MM), _num(bx.height * MIL2MM)]
    result["outline"] = outline

    # ---- Fill 里的圆形孔（M3 挖槽常在这里） ----
    holes = []
    for f in raw.get("fills") or []:
        src = f.get("source")
        if src and isinstance(src, list) and src and str(src[0]).upper() == "CIRCLE":
            cx, cy, r = src[1], src[2], src[3]
            holes.append({"source": "fill_circle", "layer": f.get("layer"),
                          "cx_mm": _num(cx * MIL2MM), "cy_mm": _num(cy * MIL2MM),
                          "r_mm": _num(r * MIL2MM), "d_mm": _num(2 * r * MIL2MM)})
    result["holes"] = holes

    # ---- 高度：DRC（主）+ LCSC 属性（兜底） ----
    drc_raw = ((raw.get("heights") or {}).get("drc")) or {}
    drc_mm = {}
    for des, h in drc_raw.items():
        v = parse_len_mm((h or {}).get("raw"))
        if v is not None:
            drc_mm[des] = round(v, 3)

    comps_out = []
    fallback = {}
    unresolved = []
    for c in raw.get("components") or []:
        des = c.get("designator")
        props = c.get("props") or {}
        fp = props.get("Footprint")
        h_mm, h_src = None, None
        if des in drc_mm:
            h_mm, h_src = drc_mm[des], "drc"
        else:
            # 兜底：LCSC 参数里的 Height 类字段
            for k, v in props.items():
                if "height" in str(k).lower():
                    vv = parse_len_mm(str(v))
                    if vv is not None:
                        h_mm, h_src = round(vv, 3), f"prop:{k}"
                        fallback[des] = {k: v}
                        break
        if h_mm is None:
            unresolved.append(des)
        comps_out.append({
            "designator": des,
            "x_mm": _num(c.get("x", 0) * MIL2MM),
            "y_mm": _num(c.get("y", 0) * MIL2MM),
            "rotation": round(float(c.get("rotation") or 0), 3),
            "layer": c.get("layer"),
            "footprint": fp,
            "height_mm": h_mm,
            "height_source": h_src,
        })

    result["components"] = comps_out
    result["component_count"] = len(comps_out)
    result["heights"] = {
        "drc_rule_used": bool(drc_raw),
        "drc_mm": drc_mm,
        "fallback": fallback,
        "unresolved": unresolved,
        "coverage": f"{len(comps_out) - len(unresolved)}/{len(comps_out)}",
        "drc_restored": (raw.get("heights") or {}).get("restore"),
    }

    # ---- 焊盘（含钻孔）精简 ----
    pads_out = []
    for p in raw.get("pads") or []:
        hole = p.get("hole")
        pads_out.append({
            "x_mm": _num(p.get("x", 0) * MIL2MM),
            "y_mm": _num(p.get("y", 0) * MIL2MM),
            "hole": hole,
            "net": p.get("net"),
            "number": p.get("number"),
            "layer": p.get("layer"),
        })
    result["pads"] = pads_out

    if out_path:
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        Path(out_path).write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    if verbose:
        print(f"[ok] {result.get('project', {}).get('name')}: "
              f"components={len(comps_out)} holes={len(holes)} "
              f"heights={result['heights']['coverage']} outline={result['outline'].get('size_mm')}")
    return result


def list_projects():
    sid = open_session()
    try:
        return invoke(sid, HERE / "list_projects.js", timeout_ms=120000)
    finally:
        close_session(sid)


def main(argv=None):
    ap = argparse.ArgumentParser(description="从嘉立创EDA专业版工程提取板卡几何")
    ap.add_argument("--uuid", help="云端工程 UUID")
    ap.add_argument("--name", help="云端工程名称（模糊匹配）")
    ap.add_argument("--list", action="store_true", help="列出账号下工程")
    ap.add_argument("--out", help="输出 JSON 路径")
    a = ap.parse_args(argv)

    if a.list:
        for it in list_projects():
            print(f"{it.get('uuid')}  {it.get('name')}")
        return

    uuid = a.uuid
    if not uuid and a.name:
        for it in list_projects():
            if it.get("name") == a.name:
                uuid = it.get("uuid")
                break
        if not uuid:
            for it in list_projects():
                if a.name in (it.get("name") or ""):
                    uuid = it.get("uuid")
                    break
    if not uuid:
        ap.error("需要 --uuid 或 --name（或用 --list 看有哪些工程）")

    extract(uuid, a.out)


if __name__ == "__main__":
    main()
