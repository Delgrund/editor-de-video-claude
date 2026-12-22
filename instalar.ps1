# Instalador do Editor de Video (Windows 10/11).
# Uso: dois cliques em instalar.bat, ou:  powershell -ExecutionPolicy Bypass -File instalar.ps1
# Pode rodar de novo a qualquer momento: o que ja existe e pulado.
param(
    [switch]$Completo,   # baixa tambem o Whisper "medium" (1,5 GB)
    [switch]$ComOuvir,   # instala a analise de audio da skill earshot (torch CPU + modelos, ~2,5 GB)
    [switch]$SemExtras,  # so o editor em Python: sem Node, HyperFrames, Chrome e skills baixadas
    [switch]$SemTestes
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$raiz = $PSScriptRoot
Set-Location $raiz

function Write-Passo($t) { Write-Host "`n=== $t" -ForegroundColor Cyan }

function Update-CaminhoSessao {
    $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' +
                [Environment]::GetEnvironmentVariable('Path', 'User') + ';' + $env:Path
}

function Test-Comando($nome) { [bool](Get-Command $nome -ErrorAction SilentlyContinue) }

function Invoke-Nativo($descricao, [scriptblock]$bloco) {
    & $bloco
    if ($LASTEXITCODE -ne 0) { throw "Falhou: $descricao (codigo $LASTEXITCODE)" }
}

function Install-PacoteWinget($id) {
    if (-not (Test-Comando winget)) {
        throw "winget nao encontrado. Instale o 'Instalador de Aplicativo' pela Microsoft Store e rode de novo."
    }
    Write-Host "Instalando $id pelo winget..."
    winget install --id $id -e --silent --accept-package-agreements --accept-source-agreements
    Update-CaminhoSessao
}

function Find-Python314 {
    $candidatos = @()
    if (Test-Comando py) {
        $p = cmd /c "py -3.14 -c ""import sys;print(sys.executable)"" 2>nul"
        if ($p) { $candidatos += $p }
    }
    $candidatos += "$env:LOCALAPPDATA\Programs\Python\Python314\python.exe"
    $candidatos += "$env:ProgramFiles\Python314\python.exe"
    foreach ($c in (Get-Command python -All -ErrorAction SilentlyContinue)) {
        if ($c.Source -notlike '*WindowsApps*') { $candidatos += $c.Source }
    }
    foreach ($c in $candidatos) {
        if ($c -and (Test-Path $c)) {
            $v = & $c -c "import sys;print('%d.%d' % sys.version_info[:2])"
            if ($v -eq '3.14') { return $c }
        }
    }
    return $null
}

function Test-Ffmpeg {
    if (Test-Comando ffmpeg) { return $true }
    return [bool](Get-ChildItem "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\Gyan.FFmpeg*\ffmpeg-*\bin\ffmpeg.exe" -ErrorAction SilentlyContinue)
}

function Get-Arquivo($url, $destino, $sha256) {
    if (Test-Path -LiteralPath $destino) { return }
    New-Item -ItemType Directory -Force (Split-Path $destino) | Out-Null
    $tmp = "$destino.parcial"
    Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $tmp
    if ($sha256) {
        $h = (Get-FileHash -LiteralPath $tmp -Algorithm SHA256).Hash.ToLower()
        if ($h -ne $sha256) { Remove-Item -LiteralPath $tmp; throw "Arquivo diferente do esperado: $url" }
    }
    Move-Item -LiteralPath $tmp -Destination $destino
}

# Baixa um repositorio num commit fixo e copia as pastas pedidas para .claude\skills
function Install-SkillsGitHub($repo, $commit, $mapa) {
    $faltam = @($mapa.Keys | Where-Object { -not (Test-Path -LiteralPath "$raiz\.claude\skills\$_\SKILL.md") })
    if (-not $faltam) { return }
    Write-Host "skills de $repo..."
    $tmp = Join-Path $env:TEMP "sk-$PID"
    New-Item -ItemType Directory -Force $tmp | Out-Null
    Invoke-WebRequest -UseBasicParsing -Uri "https://codeload.github.com/$repo/zip/$commit" -OutFile "$tmp\r.zip"
    $topo = "$(($repo -split '/')[1])-$commit"
    foreach ($n in $faltam) {
        $interno = if ($mapa[$n]) { "$topo/$($mapa[$n])" } else { $topo }
        Invoke-Nativo "extrair $n" { & "$env:SystemRoot\System32\tar.exe" -xf "$tmp\r.zip" -C $tmp $interno }
        Copy-Item -LiteralPath (Join-Path $tmp $interno) -Destination "$raiz\.claude\skills\$n" -Recurse
    }
    Remove-Item -LiteralPath $tmp -Recurse -Force
}

Update-CaminhoSessao

Write-Passo "1/8 Python 3.14"
$py = Find-Python314
if (-not $py) { Install-PacoteWinget 'Python.Python.3.14'; $py = Find-Python314 }
if (-not $py) { throw "Python 3.14 nao foi encontrado apos a instalacao. Abra um novo terminal e rode de novo." }
Write-Host $py

Write-Passo "2/8 FFmpeg"
if (-not (Test-Ffmpeg)) { Install-PacoteWinget 'Gyan.FFmpeg' }
if (-not (Test-Ffmpeg)) { throw "FFmpeg nao foi encontrado apos a instalacao." }
Write-Host "ok"

Write-Passo "3/8 Ambiente Python (.venv) e bibliotecas"
$venv = "$raiz\.venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $venv)) { Invoke-Nativo "criar .venv" { & $py -m venv "$raiz\.venv" } }
Invoke-Nativo "atualizar pip" { & $venv -m pip install -q --upgrade pip }
Invoke-Nativo "instalar bibliotecas" { & $venv -m pip install -q -r "$raiz\requirements.txt" }
if ($ComOuvir) {
    Invoke-Nativo "torch CPU" { & $venv -m pip install -q torch==2.15.0 --index-url https://download.pytorch.org/whl/cpu }
    Invoke-Nativo "transformers" { & $venv -m pip install -q transformers==5.24.1 }
}

Write-Passo "4/8 Modelos de IA (fontes oficiais)"
Get-Arquivo 'https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx' `
    "$raiz\modelos\face_detection_yunet_2023mar.onnx" '8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4'
$modelos = @('small')
if ($Completo) { $modelos += 'medium' }
foreach ($m in $modelos) {
    Write-Host "Whisper $m (Hugging Face, Systran)..."
    Invoke-Nativo "baixar Whisper $m" {
        & $venv -c "import sys; from faster_whisper.utils import download_model; download_model(sys.argv[1], cache_dir=sys.argv[2])" $m "$raiz\modelos\whisper"
    }
}

Write-Passo "5/8 Fontes das legendas (so para o seu usuario)"
$pastaFontes = "$env:LOCALAPPDATA\Microsoft\Windows\Fonts"
$chave = 'HKCU:\Software\Microsoft\Windows NT\CurrentVersion\Fonts'
New-Item -ItemType Directory -Force $pastaFontes | Out-Null
if (-not (Test-Path $chave)) { New-Item -Path $chave | Out-Null }
foreach ($f in Get-ChildItem -LiteralPath "$raiz\config\fontes" -Recurse -Filter *.ttf) {
    $dest = Join-Path $pastaFontes $f.Name
    if (-not (Test-Path -LiteralPath $dest)) {
        Copy-Item -LiteralPath $f.FullName -Destination $dest
        New-ItemProperty -Path $chave -Name "$($f.BaseName) (TrueType)" -Value $dest -PropertyType String -Force | Out-Null
    }
}
Write-Host "ok"

Write-Passo "6/8 Configuracao local"
if (-not (Test-Path -LiteralPath "$raiz\config\preferencias_gerais.yaml")) {
    Copy-Item -LiteralPath "$raiz\config\preferencias_gerais.exemplo.yaml" -Destination "$raiz\config\preferencias_gerais.yaml"
}
Write-Host "ok (config\preferencias_gerais.yaml e sua; o git a ignora)"

Write-Passo "7/8 Extras: Node.js, Chrome, HyperFrames e skills baixadas das fontes oficiais"
if ($SemExtras) {
    Write-Host "pulado (-SemExtras)"
} else {
    if (-not (Test-Comando node)) { Install-PacoteWinget 'OpenJS.NodeJS.LTS' }
    if (-not (Test-Comando yt-dlp)) { Install-PacoteWinget 'yt-dlp.yt-dlp' }
    $chrome = @("$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
                "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
                "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe") | Where-Object { Test-Path $_ }
    if (-not $chrome) { Install-PacoteWinget 'Google.Chrome' }

    Set-Location "$raiz\tools\hyperframes"
    Invoke-Nativo "npm ci (HyperFrames)" { npm ci --no-audit --no-fund --loglevel=error }
    Invoke-Nativo "desligar telemetria do HyperFrames" { & ".\node_modules\.bin\hyperframes.cmd" telemetry disable }
    Set-Location "$raiz\.claude\skills"
    Invoke-Nativo "playwright-core" { npm install --no-save --ignore-scripts --no-audit --no-fund --loglevel=error playwright-core@1.66.0 }
    Set-Location $raiz

    # GSAP tem licenca propria (nao livre): vem do npm oficial em vez de ir no repositorio
    Get-Arquivo 'https://cdn.jsdelivr.net/npm/gsap@3.12.5/dist/gsap.min.js' `
        "$raiz\.claude\skills\motionmaxxing\runtime\vendor\gsap.min.js" $null

    # skills oficiais do HyperFrames (Apache-2.0), na mesma versao do programa
    $nomes = 'hyperframes', 'hyperframes-cli', 'hyperframes-registry', 'media-use', 'reverse-any-video', 'style-sampling'
    $faltam = $nomes | Where-Object { -not (Test-Path -LiteralPath "$raiz\.claude\skills\$_\SKILL.md") }
    if ($faltam) {
        $tmp = Join-Path $env:TEMP "hf-skills-$PID"
        New-Item -ItemType Directory -Force $tmp | Out-Null
        Invoke-WebRequest -UseBasicParsing -Uri 'https://github.com/heygen-com/hyperframes/archive/refs/tags/v0.9.30.zip' -OutFile "$tmp\hf.zip"
        # extrai so a pasta skills (o repositorio inteiro e grande e tem caminhos longos)
        Invoke-Nativo "extrair skills" { & "$env:SystemRoot\System32\tar.exe" -xf "$tmp\hf.zip" -C $tmp 'hyperframes-0.9.30/skills' }
        foreach ($n in $faltam) {
            Copy-Item -LiteralPath "$tmp\hyperframes-0.9.30\skills\$n" -Destination "$raiz\.claude\skills\$n" -Recurse
        }
        Remove-Item -LiteralPath $tmp -Recurse -Force
    }
    # base Remotion do editor
    Set-Location "$raiz\tools\remotion"
    Invoke-Nativo "npm ci (Remotion)" { npm ci --no-audit --no-fund --loglevel=error }
    Set-Location $raiz

    # skills de motion que nao podem ou nao precisam ir no repositorio: fonte oficial, commit fixo
    Install-SkillsGitHub 'lemomo-ai/lemo-opuscar' '439b98af08b04400f8fd8a8dd19cd773c0c96532' @{ 'lemo-opuscar' = 'plugin/skills/lemo-opuscar' }
    Install-SkillsGitHub 'feitangyuan/onetake' '10ca725efa17697e31fd48394df0921b18509d97' @{ 'onetake' = '' }
    $remotion = @{ 'remotion-best-practices' = 'skills/remotion-best-practices' }
    foreach ($n in 'captions','create','docs','interactivity','license','maps','markup','multimedia','render','saas','studio','upgrade') {
        $remotion["remotion-$n"] = "skills/remotion-$n"
    }
    Install-SkillsGitHub 'remotion-dev/skills' '2d814248b8204fd4ee081ec67a8d334f020a3b88' $remotion
    Write-Host "ok"
}

Write-Passo "8/8 Diagnostico e testes"
Invoke-Nativo "diagnostico" { & $venv -m editor diagnostico }
if (-not $SemTestes) { Invoke-Nativo "testes" { & $venv -m pytest tests -q } }

Write-Host "`nPronto. Abra esta pasta no Claude Code e use /editar-video <pasta do material>." -ForegroundColor Green
