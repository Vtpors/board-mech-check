#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从嘉立创EDA专业版工程提取板卡几何（板框 / 孔 / 器件 / 高度）。

用法（Windows，需嘉立创EDA专业版桌面客户端 4.1.128+ 且已登录）：
    python easyeda_geom.py --list                       # 列出账号下云端工程
    python easyeda_geom.py --uuid <工程UUID> --out data/geom_xxx.json
    python easyeda_geom.py --name 底盘PCB --out data/geom_chassis.json
    python easyeda_geom.py --path "D:/.../xxx.eprj3" --out data/geom_local.json  # 本地 .eprj3 文件夹工程

输出 JSON 里长度统一换算为 mm（EDA 原始坐标为 mil）。
"""
from __future__ import annotations

import argparse
import json
import math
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


def open_session(project_path: str | None = None):
    """不开工程就开一个空白窗口；带 project_path 时打开本地 .eprj3/.eprj 文件夹工程。"""
    cmd = ["open"]
    if project_path:
        cmd += ["--path", project_path]
    d = _run(cmd, timeout=90)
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
        err = d.get("error") or {}
        code, msg = err.get("code"), err.get("message")
        hint = ""
        if code == "REQUEST_TIMEOUT":
            hint = ("\n[提示] 调用超时：最常见原因是嘉立创EDA专业版客户端【尚未登录】，"
                    "或登录窗口没关。请先在客户端用本人账号登录（最好勾选记住登录），"
                    "再重新运行本命令；超时后客户端窗口可能停在异常状态，关掉窗口重开更稳妥。")
        raise RuntimeError(f"invoke 失败: {code} {msg}{hint}")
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


def _truthy(v) -> bool:
    if isinstance(v, str):
        return v.strip().lower() not in ("", "false", "0", "no", "none", "null")
    return bool(v)


def _norm_angle(a) -> float:
    """角度规范到 (-180, 180]。"""
    a = float(a or 0) % 360.0
    if a > 180.0:
        a -= 360.0
    return round(a, 3)


def _pad_half_from_shape(shape, angle_deg: float):
    """从焊盘形状（getState_Pad 返回）估算旋转后的 AABB 半宽/半高（源单位 mil）。

    已知形态：
      ['ELLIPSE', w, h]            圆/椭圆焊盘
      ['RECT', w, h] / 方块       矩形焊盘
      [x1,y1,x2,y2,...]           多边形点列
    认不出时返回 (0, 0)（退化为只用焊盘中心）。
    """
    if not isinstance(shape, (list, tuple)) or not shape:
        return 0.0, 0.0
    hw = hh = None
    if isinstance(shape[0], str):
        cmd = shape[0].upper()
        nums = [float(v) for v in shape[1:] if isinstance(v, (int, float))] if len(shape) > 1 else []
        if cmd in ("ELLIPSE", "OVAL", "NGON") and len(nums) >= 2:
            hw, hh = nums[0] / 2.0, nums[1] / 2.0
        elif cmd in ("RECT", "RECTANGLE", "SQUARE") and len(nums) >= 1:
            hw = nums[0] / 2.0
            hh = nums[1] / 2.0 if len(nums) >= 2 else hw
    else:
        try:
            nums = [float(v) for v in shape]
            if len(nums) >= 6 and len(nums) % 2 == 0:
                xs = nums[0::2]; ys = nums[1::2]
                hw = (max(xs) - min(xs)) / 2.0
                hh = (max(ys) - min(ys)) / 2.0
        except Exception:
            pass
    if hw is None:
        return 0.0, 0.0
    a = math.radians(angle_deg)
    ca, sa = abs(math.cos(a)), abs(math.sin(a))
    return hw * ca + hh * sa, hw * sa + hh * ca


def _norm_hole_from_pad(hole, p: dict, cx_mm: float, cy_mm: float, angle: float, comp: str):
    """把焊盘钻孔数组（mil）规整成统一孔对象（mm）。

    诊断依据（lceda-pro doc api）：
      ROUND      ['ROUND', 直径]
      SLOT       ['SLOT', 宽, 总长]（总长含两端半圆；G85 槽心距 = 总长 - 宽）
      RECT/SQUARE['RECT', 宽, 高]
      ROUND_RECT ['ROUND_RECT', 宽, 高, 圆角半径]
    """
    t = str(hole[0]).upper()
    nums = [float(v) for v in hole[1:] if isinstance(v, (int, float))]
    base = {
        "source": "pad_hole",
        "cx_mm": _num(cx_mm), "cy_mm": _num(cy_mm),
        "angle_deg": _norm_angle(angle),
        "plated": _truthy(p.get("metallization")),
        "layer": p.get("layer"),
        "net": p.get("net") or "",
        "pad_number": p.get("number"),
        "designator": comp,
        "raw": hole,
    }
    if t == "ROUND" and nums:
        d = nums[0] * MIL2MM
        base.update({"kind": "round", "d_mm": _num(d), "r_mm": _num(d / 2.0)})
    elif t == "SLOT" and len(nums) >= 2:
        base.update({"kind": "slot", "w_mm": _num(nums[0] * MIL2MM), "l_mm": _num(nums[1] * MIL2MM)})
    elif t in ("RECT", "SQUARE") and nums:
        w = nums[0] * MIL2MM
        h = (nums[1] if len(nums) > 1 else nums[0]) * MIL2MM
        base.update({"kind": "rect", "w_mm": _num(w), "l_mm": _num(h)})
    elif t == "ROUND_RECT" and len(nums) >= 2:
        base.update({"kind": "round_rect", "w_mm": _num(nums[0] * MIL2MM),
                     "l_mm": _num(nums[1] * MIL2MM),
                     "r_mm": _num((nums[2] if len(nums) > 2 else 0.0) * MIL2MM)})
    else:
        base.update({"kind": t.lower() or "unknown", "raw": hole})
    return base


# ------------------------------------------------------------------ 主流程

def extract(project_uuid: str | None = None, out_path: str | None = None,
            verbose: bool = True, project_path: str | None = None) -> dict:
    """从云端工程（project_uuid）或本地工程文件（project_path，如 .eprj3）提取几何。"""
    if not project_uuid and not project_path:
        raise ValueError("需要 project_uuid 或 project_path 之一")

    sid = open_session(project_path)
    try:
        if project_path:
            args = {"useCurrent": True, "path": project_path}
        else:
            args = {"projectUuid": project_uuid}
        raw = invoke(sid, HERE / "collect_geom.js", args)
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

    # ---- 焊盘（含钻孔）+ 统一孔表（焊盘钻孔 + MULTI 层 Fill 圆） ----
    comp_of_pad = {}
    raw_components = raw.get("components") or []
    pad_records = raw.get("pads") or []
    for c in raw_components:
        des = c.get("designator")
        cid = c.get("id") or ""
        for pp in c.get("pads") or []:
            sid = pp.get("id")
            if not sid:
                continue
            # 实测：comp.getState_Pads() 给的是短后缀（如 "e22"）；
            # 焊盘完整 ID = 器件 ID + 短后缀（如 "cc8d9c7c0064ce79" + "e22"）。
            # 短后缀本身会在不同器件间重复（e8/e9…），所以必须带上器件 ID 拼接匹配。
            full = cid + sid if cid else ""
            for p in pad_records:
                pid = p.get("id") or ""
                if (full and pid == full) or (not full and pid.endswith(sid) and p.get("number") == pp.get("num")):
                    comp_of_pad[pid] = des

    holes = []
    pads_out = []
    for p in raw.get("pads") or []:
        pid = p.get("id")
        px = float(p.get("x") or 0.0)
        py = float(p.get("y") or 0.0)
        rot = float(p.get("rotation") or 0.0)
        hrot = float(p.get("holeRotation") or 0.0)
        hox = float(p.get("holeOffsetX") or 0.0)
        hoy = float(p.get("holeOffsetY") or 0.0)
        hole = p.get("hole")
        des = comp_of_pad.get(pid)
        rec = {
            "id": pid,
            "x_mm": _num(px * MIL2MM), "y_mm": _num(py * MIL2MM),
            "hole": hole, "hole_mm": None,
            "net": p.get("net") or "", "number": p.get("number"),
            "layer": p.get("layer"),
            "plated": _truthy(p.get("metallization")),
            "rotation_deg": _num(rot),
            "hole_rotation_deg": _num(hrot),
            "pad": p.get("pad"),
            "designator": des,
        }
        if hole:
            h = _norm_hole_from_pad(hole, p, (px + hox) * MIL2MM, (py + hoy) * MIL2MM,
                                    rot + hrot, des)
            holes.append(h)
            rec["hole_mm"] = {k: h[k] for k in ("kind", "d_mm", "w_mm", "l_mm") if k in h}
        pads_out.append(rec)
    result["pads"] = pads_out

    # MULTI 层 Fill 圆：非金属化安装孔（挖槽）在 EDA 里就是这种图元
    for f in raw.get("fills") or []:
        src = f.get("source")
        if src and isinstance(src, list) and src and str(src[0]).upper() == "CIRCLE":
            cx, cy, r = src[1], src[2], src[3]
            holes.append({
                "source": "fill_circle", "kind": "round", "plated": False,
                "layer": f.get("layer"), "net": f.get("net") or "",
                "cx_mm": _num(cx * MIL2MM), "cy_mm": _num(cy * MIL2MM),
                "r_mm": _num(r * MIL2MM), "d_mm": _num(2 * r * MIL2MM),
                "designator": None, "raw": src,
            })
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
    pad_by_id = {p["id"]: p for p in raw.get("pads") or [] if p.get("id")}
    for c in raw_components:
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
        # 器件占位 = 其所有焊盘（按形状旋转后）的外接矩形；接口遮挡检查用
        bb = None
        xs_b, ys_b = [], []
        for p in pad_records:
            if comp_of_pad.get(p.get("id")) != des:
                continue
            px, py = float(p.get("x") or 0.0), float(p.get("y") or 0.0)
            prot = float(p.get("rotation") or 0.0)
            ex, ey = _pad_half_from_shape(p.get("pad"), prot)
            if ex == 0.0 and ey == 0.0 and p.get("hole"):
                d = float((p.get("hole") or [0, 0])[1] or 0.0) / 2.0
                ex = ey = d
            xs_b += [px - ex, px + ex]
            ys_b += [py - ey, py + ey]
        if xs_b:
            bb = [_num(min(xs_b) * MIL2MM), _num(min(ys_b) * MIL2MM),
                  _num(max(xs_b) * MIL2MM), _num(max(ys_b) * MIL2MM)]
        comps_out.append({
            "designator": des,
            "x_mm": _num(c.get("x", 0) * MIL2MM),
            "y_mm": _num(c.get("y", 0) * MIL2MM),
            "rotation": round(float(c.get("rotation") or 0), 3),
            "layer": c.get("layer"),
            "footprint": fp,
            "height_mm": h_mm,
            "height_source": h_src,
            "pad_count": len(c.get("pads") or []),
            "pads_bbox_mm": bb,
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

    # 安全校验：改过「高度规则」就必须确认恢复成功，否则必须大声报错
    h_raw = raw.get("heights") or {}
    restore_failed = bool(h_raw.get("ruleFound")) and not h_raw.get("restore")
    if restore_failed:
        msg = ("[危险] 高度规则未能确认恢复！请在嘉立创EDA里检查「设计规则-高度规则」的 maxHeight "
               f"是否已改回原值（修改前的值 = {h_raw.get('oldMax')!r}）。本次结果可能可用但请先恢复规则。")
        result["errors"].append(msg)

    if out_path:
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        Path(out_path).write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    if restore_failed:
        print(msg, file=sys.stderr)
        raise RuntimeError(msg)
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
    ap.add_argument("--path", help="本地工程文件路径（.eprj3/.eprj/.eprj2 文件夹化工程）")
    ap.add_argument("--list", action="store_true", help="列出账号下工程")
    ap.add_argument("--out", help="输出 JSON 路径")
    a = ap.parse_args(argv)

    if a.list:
        for it in list_projects():
            print(f"{it.get('uuid')}  {it.get('name')}")
        return

    if a.path:
        extract(out_path=a.out, project_path=a.path)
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
