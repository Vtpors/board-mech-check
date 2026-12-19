"""孔/紧固件规格与公差表（纯数据，供 checks.py 使用）。

数值来源（均为公开标准/厂商数据，逐条注明）：
  - ISO 273 间隙孔：fine(close)/medium(normal)/coarse(loose) 三档，孔公差 H12/H13/H14；
    下表取常用公制 M2–M6。例：M3 = 3.2(3.20~3.32) / 3.4(3.40~3.58) / 3.6(3.60~3.90) mm。
  - ISO 286 IT 公差（用于把 ISO 273 标称转成上偏差）：>1~3mm: IT12=0.10/IT13=0.14/IT14=0.25；
    >3~6mm: IT12=0.12/IT13=0.18/IT14=0.30（H 孔，下偏差 0）。
  - 嘉立创制造工艺要求（jlc.com/portal/q7i35541.html 等）：
      机器钻孔公差 +0.13 / -0.08 mm（有铜孔）；
      无铜槽孔/锣孔 ±0.20 mm（精锣 ±0.10 mm）；有铜槽孔 +0.13 / -0.08 mm。
    这里按"孔"的加工方式归类：无铜安装孔走锣 → npth_rout / npth_precision_rout；
    有铜焊盘钻孔 → pth_drill。
  - PEM SMTSO-M3 贴片螺母规格：板孔 Ø4.22 (+0.08) mm，最小焊盘 Ø6.2 mm。
    （孔径比螺柱定位台大 0.08，径向浮隙取 0.04mm）
  - 热熔螺母 M3（塑料柱内）：柱孔 Ø4.0~4.4 mm、盲孔深 L+1 mm、最小壁厚 1.3~1.6 mm
    （CNC Kitchen / ruthex / PEM IUTB 表，各厂略有差异，以所选螺母规格书为准）。
"""
from __future__ import annotations

# 公制螺钉大径（mm）——外螺纹 6g 的最大大径按公称值保守取
SCREW_MAJOR = {"M2": 2.0, "M2.5": 2.5, "M3": 3.0, "M4": 4.0, "M5": 5.0, "M6": 6.0}

# ISO 273 间隙孔"标称（下限）"直径 mm
ISO273 = {
    "M2":   {"close": 2.2, "normal": 2.4, "loose": 2.6},
    "M2.5": {"close": 2.7, "normal": 2.9, "loose": 3.1},
    "M3":   {"close": 3.2, "normal": 3.4, "loose": 3.6},
    "M4":   {"close": 4.3, "normal": 4.5, "loose": 4.8},
    "M5":   {"close": 5.3, "normal": 5.5, "loose": 5.8},
    "M6":   {"close": 6.4, "normal": 6.6, "loose": 7.0},
}

# ISO 286 H 孔上偏差（mm）；与 ISO273 档位一一对应（close=H12, normal=H13, loose=H14）
ISO286_H_TOL = {
    "M2":   {"close": 0.10, "normal": 0.14, "loose": 0.25},
    "M2.5": {"close": 0.10, "normal": 0.14, "loose": 0.25},
    "M3":   {"close": 0.12, "normal": 0.18, "loose": 0.30},
    "M4":   {"close": 0.12, "normal": 0.18, "loose": 0.30},
    "M5":   {"close": 0.12, "normal": 0.18, "loose": 0.30},
    "M6":   {"close": 0.12, "normal": 0.18, "loose": 0.30},
}

# 加工工艺公差：设计值 → 实物尺寸 min/max 的偏移（mm）
FAB_PROCESS = {
    "npth_rout":           {"lo": -0.20, "hi": +0.20, "desc": "无铜锣孔（普锣）±0.20"},
    "npth_precision_rout": {"lo": -0.10, "hi": +0.10, "desc": "无铜精锣 ±0.10"},
    "pth_drill":           {"lo": -0.08, "hi": +0.13, "desc": "有铜钻孔 +0.13/-0.08"},
}

# 贴片螺母（SMT nut）：板孔直径范围 [hole_mm, hole_mm + tol_plus]，径向浮隙 float_mm
SMT_NUTS = {
    "SMTSO-M3": {"hole_mm": 4.22, "tol_plus": 0.08, "float_mm": 0.04, "min_pad_mm": 6.2,
                 "source": "PEM SMTSO-M3 规格书"},
}

# 热熔螺母（结构侧塑料柱，不用于 PCB 孔径判定，仅作建议提示）
HEATSET_INSERTS = {
    "M3": {"structure_hole_mm": [4.0, 4.4], "min_wall_mm": [1.3, 1.6],
           "note": "塑料柱热熔螺母 M3：柱孔 Ø4.0~4.4、盲孔深 L+1、最小壁厚 1.3~1.6（以螺母规格书为准）"},
}


def iso273_range(screw: str, fit: str) -> tuple[float, float]:
    """ISO 273 某螺钉某档位的允许孔径区间（标称 ~ 标称+IT 公差）。"""
    loose_lo = ISO273[screw][fit]
    return loose_lo, round(loose_lo + ISO286_H_TOL[screw][fit], 4)


def default_fab(plated: bool | None) -> str:
    """按金属化与否给默认加工工艺：有铜→钻孔，无铜→锣孔。"""
    return "pth_drill" if plated else "npth_rout"
