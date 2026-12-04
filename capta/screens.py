"""Escolhe onde abrir a janela do Capta sem atrapalhar jogos.

Regra: com jogo aberto, nunca abrir no monitor principal (nem no monitor onde o jogo está).
Sem monitor livre → não abre janela (fica na bandeja).
"""
from __future__ import annotations

import ctypes
import os
import subprocess
from ctypes import wintypes

GAME_EXES = {
    "league of legends.exe", "valorant-win64-shipping.exe", "cs2.exe", "csgo.exe", "dota2.exe",
    "fortniteclient-win64-shipping.exe", "r5apex.exe", "r5apex_dx12.exe", "gta5.exe", "gta5_enhanced.exe",
    "eldenring.exe", "robloxplayerbeta.exe", "overwatch.exe", "rocketleague.exe", "rainbowsix.exe",
    "cod.exe", "modernwarfare.exe", "destiny2.exe", "pubg-win64-shipping.exe", "tslgame.exe",
    "minecraft.windows.exe", "javaw.exe", "witcher3.exe", "cyberpunk2077.exe", "bg3.exe", "bg3_dx11.exe",
    "palworld-win64-shipping.exe", "deadlock.exe", "marvel-win64-shipping.exe", "2xko.exe", "tft.exe",
}
NOT_GAMES = {"explorer.exe", "msedge.exe", "chrome.exe", "opera.exe", "firefox.exe", "code.exe",
             "applicationframehost.exe", "searchhost.exe", "shellexperiencehost.exe", "startmenuexperiencehost.exe",
             "lockapp.exe", "textinputhost.exe", "pythonw.exe", "python.exe", "wscript.exe"}


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD)]


def _rect(r) -> tuple[int, int, int, int]:
    return r.left, r.top, r.right, r.bottom


def monitors() -> list[dict]:
    if os.name != "nt":
        return []
    user32 = ctypes.windll.user32
    out = []
    PROC = ctypes.WINFUNCTYPE(ctypes.c_int, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)

    def cb(hmon, hdc, lprc, data):
        mi = MONITORINFO()
        mi.cbSize = ctypes.sizeof(MONITORINFO)
        user32.GetMonitorInfoW(hmon, ctypes.byref(mi))
        out.append({"handle": hmon, "rect": _rect(mi.rcMonitor), "work": _rect(mi.rcWork),
                    "primary": bool(mi.dwFlags & 1)})
        return 1
    user32.EnumDisplayMonitors(None, None, PROC(cb), 0)
    return out


def _exe_of(hwnd) -> str:
    pid = wintypes.DWORD()
    ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid.value)   # QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(1024)
        if ctypes.windll.kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value).lower()
        return ""
    finally:
        ctypes.windll.kernel32.CloseHandle(h)


def _running_games() -> set[str]:
    try:
        r = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True,
                           creationflags=0x08000000, timeout=10)
        names = {line.split('","')[0].strip('"').lower() for line in r.stdout.splitlines() if line}
        return names & GAME_EXES
    except Exception:
        return set()


def game_state() -> dict:
    """Há jogo aberto? Em qual monitor? Qual janela devolver o foco?"""
    if os.name != "nt":
        return {"game": False}
    user32 = ctypes.windll.user32
    hwnd = user32.GetForegroundWindow()
    exe = _exe_of(hwnd) if hwnd else ""
    r = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    mon = user32.MonitorFromWindow(hwnd, 2)   # MONITOR_DEFAULTTONEAREST
    mons = monitors()
    m = next((x for x in mons if x["handle"] == mon), None)
    fullscreen = bool(m) and exe not in NOT_GAMES and _rect(r) == m["rect"] or \
        (bool(m) and exe not in NOT_GAMES and r.left <= m["rect"][0] and r.top <= m["rect"][1]
         and r.right >= m["rect"][2] and r.bottom >= m["rect"][3])
    # QUNS: 2 = app em tela cheia, 3 = Direct3D exclusivo, 4 = apresentação
    quns = ctypes.c_int(0)
    try:
        ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(quns))
    except Exception:
        pass
    games = _running_games()
    is_game = (fullscreen and (quns.value in (2, 3) or exe in GAME_EXES)) or quns.value == 3 or bool(games)
    return {"game": is_game, "exe": exe if fullscreen else "", "running": sorted(games),
            "hwnd": hwnd if (fullscreen or exe in GAME_EXES) else None,
            "monitor": m["handle"] if (fullscreen and m) else None, "monitors": mons}


def window_placement(width: int = 1280, height: int = 820) -> dict:
    """Devolve {'open': bool, 'x','y','w','h', 'refocus': hwnd} conforme a regra dos jogos."""
    st = game_state()
    mons = st.get("monitors") or monitors()
    if not st.get("game"):
        return {"open": True}
    free = [m for m in mons if not m["primary"] and m["handle"] != st.get("monitor")]
    if not free:
        return {"open": False, "reason": "jogo aberto e nenhum monitor livre"}
    l, t, r, b = free[0]["work"]
    w, h = min(width, r - l - 40), min(height, b - t - 40)
    return {"open": True, "x": l + (r - l - w) // 2, "y": t + (b - t - h) // 2, "w": w, "h": h,
            "refocus": st.get("hwnd")}


def no_activate_startupinfo():
    """STARTUPINFO pedindo para a 1ª janela aparecer SEM pegar o foco (SW_SHOWNOACTIVATE)."""
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 4
    return si


def refocus(hwnd):
    """Se a janela do Capta ainda assim pegou o foco, devolve ao jogo (sem simular teclas)."""
    if not hwnd or os.name != "nt":
        return
    user32 = ctypes.windll.user32
    if user32.GetForegroundWindow() != hwnd:
        user32.SetForegroundWindow(hwnd)
