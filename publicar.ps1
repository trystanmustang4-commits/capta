# Publica uma versão nova do Capta (Windows + Android) nas Releases do GitHub.
# Os apps instalados procuram a versão mais nova lá e perguntam ao usuário se quer atualizar.
#
# Passos:
#   1. Suba a versão em capta\__init__.py (__version__ = "1.0.1").
#   2. Faça commit e push das mudanças.
#   3. Rode:  powershell -ExecutionPolicy Bypass -File publicar.ps1 -Notas "O que mudou nesta versão"
#
# Requisitos: Python 3.14, Inno Setup 6, JDK 17+ (sem ser o 25), Android SDK, GitHub CLI logado (gh auth login)
# e a chave de assinatura do Android em ..\Capta-assinatura (ou na variável CAPTA_SIGNING).
param(
    [Parameter(Mandatory = $true)][string]$Notas,
    [string]$Python = "",
    [switch]$SemWindows,
    [switch]$SemAndroid,
    [switch]$Rascunho
)
$ErrorActionPreference = "Stop"
$ROOT = $PSScriptRoot
$init = Get-Content (Join-Path $ROOT "capta\__init__.py") -Raw
$Versao = ([regex]'__version__\s*=\s*"([^"]+)"').Match($init).Groups[1].Value
$Repo = ([regex]'UPDATE_REPO\s*=\s*"([^"]*)"').Match($init).Groups[1].Value
if (-not $Repo) { throw "Defina UPDATE_REPO em capta\__init__.py (ex.: ""usuario/capta"") antes de publicar." }

$gh = (Get-Command gh -ErrorAction SilentlyContinue).Source
if (-not $gh) { $gh = "$env:ProgramFiles\GitHub CLI\gh.exe" }
# (o gh escreve em stderr; no PowerShell 5 isso não pode derrubar o script)
$ErrorActionPreference = "Continue"
& $gh auth status *> $null
$logado = $LASTEXITCODE -eq 0
& $gh release view "v$Versao" --repo $Repo *> $null
$existe = $LASTEXITCODE -eq 0
$ErrorActionPreference = "Stop"
if (-not $logado) { throw "GitHub CLI sem login. Rode: gh auth login" }
if ($existe) { throw "A versão v$Versao já existe. Suba __version__ em capta\__init__.py." }

$assets = @()

if (-not $SemWindows) {
    Write-Host "== Windows"
    $pargs = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", (Join-Path $ROOT "empacotar.ps1"))
    if ($Python) { $pargs += @("-Python", $Python) }
    & powershell @pargs
    if ($LASTEXITCODE -ne 0) { throw "empacotar.ps1 falhou" }
    $assets += (Join-Path $ROOT "dist\CaptaSetup-$Versao.exe")
}

if (-not $SemAndroid) {
    Write-Host "== Android"
    $sign = if ($env:CAPTA_SIGNING) { $env:CAPTA_SIGNING } else { Join-Path (Split-Path $ROOT -Parent) "Capta-assinatura\keystore.properties" }
    if (-not (Test-Path $sign)) { throw "Chave de assinatura não encontrada ($sign). Sem ela as atualizações do APK não instalam." }
    $jdk = Get-ChildItem "$env:ProgramFiles\Eclipse Adoptium", "$env:ProgramFiles\Java", "$env:ProgramFiles\Microsoft" -Directory -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -match '^jdk-(17|21)' } | Sort-Object Name -Descending | Select-Object -First 1
    if ($jdk) { $env:JAVA_HOME = $jdk.FullName }
    elseif (-not $env:JAVA_HOME) { throw "Instale um JDK 17 ou 21 (o Gradle 8.14 não roda no Java 25)." }
    $env:CAPTA_SIGNING = (Resolve-Path $sign).Path
    Push-Location (Join-Path $ROOT "android")
    try {
        $ErrorActionPreference = "Continue"
        .\gradlew.bat :app:assembleRelease
        $ErrorActionPreference = "Stop"
        if ($LASTEXITCODE -ne 0) { throw "build do Android falhou" }
    } finally { Pop-Location }
    $assets += Get-ChildItem (Join-Path $ROOT "android\app\build\outputs\apk\release") -Filter "Capta-$Versao-*.apk" | ForEach-Object FullName
}

Write-Host "== Publicando v$Versao em $Repo"
$flags = @("release", "create", "v$Versao", "--repo", $Repo, "--title", "Capta $Versao", "--notes", $Notas)
if ($Rascunho) { $flags += "--draft" }
$ErrorActionPreference = "Continue"
& $gh @flags @assets
if ($LASTEXITCODE -ne 0) { throw "gh release create falhou" }
Write-Host "Pronto: https://github.com/$Repo/releases/tag/v$Versao"
