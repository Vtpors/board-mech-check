// collect_geom.js
// 输入：__CLI__.args = { projectUuid: "<云端工程>" }
//   或 { useCurrent: true, path: "<本地工程路径>" }（会话已用 open --path 打开本地工程）
// 输出：{ project, pcb, doc, components, pads, fills, polylines, heights, errors }
// 说明：这是被 easyeda_geom.py 通过 `lceda-pro invoke --code-file` 调用的脚本。
//       所有读取都在一个异步函数体内，返回值走 invoke 的 value。
const a = __CLI__.args || {};
const sleep = (ms) => new Promise(r => eda.sys_Timer.setTimeoutTimer("t" + Math.random(), ms, r));
const out = { errors: [] };

// ---------- 1) 打开/定位工程 ----------
// 云端：openProject(uuid) 带重试（新会话要等客户端初始化）。
// 本地 .eprj3：由 `lceda-pro open --path ...` 已在会话里打开，这里只取当前工程。
let opened = false;
if (a.useCurrent) {
  for (let i = 0; i < 10; i++) {
    try {
      const cur = await eda.dmt_Project.getCurrentProjectInfo();
      if (cur) {
        try { await eda.dmt_Project.waitForReady(cur.uuid, 60000); } catch (e) {}
        out.project = { uuid: cur.uuid, name: cur.friendlyName || cur.name, ready: true, path: a.path || null };
        opened = true;
        break;
      }
    } catch (e) { /* retry */ }
    await sleep(1500);
  }
} else {
  for (let i = 0; i < 10; i++) {
    try {
      await eda.dmt_Project.openProject(a.projectUuid);
      await sleep(2000);
      await eda.dmt_Project.waitForReady(a.projectUuid, 60000);
      const cur = await eda.dmt_Project.getCurrentProjectInfo();
      if (cur && cur.uuid === a.projectUuid) {
        out.project = { uuid: cur.uuid, name: cur.friendlyName || cur.name, ready: true };
        opened = true;
        break;
      }
    } catch (e) { /* retry */ }
    await sleep(1500);
  }
}
if (!opened) {
  out.errors.push("openProject failed after retries");
  return out;
}

// ---------- 2) 找 PCB ----------
let pcb = null;
try {
  const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
  out.allPcbs = (pcbs || []).map(x => ({ uuid: x.uuid, name: x.name, board: x.parentBoardName }));
  pcb = (pcbs || [])[0] || null;
} catch (e) { out.errors.push("getAllPcbsInfo: " + String(e)); }
if (!pcb) { out.errors.push("no pcb in project"); return out; }
out.pcb = { uuid: pcb.uuid, name: pcb.name, board: pcb.parentBoardName };

// ---------- 3) 打开并激活 PCB 文档 ----------
try {
  const tab = await eda.dmt_EditorControl.openDocument(pcb.uuid);
  if (!tab) throw new Error("openDocument returned empty");
  const ready = await eda.dmt_EditorControl.waitForDocumentReady(tab, 60000);
  const act = await eda.dmt_EditorControl.activateDocument(tab);
  await sleep(800);
  out.doc = { tab, ready, act };
} catch (e) { out.errors.push("openDocument: " + String(e)); return out; }

// ---------- 4) 器件（带焊盘 ID 列表，用于算器件占位/接口范围） ----------
try {
  const ids = await eda.pcb_PrimitiveComponent.getAllPrimitiveId();
  const comps = ids && ids.length ? await eda.pcb_PrimitiveComponent.get(ids) : [];
  out.components = (comps || []).map(c => {
    let props = {};
    try { props = c.getState_OtherProperty() || {}; } catch (e) {}
    let padList = [];
    try {
      const ps = c.getState_Pads() || [];
      padList = ps.map(p => ({ id: p.primitiveId, num: p.padNumber, net: p.net }));
    } catch (e) {}
    return {
      id: c.getState_PrimitiveId(),
      designator: c.getState_Designator(),
      x: c.getState_X(), y: c.getState_Y(),
      rotation: c.getState_Rotation(),
      layer: c.getState_Layer(),
      pads: padList,
      props
    };
  });
} catch (e) { out.errors.push("components: " + String(e)); out.components = []; }

// ---------- 5) 焊盘（含钻孔、旋转、形状/金属化） ----------
// 注意：孔的坐标/尺寸单位均为 mil；旋转为度。getState_Hole() 返回值：
//   ['ROUND', 直径] / ['RECT', 宽, 高] / ['SLOT', 宽, 总长] / ['ROUND_RECT', 宽, 高, 圆角]
try {
  const ids = await eda.pcb_PrimitivePad.getAllPrimitiveId();
  const pads = ids && ids.length ? await eda.pcb_PrimitivePad.get(ids) : [];
  out.pads = (pads || []).map(p => {
    const rec = {
      id: p.getState_PrimitiveId(),
      x: p.getState_X(), y: p.getState_Y(),
      hole: p.getState_Hole(), net: p.getState_Net(),
      number: p.getState_PadNumber(), layer: p.getState_Layer(),
      padType: p.getState_PadType(), metallization: p.getState_Metallization()
    };
    try { rec.rotation = p.getState_Rotation(); } catch (e) {}
    try { rec.holeRotation = p.getState_HoleRotation(); } catch (e) {}
    try { rec.holeOffsetX = p.getState_HoleOffsetX(); } catch (e) {}
    try { rec.holeOffsetY = p.getState_HoleOffsetY(); } catch (e) {}
    try { rec.pad = p.getState_Pad(); } catch (e) {}
    return rec;
  });
} catch (e) { out.errors.push("pads: " + String(e)); out.pads = []; }

// ---------- 6) Fill 图元（圆形挖槽 / M3 孔常在这里） ----------
try {
  const ids = await eda.pcb_PrimitiveFill.getAllPrimitiveId();
  const fills = ids && ids.length ? await eda.pcb_PrimitiveFill.get(ids) : [];
  out.fills = (fills || []).map(f => {
    let src = null;
    try { src = f.getState_ComplexPolygon().getSource(); } catch (e) {}
    return { layer: f.getState_Layer(), net: f.getState_Net(), source: src };
  });
} catch (e) { out.errors.push("fills: " + String(e)); out.fills = []; }

// ---------- 7) 折线（板框层 = 11） ----------
try {
  const ids = await eda.pcb_PrimitivePolyline.getAllPrimitiveId();
  const polys = ids && ids.length ? await eda.pcb_PrimitivePolyline.get(ids) : [];
  out.polylines = (polys || []).map(p => {
    let src = null;
    try { src = p.getState_Polygon().getSource(); } catch (e) {}
    return { layer: p.getState_Layer(), source: src };
  });
} catch (e) { out.errors.push("polylines: " + String(e)); out.polylines = []; }

// ---------- 8) 器件高度（官方「高度规则」当测量仪） ----------
// 官方高度规则：绑定模型取模型最高点 / 未绑定取 Height 属性 / 无则为 0。
// 做法：把 maxHeight 暂设 0.01 → DRC → 超高违规里带真实高度 → finally 恢复。
out.heights = { drc: {}, restore: null, ruleFound: false };
try {
  const rc = await eda.pcb_Drc.getCurrentRuleConfiguration();
  const cfg = rc.config;
  let form = null;
  (function walk(o) {
    if (!o || typeof o !== "object") return;
    if (o.Height && o.Height.height && o.Height.height.form &&
        typeof o.Height.height.form.maxHeight === "number") {
      form = o.Height.height.form;
    }
    for (const k of Object.keys(o)) walk(o[k]);
  })(cfg);

  if (form) {
    out.heights.ruleFound = true;
    const old = form.maxHeight;
    out.heights.oldMax = old;
    form.maxHeight = 0.01;
    const wOk = await eda.pcb_Drc.overwriteCurrentRuleConfiguration(cfg);
    out.heights.setOk = wOk;
    try {
      const res = await eda.pcb_Drc.check(true, false, true);
      const items = [];
      (function scan(x) {
        if (!x || typeof x !== "object") return;
        if (Array.isArray(x)) { x.forEach(scan); return; }
        if (x.errorObjType === "Height") items.push(x);
        for (const k of Object.keys(x)) scan(x[k]);
      })(res);
      for (const it of items) {
        const suf = (it.obj1 && it.obj1.suffix) || "";
        const des = String(suf).replace(/^:/, "").trim().split(":")[0].trim();
        const prm = (it.explanation && it.explanation.param) || {};
        if (des) out.heights.drc[des] = { raw: prm.height, shouldBe: prm.shouldBe };
      }
    } finally {
      form.maxHeight = old;
      out.heights.restore = await eda.pcb_Drc.overwriteCurrentRuleConfiguration(cfg);
      if (!out.heights.restore) {
        out.errors.push("height rule restore FAILED (原 maxHeight=" + old + ")：请在EDA里检查高度规则");
      }
    }
  } else {
    out.errors.push("height rule not found in current rule configuration");
  }
} catch (e) { out.errors.push("drc heights: " + String(e)); }

return out;
