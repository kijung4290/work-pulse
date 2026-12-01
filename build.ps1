param(
    [string]$Python = "",
    [string]$Compiler = "",
    [switch]$SkipInstaller
)

$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    if (!$Python) {
        $candidates = @(
            (Join-Path $PSScriptRoot '.venv/Scripts/python.exe'),
            'C:\Users\Owner\AppData\Local\Programs\Python\Python313\python.exe'
        )
        $Python = $candidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
        if (!$Python) {
            $Python = (Get-Command python -ErrorAction Stop).Source
        }
    }

    & $Python -c "import PyInstaller" 2>$null
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[build] PyInstaller 설치 중..."
        & $Python -m pip install 'pyinstaller>=6.12.0'
        if ($LASTEXITCODE -ne 0) { throw 'PyInstaller 설치 실패' }
    }

    $verMatch = [regex]::Match((Get-Content -Raw -Encoding utf8 -LiteralPath 'updates.py'), '(?m)^VERSION = "(\d+\.\d+\.\d+)"')
    if (!$verMatch.Success) { throw 'updates.py에서 VERSION을 읽을 수 없습니다.' }
    $appVersion = $verMatch.Groups[1].Value
    Write-Host "[build] 워크펄스(WorkPulse) v$appVersion Windows 패키지 빌드 시작..."

    if (!(Test-Path -LiteralPath 'assets/app.ico')) {
        & $Python 'assets/make_icon.py'
    }

    & $Python -m PyInstaller --noconfirm --clean --windowed --name WorkPulse --icon assets/app.ico `
        --add-data 'public;public' `
        --hidden-import uvicorn.logging `
        --hidden-import uvicorn.loops.asyncio `
        --hidden-import uvicorn.protocols.http.h11_impl `
        --hidden-import uvicorn.lifespan.on `
        --hidden-import pystray._win32 `
        --exclude-module websockets `
        --exclude-module wsproto `
        --exclude-module torch `
        --exclude-module torchvision `
        --exclude-module torchaudio `
        --exclude-module tensorflow `
        --exclude-module keras `
        --exclude-module transformers `
        --exclude-module pandas `
        --exclude-module sklearn `
        --exclude-module playwright `
        --exclude-module pytest `
        --exclude-module PySide6 `
        --exclude-module PyQt5 `
        --exclude-module matplotlib `
        --exclude-module scipy `
        --exclude-module tkinter `
        --exclude-module IPython `
        launcher.py
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller 패키징 실패' }

    # 빌드된 EXE 기동 스모크 테스트
    Write-Host "[build] 빌드된 WorkPulse.exe 기동 스모크 테스트 중..."
    $exePath = Join-Path $PSScriptRoot 'dist/WorkPulse/WorkPulse.exe'
    $tmpDataDir = Join-Path $env:TEMP ("workpulse-smoke-" + [guid]::NewGuid().ToString("N"))
    $env:WORKPULSE_PORT = '18795'
    $env:WORKPULSE_NO_OPEN = '1'
    $env:WORKPULSE_NO_TRAY = '1'
    $env:WORKPULSE_DATA_DIR = $tmpDataDir
    $proc = Start-Process -FilePath $exePath -PassThru
    $smokeOk = $false
    try {
        for ($i = 0; $i -lt 40; $i++) {
            Start-Sleep -Milliseconds 400
            if ($proc.HasExited) { throw "WorkPulse.exe가 비정상 종료되었습니다 (exit code: $($proc.ExitCode))" }
            try {
                $resp = Invoke-RestMethod -Uri 'http://127.0.0.1:18795/api/status' -TimeoutSec 2
                if ($resp.ok -eq $true -and $resp.version -eq $appVersion) {
                    $smokeOk = $true
                    Write-Host "[build] 스모크 테스트 통과: v$($resp.version)"
                    break
                }
            } catch {}
        }
        if (-not $smokeOk) { throw 'WorkPulse.exe 스모크 테스트 시간 초과' }
    } finally {
        Remove-Item Env:WORKPULSE_PORT -ErrorAction SilentlyContinue
        Remove-Item Env:WORKPULSE_NO_OPEN -ErrorAction SilentlyContinue
        Remove-Item Env:WORKPULSE_NO_TRAY -ErrorAction SilentlyContinue
        Remove-Item Env:WORKPULSE_DATA_DIR -ErrorAction SilentlyContinue
        if ($proc -and -not $proc.HasExited) { Stop-Process -Id $proc.Id -Force }
        if (Test-Path -LiteralPath $tmpDataDir) { Remove-Item -Recurse -Force -LiteralPath $tmpDataDir -ErrorAction SilentlyContinue }
    }

    if ($SkipInstaller) {
        Write-Host "[build] EXE 빌드 및 스모크 테스트 완료 (SkipInstaller 지정됨)."
        return
    }

    if (!$Compiler) {
        $Compiler = @(
            (Join-Path $env:LOCALAPPDATA 'Programs/Inno Setup 6/ISCC.exe'),
            (Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6/ISCC.exe')
        ) | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
        if (!$Compiler) { $Compiler = (Get-Command ISCC.exe -ErrorAction Stop).Source }
    }

    & $Compiler "/DAppVersion=$appVersion" 'installer/WorkPulse.iss'
    if ($LASTEXITCODE -ne 0) { throw 'Inno Setup 설치 파일 생성 실패' }

    $outExe = Join-Path $PSScriptRoot "dist/WorkPulse-Setup-$appVersion-x64.exe"
    Write-Host "[build] 완료: $outExe"
} finally {
    Pop-Location
}
