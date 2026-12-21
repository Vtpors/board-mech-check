"""小 App 后端 API 冒烟测试（不起浏览器、不依赖 EDA；会写 app_out/，不污染 cases/）。"""
import json
import sys
import threading
import urllib.request
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "ui"))
import server  # noqa: E402

passed = 0
failed = []


def ok(cond, name, extra=""):
    global passed
    if cond:
        passed += 1
        print(f"  ok  {name}")
    else:
        failed.append(name)
        print(f"  FAIL {name}  {extra}")


def req(base, path, data=None):
    url = base + path
    if data is None:
        try:
            r = urllib.request.urlopen(url, timeout=120)
            return r.status, r.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8")
    body = json.dumps(data).encode("utf-8")
    rq = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    try:
        r = urllib.request.urlopen(rq, timeout=120)
        return r.status, r.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8")


def main():
    srv = server.make_server(0)
    port = srv.server_address[1]
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    base = f"http://127.0.0.1:{port}"
    try:
        st, html = req(base, "/")
        ok(st == 200 and "板卡与结构协同检查助手" in html, "GET / 返回页面")

        st, raw = req(base, "/api/options")
        opt = json.loads(raw)
        stems = [b["stem"] for b in opt.get("boards", [])]
        cases = [s["case"] for s in opt.get("structures", [])]
        ok("geom_firstboard" in stems and "geom_chassis" in stems, "options 列出板卡数据", stems)
        ok("case4_enclosure_step" in cases and "case1_normal_firstboard" in cases, "options 列出结构参数", cases)

        # case4：真实外壳 → 应 PASS，且带对称孔位提醒
        st, raw = req(base, "/api/run", {"board": "geom_firstboard", "case": "case4_enclosure_step"})
        r = json.loads(raw)
        ok(st == 200 and r.get("ok") and r.get("status") == "PASS", "run: case4 → PASS", r.get("error") or r.get("status"))
        ok(r["summary"]["mounting_holes"]["PASS"] == 4 and r["summary"]["interfaces"]["PASS"] == 1
           and r["summary"]["height"]["PASS"] == 5, "run: case4 三项 4/1/5", r.get("summary"))
        ok(bool(r.get("warnings")), "run: case4 带坐标系提醒（对称孔位）", r.get("warnings"))
        key = r.get("key")
        ok(key == "case4_enclosure_step__geom_firstboard", "run: 返回 key", key)

        st, page = req(base, f"/report?key={key}")
        ok(st == 200 and "总评" in page and "<table>" in page, "report 渲染为 HTML（含表格）")

        st, raw = req(base, f"/api/file?key={key}&name=corrections.json")
        ok(st == 200 and json.loads(raw) == [], "file: case4 corrections.json = []")

        st, raw = req(base, "/api/run", {"board": "geom_firstboard", "case": "case2_hole_offset_2mm"})
        r2 = json.loads(raw)
        ok(st == 200 and r2.get("status") == "FAIL" and len(r2.get("corrections") or []) == 1,
           "run: case2 → FAIL + 1 条修正", r2.get("status"))
        ok(any(c.get("path") == "mounting_holes[H2]" for c in r2.get("corrections") or []),
           "run: case2 修正定位到 H2")

        st, page = req(base, "/struct?case=case4_enclosure_step")
        ok(st == 200 and "mounting_holes" in page, "struct: 展示结构参数")

        # ---- /api/apply：应用结构侧修正并复测（闭环：检查 → 修正 → 复测） ----
        st, raw = req(base, "/api/apply", {"board": "geom_firstboard", "case": "case2_hole_offset_2mm"})
        a2 = json.loads(raw)
        ok(st == 200 and a2.get("ok") and a2.get("applied") == 1 and a2.get("fixed") is True
           and a2.get("before_status") == "FAIL" and a2.get("status") == "PASS",
           "apply: case2 FAIL → 应用 1 条修正 → 复测 PASS", a2.get("error") or a2.get("status"))
        ok(a2["summary"]["mounting_holes"]["PASS"] == 4 and a2["summary"]["height"]["PASS"] == 5,
           "apply: case2 复测 4/4 孔、5/5 限高", a2.get("summary"))
        k2 = a2.get("key")
        ok(k2 == "case2_hole_offset_2mm__geom_firstboard__fixed", "apply: key 带 __fixed", k2)
        st, raw = req(base, f"/api/file?key={k2}&name=structure_fixed.json")
        fx = json.loads(raw)
        h2 = next(m for m in fx["mounting_holes"] if m["id"] == "H2")
        ok(st == 200 and abs(h2["x_mm"] - 4.65) < 1e-6, "apply: structure_fixed.json 里 H2 已改为 x=4.65", h2)
        st, page = req(base, f"/report?key={k2}")
        ok(st == 200 and "总评" in page and "通过" in page, "apply: 修正后的报告可查看")

        st, raw = req(base, "/api/apply", {"board": "geom_chassis", "case": "case3_cover_height_chassis"})
        a3 = json.loads(raw)
        s3 = a3.get("summary") or {}
        ok(st == 200 and a3.get("status") == "WARN" and a3.get("applied") == 2
           and all(s3[k]["FAIL"] == 0 for k in ("mounting_holes", "interfaces", "height")),
           "apply: case3 FAIL → 应用 2 条 → 复测 WARN（零 FAIL，余量 0.1 提醒）", a3.get("status"))

        st, raw = req(base, "/api/apply", {"board": "geom_firstboard", "case": "case4_enclosure_step"})
        ok(st == 400 and "没有修正建议" in raw, "apply: case4 无修正 → 400")
        st, raw = req(base, "/api/apply", {"board": "geom_firstboard", "case": "nope"})
        ok(st == 400, "apply: 未知 case → 400")

        st, raw = req(base, "/api/run", {"board": "geom_firstboard", "case": "no_such_case"})
        ok(st == 400 and json.loads(raw).get("ok") is False, "run: 未知 case → 400")
        st, raw = req(base, "/api/file?key=../x&name=result.json")
        ok(st == 400, "file: 拒绝路径穿越 key")
    finally:
        srv.shutdown()
        srv.server_close()

    print()
    print(f"{passed}/{passed + len(failed)} 通过")
    sys.exit(0 if not failed else 1)


if __name__ == "__main__":
    main()
