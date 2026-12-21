"""板卡与结构协同检查助手 —— 本地小 App 的后端（纯标准库，无第三方依赖）。

启动：双击仓库根目录的 start_app.bat（= pythonw ui/server.py）
行为：在 127.0.0.1 的随机端口起 HTTP 服务，并自动打开浏览器。
接口：
  GET  /                      页面（ui/index.html）
  GET  /api/options           可选的板卡数据 / 结构参数
  POST /api/run               跑一次检查（调用 src/checks.py），返回汇总
  POST /api/apply             应用结构侧修正（apply_corrections）并复测 → 返回修正后的结果（闭环）
  POST /api/step_to_structure 用外壳 STEP 自动生成结构参数草稿（step_to_structure.py）→ 出现在「真实方案」里
  POST /api/refresh           从嘉立创EDA重新提取某块板的数据（需客户端已登录）
  GET  /report?key=...        带样式的检查报告（Markdown → HTML）
  GET  /api/file?key=&name=   查看输出文件（result.json / corrections.json / structure_fixed.json）
  POST /api/quit              退出服务
"""
from __future__ import annotations

import html
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

# 源码运行时 ROOT = 仓库根（ui/ 的上一级）；打包成 exe（PyInstaller）时 ROOT = exe 所在目录
ROOT = (Path(sys.executable).resolve().parent if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parent.parent)
DATA = ROOT / "data"
CASES = ROOT / "cases"
OUT = ROOT / "app_out"
UI = ROOT / "ui"
CHECKS = ROOT / "src" / "checks.py"
EXTRACT = ROOT / "src" / "easyeda_geom.py"

ALLOWED_FILES = ("result.json", "corrections.json", "structure_fixed.json")
KEY_RE = re.compile(r"^[A-Za-z0-9_\-]+$")


# ---------------------------------------------------------------- 数据扫描

def list_boards():
    out = []
    for p in sorted(DATA.glob("geom_*.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        proj = d.get("project") or {}
        name = proj.get("name") or p.stem
        out.append({
            "file": p.name,
            "stem": p.stem,
            "name": name,
            "uuid": proj.get("uuid"),
            "components": d.get("component_count", 0),
            "holes": len(d.get("holes") or []),
        })
    return out


def _auto_desc(structure: dict) -> str:
    parts = []
    n_mh = len(structure.get("mounting_holes") or [])
    n_if = len(structure.get("interfaces") or [])
    cav = (structure.get("cavity") or {}).get("height_mm")
    if n_mh:
        parts.append(f"安装孔 {n_mh} 个")
    if n_if:
        parts.append(f"接口开孔 {n_if} 个")
    if cav is not None:
        parts.append(f"内腔 {cav}mm")
    return " · ".join(parts) or "结构参数"


def list_structures():
    """列出 cases/*/structure.json，并带上给界面卡片用的可读信息（title/kind/desc/expected）。"""
    out, meta_order = [], {}
    for p in sorted(CASES.glob("*/structure.json")):
        case = p.parent.name
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            d = {}
        meta = {}
        mp = p.parent / "ui_meta.json"
        if mp.is_file():
            try:
                meta = json.loads(mp.read_text(encoding="utf-8"))
            except Exception:
                meta = {}
        kind = meta.get("kind") if meta.get("kind") in ("real", "demo") else "real"
        meta_order[case] = meta.get("order", 9)
        board = d.get("board")
        if meta.get("desc"):
            desc = meta["desc"]
        elif meta.get("auto"):
            desc = f"{_auto_desc(d)}（STEP 自动识别草稿，假设见「查看选中方案的 JSON」）"
        else:
            desc = f"配套板卡：{board or '未指定'} · {_auto_desc(d)}"
        expected = meta.get("expected")
        exp_kind = meta.get("expected_kind")
        if not exp_kind and expected:
            exp_kind = "fail" if "不通过" in expected else ("ok" if "通过" in expected else None)
        out.append({
            "case": case,
            "title": meta.get("title") or d.get("name") or case,
            "kind": kind,
            "board": board,
            "desc": desc,
            "expected": expected,
            "expected_kind": exp_kind,
            "auto": bool(meta.get("auto")),
            "file": f"cases/{case}/structure.json",
        })
    out.sort(key=lambda x: (0 if x["kind"] == "real" else 1,
                                meta_order.get(x["case"], 9),
                                x["title"] if x["kind"] == "real" else x["case"]))
    return out


def _safe_out_dir(case: str, stem: str) -> Path:
    if not KEY_RE.match(case) or not KEY_RE.match(stem):
        raise ValueError("bad key")
    out = OUT / f"{case}__{stem}"
    out.mkdir(parents=True, exist_ok=True)
    return out


def _resolve_case(case: str) -> Path:
    p = CASES / case / "structure.json"
    if not KEY_RE.match(case) or not p.is_file():
        raise ValueError(f"unknown case: {case}")
    return p


def _resolve_board(stem: str) -> Path:
    p = DATA / f"{stem}.json"
    if not KEY_RE.match(stem) or not p.is_file():
        raise ValueError(f"unknown board: {stem}")
    return p


# ---------------------------------------------------------------- 跑检查

def _load_checks():
    """进程内加载 src/checks.py（判定逻辑只有一份：命令行版与 App 共用）。"""
    src_dir = str(ROOT / "src")
    if src_dir not in sys.path:
        sys.path.insert(0, src_dir)
    import checks as checks_mod
    return checks_mod


def run_check(board_stem: str, case: str) -> dict:
    board_p = _resolve_board(board_stem)
    struct_p = _resolve_case(case)
    out_dir = _safe_out_dir(case, board_stem)
    checks_mod = _load_checks()
    try:
        board = json.loads(board_p.read_text(encoding="utf-8"))
        structure = json.loads(struct_p.read_text(encoding="utf-8"))
        res = checks_mod.run_checks(board, structure)
        fixed, n_applied = checks_mod.apply_corrections(structure, res.get("corrections") or [])
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}
    res["corrections_applied_to_structure"] = n_applied
    (out_dir / "result.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    (out_dir / "corrections.json").write_text(json.dumps(res.get("corrections") or [], ensure_ascii=False, indent=1), encoding="utf-8")
    (out_dir / "structure_fixed.json").write_text(json.dumps(fixed, ensure_ascii=False, indent=1), encoding="utf-8")
    (out_dir / "report.md").write_text(checks_mod.render_report(res), encoding="utf-8")
    meta = res.get("meta") or {}
    tf = meta.get("transform") or {}
    corr = res.get("corrections") or []
    s = res.get("summary") or {}
    lines = [f"[{s.get('status')}] {meta.get('project')} / {meta.get('structure_name')}"]
    for key, label in (("mounting_holes", "安装孔对位"), ("interfaces", "接口遮挡"), ("height", "限高冲突")):
        d = s.get(key) or {}
        lines.append(f"  {label}: {d.get('status')}  PASS={d.get('PASS')} WARN={d.get('WARN')} FAIL={d.get('FAIL')} (共 {d.get('total')})")
    lines.append(f"  修正建议: {s.get('corrections')} 条（结构侧已应用 {n_applied} 条）")
    return {
        "ok": True,
        "key": f"{case}__{board_stem}",
        "board": board_stem,
        "case": case,
        "fixed": False,
        "board_name": (meta.get("project") or board_stem),
        "status": s.get("status"),
        "summary": s,
        "warnings": tf.get("warnings") or [],
        "alignment": {k: tf.get(k) for k in ("mirror_y", "rotate_deg", "translate_mm", "calibration")} if tf.get("applied") else None,
        "corrections": corr,
        "out_dir": str(out_dir.relative_to(ROOT)).replace("\\", "/"),
        "has_corrections": len(corr) > 0,
        "console": "\n".join(lines),
    }


def apply_and_recheck(board_stem: str, case: str) -> dict:
    """闭环：应用结构侧修正 → 复测 → 写 structure_fixed.json / report.md（不动原案例文件）。"""
    board_p = _resolve_board(board_stem)
    struct_p = _resolve_case(case)
    checks_mod = _load_checks()  # 判定逻辑与命令行版共用 src/checks.py

    board = json.loads(board_p.read_text(encoding="utf-8"))
    structure = json.loads(struct_p.read_text(encoding="utf-8"))
    r1 = checks_mod.run_checks(board, structure)
    corr1 = r1.get("corrections") or []
    fixed, applied = checks_mod.apply_corrections(structure, corr1)
    if applied == 0:
        if not corr1:
            raise ValueError("没有修正建议可应用（当前检查已通过）")
        raise ValueError("修正建议都在 PCB 侧（需在嘉立创EDA 里改板后重新提取），结构侧没有可自动应用的修正")
    r2 = checks_mod.run_checks(board, fixed)
    out_dir = _safe_out_dir(case, board_stem + "__fixed")
    (out_dir / "structure_fixed.json").write_text(json.dumps(fixed, ensure_ascii=False, indent=1), encoding="utf-8")
    (out_dir / "corrections.json").write_text(json.dumps(r2.get("corrections") or [], ensure_ascii=False, indent=1), encoding="utf-8")
    (out_dir / "result.json").write_text(json.dumps(r2, ensure_ascii=False, indent=1), encoding="utf-8")
    (out_dir / "report.md").write_text(checks_mod.render_report(r2), encoding="utf-8")
    meta = r2.get("meta") or {}
    tf = meta.get("transform") or {}
    s1 = (r1.get("summary") or {}).get("status")
    s2 = (r2.get("summary") or {}).get("status")
    corr2 = r2.get("corrections") or []
    return {
        "ok": True,
        "key": f"{case}__{board_stem}__fixed",
        "board": board_stem,
        "case": case,
        "fixed": True,
        "applied": applied,
        "before_status": s1,
        "board_name": meta.get("project") or board_stem,
        "status": s2,
        "summary": r2.get("summary"),
        "warnings": tf.get("warnings") or [],
        "alignment": {k: tf.get(k) for k in ("mirror_y", "rotate_deg", "translate_mm", "calibration")} if tf.get("applied") else None,
        "corrections": corr2,
        "has_corrections": len(corr2) > 0,
        "out_dir": str(out_dir.relative_to(ROOT)).replace("\\", "/"),
        "console": (f"已应用 {applied} 条结构侧修正（原案例 structure.json 未被修改；修正后的参数见 structure_fixed.json）\n"
                    f"复测：{s1} → {s2}；剩余修正 {len(corr2)} 条"),
    }


def generate_structure_from_step(step_path_raw: str, board_stem: str, title: str | None = None) -> dict:
    """页面入口：调用 src/step_to_structure.py 从外壳 STEP 生成结构参数草稿 → cases/<slug>/。"""
    raw = (step_path_raw or "").strip().strip('"').strip("'")
    if not raw:
        raise ValueError("请填外壳 STEP 文件的完整路径（例如 D:/嘉立创PCB step文件/外壳.step）")
    p = Path(raw)
    if not p.is_absolute():
        p = ROOT / p
    if not p.is_file():
        raise ValueError(f"找不到 STEP 文件：{raw}")
    if p.suffix.lower() not in (".step", ".stp"):
        raise ValueError("只支持 .step / .stp 文件")
    board_p = _resolve_board(board_stem)
    src_dir = str(ROOT / "src")
    if src_dir not in sys.path:
        sys.path.insert(0, src_dir)
    import step_to_structure as s2s

    try:
        res = s2s.generate(str(p), board_path=str(board_p))
    except ValueError as e:
        raise ValueError(f"STEP 识别失败：{e}")
    st = res["structure"]
    match = res.get("match") or {}

    # 同一份 STEP 重新生成 → 覆盖原方案（不重复建文件夹）；否则用 auto_<文件名> 起新名
    resolved = str(p.resolve())
    slug = None
    for mp in CASES.glob("*/ui_meta.json"):
        try:
            meta = json.loads(mp.read_text(encoding="utf-8"))
        except Exception:
            continue
        if meta.get("auto") and meta.get("step_path") == resolved:
            slug = mp.parent.name
            break
    if slug is None:
        stem = re.sub(r"[^A-Za-z0-9_]+", "_", p.stem).strip("_").lower() or "step"
        base = f"auto_{stem}"
        slug, k = base, 2
        while (CASES / slug).exists():
            slug = f"{base}_{k}"
            k += 1

    title = (title or "").strip() or f"外壳：{p.stem}（STEP 自动识别）"
    st["name"] = slug
    cdir = CASES / slug
    cdir.mkdir(parents=True, exist_ok=True)
    (cdir / "structure.json").write_text(json.dumps(st, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    n_mh = len(st.get("mounting_holes") or [])
    n_if = len(st.get("interfaces") or [])
    cav = (st.get("cavity") or {}).get("height_mm")
    desc = f"由 {p.name} 自动识别：安装孔 {n_mh} 个、接口 {n_if} 个、内腔 {cav}mm"
    if match.get("ambiguous"):
        desc += "；⚠ 朝向未自动确定，请看 auto_notes"
    elif match.get("how"):
        desc += "；已自动对齐（开窗↔连接器消歧）"
    meta = {"title": title, "kind": "real", "desc": desc, "expected": None, "expected_kind": None,
            "auto": True, "step_path": resolved}
    (cdir / "ui_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    n_asm = len(st.get("assumptions") or [])
    n_note = len(st.get("auto_notes") or [])
    msg = (f"已生成结构参数草稿「{title}」→ cases/{slug}/structure.json"
           f"（含 {n_asm} 条假设、{n_note} 条提醒，点「查看选中方案的 JSON」可核对）")
    return {"ok": True, "case": slug, "title": title, "message": msg,
            "assumptions": st.get("assumptions") or [], "auto_notes": st.get("auto_notes") or []}


def _extractor_python() -> str | None:
    """跑 easyeda_geom.py 用的 Python：源码运行时就是自己；打包 exe 时找本机 Python。"""
    if not getattr(sys, "frozen", False):
        return sys.executable
    cands = [os.environ.get("BMC_PYTHON") or "",
             str(Path.home() / ".workbuddy" / "binaries" / "python" / "versions" / "3.13.12" / "python.exe")]
    for c in cands:
        if c and Path(c).is_file():
            return c
    return shutil.which("python")


def refresh_board(stem: str) -> dict:
    board = _resolve_board(stem)
    d = json.loads(board.read_text(encoding="utf-8"))
    uuid = (d.get("project") or {}).get("uuid")
    if not uuid:
        return {"ok": False, "error": "该数据没有工程 UUID（可能是本地工程存档），无法用 EDA 刷新"}
    py = _extractor_python()
    if not py:
        return {"ok": False, "error": "「从 EDA 刷新」需要本机 Python + 源码脚本；当前是打包 exe 且没找到 Python——请改用 start_app.bat 启动后再刷新"}
    try:
        proc = subprocess.run(
            [py, str(EXTRACT), "--uuid", uuid, "--out", str(board)],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            cwd=str(ROOT), timeout=420)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "提取超时（420s）：请确认嘉立创EDA专业版已登录并空闲，再试一次"}
    if proc.returncode != 0:
        msg = (proc.stderr or proc.stdout or "").strip()[-1200:]
        return {"ok": False, "error": "提取失败：" + (msg or "未知错误") +
                "\n（提取需要嘉立创EDA专业版客户端已登录；未登录时数据接口会超时）"}
    return {"ok": True, "message": (proc.stdout or "").strip()[-500:]}


# ---------------------------------------------------------------- 迷你 Markdown 渲染

def _inline(s: str) -> str:
    s = html.escape(s)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    return s


def md_to_html(md: str) -> str:
    lines = md.splitlines()
    out, i = [], 0
    while i < len(lines):
        ln = lines[i]
        if not ln.strip():
            i += 1
            continue
        if ln.startswith("# "):
            out.append(f"<h1>{_inline(ln[2:])}</h1>")
        elif ln.startswith("## "):
            out.append(f"<h2>{_inline(ln[3:])}</h2>")
        elif ln.startswith("- "):
            out.append("<ul>")
            while i < len(lines) and lines[i].startswith("- "):
                out.append(f"<li>{_inline(lines[i][2:])}</li>")
                i += 1
            out.append("</ul>")
            continue
        elif ln.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(set(c) <= set("-: ") for c in cells):
                    rows.append(cells)
                i += 1
            if rows:
                out.append("<table><thead><tr>" + "".join(f"<th>{_inline(c)}</th>" for c in rows[0]) + "</tr></thead><tbody>")
                for r in rows[1:]:
                    out.append("<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in r) + "</tr>")
                out.append("</tbody></table>")
            continue
        else:
            out.append(f"<p>{_inline(ln)}</p>")
        i += 1
    return "\n".join(out)


REPORT_CSS = """
body{font-family:"Microsoft YaHei UI","Segoe UI",system-ui,sans-serif;background:#f5f7fb;color:#1c2333;margin:0;padding:28px}
.wrap{max-width:1080px;margin:0 auto;background:#fff;border-radius:14px;padding:28px 34px;box-shadow:0 2px 14px rgba(20,40,80,.08)}
h1{font-size:22px;margin:0 0 12px}
h2{font-size:16px;margin:26px 0 10px;padding-bottom:6px;border-bottom:1px solid #e5e9f0}
p,li{font-size:13.5px;line-height:1.75}
code{background:#eef2f8;padding:1px 5px;border-radius:4px;font-size:12.5px}
table{border-collapse:collapse;width:100%;margin:8px 0 4px;font-size:13px}
th,td{border:1px solid #dfe5ee;padding:6px 9px;text-align:left;vertical-align:top}
th{background:#f2f5fa;font-weight:600}
tr:nth-child(even) td{background:#fafbfd}
li{margin:4px 0}
.toolbar{margin-top:22px}
.toolbar a{color:#2563eb;text-decoration:none;margin-right:18px;font-size:13px}
"""


# ---------------------------------------------------------------- HTTP

class Handler(BaseHTTPRequestHandler):
    server_version = "board-mech-check-app/1.0"

    def log_message(self, fmt, *args):  # 静默，不往控制台刷
        pass

    # ---------- 工具 ----------
    def _send(self, code: int, body: bytes, ctype: str, extra_headers: dict | None = None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _read_json(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        try:
            return json.loads(self.rfile.read(n).decode("utf-8")) if n else {}
        except Exception:
            return {}

    # ---------- 路由 ----------
    def do_GET(self):
        u = urlparse(self.path)
        try:
            if u.path in ("/", "/index.html"):
                body = (UI / "index.html").read_bytes()
                self._send(200, body, "text/html; charset=utf-8")
            elif u.path == "/api/options":
                self._json({"boards": list_boards(), "structures": list_structures()})
            elif u.path == "/report":
                key = (parse_qs(u.query).get("key") or [""])[0]
                if not KEY_RE.match(key):
                    self._send(400, b"bad key", "text/plain; charset=utf-8"); return
                rp = OUT / key / "report.md"
                if not rp.is_file():
                    self._send(404, b"report not found", "text/plain; charset=utf-8"); return
                md = rp.read_text(encoding="utf-8")
                page = f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>检查报告 · {html.escape(key)}</title><style>{REPORT_CSS}</style></head><body><div class="wrap">
{md_to_html(md)}
<div class="toolbar"><a href="/">← 返回小 App</a>
<a href="/api/file?key={html.escape(key)}&name=result.json" target="_blank">result.json</a>
<a href="/api/file?key={html.escape(key)}&name=corrections.json" target="_blank">corrections.json</a></div>
</div></body></html>"""
                self._send(200, page.encode("utf-8"), "text/html; charset=utf-8")
            elif u.path == "/struct":
                case = (parse_qs(u.query).get("case") or [""])[0]
                if not KEY_RE.match(case):
                    self._send(400, b"bad case", "text/plain; charset=utf-8"); return
                sp = CASES / case / "structure.json"
                if not sp.is_file():
                    self._send(404, b"not found", "text/plain; charset=utf-8"); return
                txt = html.escape(sp.read_text(encoding="utf-8"))
                page = f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>结构参数 · {html.escape(case)}</title>
<style>body{{font-family:Consolas,'Microsoft YaHei UI',monospace;background:#f5f7fb;margin:0;padding:26px}}
pre{{max-width:1000px;margin:0 auto;background:#fff;border:1px solid #dfe5ee;border-radius:12px;padding:20px 24px;font-size:12.5px;line-height:1.65;white-space:pre-wrap;word-break:break-all}}
h1{{max-width:1000px;margin:0 auto 12px;font:600 18px 'Microsoft YaHei UI',sans-serif;color:#1c2333}}</style></head>
<body><h1>结构参数：{html.escape(case)}</h1><pre>{txt}</pre></body></html>"""
                self._send(200, page.encode("utf-8"), "text/html; charset=utf-8")
            elif u.path == "/api/file":
                q = parse_qs(u.query)
                key = (q.get("key") or [""])[0]
                name = (q.get("name") or [""])[0]
                if not KEY_RE.match(key) or name not in ALLOWED_FILES:
                    self._send(400, b"bad request", "text/plain; charset=utf-8"); return
                fp = OUT / key / name
                if not fp.is_file():
                    self._send(404, b"not found", "text/plain; charset=utf-8"); return
                self._send(200, fp.read_bytes(), "application/json; charset=utf-8")
            else:
                self._send(404, b"not found", "text/plain; charset=utf-8")
        except Exception as e:  # noqa: BLE001
            self._json({"ok": False, "error": f"{type(e).__name__}: {e}"}, 500)

    def do_POST(self):
        u = urlparse(self.path)
        body = self._read_json()
        try:
            if u.path == "/api/run":
                r = run_check(str(body.get("board") or ""), str(body.get("case") or ""))
                self._json(r, 200 if r.get("ok") else 400)
            elif u.path == "/api/apply":
                r = apply_and_recheck(str(body.get("board") or ""), str(body.get("case") or ""))
                self._json(r, 200 if r.get("ok") else 400)
            elif u.path == "/api/step_to_structure":
                r = generate_structure_from_step(str(body.get("step_path") or ""), str(body.get("board") or ""),
                                                 body.get("title"))
                self._json(r, 200 if r.get("ok") else 400)
            elif u.path == "/api/refresh":
                r = refresh_board(str(body.get("board") or ""))
                self._json(r, 200 if r.get("ok") else 400)
            elif u.path == "/api/quit":
                self._json({"ok": True})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
            else:
                self._send(404, b"not found", "text/plain; charset=utf-8")
        except ValueError as e:
            self._json({"ok": False, "error": str(e)}, 400)
        except Exception as e:  # noqa: BLE001
            self._json({"ok": False, "error": f"{type(e).__name__}: {e}"}, 500)


def make_server(port: int = 0) -> ThreadingHTTPServer:
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    return srv


def main():
    OUT.mkdir(exist_ok=True)
    srv = make_server(0)
    port = srv.server_address[1]
    url = f"http://127.0.0.1:{port}/"
    try:
        (UI / ".port").write_text(str(port), encoding="utf-8")
    except Exception:
        pass
    if not os.environ.get("BMC_NO_BROWSER"):
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    finally:
        try:
            (UI / ".port").unlink(missing_ok=True)
        except Exception:
            pass


if __name__ == "__main__":
    try:
        main()
    except Exception:
        err = traceback.format_exc()
        try:
            (UI / "server_err.log").write_text(err, encoding="utf-8")
        except Exception:
            pass
        raise
