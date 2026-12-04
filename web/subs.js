"use strict";
/* Inscrições em canais/playlists */

const subsState = { list: [] };
const ago = ts => {
  if (!ts) return "nunca";
  const s = Date.now() / 1000 - ts;
  if (s < 90) return "agora há pouco";
  if (s < 3600) return `há ${Math.round(s / 60)} min`;
  if (s < 86400) return `há ${Math.round(s / 3600)} h`;
  return `há ${Math.round(s / 86400)} dia(s)`;
};
const INT_LABEL = { 15: "15 min", 30: "30 min", 60: "1 h", 180: "3 h", 720: "12 h", 1440: "1 dia" };

async function loadSubs() {
  subsState.list = (await api("/api/subs")).subs;
  renderSubs();
}

function renderSubs() {
  const L = subsState.list;
  $("#subEmpty").hidden = L.length > 0;
  $("#subList").innerHTML = L.map(s => `
    <div class="job ${s.enabled ? "" : "paused"}" data-id="${s.id}">
      <img src="${esc(s.thumbnail || "icon.svg")}" loading="lazy" onerror="this.src='icon.svg'">
      <div style="min-width:0">
        <div class="t" title="${esc(s.url)}">${esc(s.title)}</div>
        <div class="info">
          <span class="badge ${s.checking ? "running" : s.last_error ? "error" : s.enabled ? "done" : "paused"}">
            ${s.checking ? "Verificando…" : s.last_error ? "Erro" : s.enabled ? "Ativa" : "Pausada"}</span>
          <span>${s.mode === "audio" ? "🎵 " + esc(s.audio_format.toUpperCase()) : "🎬 " + (s.video_quality === "best" ? "Melhor" : s.video_quality + "p")}</span>
          ${s.ai_subtitles !== "off" ? "<span>🤖 legenda IA</span>" : ""}
          <span>a cada ${INT_LABEL[s.interval_min] || s.interval_min + " min"}</span>
          <span>verificado ${ago(s.last_check)}</span>
          <span>${s.downloaded || 0} baixado(s)${s.last_new ? `, último ${ago(s.last_new)}` : ""}</span>
        </div>
        ${s.last_error ? `<div class="err">${esc(s.last_error)}</div>` : ""}
      </div>
      <div class="acts">
        <button class="icon" data-s="check" title="Verificar agora"><svg viewBox="0 0 24 24">${ICONS.retry}</svg></button>
        <button class="icon" data-s="toggle" title="${s.enabled ? "Pausar" : "Retomar"}"><svg viewBox="0 0 24 24">${s.enabled ? ICONS.pause : ICONS.resume}</svg></button>
        <button class="icon" data-s="remove" title="Cancelar inscrição"><svg viewBox="0 0 24 24">${ICONS.remove}</svg></button>
      </div>
    </div>`).join("");
}

$("#subAdd").onclick = async () => {
  const url = $("#subUrl").value.trim();
  if (!/^https?:\/\//i.test(url)) return toast("Cole o link do canal ou da playlist", "err");
  const btn = $("#subAdd"); btn.disabled = true; btn.textContent = "Lendo o canal…";
  try {
    const s = await api("/api/subs/add", {
      url, backfill: +$("#subBack").value,
      options: { mode: $("#subMode").value, video_quality: $("#subQ").value, audio_format: $("#subAF").value,
        ai_subtitles: $("#subAI").value, interval_min: +$("#subInt").value, subfolder: $("#subFolder").checked },
    });
    toast(`Inscrito: ${s.title}`, "ok");
    $("#subUrl").value = "";
    loadSubs();
  } catch (e) { toast(e.message, "err"); }
  finally { btn.disabled = false; btn.textContent = "Inscrever"; }
};
$("#subUrl").onkeydown = e => { if (e.key === "Enter") $("#subAdd").click(); };
$("#subCheckAll").onclick = () => { api("/api/subs/check", {}); toast("Verificando todas as inscrições…"); };

$("#subList").addEventListener("click", async e => {
  const b = e.target.closest("[data-s]"); if (!b) return;
  const id = b.closest("[data-id]").dataset.id, s = subsState.list.find(x => x.id === id);
  if (b.dataset.s === "check") api("/api/subs/check", { id });
  if (b.dataset.s === "toggle") api("/api/subs/update", { id, fields: { enabled: !s.enabled } });
  if (b.dataset.s === "remove" && confirm(`Cancelar a inscrição em "${s.title}"?\nOs vídeos já baixados continuam no disco.`))
    api("/api/subs/remove", { id });
});

$$(".nav").forEach(b => b.addEventListener("click", () => { if (b.dataset.view === "subs") loadSubs().catch(e => toast(e.message, "err")); }));
// eventos do servidor
window.onSubsEvent = list => { subsState.list = list; if ($("#view-subs").classList.contains("on")) renderSubs(); };
setInterval(() => { if ($("#view-subs").classList.contains("on")) renderSubs(); }, 30000);   // atualiza os "há X min"
if (location.hash === "#subs") { show("subs"); loadSubs(); }
