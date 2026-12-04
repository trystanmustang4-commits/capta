"use strict";
/* Biblioteca com miniaturas, prévia ao passar o mouse e player embutido. */

const lib = { items: [], view: [], kind: "all", loaded: false, cur: -1 };
const posKey = id => `capta:pos:${id}`;
const getPos = id => { try { return JSON.parse(localStorage.getItem(posKey(id)) || "null"); } catch { return null; } };
const setPos = (id, t, d) => { try { localStorage.setItem(posKey(id), JSON.stringify({ t, d })); } catch {} };
const fmtSize = n => { for (const u of ["B", "KB", "MB", "GB"]) { if (n < 1024) return `${n.toFixed(u === "B" ? 0 : 1)} ${u}`; n /= 1024; } return `${n.toFixed(1)} TB`; };
const fmtAgo = ts => {
  const s = (Date.now() / 1000 - ts);
  if (s < 3600) return `há ${Math.max(1, Math.round(s / 60))} min`;
  if (s < 86400) return `há ${Math.round(s / 3600)} h`;
  if (s < 86400 * 30) return `há ${Math.round(s / 86400)} dias`;
  return new Date(ts * 1000).toLocaleDateString("pt-BR");
};
const qual = it => !it.height ? "" : it.height >= 2160 ? "4K" : it.height >= 1440 ? "2K" : it.height >= 1080 ? "1080p" : it.height >= 720 ? "720p" : `${it.height}p`;

async function loadLibrary(force) {
  if (lib.loaded && !force) return renderLibrary();
  const r = await api("/api/library");
  lib.items = r.items;
  lib.loaded = true;
  renderLibrary();
}

function filtered() {
  const f = $("#libFilter").value.trim().toLowerCase();
  let v = lib.items.filter(i => (lib.kind === "all" || i.kind === lib.kind) && (!f || i.title.toLowerCase().includes(f) || i.name.toLowerCase().includes(f)));
  const s = $("#libSort").value;
  const by = { new: (a, b) => b.mtime - a.mtime, old: (a, b) => a.mtime - b.mtime, name: (a, b) => a.title.localeCompare(b.title, "pt-BR"),
    size: (a, b) => b.size - a.size, dur: (a, b) => (b.duration || 0) - (a.duration || 0) }[s];
  return v.sort(by);
}

function tileHTML(it, k) {
  const p = getPos(it.id);
  const pct = p && p.d ? Math.min(100, p.t * 100 / p.d) : 0;
  const tags = [qual(it), it.kind === "audio" ? it.ext.toUpperCase() : "", it.subs ? "CC" : ""].filter(Boolean);
  return `
  <div class="tile" tabindex="0" data-k="${k}">
    <div class="th">
      <div class="ph">${it.kind === "audio" ? "🎵" : "🎬"}</div>
      <img src="/media/thumb/${it.id}.jpg" loading="lazy" alt="" onerror="this.remove()">
      <div class="tags">${tags.map(t => `<span>${esc(t)}</span>`).join("")}</div>
      ${it.duration ? `<span class="dur">${fmtDur(it.duration)}</span>` : ""}
      ${pct > 2 ? `<i class="prog" style="width:${pct}%"></i>` : ""}
      <i class="bar-load"></i>
    </div>
    <div class="tt" title="${esc(it.title)}">${esc(it.title)}</div>
    <div class="ts"><span>${fmtSize(it.size)} · ${fmtAgo(it.mtime)}</span>
      <span class="menu">
        <button class="icon" data-a="folder" title="Mostrar na pasta"><svg viewBox="0 0 24 24">${ICONS.folder}</svg></button>
        ${it.kind === "video" ? `<button class="icon" data-a="ai" title="Gerar legenda pt-BR com IA"><svg viewBox="0 0 24 24">${ICONS.ai}</svg></button>` : ""}
        <button class="icon" data-a="del" title="Excluir arquivo"><svg viewBox="0 0 24 24">${ICONS.remove}</svg></button>
      </span></div>
  </div>`;
}

function renderLibrary() {
  lib.view = filtered();
  $("#libGrid").innerHTML = lib.view.map(tileHTML).join("");
  $("#libEmpty").hidden = lib.view.length > 0;
  const v = lib.items.filter(i => i.kind === "video").length;
  $("#libCount").textContent = `${v} vídeo(s) · ${lib.items.length - v} áudio(s)`;
}

let hitsT;
$("#libFilter").oninput = () => {
  if (!$("#libSpoken").checked) return renderLibrary();
  clearTimeout(hitsT); hitsT = setTimeout(searchSpoken, 300);
};
$("#libSpoken").onchange = () => {
  const on = $("#libSpoken").checked;
  $("#libFilter").placeholder = on ? "Frase dita no vídeo…" : "Buscar na biblioteca…";
  $("#libGrid").hidden = on; $("#libHits").hidden = !on;
  if (on) searchSpoken(); else renderLibrary();
  $("#libFilter").focus();
};
async function searchSpoken() {
  const q = $("#libFilter").value.trim();
  const box = $("#libHits");
  if (q.length < 2) { box.innerHTML = `<div class="empty">Digite uma frase para procurar dentro das legendas.</div>`; return; }
  box.innerHTML = `<div class="card loading"><div class="spinner"></div>Procurando nas legendas…</div>`;
  const { hits } = await api(`/api/library/search?q=${encodeURIComponent(q)}`);
  if (q !== $("#libFilter").value.trim()) return;
  if (!hits.length) { box.innerHTML = `<div class="empty">Ninguém fala "${esc(q)}" nos vídeos com legenda.</div>`; return; }
  const norm = s => s.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
  const terms = norm(q).split(/\s+/).filter(Boolean);
  const mark = txt => {   // destaca os termos, respeitando acentos do texto original
    const n = norm(txt); const on = new Array(txt.length).fill(false);
    terms.forEach(t => { let i = n.indexOf(t); while (i >= 0) { for (let j = i; j < i + t.length; j++) on[j] = true; i = n.indexOf(t, i + 1); } });
    let out = "", open = false;
    [...txt].forEach((c, i) => { if (on[i] !== open) { out += on[i] ? "<mark>" : "</mark>"; open = on[i]; } out += esc(c); });
    return out + (open ? "</mark>" : "");
  };
  const groups = new Map();
  hits.forEach(h => { if (!groups.has(h.id)) groups.set(h.id, []); groups.get(h.id).push(h); });
  box.innerHTML = `<div class="muted small">${hits.length} trecho(s) em ${groups.size} vídeo(s)</div>` +
    [...groups].map(([id, hs]) => `
      <div class="hit-group">
        <img src="/media/thumb/${id}.jpg" data-id="${id}" data-t="${hs[0].t}" loading="lazy" onerror="this.src='icon.svg'">
        <div><h4>${esc(hs[0].title)}</h4>
          ${hs.map(h => `<div class="hit" data-id="${id}" data-t="${h.t}"><b>${fmtDur(h.t)}</b><span>${mark(h.text)}</span></div>`).join("")}
        </div>
      </div>`).join("");
}
$("#libHits").addEventListener("click", async e => {
  const el = e.target.closest("[data-id]"); if (!el) return;
  // o player navega pela lista visível; usa a biblioteca completa para achar o vídeo
  lib.kind = "all"; renderLibraryData();
  const k = lib.view.findIndex(i => i.id === el.dataset.id);
  if (k >= 0) openPlayer(k, Math.max(0, +el.dataset.t - 1));
});
function renderLibraryData() { lib.view = filteredNoText(); }
function filteredNoText() {
  const s = $("#libSort").value;
  const by = { new: (a, b) => b.mtime - a.mtime, old: (a, b) => a.mtime - b.mtime, name: (a, b) => a.title.localeCompare(b.title, "pt-BR"),
    size: (a, b) => b.size - a.size, dur: (a, b) => (b.duration || 0) - (a.duration || 0) }[s];
  return [...lib.items].sort(by);
}
$("#libSort").onchange = renderLibrary;
$("#libRefresh").onclick = () => loadLibrary(true);
$$("#libKind button").forEach(b => b.onclick = () => {
  lib.kind = b.dataset.k;
  $$("#libKind button").forEach(x => x.classList.toggle("on", x === b));
  renderLibrary();
});
$$(".nav").forEach(b => b.addEventListener("click", () => { if (b.dataset.view === "library") loadLibrary(true).catch(e => toast(e.message, "err")); }));

/* ---------- prévia ao passar o mouse ---------- */
let hoverTimer = null;
$("#libGrid").addEventListener("mouseover", e => {
  const tile = e.target.closest(".tile");
  if (!tile || tile.classList.contains("hovering")) return;
  $$(".tile.hovering").forEach(stopPreview);
  tile.classList.add("hovering");
  const it = lib.view[+tile.dataset.k];
  if (it.kind !== "video") return;
  clearTimeout(hoverTimer);
  hoverTimer = setTimeout(() => startPreview(tile, it), 220);
});
$("#libGrid").addEventListener("mouseout", e => {
  const tile = e.target.closest(".tile");
  if (tile && !tile.contains(e.relatedTarget)) { clearTimeout(hoverTimer); stopPreview(tile); }
});
function startPreview(tile, it) {
  if (!tile.classList.contains("hovering") || $("video", tile)) return;
  const v = document.createElement("video");
  v.muted = true; v.loop = true; v.playsInline = true; v.preload = "auto";
  tile.classList.add("loading");
  v.oncanplay = () => { tile.classList.remove("loading"); v.classList.add("ready"); v.play().catch(() => {}); };
  v.onerror = () => tile.classList.remove("loading");
  v.src = `/media/preview/${it.id}.mp4`;
  $(".th", tile).insertBefore(v, $(".tags", tile));
}
function stopPreview(tile) {
  tile.classList.remove("hovering", "loading");
  const v = $("video", tile);
  if (v) { v.pause(); v.removeAttribute("src"); v.load(); v.remove(); }
}

$("#libGrid").addEventListener("click", async e => {
  const tile = e.target.closest(".tile"); if (!tile) return;
  const it = lib.view[+tile.dataset.k];
  const a = e.target.closest("[data-a]")?.dataset.a;
  if (a === "folder") return api("/api/library/open", { id: it.id, select: true });
  if (a === "ai") return aiSubs(it.path, it.title, "");
  if (a === "del") {
    if (!confirm(`Excluir do disco?\n\n${it.name}\n\nIsso apaga o arquivo e as legendas dele. Não dá para desfazer.`)) return;
    await api("/api/library/delete", { id: it.id });
    lib.items = lib.items.filter(x => x.id !== it.id);
    renderLibrary();
    return toast("Arquivo excluído");
  }
  openPlayer(+tile.dataset.k);
});
$("#libGrid").addEventListener("keydown", e => { if (e.key === "Enter" && e.target.classList.contains("tile")) openPlayer(+e.target.dataset.k); });

/* ---------- player ---------- */
const P = $("#player"), V = $("#pVideo");
let saveTimer = null, idleTimer = null;

/* Modo "stream": formatos que o navegador não toca (MKV, HEVC…) são convertidos na hora pelo servidor.
   Nesse modo o vídeo recomeça a cada salto, então o tempo real = offset + currentTime. */
const pm = { it: null, stream: false, offset: 0, dur: 0 };
const curT = () => pm.offset + (V.currentTime || 0);
const durT = () => (pm.stream ? pm.dur : (V.duration || pm.dur)) || 0;
function seekTo(t) {
  const d = durT();
  t = Math.max(0, Math.min(d ? d - 0.5 : t, t));
  if (pm.stream) streamFrom(t);
  else V.currentTime = t;
  syncUI();
}
let streamSeq = 0;
async function streamFrom(t) {
  const seq = ++streamSeq, id = pm.it.id;
  $("#pSpin").hidden = false;
  pm.offset = t;
  try { pm.offset = (await fetch(`/media/seekpoint/${id}?t=${t.toFixed(3)}`).then(r => r.json())).t; } catch {}
  if (seq !== streamSeq || pm.it?.id !== id) return;   // usuário já saltou de novo
  V.src = `/media/stream/${id}?t=${pm.offset.toFixed(3)}`;
  V.play().catch(() => {});
  shiftCues(); syncUI();
}
function shiftCues() {
  [...V.textTracks].forEach(tt => {
    if (!tt.cues) return;
    for (const c of tt.cues) {
      if (c._s === undefined) { c._s = c.startTime; c._e = c.endTime; }
      c.startTime = c._s - pm.offset; c.endTime = c._e - pm.offset;
    }
  });
}

async function openPlayer(k, startAt) {
  const it = lib.view[k];
  if (!it) return;
  lib.cur = k;
  $$(".tile.hovering").forEach(stopPreview);
  P.hidden = false;
  P.classList.toggle("audio", it.kind === "audio");
  $("#pTitle").textContent = it.title;
  $("#pMeta").textContent = [qual(it), it.ext.toUpperCase(), fmtSize(it.size), fmtDur(it.duration)].filter(Boolean).join(" · ");
  $("#pError").hidden = true;
  $("#pPrev").disabled = k <= 0;
  $("#pNext").disabled = k >= lib.view.length - 1;
  const cover = $("#pCover");
  cover.hidden = it.kind !== "audio";
  if (it.kind === "audio") { cover.src = `/media/thumb/${it.id}.jpg`; cover.onerror = () => cover.hidden = true; }

  V.pause();
  [...V.querySelectorAll("track")].forEach(t => t.remove());
  const p = getPos(it.id);
  const resume = startAt !== undefined ? startAt : p && p.t > 10 && p.t < (it.duration || 0) - 10 ? p.t : 0;
  Object.assign(pm, { it, stream: !it.playable, offset: 0, dur: it.duration || 0 });
  if (pm.stream) streamFrom(resume);
  else V.src = `/media/file/${it.id}`;
  $("#pMeta").textContent += pm.stream ? " · convertendo ao vivo" : "";
  V.playbackRate = +$("#pSpeed").value;

  // legendas
  const sel = $("#pSubs");
  sel.innerHTML = `<option value="-1">Sem legenda</option>`;
  sel.hidden = true;
  if (it.subs && it.kind === "video") {
    const tracks = await fetch(`/media/subs/${it.id}`).then(r => r.json()).catch(() => []);
    tracks.forEach((t, i) => {
      const tr = document.createElement("track");
      tr.kind = "subtitles"; tr.label = t.label; tr.srclang = t.lang || "pt";
      tr.src = `/media/vtt/${it.id}/${t.key}.vtt`;
      tr.addEventListener("load", shiftCues);
      V.append(tr);
      sel.insertAdjacentHTML("beforeend", `<option value="${i}" ${t.default ? "selected" : ""}>${esc(t.label)}</option>`);
    });
    sel.hidden = !tracks.length;
    setTimeout(applySubs, 50);
  }

  loadSprite(it);
  let first = true;
  V.onloadedmetadata = () => {
    if (first && resume) {
      if (!pm.stream) V.currentTime = resume;
      if (startAt === undefined) toast(`Continuando de ${fmtDur(resume)}`);
    }
    first = false;
    applySubs();
  };
  $("#pSpin").hidden = false;
  V.play().catch(() => {});
  syncUI(); syncPlay();
  clearInterval(saveTimer);
  saveTimer = setInterval(() => { if (!V.paused && durT()) setPos(it.id, curT(), durT()); }, 4000);
  bumpIdle();
}
function applySubs() {
  const n = +$("#pSubs").value;
  [...V.textTracks].forEach((t, i) => {
    t.mode = i === n ? "showing" : "disabled";
    t.oncuechange = () => P.dataset.subs = `${t.label}|${t.mode}|cues=${t.cues?.length ?? 0}|ativas=${t.activeCues?.length ?? 0}`;
  });
  P.dataset.subs = `sel=${n}|faixas=${V.textTracks.length}`;
}
$("#pSubs").onchange = () => { applySubs(); flash($("#pSubs").selectedOptions[0]?.text || ""); };
$("#pSpeed").onchange = () => { V.playbackRate = +$("#pSpeed").value; flash(`${$("#pSpeed").value.replace(".", ",")}×`); };
V.onerror = () => { if (V.getAttribute("src")) $("#pError").hidden = false; $("#pSpin").hidden = true; };
// estado do vídeo exposto no DOM (diagnóstico)
["loadedmetadata", "playing", "pause", "error", "stalled", "waiting"].forEach(ev => V.addEventListener(ev, () => {
  P.dataset.state = `${ev}|rs=${V.readyState}|t=${curT().toFixed(1)}|err=${V.error?.code ?? ""}`;
}));

/* ---------- controles ---------- */
const ICO_PLAY = '<path d="m8 5 11 7-11 7z"/>', ICO_PAUSE = '<path d="M7 5h4v14H7zM13 5h4v14h-4z"/>';
function togglePlay() { if (!V.getAttribute("src")) return; V.paused || V.ended ? V.play().catch(() => {}) : V.pause(); }
function seekBy(s) {
  if (!durT()) return;
  seekTo(curT() + s);
  flash(`${s > 0 ? "+" : "−"}${Math.abs(s)} s`);
}
let flashT;
function flash(txt) {
  const f = $("#pFlash"); f.textContent = txt; f.classList.add("on");
  clearTimeout(flashT); flashT = setTimeout(() => f.classList.remove("on"), 450);
}
function syncUI() {
  if (seekEl.classList.contains("drag") && pm.stream) return;   // durante o arraste, a barra segue o mouse
  const d = durT(), t = curT(), pct = d ? Math.min(100, t * 100 / d) : 0;
  $("#pPlayed").style.width = pct + "%";
  $("#pKnob").style.left = pct + "%";
  $("#pTime").textContent = `${fmtDur(t)} / ${fmtDur(d)}`;
  if (d && V.buffered.length) $("#pBuf").style.width = Math.min(100, (pm.offset + V.buffered.end(V.buffered.length - 1)) * 100 / d) + "%";
}
function syncPlay() {
  $("#pPlayIco").innerHTML = V.paused ? ICO_PLAY : ICO_PAUSE;
  $("#pBig").hidden = !V.paused || !V.getAttribute("src") || P.classList.contains("audio");
  if (V.paused) P.classList.remove("idle"); else bumpIdle();
}
function syncVol() {
  const v = V.muted ? 0 : V.volume;
  $("#pVol").value = v;
  $("#pVolIco").innerHTML = '<path d="M4 9v6h4l5 4V5L8 9z"/>' + (v === 0 ? '<path d="m17 9 5 6M22 9l-5 6"/>'
    : v < 0.5 ? '<path d="M16 9a4 4 0 0 1 0 6"/>' : '<path d="M16 9a4 4 0 0 1 0 6M18.5 6.5a8 8 0 0 1 0 11"/>');
}
V.addEventListener("timeupdate", syncUI);
V.addEventListener("progress", syncUI);
V.addEventListener("durationchange", syncUI);
V.addEventListener("play", syncPlay);
V.addEventListener("pause", syncPlay);
V.addEventListener("volumechange", () => { syncVol(); try { localStorage.setItem("capta:vol", JSON.stringify([V.volume, V.muted])); } catch {} });
V.addEventListener("waiting", () => $("#pSpin").hidden = false);
["playing", "canplay", "seeked"].forEach(ev => V.addEventListener(ev, () => $("#pSpin").hidden = true));
try { const [vol, mu] = JSON.parse(localStorage.getItem("capta:vol") || "[1,false]"); V.volume = vol; V.muted = mu; } catch {}
syncVol();

$("#pPlay").onclick = togglePlay;
$("#pRew").onclick = () => seekBy(-10);
$("#pFwd").onclick = () => seekBy(10);
$("#pMute").onclick = () => { V.muted = !V.muted; if (!V.muted && V.volume === 0) V.volume = 0.5; };
$("#pVol").oninput = e => { V.volume = +e.target.value; V.muted = V.volume === 0; };
$("#pFull").onclick = () => (document.fullscreenElement ? document.exitFullscreen() : P.requestFullscreen()).catch(() => {});
$("#pPip").onclick = () => (document.pictureInPictureElement ? document.exitPictureInPicture() : V.requestPictureInPicture()).catch(() => {});
$("#pPip").hidden = !document.pictureInPictureEnabled;

// clique no vídeo pausa; duplo clique = tela cheia (o clique simples espera para não pausar à toa)
let clickT;
$("#pStage").addEventListener("click", e => {
  if (e.target.closest("button")) return;
  clearTimeout(clickT); clickT = setTimeout(togglePlay, 220);
});
$("#pStage").addEventListener("dblclick", () => { clearTimeout(clickT); $("#pFull").onclick(); });
P.addEventListener("wheel", e => {
  if (e.target.closest(".pl-ctrl,.pl-top")) return;
  e.preventDefault();
  V.volume = Math.max(0, Math.min(1, V.volume + (e.deltaY < 0 ? 0.05 : -0.05))); V.muted = false;
  flash(`Volume ${Math.round(V.volume * 100)}%`);
}, { passive: false });

// barra de progresso: clicar, arrastar e ver o tempo ao passar o mouse
const seekEl = $("#pSeek");
const ratioAt = e => { const r = seekEl.getBoundingClientRect(); return Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)); };
seekEl.addEventListener("mousemove", e => {
  const x = ratioAt(e), t = x * durT();
  const r = seekEl.getBoundingClientRect(), half = (sprite.info ? 84 : 24);
  $("#pTip").style.left = Math.max(half, Math.min(r.width - half, x * r.width)) + "px";   // não sai da tela
  $("#pTipT").textContent = fmtDur(t);
  const s = sprite.info, th = $("#pThumb");
  th.hidden = !s || !sprite.ready;
  if (s && sprite.ready) {
    const i = Math.min(s.n - 1, Math.floor(t / s.interval));
    th.style.backgroundPosition = `-${(i % s.cols) * s.w}px -${Math.floor(i / s.cols) * s.h}px`;
  }
});
// prancha de miniaturas do vídeo atual (carrega em segundo plano)
const sprite = { info: null, ready: false, id: null };
async function loadSprite(it) {
  Object.assign(sprite, { info: null, ready: false, id: it.id });
  $("#pThumb").hidden = true;
  if (it.kind !== "video") return;
  const info = await fetch(`/media/spriteinfo/${it.id}`).then(r => r.json()).catch(() => ({}));
  if (sprite.id !== it.id || !info.n) return;
  const img = new Image();
  img.onload = () => {
    if (sprite.id !== it.id) return;
    Object.assign(sprite, { info, ready: true });
    $("#pThumb").style.backgroundImage = `url(${img.src})`;
  };
  img.src = `/media/sprite/${it.id}.jpg`;
}
seekEl.addEventListener("mousedown", e => {
  if (!durT()) return;
  seekEl.classList.add("drag");
  let x = ratioAt(e);
  const paint = () => { $("#pPlayed").style.width = x * 100 + "%"; $("#pKnob").style.left = x * 100 + "%";
    $("#pTime").textContent = `${fmtDur(x * durT())} / ${fmtDur(durT())}`; };
  // arquivo direto: acompanha o mouse; modo convertido: só salta ao soltar (cada salto reinicia a conversão)
  const move = ev => { x = ratioAt(ev); if (pm.stream) paint(); else seekTo(x * durT()); };
  move(e);
  const up = () => {
    seekEl.classList.remove("drag");
    if (pm.stream) seekTo(x * durT());
    removeEventListener("mousemove", move); removeEventListener("mouseup", up);
  };
  addEventListener("mousemove", move); addEventListener("mouseup", up);
});
V.onended = () => {
  const it = lib.view[lib.cur];
  if (it) setPos(it.id, 0, durT());
  if (lib.cur < lib.view.length - 1) openPlayer(lib.cur + 1);
};

function closePlayer() {
  const it = lib.view[lib.cur];
  if (it && durT()) setPos(it.id, V.ended ? 0 : curT(), durT());
  clearInterval(saveTimer);
  V.pause(); V.removeAttribute("src"); V.load();
  P.hidden = true;
  if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
  renderLibrary();
}
$("#pBack").onclick = closePlayer;
$("#pPrev").onclick = () => openPlayer(lib.cur - 1);
$("#pNext").onclick = () => openPlayer(lib.cur + 1);
const external = () => api("/api/library/open", { id: lib.view[lib.cur].id });
$("#pExternal").onclick = external;
$("#pErrExt").onclick = external;
$("#pFolder").onclick = () => api("/api/library/open", { id: lib.view[lib.cur].id, select: true });

function bumpIdle() {
  P.classList.remove("idle");
  clearTimeout(idleTimer);
  idleTimer = setTimeout(() => {
    if (!V.paused && !P.querySelector(".pl-ctrl:hover, .pl-top:hover, select:focus")) P.classList.add("idle");
  }, 2500);
}
P.addEventListener("mousemove", bumpIdle);

document.addEventListener("keydown", e => {
  if (P.hidden || e.target.tagName === "INPUT" && e.target.type !== "range" || e.target.tagName === "SELECT") return;
  const k = e.key.toLowerCase();
  if (k === "escape" && !document.fullscreenElement) closePlayer();
  else if (k === " " || k === "k") { e.preventDefault(); togglePlay(); }
  else if (k === "arrowright") { e.preventDefault(); seekBy(e.shiftKey ? 30 : 10); }
  else if (k === "arrowleft") { e.preventDefault(); seekBy(e.shiftKey ? -30 : -10); }
  else if (k === "l") seekBy(10);
  else if (k === "j") seekBy(-10);
  else if (k === "arrowup") { e.preventDefault(); V.volume = Math.min(1, V.volume + 0.05); V.muted = false; flash(`Volume ${Math.round(V.volume * 100)}%`); }
  else if (k === "arrowdown") { e.preventDefault(); V.volume = Math.max(0, V.volume - 0.05); flash(`Volume ${Math.round(V.volume * 100)}%`); }
  else if (k === "m") $("#pMute").onclick();
  else if (k === "f") $("#pFull").onclick();
  else if (k === "n" && !$("#pNext").disabled) openPlayer(lib.cur + 1);
  else if (k === "p" && !$("#pPrev").disabled) openPlayer(lib.cur - 1);
  else if (k === "c" && $("#pSubs").options.length > 1) {
    const s = $("#pSubs"); s.selectedIndex = (s.selectedIndex + 1) % s.options.length; s.onchange();
  } else if (/^[0-9]$/.test(k) && durT()) seekTo(durT() * +k / 10);
  else return;
  bumpIdle();
});

if (location.hash === "#library") { show("library"); loadLibrary(true).catch(() => {}); }
// link direto: #play/<id>/<segundos>
if (location.hash.startsWith("#play/")) {
  const [, id, t, mode] = location.hash.split("/");
  show("library");
  loadLibrary(true).then(() => {
    const k = lib.view.findIndex(i => i.id === id);
    if (k >= 0) {
      openPlayer(k);
      if (t) V.addEventListener("loadedmetadata", () => {
        seekTo(+t);
        if (mode === "pause") V.addEventListener("playing", () => setTimeout(() => V.pause(), 300), { once: true });
      }, { once: true });
    }
  });
}

/* abre um arquivo (da fila/histórico) no player embutido */
async function playPath(path) {
  await loadLibrary(true);
  lib.kind = "all"; $("#libFilter").value = "";
  $$("#libKind button").forEach(x => x.classList.toggle("on", x.dataset.k === "all"));
  renderLibrary();
  const k = lib.view.findIndex(i => i.path.toLowerCase() === String(path).toLowerCase());
  if (k < 0) { api("/api/open", { path }); return; }   // fora da biblioteca: player do sistema
  openPlayer(k);
}
