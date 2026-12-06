"""Servidor local do Capta (HTTP + Server-Sent Events) e janela do app."""
from __future__ import annotations

import json
import mimetypes
import os
import queue
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import re

from . import __version__, browser, engine, health, library, subs, updater

HOST = "127.0.0.1"
PORT = int(os.environ.get("CAPTA_PORT", "47821"))
WEB_DIR = engine.APP_DIR / "web"
MANAGER: engine.Manager | None = None
SUBS = None
CAPTURE = None
LAST_PING = time.time()
CLIENTS = 0


def _pick_folder(initial: str) -> str:
    script = (
        "import tkinter as tk, sys\n"
        "from tkinter import filedialog\n"
        "r=tk.Tk(); r.withdraw(); r.attributes('-topmost', True)\n"
        "p=filedialog.askdirectory(initialdir=sys.argv[1] or None, title='Escolha a pasta de destino')\n"
        "print(p or '')\n"
    )
    r = subprocess.run([engine.python_exe(), "-c", script, initial or ""], capture_output=True, text=True,
                       encoding="utf-8", creationflags=engine.CREATE_NO_WINDOW)
    return r.stdout.strip().replace("/", "\\")


def _pick_file() -> str:
    script = (
        "import tkinter as tk\n"
        "from tkinter import filedialog\n"
        "r=tk.Tk(); r.withdraw(); r.attributes('-topmost', True)\n"
        "print(filedialog.askopenfilename(title='Arquivo de cookies (Netscape)', "
        "filetypes=[('Cookies','*.txt'),('Todos','*.*')]) or '')\n"
    )
    r = subprocess.run([engine.python_exe(), "-c", script], capture_output=True, text=True,
                       encoding="utf-8", creationflags=engine.CREATE_NO_WINDOW)
    return r.stdout.strip().replace("/", "\\")


def _clipboard() -> str:
    try:
        import tkinter as tk
        r = tk.Tk()
        r.withdraw()
        try:
            return r.clipboard_get()
        finally:
            r.destroy()
    except Exception:
        return ""


def _open_path(path: str, select: bool = False):
    p = Path(path)
    if os.name == "nt":
        if select and p.exists():
            subprocess.Popen(["explorer", "/select,", str(p)])
        else:
            os.startfile(str(p if p.exists() else p.parent))
    else:
        subprocess.Popen(["xdg-open", str(p if p.is_dir() else p.parent)])


class Handler(BaseHTTPRequestHandler):
    server_version = f"Capta/{__version__}"

    def log_message(self, *a):
        pass

    # ---- helpers
    def _json(self, data, code=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        return json.loads(self.rfile.read(n).decode("utf-8"))

    def _origin_ok(self) -> bool:
        # bloqueia requisições de outros sites (CSRF contra o servidor local)
        origin = self.headers.get("Origin")
        return origin is None or origin in (f"http://{HOST}:{PORT}", f"http://localhost:{PORT}")

    # ---- GET
    def do_GET(self):
        global LAST_PING
        u = urlparse(self.path)
        path = u.path
        if path == "/api/events":
            return self._sse()
        if path == "/api/state":
            LAST_PING = time.time()
            return self._json({
                "jobs": MANAGER.list(),
                "settings": engine.load_settings(),
                "history": MANAGER.history[:300],
                "version": engine.ytdlp_version(),
                "ffmpeg": bool(shutil.which("ffmpeg")),
                "sites": engine.supported_sites_count(),
                "health": health.status(),
                "tray": TRAY is not None,
                "app_version": __version__,
            })
        if path == "/api/app-update":
            return self._json(updater.check(force=parse_qs(u.query).get("force") == ["1"]))
        if path == "/api/app-update/progress":
            return self._json(updater.progress())
        if path == "/api/ping":
            LAST_PING = time.time()
            return self._json({"ok": True, "running": MANAGER.running_count()})
        if path == "/api/browser":
            return self._json(browser.status())
        if path == "/api/capture":
            return self._json(CAPTURE.public() if CAPTURE else {})
        if path == "/api/browsers":
            return self._json({"items": browser.installed_browsers()})
        if path == "/api/subs":
            return self._json({"subs": SUBS.list()})
        if path == "/api/library/search":
            q = parse_qs(u.query).get("q", [""])[0]
            if not library._index:
                library.scan()
            return self._json({"hits": library.search_subs(q)})
        if path == "/api/library":
            return self._json({"items": library.scan(), "dirs": [str(d) for d in library.library_dirs()]})
        if path.startswith("/media/"):
            return self._media(path)
        if path == "/api/clipboard":
            return self._json({"text": _clipboard()})
        if path == "/api/search":
            q = parse_qs(u.query)
            try:
                return self._json(engine.search(q.get("q", [""])[0], q.get("site", ["yt"])[0]))
            except Exception as e:
                return self._json({"error": str(e)}, 400)
        return self._static(path)

    def _static(self, path: str):
        if path in ("", "/"):
            path = "/index.html"
        f = (WEB_DIR / path.lstrip("/")).resolve()
        if WEB_DIR.resolve() not in f.parents or not f.is_file():
            self.send_error(404)
            return
        data = f.read_bytes()
        self.send_response(200)
        ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype.endswith("javascript"):
            ctype += "; charset=utf-8"
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    # ---- mídia da biblioteca
    def _media(self, path: str):
        parts = path.split("/")          # ['', 'media', kind, id, ...]
        if len(parts) < 4:
            return self.send_error(404)
        kind, mid = parts[2], parts[3].split(".")[0]
        if kind == "thumb":
            f = library.thumb(mid)
            return self._file(f, "image/jpeg", cache=True) if f else self.send_error(404)
        if kind == "preview":
            f = library.preview(mid)
            return self._file(f, "video/mp4", cache=True) if f else self.send_error(404)
        if kind == "sprite":
            f = library.sprite(mid)
            return self._file(f, "image/jpeg", cache=True) if f else self.send_error(404)
        if kind == "spriteinfo":
            return self._json(library.sprite_info(mid) or {})
        if kind == "subs":
            return self._json(library.subtitle_tracks(mid))
        if kind == "vtt" and len(parts) >= 5:
            f = library.vtt(mid, parts[4].split(".")[0])
            return self._file(f, "text/vtt; charset=utf-8") if f else self.send_error(404)
        if kind == "seekpoint":
            return self._json({"t": library.seek_point(mid, float(parse_qs(urlparse(self.path).query).get("t", ["0"])[0]))})
        if kind == "stream":
            return self._stream(mid, parse_qs(urlparse(self.path).query))
        if kind == "file":
            it = library.get(mid)
            if not it:
                return self.send_error(404)
            ctype = mimetypes.guess_type(it["path"])[0] or "application/octet-stream"
            if it["ext"] == "opus":
                ctype = "audio/ogg"
            return self._file(Path(it["path"]), ctype)
        self.send_error(404)

    def _stream(self, mid: str, q: dict):
        """Converte na hora para MP4 fragmentado (MKV, HEVC, AVI…) a partir do segundo ?t=."""
        it = library.get(mid)
        ff = shutil.which("ffmpeg")
        if not it or not ff:
            return self.send_error(404)
        try:
            t = max(0.0, float(q.get("t", ["0"])[0]))
        except ValueError:
            t = 0.0
        copy_v = (it.get("vcodec") or "") == "h264"
        cmd = [ff, "-nostdin", "-v", "error", "-ss", f"{t:.3f}", "-i", it["path"], "-map", "0:v:0", "-map", "0:a:0?",
               "-sn", "-dn"]
        if copy_v:
            cmd += ["-c:v", "copy"]
        else:
            # keyframe a cada ~2 s: o player começa e salta mais rápido
            cmd += ["-c:v", "libx264", "-preset", "veryfast", "-tune", "zerolatency", "-crf", "22",
                    "-g", "48", "-keyint_min", "24", "-pix_fmt", "yuv420p", "-vf", "scale=-2:'min(1080,ih)'"]
        cmd += ["-c:a", "aac", "-b:a", "192k", "-ac", "2", "-f", "mp4", "-frag_duration", "1000000",
                "-movflags", "frag_keyframe+empty_moov+default_base_moof", "pipe:1"]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                creationflags=engine.CREATE_NO_WINDOW)
        self.send_response(200)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            while True:
                chunk = proc.stdout.read(256 * 1024)
                if not chunk:
                    break
                self.wfile.write(chunk)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            pass
        finally:
            proc.kill()
            proc.wait()

    def _file(self, f: Path, ctype: str, cache: bool = False):
        """Envia arquivo com suporte a Range (necessário para avançar/voltar no player)."""
        try:
            size = f.stat().st_size
            fh = open(f, "rb")
        except OSError:
            return self.send_error(404)
        start, end = 0, size - 1
        rng = self.headers.get("Range")
        m = re.match(r"bytes=(\d*)-(\d*)", rng or "")
        with fh:
            if m and (m.group(1) or m.group(2)):
                if m.group(1):
                    start = int(m.group(1))
                    end = int(m.group(2)) if m.group(2) else size - 1
                else:
                    start = max(0, size - int(m.group(2)))
                end = min(end, size - 1)
                if start > end:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.end_headers()
                    return
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            else:
                self.send_response(200)
            length = end - start + 1
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(length))
            self.send_header("Cache-Control", "max-age=86400" if cache else "no-cache")
            self.end_headers()
            fh.seek(start)
            try:
                while length > 0:
                    chunk = fh.read(min(1024 * 512, length))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    length -= len(chunk)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                pass

    def _sse(self):
        global CLIENTS, LAST_PING
        q: queue.Queue = queue.Queue(maxsize=5000)
        MANAGER.subscribe(q)
        CLIENTS += 1
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        try:
            while True:
                try:
                    msg = q.get(timeout=15)
                    self.wfile.write(f"data: {msg}\n\n".encode("utf-8"))
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                self.wfile.flush()
                LAST_PING = time.time()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            pass
        finally:
            MANAGER.unsubscribe(q)
            CLIENTS -= 1
            LAST_PING = time.time()

    # ---- POST
    def do_POST(self):
        if not self._origin_ok():
            return self._json({"error": "origem bloqueada"}, 403)
        path = urlparse(self.path).path
        try:
            b = self._body()
        except Exception:
            return self._json({"error": "JSON inválido"}, 400)
        try:
            if path == "/api/info":
                try:
                    return self._json(engine.fetch_info(b["url"].strip()))
                except engine.InfoError as e:
                    return self._json({"error": str(e), "hint": e.hint}, 400)
            if path == "/api/browser/login":
                browser.open_login(b.get("url") or "https://x.com/login")
                return self._json({"ok": True})
            if path == "/api/browser/export":
                return self._json({"cookies": browser.export_cookies(), **browser.status()})
            if path == "/api/capture/start":
                CAPTURE.start(b["url"].strip())
                return self._json(CAPTURE.public())
            if path == "/api/capture/stop":
                CAPTURE.stop()
                return self._json({"ok": True})
            if path == "/api/browser/import":
                n = browser.import_from_browser(b["browser"])
                # passa a usar a cópia do Capta (não depende do navegador fechado)
                s = engine.load_settings()
                s.update({"cookies_browser": "", "use_capta_login": True})
                engine.save_settings(s)
                return self._json({"imported": n, **browser.status()})
            if path == "/api/browser/clear":
                browser.clear_login()
                return self._json({"ok": True})
            if path == "/api/download":
                base = engine.load_settings()
                base.update(b.get("options") or {})
                created = []
                for it in b.get("items") or []:
                    o = dict(base)
                    if it.get("referer"):      # vídeo capturado da página: precisa do mesmo Referer/User-Agent
                        o.update({"_referer": it["referer"], "_ua": it.get("user_agent", ""),
                                  "_page_url": it.get("page_url", ""), "_sniffed": True,
                                  "_title": it.get("title", ""), "_cookies_file": it.get("cookies_file", "")})
                    j = MANAGER.add(it["url"], o, it.get("title", ""), it.get("thumbnail", ""),
                                    bool(it.get("playlist")))
                    if not base.get("auto_start", True) and j.status == "queued":
                        j.status = "paused"
                        MANAGER._push(j)
                    created.append(j.id)
                return self._json({"ids": created})
            if path == "/api/job":
                return self._json({"ok": MANAGER.action(b["id"], b["action"])})
            if path == "/api/ai-subs":
                p = b["path"]
                if not Path(p).is_file():
                    return self._json({"error": "Arquivo não encontrado (foi movido ou apagado?)"}, 400)
                j = MANAGER.ai_subs_for(p, b.get("title", ""), b.get("thumbnail", ""))
                return self._json({"id": j.id})
            if path == "/api/subs/add":
                return self._json(SUBS.add(b["url"], b.get("options") or {}, int(b.get("backfill") or 0)))
            if path == "/api/subs/update":
                SUBS.update(b["id"], b.get("fields") or {})
                return self._json({"ok": True})
            if path == "/api/subs/remove":
                SUBS.remove(b["id"])
                return self._json({"ok": True})
            if path == "/api/subs/check":
                SUBS.check(b.get("id"))
                return self._json({"ok": True})
            if path == "/api/library/delete":
                return self._json({"ok": library.delete(b["id"])})
            if path == "/api/library/open":
                it = library.get(b["id"])
                if it:
                    _open_path(it["path"], bool(b.get("select")))
                return self._json({"ok": bool(it)})
            if path == "/api/bulk":
                MANAGER.bulk(b["action"])
                return self._json({"ok": True})
            if path == "/api/settings":
                old = engine.load_settings().get("start_with_windows")
                s = engine.save_settings(b)
                if s.get("start_with_windows") != old:
                    from . import tray
                    tray.set_startup(bool(s.get("start_with_windows")))
                return self._json(s)
            if path == "/api/health/install":
                return self._json({"message": health.install(b["key"])})
            if path == "/api/pick-folder":
                return self._json({"path": _pick_folder(b.get("initial", ""))})
            if path == "/api/pick-file":
                return self._json({"path": _pick_file()})
            if path == "/api/open":
                _open_path(b["path"], bool(b.get("select")))
                return self._json({"ok": True})
            if path == "/api/update":
                return self._json({"version": engine.update_ytdlp()})
            if path == "/api/app-update/install":
                def ready(p):
                    updater.run_installer(p)
                    threading.Thread(target=_shutdown, daemon=True).start()
                updater.start_install(ready)
                return self._json({"ok": True})
            if path == "/api/history/clear":
                MANAGER.clear_history()
                return self._json({"ok": True})
            if path == "/api/quit":
                threading.Thread(target=_shutdown, daemon=True).start()
                return self._json({"ok": True})
        except Exception as e:
            return self._json({"error": str(e)}, 400)
        self._json({"error": "rota desconhecida"}, 404)


HTTPD: ThreadingHTTPServer | None = None


def _shutdown():
    time.sleep(0.3)
    running = [jid for jid, j in MANAGER.jobs.items() if j.status == "running"]
    MANAGER.closing_ids = set(running)        # fechar o app não é "pausar": volta sozinho ao abrir
    for jid in running:
        MANAGER.action(jid, "pause")          # encerra o yt-dlp; o .part fica no disco
    MANAGER._persist_queue()
    os._exit(0)


TRAY = None


def _watchdog():
    """Sem bandeja (ou com 'fechar para a bandeja' desligado): fecha quando a janela fecha e nada está baixando."""
    while True:
        time.sleep(10)
        if TRAY and engine.load_settings().get("close_to_tray", True):
            continue
        idle = time.time() - LAST_PING
        busy = MANAGER.running_count() or any(j.status in ("queued", "scheduled") for j in MANAGER.jobs.values())
        if CLIENTS <= 0 and idle > 45 and not busy:
            _shutdown()


def _port_in_use() -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex((HOST, PORT)) == 0


def _edge_path() -> str | None:
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
        if base:
            p = Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
            if p.exists():
                return str(p)
    for name in ("msedge", "chrome", "google-chrome", "chromium"):
        p = shutil.which(name)
        if p:
            return p
    return None


def open_window(force: bool = False):
    """Abre a janela. Com jogo aberto: nunca no monitor principal; sem monitor livre, só bandeja.
    force=True (clique no ícone da bandeja) abre mesmo assim, mas ainda evita o monitor do jogo se der."""
    url = f"http://{HOST}:{PORT}/"
    browser = _edge_path()
    if not browser:
        webbrowser.open(url)
        return
    try:
        from . import screens
        place = screens.window_placement()
    except Exception:
        place = {"open": True}
    if not place.get("open") and not force:
        if TRAY and TRAY.icon:
            try:
                TRAY.icon.notify("Jogo aberto: o Capta ficou na bandeja. Clique no ícone para abrir.", "Capta")
            except Exception:
                pass
        return
    profile = engine.DATA_DIR / "window-profile"
    args = [browser, f"--app={url}", f"--user-data-dir={profile}", "--no-first-run",
            "--no-default-browser-check", "--disable-features=Translate"]
    kw = {}
    if "x" in place:   # jogo aberto: monitor secundário e sem roubar o foco
        args += [f"--window-position={place['x']},{place['y']}", f"--window-size={place['w']},{place['h']}"]
        kw["startupinfo"] = screens.no_activate_startupinfo()
    else:
        args.append("--window-size=1280,820")
    subprocess.Popen(args, creationflags=engine.CREATE_NO_WINDOW, **kw)
    if place.get("refocus"):
        threading.Timer(1.5, screens.refocus, args=(place["refocus"],)).start()
        threading.Timer(3.5, screens.refocus, args=(place["refocus"],)).start()


def main():
    global MANAGER, HTTPD, TRAY, SUBS, CAPTURE
    headless = "--no-window" in sys.argv      # testes/servidor puro: sem janela, sem bandeja
    to_tray = "--tray" in sys.argv            # início com o Windows: só o ícone
    if _port_in_use():
        if not headless and not to_tray:
            open_window()
        return
    MANAGER = engine.Manager()
    SUBS = subs.Subscriptions(MANAGER)
    CAPTURE = browser.Capture(MANAGER.emit)
    HTTPD = ThreadingHTTPServer((HOST, PORT), Handler)
    HTTPD.daemon_threads = True
    if not headless:
        from . import tray
        t = tray.Tray(open_window, MANAGER, _shutdown, lambda: CLIENTS > 0)
        if t.start():
            TRAY = t
        threading.Thread(target=_watchdog, daemon=True).start()
        if not to_tray:
            threading.Timer(0.4, open_window).start()
    print(f"Capta rodando em http://{HOST}:{PORT}/")
    HTTPD.serve_forever()


if __name__ == "__main__":
    main()
