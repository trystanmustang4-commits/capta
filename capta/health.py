"""Verifica as dependências do Capta e instala o que faltar."""
from __future__ import annotations

import importlib.util
import shutil

from . import engine

# chave -> (nome, para que serve, como instalar)
CHECKS = {
    "ffmpeg": ("ffmpeg", "Juntar áudio e vídeo, converter MP3, capas, legendas e prévias", "winget"),
    "js": ("Node.js ou Deno", "Necessário para o YouTube (resolve o desafio JavaScript)", "winget-node"),
    "curl_cffi": ("curl_cffi", "Imita um navegador real; sem ele vários sites dão erro 403/410", "pip"),
    "faster_whisper": ("Legendas por IA (opcional)", "Gera legenda pt-BR com IA. Ocupa ~300 MB, baixa o modelo (até 1,5 GB) no 1º uso; 8 GB de RAM recomendados", "pip"),
    "pystray": ("pystray", "Ícone na bandeja do Windows", "pip"),
}
PIP_NAMES = {"curl_cffi": "curl_cffi", "faster_whisper": "faster-whisper sentencepiece", "pystray": "pystray pillow"}


def _has_module(name: str) -> bool:
    return importlib.util.find_spec(name) is not None


def status() -> list[dict]:
    out = []
    for key, (name, why, how) in CHECKS.items():
        if key == "ffmpeg":
            ok = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
        elif key == "js":
            ok = bool(shutil.which("node") or shutil.which("deno"))
        else:
            ok = _has_module(key)
        out.append({"key": key, "name": name, "why": why, "ok": ok, "installable": True})
    return out


def install(key: str) -> str:
    if key in PIP_NAMES:
        r = engine.run_hidden([engine.python_exe(), "-m", "pip", "install", "-U", "--disable-pip-version-check",
                               *PIP_NAMES[key].split()], timeout=600)
        if r.returncode != 0:
            tail = (r.stderr or r.stdout)[-600:]
            if "No matching distribution" in tail:
                raise RuntimeError(f"{key} não tem versão para este Python. Reinstale o Capta com Python 3.11–3.13.")
            raise RuntimeError(tail)
        return f"{CHECKS[key][0]} instalado. Reinicie o Capta."
    pkg = {"ffmpeg": "Gyan.FFmpeg", "js": "OpenJS.NodeJS.LTS"}.get(key)
    if not pkg:
        raise RuntimeError("Dependência desconhecida")
    r = engine.run_hidden(["winget", "install", "-e", "--id", pkg, "--accept-source-agreements",
                           "--accept-package-agreements", "--silent"], timeout=900)
    if r.returncode != 0 and "already installed" not in (r.stdout or ""):
        raise RuntimeError((r.stdout or r.stderr)[-600:])
    return f"{CHECKS[key][0]} instalado. Feche e abra o Capta para ele ser encontrado."
