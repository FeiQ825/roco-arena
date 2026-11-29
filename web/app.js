const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];

const state = { elements: [], species: [], moves: [], teams: [],
                replays: [], replay: null, replayIndex: 0,
                configs: [], config: null };

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (res.status === 204) return null;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `${res.status} ${res.statusText}`);
  return data;
}

let toastTimer;
function toast(msg, isError = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = `toast show${isError ? " error" : ""}`;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.className = "toast"), 3200);
}

function statLine(sp) {
  return `HP ${sp.base_hp} · 攻 ${sp.base_atk} · 防 ${sp.base_defense} · 魔攻 ${sp.base_spatk} · 魔防 ${sp.base_spdef} · 速 ${sp.base_speed}`;
}

async function loadHealth() {
  try {
    const h = await api("/api/health");
    const c = h.counts;
    $("#health").textContent = `数据库 v${h.meta.schema_version} · 精灵 ${c.species} · 技能 ${c.moves} · 队伍 ${c.teams}`;
  } catch (e) {
    $("#health").textContent = `数据库未就绪：${e.message}`;
  }
}

async function loadElements() {
  const rows = await api("/api/config/elements");
  state.elements = rows;
  const opts = rows.map(r => `<option value="${esc(r.id)}">${esc(r.data.name_zh)}</option>`).join("");
  $$(".element-select").forEach(sel => (sel.innerHTML = opts));
  $("#species-element").innerHTML = `<option value="">全部系别</option>${opts}`;
  $("#move-element").innerHTML = `<option value="">全部系别</option>${opts}`;
}

async function loadSpecies() {
  const q = encodeURIComponent($("#species-search").value.trim());
  const element = encodeURIComponent($("#species-element").value);
  const rows = await api(`/api/species?q=${q}&element=${element}&limit=200`);
  state.species = rows;
  $("#species-count").textContent = `${rows.length} 条`;
  $("#species-list").innerHTML = rows.map(sp => `
    <div class="card" data-id="${esc(sp.id)}">
      <div class="name">${esc(sp.name_zh)}</div>
      <div class="id">${esc(sp.id)}</div>
      <div>${(sp.elements || []).map(e => `<span class="badge">${esc(e)}</span>`).join("")}</div>
      <div class="stats">HP ${sp.base_hp} · 攻 ${sp.base_atk} · 速 ${sp.base_speed}</div>
    </div>`).join("") || `<p class="muted">没有匹配的精灵</p>`;
  $$("#species-list .card").forEach(card => card.onclick = () => showSpecies(card.dataset.id));
}

async function showSpecies(id) {
  try {
    const sp = await api(`/api/species/${encodeURIComponent(id)}`);
    const moves = (sp.moves || []).slice(0, 80).map(m =>
      `<tr><td>${esc(m.name_zh)}</td><td>${esc(m.element)}</td><td>${esc(m.category)}</td><td>${m.power ?? "-"}</td><td>${m.energy_cost}</td></tr>`
    ).join("");
    $("#species-detail").innerHTML = `
      <h3>${esc(sp.name_zh)} <span class="muted">${esc(sp.id)}</span></h3>
      <div>${(sp.elements || []).map(e => `<span class="badge">${esc(e)}</span>`).join("")}</div>
      <p class="muted">${statLine(sp)} · 总计 ${sp.base_total ?? "-"}</p>
      <p><strong>进化链</strong>：${esc(sp.evolution_chain_id || "-")}</p>
      <p><strong>形态</strong>：${(sp.forms || []).map(f => `${esc(f.name_zh)}${f.weight_min != null ? ` · ${f.weight_min}–${f.weight_max}kg` : ""}`).join("；") || "-"}</p>
      <p><strong>可学技能</strong>（${sp.moves.length}）</p>
      <div style="max-height:45vh;overflow:auto">
        <table><thead><tr><th>技能</th><th>系</th><th>类别</th><th>威力</th><th>耗能</th></tr></thead><tbody>${moves}</tbody></table>
      </div>`;
  } catch (e) { toast(e.message, true); }
}

async function loadMoves() {
  const q = encodeURIComponent($("#move-search").value.trim());
  const element = encodeURIComponent($("#move-element").value);
  const category = encodeURIComponent($("#move-category").value);
  const rows = await api(`/api/moves?q=${q}&element=${element}&category=${category}&limit=500`);
  state.moves = rows;
  $("#move-count").textContent = `${rows.length} 条`;
  $("#move-list").innerHTML = rows.map(m => `
    <div class="row" data-id="${esc(m.id)}">
      <span class="grow"><strong>${esc(m.name_zh)}</strong> <span class="muted">${esc(m.id)}</span></span>
      <span class="badge">${esc(m.element)}</span>
      <span class="muted">${esc(m.category)}</span>
      <span class="muted">威力 ${m.power ?? "变化"} · 耗能 ${m.energy_cost}</span>
    </div>`).join("") || `<p class="muted">没有匹配的技能</p>`;
  $$("#move-list .row").forEach(row => row.onclick = () => showMove(row.dataset.id));
}

async function showMove(id) {
  try {
    const m = await api(`/api/moves/${encodeURIComponent(id)}`);
    const raw = m.raw || {};
    $("#move-detail").innerHTML = `
      <h3>${esc(m.name_zh)} <span class="muted">${esc(m.id)}</span></h3>
      <p>${esc(m.element)} · ${esc(m.category)} · 威力 ${m.power ?? "变化"} · 耗能 ${m.energy_cost} · 先手 ${m.priority}</p>
      <p>${esc(m.description || "")}</p>
      <p><strong>标签</strong>：${(m.tags || []).map(t => `<span class="badge">${esc(t)}</span>`).join("") || "-"}</p>
      <p><strong>效果</strong>：<code>${esc(JSON.stringify(raw.effects || []))}</code></p>
      <p><strong>公式</strong>：<code>${esc(JSON.stringify(raw.power_formula || null))}</code></p>
      <p><strong>审计</strong>：${esc(m.audit?.status || "未审计")}</p>`;
  } catch (e) { toast(e.message, true); }
}

async function loadTeams() {
  state.teams = await api("/api/teams");
  $("#team-list").innerHTML = state.teams.map(t => `
    <div class="row" data-id="${esc(t.team_id)}">
      <span class="grow"><strong>${esc(t.name)}</strong> <span class="muted">${esc(t.team_id)}</span></span>
      <span class="badge">${t.size} 只</span>
    </div>`).join("") || `<p class="muted">还没有队伍，点上面自动生成</p>`;
  $$("#team-list .row").forEach(row => row.onclick = () => showTeam(row.dataset.id));
}

async function showTeam(id) {
  try {
    const t = await api(`/api/teams/${encodeURIComponent(id)}`);
    $("#team-detail").innerHTML = `
      <h3>${esc(t.name)}</h3>
      <p class="muted">${esc(t.team_id)} · ${esc(t.rules_json)}</p>
      ${t.members.map(m => `
        <div style="border-top:1px solid var(--line);padding:8px 0">
          <strong>${esc(m.species_name)}</strong>
          <span class="muted">Lv.${m.level} · ${esc(m.nature || "-")} · 资质 ${esc(JSON.stringify(m.aptitude_json || {}))}</span>
          <div class="muted">${(m.moves || []).map(x => esc(x)).join(" / ")}</div>
        </div>`).join("")}`;
  } catch (e) { toast(e.message, true); }
}

async function generateTeam() {
  const seed = Number($("#team-seed").value || 0);
  const size = Number($("#team-size").value || 6);
  const magic_skill = $("#team-magic").value || null;
  const config_id = $("#team-config").value.trim() || "config0_official";
  try {
    $("#team-hint").textContent = "生成中…";
    const t = await api("/api/teams/generate", { method: "POST", body: JSON.stringify({ seed, size, magic_skill, config_id }) });
    toast(`已生成 ${t.name}`);
    await loadTeams();
    await showTeam(t.team_id);
    $("#team-hint").textContent = `seed ${seed} · ${size} 只${magic_skill ? ` · 魔法 ${magic_skill}` : ""}`;
  } catch (e) {
    $("#team-hint").textContent = e.message;
    toast(e.message, true);
  }
}

async function loadAudit() {
  const a = await api("/api/audit/summary");
  const status = Object.entries(a.by_status || {}).map(([k, v]) =>
    `<div class="card"><div class="name">${esc(k)}</div><div class="stats">${v} 个技能</div></div>`).join("");
  $("#audit-summary").innerHTML = `<div class="card"><div class="name">总计</div><div class="stats">${a.total} 个技能 · 已审计 ${a.audited}</div></div>${status}`;
  $("#audit-tags").innerHTML = Object.entries(a.by_tag || {}).slice(0, 30)
    .map(([k, v]) => `<span class="chip">${esc(k)} · ${v}</span>`).join("");
}

async function submitMove(ev) {
  ev.preventDefault();
  const f = ev.target;
  let effects;
  try { effects = JSON.parse(f.effects.value || "[]"); } catch { return toast("效果 JSON 解析失败", true); }
  const payload = {
    name_zh: f.name_zh.value.trim(), element: f.element.value, category: f.category.value,
    power: f.power.value === "" ? null : Number(f.power.value),
    energy_cost: Number(f.energy_cost.value || 0),
    priority: Number(f.priority.value || 0),
    description: f.description.value, effects,
  };
  try {
    const m = await api("/api/moves", { method: "POST", body: JSON.stringify(payload) });
    toast(`已添加技能 ${m.name_zh}`);
    f.reset();
    await loadMoves();
    await loadHealth();
  } catch (e) { toast(e.message, true); }
}

async function submitSpecies(ev) {
  ev.preventDefault();
  const f = ev.target;
  const payload = {
    name_zh: f.name_zh.value.trim(),
    id: f.id.value.trim() || null,
    elements: f.elements.value.split(",").map(s => s.trim()).filter(Boolean),
    base_stats: {
      hp: Number(f.hp.value), atk: Number(f.atk.value), defense: Number(f.defense.value),
      spatk: Number(f.spatk.value), spdef: Number(f.spdef.value), speed: Number(f.speed.value),
    },
    move_pool: f.move_pool.value.split(",").map(s => s.trim()).filter(Boolean),
  };
  try {
    const sp = await api("/api/species", { method: "POST", body: JSON.stringify(payload) });
    toast(`已添加精灵 ${sp.name_zh}`);
    f.reset();
    await loadSpecies();
    await loadHealth();
  } catch (e) { toast(e.message, true); }
}

function setupTabs() {
  $$(".tab").forEach(btn => btn.onclick = () => {
    $$(".tab").forEach(b => b.classList.toggle("active", b === btn));
    $$(".panel").forEach(p => p.classList.toggle("active", p.id === `tab-${btn.dataset.tab}`));
  });
}

async function loadPlayerMagics() {
  const rows = await api("/api/player-magics");
  $("#team-magic").innerHTML = `<option value="">随机</option>` + rows.map(r =>
    `<option value="${esc(r.skill_id)}">${esc(r.name_zh)}（${esc(r.requirement)}）</option>`
  ).join("");
}

async function loadReplays() {
  state.replays = await api("/api/replays");
  $("#replay-select").innerHTML = `<option value="">选择回放文件</option>` +
    state.replays.map(r => `<option value="${esc(r.replay_id)}">${esc(r.name)} · ${r.battle_count} 局</option>`).join("");
  $("#replay-list").innerHTML = state.replays.map(r => `
    <div class="row" data-id="${esc(r.replay_id)}">
      <span class="grow"><strong>${esc(r.name)}</strong>
        <span class="muted">${esc(r.replay_id)} · ${esc(r.config_id || "-")}</span></span>
      <span class="badge">${r.battle_count} 局</span>
    </div>`).join("") || `<p class="muted">还没有回放文件</p>`;
  $$("#replay-list .row").forEach(row => row.onclick = () => loadReplay(row.dataset.id));
}

async function loadReplay(id) {
  try {
    state.replay = await api(`/api/replays/${encodeURIComponent(id)}`);
    state.replayIndex = 0;
    $("#replay-select").value = id;
    $("#replay-count").textContent = `${state.replay.battles.length} 局 · ${state.replay.config_id || "-"}`;
    renderReplayBattle();
  } catch (e) { toast(e.message, true); }
}

function renderReplayBattle() {
  const doc = state.replay;
  if (!doc || !doc.battles?.length) {
    $("#replay-detail").innerHTML = `<p class="muted">没有对局</p>`;
    return;
  }
  const n = doc.battles.length;
  state.replayIndex = Math.max(0, Math.min(n - 1, state.replayIndex));
  const b = doc.battles[state.replayIndex];
  $("#replay-index").value = state.replayIndex + 1;
  $("#replay-count").textContent = `第 ${state.replayIndex + 1} / ${n} 局`;
  const evs = (b.events || []).slice(-120).map(e =>
    `<div class="muted" style="font-family:monospace">#${esc(e.seq ?? "")} T${esc(e.turn ?? "")} ${esc(e.kind || "")} ${esc(e.side || "")} ${esc(e.name_zh || e.buff_id || e.effect_id || "")} ${esc(e.amount ?? e.damage ?? "")}</div>`
  ).join("");
  $("#replay-detail").innerHTML = `
    <h3>${esc(doc.name)} · 第 ${state.replayIndex + 1} 局</h3>
    <p class="muted">${esc(b.battle_id)} · seed ${esc(b.seed)} · ${esc(b.config_id || "-")}</p>
    <p>胜者 <strong>${esc(b.winner || "平局/未结束")}</strong> · ${esc(b.turns)} 回合 · hash ${esc((b.state_hash || "").slice(0, 16))}</p>
    <div style="max-height:60vh;overflow:auto">${evs || `<p class="muted">无事件</p>`}</div>`;
}

function replayStep(delta) {
  if (!state.replay) return;
  state.replayIndex += delta;
  renderReplayBattle();
}

async function exportReplayBattle() {
  if (!state.replay) return;
  const id = encodeURIComponent(state.replay.replay_id);
  window.location = `/api/replays/${id}/battles/${state.replayIndex}/export`;
}

async function createReplaySeries() {
  try {
    $("#replay-hint").textContent = "生成中…";
    const payload = {
      team_a: $("#series-a").value.trim(), team_b: $("#series-b").value.trim(),
      count: Number($("#series-count").value || 1),
      config_id: $("#series-config").value.trim() || "config0_official",
    };
    const r = await api("/api/replays/series", { method: "POST", body: JSON.stringify(payload) });
    toast(`已生成 ${r.battle_count} 局回放`);
    await loadReplays();
    await loadReplay(r.replay_id);
    $("#replay-hint").textContent = `${r.battle_count} 局 · ${r.replay_id}`;
  } catch (e) { $("#replay-hint").textContent = e.message; toast(e.message, true); }
}

async function loadPVPConfigs() {
  state.configs = await api("/api/pvp-configs");
  $("#config-select").innerHTML = `<option value="">选择 PVP 配置</option>` +
    state.configs.map(c => `<option value="${esc(c.id)}">${esc(c.name)}${c.locked ? "（锁死）" : ""}</option>`).join("");
  $("#config-detail").innerHTML = state.configs.map(c => `
    <div class="row" data-id="${esc(c.id)}">
      <span class="grow"><strong>${esc(c.name)}</strong> <span class="muted">${esc(c.id)}</span></span>
      <span class="badge">${c.locked ? "锁死" : "可编辑"}</span>
    </div>`).join("");
  $$("#config-detail .row").forEach(row => row.onclick = () => showPVPConfig(row.dataset.id));
}

async function showPVPConfig(id) {
  try {
    const c = await api(`/api/pvp-configs/${encodeURIComponent(id)}`);
    state.config = c;
    $("#config-select").value = id;
    $("#config-json").value = JSON.stringify(c.data, null, 2);
    $("#config-detail").innerHTML = `<h3>${esc(c.name)}</h3>
      <p class="muted">${esc(c.id)} · ${c.locked ? "锁死（不可修改）" : "自定义"}</p>
      <p class="muted">${esc(c.data.description || "")}</p>`;
  } catch (e) { toast(e.message, true); }
}

async function savePVPConfig() {
  let doc;
  try { doc = JSON.parse($("#config-json").value); } catch { return toast("JSON 解析失败", true); }
  try {
    const r = await api("/api/pvp-configs", { method: "POST", body: JSON.stringify(doc) });
    toast(`已保存 ${r.id}`);
    await loadPVPConfigs();
    await showPVPConfig(r.id);
  } catch (e) { toast(e.message, true); }
}

async function deletePVPConfig() {
  const id = $("#config-select").value;
  if (!id) return;
  try {
    await api(`/api/pvp-configs/${encodeURIComponent(id)}`, { method: "DELETE" });
    toast(`已删除 ${id}`);
    await loadPVPConfigs();
  } catch (e) { toast(e.message, true); }
}

function debounce(fn, ms = 220) {
  let t; return (...args) => { clearTimeout(t); t = setTimeout(() => fn(...args), ms); };
}

(async function init() {
  setupTabs();
  await loadHealth();
  try { await loadPlayerMagics(); } catch (e) { toast(e.message, true); }
  try {
    await loadElements();
    await Promise.all([loadSpecies(), loadMoves(), loadTeams(), loadAudit(),
                       loadReplays(), loadPVPConfigs()]);
  } catch (e) { toast(e.message, true); }
  $("#species-search").oninput = debounce(loadSpecies);
  $("#species-element").onchange = loadSpecies;
  $("#move-search").oninput = debounce(loadMoves);
  $("#move-element").onchange = loadMoves;
  $("#move-category").onchange = loadMoves;
  $("#team-generate").onclick = generateTeam;
  $("#replay-load").onclick = () => { const id = $("#replay-select").value; if (id) loadReplay(id); };
  $("#replay-prev").onclick = () => replayStep(-1);
  $("#replay-next").onclick = () => replayStep(1);
  $("#replay-go").onclick = () => {
    if (!state.replay) return;
    state.replayIndex = Math.max(0, Number($("#replay-index").value || 1) - 1);
    renderReplayBattle();
  };
  $("#replay-export").onclick = exportReplayBattle;
  $("#series-create").onclick = createReplaySeries;
  $("#config-load").onclick = () => {
    const id = $("#config-select").value; if (id) showPVPConfig(id);
  };
  $("#config-save").onclick = savePVPConfig;
  $("#config-delete").onclick = deletePVPConfig;
  $("#form-move").onsubmit = submitMove;
  $("#form-species").onsubmit = submitSpecies;
})();
