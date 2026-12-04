"""Biblioteca do Capta: varre as pastas, gera miniaturas, prévias animadas e legendas WebVTT."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

from . import engine

VIDEO_EXT = {".mp4", ".mkv", ".webm", ".mov", ".m4v", ".avi", ".flv", ".ts"}
AUDIO_EXT = {".mp3", ".m4a", ".opus", ".flac", ".wav", ".aac", ".ogg"}
SUB_EXT = {".srt", ".vtt", ".ass"}
# formatos que o player embutido (Chromium/Edge) toca direto
BROWSER_OK = {".mp4", ".webm", ".m4v", ".mov", ".mp3", ".m4a", ".opus", ".ogg", ".wav", ".flac", ".aac"}

CACHE = engine.DATA_DIR / "cache"
THUMBS = CACHE / "thumbs"
PREVIEWS = CACHE / "previews"
VTT = CACHE / "vtt"
META_FILE = CACHE / "library.json"
for d in (THUMBS, PREVIEWS, VTT):
    d.mkdir(parents=True, exist_ok=True)

_lock = threading.RLock()
_gen_locks: dict[str, threading.Lock] = {}
_index: dict[str, dict] = {}          # id -> item
_meta: dict[str, dict] = engine._load_json(META_FILE, {})   # path -> {sig, duration, ...}


def media_id(path: str) -> str:
    return hashlib.sha1(str(Path(path).resolve()).lower().encode("utf-8")).hexdigest()[:16]


def _run(cmd: list[str], timeout: float = 120) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, timeout=timeout, creationflags=engine.CREATE_NO_WINDOW)


def _ffprobe(path: str) -> dict:
    ff = shutil.which("ffprobe")
    if not ff:
        return {}
    r = _run([ff, "-v", "error", "-show_entries",
              "format=duration:stream=index,codec_type,codec_name,width,height:stream_tags=language,title"
              ":stream_disposition=attached_pic", "-of", "json", path], timeout=30)
    try:
        return json.loads(r.stdout.decode("utf-8", "replace"))
    except Exception:
        return {}


def _clean_title(stem: str) -> str:
    t = re.sub(r"\s*\[[\w-]{6,}\]$", "", stem)          # remove " [id]" do yt-dlp
    t = re.sub(r"^\d{3} - ", "", t)                      # numeração de playlist
    return t.replace("｜", "|").replace("：", ":").replace("？", "?").replace("＂", '"').strip() or stem


def library_dirs() -> list[Path]:
    s = engine.load_settings()
    dirs = [s.get("output_dir") or engine.DEFAULT_SETTINGS["output_dir"]]
    dirs += [d.strip() for d in (s.get("library_dirs") or "").split(";") if d.strip()]
    out, seen = [], set()
    for d in dirs:
        p = Path(d)
        if p.is_dir() and str(p).lower() not in seen:
            seen.add(str(p).lower())
            out.append(p)
    return out


def _history_by_file() -> dict[str, dict]:
    m = {}
    for h in engine._load_json(engine.HISTORY_FILE, []):
        for f in h.get("files") or []:
            m[str(Path(f)).lower()] = h
    return m


def scan() -> list[dict]:
    hist = _history_by_file()
    items: dict[str, dict] = {}
    changed = False
    for root in library_dirs():
        for p in root.rglob("*"):
            ext = p.suffix.lower()
            if ext not in VIDEO_EXT and ext not in AUDIO_EXT:
                continue
            if ".capta-tmp" in p.name or re.search(r"\.f\d+\.\w+$|\.temp\.\w+$", p.name):
                continue
            try:
                st = p.stat()
            except OSError:
                continue
            key = str(p)
            sig = f"{st.st_size}:{int(st.st_mtime)}"
            meta = _meta.get(key)
            if not meta or meta.get("sig") != sig:
                info = _ffprobe(key)
                streams = info.get("streams", [])
                v = next((s for s in streams if s.get("codec_type") == "video"
                          and not (s.get("disposition") or {}).get("attached_pic")), None)
                meta = {
                    "sig": sig,
                    "duration": float((info.get("format") or {}).get("duration") or 0),
                    "width": (v or {}).get("width"), "height": (v or {}).get("height"),
                    "vcodec": (v or {}).get("codec_name"),
                    "has_cover": any((s.get("disposition") or {}).get("attached_pic") for s in streams),
                    "subs": [{"index": s["index"], "lang": (s.get("tags") or {}).get("language", ""),
                              "title": (s.get("tags") or {}).get("title", ""), "codec": s.get("codec_name")}
                             for s in streams if s.get("codec_type") == "subtitle"],
                }
                _meta[key] = meta
                changed = True
            mid = media_id(key)
            h = hist.get(key.lower(), {})
            kind = "video" if ext in VIDEO_EXT and meta.get("width") else "audio"
            items[mid] = {
                "id": mid, "path": key, "name": p.name, "folder": str(p.parent),
                "title": _clean_title(p.stem) if not h.get("title") or h.get("title", "").startswith("http") else h["title"],
                "kind": kind, "ext": ext[1:], "size": st.st_size, "mtime": st.st_mtime,
                "duration": meta.get("duration"), "width": meta.get("width"), "height": meta.get("height"),
                "vcodec": meta.get("vcodec"), "url": h.get("url", ""),
                "remote_thumb": h.get("thumbnail", ""),
                "playable": ext in BROWSER_OK and meta.get("vcodec") not in ("hevc", "mpeg4", "msmpeg4v3", "wmv3"),
                "has_thumb": (THUMBS / f"{mid}.jpg").exists(),
                "has_preview": (PREVIEWS / f"{mid}.mp4").exists(),
                "subs": len(meta.get("subs") or []) + len(_sidecars(p)),
            }
    with _lock:
        _index.clear()
        _index.update(items)
    if changed:
        engine._save_json(META_FILE, _meta)
    _kick_background()
    return sorted(items.values(), key=lambda i: i["mtime"], reverse=True)


def get(mid: str) -> dict | None:
    with _lock:
        it = _index.get(mid)
    if not it:
        scan()
        with _lock:
            it = _index.get(mid)
    return it


def _gen_lock(key: str) -> threading.Lock:
    with _lock:
        return _gen_locks.setdefault(key, threading.Lock())


# ------------------------------------------------------------------ miniaturas e prévias

def thumb(mid: str) -> Path | None:
    out = THUMBS / f"{mid}.jpg"
    if out.exists():
        return out
    it = get(mid)
    ff = shutil.which("ffmpeg")
    if not it or not ff:
        return None
    with _gen_lock("t" + mid):
        if out.exists():
            return out
        tmp = out.with_suffix(".tmp.jpg")
        if it["kind"] == "video":
            t = max(0.0, (it["duration"] or 0) * 0.15)
            cmd = [ff, "-y", "-v", "error", "-ss", f"{t:.2f}", "-i", it["path"], "-frames:v", "1",
                   "-vf", "scale=480:-2", "-q:v", "4", str(tmp)]
        else:  # capa embutida do áudio
            cmd = [ff, "-y", "-v", "error", "-i", it["path"], "-an", "-map", "0:v:0?", "-frames:v", "1",
                   "-vf", "scale=480:-2", "-q:v", "4", str(tmp)]
        _run(cmd, timeout=60)
        if tmp.exists() and tmp.stat().st_size > 0:
            tmp.replace(out)
            return out
        tmp.unlink(missing_ok=True)
    return None


def preview(mid: str) -> Path | None:
    """Montagem muda de ~7 s com trechos espalhados pelo vídeo (para o hover)."""
    out = PREVIEWS / f"{mid}.mp4"
    if out.exists():
        return out
    it = get(mid)
    ff = shutil.which("ffmpeg")
    if not it or not ff or it["kind"] != "video":
        return None
    with _gen_lock("p" + mid):
        if out.exists():
            return out
        tmp = out.with_name(out.stem + ".tmp.mp4")
        dur = it["duration"] or 0
        enc = ["-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "30", "-pix_fmt", "yuv420p",
               "-movflags", "+faststart", str(tmp)]
        scale = "scale=360:-2,setsar=1,fps=24"
        if dur < 20:
            cmd = [ff, "-y", "-v", "error", "-i", it["path"], "-t", "8", "-vf", scale] + enc
        else:
            n, clip = 6, 1.2
            cmd = [ff, "-y", "-v", "error"]
            for i in range(n):
                cmd += ["-ss", f"{dur * (i + 1) / (n + 1):.2f}", "-t", f"{clip}", "-i", it["path"]]
            chains = "".join(f"[{i}:v:0]{scale}[v{i}];" for i in range(n))
            cmd += ["-filter_complex", chains + "".join(f"[v{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0[o]",
                    "-map", "[o]"] + enc
        _run(cmd, timeout=180)
        if tmp.exists() and tmp.stat().st_size > 0:
            tmp.replace(out)
            return out
        tmp.unlink(missing_ok=True)
    return None


SPRITES = CACHE / "sprites"
SPRITES.mkdir(parents=True, exist_ok=True)
SPRITE_W, SPRITE_H, SPRITE_COLS = 160, 90, 10


def sprite_info(mid: str) -> dict | None:
    """Prancha de miniaturas para a barra de progresso (até 100 quadros, 160×90, 10 por linha)."""
    it = get(mid)
    if not it or it["kind"] != "video" or not it.get("duration"):
        return None
    dur = it["duration"]
    n = int(max(10, min(100, dur // 2)))
    return {"n": n, "cols": SPRITE_COLS, "rows": -(-n // SPRITE_COLS), "interval": dur / n,
            "w": SPRITE_W, "h": SPRITE_H}


def sprite(mid: str) -> Path | None:
    out = SPRITES / f"{mid}.jpg"
    if out.exists():
        return out
    info = sprite_info(mid)
    it = get(mid)
    ff = shutil.which("ffmpeg")
    if not info or not ff:
        return None
    with _gen_lock("s" + mid):
        if out.exists():
            return out
        tmp = out.with_suffix(".tmp.jpg")
        vf = (f"fps={info['n']}/{it['duration']:.3f},"
              f"scale={SPRITE_W}:{SPRITE_H}:force_original_aspect_ratio=decrease,"
              f"pad={SPRITE_W}:{SPRITE_H}:(ow-iw)/2:(oh-ih)/2,tile={info['cols']}x{info['rows']}")
        # só keyframes: muito mais rápido, e a precisão basta para uma prévia
        _run([ff, "-y", "-v", "error", "-skip_frame", "nokey", "-i", it["path"], "-an", "-sn",
              "-vf", vf, "-frames:v", "1", "-q:v", "5", str(tmp)], timeout=300)
        if not tmp.exists() or tmp.stat().st_size == 0:
            # alguns codecs não pulam quadros: tenta decodificando tudo
            _run([ff, "-y", "-v", "error", "-i", it["path"], "-an", "-sn", "-vf", vf, "-frames:v", "1",
                  "-q:v", "5", str(tmp)], timeout=600)
        if tmp.exists() and tmp.stat().st_size > 0:
            tmp.replace(out)
            return out
        tmp.unlink(missing_ok=True)
    return None


_bg_running = False


def _kick_background():
    """Gera miniaturas e prévias faltantes em segundo plano, uma por vez."""
    global _bg_running
    with _lock:
        if _bg_running:
            return
        _bg_running = True

    def work():
        global _bg_running
        try:
            with _lock:
                items = sorted(_index.values(), key=lambda i: i["mtime"], reverse=True)
            for it in items:
                thumb(it["id"])
            for it in items:
                if it["kind"] == "video":
                    preview(it["id"])
                    time.sleep(0.2)
            for it in items:
                if it["kind"] == "video":
                    sprite(it["id"])
                    time.sleep(0.2)
        finally:
            with _lock:
                _bg_running = False
    threading.Thread(target=work, daemon=True).start()


def seek_point(mid: str, t: float) -> float:
    """Onde a conversão ao vivo vai realmente começar ao pedir o segundo t.
    Recodificando: é exato. Só trocando o contêiner (H.264): começa no keyframe anterior."""
    it = get(mid)
    fp = shutil.which("ffprobe")
    if not it or not fp or t <= 0 or (it.get("vcodec") or "") != "h264":
        return max(0.0, t)
    r = _run([fp, "-v", "error", "-select_streams", "v:0", "-skip_frame", "nokey",
              "-read_intervals", f"{max(0.0, t - 20):.3f}%{t + 0.05:.3f}",
              "-show_entries", "frame=best_effort_timestamp_time", "-of", "csv=p=0", it["path"]], timeout=20)
    best = 0.0
    for line in r.stdout.decode("utf-8", "replace").split():
        try:
            v = float(line.strip(","))
        except ValueError:
            continue
        if v <= t + 0.01:
            best = max(best, v)
    return best


# ------------------------------------------------------------------ legendas

def _sidecars(p: Path) -> list[Path]:
    pat = re.sub(r"([\[\]*?])", r"[\1]", p.stem) + ".*"
    return sorted(s for s in p.parent.glob(pat) if s.suffix.lower() in SUB_EXT and s != p)


LANG_NAMES = {"por": "Português", "pt": "Português", "pt-br": "Português (BR)", "eng": "Inglês", "en": "Inglês",
              "spa": "Espanhol", "es": "Espanhol", "fre": "Francês", "fra": "Francês", "ger": "Alemão",
              "deu": "Alemão", "jpn": "Japonês", "ita": "Italiano", "kor": "Coreano"}


def subtitle_tracks(mid: str) -> list[dict]:
    it = get(mid)
    if not it:
        return []
    p = Path(it["path"])
    tracks = []
    for i, s in enumerate(_meta.get(it["path"], {}).get("subs") or []):
        lang = (s.get("lang") or "").lower()
        label = s.get("title") or LANG_NAMES.get(lang, lang or f"Faixa {i + 1}")
        iso2 = {"por": "pt", "pob": "pt", "eng": "en", "spa": "es", "fre": "fr", "fra": "fr", "ger": "de",
                "deu": "de", "jpn": "ja", "ita": "it", "kor": "ko"}.get(lang, lang[:2])
        if not s.get("title") and iso2 == "pt":
            label = "Português (BR)"
        tracks.append({"key": f"e{i}", "label": label, "lang": iso2 or "pt",
                       "default": "IA" in (s.get("title") or "")})
    for j, sc in enumerate(_sidecars(p)):
        tag = sc.name[len(p.stem):].strip(".").rsplit(".", 1)[0].lower()   # ex.: "pt-br"
        label = LANG_NAMES.get(tag, tag or "Legenda") + " (arquivo)"
        tracks.append({"key": f"s{j}", "label": label, "lang": tag[:2] or "pt", "default": False})
    if tracks and not any(t["default"] for t in tracks):
        pt = next((t for t in tracks if t["lang"].startswith("pt") or t["lang"] == "po"), None)
        if pt:
            pt["default"] = True
    return tracks


def vtt(mid: str, key: str) -> Path | None:
    it = get(mid)
    ff = shutil.which("ffmpeg")
    if not it or not ff or not re.fullmatch(r"[es]\d+", key):
        return None
    sig = _meta.get(it["path"], {}).get("sig", "")
    out = VTT / f"{mid}-{key}-{hashlib.md5(sig.encode()).hexdigest()[:6]}.vtt"
    if out.exists():
        return out
    p = Path(it["path"])
    n = int(key[1:])
    if key[0] == "e":
        cmd = [ff, "-y", "-v", "error", "-i", it["path"], "-map", f"0:s:{n}", "-f", "webvtt", str(out)]
    else:
        sc = _sidecars(p)
        if n >= len(sc):
            return None
        cmd = [ff, "-y", "-v", "error", "-i", str(sc[n]), "-f", "webvtt", str(out)]
    _run(cmd, timeout=60)
    return out if out.exists() else None


# ------------------------------------------------------------------ busca nas falas

_cue_cache: dict[str, list[tuple[float, float, str, str]]] = {}   # vtt -> [(ini, fim, texto, texto_normalizado)]


def _norm(s: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFKD", s.lower())
    return re.sub(r"\s+", " ", "".join(c for c in s if not unicodedata.combining(c)))


def _ts(v: str) -> float:
    parts = v.replace(",", ".").split(":")
    return sum(float(p) * 60 ** i for i, p in enumerate(reversed(parts)))


def _parse_vtt(path: Path) -> list[tuple[float, float, str, str]]:
    key = str(path)
    if key in _cue_cache:
        return _cue_cache[key]
    cues = []
    text = path.read_text(encoding="utf-8", errors="replace")
    for block in re.split(r"\n\s*\n", text):
        m = re.search(r"([\d:.,]+)\s*-->\s*([\d:.,]+)", block)
        if not m:
            continue
        body = block[m.end():].split("\n", 1)[-1] if "\n" in block[m.end():] else ""
        body = re.sub(r"<[^>]+>", "", body).strip().replace("\n", " ")
        if body:
            cues.append((_ts(m.group(1)), _ts(m.group(2)), body, _norm(body)))
    _cue_cache[key] = cues
    return cues


def search_subs(query: str, limit: int = 300) -> list[dict]:
    """Procura uma frase em todas as legendas da biblioteca. Ignora acentos e maiúsculas."""
    q = _norm(query.strip())
    if len(q) < 2:
        return []
    terms = q.split()
    with _lock:
        items = [i for i in _index.values() if i["subs"] and i["kind"] == "video"]
    hits: list[dict] = []
    for it in sorted(items, key=lambda i: i["mtime"], reverse=True):
        tracks = subtitle_tracks(it["id"])
        # português primeiro; as outras línguas só se não houver PT
        pt = [t for t in tracks if t["lang"].startswith("pt")]
        seen: set[int] = set()
        for tr in (pt or tracks):
            f = vtt(it["id"], tr["key"])
            if not f:
                continue
            for a, b, body, norm in _parse_vtt(f):
                if all(t in norm for t in terms) and int(a) not in seen:
                    seen.add(int(a))
                    hits.append({"id": it["id"], "title": it["title"], "t": a, "end": b, "text": body,
                                 "track": tr["label"]})
                    if len(hits) >= limit:
                        return hits
    return hits


def delete(mid: str) -> bool:
    it = get(mid)
    if not it:
        return False
    p = Path(it["path"])
    for f in [p] + _sidecars(p):
        f.unlink(missing_ok=True)
    for f in (THUMBS / f"{mid}.jpg", PREVIEWS / f"{mid}.mp4", SPRITES / f"{mid}.jpg"):
        f.unlink(missing_ok=True)
    with _lock:
        _index.pop(mid, None)
        _meta.pop(it["path"], None)
    engine._save_json(META_FILE, _meta)
    return True
