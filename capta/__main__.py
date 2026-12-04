import os
from pathlib import Path

# Instalação empacotada: ffmpeg/ffprobe/deno ficam em <app>\bin
_bin = Path(__file__).resolve().parent.parent / "bin"
if _bin.is_dir():
    os.environ["PATH"] = str(_bin) + os.pathsep + os.environ.get("PATH", "")

from .server import main  # noqa: E402

main()
