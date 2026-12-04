# Gera dist\CaptaSetup-<versao>.exe com tudo embutido (Python, dependências, ffmpeg, Deno).
# As legendas por IA vão num pacote opcional, que a pessoa escolhe no instalador.
# Requisitos na máquina de build: Python 3.14 (x64) e Inno Setup 6.
# Uso: powershell -ExecutionPolicy Bypass -File empacotar.ps1 [-Python C:\Python314]
# A versão vem de capta\__init__.py (__version__).
param(
    [string]$Python = ""
)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$ROOT = $PSScriptRoot
$BUILD = Join-Path $ROOT "build"
$STAGE = Join-Path $BUILD "stage"
$STAGEAI = Join-Path $BUILD "stage-legendas"
$DL = Join-Path $BUILD "downloads"
$Versao = ([regex]'__version__\s*=\s*"([^"]+)"').Match((Get-Content (Join-Path $ROOT "capta\__init__.py") -Raw)).Groups[1].Value
if (-not $Versao) { throw "__version__ não encontrado em capta\__init__.py" }

function Find-Python {
    if ($Python) { return (Resolve-Path $Python).Path }
    $exe = & py -3.14 -c "import sys; print(sys.base_prefix)" 2>$null
    if ($LASTEXITCODE -eq 0 -and $exe) { return $exe.Trim() }
    throw "Python 3.14 não encontrado. Use -Python <pasta>."
}
function Find-Iscc {
    foreach ($c in @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
                     "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
                     "$env:ProgramFiles\Inno Setup 6\ISCC.exe")) {
        if (Test-Path $c) { return $c }
    }
    throw "Inno Setup 6 não encontrado (winget install JRSoftware.InnoSetup)."
}
function Get-Download($url, $name) {
    $zip = Join-Path $DL "$name.zip"
    $dir = Join-Path $DL $name
    if (-not (Test-Path $zip)) { Write-Host "Baixando $name..."; Invoke-WebRequest $url -OutFile $zip }
    if (-not (Test-Path $dir)) { Expand-Archive $zip $dir -Force }
    return $dir
}

$PY = Find-Python
$ISCC = Find-Iscc
Write-Host "Capta $Versao | Python: $PY"

foreach ($d in $STAGE, $STAGEAI) { if (Test-Path $d) { Remove-Item $d -Recurse -Force } }
New-Item -ItemType Directory -Force $STAGE, $STAGEAI, $DL | Out-Null

# 1) Python (cópia enxuta da instalação oficial, inclui tkinter)
Write-Host "Copiando Python..."
$PYDST = Join-Path $STAGE "python"
robocopy $PY $PYDST /E /NFL /NDL /NJH /NJS /NP `
    /XD "$PY\Doc" "$PY\include" "$PY\libs" "$PY\Scripts" "$PY\Lib\site-packages" `
        "$PY\Lib\test" "$PY\Lib\idlelib" "$PY\Lib\turtledemo" "$PY\Lib\ensurepip" "__pycache__" `
    /XF "NEWS.txt" "*.pdb" | Out-Null
if ($LASTEXITCODE -ge 8) { throw "robocopy falhou ($LASTEXITCODE)" }
$ver = & "$PY\python.exe" -c "import sys; print(f'{sys.version_info[0]}{sys.version_info[1]}')"
# ._pth isola o Python embutido (ignora PYTHONPATH; sem "import site" = sem site-packages do usuário)
Set-Content -Encoding ascii (Join-Path $PYDST "python$ver._pth") "Lib`r`nDLLs`r`nLib\site-packages`r`n.."

# 2) Dependências principais (+ pip, para "Atualizar motor" e instalar extras pelo app)
Write-Host "Instalando dependências..."
$SITE = Join-Path $PYDST "Lib\site-packages"
& "$PY\python.exe" -m pip install --disable-pip-version-check --no-warn-script-location -q `
    --target $SITE pip -r (Join-Path $ROOT "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "pip falhou" }

# 2b) Pacote opcional de legendas por IA: só o que ainda não está nas principais
Write-Host "Instalando pacote de legendas por IA..."
$AISITE = Join-Path $BUILD "ai-site"
if (Test-Path $AISITE) { Remove-Item $AISITE -Recurse -Force }
& "$PY\python.exe" -m pip install --disable-pip-version-check --no-warn-script-location -q `
    --target $AISITE -r (Join-Path $ROOT "requirements-legendas.txt")
if ($LASTEXITCODE -ne 0) { throw "pip (legendas) falhou" }
$coreNames = (Get-ChildItem $SITE).Name
Get-ChildItem $AISITE | Where-Object { $coreNames -notcontains $_.Name -and $_.Name -ne "bin" } |
    Move-Item -Destination $STAGEAI
Remove-Item $AISITE -Recurse -Force
# onnxruntime\tools (conversão de modelos) não é usado e tem caminhos muito longos
$ortTools = Join-Path $STAGEAI "onnxruntime\tools"
if (Test-Path $ortTools) { Remove-Item $ortTools -Recurse -Force }

# 3) App
Write-Host "Copiando app..."
robocopy (Join-Path $ROOT "capta") (Join-Path $STAGE "capta") /E /XD __pycache__ /NFL /NDL /NJH /NJS /NP | Out-Null
robocopy (Join-Path $ROOT "web") (Join-Path $STAGE "web") /E /NFL /NDL /NJH /NJS /NP | Out-Null
Copy-Item (Join-Path $ROOT "Capta.vbs"), (Join-Path $ROOT "LICENSE"), (Join-Path $ROOT "README.md"), `
    (Join-Path $ROOT "TERCEIROS.md") $STAGE

# 4) ffmpeg (build GPL com libx264) e Deno (YouTube)
$BIN = Join-Path $STAGE "bin"
New-Item -ItemType Directory -Force (Join-Path $BIN "licencas") | Out-Null
$ff = Get-Download "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl-shared.zip" "ffmpeg"
$ffroot = Get-ChildItem $ff -Directory | Select-Object -First 1
Get-ChildItem (Join-Path $ffroot.FullName "bin") | Where-Object { $_.Name -ne "ffplay.exe" } | Copy-Item -Destination $BIN
Copy-Item (Join-Path $ffroot.FullName "LICENSE.txt") (Join-Path $BIN "licencas\ffmpeg-LICENSE.txt")
$de = Get-Download "https://github.com/denoland/deno/releases/latest/download/deno-x86_64-pc-windows-msvc.zip" "deno"
Copy-Item (Join-Path $de "deno.exe") $BIN
Set-Content -Encoding utf8 (Join-Path $BIN "licencas\LEIA-ME.txt") @"
ffmpeg: build GPL de https://github.com/BtbN/FFmpeg-Builds (código-fonte em https://ffmpeg.org).
Deno: MIT, https://github.com/denoland/deno.
"@

# 5) Pré-compila .py (abre mais rápido)
Write-Host "Compilando bytecode..."
& (Join-Path $PYDST "python.exe") -m compileall -q -j 0 $PYDST (Join-Path $STAGE "capta") $STAGEAI | Out-Null

# 6) Testes rápidos: sem o pacote de legendas e com ele
& (Join-Path $PYDST "python.exe") -c "import tkinter, yt_dlp, pystray, PIL, curl_cffi, pip, capta.server, importlib.util as u; assert u.find_spec('faster_whisper') is None; print('básico ok')"
if ($LASTEXITCODE -ne 0) { throw "teste (básico) falhou" }
$env:PYTHONPATH = ""
& (Join-Path $PYDST "python.exe") -c "import sys; sys.path.insert(0, r'$STAGEAI'); import faster_whisper, ctranslate2, sentencepiece, onnxruntime; print('legendas ok')"
if ($LASTEXITCODE -ne 0) { throw "teste (legendas) falhou" }

# Caminhos relativos longos quebram em pastas de instalação longas (limite de 260 do Windows)
$maxRel = (Get-ChildItem $STAGE -Recurse -File | ForEach-Object { $_.FullName.Length - $STAGE.Length } | Measure-Object -Maximum).Maximum
$maxAi = (Get-ChildItem $STAGEAI -Recurse -File | ForEach-Object { $_.FullName.Length - $STAGEAI.Length + 25 } | Measure-Object -Maximum).Maximum
Write-Host "Maior caminho relativo: $maxRel / legendas: $maxAi"
if ([math]::Max($maxRel, $maxAi) -gt 170) { throw "caminho relativo longo demais" }

# 7) Instalador
Write-Host "Gerando instalador..."
& $ISCC /Q "/DAppVersion=$Versao" "/DStage=$STAGE" "/DStageAI=$STAGEAI" "/O$(Join-Path $ROOT 'dist')" (Join-Path $ROOT "instalador\capta.iss")
if ($LASTEXITCODE -ne 0) { throw "ISCC falhou" }
Get-ChildItem (Join-Path $ROOT "dist") -Filter "CaptaSetup-$Versao.exe" | Select-Object FullName, @{n = "MB"; e = { [math]::Round($_.Length / 1MB, 1) } }
