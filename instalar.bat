@echo off
setlocal
cd /d "%~dp0"
echo == Capta: instalando ==
if not exist .venv (
  py -3 -m venv .venv || python -m venv .venv || (echo Python 3.10+ nao encontrado & pause & exit /b 1)
)
.venv\Scripts\python.exe -m pip install -U pip -r requirements.txt -r requirements-legendas.txt
where ffmpeg >nul 2>nul || (echo Instalando ffmpeg via winget... & winget install -e --id Gyan.FFmpeg --accept-source-agreements --accept-package-agreements)
powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\Capta.lnk');$s.TargetPath='wscript.exe';$s.Arguments='\"%~dp0Capta.vbs\"';$s.WorkingDirectory='%~dp0';$s.IconLocation='%~dp0web\capta.ico';$s.Save()"
echo Pronto. Atalho "Capta" criado na Area de Trabalho.
pause
