"""Navegador próprio do Capta (Edge com perfil separado).

- login: você entra nos sites nesse navegador; o Capta exporta os cookies via DevTools (sem descriptografar nada)
  para %APPDATA%\\Capta\\cookies.txt, usado pelo yt-dlp.
- sniff: abre uma página que o yt-dlp não reconhece, dá play e captura os links de mídia (MP4/HLS/DASH).
"""
from __future__ import annotations

import asyncio
import json
import re
import shutil
import socket
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

from . import engine

PROFILE = engine.DATA_DIR / "browser-profile"
COOKIES = engine.DATA_DIR / "cookies.txt"
_state = {"login_open": False, "last_export": None, "count": 0, "domains": []}
_lock = threading.Lock()


def edge_path() -> str | None:
    import os
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
        if base:
            p = Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
            if p.exists():
                return str(p)
    return shutil.which("msedge") or shutil.which("chrome")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def status() -> dict:
    info = dict(_state)
    info["has_cookies"] = COOKIES.exists()
    if COOKIES.exists() and not info["domains"]:
        info["domains"] = _domains_from_file()
        info["count"] = len(info["domains"])
    return info


def _domains_from_file() -> list[str]:
    doms = set()
    try:
        for line in COOKIES.read_text(encoding="utf-8").splitlines():
            if line and not line.startswith("#"):
                d = line.split("\t")[0].lstrip(".")
                doms.add(".".join(d.split(".")[-2:]))
    except OSError:
        pass
    return sorted(doms)


# ------------------------------------------------------------------ DevTools

class _Headless:
    """Edge headless com o perfil do Capta e porta de depuração."""

    def __init__(self):
        self.port = _free_port()
        exe = edge_path()
        if not exe:
            raise RuntimeError("Edge/Chrome não encontrado")
        PROFILE.mkdir(parents=True, exist_ok=True)
        self.proc = subprocess.Popen([
            exe, "--headless=new", f"--remote-debugging-port={self.port}", f"--user-data-dir={PROFILE}",
            "--no-first-run", "--no-default-browser-check", "--mute-audio", "--disable-gpu",
            "--autoplay-policy=no-user-gesture-required", "--window-size=1280,800", "about:blank"],
            creationflags=engine.CREATE_NO_WINDOW, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.ws_url = None
        for _ in range(60):
            try:
                v = json.load(urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json/version", timeout=1))
                self.ws_url = v["webSocketDebuggerUrl"]
                break
            except Exception:
                if self.proc.poll() is not None:
                    raise RuntimeError("O navegador do Capta já está aberto. Feche a janela de login e tente de novo.")
                time.sleep(0.25)
        if not self.ws_url:
            self.close()
            raise RuntimeError("Não consegui iniciar o navegador do Capta")

    def close(self):
        try:
            self.proc.kill()
            self.proc.wait(timeout=5)
        except Exception:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


class _CDP:
    def __init__(self, ws):
        self.ws, self.n, self.events = ws, 0, []

    async def call(self, method, session=None, **params):
        self.n += 1
        msg = {"id": self.n, "method": method, "params": params}
        if session:
            msg["sessionId"] = session
        await self.ws.send(json.dumps(msg))
        while True:
            m = json.loads(await self.ws.recv())
            if m.get("id") == self.n:
                if "error" in m:
                    raise RuntimeError(m["error"].get("message"))
                return m.get("result", {})
            self.events.append(m)


# ------------------------------------------------------------------ login e cookies

def open_login(url: str = "https://x.com/login"):
    """Abre o navegador do Capta (visível) para você entrar nos sites. Ao fechar, exporta os cookies."""
    exe = edge_path()
    if not exe:
        raise RuntimeError("Edge/Chrome não encontrado")
    with _lock:
        if _state["login_open"]:
            raise RuntimeError("O navegador do Capta já está aberto.")
        _state["login_open"] = True
    PROFILE.mkdir(parents=True, exist_ok=True)
    proc = subprocess.Popen([exe, f"--user-data-dir={PROFILE}", "--no-first-run", "--no-default-browser-check",
                             "--new-window", url])

    def wait_and_export():
        try:
            proc.wait()
            # o Edge às vezes passa a janela para outro processo: espera o perfil ser liberado
            for _ in range(120):
                if not (PROFILE / "lockfile").exists():
                    break
                time.sleep(1)
            time.sleep(1)
            try:
                export_cookies()
            except Exception as e:
                _state["last_error"] = str(e)
        finally:
            _state["login_open"] = False
    threading.Thread(target=wait_and_export, daemon=True).start()


def export_cookies() -> int:
    """Lê todos os cookies do perfil do Capta e grava em formato Netscape (cookies.txt)."""
    import websockets

    async def run():
        async with websockets.connect(h.ws_url, max_size=100_000_000) as ws:
            return (await _CDP(ws).call("Storage.getCookies")).get("cookies", [])

    with _Headless() as h:
        cookies = asyncio.run(run())
    lines = ["# Netscape HTTP Cookie File", "# Gerado pelo Capta a partir do navegador do Capta", ""]
    for c in cookies:
        dom = c["domain"]
        incl = "TRUE" if dom.startswith(".") else "FALSE"
        exp = int(c["expires"]) if c.get("expires", -1) > 0 else 0
        name = c["name"]
        if c.get("httpOnly"):
            dom = "#HttpOnly_" + dom
        lines.append("\t".join([dom, incl, c.get("path", "/"), "TRUE" if c.get("secure") else "FALSE",
                                str(exp), name, c.get("value", "")]))
    COOKIES.write_text("\n".join(lines) + "\n", encoding="utf-8")
    _state["last_export"] = time.time()
    _state["domains"] = _domains_from_file()
    _state["count"] = len(_state["domains"])
    return len(cookies)


IMPORT_SCRIPT = r"""
import sys, http.cookiejar
from yt_dlp.cookies import extract_cookies_from_browser
from yt_dlp.utils import YoutubeDLCookieJar
browser, profile, out = sys.argv[1], sys.argv[2] or None, sys.argv[3]
jar = extract_cookies_from_browser(browser, profile)
dst = YoutubeDLCookieJar(out)
try:
    dst.load(ignore_discard=True, ignore_expires=True)
except Exception:
    pass
n = 0
for c in jar:
    dst.set_cookie(c); n += 1
dst.save(ignore_discard=True, ignore_expires=True)
print(n)
"""


def import_from_browser(browser: str) -> int:
    """Copia os cookies de um navegador instalado para o cookies.txt do Capta (o navegador precisa estar fechado)."""
    import os
    profile = ""
    if browser == "operagx":
        browser, profile = "opera", str(Path(os.environ.get("APPDATA", "")) / "Opera Software" / "Opera GX Stable")
    r = engine.run_hidden([engine.python_exe(), "-c", IMPORT_SCRIPT, browser, profile, str(COOKIES)], timeout=120)
    if r.returncode != 0:
        err = (r.stderr or r.stdout).strip().splitlines()[-1:] or ["erro desconhecido"]
        if "Could not copy" in err[0] or "database is locked" in err[0]:
            raise RuntimeError("O navegador está aberto e trava os cookies. Feche-o por completo "
                               "(inclusive na bandeja do Windows) e clique em Importar de novo.")
        if "DPAPI" in err[0] or "decrypt" in err[0].lower():
            raise RuntimeError("Não consegui descriptografar os cookies desse navegador. Use 'Entrar no X' do Capta.")
        raise RuntimeError(err[0])
    _state["last_export"] = time.time()
    _state["domains"] = _domains_from_file()
    _state["count"] = len(_state["domains"])
    return int((r.stdout or "0").strip().splitlines()[-1] or 0)


def clear_login():
    COOKIES.unlink(missing_ok=True)
    shutil.rmtree(PROFILE, ignore_errors=True)
    _state.update({"last_export": None, "count": 0, "domains": []})


# ------------------------------------------------------------------ captura de mídia

MEDIA_RE = re.compile(r"\.(m3u8|mpd|mp4|webm|m4v|mov|mp3|m4a|aac|ogg|flv)(\?|$)", re.I)
SKIP_RE = re.compile(r"(\.m4s|\.ts|/seg[-_]?\d|/segment|/chunk|/frag|init\.mp4|\bads?\b|doubleclick|googlesyndication|"
                     r"preroll|vast|beacon|analytics|thumbnail|sprite|preview\.mp4)", re.I)


def sniff(url: str, wait: float = 12.0) -> dict:
    """Abre a página no navegador do Capta, tenta dar play e devolve os links de mídia encontrados."""
    import websockets

    async def run(ws_url):
        async with websockets.connect(ws_url, max_size=100_000_000) as ws:
            cdp = _CDP(ws)
            tid = (await cdp.call("Target.createTarget", url="about:blank"))["targetId"]
            sid = (await cdp.call("Target.attachToTarget", targetId=tid, flatten=True))["sessionId"]
            await cdp.call("Network.enable", session=sid)
            await cdp.call("Page.enable", session=sid)
            await cdp.call("Page.navigate", session=sid, url=url)
            found: dict[str, dict] = {}
            ua = ""
            play_js = ("(() => { document.querySelectorAll('video,audio').forEach(v => { v.muted = true; "
                       "try { v.play(); } catch (e) {} });"
                       "const b = document.querySelector('[aria-label*=\"lay\" i],[class*=\"play\" i],.vjs-big-play-button,"
                       ".jw-icon-display,.plyr__control--overlaid'); if (b) b.click();"
                       "return [document.title, [...document.querySelectorAll('video,source')].map(v => v.currentSrc || v.src)"
                       ".filter(Boolean)]; })()")
            title, dom_srcs = "", []
            end = time.time() + wait
            clicked = 0
            while time.time() < end:
                try:
                    msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=0.5))
                except asyncio.TimeoutError:
                    msg = None
                for m in ([msg] if msg else []) + cdp.events:
                    p = m.get("params", {})
                    if m.get("method") == "Network.requestWillBeSent":
                        ua = ua or p.get("request", {}).get("headers", {}).get("User-Agent", "")
                    if m.get("method") == "Network.responseReceived":
                        r = p.get("response", {})
                        u, mime = r.get("url", ""), (r.get("mimeType") or "").lower()
                        is_media = MEDIA_RE.search(u.split("#")[0]) or mime.startswith(("video/", "audio/")) \
                            or "mpegurl" in mime or "dash+xml" in mime
                        if is_media and not SKIP_RE.search(u) and u.startswith("http"):
                            size = int(r.get("headers", {}).get("content-length") or r.get("encodedDataLength") or 0)
                            found[u] = {"url": u, "mime": mime, "size": size}
                cdp.events.clear()
                if time.time() > end - wait + 3 * (clicked + 1) and clicked < 3:   # tenta dar play algumas vezes
                    clicked += 1
                    try:
                        res = await cdp.call("Runtime.evaluate", session=sid, expression=play_js, returnByValue=True)
                        title, dom_srcs = res.get("result", {}).get("value", ["", []])
                    except Exception:
                        pass
                if any("m3u8" in u or "mpd" in u for u in found) and time.time() > end - wait + 6:
                    break
            for s in dom_srcs:
                if s.startswith("http") and not SKIP_RE.search(s):
                    found.setdefault(s, {"url": s, "mime": "", "size": 0})
            return title, list(found.values()), ua

    with _Headless() as h:
        title, cands, ua = asyncio.run(run(h.ws_url))

    def score(c):
        u = c["url"].lower()
        s = 0
        if "master" in u or "playlist" in u:
            s += 50
        if ".m3u8" in u or "mpegurl" in c["mime"]:
            s += 40
        if ".mpd" in u:
            s += 30
        if c["mime"].startswith("video/") or re.search(r"\.(mp4|webm|m4v|mov)", u):
            s += 20
        return s + min(c["size"] / 1e7, 20)
    cands.sort(key=score, reverse=True)
    return {"title": title or url, "candidates": cands, "user_agent": ua, "referer": url}


def _score(c: dict) -> float:
    u = c["url"].lower()
    s = 0.0
    if "master" in u or "playlist" in u:
        s += 50
    if ".m3u8" in u or "mpegurl" in c.get("mime", ""):
        s += 40
    if ".mpd" in u or "dash+xml" in c.get("mime", ""):
        s += 30
    if c.get("mime", "").startswith("video/") or re.search(r"\.(mp4|webm|m4v|mov)", u):
        s += 20
    return s + min((c.get("size") or 0) / 1e7, 20)


CAPTURE_COOKIES = engine.DATA_DIR / "tmp" / "captura-cookies.txt"


def _write_cookies(cookies: list[dict], path: Path | None = None):
    """Grava cookies no formato Netscape. Sem path: cookies.txt do Capta (logins salvos)."""
    if path is not None:
        lines = ["# Netscape HTTP Cookie File", "# Sessão da captura (Capta)", ""]
        for c in cookies:
            dom = c["domain"]
            exp = int(c["expires"]) if c.get("expires", -1) > 0 else 0
            lines.append("\t".join([("#HttpOnly_" if c.get("httpOnly") else "") + dom,
                                    "TRUE" if dom.startswith(".") else "FALSE", c.get("path", "/"),
                                    "TRUE" if c.get("secure") else "FALSE", str(exp), c["name"], c.get("value", "")]))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return
    lines = ["# Netscape HTTP Cookie File", "# Gerado pelo Capta a partir do navegador do Capta", ""]
    for c in cookies:
        dom = c["domain"]
        incl = "TRUE" if dom.startswith(".") else "FALSE"
        exp = int(c["expires"]) if c.get("expires", -1) > 0 else 0
        if c.get("httpOnly"):
            dom = "#HttpOnly_" + dom
        lines.append("\t".join([dom, incl, c.get("path", "/"), "TRUE" if c.get("secure") else "FALSE",
                                str(exp), c["name"], c.get("value", "")]))
    COOKIES.write_text("\n".join(lines) + "\n", encoding="utf-8")
    _state["last_export"] = time.time()
    _state["domains"] = _domains_from_file()
    _state["count"] = len(_state["domains"])


def installed_browsers() -> list[dict]:
    """Navegadores instalados. Só os baseados em Chromium servem para capturar (protocolo DevTools)."""
    import os
    pf, pf86, la = (os.environ.get("ProgramFiles", r"C:\Program Files"),
                    os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), os.environ.get("LOCALAPPDATA", ""))
    cands = [
        ("edge", "Microsoft Edge", "--inprivate", [rf"{pf86}\Microsoft\Edge\Application\msedge.exe",
                                                   rf"{pf}\Microsoft\Edge\Application\msedge.exe"]),
        ("chrome", "Google Chrome", "--incognito", [rf"{pf}\Google\Chrome\Application\chrome.exe",
                                                    rf"{pf86}\Google\Chrome\Application\chrome.exe",
                                                    rf"{la}\Google\Chrome\Application\chrome.exe"]),
        ("brave", "Brave", "--incognito", [rf"{pf}\BraveSoftware\Brave-Browser\Application\brave.exe",
                                           rf"{la}\BraveSoftware\Brave-Browser\Application\brave.exe"]),
        ("operagx", "Opera GX", "--private", [rf"{la}\Programs\Opera GX\opera.exe"]),
        ("opera", "Opera", "--private", [rf"{la}\Programs\Opera\opera.exe"]),
        ("vivaldi", "Vivaldi", "--incognito", [rf"{la}\Vivaldi\Application\vivaldi.exe",
                                               rf"{pf}\Vivaldi\Application\vivaldi.exe"]),
        ("chromium", "Chromium", "--incognito", [rf"{la}\Chromium\Application\chrome.exe"]),
    ]
    out = []
    for key, name, priv, paths in cands:
        p = next((x for x in paths if Path(x).exists()), None)
        if p:
            out.append({"key": key, "name": name, "path": p, "private_flag": priv, "supported": True})
    for p in (rf"{pf}\Mozilla Firefox\firefox.exe", rf"{pf86}\Mozilla Firefox\firefox.exe"):
        if Path(p).exists():
            out.append({"key": "firefox", "name": "Firefox (não serve para capturar)", "path": p,
                        "private_flag": "", "supported": False})
            break
    return out


class Capture:
    """'Abrir e capturar': janela NORMAL do navegador do Capta (você navega, passa pela verificação do site
    e dá play). O Capta só observa, pelo DevTools, quais links de mídia o navegador carrega."""

    def __init__(self, emit):
        self.emit = emit
        self.state = {"open": False, "url": "", "title": "", "candidates": [], "user_agent": "", "error": ""}
        self.proc: subprocess.Popen | None = None
        self._stop = False
        self._thread: threading.Thread | None = None

    def public(self) -> dict:
        s = dict(self.state)
        s["candidates"] = sorted(s["candidates"], key=_score, reverse=True)[:30]
        return s

    def _push(self):
        self.emit("capture", self.public())

    def start(self, url: str):
        if self.state["open"]:
            raise RuntimeError("Já existe uma janela de captura aberta. Feche-a antes.")
        if _state["login_open"]:
            raise RuntimeError("Feche a janela de login do navegador do Capta antes.")
        s = engine.load_settings()
        bs = [b for b in installed_browsers() if b["supported"]]
        b = next((x for x in bs if x["key"] == s.get("capture_browser", "edge")), None) or (bs[0] if bs else None)
        if not b:
            raise RuntimeError("Nenhum navegador compatível (Edge, Chrome, Brave, Opera, Vivaldi) encontrado")
        private = bool(s.get("capture_private"))
        # perfil do Capta por navegador (nunca o seu perfil normal): separa dados e é exigido pelo Chrome para depurar
        profile = PROFILE if b["key"] == "edge" else engine.DATA_DIR / "browser-profiles" / b["key"]
        profile.mkdir(parents=True, exist_ok=True)
        self.state = {"open": True, "url": url, "title": "", "candidates": [], "user_agent": "", "error": "",
                      "browser": b["name"], "private": private}
        self._stop = False
        self._ctx = None
        port = _free_port()
        args = [b["path"], f"--remote-debugging-port={port}", f"--user-data-dir={profile}", "--no-first-run",
                "--no-default-browser-check", "--new-window"]
        if private:
            args.append(b["private_flag"])
        kw = {}
        try:   # regra dos jogos: com jogo aberto, nunca no monitor principal
            from . import screens
            place = screens.window_placement(1280, 820)
            if "x" in place:
                args += [f"--window-position={place['x']},{place['y']}", f"--window-size={place['w']},{place['h']}"]
                kw["startupinfo"] = screens.no_activate_startupinfo()
            elif not place.get("open"):
                raise RuntimeError("Jogo aberto e nenhum monitor livre: feche o jogo ou ligue outro monitor.")
        except RuntimeError:
            self.state["open"] = False
            raise
        except Exception:
            pass
        args.append(url)
        self.proc = subprocess.Popen(args, **kw)
        self._thread = threading.Thread(target=lambda: asyncio.run(self._watch(port)), daemon=True)
        self._thread.start()
        self._push()

    def stop(self):
        self._stop = True

    async def _watch(self, port: int):
        import websockets
        try:
            ws_url = None
            for _ in range(80):
                try:
                    ws_url = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=1))[
                        "webSocketDebuggerUrl"]
                    break
                except Exception:
                    if self.proc.poll() is not None:
                        raise RuntimeError("O navegador do Capta fechou antes de abrir a página")
                    await asyncio.sleep(0.25)
            if not ws_url:
                raise RuntimeError("Não consegui me conectar ao navegador do Capta")
            async with websockets.connect(ws_url, max_size=200_000_000) as ws:
                n = 0
                waiting: dict[int, asyncio.Future] = {}
                req_headers: dict[str, dict] = {}

                async def call(method, session=None, **params):
                    nonlocal n
                    n += 1
                    fut = asyncio.get_running_loop().create_future()
                    waiting[n] = fut
                    msg = {"id": n, "method": method, "params": params}
                    if session:
                        msg["sessionId"] = session
                    await ws.send(json.dumps(msg))
                    return await asyncio.wait_for(fut, 15)

                attached: set[str] = set()
                page_sessions: list[str] = []

                async def attach(tid, ctx=None):
                    if tid in attached:
                        return
                    attached.add(tid)
                    if ctx and self.state.get("private"):
                        self._ctx = ctx       # contexto anônimo: é dele que saem os cookies da sessão
                    try:
                        r = await call("Target.attachToTarget", targetId=tid, flatten=True)
                        await call("Network.enable", session=r["sessionId"])
                        page_sessions.append(r["sessionId"])
                    except Exception:
                        pass

                async def reader():
                    async for raw in ws:
                        m = json.loads(raw)
                        if "id" in m and m["id"] in waiting:
                            f = waiting.pop(m["id"])
                            if not f.done():
                                f.set_result(m.get("result", {}))
                            continue
                        meth, p = m.get("method"), m.get("params", {})
                        if meth == "Target.targetCreated" and p["targetInfo"]["type"] == "page":
                            asyncio.create_task(attach(p["targetInfo"]["targetId"],
                                                       p["targetInfo"].get("browserContextId")))
                        elif meth == "Target.targetInfoChanged" and p["targetInfo"]["type"] == "page":
                            t = p["targetInfo"].get("title") or ""
                            looks_like_url = t.startswith("http") or (" " not in t and re.search(r"[.:/]", t))
                            if t and not looks_like_url and not CHALLENGE_TITLE.search(t):
                                self.state["title"] = t
                        elif meth == "Network.requestWillBeSent":
                            h = p.get("request", {}).get("headers", {})
                            req_headers[p["requestId"]] = h
                            if not self.state["user_agent"] and h.get("User-Agent"):
                                self.state["user_agent"] = h["User-Agent"]
                        elif meth == "Network.responseReceived":
                            r = p.get("response", {})
                            u, mime = r.get("url", ""), (r.get("mimeType") or "").lower()
                            is_media = MEDIA_RE.search(u.split("#")[0]) or mime.startswith(("video/", "audio/")) \
                                or "mpegurl" in mime or "dash+xml" in mime
                            if is_media and not SKIP_RE.search(u) and u.startswith("http") and \
                                    not any(c["url"] == u for c in self.state["candidates"]):
                                h = req_headers.get(p["requestId"], {})
                                size = int(r.get("headers", {}).get("content-length") or
                                           r.get("headers", {}).get("Content-Length") or 0)
                                self.state["candidates"].append({
                                    "url": u, "mime": mime, "size": size,
                                    "referer": h.get("Referer") or h.get("referer") or self.state["url"],
                                    "kind": "HLS" if ("m3u8" in u or "mpegurl" in mime) else
                                            "DASH" if (".mpd" in u or "dash+xml" in mime) else
                                            "Áudio" if mime.startswith("audio/") else "Vídeo"})
                                self._push()

                rtask = asyncio.create_task(reader())
                await call("Target.setDiscoverTargets", discover=True)
                for t in (await call("Target.getTargets")).get("targetInfos", []):
                    if t["type"] == "page":
                        await attach(t["targetId"], t.get("browserContextId"))

                async def save_cookies():
                    # pela sessão da página: funciona também na guia anônima
                    # (o Storage.getCookies do navegador não enxerga contextos anônimos)
                    for sid in reversed(page_sessions):
                        try:
                            ck = (await call("Network.getAllCookies", session=sid)).get("cookies", [])
                            _write_cookies(ck, CAPTURE_COOKIES)
                            self.state["cookies_file"] = str(CAPTURE_COOKIES)
                            return
                        except Exception:
                            continue

                async def refresh_title():
                    for t in (await call("Target.getTargets")).get("targetInfos", []):
                        if t["type"] != "page":
                            continue
                        if t.get("targetId") not in attached:          # aba nova (ex.: player abriu outra)
                            asyncio.create_task(attach(t["targetId"], t.get("browserContextId")))
                        tt = t.get("title") or ""
                        if tt and " " in tt and not tt.startswith("http") and not CHALLENGE_TITLE.search(tt):
                            self.state["title"] = tt
                            return

                last_export = last_title = 0.0
                while not self._stop and self.proc.poll() is None and not rtask.done():
                    await asyncio.sleep(0.5)
                    if time.time() - last_title > 2:
                        last_title = time.time()
                        try:
                            old = self.state["title"]
                            await refresh_title()
                            if self.state["title"] != old:
                                self._push()
                        except Exception:
                            pass
                    # mantém os cookies da sessão (inclusive o da verificação do site) atualizados para o download
                    if self.state["candidates"] and time.time() - last_export > 5:
                        last_export = time.time()
                        try:
                            await save_cookies()
                        except Exception:
                            pass
                if self._stop and self.proc.poll() is None:
                    try:
                        await save_cookies()
                        await call("Browser.close")
                    except Exception:
                        pass
                rtask.cancel()
        except Exception as e:
            self.state["error"] = str(e)
        finally:
            if self.proc and self.proc.poll() is None and self._stop:
                self.proc.terminate()
            self.state["open"] = False
            self._push()


CHALLENGE_TITLE = re.compile(r"(um momento|just a moment|attention required|checking your browser|"
                             r"verify you are human)", re.I)
