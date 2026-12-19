#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一键跑 3 个案例并和预期结果比对（不依赖 EDA）。

跑法：
    python tests/run_cases.py

每个案例会重新调用 src/checks.py，把 report.md / result.json / corrections.json /
structure_fixed.json 写到 cases/<case>/out/，再读 expected.json 逐项校验。
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CASES = ROOT / "cases"
CHECKS = ROOT / "src" / "checks.py"


def main() -> int:
    failures = []
    n = 0
    case_dirs = sorted(p for p in CASES.iterdir() if p.is_dir() and (p / "expected.json").exists())
    for cdir in case_dirs:
        name = cdir.name
        exp = json.loads((cdir / "expected.json").read_text(encoding="utf-8"))
        board = ROOT / exp["board"]
        out_dir = cdir / "out"
        print(f"== {name} ==")
        p = subprocess.run([sys.executable, str(CHECKS), "--board", str(board),
                            "--structure", str(cdir / "structure.json"),
                            "--out-dir", str(out_dir), "--quiet"],
                           capture_output=True, text=True, cwd=str(ROOT))
        n += 1
        ok = p.returncode == exp.get("exit_code", 0)
        print(("  ok  " if ok else " FAIL ") + f"退出码 {p.returncode}（预期 {exp.get('exit_code')}）")
        if not ok:
            failures.append(f"{name}: 退出码 {p.returncode}, stderr={p.stderr[:300]}")
            continue

        result = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
        s = result["summary"]

        n += 1
        ok = s["status"] == exp.get("summary_status")
        print(("  ok  " if ok else " FAIL ") + f"总评 {s['status']}（预期 {exp.get('summary_status')}）")
        if not ok:
            failures.append(f"{name}: 总评 {s['status']} != {exp.get('summary_status')}")

        for key, want in (exp.get("checks") or {}).items():
            n += 1
            got = s[key]["status"]
            ok = got == want
            print(("  ok  " if ok else " FAIL ") + f"{key} = {got}（预期 {want}）")
            if not ok:
                failures.append(f"{name}: {key} {got} != {want}")

        fail_ids = sorted(i.get("id") for i in result["mounting_holes"]["items"] if i.get("status") == "FAIL")
        n += 1
        ok = fail_ids == sorted(exp.get("mounting_fail_ids") or [])
        print(("  ok  " if ok else " FAIL ") + f"安装孔 FAIL 项 {fail_ids}（预期 {sorted(exp.get('mounting_fail_ids') or [])}）")
        if not ok:
            failures.append(f"{name}: 安装孔 FAIL {fail_ids}")

        fail_ids = sorted(i.get("id") for i in result["interfaces"]["items"] if i.get("status") == "FAIL")
        n += 1
        ok = fail_ids == sorted(exp.get("interface_fail_ids") or [])
        print(("  ok  " if ok else " FAIL ") + f"接口 FAIL 项 {fail_ids}（预期 {sorted(exp.get('interface_fail_ids') or [])}）")
        if not ok:
            failures.append(f"{name}: 接口 FAIL {fail_ids}")

        hfail = sorted(i["designator"] for i in result["height"]["items"] if i["status"] == "FAIL")
        n += 1
        ok = hfail == sorted(exp.get("height_fail_designators") or [])
        print(("  ok  " if ok else " FAIL ") + f"限高 FAIL 器件 {hfail}（预期 {sorted(exp.get('height_fail_designators') or [])}）")
        if not ok:
            failures.append(f"{name}: 限高 FAIL {hfail}")

        corr = result["corrections"]
        paths = [c.get("path") for c in corr]
        for want in exp.get("correction_paths_contains") or []:
            n += 1
            ok = any(want in (p or "") for p in paths)
            print(("  ok  " if ok else " FAIL ") + f"修正包含路径 {want}")
            if not ok:
                failures.append(f"{name}: 缺修正路径 {want}")

        for cm in exp.get("correction_matches") or []:
            n += 1
            found = False
            for c in corr:
                if c.get("path") == cm.get("path") and all(
                        abs(float(c.get("set", {}).get(k, "nan")) - float(v)) < 1e-6
                        for k, v in (cm.get("set") or {}).items()):
                    found = True
                    break
            print(("  ok  " if found else " FAIL ") + f"修正值匹配 {cm}")
            if not found:
                failures.append(f"{name}: 修正值不匹配 {cm}")

        # 产物文件齐全
        for f in ("report.md", "result.json", "corrections.json", "structure_fixed.json"):
            n += 1
            ok = (out_dir / f).exists()
            if not ok:
                print(f" FAIL 缺少产物 {name}/out/{f}")
                failures.append(f"{name}: 缺 {f}")

    print()
    print(f"{n - len(failures)}/{n} 通过")
    if failures:
        print("FAILED:", failures)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
