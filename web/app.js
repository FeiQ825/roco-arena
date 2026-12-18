const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => (
  { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const EL_COLORS = {
  普通: "#8a8f98", 草: "#4f9d3a", 火: "#d9533f", 水: "#3b7fc4", 光: "#c2a02a",
  地: "#a97142", 冰: "#3fa0b0", 龙: "#6c4fd6", 电: "#d0a000", 毒: "#9b4fbf",
  虫: "#7a9c2a", 武: "#b3453f", 翼: "#5f7fc4", 萌: "#d2669b", 幽: "#5a5f9e",
  恶: "#6b5344", 机械: "#6f7d8c", 幻: "#a45cc4",
};
const STATS = [
  ["hp", "HP", 500], ["attack", "攻", 300], ["defense", "防", 300],
  ["special_attack", "魔攻", 300], ["special_defense", "魔防", 300], ["speed", "速", 300],
];
const CATEGORIES = [["", "全部"], ["physical", "物攻"], ["magic", "魔攻"],
  ["status", "变化"], ["defense", "防御"]];

const state = {
  view: "dex",
  meta: null,
  q: "",
  dex: { scope: "player", element: null, items: [], total: 0 },
  skills: { scope: "player", element: "", category: "", items: [], total: 0 },
  battle: { teams: [], result: null, events: [], modes: [] },
  configs: [],
};

const elColor = (name) => EL_COLORS[name] || "#8a8f98";

function toast(msg, isError = false) {
  const el = $("#toast");
  el.textContent = msg;
  el.className = `toast show${isError ? " error" : ""}`;
  clearTimeout(toast._t);
  toast._t = setTimeout(() => { el.className = "toast"; }, 2200);
}

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `${res.status} ${res.statusText}`);
  return data;
}

function qs(obj) {
  const u = new URLSearchParams();
  for (const [k, v] of Object.entries(obj)) {
    if (v !== null && v !== undefined && v !== "") u.set(k, v);
  }
  const s = u.toString();
  return s ? `?${s}` : "";
}

/* ---------------- 抽屉 ---------------- */

function openDrawer(html) {
  const d = $("#drawer");
  d.innerHTML = `<button class="close" onclick="closeDrawer()">✕</button>${html}`;
  d.classList.add("open");
  d.setAttribute("aria-hidden", "false");
}

function closeDrawer() {
  const d = $("#drawer");
  d.classList.remove("open");
  d.setAttribute("aria-hidden", "true");
}

window.closeDrawer = closeDrawer;

function badges(elements) {
  if (!elements || !elements.length) return '<span class="badge">无系别</span>';
  return elements.map((e) =>
    `<span class="badge" style="background:${elColor(e.name)}">${esc(e.name)}</span>`).join("");
}

/* ---------------- 图鉴 ---------------- */

function cardHtml(p) {
  const bars = STATS.map(([k, label, max]) => {
    const v = (p.panel && p.panel[k]) || 0;
    const pct = Math.min(100, (v / max) * 100);
    return `<div class="bar"><span>${label}</span>
      <span class="track"><span class="fill" style="width:${pct.toFixed(1)}%"></span></span>
      <span class="val">${v}</span></div>`;
  }).join("");
  const no = p.book_id ? `#${String(p.book_id).padStart(3, "0")}` : p.id;
  return `<div class="card" data-pet="${esc(p.id)}">
    <div class="card-head"><span class="no">${esc(no)}</span>
      <span class="name">${esc(p.name)}</span></div>
    <div class="badges">${badges(p.elements)}</div>
    <div class="feat">${p.feature ? esc(p.feature.name) : "—"}</div>
    <div class="bars">${bars}</div>
  </div>`;
}

async function loadDex(reset = true) {
  const d = state.dex;
  if (reset) { d.items = []; d.total = 0; }
  try {
    const data = await api(`/api/dex${qs({
      q: state.q, element: d.element, scope: d.scope,
      limit: 60, offset: d.items.length,
    })}`);
    d.items = reset ? data.items : d.items.concat(data.items);
    d.total = data.total;
    renderDex();
  } catch (e) { toast(e.message, true); }
}

function renderDex() {
  const { meta, dex } = state;
  const chips = (meta ? meta.elements : []).map((e) =>
    `<button class="chip ${dex.element === e.code ? "on" : ""}" data-el="${e.code}">
      ${esc(e.name)}<i>${e.count}</i></button>`).join("");
  const more = dex.items.length < dex.total
    ? `<button class="more" id="dex-more">加载更多（${dex.items.length} / ${dex.total}）</button>` : "";
  $("#main").innerHTML = `
    <div class="toolbar">
      <div class="seg">
        <button data-scope="player" class="${dex.scope === "player" ? "on" : ""}">
          玩家 ${meta ? meta.pets_player : ""}</button>
        <button data-scope="all" class="${dex.scope === "all" ? "on" : ""}">
          全表 ${meta ? meta.pets_all : ""}</button>
      </div>
      <div class="chips">
        <button class="chip ${dex.element === null ? "on" : ""}" data-el="">全部</button>
        ${chips}
      </div>
      <div class="count">共 ${dex.total} 只</div>
    </div>
    <div class="grid" id="dex-grid">
      ${dex.items.map(cardHtml).join("") || '<p class="empty">没有匹配的精灵</p>'}
      ${more}
    </div>`;

  $$("#main [data-scope]").forEach((b) => b.onclick = () => {
    state.dex.scope = b.dataset.scope;
    loadDex(true);
  });
  $$("#main .chip[data-el]").forEach((b) => b.onclick = () => {
    state.dex.element = b.dataset.el === "" ? null : Number(b.dataset.el);
    loadDex(true);
  });
  $$("#dex-grid [data-pet]").forEach((c) => c.onclick = () => openPet(c.dataset.pet));
  const moreBtn = $("#dex-more");
  if (moreBtn) moreBtn.onclick = () => loadDex(false);
}

async function openPet(id) {
  try {
    const p = await api(`/api/dex/${encodeURIComponent(id)}`);
    const panel = STATS.map(([k, label]) =>
      `<div><b>${(p.panel && p.panel[k]) || 0}</b><span>${label}</span></div>`).join("");
    const chain = p.evolution
      ? `<div class="chain">${p.evolution.members.map((m, i) =>
        `${i ? '<span class="arrow">→</span>' : ""}
         <span class="step ${String(m.id) === String(p.id) ? "on" : ""}">
           ${esc(m.name)}${m.level ? ` <span class="muted">Lv${m.level}</span>` : ""}</span>`).join("")}</div>`
      : '<p class="muted">没有进化链数据</p>';
    const moves = p.moves.length
      ? `<div class="moves">${p.moves.map((m) => `
        <div class="move-row" data-skill="${esc(m.id)}">
          <span>${esc(m.name)} <span class="el">${esc(m.element || "")} · ${esc(m.category_zh)}</span></span>
          <span class="el">${m.power ? `威力 ${m.power}` : "—"}</span>
          <span class="el">耗能 ${m.energy_cost}</span>
        </div>`).join("")}</div>`
      : '<p class="muted">没有技能池数据</p>';
    openDrawer(`
      <h2>${esc(p.name)}</h2>
      <div class="sub">${p.book_id ? `图鉴 #${String(p.book_id).padStart(3, "0")} · ` : ""}
        ID ${esc(p.id)} · ${p.player ? "玩家可达" : "非玩家形态"}${p.stage ? ` · ${p.stage} 阶` : ""}</div>
      <div class="section"><div class="badges">${badges(p.elements)}</div></div>
      <div class="section"><h3>60 级 PVP 面板</h3><div class="stat-grid">${panel}</div></div>
      <div class="section"><h3>特性</h3>
        ${p.feature ? `<b>${esc(p.feature.name)}</b><p class="muted">${esc(p.feature.desc || "")}</p>`
                    : '<p class="muted">无</p>'}</div>
      <div class="section"><h3>进化链</h3>${chain}</div>
      <div class="section"><h3>技能池（${p.moves.length}）</h3>${moves}</div>
      ${p.description ? `<div class="section"><h3>图鉴描述</h3>
        <p class="muted">${esc(plain(p.description))}</p></div>` : ""}`);
    $$("#drawer [data-skill]").forEach((r) => r.onclick = () => openSkill(r.dataset.skill));
  } catch (e) { toast(e.message, true); }
}

/* ---------------- 技能 ---------------- */

async function loadSkills(reset = true) {
  const s = state.skills;
  if (reset) { s.items = []; s.total = 0; }
  try {
    const data = await api(`/api/skills${qs({
      q: state.q, element: s.element, category: s.category,
      scope: s.scope, limit: 80, offset: s.items.length,
    })}`);
    s.items = reset ? data.items : s.items.concat(data.items);
    s.total = data.total;
    renderSkills();
  } catch (e) { toast(e.message, true); }
}

function renderSkills() {
  const { meta, skills } = state;
  const elements = (meta ? meta.elements : []).map((e) =>
    `<option value="${esc(e.name)}" ${skills.element === e.name ? "selected" : ""}>${esc(e.name)}</option>`).join("");
  const cats = CATEGORIES.map(([v, label]) =>
    `<option value="${v}" ${skills.category === v ? "selected" : ""}>${label}</option>`).join("");
  const rows = skills.items.map((m) => `
    <tr data-skill="${esc(m.id)}">
      <td><b>${esc(m.name)}</b> <span class="muted">${esc(m.id)}</span></td>
      <td><span class="badge" style="background:${elColor(m.element)}">${esc(m.element || "—")}</span></td>
      <td>${esc(m.category_zh)}</td>
      <td class="num">${m.power || "—"}</td>
      <td class="num">${m.energy_cost}</td>
      <td class="num">${m.priority > 0 ? `+${m.priority}` : m.priority}</td>
    </tr>`).join("");
  $("#main").innerHTML = `
    <div class="toolbar">
      <div class="seg">
        <button data-scope="player" class="${skills.scope === "player" ? "on" : ""}">
          玩家 ${meta ? meta.skills_player : ""}</button>
        <button data-scope="all" class="${skills.scope === "all" ? "on" : ""}">
          全表 ${meta ? meta.skills_all : ""}</button>
      </div>
      <div class="count">共 ${skills.total} 个</div>
      <div class="selects">
        <select id="f-el"><option value="">全部系别</option>${elements}</select>
        <select id="f-cat">${cats}</select>
      </div>
    </div>
    <div class="table-wrap">
      <table><thead><tr>
        <th>技能</th><th>系别</th><th>类别</th><th>威力</th><th>耗能</th><th>先手</th>
      </tr></thead><tbody>${rows || '<tr><td colspan="6" class="empty">没有匹配的技能</td></tr>'}</tbody></table>
    </div>
    ${skills.items.length < skills.total
      ? `<button class="more" id="skill-more" style="margin-top:10px;width:100%">
           加载更多（${skills.items.length} / ${skills.total}）</button>` : ""}`;

  $$("#main [data-scope]").forEach((b) => b.onclick = () => {
    state.skills.scope = b.dataset.scope;
    loadSkills(true);
  });
  $("#f-el").onchange = (e) => { state.skills.element = e.target.value; loadSkills(true); };
  $("#f-cat").onchange = (e) => { state.skills.category = e.target.value; loadSkills(true); };
  $$("#main tbody [data-skill]").forEach((r) => r.onclick = () => openSkill(r.dataset.skill));
  const more = $("#skill-more");
  if (more) more.onclick = () => loadSkills(false);
}

async function openSkill(id) {
  try {
    const s = await api(`/api/skills/${encodeURIComponent(id)}`);
    const effects = (s.effects || []).map((e) =>
      `<div class="move-row"><span>${esc(e.effect_id)}</span>
        <span class="el">${esc(e.kind || "")}</span>
        <span class="el">${e.cast_moment != null ? `时点 ${e.cast_moment}` : ""}</span></div>`).join("");
    openDrawer(`
      <h2>${esc(s.name)}</h2>
      <div class="sub">${esc(s.id)} · ${esc(s.element || "无系别")} · ${esc(s.category_zh)}
        ${s.player ? " · 玩家池" : " · 非玩家"}</div>
      <div class="section"><div class="stat-grid">
        <div><b>${s.power || "—"}</b><span>威力</span></div>
        <div><b>${s.energy_cost}</b><span>耗能</span></div>
        <div><b>${s.priority > 0 ? "+" + s.priority : s.priority}</b><span>先手</span></div>
      </div></div>
      ${s.desc ? `<div class="section"><h3>描述</h3><p>${esc(plain(s.desc))}</p></div>` : ""}
      ${s.counter_types && s.counter_types.length ? `<div class="section"><h3>应对类型</h3>
        <p>${esc(s.counter_types.join(" / "))}</p></div>` : ""}
      <div class="section"><h3>效果引用（${(s.effects || []).length}）</h3>
        ${effects || '<p class="muted">无</p>'}</div>`);
  } catch (e) { toast(e.message, true); }
}

/* ---------------- 对战 ---------------- */

function renderBattle() {
  const b = state.battle;
  if (!b.modes.length) {
    api("/api/battle-modes").then((r) => {
      b.modes = r.modes || [];
      const sel = $("#b-mode");
      if (sel) {
        const cur = sel.value;
        sel.innerHTML = b.modes.map((m) => `<option value="${esc(m.pvp_mode_id)}">` +
          `${esc(m.name_zh || m.pvp_mode_id)} · ${m.team_num}v${m.team_num} · ` +
          `#${esc(m.pvp_mode_id)}（${m.available_hp || 4} 格）</option>`).join("");
        if (cur) sel.value = cur;
      }
    }).catch(() => {});
  }
  const teams = b.teams.map((t) => `
    <div class="move-row"><span>${esc(t.name)}</span>
      <span class="el">${esc(t.team_id)}</span>
      <span class="el">${(t.members || []).length} 只</span></div>`).join("");
  const events = b.events.slice(0, 400).map((e) => {
    const { seq, kind, ...rest } = e;
    return `<div><span class="k">${esc(kind)}</span> ${esc(JSON.stringify(rest))}</div>`;
  }).join("");
  $("#main").innerHTML = `
    <div class="panel">
      <div class="row">
        <label class="row">种子 <input id="b-seed" type="number" value="7" min="0"
          style="width:90px;height:34px;padding:0 8px;border:1px solid var(--line);border-radius:8px"></label>
        <label class="row">模式
          <select id="b-mode" style="height:34px;padding:0 8px;border:1px solid var(--line);border-radius:8px">
            ${(state.battle.modes.length
              ? state.battle.modes
              : [{ pvp_mode_id: "1001", name_zh: "闪耀大赛", team_num: 6 },
                 { pvp_mode_id: "6001", name_zh: "极速对决", team_num: 3 }])
              .map((m) => `<option value="${esc(m.pvp_mode_id)}">` +
                `${esc(m.name_zh || m.pvp_mode_id)} · ${m.team_num}v${m.team_num} · ` +
                `#${esc(m.pvp_mode_id)}（${m.available_hp || 4} 格）</option>`).join("")}
          </select></label>
        <button class="btn primary" id="b-run">开始一场对战</button>
        <span class="count" id="b-status"></span>
      </div>
      ${teams ? `<div class="section"><h3>本次队伍</h3><div class="moves">${teams}</div></div>` : ""}
    </div>
    ${b.result ? `<div class="panel">
      <div class="result">胜者 <b>${esc(b.result.winner || "平局")}</b>
        · ${b.result.turns} 回合 · ${b.result.steps} 步 · seed ${esc(b.result.seed)}</div>
      <div class="events">${events || '<p class="muted">没有事件</p>'}</div>
    </div>` : ""}`;

  $("#b-run").onclick = runBattle;
  $("#b-mode").onchange = (e) => {
    $("#b-seed").value = $("#b-seed").value || 7;
    $("#b-mode").dataset.mode = e.target.value;
  };
}

async function runBattle() {
  const seed = Number($("#b-seed").value || 0);
  const mode = $("#b-mode").value;
  const sel = state.battle.modes.find((m) => String(m.pvp_mode_id) === mode);
  const size = (sel && sel.team_num) || (mode === "6001" ? 3 : 6);
  const btn = $("#b-run");
  btn.disabled = true;
  $("#b-status").textContent = "生成队伍…";
  try {
    const a = await api("/api/teams/generate", {
      method: "POST", body: JSON.stringify({ seed, size, mode }),
    });
    const b = await api("/api/teams/generate", {
      method: "POST", body: JSON.stringify({ seed: seed + 1, size, mode }),
    });
    state.battle.teams = [a, b];
    $("#b-status").textContent = "对战中…";
    const result = await api("/api/battles", {
      method: "POST",
      body: JSON.stringify({
        team_a: a.team_id, team_b: b.team_id, seed, mode,
        agent_player: "rule", agent_opponent: "random",
      }),
    });
    const events = await api(`/api/battles/${result.battle_id}/events`);
    state.battle.result = { ...result, seed };
    state.battle.events = events;
    renderBattle();
    toast("对战完成");
  } catch (e) {
    toast(e.message, true);
    $("#b-status").textContent = "";
  } finally {
    btn.disabled = false;
  }
}

/* ---------------- 配置 ---------------- */

async function loadConfigs() {
  try {
    state.configs = await api("/api/pvp-configs");
    renderConfigs();
  } catch (e) { toast(e.message, true); }
}

function renderConfigs() {
  const rows = state.configs.map((c) => `
    <tr data-cfg="${esc(c.id)}">
      <td><b>${esc(c.name)}</b></td>
      <td>${esc(c.id)}</td>
      <td>${c.locked ? "锁死" : "可编辑"}</td>
      <td class="num">v${c.schema_version}</td>
      <td class="desc">${esc(c.description || "")}</td>
    </tr>`).join("");
  $("#main").innerHTML = `
    <div class="toolbar"><div class="count">PVP 配置（config0 锁死为官方基准）</div></div>
    <div class="table-wrap">
      <table><thead><tr><th>名称</th><th>ID</th><th>状态</th><th>版本</th><th>说明</th></tr></thead>
      <tbody>${rows || '<tr><td colspan="5" class="empty">没有配置</td></tr>'}</tbody></table>
    </div>`;
  $$("#main tbody [data-cfg]").forEach((r) => r.onclick = () => openConfig(r.dataset.cfg));
}

async function openConfig(id) {
  try {
    const c = await api(`/api/pvp-configs/${encodeURIComponent(id)}`);
    openDrawer(`<h2>${esc(c.name)}</h2>
      <div class="sub">${esc(c.id)} · ${c.locked ? "锁死" : "可编辑"}</div>
      <div class="section"><h3>配置</h3>
        <pre style="white-space:pre-wrap;font-size:12px;background:var(--bg);padding:12px;border-radius:8px">
${esc(JSON.stringify(c.data, null, 2))}</pre></div>`);
  } catch (e) { toast(e.message, true); }
}

/* ---------------- 导航 / 搜索 ---------------- */

function setView(view) {
  state.view = view;
  $$("#nav button").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
  if (view === "dex") { renderDex(); loadDex(true); }
  if (view === "skills") { renderSkills(); loadSkills(true); }
  if (view === "damage") showDamage();
  if (view === "battle") renderBattle();
  if (view === "configs") loadConfigs();
}

function renderStats() {
  const m = state.meta;
  if (!m) return;
  $("#stats").innerHTML =
    `<b>${m.pets_player}</b> 玩家精灵 · <b>${m.pets_all}</b> 形态 · ` +
    `<b>${m.skills_player}</b> 技能 · <b>${m.features_all}</b> 特性`;
}

let searchTimer;
$("#q").addEventListener("input", (e) => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => {
    state.q = e.target.value.trim();
    if (state.view === "dex") loadDex(true);
    if (state.view === "skills") loadSkills(true);
  }, 200);
});

$("#nav").addEventListener("click", (e) => {
  const b = e.target.closest("button[data-view]");
  if (b) setView(b.dataset.view);
});

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") closeDrawer();
});

(async function init() {
  try {
    state.meta = await api("/api/dex/meta");
    renderStats();
    await loadDex(true);
  } catch (e) {
    $("#main").innerHTML = `<p class="empty">数据加载失败：${esc(e.message)}</p>`;
  }
})();

/* ---------------- 伤害模拟 ---------------- */

const SIM = { meta: null, cfg: null, result: null, saved: [], timer: null };
const STAGE_NAMES = [["atk", "攻"], ["defense", "防"], ["spatk", "魔攻"],
  ["spdef", "魔防"], ["speed", "速"]];
const TALENT_KEYS = [["hp", "HP"], ["attack", "攻"], ["defense", "防"],
  ["special_attack", "魔攻"], ["special_defense", "魔防"], ["speed", "速"]];
const WEATHER_NAMES = { rain: "雨天", snowstorm: "暴风雪", sandstorm: "沙暴",
  thunder: "雷鸣", aurora_dream: "霞光梦境" };
const CATEGORY_ZH = { physical: "物攻", magic: "魔攻", status: "变化", defense: "防御" };
const plain = (v) => String(v ?? "").replace(/<[^>]+>/g, "").trim();

let SIM_INDEX = null;

function simIndex() {
  if (SIM_INDEX) return SIM_INDEX;
  const m = SIM.meta;
  SIM_INDEX = {
    pets: m.pets.map((p) => ({
      value: p.id, label: p.name,
      meta: `${(p.elements || []).join("/") || "无系别"} · ${p.id}`,
    })),
    moves: m.moves.map((x) => ({
      value: x.id, label: x.name,
      meta: [x.element || "无系别", CATEGORY_ZH[x.category] || x.category,
        x.power ? `威力 ${x.power}` : "", `耗能 ${x.cost}`].filter(Boolean).join(" · "),
    })),
    features: [{ value: "", label: "精灵自带", meta: "使用精灵的官方特性" }]
      .concat(m.features.map((f) => ({
        value: f.id, label: f.name, meta: (plain(f.desc) || "").slice(0, 48),
      }))),
    environments: [{ value: "", label: "无场地规则", meta: "" }]
      .concat(m.environments.map((e) => ({
        value: e.id, label: e.name, meta: (e.desc || "").slice(0, 48),
      }))),
    weathers: m.weathers.map((w) => ({ value: w.id, label: w.name, meta: w.notes || "" })),
  };
  return SIM_INDEX;
}

function simDefaultCfg() {
  return {
    attacker: { pet_id: "3001", level: 60, nature: "", feature_id: "",
      stages: {}, statuses: [], talent: {} },
    defender: { pet_id: "3002", level: 60, nature: "", feature_id: "",
      stages: {}, statuses: [], talent: {} },
    move_id: "7020360",
    environment: { weather: "", order_rule: "normal", environments: [] },
    options: { random: false, hits: 1, seed: 7 },
  };
}

function simMetaItem(list, id) {
  return (SIM.meta && SIM.meta[list] || []).find((x) => x.id === String(id)) || null;
}

async function ensureSimMeta() {
  if (SIM.meta) return;
  SIM.meta = await api("/api/damage/meta");
  try { SIM.saved = JSON.parse(localStorage.getItem("rocoSimSaved") || "[]"); }
  catch { SIM.saved = []; }
}

async function showDamage() {
  try {
    await ensureSimMeta();
    if (!SIM.cfg) SIM.cfg = simDefaultCfg();
    renderDamage();
    simCalc();
  } catch (e) {
    $("#main").innerHTML = `<p class="empty">模拟器加载失败：${esc(e.message)}</p>`;
  }
}

function simOptions(list, selected) {
  return (SIM.meta && SIM.meta[list] || []).map((x) =>
    `<option value="${esc(x.id)}" ${String(x.id) === String(selected) ? "selected" : ""}>${esc(x.name)}</option>`).join("");
}

/* 可搜索、可点击的选择器：输入过滤 + 点击/回车选择，替代原生 datalist。 */
function comboHtml(kind, path, value) {
  const items = simIndex()[kind];
  const it = items.find((x) => x.value === String(value || ""));
  return `<div class="combo" data-combo="${kind}" data-path="${path}" data-value="${esc(value || "")}">
    <input type="text" value="${esc(it ? it.label : "")}" placeholder="点击或输入搜索"
      autocomplete="off" spellcheck="false">
    <div class="combo-list" hidden></div>
  </div>`;
}

function setSimPath(path, value) {
  if (path === "environment.environments.0") {
    SIM.cfg.environment.environments = value ? [value] : [];
    return;
  }
  const parts = path.split(".");
  let obj = SIM.cfg;
  for (let i = 0; i < parts.length - 1; i += 1) {
    if (typeof obj[parts[i]] !== "object" || obj[parts[i]] === null) obj[parts[i]] = {};
    obj = obj[parts[i]];
  }
  obj[parts[parts.length - 1]] = value;
}

function bindCombos() {
  $$("#main .combo").forEach((box) => {
    const input = $("input", box);
    const list = $(".combo-list", box);
    const items = simIndex()[box.dataset.combo];
    let hits = [];
    const paint = (q) => {
      const needle = q.trim().toLowerCase();
      hits = needle
        ? items.filter((x) => `${x.label} ${x.meta}`.toLowerCase().includes(needle))
        : items;
      list.innerHTML = `<div class="combo-count">共 ${hits.length} 项${needle ? "" : "，输入可缩小范围"}</div>`
        + (hits.map((x, i) =>
          `<button type="button" data-i="${i}"><span>${esc(x.label)}</span>
            <span class="meta">${esc(x.meta)}</span></button>`).join("")
          || '<div class="combo-empty">没有匹配项</div>');
      list.hidden = false;
    };
    const pick = (x) => {
      box.dataset.value = x.value;
      input.value = x.label;
      list.hidden = true;
      setSimPath(box.dataset.path, x.value);
      renderDamage();
      simCalc();
    };
    input.onfocus = () => { input.select(); paint(""); };
    input.oninput = () => paint(input.value);
    input.onblur = () => setTimeout(() => { list.hidden = true; }, 150);
    input.onkeydown = (e) => {
      if (e.key === "Escape") { list.hidden = true; input.blur(); }
      if (e.key === "Enter") { e.preventDefault(); if (hits[0]) pick(hits[0]); }
    };
    list.onmousedown = (e) => {
      e.preventDefault();
      const b = e.target.closest("button[data-i]");
      if (b) pick(hits[Number(b.dataset.i)]);
    };
  });
}

function simSide(side, label) {
  const c = SIM.cfg[side];
  const pet = simMetaItem("pets", c.pet_id);
  const statusChips = (SIM.meta.statuses || []).map((s) =>
    `<button class="chip ${c.statuses.includes(s.id) ? "on" : ""}" data-status="${side}:${s.id}">${esc(s.name)}</button>`).join("");
  const stages = STAGE_NAMES.map(([key, label]) =>
    `<label class="stage">${label}<input type="number" data-sim="${side}.stages.${key}"
      value="${c.stages[key] || 0}" min="-100" max="300" step="10"></label>`).join("");
  const talents = TALENT_KEYS.map(([key, label]) =>
    `<label class="stage">${label}<input type="number" data-talent="${side}.${key}"
      value="${c.talent[key] || 0}" min="0" max="50"></label>`).join("");
  return `<div class="sim-card">
    <h3>${label}</h3>
    <div class="name">${esc(pet ? pet.name : c.pet_id)}</div>
    <div class="sub">${esc(pet && pet.elements ? pet.elements.join(" / ") : "")} · ${esc(c.pet_id)}</div>
    <div class="field" style="margin-top:10px"><label>精灵</label>
      ${comboHtml("pets", `${side}.pet_id`, c.pet_id)}</div>
    <div class="field-row">
      <div class="field"><label>等级</label>
        <input type="number" min="1" max="100" data-sim="${side}.level" value="${c.level}"></div>
      <div class="field"><label>性格</label>
        <select data-sim="${side}.nature">
          <option value="">无</option>${simOptions("natures", c.nature)}</select></div>
    </div>
    <div class="field"><label>特性</label>
      ${comboHtml("features", `${side}.feature_id`, c.feature_id)}</div>
    <div class="field"><label>能力等级（%）</label><div class="stage-grid">${stages}</div></div>
    <div class="field"><label>状态</label><div class="chips-sm">${statusChips}</div></div>
    <details><summary class="muted" style="font-size:11px;cursor:pointer">天赋（0-50，可选）</summary>
      <div class="stage-grid" style="margin-top:6px">${talents}</div></details>
  </div>`;
}

function simCenter() {
  const c = SIM.cfg;
  const mv = simMetaItem("moves", c.move_id);
  const weathers = (SIM.meta.weathers || []).map((w) =>
    `<option value="${esc(w.id)}" ${w.id === c.environment.weather ? "selected" : ""}>${esc(w.name)}</option>`).join("");
  const env = (c.environment.environments || [])[0] || "";
  return `<div class="sim-card">
    <h3>技能与战斗环境</h3>
    <div class="field"><label>技能</label>${comboHtml("moves", "move_id", c.move_id)}</div>
    <div class="sub" style="margin:-4px 0 12px">
      ${esc(mv ? mv.name : c.move_id)} · ${esc(mv ? mv.element || "无系别" : "")}
      · ${esc(mv ? CATEGORY_ZH[mv.category] || mv.category : "")} · 威力 ${mv ? mv.power : 0} · 耗能 ${mv ? mv.cost : 0}</div>
    <div class="field-row">
      <div class="field"><label>天气</label>
        <select data-sim="environment.weather"><option value="">无</option>${weathers}</select></div>
      <div class="field"><label>行动顺序</label>
        <select data-sim="environment.order_rule">
          <option value="normal" ${c.environment.order_rule === "normal" ? "selected" : ""}>正常</option>
          <option value="slower_first" ${c.environment.order_rule === "slower_first" ? "selected" : ""}>慢速先手</option>
        </select></div>
    </div>
    <div class="field"><label>场地规则（可选）</label>
      ${comboHtml("environments", "environment.environments.0", env)}</div>
    <div class="field-row">
      <div class="field"><label>连击数</label>
        <input type="number" min="1" max="10" data-sim="options.hits" value="${c.options.hits}"></div>
      <div class="field"><label>随机浮动（0.9–1.0）</label>
        <label class="chip ${c.options.random ? "on" : ""}" id="sim-random" style="height:32px;display:flex;align-items:center;justify-content:center">
          ${c.options.random ? "已开启" : "关闭"}</label></div>
    </div>
    <div id="sim-result">${renderSimResult()}</div>
  </div>`;
}

function renderSimResult() {
  const r = SIM.result;
  if (!r) return '<p class="muted" style="font-size:12px">计算中…</p>';
  if (r.is_attack === false) return `<p class="muted" style="font-size:12px">${esc(r.message)}</p>`;
  const range = r.total_min !== r.total_max
    ? `<div class="dmg-range">范围 <b>${r.total_min} – ${r.total_max}</b>${r.random ? " · 随机浮动" : ""}</div>` : "";
  const tags = [];
  if (r.type_mult !== 1) tags.push(`<span class="mult ${r.type_mult > 1 ? "up" : "down"}">克制 ×${r.type_mult}</span>`);
  if (r.weather_mult !== 1) tags.push(`<span class="mult ${r.weather_mult > 1 ? "up" : "down"}">天气 ×${r.weather_mult}</span>`);
  if (r.reduction_pct > 0) tags.push(`<span class="mult down">减伤 ${r.reduction_pct}%</span>`);
  if (r.unsupported_rule) tags.push(`<span class="mult down">规则 ${r.unsupported_rule} 未实现</span>`);
  return `<div class="dmg-hero"><b>${r.total}</b><span>伤害${r.hits > 1 ? ` × ${r.hits} 段` : ""}</span></div>
    ${range}
    <div class="mult-tags">${tags.join("") || '<span class="mult">无倍率修正</span>'}</div>
    <div class="hp-line"><span>目标 HP</span><span>${r.remaining} / ${r.defender.hp}</span></div>
    <div class="hp-bar"><i style="width:${r.hp_percent}%"></i></div>
    <div class="hp-line"><span>剩余 ${r.hp_percent}%</span>
      <span>威力 ${r.power} · 耗能 ${r.move.cost}</span></div>
    <div class="sim-actions"><button class="btn" id="sim-save">保存到对比</button></div>`;
}

function renderCompare() {
  if (!SIM.saved.length) return "";
  const rows = SIM.saved.map((s, i) => `<tr>
    <td>${esc(s.attacker)} → ${esc(s.defender)}</td>
    <td>${esc(s.move)}</td>
    <td>${esc(s.env || "—")}</td>
    <td class="num"><b>${s.damage}</b>${s.min !== s.max ? ` <span class="muted">(${s.min}-${s.max})</span>` : ""}</td>
    <td class="num">${s.hp}%</td>
    <td><div class="row-actions">
      <button class="mini" data-load="${i}">载入</button>
      <button class="mini" data-del="${i}">删除</button></div></td>
  </tr>`).join("");
  return `<div class="sim-card compare">
    <h3>对比（${SIM.saved.length}）</h3>
    <div class="table-wrap"><table><thead><tr>
      <th>配置</th><th>技能</th><th>环境</th><th>伤害</th><th>剩余</th><th></th>
    </tr></thead><tbody>${rows}</tbody></table></div>
  </div>`;
}

function renderDamage() {
  $("#main").innerHTML = `
    <div class="toolbar"><div class="count">伤害模拟 · 与引擎 DamageModel 同一实现，改动即时计算</div></div>
    <div class="sim-grid">${simSide("attacker", "攻击方")}${simCenter()}${simSide("defender", "防御方")}</div>
    <div id="sim-compare">${renderCompare()}</div>`;
  bindSim();
}

function bindSim() {
  bindCombos();
  $$("#main [data-sim]").forEach((el) => {
    el.onchange = () => { readSim(); renderDamage(); simCalc(); };
  });
  $$("#main [data-talent]").forEach((el) => {
    el.onchange = () => { readTalents(); simCalc(); };
  });
  $$("#main [data-status]").forEach((b) => {
    b.onclick = () => {
      const [side, id] = b.dataset.status.split(":");
      const list = SIM.cfg[side].statuses;
      const i = list.indexOf(id);
      if (i >= 0) list.splice(i, 1); else list.push(id);
      renderDamage();
      simCalc();
    };
  });
  const rnd = $("#sim-random");
  if (rnd) rnd.onclick = () => {
    SIM.cfg.options.random = !SIM.cfg.options.random;
    renderDamage();
    simCalc();
  };
  const save = $("#sim-save");
  if (save) save.onclick = simSave;
  $$("#main [data-load]").forEach((b) => {
    b.onclick = () => {
      SIM.cfg = JSON.parse(JSON.stringify(SIM.saved[Number(b.dataset.load)].cfg));
      renderDamage();
      simCalc();
    };
  });
  $$("#main [data-del]").forEach((b) => {
    b.onclick = () => {
      SIM.saved.splice(Number(b.dataset.del), 1);
      localStorage.setItem("rocoSimSaved", JSON.stringify(SIM.saved));
      renderDamage();
    };
  });
}

function readSim() {
  $$("#main [data-sim]").forEach((el) => {
    const path = el.dataset.sim.split(".");
    let obj = SIM.cfg;
    for (let i = 0; i < path.length - 1; i += 1) {
      if (typeof obj[path[i]] !== "object" || obj[path[i]] === null) obj[path[i]] = {};
      obj = obj[path[i]];
    }
    const key = path[path.length - 1];
    obj[key] = el.type === "number" ? Number(el.value) || 0 : el.value;
  });
}

function readTalents() {
  ["attacker", "defender"].forEach((side) => { SIM.cfg[side].talent = {}; });
  $$("#main [data-talent]").forEach((el) => {
    const [side, key] = el.dataset.talent.split(".");
    const v = Number(el.value) || 0;
    if (v) SIM.cfg[side].talent[key] = v;
  });
}

function simSchedule() {
  clearTimeout(SIM.timer);
  SIM.timer = setTimeout(simCalc, 200);
}

async function simCalc() {
  if (state.view !== "damage") return;
  try {
    SIM.result = await api("/api/damage/simulate", {
      method: "POST", body: JSON.stringify(SIM.cfg),
    });
    const box = $("#sim-result");
    if (box) box.innerHTML = renderSimResult();
  } catch (e) { toast(e.message, true); }
}

function simSave() {
  const r = SIM.result;
  if (!r || r.is_attack === false) return;
  const atk = simMetaItem("pets", SIM.cfg.attacker.pet_id);
  const dfn = simMetaItem("pets", SIM.cfg.defender.pet_id);
  const envName = WEATHER_NAMES[SIM.cfg.environment.weather] || "";
  SIM.saved.unshift({
    attacker: atk ? atk.name : SIM.cfg.attacker.pet_id,
    defender: dfn ? dfn.name : SIM.cfg.defender.pet_id,
    move: r.move.name, env: envName,
    damage: r.total, min: r.total_min, max: r.total_max, hp: r.hp_percent,
    cfg: JSON.parse(JSON.stringify(SIM.cfg)),
  });
  SIM.saved = SIM.saved.slice(0, 12);
  localStorage.setItem("rocoSimSaved", JSON.stringify(SIM.saved));
  renderDamage();
  toast("已加入对比");
}
