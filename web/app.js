"use strict";
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));

const state = { settings: {}, jobs: new Map(), history: [], info: null, mode: "video", plSel: new Set() };

async function api(path, body) {
  const r = await fetch(path, body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body)
  });
  const d = await r.json().catch(() => ({}));
  if (!r.ok || d.error) { const e = new Error(d.error || `HTTP ${r.status}`); e.hint = d.hint || {}; throw e; }
  return d;
}

function toast(msg, kind = "") {
  const t = document.createElement("div");
  t.className = `toast ${kind}`;
  t.textContent = msg;
  $("#toasts").append(t);
  setTimeout(() => t.remove(), 4200);
}

const fmtDur = s => {
  if (!s && s !== 0) return "";
  s = Math.round(s); const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), x = s % 60;
  return h ? `${h}:${String(m).padStart(2, "0")}:${String(x).padStart(2, "0")}` : `${m}:${String(x).padStart(2, "0")}`;
};

/* ---------- navegação ---------- */
function show(view) {
  $$(".nav").forEach(b => b.classList.toggle("on", b.dataset.view === view));
  $$(".view").forEach(v => v.classList.toggle("on", v.id === `view-${view}`));
  if (view === "download") requestAnimationFrame(() => fitUrl());
}
$$(".nav").forEach(b => b.onclick = () => show(b.dataset.view));

/* ---------- estado inicial + eventos ---------- */
async function boot() {
  const s = await api("/api/state");
  state.settings = s.settings;
  state.history = s.history;
  s.jobs.forEach(j => state.jobs.set(j.id, j));
  $("#engineInfo").textContent = `yt-dlp ${s.version}${s.ffmpeg ? " · ffmpeg ok" : " · SEM ffmpeg"}`;
  if (s.sites) $("#siteCount").textContent = `${s.sites.toLocaleString("pt-BR")}`;
  fillSettings();
  applyDefaults();
  renderHealth(s.health || []);
  api("/api/browser").then(renderBrowser).catch(() => {});
  loadBrowsers();
  renderJobs(); renderHistory();
  if (!location.search.includes("nosse")) connect();   // ?nosse = captura de tela/testes
  if (Notification && Notification.permission === "default") Notification.requestPermission().catch(() => {});
  $("#aboutText").textContent = `Capta ${s.app_version} · ` + $("#aboutText").textContent;
  if (!state.settings.terms_accepted) showTerms();
  else if (state.settings.check_updates) checkAppUpdate(false);
}

/* ---------- modal ---------- */
function modal(title, bodyHtml, buttons) {
  $("#modalTitle").textContent = title;
  $("#modalBody").innerHTML = bodyHtml;
  const box = $("#modalBtns"); box.innerHTML = "";
  for (const b of buttons) {
    const el = document.createElement("button");
    el.className = b.primary ? "primary" : "ghost";
    el.textContent = b.label;
    el.onclick = async () => { if (await b.action?.() !== false) $("#modal").hidden = true; };
    box.append(el);
  }
  $("#modal").hidden = false;
}

function showTerms() {
  modal("Antes de começar",
    "O Capta é uma ferramenta para baixar mídia que você tem direito de baixar: conteúdo seu, de domínio público, com licença livre ou para uso pessoal onde a lei permite.\n\n" +
    "Você é o único responsável pelo que baixa e pelo uso que faz dos arquivos, incluindo respeitar direitos autorais e os termos de uso de cada site. O Capta não hospeda, não distribui e não é afiliado a nenhum site ou serviço.",
    [{ label: "Sair", action: () => api("/api/quit", {}).then(() => window.close()) },
     { label: "Entendi e concordo", primary: true, action: async () => {
        state.settings = await api("/api/settings", { terms_accepted: true });
        if (state.settings.check_updates) checkAppUpdate(false);
      } }]);
}

async function checkAppUpdate(manual) {
  let u;
  try { u = await api("/api/app-update" + (manual ? "?force=1" : "")); }
  catch (e) { if (manual) $("#appUpdMsg").textContent = "Falha ao procurar: " + e.message; return; }
  const msg = $("#appUpdMsg");
  if (!u.enabled) { if (manual) msg.textContent = "Esta cópia não tem um endereço de atualização configurado."; return; }
  if (u.error && !u.latest) { if (manual) msg.textContent = "Sem conexão com o GitHub agora."; return; }
  if (!u.newer) { if (manual) msg.textContent = `Você já está na versão mais nova (${u.current}).`; return; }
  if (!manual && state.settings.skip_version === u.latest) return;
  msg.textContent = `Nova versão ${u.latest} disponível.`;
  const notes = u.notes ? `<p class="muted">Novidades:</p>${esc(u.notes)}` : "";
  const busy = [...state.jobs.values()].some(j => j.status === "running");
  const warn = busy ? "\n\n<b>Há downloads em andamento.</b> Eles serão pausados e retomados depois da atualização." : "";
  modal(`Nova versão do Capta: ${esc(u.latest)}`,
    `Você está na versão ${esc(u.current)}. Quer atualizar agora?${warn}\n\n${notes}`,
    [{ label: "Pular esta versão", action: async () => { state.settings = await api("/api/settings", { skip_version: u.latest }); } },
     { label: "Depois" },
     { label: "Atualizar", primary: true, action: () => installAppUpdate(u) }]);
}

async function installAppUpdate(u) {
  if (!u.can_install) {          // rodando do código-fonte, ou versão sem instalador: abre a página
    window.open(u.page, "_blank");
    return;
  }
  try { await api("/api/app-update/install", {}); }
  catch (e) { toast("Atualização falhou: " + e.message, "err"); return; }
  modal("Baixando atualização…", `<progress id="updBar" max="1" value="0"></progress><div class="muted small" id="updTxt"></div>`, []);
  const t = setInterval(async () => {
    const p = await api("/api/app-update/progress").catch(() => null);
    if (!p) { clearInterval(t); $("#modalTitle").textContent = "Instalando… o Capta vai reabrir sozinho."; return; }
    if (p.total) { $("#updBar").value = p.done / p.total; $("#updTxt").textContent = `${(p.done / 1048576).toFixed(0)} de ${(p.total / 1048576).toFixed(0)} MB`; }
    if (p.state === "ready") { clearInterval(t); $("#modalTitle").textContent = "Instalando… o Capta vai reabrir sozinho."; }
    if (p.state === "error") { clearInterval(t); $("#modal").hidden = true; toast("Atualização falhou: " + p.error, "err"); }
  }, 700);
  return false;
}
$("#appUpdBtn").onclick = () => { $("#appUpdMsg").textContent = "Procurando…"; checkAppUpdate(true); };

function connect() {
  const es = new EventSource("/api/events");
  es.onmessage = ev => {
    const { type, data } = JSON.parse(ev.data);
    if (type === "job") { state.jobs.set(data.id, data); renderJob(data); updateCounts(); }
    else if (type === "removed") { state.jobs.delete(data); $(`#job-${data}`)?.remove(); updateCounts(); }
    else if (type === "order") { renderJobs(); }
    else if (type === "history") { state.history.unshift(data); renderHistory(); }
    else if (type === "subs") { window.onSubsEvent?.(data); }
    else if (type === "capture") { const had = cap.candidates?.length || 0; cap = data; renderCapture();
      if (data.candidates.length > had && had === 0) { show("download"); toast("🎯 Vídeo encontrado!", "ok"); } }
    else if (type === "library") {
      if (typeof loadLibrary === "function" && $("#view-library").classList.contains("on") && $("#player").hidden) loadLibrary(true);
      else if (typeof lib !== "undefined") lib.loaded = false;
    }
    else if (type === "notify") {
      toast(`✓ ${data.body}`, "ok");
      if (state.settings.notify && document.hidden && window.Notification?.permission === "granted")
        new Notification(data.title, { body: data.body, icon: "icon.svg" });
    }
  };
  es.onerror = () => { es.close(); setTimeout(connect, 2000); };
}

/* ---------- baixar ---------- */
const urlEl = $("#url");
// altura automática da caixa do link; só mede quando está visível (escondida, a altura medida seria 0)
function fitUrl() {
  if (!urlEl.offsetParent) return;
  urlEl.style.height = "auto";
  const h = urlEl.scrollHeight;
  urlEl.style.height = Math.min(h, 160) + "px";
  urlEl.style.overflowY = h > 160 ? "auto" : "hidden";
}
urlEl.addEventListener("input", fitUrl);
addEventListener("resize", fitUrl);
urlEl.addEventListener("keydown", e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); analyze(); } });
urlEl.addEventListener("paste", () => setTimeout(() => { if (urls().length === 1) analyze(); }, 30));

function urls() {
  return urlEl.value.split(/[\s,]+/).map(s => s.trim()).filter(s => /^https?:\/\//i.test(s));
}

$("#pasteBtn").onclick = async () => {
  let t = "";
  try { t = await navigator.clipboard.readText(); } catch { t = (await api("/api/clipboard")).text; }
  if (t) { urlEl.value = t.trim(); urlEl.dispatchEvent(new Event("input")); if (urls().length === 1) analyze(); }
};
$("#analyzeBtn").onclick = analyze;

async function analyze() {
  const list = urls();
  $("#errorBox").hidden = true;
  if (!list.length) { toast("Cole um link válido (http…)", "err"); return; }
  if (list.length > 1) {
    // vários links: vai direto pra fila com as opções atuais
    state.info = { type: "multi", entries: list.map(u => ({ url: u, title: u })) };
    renderPreview();
    return;
  }
  $("#preview").hidden = true;
  $("#analyzing").hidden = false;
  $("#analyzeBtn").disabled = true;
  try {
    state.info = await api("/api/info", { url: list[0] });
    renderPreview();
  } catch (e) {
    $("#errorBox").innerHTML = esc(e.message) + hintHTML(e.hint);
    $("#errorBox").hidden = false;
  } finally {
    $("#analyzing").hidden = true;
    $("#analyzeBtn").disabled = false;
  }
}

function renderPreview() {
  const i = state.info;
  $("#preview").hidden = false;
  $("#pvThumb").src = i.thumbnail || "icon.svg";
  $("#pvTitle").textContent = i.type === "multi" ? `${i.entries.length} links` : i.title;
  $("#pvSite").textContent = i.type === "playlist" ? "Playlist" : i.type === "multi" ? "Vários links" : (i.extractor || "");
  const sub = [i.uploader, fmtDur(i.duration), i.is_live ? "🔴 AO VIVO" : "",
    i.heights?.length ? `até ${i.heights[0]}p` : ""].filter(Boolean).join(" · ");
  $("#pvSub").textContent = sub;

  const q = $("#oQuality");
  const hs = (i.heights?.length ? i.heights : [2160, 1440, 1080, 720, 480, 360]).filter(h => h >= 144);
  q.innerHTML = `<option value="best">Melhor disponível</option>` +
    [...new Set(hs)].map(h => `<option value="${h}">${h}p${h >= 2160 ? " 4K" : h >= 1440 ? " 2K" : h >= 720 ? " HD" : ""}</option>`).join("");
  q.value = [...q.options].some(o => o.value === String(state.settings.video_quality)) ? state.settings.video_quality : "best";
  $("#oLive").closest("label").hidden = !i.is_live;

  const isList = i.type === "playlist" || i.type === "multi";
  $("#plWrap").hidden = !isList;
  if (isList) {
    state.plSel = new Set(i.entries.map((_, k) => k));
    $("#plAsOne").closest("label").hidden = i.type !== "playlist";
    renderPl();
  }
}

function renderPl() {
  const f = $("#plFilter").value.toLowerCase();
  const es = state.info.entries;
  $("#plList").innerHTML = es.map((e, k) => (!f || e.title.toLowerCase().includes(f)) ? `
    <label class="pl-item"><input type="checkbox" data-k="${k}" ${state.plSel.has(k) ? "checked" : ""}>
      ${e.thumbnail ? `<img loading="lazy" src="${esc(e.thumbnail)}">` : ""}
      <span class="t">${k + 1}. ${esc(e.title)}</span><span class="muted small">${fmtDur(e.duration)}</span></label>` : "").join("");
  $("#plCount").textContent = `${state.plSel.size} de ${es.length} selecionados`;
}
$("#plList").addEventListener("change", e => {
  const k = +e.target.dataset.k; e.target.checked ? state.plSel.add(k) : state.plSel.delete(k);
  $("#plCount").textContent = `${state.plSel.size} de ${state.info.entries.length} selecionados`;
});
$("#plFilter").oninput = renderPl;
$("#plAll").onclick = () => { state.info.entries.forEach((_, k) => state.plSel.add(k)); renderPl(); };
$("#plNone").onclick = () => { state.plSel.clear(); renderPl(); };

$$("#modeSeg button").forEach(b => b.onclick = () => setMode(b.dataset.mode));
function setMode(m) {
  state.mode = m;
  $$("#modeSeg button").forEach(b => b.classList.toggle("on", b.dataset.mode === m));
  $("#videoOpts").hidden = m !== "video";
  $("#audioOpts").hidden = m !== "audio";
}

function applyDefaults() {
  const s = state.settings;
  setMode(s.mode || "video");
  $("#oContainer").value = s.video_container; $("#oCodec").value = s.video_codec;
  $("#oAudioFmt").value = s.audio_format; $("#oAudioQ").value = s.audio_quality;
  $("#oSubs").checked = s.subtitles; $("#oSponsor").checked = s.sponsorblock_remove;
  $("#oAI").value = s.ai_subtitles || "off";
  $("#oThumb").checked = s.embed_thumbnail; $("#oMeta").checked = s.embed_metadata;
  $("#oDir").value = s.output_dir; $("#clipWatch").checked = s.clipboard_watch;
}

function collectOptions(modeOverride) {
  const sched = $("#oSchedule").value;
  return {
    mode: modeOverride || state.mode,
    video_quality: $("#oQuality").value || state.settings.video_quality,
    video_container: $("#oContainer").value,
    video_codec: $("#oCodec").value,
    audio_format: $("#oAudioFmt").value,
    audio_quality: $("#oAudioQ").value,
    subtitles: $("#oSubs").checked,
    ai_subtitles: $("#oAI").value,
    sponsorblock_remove: $("#oSponsor").checked,
    embed_thumbnail: $("#oThumb").checked,
    embed_metadata: $("#oMeta").checked,
    live_from_start: $("#oLive").checked,
    output_dir: $("#oDir").value || state.settings.output_dir,
    trim_start: $("#oTrimStart").value.trim(),
    trim_end: $("#oTrimEnd").value.trim(),
    start_at: sched ? new Date(sched).getTime() / 1000 : null,
  };
}

async function enqueue(paused = false, modeOverride) {
  const i = state.info;
  let items;
  if (i.type === "playlist" && $("#plAsOne").checked && state.plSel.size === i.entries.length) {
    items = [{ url: i.url, title: i.title, thumbnail: i.thumbnail, playlist: true }];
  } else if (i.type === "playlist" || i.type === "multi") {
    items = [...state.plSel].sort((a, b) => a - b).map(k => i.entries[k])
      .map(e => ({ url: e.url, title: e.title, thumbnail: e.thumbnail }));
  } else {
    items = [{ url: i.url, title: i.title, thumbnail: i.thumbnail,
      referer: i.referer, user_agent: i.user_agent, page_url: i.page_url }];
  }
  if (!items.length) { toast("Nenhum item selecionado", "err"); return; }
  const opts = collectOptions(modeOverride);
  if (paused) opts.auto_start = false;
  const r = await api("/api/download", { items, options: opts });
  toast(`${r.ids.length} download(s) na fila`, "ok");
  urlEl.value = ""; urlEl.dispatchEvent(new Event("input"));
  $("#preview").hidden = true;
  $("#oTrimStart").value = $("#oTrimEnd").value = $("#oSchedule").value = "";
  show("queue");
}
$("#downloadBtn").onclick = () => enqueue(false).catch(e => toast(e.message, "err"));
$("#addPaused").onclick = () => enqueue(true).catch(e => toast(e.message, "err"));

async function quick(mode) {
  const list = urls();
  if (!list.length) { toast("Cole um link primeiro", "err"); return; }
  const items = list.map(u => ({ url: u, title: u, playlist: /[?&]list=|\/playlist|\/sets\//.test(u) && !/[?&]v=/.test(u) }));
  const r = await api("/api/download", { items, options: { mode } });
  toast(`${r.ids.length} download(s) iniciado(s)`, "ok");
  urlEl.value = ""; urlEl.dispatchEvent(new Event("input"));
  show("queue");
}
$("#quickVideo").onclick = () => quick("video").catch(e => toast(e.message, "err"));
$("#quickAudio").onclick = () => quick("audio").catch(e => toast(e.message, "err"));

$("#oDirBtn").onclick = async () => {
  const { path } = await api("/api/pick-folder", { initial: $("#oDir").value });
  if (path) $("#oDir").value = path;
};

/* ---------- monitor da área de transferência ---------- */
let lastClip = "", clipTimer = null;
$("#clipWatch").onchange = e => { saveSetting("clipboard_watch", e.target.checked); setClipWatch(e.target.checked); };
function setClipWatch(on) {
  clearInterval(clipTimer);
  if (!on) return;
  clipTimer = setInterval(async () => {
    try {
      const { text } = await api("/api/clipboard");
      const t = (text || "").trim();
      if (t && t !== lastClip && /^https?:\/\/\S+$/i.test(t)) {
        const first = lastClip === "";
        lastClip = t;
        if (first) return;
        urlEl.value = t; urlEl.dispatchEvent(new Event("input"));
        show("download"); analyze();
      }
    } catch {}
  }, 1500);
}

/* ---------- fila ---------- */
const ICONS = {
  pause: '<path d="M8 5v14M16 5v14"/>', resume: '<path d="m7 4 13 8-13 8z"/>', retry: '<path d="M4 4v6h6M20 20v-6h-6"/><path d="M5 15a8 8 0 0 0 14 2M19 9A8 8 0 0 0 5 7"/>',
  cancel: '<path d="M6 6l12 12M18 6 6 18"/>', remove: '<path d="M4 7h16M10 11v6m4-6v6M6 7l1 13h10l1-13M9 7V4h6v3"/>',
  folder: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>', play: '<path d="m7 4 13 8-13 8z"/>',
  up: '<path d="m6 15 6-6 6 6"/>',
  ai: '<rect x="3" y="6" width="18" height="12" rx="2"/><path d="M7 14h4M13 14h4M7 11h2M11 11h6"/>', copy: '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V5a1 1 0 0 0-1-1H5a1 1 0 0 0-1 1v10a1 1 0 0 0 1 1h3"/>',
};
const icon = (a, title) => `<button class="icon" data-act="${a}" title="${title}"><svg viewBox="0 0 24 24">${ICONS[a]}</svg></button>`;
const STATUS = { queued: "Na fila", scheduled: "Agendado", running: "Baixando", paused: "Pausado", done: "Concluído", error: "Erro", canceled: "Cancelado" };

function jobHTML(j) {
  let acts = "";
  if (j.status === "running" || j.status === "queued" || j.status === "scheduled") acts += icon("pause", "Pausar");
  if (j.status === "paused" || j.status === "canceled") acts += icon("resume", "Retomar");
  if (j.status === "error") acts += icon("retry", "Tentar de novo");
  if (j.status === "queued") acts += icon("up", "Subir na fila");
  if (j.status === "done" && j.files?.length) {
    acts += icon("play", "Abrir arquivo") + icon("folder", "Mostrar na pasta");
    if (isVideo(j.files.at(-1))) acts += icon("ai", "Gerar legenda pt-BR com IA");
  }
  if (j.kind !== "ai") acts += icon("copy", "Copiar link");
  acts += icon("remove", "Remover");
  const sched = j.status === "scheduled" && j.start_at ? `⏰ ${new Date(j.start_at * 1000).toLocaleString("pt-BR")}` : "";
  return `
    <img src="${esc(j.thumbnail || "icon.svg")}" alt="" loading="lazy" onerror="this.src='icon.svg'">
    <div style="min-width:0">
      <div class="t" title="${esc(j.title)}">${esc(j.title)}</div>
      <div class="info"><span class="badge ${j.status}">${STATUS[j.status] || j.status}</span>
        <span>${j.mode === "audio" ? "🎵" : "🎬"} ${esc(j.format || "")}</span>
        ${j.item_index ? `<span>item ${esc(j.item_index)}</span>` : ""}
        ${j.status === "running" ? `<span>${j.percent.toFixed(1)}%</span><span>${esc(j.size)}</span><span>${esc(j.speed)}</span><span>${j.eta ? "⏱ " + esc(j.eta) : ""}</span><span>${esc(j.stage)}</span>` : ""}
        ${sched}</div>
      <div class="bar"><i style="width:${j.status === "done" ? 100 : j.percent}%"></i></div>
      ${j.error ? `<div class="err">${esc(j.error)}</div>${j.status === "error" ? hintHTML(j.hint) : ""}` : ""}
      ${j.ai_note && !j.error ? `<div class="ainote">🤖 ${esc(j.ai_note)}</div>` : ""}
    </div>
    <div class="acts">${acts}</div>`;
}
const isVideo = f => /\.(mp4|mkv|webm|mov|m4v)$/i.test(f || "");
async function aiSubs(path, title, thumbnail) {
  try { await api("/api/ai-subs", { path, title, thumbnail }); toast("Gerando legenda pt-BR com IA…", "ok"); show("queue"); }
  catch (e) { toast(e.message, "err"); }
}

function renderJob(j) {
  let el = $(`#job-${j.id}`);
  if (!el) {
    el = document.createElement("div");
    el.id = `job-${j.id}`;
    $("#jobs").append(el);
  }
  el.className = `job ${j.status}`;
  el.innerHTML = jobHTML(j);
}
function renderJobs() {
  $("#jobs").innerHTML = "";
  state.jobs.forEach(renderJob);
  updateCounts();
}
function updateCounts() {
  const all = [...state.jobs.values()];
  const active = all.filter(j => ["running", "queued", "scheduled"].includes(j.status)).length;
  $("#qcount").hidden = !active; $("#qcount").textContent = active;
  $("#jobsEmpty").hidden = all.length > 0;
  const speed = all.filter(j => j.status === "running").map(j => parseSpeed(j.speed)).reduce((a, b) => a + b, 0);
  $("#speedTotal").textContent = speed ? `↓ ${humanBytes(speed)}/s` : "—";
}
const UNITS = { B: 1, KB: 1024, MB: 1024 ** 2, GB: 1024 ** 3 };
const parseSpeed = s => { const m = /([\d.]+)\s*(B|KB|MB|GB)/.exec(s || ""); return m ? +m[1] * UNITS[m[2]] : 0; };
const humanBytes = n => { for (const u of ["B", "KB", "MB", "GB"]) { if (n < 1024) return `${n.toFixed(1)} ${u}`; n /= 1024; } return `${n.toFixed(1)} TB`; };

$("#jobs").addEventListener("click", async e => {
  const b = e.target.closest("[data-act]"); if (!b) return;
  const id = b.closest(".job").id.slice(4), j = state.jobs.get(id), act = b.dataset.act;
  if (act === "folder") return api("/api/open", { path: j.files.at(-1), select: true });
  if (act === "play") return playPath(j.files.at(-1));
  if (act === "copy") { navigator.clipboard.writeText(j.url); return toast("Link copiado"); }
  if (act === "ai") return aiSubs(j.files.at(-1), j.title.replace(/^🤖 Legenda IA: /, ""), j.thumbnail);
  api("/api/job", { id, action: act }).catch(err => toast(err.message, "err"));
});
$$("[data-bulk]").forEach(b => b.onclick = () => api("/api/bulk", { action: b.dataset.bulk }));

/* ---------- histórico ---------- */
function renderHistory() {
  const f = ($("#hFilter").value || "").toLowerCase();
  $("#history").innerHTML = state.history.filter(h => !f || h.title.toLowerCase().includes(f)).slice(0, 300).map((h, k) => `
    <div class="job done" data-k="${state.history.indexOf(h)}">
      <img src="${esc(h.thumbnail || "icon.svg")}" loading="lazy" onerror="this.src='icon.svg'">
      <div style="min-width:0"><div class="t">${esc(h.title)}</div>
        <div class="info"><span>${h.mode === "audio" ? "🎵 Áudio" : "🎬 Vídeo"}</span><span>${new Date(h.date).toLocaleString("pt-BR")}</span>
        <span class="muted">${esc((h.files || []).at(-1) || "")}</span></div></div>
      <div class="acts">${icon("play", "Abrir")}${icon("folder", "Mostrar na pasta")}${isVideo((h.files || []).at(-1)) ? icon("ai", "Gerar legenda pt-BR com IA") : ""}${icon("retry", "Baixar de novo")}</div>
    </div>`).join("") || `<div class="empty">Nenhum download concluído ainda.</div>`;
}
$("#hFilter").oninput = renderHistory;
$("#hClear").onclick = async () => { if (confirm("Limpar o histórico? Os arquivos não são apagados.")) { await api("/api/history/clear", {}); state.history = []; renderHistory(); } };
$("#history").addEventListener("click", e => {
  const b = e.target.closest("[data-act]"); if (!b) return;
  const h = state.history[+b.closest("[data-k]").dataset.k];
  if (b.dataset.act === "play") playPath(h.files.at(-1));
  if (b.dataset.act === "folder") api("/api/open", { path: h.files.at(-1), select: true });
  if (b.dataset.act === "retry") { urlEl.value = h.url; show("download"); analyze(); }
  if (b.dataset.act === "ai") aiSubs(h.files.at(-1), h.title, h.thumbnail);
});

/* ---------- busca ---------- */
async function doSearch() {
  const q = $("#sQuery").value.trim(); if (!q) return;
  $("#sResults").innerHTML = `<div class="card loading"><div class="spinner"></div>Buscando…</div>`;
  try {
    const r = await api(`/api/search?q=${encodeURIComponent(q)}&site=${$("#sSite").value}`);
    $("#sResults").innerHTML = r.entries.map((e, k) => `
      <div class="res" data-k="${k}">
        <img src="${esc(e.thumbnail || "icon.svg")}" loading="lazy" onerror="this.src='icon.svg'">
        <div class="b"><div class="t">${esc(e.title)}</div><div class="muted small">${esc(e.uploader || "")} ${fmtDur(e.duration)}</div>
        <div class="row"><button class="ghost sm" data-m="video">🎬 Vídeo</button><button class="ghost sm" data-m="audio">🎵 MP3</button><button class="ghost sm" data-m="open">Opções</button></div></div>
      </div>`).join("") || `<div class="empty">Nada encontrado.</div>`;
    state.search = r.entries;
  } catch (e) { $("#sResults").innerHTML = `<div class="card error">${esc(e.message)}</div>`; }
}
$("#sBtn").onclick = doSearch;
$("#sQuery").onkeydown = e => { if (e.key === "Enter") doSearch(); };
$("#sResults").addEventListener("click", async e => {
  const b = e.target.closest("[data-m]"); if (!b) return;
  const it = state.search[+b.closest(".res").dataset.k];
  if (b.dataset.m === "open") { urlEl.value = it.url; show("download"); analyze(); return; }
  await api("/api/download", { items: [{ url: it.url, title: it.title, thumbnail: it.thumbnail }], options: { mode: b.dataset.m } });
  toast(`Na fila: ${it.title}`, "ok");
});

/* ---------- ajustes ---------- */
function fillSettings() {
  $$("[data-k]", $("#view-settings")).forEach(el => {
    const v = state.settings[el.dataset.k];
    if (el.type === "checkbox") el.checked = !!v; else el.value = v ?? "";
  });
  setClipWatch(state.settings.clipboard_watch);
}
let saveT;
async function saveSetting(k, v) {
  state.settings[k] = v;
  clearTimeout(saveT);
  saveT = setTimeout(async () => { state.settings = await api("/api/settings", state.settings); applyDefaults(); }, 300);
}
$$("[data-k]", $("#view-settings")).forEach(el => el.addEventListener("change", () => {
  const v = el.type === "checkbox" ? el.checked : el.type === "number" ? +el.value : el.value;
  saveSetting(el.dataset.k, v);
}));
$("#sOutDirBtn").onclick = async () => {
  const { path } = await api("/api/pick-folder", { initial: state.settings.output_dir });
  if (path) { $("#sOutDir").value = path; saveSetting("output_dir", path); }
};
$("#sOpenDir").onclick = () => api("/api/open", { path: state.settings.output_dir });
$("#sCookieBtn").onclick = async () => {
  const { path } = await api("/api/pick-file", {});
  if (path) { $('[data-k="cookies_file"]').value = path; saveSetting("cookies_file", path); }
};
$("#brOther").onclick = () => {
  const u = prompt("Endereço do site para entrar (ex.: https://www.site.com/login):", "https://");
  if (u && /^https?:\/\/.+\..+/.test(u)) openLogin(u);
};
$("#brImport").onclick = async () => {
  const b = $("#brImport"); b.disabled = true; b.textContent = "Importando…";
  try {
    const s = await api("/api/browser/import", { browser: $("#brFrom").value });
    renderBrowser(s); state.settings.cookies_browser = ""; fillSettings();
    toast(`Login importado (${s.imported} cookies). Já pode reabrir o navegador.`, "ok");
  } catch (e) { toast(e.message, "err"); }
  finally { b.disabled = false; b.textContent = "Importar login"; }
};
$("#brExport").onclick = async () => {
  try { const s = await api("/api/browser/export", {}); renderBrowser(s); toast(`Sessões atualizadas (${s.count} site(s))`, "ok"); }
  catch (e) { toast(e.message, "err"); }
};
$("#brClear").onclick = async () => {
  if (!confirm("Sair de todas as contas no navegador do Capta? (apaga o perfil e os cookies salvos)")) return;
  await api("/api/browser/clear", {}); renderBrowser({ has_cookies: false, domains: [] }); toast("Sessões apagadas");
};
$("#updateBtn").onclick = async () => {
  $("#updateMsg").textContent = "Atualizando…"; $("#updateBtn").disabled = true;
  try { const r = await api("/api/update", {}); $("#updateMsg").textContent = `Atualizado: ${r.version}`; $("#engineInfo").textContent = `yt-dlp ${r.version}`; }
  catch (e) { $("#updateMsg").textContent = e.message; }
  finally { $("#updateBtn").disabled = false; }
};

/* ---------- login nos sites (navegador do Capta) ---------- */
function hintHTML(h) {
  if (!h || !h.hint) return "";
  return `<div class="hintbox">💡 ${esc(h.hint)}${h.kind === "login"
    ? ` <button class="primary sm" data-login="${esc(h.site || "")}">Entrar no site</button>` : ""}${
    h.kind === "login" || h.kind === "browser_locked" ? ` <button class="ghost sm" data-goto="settings">Importar login do navegador</button>` : ""}${
    h.kind === "challenge" ? ` <button class="primary sm" data-capture="${esc(h.url || "")}">🎯 Abrir e capturar</button>` : ""}</div>`;
}
async function openLogin(site) {
  try {
    await api("/api/browser/login", { url: site || "https://x.com/login" });
    toast("Entre na sua conta na janela que abriu e depois FECHE essa janela. O Capta salva o login sozinho.", "ok");
    pollLogin();
  } catch (e) { toast(e.message, "err"); }
}
let loginPoll;
function pollLogin() {
  clearInterval(loginPoll);
  loginPoll = setInterval(async () => {
    const s = await api("/api/browser").catch(() => null);
    if (s && !s.login_open) {
      clearInterval(loginPoll);
      renderBrowser(s);
      if (s.has_cookies) toast(`Login salvo (${s.count} site(s)). Pode tentar o download de novo.`, "ok");
    }
  }, 2000);
}
function renderBrowser(s) {
  $("#brStatus").innerHTML = s.has_cookies
    ? `Sessões salvas: <b>${s.domains.map(esc).join(", ") || "nenhuma"}</b>`
    : "Nenhum login salvo ainda.";
}
document.addEventListener("click", e => {
  const b = e.target.closest("[data-login]"); if (!b) return;
  openLogin(b.dataset.login);
});

/* ---------- abrir e capturar ---------- */
let cap = { open: false, candidates: [] };
async function startCapture(url) {
  url = (url || urls()[0] || "").trim();
  if (!/^https?:\/\//i.test(url)) return toast("Cole o link da página primeiro", "err");
  try {
    cap = await api("/api/capture/start", { url });
    $("#errorBox").hidden = true;
    renderCapture();
  } catch (e) { toast(e.message, "err"); }
}
function renderCapture() {
  const box = $("#captureBox");
  if (!cap.open && !cap.candidates?.length) { box.hidden = true; return; }
  box.hidden = false;
  $("#capTitle").textContent = (cap.title ? `🎯 ${cap.title}` : "🎯 Captura") +
    (cap.browser ? ` · ${cap.browser}${cap.private ? " (anônima)" : ""}` : "");
  $("#capClose").hidden = !cap.open;
  $("#capHelp").textContent = cap.error ? `Erro: ${cap.error}`
    : cap.open ? (cap.candidates.length
      ? "Achei vídeo(s). Pode baixar abaixo. Se aparecer mais de um, o primeiro costuma ser o certo."
      : "O navegador do Capta abriu. Passe pela verificação (se aparecer) e dê PLAY no vídeo. O link aparece aqui sozinho.")
    : "Navegador fechado.";
  $("#capList").innerHTML = (cap.candidates || []).map((c, i) => `
    <div class="cap-item ${i === 0 ? "best" : ""}">
      <span class="k">${esc(c.kind)}</span>
      <span class="u" title="${esc(c.url)}">${esc(c.url)}</span>
      ${c.size ? `<span class="muted small">${(c.size / 1048576).toFixed(1)} MB</span>` : ""}
      <button class="primary sm" data-cap="${i}" data-m="video">Baixar</button>
      <button class="ghost sm" data-cap="${i}" data-m="audio">MP3</button>
    </div>`).join("");
}
$("#captureBtn").onclick = () => startCapture();
async function loadBrowsers() {
  try {
    const { items } = await api("/api/browsers");
    $("#capBrowser").innerHTML = items.map(b => `<option value="${b.key}" ${b.supported ? "" : "disabled"}>${esc(b.name)}</option>`).join("")
      || `<option value="">nenhum navegador</option>`;
    const cur = state.settings.capture_browser;
    if (items.some(b => b.key === cur && b.supported)) $("#capBrowser").value = cur;
    $("#capPrivate").checked = !!state.settings.capture_private;
  } catch {}
}
$("#capBrowser").onchange = e => saveSetting("capture_browser", e.target.value);
$("#capPrivate").onchange = e => saveSetting("capture_private", e.target.checked);
$("#capClose").onclick = () => api("/api/capture/stop", {}).catch(() => {});
$("#capList").addEventListener("click", async e => {
  const b = e.target.closest("[data-cap]"); if (!b) return;
  const c = cap.candidates[+b.dataset.cap];
  try {
    await api("/api/download", {
      items: [{ url: c.url, title: cap.title || "Vídeo capturado", referer: c.referer, user_agent: cap.user_agent,
        page_url: cap.url, cookies_file: cap.cookies_file || "" }],
      options: { mode: b.dataset.m } });
    toast("Na fila! Pode fechar o navegador de captura quando o download começar.", "ok");
    show("queue");
  } catch (err) { toast(err.message, "err"); }
});
document.addEventListener("click", e => {
  const b = e.target.closest("[data-capture]"); if (!b) return;
  startCapture(b.dataset.capture);
});

/* ---------- dependências ---------- */
function renderHealth(list) {
  $("#healthList").innerHTML = list.map(h => `
    <div class="hrow ${h.ok ? "" : "bad"}"><i class="dot"></i>
      <div class="w"><b>${esc(h.name)}</b><small>${esc(h.why)}</small></div>
      ${h.ok ? `<span class="muted small">ok</span>` : `<button class="ghost sm" data-install="${h.key}">Instalar</button>`}
    </div>`).join("");
  const bad = list.filter(h => !h.ok);
  $("#healthBox").hidden = !bad.length;
  $("#healthBox").innerHTML = bad.length ? `<b>Falta ${bad.map(h => esc(h.name)).join(", ")}.</b>
    ${bad.map(h => esc(h.why)).join(" · ")}. <button class="ghost sm" data-goto="settings">Resolver em Ajustes</button>` : "";
}
document.addEventListener("click", async e => {
  const g = e.target.closest("[data-goto]"); if (g) return show(g.dataset.goto);
  const b = e.target.closest("[data-install]"); if (!b) return;
  b.disabled = true; b.textContent = "Instalando…";
  try { const r = await api("/api/health/install", { key: b.dataset.install }); toast(r.message, "ok"); b.textContent = "Reinicie"; }
  catch (err) { toast(err.message, "err"); b.disabled = false; b.textContent = "Tentar de novo"; }
});

/* ---------- atalhos ---------- */
document.addEventListener("keydown", e => {
  if (e.ctrlKey && e.key.toLowerCase() === "v" && document.activeElement === document.body) { show("download"); urlEl.focus(); }
});
// arrastar link para a janela
document.addEventListener("dragover", e => e.preventDefault());
document.addEventListener("drop", e => {
  e.preventDefault();
  const t = e.dataTransfer.getData("text/uri-list") || e.dataTransfer.getData("text/plain");
  if (t) { urlEl.value = t.trim(); show("download"); analyze(); }
});

boot().catch(e => toast(e.message, "err"));
