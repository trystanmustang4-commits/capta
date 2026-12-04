"""Inscrições: acompanha canais/playlists e baixa sozinho os vídeos novos."""
from __future__ import annotations

import json
import re
import threading
import time
import uuid
from pathlib import Path

from . import engine

SUBS_FILE = engine.DATA_DIR / "subscriptions.json"
_lock = threading.RLock()
SEEN_MAX = 3000


def _load() -> list[dict]:
    return engine._load_json(SUBS_FILE, [])


def _save(subs: list[dict]):
    engine._save_json(SUBS_FILE, subs)


def normalize_url(url: str) -> str:
    """Canal do YouTube sem aba → aba de vídeos (senão vêm 'Vídeos', 'Shorts' e 'Ao vivo' como itens)."""
    u = url.strip()
    m = re.match(r"(https?://(?:www\.|m\.)?youtube\.com/(?:@[^/?#]+|channel/[^/?#]+|c/[^/?#]+|user/[^/?#]+))/?(?:[?#].*)?$", u)
    if m:
        return m.group(1) + "/videos"
    return u


def _safe_name(s: str) -> str:
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", s).strip(" .")
    return s[:80] or "Inscrição"


def latest(url: str, n: int) -> dict:
    """Lista os n itens mais recentes (sem baixar)."""
    s = engine.load_settings()
    cmd = engine.ytdlp_base_cmd() + engine.auth_args(s) + [
        "-J", "--flat-playlist", "--no-warnings", "--playlist-end", str(n), url]
    r = engine.run_hidden(cmd, timeout=240)
    if r.returncode != 0 or not r.stdout.strip():
        raise RuntimeError(engine._clean_err(r.stderr) or "Não consegui ler o canal/playlist.")
    info = json.loads(r.stdout)
    summary = engine._summarize(info, url)
    if summary["type"] != "playlist":
        raise RuntimeError("Esse link é de um vídeo só. Use o link do canal ou da playlist.")
    for e, raw in zip(summary["entries"], [x for x in info.get("entries") or [] if x]):
        e["key"] = raw.get("id") or e["url"]
    return summary


class Subscriptions:
    def __init__(self, manager: engine.Manager):
        self.m = manager
        self.checking: set[str] = set()
        threading.Thread(target=self._loop, daemon=True).start()

    # ---- consulta
    def list(self) -> list[dict]:
        with _lock:
            subs = _load()
        for s in subs:
            s["checking"] = s["id"] in self.checking
            s.pop("seen", None)
        return subs

    def _emit(self):
        self.m.emit("subs", self.list())

    # ---- edição
    def add(self, url: str, opts: dict, backfill: int = 0) -> dict:
        url = normalize_url(url)
        with _lock:
            if any(x["url"] == url for x in _load()):
                raise RuntimeError("Você já está inscrito nesse canal/playlist.")
        info = latest(url, max(15, backfill))
        entries = info["entries"]
        sub = {
            "id": uuid.uuid4().hex[:10], "url": url,
            "title": re.sub(r"\s*-\s*(Videos|Vídeos|Shorts|Live|Ao vivo|Uploads from .*)$", "", info.get("title") or url),
            "uploader": info.get("uploader") or "", "thumbnail": info.get("thumbnail") or "",
            "mode": opts.get("mode", "video"), "video_quality": opts.get("video_quality", "best"),
            "audio_format": opts.get("audio_format", "mp3"), "ai_subtitles": opts.get("ai_subtitles", "off"),
            "interval_min": int(opts.get("interval_min") or 60), "check_last": 15,
            "subfolder": bool(opts.get("subfolder", True)), "enabled": True,
            "added": time.time(), "last_check": time.time(), "last_new": None, "downloaded": 0,
            "last_error": "",
            # tudo que já existe conta como visto, menos os `backfill` mais recentes (que serão baixados)
            "seen": [e["key"] for e in entries[backfill:]],
        }
        with _lock:
            subs = _load()
            subs.append(sub)
            _save(subs)
        if backfill:
            self._enqueue(sub, list(reversed(entries[:backfill])))
            with _lock:
                subs = _load()
                for s in subs:
                    if s["id"] == sub["id"]:
                        s["seen"] = [e["key"] for e in entries]
                        s["downloaded"] = backfill
                        s["last_new"] = time.time()
                _save(subs)
        self._emit()
        return {k: v for k, v in sub.items() if k != "seen"}

    def update(self, sid: str, fields: dict):
        allowed = {"mode", "video_quality", "audio_format", "ai_subtitles", "interval_min", "enabled", "subfolder"}
        with _lock:
            subs = _load()
            for s in subs:
                if s["id"] == sid:
                    s.update({k: v for k, v in fields.items() if k in allowed})
            _save(subs)
        self._emit()

    def remove(self, sid: str):
        with _lock:
            _save([s for s in _load() if s["id"] != sid])
        self._emit()

    # ---- verificação
    def check(self, sid: str | None = None, force: bool = True):
        with _lock:
            subs = _load()
        for s in subs:
            if sid and s["id"] != sid:
                continue
            if not sid and not force:
                due = time.time() - (s.get("last_check") or 0) >= s.get("interval_min", 60) * 60
                if not s.get("enabled", True) or not due:
                    continue
            if s["id"] in self.checking:
                continue
            threading.Thread(target=self._check_one, args=(s["id"],), daemon=True).start()

    def _check_one(self, sid: str):
        self.checking.add(sid)
        self._emit()
        new, err = [], ""
        try:
            with _lock:
                sub = next((x for x in _load() if x["id"] == sid), None)
            if not sub:
                return
            info = latest(sub["url"], sub.get("check_last", 15))
            seen = set(sub.get("seen") or [])
            new = [e for e in info["entries"] if e["key"] not in seen]
            if new:
                self._enqueue(sub, list(reversed(new)))   # do mais antigo para o mais novo
        except Exception as e:
            err = str(e)[:300]
        finally:
            with _lock:
                subs = _load()
                for x in subs:
                    if x["id"] == sid:
                        x["last_check"] = time.time()
                        x["last_error"] = err
                        if new:
                            x["seen"] = (x.get("seen") or []) + [e["key"] for e in new]
                            x["seen"] = x["seen"][-SEEN_MAX:]
                            x["downloaded"] = x.get("downloaded", 0) + len(new)
                            x["last_new"] = time.time()
                _save(subs)
            self.checking.discard(sid)
            self._emit()
            if new:
                self.m.emit("notify", {"title": f"{len(new)} vídeo(s) novo(s)",
                                       "body": f"{sub['title']}: {new[0]['title']}", "id": sid})

    def _enqueue(self, sub: dict, entries: list[dict]):
        base = engine.load_settings()
        opts = dict(base)
        opts.update({k: sub[k] for k in ("mode", "video_quality", "audio_format", "ai_subtitles") if k in sub})
        if sub.get("subfolder", True):
            opts["output_dir"] = str(Path(base["output_dir"]) / _safe_name(sub["title"]))
        for e in entries:
            self.m.add(e["url"], opts, e.get("title", ""), e.get("thumbnail", ""))

    def _loop(self):
        time.sleep(20)   # deixa o app abrir antes da primeira verificação
        while True:
            try:
                self.check(force=False)
            except Exception:
                pass
            time.sleep(60)
