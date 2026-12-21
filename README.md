# board-mech-check

> 参赛作品：**板卡与结构协同检查助手** · 赛道：工具生态赛道
> #嘉立创EDA AI生态热身赛

把嘉立创EDA 板卡几何与结构件参数放到**同一坐标系**，自动检查三类问题：
**① 安装孔对位　② 接口遮挡　③ 限高冲突**，并输出检查报告与可回填的修正参数。

## 功能

1. **几何提取层（板卡侧）**（需嘉立创EDA专业版 + 登录）：用 `lceda-pro` 内置 CLI 从云端工程提取
   - 板框（BoardOutline 层折线 → 矩形/圆角矩形/圆/多边形）
   - **统一孔表**：焊盘钻孔（`ROUND` 圆孔 / `SLOT` 槽孔 / `RECT` 方孔 / `ROUND_RECT` 圆角方孔）
     ＋ MULTI 多层（第 12 层）Fill 圆（非金属化挖槽，如 M3 安装孔），带金属化/位号/角度/网络
   - 器件（位号/封装/坐标/旋转/图层）、**焊盘包围盒**（接口遮挡检查用）
   - **器件高度**：把官方「高度规则」DRC 临时调成 0.01mm → 违规文本给出每颗器件真实高度 → 立即恢复规则；
     未报的用 LCSC 属性（`Height - Seated (Max)` / `Insulation Height`）兜底
1b. **结构侧自动识别（STEP → structure.json 草稿）**：`src/step_to_structure.py`（纯文本解析，不需要 CAD 库）
   - 识别外壳的螺柱（柱外径/柱孔/柱顶 z）、底板内表面、内腔 XY、顶盖或口沿 z、侧壁开窗（含圆角）
   - 给了板卡几何时：按 8 种朝向（mirror_y × 0/90/180/270）自动匹配螺柱孔↔板卡安装孔，
     再算平移；孔位对称时用「开窗所在墙面正对连接器 + 窗中心↔连接器中心」消歧；自动生成 `transform` 与 `interfaces` 开孔
   - 所有假设（板厚、工艺、位置公差、开口外壳等）写进 `assumptions` / `auto_notes`——输出是草稿，请人工核对
2. **三类检查**（纯 Python，不需要 EDA 也能跑）：
   - 安装孔对位：按 ISO 273 档位 + 嘉立创工艺公差 + 结构位置公差算「容许中心偏移」；
     支持圆孔/槽孔、螺钉穿孔/贴片螺母/热熔螺母/自定义配合
   - 接口遮挡：连接器焊盘包围盒 vs 结构开孔（覆盖/越界量/余量）
   - 限高冲突：器件高度 vs 内腔净高（可分区限高）
3. **输出**：`report.md`（中文报告）、`result.json`、`corrections.json`（逐条修正）、
   `structure_fixed.json`（结构侧修正已应用，可直接给 Fusion 参数化结构件回填）

## 文件

| 路径 | 说明 |
|---|---|
| `src/geometry.py` | 几何内核：Polygon / Circle / Ellipse / RoundedRect + EasyEDA 源数组解析 |
| `src/easyeda_geom.py` | 驱动器：开 CLI 会话 → 采集 → 归一化为 mm → 输出 JSON |
| `src/collect_geom.js` | 注入 EDA 进程执行的采集脚本（器件/焊盘/孔/Fill/板框/高度） |
| `src/list_projects.js` | 列出账号下云端工程 |
| `src/specs.py` | 规格与公差表（ISO 273 / ISO 286 / 嘉立创工艺 / SMTSO / 热熔螺母），逐条注明来源 |
| `src/checks.py` | 三类检查 + 报告 + 修正参数 |
| `src/step_measure.py` | STEP 测量简版（解析几何：平面/圆柱/圆/点 → 包围盒、孔/柱、窗口边界，纯文本解析） |
| `src/step_to_structure.py` | **结构侧自动化**：外壳 STEP → `structure.json` 草稿（螺柱/开窗/内腔识别 + 自动对齐 + 接口开孔生成） |
| `data/geom_*.json` | 三块云端板 + 本地空板的提取结果（回归基准） |
| `cases/` | 4 个案例：结构参数 `structure.json`、预期 `expected.json`、输出 `out/`；case4 含真实外壳 STEP |
| `cases/ASSUMPTIONS.md` | **案例假设清单**：哪些是实测、哪些是夹具/假设（必读） |
| `cases/<case>/ui_meta.json` | 界面卡片用的中文名/分组（real·demo）/说明/预期（不影响检查；缺省时自动生成） |
| `ui/index.html` | 小 App 前端：本地网页（下拉选板卡/结构 → 开始检查 → 显示总评/三类/修正；纯离线、无 CDN） |
| `ui/server.py` | 小 App 后端：Python 标准库 `http.server`（接口：options / run / refresh / report / struct / quit） |
| `start_app.bat` | **双击启动小 App（源码方式）**（pythonw 起服务 + 自动开浏览器；用本机 Python） |
| `板卡检查助手.exe` | **双击启动小 App（免 Python，推荐）**：PyInstaller `--onefile --noconsole` 打包 `ui/server.py`，约 9MB，**内置 Python 3.13 运行时**；仍需同目录的 `data/ cases/ ui/ src/`（整个文件夹一起用） |
| `build_exe.bat` | 改了代码后重新打包 `板卡检查助手.exe`（PyInstaller，首次需联网装 pyinstaller） |
| `tests/` | 几何单测、板卡回归、检查单元测试、四案例回归、App API 冒烟、篡改演示 |
| `verify.bat` | Windows 一键验收：用真 Python 跑全部测试 + 自动“改坏一个数看能否抓出” |
| `push_retry.bat` | 推送被梯子/代理挡时双击重试（失败自动重试 6 次，每次隔 5 秒） |
| `docs/使用说明.md` | **使用说明（首次接触 / 考官视角）**：30 秒看懂、3 分钟走查路线、读结果、FAQ、速查卡 |
| `docs/验收表.md` | 目标 → 状态 → 验证方式 → 证据 |

## 小 App（双击即用，日常推荐）

> 第一次用 / 想按「考官走查」顺序看：直接读 **[docs/使用说明.md](docs/使用说明.md)**（3 分钟走查路线 + FAQ + 速查卡）。

打开方式二选一：**双击 `板卡检查助手.exe`**（推荐，已内置 Python，免安装；桌面快捷方式「板卡检查助手」也可）或双击 `start_app.bat`（源码方式，用本机 Python）→ 浏览器自动打开「板卡与结构协同检查助手」页面：

1. ① 板卡数据下拉选板（默认 `我的第一块电路板`）；② **结构方案是卡片单选**，分两组：**真实方案**（默认 `真实外壳（Fusion STEP）`，以及你在页面里用 STEP 生成的方案）和**演示夹具**（`演示·正常夹具` / `演示·孔偏 2mm` / `演示·开窗遮挡+超高`）。卡片上写明中文名、真实/演示标签、配套板卡、一句话说明、预期结果。**点与当前板卡配套的卡片 → 直接选中并检查**；点别的板子的卡片**不会自己切板卡**，会先出现确认条（「切换板卡并检查 / 取消」）；当前板卡没有配套方案（如空板存档「我的第一块PCB」或 555 呼吸灯板）时卡片变灰标「非当前板卡」并给黄色提示，不硬跑出误导结果
2. 点 **「开始检查」**（换板卡、点卡片也都会自动跑）→ 显示 `总评：通过/注意/不通过`、三类检查卡、修正建议、坐标系提醒
3. 若总评 **不通过**（出现修正建议）：点 **「应用 N 条修正并复测」** → 自动应用**结构侧**修正并重新检查，
   页面直接显示修正后的总评（原案例文件不会被改；可点「修正后的结构参数 JSON」查看回填值）
4. **「＋ 用外壳 STEP 生成结构方案」**：粘贴 `.step` 文件路径 → 选配套板卡 →（可选）填显示名称 →「生成结构方案」；自动识别草稿出现在「真实方案」里并立刻检查
5. **「查看选中方案的 JSON」** 看 structure.json 原文；**「查看完整报告」** 看排版好的报告；**「从 EDA 刷新」** 重新从嘉立创EDA 提取（需客户端已登录）
6. 用完点页面底部 **「退出服务」**

原理：`板卡检查助手.exe` / `start_app.bat` 在 `127.0.0.1` 随机端口起一个本地服务（`ui/server.py`），
页面只是壳，判定逻辑仍是 `src/checks.py`；数据不出本机，不需要联网，不需要额外安装任何包。

> exe 是**免 Python 启动器**（不是可单独拷走的绿色版）：它要读同目录的 `data/ cases/ ui/ src/`，
> 要换机器请把整个 `board-mech-check` 文件夹一起拷；exe 模式下「从 EDA 刷新」需要本机有 Python（没找到就用 `start_app.bat` 启动）。

## 一键验收（Windows，不用敲命令）

双击仓库根目录的 **`verify.bat`**（或在黑框里输入 `verify.bat` 回车）。它会：
跑完全部 7 项（20/39/51/53/35/44 全过 + 篡改演示）→ 自动把 case4 的外壳开窗故意挪 6.65mm 验证「接口遮挡 FAIL + 修正」能抓到 → 打开 `cases/case4_enclosure_step/out/report.md`。

> 为什么不用直接敲 `python`：若你的 cmd 里 `python` 指向 Windows 应用商店的占位程序（执行后什么都不输出），
> 就是没找到真 Python。`verify.bat` 里写死了本机 WorkBuddy 自带 Python 的路径（`%USERPROFILE%\.workbuddy\binaries\python\versions\3.13.12\python.exe`），
> 换机器/换路径时改这一行即可。

## 快速开始

环境：Windows、Python 3.10+、嘉立创EDA专业版 4.1.128（**先登录客户端**）、已安装 `easyeda-cli` skill。
`LCEDA_PRO_EXE` 可覆盖 `lceda-pro.exe` 路径。

```bash
# 0) 列出账号下云端工程（顺带确认登录/CLI 正常；未登录时记得先在客户端登录）
python src/easyeda_geom.py --list

# 1) 提取板卡几何（--name 也可按名称模糊匹配）
python src/easyeda_geom.py --name 底盘PCB --out data/geom_chassis.json

# 1b) 本地文件夹化工程（.eprj3）：给 .eprj3 索引文件路径，全在线模式下也可用
python src/easyeda_geom.py --path "D:/EDA 嘉立创/我的第一块PCB/我的第一块PCB.eprj3" --out data/geom_local.json

# 1c) 从外壳 STEP 自动生成结构参数草稿（给了 --board 才能自动对齐 + 生成接口开孔；参数 --help 有板厚/工艺/公差选项）
python src/step_to_structure.py cases/case4_enclosure_step/enclosure.step \
       --board data/geom_firstboard.json -o cases/case4_enclosure_step/structure_auto.json

# 2) 跑检查：板卡几何 + 结构参数 → 报告 + 修正参数
python src/checks.py --board data/geom_firstboard.json \
                     --structure cases/case1_normal_firstboard/structure.json \
                     --out-dir cases/case1_normal_firstboard/out

# 3) 全部测试（不依赖 EDA）
python tests/test_geometry.py       # 20/20
python tests/verify_boards.py       # 39/39
python tests/test_checks_unit.py    # 51/51
python tests/run_cases.py           # 53/53（重跑 4 个案例并与预期比对）
python tests/test_app_api.py        # 35/35（小 App 后端接口：options/run/apply/step_to_structure/report/struct/file）
python tests/test_step_to_structure.py  # 44/44（STEP→结构参数草稿→检查 闭环）
```

量 STEP 外壳：
```bash
python src/step_measure.py cases/case4_enclosure_step/enclosure.step
```

退出码：`0` 表示全部通过（PASS/WARN），`2` 表示存在 FAIL。

## 结构参数 `structure.json`

结构侧只需给**三类信息**（坐标与 PCB 同一坐标系，单位 mm；原点=板框左上，X 向右，Y 向下为负）：

```json
{
  "name": "case1_normal_firstboard",
  "coordinate_note": "结构件与 PCB 坐标系一致，单位 mm；内腔高度从板面起算",
  "warn_margin_mm": 0.03,
  "cavity": { "height_mm": 6.0, "warn_margin_mm": 0.5,
              "zones": [ { "id": "Z1", "rect_mm": [xmin, ymin, xmax, ymax], "max_height_mm": 4.0 } ] },
  "mounting_holes": [
    { "id": "H1", "x_mm": 4.65, "y_mm": -4.65,
      "mate": { "type": "screw_clearance", "screw": "M3", "fit": "close" },
      "fab": "npth_precision_rout", "pos_tol_mm": 0.0, "match_radius_mm": 5.0 }
  ],
  "interfaces": [
    { "id": "IF1", "designator": "USB1",
      "opening": { "cx_mm": 94.95, "cy_mm": -48.13, "w_mm": 8.0, "h_mm": 10.0 },
      "align_tol_mm": 0.5, "clearance_warn_mm": 0.3, "clearance_mm": 0.5 }
  ]
}
```

- `mate.type`：`screw_clearance`（螺钉穿板，`screw`=M2/M2.5/M3/M4/M5/M6，`fit`=close/normal/loose）、
  `smt_nut`（板载贴片螺母，`part`="SMTSO-M3"）、`heatset_insert`（塑料柱热熔螺母，PCB 侧按螺钉过孔）、
  `custom`（`hole_min_mm` / `hole_max_mm` / `center_float_mm`）
- `fab`：`npth_rout` 无铜普锣 ±0.20 / `npth_precision_rout` 无铜精锣 ±0.10 / `pth_drill` 有铜钻孔 +0.13/−0.08
  （省略时按孔的金属化自动选：无铜→普锣，有铜→钻孔）
- `cavity.zones` 可省略；`interfaces`、`mounting_holes` 省略即跳过对应检查

### 坐标对齐与校准（`transform`，处理真实 Fusion 坐标系不一致）

上面的坐标默认与 PCB 同一坐标系；若结构件的原点/朝向不同，在 `structure.json` 顶层加 `transform`：

```json
"transform": {
  "mirror_y": false,          // 可选：结构坐标 y 轴与 PCB 相反时置 true
  "rotate_deg": 0,            // 可选：0 / 90 / 180 / 270（逆时针，仅这四个角度）
  "translate_mm": [dx, dy],   // 可选：整体平移（结构→PCB）
  "calibration": {            // 可选（推荐）：用一对已知点自动反推平移（会覆盖 translate_mm）
    "hole_id": "H1", "pcb_x_mm": 4.65, "pcb_y_mm": -4.65
  }
}
```

- 变换公式：`(x,y)` → `[mirror_y 取反 y]` → 逆时针旋转 `rotate_deg` → `+ translate_mm` → PCB 坐标。
  所有结构孔位、接口开孔（旋转 90/270 时 w/h 互换）、分区矩形都按它换到 PCB 坐标系再检查。
- **校准用法**：先确定结构件的坐标系朝向（是否 y 反向、旋转多少度），再挑一个"这个结构孔在板上对应哪个孔"
  （如 H1 → PCB 孔 (4.65, -4.65)），填进 `calibration`；工具自动算出平移量，报告里会写明。
  ⚠ 单孔 calibration 只解**平移**、解不出朝向（mirror_y / rotate_deg）。若安装孔分布是对称图形（如四角正方形），
  报告会给出「⚠ 坐标系提醒」——此时必须用连接器/丝印等非对称特征核对朝向，否则会把对位的判成错位。
- 报告与结果里的坐标是 PCB 坐标系；**`corrections.json` / `structure_fixed.json` 里的修改值会反变换回你自己
  的结构参数坐标系**（可直接回填 Fusion 参数）。
- 案例（case1–3）均未用 transform（假定同坐标系）。

## 三类检查判定口径（摘要）

- **安装孔对位**：设计孔径/槽宽落在 ISO 273 档位区间（close=H12、normal=H13、loose=H14，带上偏差）；
  再按加工工艺**最坏下偏**算侧隙：
  `可容许中心偏移 = (最坏孔径 − 螺钉大径) / 2 − 结构位置公差`；
  槽孔短轴同上式，长轴为 `(最坏槽长 − 螺钉大径) / 2 − 位置公差`。
  余量 < `warn_margin_mm` 给 WARN；偏移超限或最坏情况无侧隙给 FAIL；结果附修正（结构孔位移回 PCB 实测孔位；
  孔径过小给 PCB 侧建议孔径）。
- **接口遮挡**：结构开孔矩形须完整覆盖连接器焊盘包围盒（`pads_bbox_mm`），越界即 FAIL 并给出
  居中+留边的开孔修正；中心偏差超 `align_tol_mm` 或余量 < `clearance_warn_mm` 给 WARN。
- **限高冲突**：器件高度 > 内腔净高（分区优先）即 FAIL，余量 < `warn_margin_mm` 给 WARN，
  修正建议为「最高违规器件高度 + 0.1mm」。

## 案例（已跑通并比对预期）

| 案例 | 板卡 | 场景 | 预期 | 实际 |
|---|---|---|---|---|
| `case1_normal_firstboard` | 我的第一块电路板 | 正常（4×M3 孔对位、USB1 开孔、6mm 内腔） | 全部 PASS，0 修正 | ✅ PASS（孔 4/4、接口 1/1、限高 5/5） |
| `case2_hole_offset_2mm` | 我的第一块电路板 | 结构孔 H2 故意偏 2mm | 安装孔 FAIL（仅 H2），修正 x→4.65 | ✅ FAIL，H2 偏差 2.000mm > 容许 0.050mm，修正 1 条 |
| `case3_cover_height_chassis` | 底盘PCB | 接口 CN1 开孔偏 → 遮挡；内腔 10mm < 器件 12.01/10.5mm | 接口 FAIL（IF1）、限高 FAIL（6 个器件）、2 条修正 | ✅ FAIL，IF1 越界、C14/C1/C5/C9/C12/F1 超高，开孔+腔高修正 |
| `case4_enclosure_step` | 我的第一块电路板 | **真实外壳 STEP**（Fusion 建模，独立运行；v2 2026-12-21：板孔 Ø3.4、柱内孔 Ø3.4；板子按 EDA 导出坐标平移到 4 柱上，无镜像） | 由工具独立判定 | ✅ 全部 PASS：孔 4/4（Ø3.4 normal + 普锣 ±0.2 + 位置公差 0.05 → 容许 0.05，偏移 0）、接口 1/1（窗中心与 USB1 中心差 0.017mm、最小余量 1.714mm）、限高 5/5；**0 修正** |

每个案例 `cases/<case>/out/` 内有 `report.md`、`result.json`、`corrections.json`、`structure_fixed.json`。

> **闭环验证（case4 的 STEP 直接喂给 `step_to_structure.py`）**：自动生成 `cases/case4_enclosure_step/structure_auto.json`
> —— 4 个螺柱 Ø6/孔 Ø3.4/柱顶 6.5、右壁窗 y 47.602~59.102、自动对齐 `mirror_y=false, rotate=0, translate=(-2.5,-101.5)`、
> 接口 `IF1=USB1` 开孔 (97.4515, 53.352, 5.572×11.5) → 跑检查 **PASS 4/4、1/1、5/5，0 修正**。
> 唯一差异：内腔净高自动 6.9mm（STEP 顶面是 1.5mm 宽开口口沿，无顶盖内表面）vs 手写 5.53mm（取窗顶 13.63，更保守），两者限高都 PASS。

> ⚠ 案例假设分两类：**case1–3 的结构参数是人工测试夹具**（case1/case2 现在按「M3 normal 档 Ø3.4 + 普锣 ±0.20 + 结构位置公差 0.05」判定，不再依赖精锣）；**case4 是用户独立建模的真实外壳 STEP**（其板厚 1.6 / 位置公差 0.05 / 普锣 / 侧窗投影宽等假设另列）。
> 逐条见 `cases/ASSUMPTIONS.md`。

## 回归基准（提取层）

| 板子 | 器件 | 高度覆盖 | 板框 (mm) | 统一孔表 |
|---|---|---|---|---|
| 555呼吸灯板 | 22 | 22/22 | 43.18 × 38.10 | 6（J1 4 槽孔 + J2 2 圆孔，均金属化） |
| 我的第一块电路板 | 5 | 5/5 | 100 × 100 | 8（4×M3 Ø3.4 Fill 非金属化 + USB1 2 圆孔/2 槽孔） |
| 底盘PCB | 55 | 55/55（DRC 48 + LCSC 兜底 7） | 185 × 190（+65×65 内挖空） | 156（154 圆 + F1 2 槽孔） |
| 本地 `.eprj3`：我的第一块PCB | 0（空 PCB） | 0/0 | 无 | 0（验证 `--path` 能开本地工程） |

> 三块云端板 `drc_restored` 均为 `true`（高度规则已恢复）。

## 已知限制（如实）

- **必须先登录嘉立创EDA客户端**（CLI 没有登录命令）。未登录时数据接口可能超时；超时报错会提示原因。
- 本地 `.eprj3` 已支持 `--path`，但只在**空 PCB** 的本地工程（我的第一块PCB）跑通；有内容的本地板未测。
  本地工程打开时会刷新其索引文件（同步元数据），属客户端正常行为。
- **高度规则安全**：改规则前记原值，`finally` 恢复；若恢复失败，提取器会在写结果后**抛错并提示原值**，
  回归测试断言三份数据的 `drc_restored=true`。没 3D 模型又没 Height 属性的器件需 LCSC 参数兜底或人工补填。
- 连接器占位取**焊盘包围盒**（`pads_bbox_mm`），不是外壳轮廓；接口开孔只按**轴对齐矩形**判定；
  侧壁开窗在 2D 检查里取其“沿壁方向”的真实范围 + 人为设定的投影宽度（见 case4 假设）。
- **STEP → 结构参数自动识别**已实现（`step_to_structure.py`），但只认**轴对齐的平面 + 竖直圆柱**（Fusion 导出的塑料壳/机加工件基本都符合；
  NURBS/曲面/斜壁会漏检）；`transform` 只支持 0/90/180/270 与 y 镜像（与 `checks.py` 一致）；板厚（默认 1.6mm）、工艺（默认普锣）、
  位置公差（默认 0.05mm）仍是假设，会写进 `assumptions`；**开口外壳**按口沿高度算内腔净高（若另有顶盖需手动填 `cavity.height_mm`）；
  开窗只支持矩形/圆角矩形，且只对「最近连接器」（沿墙偏差 ≤8mm）自动生成接口项。`step_measure.py` 仍保留用于先看原始测量值。
- 安装孔按「结构参数声明的目标点 + 搜索半径」匹配最近的 PCB 孔；依赖结构参数坐标系与板卡一致。
- 三类检查之外的（走线 DRC/电气规则/板厚/应力等）不在范围内。
- Fusion 参数化回填脚本未实现（输出 `structure_fixed.json` 作为接口）；LLM 结论生成未接入（可选加分项）。
- 打包 exe 未签名：某些安全软件可能提示“未知发布者”，选“仍要运行”即可；也可以直接用 `start_app.bat`（效果完全一样）。

## 资料依据

- ISO 273 间隙孔三档 + H12/H13/H14；ISO 286 IT 公差（转换为上偏差）
- 嘉立创《制造工艺要求》：钻孔 +0.13/−0.08、无铜槽孔/锣孔 ±0.20（精锣 ±0.10）
- PEM SMTSO-M3 贴片螺母规格书（板孔 4.22 +0.08，最小焊盘 6.2mm）
- 热熔螺母 M3 厂商表（CNC Kitchen / ruthex / PEM IUTB：柱孔 Ø4.0~4.4、最小壁厚 1.3~1.6mm）
