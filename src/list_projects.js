// list_projects.js — 列出当前账号下所有云端工程（跨团队）
// 新会话刚启动时 dmt_Team 可能还没初始化好，这里带重试。
const sleep = (ms) => new Promise(r => eda.sys_Timer.setTimeoutTimer("t" + Math.random(), ms, r));
let teams = [];
for (let i = 0; i < 20; i++) {
  try {
    const t = await eda.dmt_Team.getAllTeamsInfo();
    if (Array.isArray(t) && t.length) { teams = t.filter(Boolean); break; }
  } catch (e) {}
  await sleep(500);
}
const out = [];
for (const t of teams) {
  let uuids = [];
  try { uuids = await eda.dmt_Project.getAllProjectsUuid(t.uuid); } catch (e) { continue; }
  for (const u of uuids || []) {
    try {
      const i = await eda.dmt_Project.getProjectInfo(u);
      out.push({ uuid: u, name: (i && (i.friendlyName || i.name)) || "" });
    } catch (e) {}
  }
}
return out;
