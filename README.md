# board-mech-check

> 参赛作品：**板卡与结构协同检查助手** · 赛道：工具生态赛道
> #嘉立创EDA AI生态热身赛

板卡 ↔ 结构协同检查助手 — **几何提取层**（第一步）。

## 这是什么

用嘉立创EDA专业版自带 CLI（`lceda-pro`）从云端工程提取板卡几何，供后续「三类检查」使用：

- 板框（BoardOutline 层折线 → 矩形 / 圆角矩形 / 圆 / 多边形）
- 孔（焊盘钻孔 + 12 层 Fill 里的圆孔 —— 比如 M3 挖槽）
- 器件（位号 / 封装 / 坐标 / 旋转 / 图层）
- **器件高度**（用官方「高度规则 + DRC」当测量仪；LCSC 属性兜底）

## 文件

| 路径 | 说明 |
|---|---|
| `src/geometry.py` | 几何内核：Polygon / Circle / Ellipse / RoundedRect + EasyEDA 源数组解析 |
| `src/easyeda_geom.py` | 驱动器：开 CLI 会话 → 采集 → 后处理 → 输出 JSON |
| `src/collect_geom.js` | 被驱动程序通过 `invoke` 调用的采集脚本 |
| `src/list_projects.js` | 列出账号下云端工程 |
| `data/geom_*.json` | 三块真实板卡的提取结果（回归基准） |
| `tests/test_geometry.py` | 几何内核单元测试（纯 Python） |
| `tests/verify_boards.py` | 三块板离线回归 |

## 用法

```bash
# 列出云端工程
python src/easyeda_geom.py --list

# 提取某块板（UUID 或名称）
python src/easyeda_geom.py --uuid 13fe61c71d8f4f12a8abf819ee10a25c --out data/geom_555.json
python src/easyeda_geom.py --name 底盘PCB --out data/geom_chassis.json

# 测试
python tests/test_geometry.py
python tests/verify_boards.py
```

环境：Windows、嘉立创EDA专业版 4.1.128、已登录（云端工程）。`LCEDA_PRO_EXE` 可覆盖可执行文件路径。

## 回归基准（当前）

| 板子 | 器件 | 高度覆盖 | 板框 (mm) | 孔 |
|---|---|---|---|---|
| 555呼吸灯板 | 22 | 22/22 | 43.18 × 38.10 | — |
| 我的第一块电路板 | 5 | 5/5 | 100 × 100 | 4 × Ø3.2（(4.65,-4.65) 等四角） |
| 底盘PCB | 55 | 55/55 | 185 × 190（+65×65 挖空） | —（接口 17 个） |
