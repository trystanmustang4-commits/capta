"""Legendas por IA em pt-BR: transcrição local (faster-whisper) + tradução.

Uso (subprocesso, o Capta lê o progresso do stdout):
    python -m capta.aisubs ARQUIVO --model small --translator google --embed --keep-srt

Linhas de protocolo:
    [[A]]{"stage": "...", "percent": 12.3}
    [[R]]{"srt": "...", "language": "en", "embedded": true}
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

os.environ.setdefault("HF_HUB_VERBOSITY", "error")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")

DATA_DIR = Path(os.environ.get("APPDATA", Path.home())) / "Capta"
MODELS_DIR = DATA_DIR / "models"
ARGOS_URL = "https://argos-net.com/v1/translate-en_pt-1_9.argosmodel"
CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

# modelos sem a tarefa "translate" (só transcrevem)
NO_TRANSLATE = {"large-v3-turbo", "turbo", "distil-large-v3"}


def emit(stage: str, percent: float | None = None):
    print("[[A]]" + json.dumps({"stage": stage, "percent": percent}, ensure_ascii=False), flush=True)


def result(**kw):
    print("[[R]]" + json.dumps(kw, ensure_ascii=False), flush=True)


# ------------------------------------------------------------------ whisper

def load_whisper(name: str):
    from faster_whisper import WhisperModel
    emit(f"Carregando modelo de IA ({name})… na 1ª vez ele é baixado", None)
    threads = max(1, (os.cpu_count() or 4) - 1)
    return WhisperModel(name, device="cpu", compute_type="int8", cpu_threads=threads,
                        download_root=str(MODELS_DIR / "whisper"))


def load_audio(path: str):
    """Decodifica para PCM 16 kHz mono float32 com ffmpeg (evita o PyAV)."""
    import numpy as np
    ff = shutil.which("ffmpeg")
    if not ff:
        raise RuntimeError("ffmpeg não encontrado")
    emit("Extraindo áudio…", None)
    r = subprocess.run([ff, "-nostdin", "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", "16000",
                        "-f", "f32le", "-"], capture_output=True, creationflags=CREATE_NO_WINDOW)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode("utf-8", "replace")[-400:])
    return np.frombuffer(r.stdout, dtype=np.float32).copy()


# Frases que o Whisper "inventa" em silêncio, música ou gemidos (vêm dos dados de treino)
HALLUCINATIONS = re.compile(
    r"(obrigad[oa]s? (por|pela) (assistir|atenção)|legendas? (pela|por|da) comunidade|amara\.org|"
    r"inscreva-se|deixe (seu|o) like|ative o sininho|até a próxima|até o próximo vídeo|"
    r"thanks? (you )?for watching|please subscribe|like and subscribe|subtitles? by|transcri(bed|ption) by|"
    r"translated by|www\.|\.com\b|©|copyright|música de fundo|^\W*(música|music|aplausos|applause|risos)\W*$|"
    r"^[\s.…♪♫*-]*$)", re.IGNORECASE)


def _keep(seg, prev: list[str]) -> bool:
    t = seg.text.strip()
    if len(t) < 2 or HALLUCINATIONS.search(t):
        return False
    if seg.avg_logprob < -1.1:                                   # IA muito insegura
        return False
    if seg.no_speech_prob > 0.6 and seg.avg_logprob < -0.6:      # provavelmente não é fala
        return False
    if seg.compression_ratio > 2.4:                              # texto repetitivo ("ah ah ah ah…")
        return False
    if len(prev) >= 2 and prev[-1].lower() == t.lower() == prev[-2].lower():   # 3ª repetição seguida
        return False
    return True


MAX_CHARS, MAX_DUR, MAX_GAP = 84, 6.0, 0.9


def _cues_from_words(words) -> list[list]:
    """Quebra as palavras em falas de legenda (≤2 linhas, ≤6 s), preferindo cortar na pontuação."""
    cues, cur = [], []

    def flush():
        if cur:
            text = "".join(w.word for w in cur).strip()
            if text:
                cues.append([cur[0].start, cur[-1].end, text])
            cur.clear()

    for w in words:
        if cur:
            text = "".join(x.word for x in cur).strip()
            too_long = len(text) + len(w.word) > MAX_CHARS or w.end - cur[0].start > MAX_DUR
            gap = w.start - cur[-1].end > MAX_GAP
            sentence_end = text[-1:] in ".?!…" and len(text) > 25
            soft_break = text[-1:] in ",;:" and len(text) > 55
            if too_long or gap or sentence_end or soft_break:
                flush()
        cur.append(w)
    flush()
    return cues


def tidy(cues: list[list]) -> list[list]:
    """Junta fragmentos curtos à fala anterior e garante ≥1 s de tela sem sobrepor a próxima."""
    out: list[list] = []
    for c in cues:
        if out:
            p = out[-1]
            short = c[1] - c[0] < 1.0 and len(c[2]) < 22
            if short and c[0] - p[1] < 0.6 and len(p[2]) + len(c[2]) <= MAX_CHARS + 16:
                p[1] = c[1]
                p[2] = f"{p[2]} {c[2]}"
                continue
        out.append(list(c))
    for i, c in enumerate(out):
        nxt = out[i + 1][0] if i + 1 < len(out) else c[1] + 2
        if c[1] - c[0] < 1.0:
            c[1] = min(c[0] + 1.0, nxt - 0.05)
    return out


def run_whisper(model, audio, task: str, language: str | None, label: str):
    opts = dict(task=task, language=language, beam_size=5, vad_filter=True, word_timestamps=True,
                vad_parameters={"min_silence_duration_ms": 500})
    try:   # modo em lote: ~1,7× mais rápido na CPU
        from faster_whisper import BatchedInferencePipeline
        segs, info = BatchedInferencePipeline(model=model).transcribe(audio, batch_size=8, **opts)
    except Exception:
        segs, info = model.transcribe(audio, condition_on_previous_text=False, **opts)
    dur = info.duration or 0
    out, prev, dropped = [], [], 0
    last = 0.0
    for s in segs:
        if _keep(s, prev):
            prev.append(s.text.strip())
            if s.words:
                out.extend(_cues_from_words(s.words))
            else:
                out.append([s.start, s.end, s.text.strip()])
        else:
            dropped += 1
        if dur and time.time() - last > 0.5:
            last = time.time()
            emit(label, round(min(99.0, s.end * 100 / dur), 1))
    if dropped:
        emit(f"{label} ({dropped} trecho(s) duvidoso(s) descartado(s))", 99.0)
    return tidy(out), info


def detect_language(model, path) -> tuple[str, float]:
    emit("Detectando idioma…", None)
    _, info = model.transcribe(path, vad_filter=True, beam_size=1, without_timestamps=True)
    return info.language, info.language_probability


# ------------------------------------------------------------------ tradução

def _google_batch(lines: list[str], src: str) -> list[str]:
    q = "\n".join(lines)
    data = urllib.parse.urlencode({"q": q}).encode()
    url = ("https://translate.googleapis.com/translate_a/single?client=gtx&dt=t"
           f"&sl={urllib.parse.quote(src or 'auto')}&tl=pt")
    req = urllib.request.Request(url, data=data, headers={
        "User-Agent": "Mozilla/5.0", "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"})
    with urllib.request.urlopen(req, timeout=30) as r:
        j = json.loads(r.read().decode("utf-8"))
    text = "".join(part[0] for part in j[0] if part and part[0])
    return [l.strip() for l in text.split("\n")]


END_RE = re.compile(r"[.?!…]['\")\]]*$")


def _blocks(lines: list[str], maxc: int = 320) -> list[list[int]]:
    """Agrupa falas seguidas em blocos (terminando em fim de frase) para o tradutor ver o contexto."""
    blocks, cur, size = [], [], 0
    for i, l in enumerate(lines):
        cur.append(i)
        size += len(l) + 1
        if (size >= maxc * 0.55 and END_RE.search(l)) or size >= maxc:
            blocks.append(cur)
            cur, size = [], 0
    if cur:
        blocks.append(cur)
    return blocks


def _split_prop(text: str, weights: list[int]) -> list[str]:
    """Divide o texto traduzido em len(weights) pedaços proporcionais ao tamanho das falas originais,
    cortando entre palavras e preferindo pontuação perto do ponto ideal."""
    n = len(weights)
    words = text.split()
    if n == 1 or len(words) <= 1:
        return [text] + [""] * (n - 1)
    ends, pos = [], 0            # posição (em caracteres) do fim de cada palavra
    for w in words:
        pos += len(w) + 1
        ends.append(pos)
    total, L = sum(weights) or 1, ends[-1]
    cuts, last = [], 0
    for k in range(1, n):
        target = L * sum(weights[:k]) / total
        win = 0.35 * L / n
        # índices possíveis: deixa ao menos 1 palavra para cada pedaço restante
        lo, hi = last + 1, len(words) - (n - k)
        cands = [j for j in range(lo, hi + 1) if abs(ends[j - 1] - target) <= win] or \
                [min(range(lo, hi + 1), key=lambda j: abs(ends[j - 1] - target))] if lo <= hi else [lo]
        punct = [j for j in cands if re.search(r"[.?!…,;:]$", words[j - 1])]
        best = min(punct or cands, key=lambda j: abs(ends[j - 1] - target))
        cuts.append(best)
        last = best
    out, prev = [], 0
    for c in cuts + [len(words)]:
        out.append(" ".join(words[prev:c]))
        prev = c
    return out


SENT_SPLIT = re.compile(r"(?<=[.?!…])\s+")


def _realign(src_lines: list[str], translated: str) -> list[str]:
    """Devolve a tradução de um bloco para as falas de origem.
    1º tenta frase a frase (mesmo nº de frases nos dois idiomas); senão, divisão proporcional."""
    # frases de origem como listas de (fala, pedaço)
    sents: list[list[tuple[int, str]]] = [[]]
    for i, line in enumerate(src_lines):
        for piece in SENT_SPLIT.split(line.strip()):
            if not piece:
                continue
            sents[-1].append((i, piece))
            if END_RE.search(piece):
                sents.append([])
    sents = [s for s in sents if s]
    tsents = [s for s in SENT_SPLIT.split(translated.strip()) if s]
    out = [""] * len(src_lines)
    if len(tsents) != len(sents):
        return _split_prop(translated, [len(l) for l in src_lines])
    for src, tr in zip(sents, tsents):
        cues = sorted({i for i, _ in src})
        if len(cues) == 1:
            parts = [tr]
        else:   # frase atravessa falas: divide proporcionalmente só ela
            weights = [sum(len(p) for i, p in src if i == c) for c in cues]
            parts = _split_prop(tr, weights)
        for c, p in zip(cues, parts):
            out[c] = f"{out[c]} {p}".strip()
    return out


def translate_google_ctx(lines: list[str], src: str) -> list[str]:
    """Traduz em blocos com contexto (o tradutor vê as frases vizinhas) e devolve uma tradução por fala."""
    blocks = _blocks(lines)
    joined = [" ".join(lines[i] for i in b) for b in blocks]
    tr = translate_google(joined, src)
    out: list[str] = []
    for b, t in zip(blocks, tr):
        out.extend(_realign([lines[i] for i in b], t))
    return out


def translate_google(lines: list[str], src: str) -> list[str]:
    out: list[str] = []
    batch: list[str] = []
    size = 0

    def flush():
        nonlocal batch, size
        if not batch:
            return
        res = _google_batch(batch, src)
        if len(res) != len(batch):  # quebra de linha perdida: traduz uma a uma
            res = [_google_batch([b], src)[0] for b in batch]
        out.extend(res)
        batch, size = [], 0
        emit("Traduzindo para pt-BR (Google)…", round(len(out) * 100 / len(lines), 1))
        time.sleep(0.2)

    for l in lines:
        l = l.replace("\n", " ")
        if size + len(l) > 3500:
            flush()
        batch.append(l)
        size += len(l) + 1
    flush()
    return out


def _argos_dir() -> Path:
    d = MODELS_DIR / "argos-en_pt"
    if (d / "model" / "model.bin").exists():
        return d
    emit("Baixando tradutor offline (1ª vez, ~80 MB)…", None)
    d.parent.mkdir(parents=True, exist_ok=True)
    tmp = d.parent / "argos.zip"
    req = urllib.request.Request(ARGOS_URL, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=120) as r, open(tmp, "wb") as f:
        shutil.copyfileobj(r, f)
    with zipfile.ZipFile(tmp) as z:
        root = z.namelist()[0].split("/")[0]
        z.extractall(d.parent)
    tmp.unlink(missing_ok=True)
    shutil.rmtree(d, ignore_errors=True)
    (d.parent / root).rename(d)
    return d


# português de Portugal -> Brasil (o modelo offline é treinado em pt-PT)
PT_BR = [
    (r"\bfixe\b", "legal"), (r"\bestá a (\w+)r\b", r"está \1ndo"), (r"\bestou a (\w+)r\b", r"estou \1ndo"),
    (r"\bestamos a (\w+)r\b", r"estamos \1ndo"), (r"\bestão a (\w+)r\b", r"estão \1ndo"),
    (r"\becrã\b", "tela"), (r"\btelemóvel\b", "celular"), (r"\bcomboio\b", "trem"),
    (r"\bautocarro\b", "ônibus"), (r"\bequipa\b", "equipe"), (r"\bpequeno-almoço\b", "café da manhã"),
    (r"\bcasa de banho\b", "banheiro"), (r"\brapariga\b", "garota"), (r"\bmiúdo\b", "garoto"),
    (r"\bfacto\b", "fato"), (r"\bactual\b", "atual"), (r"\bóptimo\b", "ótimo"), (r"\bacção\b", "ação"),
    (r"\bdirecção\b", "direção"), (r"\bcontacto\b", "contato"), (r"\bsítio\b", "lugar"),
    (r"\b(\w+)-te\b", r"te \1"), (r"\bcontigo\b", "com você"), (r"\bteu\b", "seu"), (r"\btua\b", "sua"),
    (r"\bteus\b", "seus"), (r"\btuas\b", "suas"), (r"\btu\b", "você"), (r"\bvós\b", "vocês"),
]


def to_ptbr(s: str) -> str:
    for a, b in PT_BR:
        s = re.sub(a, b, s, flags=re.IGNORECASE)
    return s


def translate_argos(lines: list[str]) -> list[str]:
    import ctranslate2
    import sentencepiece as spm
    d = _argos_dir()
    sp = spm.SentencePieceProcessor(model_file=str(d / "sentencepiece.model"))
    tr = ctranslate2.Translator(str(d / "model"), device="cpu", compute_type="int8")
    out: list[str] = []
    for i in range(0, len(lines), 32):
        chunk = lines[i:i + 32]
        res = tr.translate_batch([sp.encode(l, out_type=str) for l in chunk], beam_size=4, max_batch_size=32)
        for r in res:
            out.append(to_ptbr("".join(r.hypotheses[0]).replace("▁", " ").strip()))
        emit("Traduzindo para pt-BR (offline)…", round(len(out) * 100 / len(lines), 1))
    return out


# ------------------------------------------------------------------ SRT / embed

def _ts(t: float) -> str:
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _wrap(text: str, width: int = 42) -> str:
    if len(text) <= width:
        return text
    words, lines, cur = text.split(), [], ""
    for w in words:
        if cur and len(cur) + 1 + len(w) > width and len(lines) < 1:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    lines.append(cur)
    return "\n".join(lines)


def write_srt(segs, path: Path):
    with open(path, "w", encoding="utf-8") as f:
        for i, (a, b, t) in enumerate(segs, 1):
            f.write(f"{i}\n{_ts(a)} --> {_ts(b)}\n{_wrap(t)}\n\n")


def ffprobe_subs(path: str) -> list[dict]:
    ff = shutil.which("ffprobe")
    if not ff:
        return []
    r = subprocess.run([ff, "-v", "error", "-select_streams", "s", "-show_entries",
                        "stream=index:stream_tags=language,title,name,handler_name",
                        "-of", "json", path], capture_output=True, text=True, encoding="utf-8",
                       creationflags=CREATE_NO_WINDOW)
    try:
        return json.loads(r.stdout).get("streams", [])
    except Exception:
        return []


def has_pt_subs(path: str) -> bool:
    for s in ffprobe_subs(path):
        lang = (s.get("tags") or {}).get("language", "").lower()
        if lang.startswith("pt") or lang in ("por", "pob"):
            return True
    p = Path(path)
    return any(p.parent.glob(f"{glob_escape(p.stem)}.pt*.*"))


def glob_escape(s: str) -> str:
    return re.sub(r"([\[\]*?])", r"[\1]", s)


ISO3 = {"pt": "por", "en": "eng", "es": "spa", "ru": "rus", "uk": "ukr", "fr": "fra", "de": "deu", "it": "ita",
        "ja": "jpn", "ko": "kor", "zh": "zho", "ar": "ara", "hi": "hin", "tr": "tur", "pl": "pol", "nl": "nld",
        "sv": "swe", "cs": "ces", "ro": "ron", "hu": "hun", "el": "ell", "he": "heb", "th": "tha", "vi": "vie",
        "id": "ind", "fa": "fas", "fi": "fin", "da": "dan", "no": "nor"}
LANG_PT = {"en": "Inglês", "es": "Espanhol", "ru": "Russo", "uk": "Ucraniano", "fr": "Francês", "de": "Alemão",
           "it": "Italiano", "ja": "Japonês", "ko": "Coreano", "zh": "Chinês", "ar": "Árabe", "hi": "Hindi",
           "tr": "Turco", "pl": "Polonês", "nl": "Holandês", "pt": "Português"}
AI_TAG = "Capta IA"


def embed(video: str, tracks: list[tuple[Path, str, str]], drop_untagged_por: bool = False) -> bool:
    """Embute legendas [(srt, idioma2, título)]; a 1ª vira a padrão.
    Remove faixas de IA anteriores (marcadas 'Capta IA') para não duplicar ao gerar de novo."""
    ff = shutil.which("ffmpeg")
    if not ff:
        return False
    v = Path(video)
    codec = {".mp4": "mov_text", ".m4v": "mov_text", ".mov": "mov_text", ".mkv": "srt", ".webm": "webvtt"}.get(v.suffix.lower())
    if not codec:
        return False
    keep = []
    for i, s in enumerate(ffprobe_subs(video)):
        tags = s.get("tags") or {}
        mark = f"{tags.get('title', '')} {tags.get('name', '')} {tags.get('handler_name', '')}"
        lang = tags.get("language", "").lower()
        old_ai = AI_TAG in mark or "(IA)" in mark or \
            (drop_untagged_por and lang in ("por", "pt") and not tags.get("title") and "SubtitleHandler" in mark)
        if not old_ai:
            keep.append(i)
    tmp = v.with_name(v.stem + ".capta-tmp" + v.suffix)
    cmd = [ff, "-y", "-v", "error", "-i", str(v)]
    for srt, _, _ in tracks:
        cmd += ["-i", str(srt)]
    cmd += ["-map", "0:v?", "-map", "0:a?", "-map", "0:d?", "-map", "0:t?"]
    for i in keep:
        cmd += ["-map", f"0:s:{i}"]
    for k in range(len(tracks)):
        cmd += ["-map", f"{k + 1}:0"]
    cmd += ["-c", "copy", "-c:s", codec]
    for k, (_, lang, title) in enumerate(tracks):
        n = len(keep) + k
        cmd += [f"-metadata:s:s:{n}", f"language={ISO3.get(lang, 'und')}", f"-metadata:s:s:{n}", f"title={title}",
                f"-metadata:s:s:{n}", f"handler_name={AI_TAG}: {title}",
                f"-disposition:s:{n}", "default" if k == 0 else "0"]
    for i in range(len(keep)):
        cmd += [f"-disposition:s:{i}", "0"]
    cmd.append(str(tmp))
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       creationflags=CREATE_NO_WINDOW)
    if r.returncode != 0 or not tmp.exists():
        tmp.unlink(missing_ok=True)
        print(r.stderr[-800:], file=sys.stderr)
        return False
    os.replace(tmp, v)
    return True


# ------------------------------------------------------------------ principal

def generate(path: str, model_name: str = "small", translator: str = "google",
             do_embed: bool = True, keep_srt: bool = True) -> dict:
    audio = load_audio(path)
    model = load_whisper(model_name)
    lang, prob = detect_language(model, audio)
    emit(f"Idioma detectado: {lang} ({prob:.0%})", 0)

    original = None
    if lang == "pt":
        segs, _ = run_whisper(model, audio, "transcribe", "pt", "Transcrevendo (pt-BR)…")
    else:
        segs, _ = run_whisper(model, audio, "transcribe", lang, f"Transcrevendo ({LANG_PT.get(lang, lang)})…")
        original = [list(s) for s in segs]
        lines = [s[2] for s in segs]
        translated = None
        if translator == "google" and lines:
            try:
                translated = translate_google_ctx(lines, lang)
            except Exception as e:
                emit(f"Google indisponível ({e.__class__.__name__}), usando tradutor offline…", None)
        if translated is None and lines:
            if lang != "en":
                # tradutor offline só tem en->pt: refaz em inglês com o Whisper
                tmodel = model if model_name not in NO_TRANSLATE else load_whisper("small")
                segs, _ = run_whisper(tmodel, audio, "translate", lang, "Traduzindo áudio para inglês…")
                lines = [s[2] for s in segs]
            translated = translate_argos(lines)
        for s, t in zip(segs, translated or []):
            s[2] = t

    if not segs:
        raise RuntimeError("Nenhuma fala encontrada no áudio.")
    v = Path(path)
    srt = v.with_name(v.stem + ".pt-BR.srt")
    had_old = srt.exists()            # legenda antiga do Capta: a faixa sem título no vídeo é dela
    write_srt([s for s in segs if s[2].strip()], srt)
    tracks = [(srt, "pt", "Português (IA)")]
    if original:                      # também a fala original, para conferir a tradução
        osrt = v.with_name(f"{v.stem}.{lang}.srt")
        write_srt(original, osrt)
        tracks.append((osrt, lang, f"{LANG_PT.get(lang, lang)} (original, IA)"))
    embedded = False
    if do_embed:
        emit("Inserindo legendas no vídeo…", 99)
        embedded = embed(path, tracks, drop_untagged_por=had_old)
    if embedded and not keep_srt:
        for t, _, _ in tracks:
            t.unlink(missing_ok=True)
    return {"srt": str(srt) if srt.exists() else "", "language": lang, "embedded": embedded, "segments": len(segs)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--model", default="medium")
    ap.add_argument("--translator", default="google", choices=["google", "offline"])
    ap.add_argument("--embed", action="store_true")
    ap.add_argument("--keep-srt", action="store_true")
    ap.add_argument("--only-if-missing", action="store_true")
    a = ap.parse_args()
    if a.only_if_missing and has_pt_subs(a.file):
        result(skipped=True, reason="O vídeo já tem legenda em português")
        return
    try:
        result(**generate(a.file, a.model, a.translator, a.embed, a.keep_srt))
    except Exception as e:
        print(f"ERROR: {e}", flush=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
