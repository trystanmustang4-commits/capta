"""Procura novas versões do Capta nas Releases do GitHub e instala a atualização."""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

from . import UPDATE_REPO, __version__, engine

UA = f"Capta/{__version__} (update-check)"
_CACHE: dict = {"at": 0.0, "data": None}
_DL = {"state": "idle", "done": 0, "total": 0, "error": ""}


def _ver(v: str) -> tuple:
    nums = re.findall(r"\d+", v or "")[:3]
    return tuple(int(n) for n in nums) + (0,) * (3 - len(nums))


def is_packaged() -> bool:
    """True quando roda da instalação feita pelo CaptaSetup (Python embutido)."""
    try:
        return Path(sys.executable).resolve().parent == (engine.APP_DIR / "python").resolve()
    except OSError:
        return False


def _get_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode("utf-8"))


def check(force: bool = False) -> dict:
    """Resultado: current, latest, newer, notes, page, asset (instalador .exe) e can_install."""
    out = {"current": __version__, "latest": None, "newer": False, "enabled": bool(UPDATE_REPO),
           "packaged": is_packaged(), "can_install": False}
    if not UPDATE_REPO:
        return out
    if not force and _CACHE["data"] and time.time() - _CACHE["at"] < 3600:
        return {**out, **_CACHE["data"]}
    try:
        rel = _get_json(f"https://api.github.com/repos/{UPDATE_REPO}/releases/latest")
    except Exception as e:  # sem internet, limite da API etc.
        return {**out, "error": str(e)}
    tag = rel.get("tag_name") or ""
    asset = next((a for a in rel.get("assets", [])
                  if a.get("name", "").lower().startswith("captasetup") and a["name"].lower().endswith(".exe")), None)
    data = {
        "latest": tag.lstrip("vV"),
        "newer": _ver(tag) > _ver(__version__),
        "notes": (rel.get("body") or "")[:4000],
        "page": rel.get("html_url") or f"https://github.com/{UPDATE_REPO}/releases",
        "asset": {"name": asset["name"], "url": asset["browser_download_url"], "size": asset.get("size", 0),
                  "digest": asset.get("digest") or ""} if asset else None,
    }
    data["can_install"] = bool(data["newer"] and asset and out["packaged"] and os.name == "nt")
    _CACHE.update(at=time.time(), data=data)
    return {**out, **data}


def progress() -> dict:
    return dict(_DL)


def start_install(on_ready) -> None:
    """Baixa o instalador novo em segundo plano; quando termina, chama on_ready(caminho)."""
    info = check(force=True)
    if not info.get("can_install"):
        raise RuntimeError("Atualização automática indisponível. Baixe pela página de versões.")
    if _DL["state"] == "downloading":
        return
    _DL.update(state="downloading", done=0, total=info["asset"]["size"], error="")
    threading.Thread(target=_download, args=(info["asset"], on_ready), daemon=True).start()


def _download(asset: dict, on_ready) -> None:
    dest = engine.TMP_DIR / asset["name"]
    try:
        req = urllib.request.Request(asset["url"], headers={"User-Agent": UA})
        h = hashlib.sha256()
        with urllib.request.urlopen(req, timeout=30) as r, open(dest, "wb") as f:
            _DL["total"] = int(r.headers.get("Content-Length") or _DL["total"] or 0)
            while chunk := r.read(1 << 20):
                f.write(chunk)
                h.update(chunk)
                _DL["done"] += len(chunk)
        want = asset.get("digest", "")
        if want.startswith("sha256:") and want[7:].lower() != h.hexdigest():
            dest.unlink(missing_ok=True)
            raise RuntimeError("O arquivo baixado não confere com a versão publicada (SHA-256). Tente de novo.")
        _DL["state"] = "ready"
        on_ready(dest)
    except Exception as e:
        _DL.update(state="error", error=str(e))


def run_installer(path: Path) -> None:
    """Abre o instalador (ele fecha o Capta, atualiza e abre de novo)."""
    subprocess.Popen([str(path), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/UPDATE=1"],
                     close_fds=True, creationflags=0x00000008 | 0x00000200)  # DETACHED | NEW_PROCESS_GROUP
