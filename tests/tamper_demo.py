"""自动“改坏一个数”演示：把 case4 的外壳开窗故意挪 6.65mm，验证检查器能抓到并给出修正。

对应《独立验收》第 4 步（无需手工改文件）。退出码 0 = 抓到了；1 = 没抓到（异常）。
"""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STRUCT = ROOT / "cases" / "case4_enclosure_step" / "structure.json"
BOARD = ROOT / "data" / "geom_firstboard.json"


def main():
    tmp = Path(tempfile.mkdtemp(prefix="bmc_tamper_"))
    try:
        st = json.loads(STRUCT.read_text(encoding="utf-8"))
        op = st["interfaces"][0]["opening"]
        old_cy = op["cy_mm"]
        op["cy_mm"] = 60.0  # 原值 53.35 → 故意挪 6.65mm（接口会被壳壁挡住）
        sp = tmp / "structure_test.json"
        sp.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")
        out = tmp / "out"
        r = subprocess.run(
            [sys.executable, str(ROOT / "src" / "checks.py"),
             "--board", str(BOARD), "--structure", str(sp), "--out-dir", str(out)],
            capture_output=True, text=True, encoding="utf-8", errors="replace")
        res = json.loads((out / "result.json").read_text(encoding="utf-8"))
        itf = res["summary"]["interfaces"]["status"]
        overall = res["summary"]["status"]
        corr = [c for c in res.get("corrections") or [] if str(c.get("path", "")).startswith("interfaces")]
        print(f"篡改：开窗 cy_mm {old_cy} -> 60.0（故意挪 6.65mm）")
        print(f"结果：总评 {overall} | 接口遮挡 {itf} | 接口类修正 {len(corr)} 条")
        for c in corr[:2]:
            print(f"  修正：{c.get('path')} -> {c.get('set')}")
        ok = (itf == "FAIL" and len(corr) >= 1)
        print("[OK] 检查器抓到了改坏的开窗并给出修正" if ok else "[FAIL] 没抓到，异常！")
        return 0 if ok else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
