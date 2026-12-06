"""Motor de downloads do Capta: fila, processos yt-dlp, progresso e histórico."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from urllib.parse import urlparse
from datetime import datetime
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("APPDATA", APP_DIR)) / "Capta"
DATA_DIR.mkdir(parents=True, exist_ok=True)
SETTINGS_FILE = DATA_DIR / "settings.json"
HISTORY_FILE = DATA_DIR / "history.json"
QUEUE_FILE = DATA_DIR / "queue.json"

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

DEFAULT_SETTINGS = {
    "output_dir": str(Path.home() / "Downloads" / "Capta"),
    "filename_template": "%(title)s [%(id)s].%(ext)s",
    "playlist_subfolder": True,
    "library_dirs": "",          # pastas extras da biblioteca, separadas por ;
    "max_concurrent": 3,
    "concurrent_fragments": 8,
    "rate_limit": "",            # ex: 5M
    "proxy": "",
    "cookies_browser": "",       # chrome, edge, firefox, brave, opera, vivaldi
    "cookies_file": "",
    "mode": "video",             # video | audio
    "video_quality": "best",     # best, 2160, 1440, 1080, 720, 480, 360
    "video_container": "mp4",    # mp4, mkv, webm
    "video_codec": "any",        # any, h264, vp9, av1
    "audio_format": "mp3",       # mp3, m4a, opus, flac, wav, aac
    "audio_quality": "320",      # 320, 256, 192, 128, best
    "embed_thumbnail": True,
    "embed_metadata": True,
    "embed_chapters": True,
    "subtitles": False,
    "subtitle_langs": "pt.*,en.*",
    "auto_subtitles": False,
    "embed_subtitles": True,
    "ai_subtitles": "off",       # off | missing (só se não houver legenda PT) | always
    "ai_model": "medium",        # base, small, medium, large-v3, large-v3-turbo
    "_ai_v2": False,             # migração: small -> medium (small erra muito fora do inglês)
    "ai_translator": "google",   # google (online, pt-BR nativo) | offline
    "ai_embed": True,
    "ai_keep_srt": True,
    "sponsorblock_remove": False,
    "sponsorblock_categories": "sponsor,selfpromo,interaction",
    "write_thumbnail_file": False,
    "download_archive": False,   # pular o que já foi baixado
    "restrict_filenames": False,
    "retries": 10,
    "clipboard_watch": False,
    "use_capta_login": True,     # usar os logins feitos no navegador do Capta
    "capture_browser": "edge",   # navegador do "Abrir e capturar" (edge, chrome, brave, operagx, opera, vivaldi)
    "capture_private": False,    # abrir em guia anônima/InPrivate
    "sniff_fallback": True,      # site não reconhecido: capturar o vídeo da página
    "auto_start": True,
    "close_to_tray": True,       # fechar a janela deixa o Capta na bandeja
    "start_with_windows": False,
    "notify": True,
    "extra_args": "",
    "check_updates": True,       # procurar nova versão do Capta ao abrir
    "skip_version": "",          # versão que o usuário pediu para pular
    "terms_accepted": False,     # aceitou o aviso de uso responsável
    "resume_on_start": True,     # retomar downloads após fechar o app ou desligar o PC
}

_lock = threading.RLock()


def _load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))   # aceita BOM (PowerShell 5)
    except Exception:
        return default


def _save_json(path: Path, data) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def load_settings() -> dict:
    s = dict(DEFAULT_SETTINGS)
    s.update(_load_json(SETTINGS_FILE, {}))
    if not s.get("_ai_v2"):
        if s.get("ai_model") == "small":
            s["ai_model"] = "medium"
        s["_ai_v2"] = True
        _save_json(SETTINGS_FILE, s)
    return s


def save_settings(new: dict) -> dict:
    s = load_settings()
    for k, v in new.items():
        if k in DEFAULT_SETTINGS:
            s[k] = v
    _save_json(SETTINGS_FILE, s)
    return s


def python_exe() -> str:
    return sys.executable.replace("pythonw.exe", "python.exe")


def ytdlp_base_cmd() -> list[str]:
    cmd = [python_exe(), "-m", "yt_dlp", "--ignore-config", "--no-colors", "--encoding", "utf-8"]
    ff = shutil.which("ffmpeg")
    if ff:
        cmd += ["--ffmpeg-location", str(Path(ff).resolve().parent)]
    node = shutil.which("node")
    deno = shutil.which("deno")
    if deno:
        cmd += ["--js-runtimes", "deno"]
    elif node:
        cmd += ["--no-js-runtimes", "--js-runtimes", "node"]
    return cmd


CAPTA_COOKIES = DATA_DIR / "cookies.txt"
TMP_DIR = DATA_DIR / "tmp"
TMP_DIR.mkdir(exist_ok=True)
for _old in TMP_DIR.glob("cookies-*.txt"):          # limpa cópias antigas
    if time.time() - _old.stat().st_mtime > 86400:
        _old.unlink(missing_ok=True)


def auth_args(s: dict) -> list[str]:
    a: list[str] = []
    if s.get("_cookies_file") and Path(s["_cookies_file"]).exists():
        # cookies da sessão de captura (navegador escolhido / anônimo): só para este download
        tmp = TMP_DIR / f"cookies-{uuid.uuid4().hex[:8]}.txt"
        shutil.copyfile(s["_cookies_file"], tmp)
        a += ["--cookies", str(tmp)]
    elif s.get("cookies_file"):
        a += ["--cookies", s["cookies_file"]]
    elif s.get("cookies_browser"):
        b = s["cookies_browser"]
        if b == "operagx":   # Opera GX usa o motor do Opera, mas com outra pasta de perfil
            b = "opera:" + str(Path(os.environ.get("APPDATA", "")) / "Opera Software" / "Opera GX Stable")
        a += ["--cookies-from-browser", b]
    elif s.get("use_capta_login", True) and CAPTA_COOKIES.exists():
        # cópia por processo: o yt-dlp regrava o arquivo ao terminar e vários rodam ao mesmo tempo
        tmp = TMP_DIR / f"cookies-{uuid.uuid4().hex[:8]}.txt"
        shutil.copyfile(CAPTA_COOKIES, tmp)
        a += ["--cookies", str(tmp)]
    if s.get("_referer"):
        a += ["--referer", s["_referer"]]
    if s.get("_ua"):
        a += ["--user-agent", s["_ua"]]
    if s.get("proxy"):
        a += ["--proxy", s["proxy"]]
    return a


def run_hidden(cmd: list[str], timeout: float | None = None) -> subprocess.CompletedProcess:
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout, creationflags=CREATE_NO_WINDOW, env=env)


# --------------------------------------------------------------------------- info

LOGIN_RE = re.compile(r"(no video could be found in this tweet|nsfw|sensitive|sign in|log ?in|logged[- ]in|"
                      r"authenticat|private|age[- ]restricted|confirm your age|members?[- ]only|cookies|"
                      r"HTTP Error 401|requires? (an )?account|not available in your country)", re.I)
CHALLENGE_RE = re.compile(r"(cloudflare|anti-bot|cf-mitigated|HTTP Error 403: Forbidden)", re.I)
COOKIE_LOCK_RE = re.compile(r"(could not copy chrome cookie database|database is locked|permission denied.*cookies)", re.I)
UNSUPPORTED_RE = re.compile(r"(unsupported url|no video formats found|unable to extract|no media|"
                            r"is not a valid url|generic)", re.I)


def explain(err: str, url: str = "") -> dict:
    """Transforma o erro do yt-dlp numa dica acionável."""
    if CHALLENGE_RE.search(err or ""):
        return {"kind": "challenge", "url": url,
                "hint": "Esse site tem verificação anti-robô (Cloudflare). Use “Abrir e capturar”: a página abre "
                        "no navegador do Capta, você dá play e o Capta pega o vídeo."}
    if COOKIE_LOCK_RE.search(err or ""):
        return {"kind": "browser_locked", "hint": "O navegador escolhido está aberto e trava os cookies. "
                "Use Ajustes → Contas → Importar login (com ele fechado) uma vez."}
    if LOGIN_RE.search(err or ""):
        from urllib.parse import urlparse
        host = urlparse(url).netloc or ""
        return {"kind": "login", "site": f"https://{host}/" if host else "",
                "hint": "Esse conteúdo só aparece para quem está logado (ex.: post sensível/+18, privado ou de membros). "
                        "Entre no site pelo navegador do Capta uma vez e tente de novo."}
    if UNSUPPORTED_RE.search(err or ""):
        return {"kind": "unsupported", "hint": "Site não reconhecido pelo motor; o Capta tentou capturar o vídeo da página."}
    return {}


def fetch_info(url: str) -> dict:
    """Extrai metadados (playlist achatada) sem baixar. Se o site não for reconhecido, captura da página."""
    s = load_settings()
    cmd = ytdlp_base_cmd() + auth_args(s) + ["-J", "--flat-playlist", "--no-warnings", url]
    r = run_hidden(cmd, timeout=180)
    if r.returncode == 0 and r.stdout.strip():
        return _summarize(json.loads(r.stdout), url)
    err = _clean_err(r.stderr) or "Falha ao analisar o link."
    if s.get("cookies_browser") and COOKIE_LOCK_RE.search(err):
        # navegador aberto trava os cookies: tenta com o login importado/do Capta
        s2 = dict(s, cookies_browser="")
        r = run_hidden(ytdlp_base_cmd() + auth_args(s2) + ["-J", "--flat-playlist", "--no-warnings", url], timeout=180)
        if r.returncode == 0 and r.stdout.strip():
            return _summarize(json.loads(r.stdout), url)
        err = _clean_err(r.stderr) or err
        raise InfoError(err, {"kind": "browser_locked", "hint":
                              f"O {s['cookies_browser']} está aberto e trava os cookies. Vá em Ajustes → Contas → "
                              "Importar login (com o navegador fechado) uma vez; depois pode usar ele aberto."})
    hint = explain(err, url)
    if hint.get("kind") not in ("login", "challenge") and s.get("sniff_fallback", True):
        try:
            from . import browser
            sn = browser.sniff(url)
            if sn["candidates"]:
                return sniffed_info(sn, url)
        except Exception as e:
            err += f"\n(captura da página também falhou: {e})"
    raise InfoError(err, hint)


class InfoError(RuntimeError):
    def __init__(self, msg: str, hint: dict | None = None):
        super().__init__(msg)
        self.hint = hint or {}


def sniffed_info(sn: dict, page_url: str) -> dict:
    best = sn["candidates"][0]
    return {
        "type": "video", "url": best["url"], "page_url": page_url, "title": sn["title"],
        "uploader": "", "duration": None, "thumbnail": "", "extractor": "Captura da página",
        "heights": [], "is_live": False, "filesize": best.get("size") or None,
        "referer": sn["referer"], "user_agent": sn["user_agent"],
        "candidates": sn["candidates"][:10],
    }


def search(query: str, site: str = "yt", limit: int = 15) -> dict:
    prefix = {"yt": "ytsearch", "ytm": "ytsearch", "sc": "scsearch"}.get(site, "ytsearch")
    return fetch_info(f"{prefix}{limit}:{query}")


def _best_thumb(info: dict) -> str:
    if info.get("thumbnail"):
        return info["thumbnail"]
    thumbs = info.get("thumbnails") or []
    return thumbs[-1].get("url", "") if thumbs else ""


def _summarize(info: dict, url: str) -> dict:
    is_list = info.get("_type") in ("playlist", "multi_video") or "entries" in info
    if is_list:
        entries = []
        for e in info.get("entries") or []:
            if not e:
                continue
            eurl = e.get("webpage_url") or e.get("url") or ""
            if eurl and not eurl.startswith("http") and e.get("ie_key") == "Youtube":
                eurl = f"https://www.youtube.com/watch?v={eurl}"
            entries.append({
                "url": eurl,
                "title": e.get("title") or eurl,
                "duration": e.get("duration"),
                "thumbnail": _best_thumb(e),
                "uploader": e.get("uploader") or e.get("channel"),
            })
        return {
            "type": "playlist",
            "url": url,
            "title": info.get("title") or "Playlist",
            "uploader": info.get("uploader") or info.get("channel"),
            "thumbnail": _best_thumb(info) or (entries[0]["thumbnail"] if entries else ""),
            "entries": entries,
        }
    heights = sorted({f.get("height") for f in info.get("formats") or [] if f.get("height")}, reverse=True)
    return {
        "type": "video",
        "url": info.get("webpage_url") or url,
        "title": info.get("title") or url,
        "uploader": info.get("uploader") or info.get("channel"),
        "duration": info.get("duration"),
        "thumbnail": _best_thumb(info),
        "extractor": info.get("extractor_key"),
        "heights": heights,
        "is_live": bool(info.get("is_live")),
        "filesize": info.get("filesize") or info.get("filesize_approx"),
    }


def _clean_err(text: str) -> str:
    lines = [l for l in (text or "").splitlines() if "ERROR" in l] or (text or "").strip().splitlines()[-3:]
    return "\n".join(l.replace("ERROR: ", "") for l in lines).strip()


# ---------------------------------------------------------------------- args

def build_args(opts: dict) -> list[str]:
    s = opts
    a: list[str] = []
    out_dir = s.get("output_dir") or DEFAULT_SETTINGS["output_dir"]
    tmpl = s.get("filename_template") or DEFAULT_SETTINGS["filename_template"]
    if s.get("playlist_subfolder") and s.get("_is_playlist"):
        tmpl = "%(playlist_title|Playlist)s/%(playlist_index|0)03d - " + tmpl
    a += ["-P", out_dir, "-o", tmpl, "--no-mtime", "--windows-filenames"]
    if s.get("restrict_filenames"):
        a.append("--restrict-filenames")

    if s.get("mode") == "audio":
        fmt = s.get("audio_format", "mp3")
        a += ["-f", "bestaudio/best", "-x", "--audio-format", fmt]
        q = s.get("audio_quality", "320")
        a += ["--audio-quality", "0" if q == "best" or fmt in ("flac", "wav") else f"{q}K"]
    else:
        q = s.get("video_quality", "best")
        codec = s.get("video_codec", "any")
        h = "" if q == "best" else f"[height<={q}]"
        vc = {"h264": "[vcodec^=avc1]", "vp9": "[vcodec^=vp9]", "av1": "[vcodec^=av01]"}.get(codec, "")
        container = s.get("video_container", "mp4")
        if container == "mp4":
            fmt = (f"bv*{h}{vc}[ext=mp4]+ba[ext=m4a]/bv*{h}{vc}+ba/b{h}/bv*+ba/b")
        else:
            fmt = f"bv*{h}{vc}+ba/b{h}/bv*+ba/b"
        a += ["-f", fmt, "--merge-output-format", container]
        if codec == "any" and container == "mp4":
            # maior resolução primeiro; na mesma resolução, prefere H.264/AAC (abre em qualquer player)
            a += ["-S", "res,fps,vcodec:h264,acodec:aac"]
        if container == "mp4":
            a += ["--remux-video", "mp4"]
        if s.get("subtitles"):
            langs = s.get("subtitle_langs") or "pt.*,en.*"
            if s.get("ai_subtitles") == "missing" and "pt" not in langs:
                langs = "pt.*," + langs
            a += ["--sub-langs", langs, "--write-subs"]
            if s.get("auto_subtitles"):
                a.append("--write-auto-subs")
            if s.get("embed_subtitles") or s.get("ai_subtitles") == "missing":
                a.append("--embed-subs")
        elif s.get("ai_subtitles") == "missing":
            # tenta a legenda oficial em PT primeiro; a IA só entra se não existir
            a += ["--sub-langs", "pt.*", "--write-subs", "--embed-subs"]
        if s.get("embed_chapters"):
            a.append("--embed-chapters")

    if s.get("embed_thumbnail"):
        a += ["--embed-thumbnail", "--convert-thumbnails", "jpg"]
    if s.get("write_thumbnail_file"):
        a.append("--write-thumbnail")
    if s.get("embed_metadata"):
        a.append("--embed-metadata")
    if s.get("sponsorblock_remove"):
        a += ["--sponsorblock-remove", s.get("sponsorblock_categories") or "sponsor"]
    if s.get("_title"):
        # vídeo capturado da página: o link do arquivo não tem nome bom, usa o título da página
        lit = re.sub(r"\s+", " ", s["_title"]).strip()[:150].replace("%", "%%").replace(":", "\\:")
        a += ["--parse-metadata", f"{lit}:(?P<title>.+)"]
    if s.get("rate_limit"):
        a += ["-r", str(s["rate_limit"])]
    a += ["-N", str(int(s.get("concurrent_fragments") or 4))]
    a += ["-R", str(int(s.get("retries") or 10)), "--fragment-retries", str(int(s.get("retries") or 10))]
    if s.get("download_archive"):
        a += ["--download-archive", str(DATA_DIR / "archive.txt")]
    if s.get("trim_start") or s.get("trim_end"):
        st = s.get("trim_start") or "0"
        en = s.get("trim_end") or "inf"
        a += ["--download-sections", f"*{st}-{en}", "--force-keyframes-at-cuts"]
    if s.get("live_from_start"):
        a.append("--live-from-start")
    a += auth_args(s)
    extra = (s.get("extra_args") or "").strip()
    if extra:
        import shlex
        a += shlex.split(extra, posix=False)
    return a


# ---------------------------------------------------------------------- jobs

VIDEO_EXT = {".mp4", ".mkv", ".webm", ".mov", ".m4v"}
PROG = "[[P]]"
POST = "[[S]]"
FILE = "[[F]]"
TITLE = "[[T]]"


class Job:
    def __init__(self, url: str, opts: dict, title: str = "", thumbnail: str = "", is_playlist=False):
        self.id = uuid.uuid4().hex[:12]
        self.url = url
        self.opts = dict(opts)
        self.opts["_is_playlist"] = is_playlist
        self.title = title or url
        self.thumbnail = thumbnail
        self.status = "queued"   # queued scheduled running paused done error canceled
        self.percent = 0.0
        self.speed = ""
        self.eta = ""
        self.size = ""
        self.stage = ""
        self.error = ""
        self.files: list[str] = []
        self.log: list[str] = []
        self.created = time.time()
        self.finished: float | None = None
        self.start_at: float | None = opts.get("start_at")
        self.proc: subprocess.Popen | None = None
        self.item_index = ""
        self.ai_note = ""
        self.kind = "download"   # download | ai
        self.hint: dict = {}

    def to_dict(self) -> dict:
        return {k: getattr(self, k) for k in (
            "id", "url", "title", "thumbnail", "status", "percent", "speed", "eta", "size",
            "stage", "error", "files", "created", "finished", "start_at", "item_index", "ai_note", "kind", "hint")} | {
            "mode": self.opts.get("mode"),
            "format": self.opts.get("audio_format") if self.opts.get("mode") == "audio"
            else f"{self.opts.get('video_quality')}p {self.opts.get('video_container')}".replace("bestp", "Melhor"),
        }


def _human(n) -> str:
    try:
        n = float(n)
    except (TypeError, ValueError):
        return ""
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return f"{n:.1f} {unit}" if unit != "B" else f"{int(n)} B"
        n /= 1024
    return f"{n:.1f} PB"


def _fmt_eta(sec) -> str:
    try:
        sec = int(sec)
    except (TypeError, ValueError):
        return ""
    h, r = divmod(sec, 3600)
    m, s = divmod(r, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


class Manager:
    def __init__(self):
        self.jobs: dict[str, Job] = {}
        self.order: list[str] = []
        self.listeners: list = []
        self.history: list[dict] = _load_json(HISTORY_FILE, [])
        self.closing_ids: set[str] = set()   # em andamento quando o app foi fechado: voltam sozinhos
        self._wake = threading.Event()
        threading.Thread(target=self._scheduler, daemon=True).start()
        self._restore_queue()

    # ---- eventos
    def subscribe(self, q):
        with _lock:
            self.listeners.append(q)

    def unsubscribe(self, q):
        with _lock:
            if q in self.listeners:
                self.listeners.remove(q)

    def emit(self, kind: str, payload):
        msg = json.dumps({"type": kind, "data": payload}, ensure_ascii=False)
        with _lock:
            for q in list(self.listeners):
                try:
                    q.put_nowait(msg)
                except Exception:
                    pass

    def _push(self, job: Job):
        self.emit("job", job.to_dict())
        self._persist_queue()

    # ---- fila persistente
    def _persist_queue(self):
        with _lock:
            pending = [
                {"url": j.url, "opts": j.opts, "title": j.title, "thumbnail": j.thumbnail,
                 "paused": j.status == "paused" and j.id not in self.closing_ids}
                for j in (self.jobs[i] for i in self.order)
                if j.status in ("queued", "scheduled", "paused", "running") and j.kind != "ai"
            ]
        _save_json(QUEUE_FILE, pending)
        _resume_after_reboot(any(not p["paused"] for p in pending))

    def _restore_queue(self):
        """Volta a fila que ficou para trás (app fechado, PC desligado). O yt-dlp continua os
        arquivos .part de onde pararam. Só fica pausado o que o usuário tinha pausado."""
        resume = load_settings().get("resume_on_start", True)
        for p in _load_json(QUEUE_FILE, []):
            job = Job(p["url"], p["opts"], p.get("title", ""), p.get("thumbnail", ""),
                      p["opts"].get("_is_playlist", False))
            if p.get("paused") or not resume:
                job.status = "paused"
            elif job.start_at and job.start_at > time.time():
                job.status = "scheduled"
            else:
                job.stage = "Retomando…"
            with _lock:
                self.jobs[job.id] = job
                self.order.append(job.id)
        if self.order:
            self._persist_queue()
            self._wake.set()

    # ---- API
    def add(self, url, opts, title="", thumbnail="", is_playlist=False, notify=True) -> Job:
        job = Job(url, opts, title, thumbnail, is_playlist)
        if job.start_at and job.start_at > time.time():
            job.status = "scheduled"
        with _lock:
            self.jobs[job.id] = job
            self.order.append(job.id)
        if notify:
            self._push(job)
        self._wake.set()
        return job

    def list(self) -> list[dict]:
        with _lock:
            return [self.jobs[i].to_dict() for i in self.order]

    def action(self, job_id: str, act: str) -> bool:
        job = self.jobs.get(job_id)
        if not job:
            return False
        if act in ("pause", "cancel"):
            self._kill(job)
            job.status = "paused" if act == "pause" else "canceled"
            job.speed = job.eta = ""
        elif act in ("resume", "retry", "start") and job.kind == "ai":
            if job.status != "running":
                self._start_ai(job)
            return True
        elif act in ("resume", "retry", "start"):
            if job.status != "running":
                job.status = "queued"
                job.error = ""
                job.start_at = None
        elif act == "remove":
            self._kill(job)
            with _lock:
                self.jobs.pop(job_id, None)
                if job_id in self.order:
                    self.order.remove(job_id)
            self.emit("removed", job_id)
            self._persist_queue()
            return True
        elif act == "up":
            with _lock:
                i = self.order.index(job_id)
                if i > 0:
                    self.order[i - 1], self.order[i] = self.order[i], self.order[i - 1]
            self.emit("order", self.order)
        self._push(job)
        self._wake.set()
        return True

    def bulk(self, act: str):
        for jid in list(self.order):
            j = self.jobs.get(jid)
            if not j:
                continue
            if act == "pause_all" and j.status in ("queued", "running", "scheduled"):
                self.action(jid, "pause")
            elif act == "resume_all" and j.status in ("paused", "error", "canceled"):
                self.action(jid, "resume")
            elif act == "clear_done" and j.status in ("done", "canceled", "error"):
                self.action(jid, "remove")

    # ---- execução
    def _scheduler(self):
        while True:
            self._wake.wait(timeout=1.0)
            self._wake.clear()
            s = load_settings()
            maxc = max(1, int(s.get("max_concurrent") or 3))
            now = time.time()
            with _lock:
                running = sum(1 for j in self.jobs.values() if j.status == "running")
                for jid in self.order:
                    j = self.jobs[jid]
                    if j.status == "scheduled" and j.start_at and j.start_at <= now:
                        j.status = "queued"
                    if running >= maxc:
                        break
                    if j.status == "queued":
                        j.status = "running"
                        running += 1
                        threading.Thread(target=self._run, args=(j,), daemon=True).start()

    def _kill(self, job: Job):
        p = job.proc
        if p and p.poll() is None:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"],
                               capture_output=True, creationflags=CREATE_NO_WINDOW)
            else:
                p.kill()

    def _run(self, job: Job):
        job.stage = "Iniciando"
        job.error = ""
        self._push(job)
        args = build_args(job.opts)
        cmd = ytdlp_base_cmd() + args + [
            "--newline", "--progress", "--no-simulate", "--no-warnings",
            "--progress-template", f"download:{PROG}%(progress)j",
            "--progress-template", f"postprocess:{POST}%(progress.postprocessor)s",
            "--print", f"before_dl:{TITLE}%(title)s\t%(playlist_index|)s/%(n_entries|)s\t%(thumbnail|)s",
            "--print", f"after_move:{FILE}%(filepath)s",
            "--", job.url,
        ]
        Path(job.opts.get("output_dir") or DEFAULT_SETTINGS["output_dir"]).mkdir(parents=True, exist_ok=True)
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
        try:
            job.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                        encoding="utf-8", errors="replace", bufsize=1,
                                        creationflags=CREATE_NO_WINDOW, env=env)
        except Exception as e:
            job.status, job.error = "error", str(e)
            self._push(job)
            return
        last_emit = 0.0
        errors: list[str] = []
        for line in job.proc.stdout:
            line = line.rstrip("\r\n")
            if not line:
                continue
            if line.startswith(PROG):
                try:
                    p = json.loads(line[len(PROG):])
                except Exception:
                    continue
                total = p.get("total_bytes") or p.get("total_bytes_estimate")
                done = p.get("downloaded_bytes") or 0
                if total:
                    job.percent = round(min(100.0, done * 100.0 / total), 1)
                elif p.get("fragment_count"):
                    job.percent = round(100.0 * (p.get("fragment_index") or 0) / p["fragment_count"], 1)
                job.speed = (_human(p.get("speed")) + "/s") if p.get("speed") else ""
                job.eta = _fmt_eta(p.get("eta"))
                job.size = _human(total) if total else _human(done)
                job.stage = "Baixando"
                if p.get("status") == "finished":
                    job.percent = 100.0
                    job.stage = "Processando"
                now = time.time()
                if now - last_emit > 0.25:
                    last_emit = now
                    self.emit("job", job.to_dict())
            elif line.startswith(POST):
                name = line[len(POST):]
                job.stage = {
                    "Merger": "Juntando áudio e vídeo", "FFmpegExtractAudio": "Convertendo áudio",
                    "EmbedThumbnail": "Inserindo capa", "FFmpegMetadata": "Gravando metadados",
                    "FFmpegEmbedSubtitle": "Inserindo legendas", "SponsorBlock": "SponsorBlock",
                    "ModifyChapters": "Removendo trechos", "FFmpegVideoRemuxer": "Convertendo contêiner",
                    "MoveFiles": "Finalizando",
                }.get(name, name)
                self.emit("job", job.to_dict())
            elif line.startswith(TITLE):
                parts = line[len(TITLE):].split("\t")
                if parts and parts[0] and parts[0] != "NA":
                    job.title = parts[0] if not job.opts.get("_is_playlist") else job.title
                    job.stage = f"Baixando: {parts[0]}" if job.opts.get("_is_playlist") else "Baixando"
                if len(parts) > 1 and parts[1].strip("/"):
                    job.item_index = parts[1]
                if len(parts) > 2 and parts[2] and parts[2] != "NA" and not job.thumbnail:
                    job.thumbnail = parts[2]
                job.percent = 0
                self.emit("job", job.to_dict())
            elif line.startswith(FILE):
                job.files.append(line[len(FILE):])
            else:
                job.log.append(line)
                job.log = job.log[-200:]
                if "ERROR" in line:
                    errors.append(line.replace("ERROR: ", ""))
        code = job.proc.wait()
        job.proc = None
        if job.status in ("paused", "canceled"):
            self._push(job)
            return
        if code != 0 and _windows_closing(code):
            # o Windows está desligando e encerrou o yt-dlp: não é erro, continua no próximo início
            job.status, job.stage = "queued", "Retomando…"
            self._push(job)
            time.sleep(20)          # não recomeça enquanto o PC desliga
            self._wake.set()
            return
        ok = code == 0 or (job.files and not errors)
        ai_mode = job.opts.get("ai_subtitles", "off")
        if ok and ai_mode != "off" and job.opts.get("mode") != "audio":
            for f in [f for f in job.files if Path(f).suffix.lower() in VIDEO_EXT]:
                if not self._ai_subs(job, f, only_if_missing=(ai_mode == "missing")):
                    break
            if job.status in ("paused", "canceled"):
                self._push(job)
                return
        if ok:
            job.status, job.percent, job.stage = "done", 100.0, "Concluído"
            job.speed = job.eta = ""
            job.finished = time.time()
            self._add_history(job)
            self.emit("notify", {"title": "Download concluído", "body": job.title, "id": job.id})
            self.emit("library", job.id)
        else:
            job.error = "\n".join(errors[-3:]) or "\n".join(job.log[-3:]) or f"Código {code}"
            job.hint = explain(job.error, job.opts.get("_page_url") or job.url)
            # site não reconhecido (ex.: download direto sem analisar): tenta capturar da página uma vez
            if (job.hint.get("kind") not in ("login", "challenge") and not job.opts.get("_sniffed")
                    and job.opts.get("sniff_fallback", True) and UNSUPPORTED_RE.search(job.error)):
                job.stage = "Capturando o vídeo da página…"
                self._push(job)
                try:
                    from . import browser
                    sn = browser.sniff(job.url)
                    if sn["candidates"]:
                        job.opts.update({"_sniffed": True, "_page_url": job.url, "_referer": sn["referer"],
                                         "_ua": sn["user_agent"], "_title": sn["title"]})
                        if job.title == job.url:
                            job.title = sn["title"]
                        job.url = sn["candidates"][0]["url"]
                        job.error, job.hint, job.status = "", {}, "queued"
                        self._push(job)
                        self._wake.set()
                        return
                except Exception as e:
                    job.error += f"\n(captura da página falhou: {e})"
            job.status = "error"
            job.stage = "Falhou"
        self._push(job)
        self._wake.set()

    def _ai_subs(self, job: Job, file: str, only_if_missing: bool) -> bool:
        """Gera legenda pt-BR por IA num subprocesso. Retorna False se o job foi pausado/cancelado."""
        o = job.opts
        import importlib.util
        if importlib.util.find_spec("faster_whisper") is None:
            job.ai_note = ("Legenda IA não gerada: o pacote opcional \"Legendas por IA\" não está instalado. "
                           "Instale em Ajustes → Dependências ou reinstale o Capta marcando esse pacote.")
            self._push(job)
            return True
        cmd = [python_exe(), "-m", "capta.aisubs", file, "--model", o.get("ai_model") or "medium",
               "--translator", o.get("ai_translator") or "google"]
        if o.get("ai_embed", True):
            cmd.append("--embed")
        if o.get("ai_keep_srt", True):
            cmd.append("--keep-srt")
        if only_if_missing:
            cmd.append("--only-if-missing")
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
        job.stage, job.percent, job.speed, job.eta = "Legenda IA: preparando…", 0.0, "", ""
        self._push(job)
        job.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                    encoding="utf-8", errors="replace", bufsize=1, cwd=str(APP_DIR),
                                    creationflags=CREATE_NO_WINDOW, env=env)
        err = []
        for line in job.proc.stdout:
            line = line.rstrip()
            if line.startswith("[[A]]"):
                try:
                    p = json.loads(line[5:])
                except Exception:
                    continue
                job.stage = "Legenda IA: " + p["stage"]
                if p.get("percent") is not None:
                    job.percent = float(p["percent"])
                self.emit("job", job.to_dict())
            elif line.startswith("[[R]]"):
                r = json.loads(line[5:])
                if r.get("skipped"):
                    job.stage = "Já tinha legenda PT"
                    job.ai_note = "Já veio com legenda em português; IA não foi necessária"
                elif r.get("srt"):
                    if r["srt"] not in job.files:
                        job.files.insert(0, r["srt"]) if job.files else job.files.append(r["srt"])
                    job.ai_note = f"Legenda pt-BR gerada (áudio: {r.get('language')})" + (
                        ", embutida" if r.get("embedded") else "")
            elif line.startswith("ERROR"):
                err.append(line.replace("ERROR: ", ""))
        code = job.proc.wait()
        job.proc = None
        if job.status in ("paused", "canceled"):
            return False
        if code != 0:
            job.ai_note = "Legenda IA falhou: " + ("; ".join(err) or f"código {code}")
        self._push(job)
        return True

    def ai_subs_for(self, path: str, title: str = "", thumbnail: str = "") -> Job:
        """Cria uma tarefa só de legenda IA para um arquivo já baixado."""
        s = load_settings()
        job = Job(path, s, f"🤖 Legenda IA: {title or Path(path).name}", thumbnail)
        job.kind = "ai"
        job.files = [path]
        with _lock:
            self.jobs[job.id] = job
            self.order.append(job.id)
        self._start_ai(job)
        return job

    def _start_ai(self, job: Job):
        path = job.url
        job.status, job.error, job.ai_note = "running", "", ""
        self._push(job)

        def work():
            self._ai_subs(job, path, only_if_missing=False)
            if job.status == "running":
                failed = job.ai_note.startswith("Legenda IA falhou")
                job.status = "error" if failed else "done"
                job.error = job.ai_note if failed else ""
                job.stage = "Falhou" if failed else "Concluído"
                job.percent = 100.0 if not failed else job.percent
                job.files = [f for f in job.files if f != path] + [path]
                job.finished = time.time()
                if not failed:
                    self.emit("notify", {"title": "Legenda pronta", "body": job.ai_note, "id": job.id})
                    self.emit("library", job.id)
            self._push(job)
        threading.Thread(target=work, daemon=True).start()

    def _add_history(self, job: Job):
        entry = {
            "id": job.id, "title": job.title, "url": job.url, "thumbnail": job.thumbnail,
            "files": job.files, "mode": job.opts.get("mode"), "date": datetime.now().isoformat(timespec="seconds"),
        }
        with _lock:
            self.history.insert(0, entry)
            self.history = self.history[:1000]
            _save_json(HISTORY_FILE, self.history)
        self.emit("history", entry)

    def clear_history(self):
        with _lock:
            self.history = []
            _save_json(HISTORY_FILE, [])

    def running_count(self) -> int:
        return sum(1 for j in self.jobs.values() if j.status == "running")


def _windows_closing(code: int) -> bool:
    if os.name != "nt":
        return False
    import ctypes
    SM_SHUTTINGDOWN = 0x2000
    return bool(ctypes.windll.user32.GetSystemMetrics(SM_SHUTTINGDOWN)) or code in (0xC000013A, 0x40010004)


_RUNONCE_STATE: bool | None = None


def _resume_after_reboot(pending: bool) -> None:
    """Com downloads pendentes, agenda o Capta para abrir (só na bandeja) no próximo login do
    Windows, uma única vez (chave RunOnce). Sem pendências, remove o agendamento."""
    global _RUNONCE_STATE
    if os.name != "nt" or pending == _RUNONCE_STATE:
        return
    _RUNONCE_STATE = pending
    try:
        import winreg
        key = winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\RunOnce")
        with key:
            if pending and load_settings().get("resume_on_start", True):
                vbs = APP_DIR / "Capta.vbs"
                winreg.SetValueEx(key, "CaptaRetomar", 0, winreg.REG_SZ, f'wscript.exe "{vbs}" --tray')
            else:
                try:
                    winreg.DeleteValue(key, "CaptaRetomar")
                except FileNotFoundError:
                    pass
    except OSError:
        pass


def update_ytdlp() -> str:
    r = run_hidden([python_exe(), "-m", "pip", "install", "-U", "--disable-pip-version-check",
                    "yt-dlp[default]"], timeout=300)
    v = run_hidden([python_exe(), "-m", "yt_dlp", "--version"], timeout=60)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[-500:])
    return v.stdout.strip()


def ytdlp_version() -> str:
    try:
        from importlib.metadata import version
        return version("yt-dlp")
    except Exception:
        return "?"


_SITES = 0


def _count_sites():
    global _SITES
    try:
        from yt_dlp.extractor import gen_extractor_classes
        _SITES = sum(1 for _ in gen_extractor_classes())
    except Exception:
        pass


threading.Thread(target=_count_sites, daemon=True).start()


def supported_sites_count() -> int:
    return _SITES
