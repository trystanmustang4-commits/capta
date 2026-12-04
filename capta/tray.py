"""Ícone do Capta na bandeja do Windows (área de notificação)."""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path

from . import engine

ICON_FILE = engine.APP_DIR / "web" / "capta.ico"


class Tray:
    def __init__(self, open_window, manager, quit_app, has_window):
        self.icon = None
        self.open_window = open_window
        self.manager = manager
        self.quit_app = quit_app
        self.has_window = has_window   # função: há janela conectada?

    # recebe os eventos do Manager como se fosse uma fila
    def put_nowait(self, msg: str):
        try:
            m = json.loads(msg)
        except Exception:
            return
        if m.get("type") == "notify" and self.icon and not self.has_window():
            if engine.load_settings().get("notify", True):
                d = m["data"]
                try:
                    self.icon.notify(d.get("body", ""), d.get("title", "Capta"))
                except Exception:
                    pass
        if m.get("type") == "job":
            self._update_title()

    def _update_title(self):
        if not self.icon:
            return
        n = self.manager.running_count()
        self.icon.title = f"Capta: {n} baixando" if n else "Capta"

    def start(self) -> bool:
        try:
            import pystray
            from PIL import Image
        except Exception:
            return False
        img = Image.open(ICON_FILE)
        img.size  # força o carregamento
        M = pystray.MenuItem
        menu = pystray.Menu(
            M("Abrir Capta", lambda: self.open_window(force=True), default=True),
            pystray.Menu.SEPARATOR,
            M("Pausar todos os downloads", lambda: self.manager.bulk("pause_all")),
            M("Retomar downloads", lambda: self.manager.bulk("resume_all")),
            M("Abrir pasta de downloads", lambda: os.startfile(engine.load_settings()["output_dir"])
              if Path(engine.load_settings()["output_dir"]).is_dir() else None),
            pystray.Menu.SEPARATOR,
            M("Sair", lambda: self._quit()),
        )
        self.icon = pystray.Icon("Capta", img, "Capta", menu)
        self.manager.subscribe(self)
        self.icon.run_detached()
        return True

    def _quit(self):
        if self.icon:
            self.icon.stop()
        threading.Thread(target=self.quit_app, daemon=True).start()


def set_startup(enabled: bool):
    """Cria/remove o atalho na pasta Inicializar do Windows (abre minimizado na bandeja)."""
    startup = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
    lnk = startup / "Capta.lnk"
    if not enabled:
        lnk.unlink(missing_ok=True)
        return
    vbs = engine.APP_DIR / "Capta.vbs"
    ps = (f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{lnk}');"
          f"$s.TargetPath='wscript.exe';$s.Arguments='\"{vbs}\" --tray';"
          f"$s.WorkingDirectory='{engine.APP_DIR}';$s.IconLocation='{ICON_FILE}';$s.Save()")
    engine.run_hidden(["powershell", "-NoProfile", "-Command", ps], timeout=30)
