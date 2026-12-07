#Requires -Version 5.1
$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$backend = Join-Path $root "backend"
$frontend = Join-Path $root "frontend"
$venvPython = Join-Path $backend ".venv\Scripts\python.exe"
$requirements = Join-Path $backend "requirements.txt"

function Write-Step([string]$message) {
    Write-Host ""
    Write-Host "==> $message" -ForegroundColor DarkCyan
}

Set-Location $root

# 1. Python 虚拟环境
if (-not (Test-Path $venvPython)) {
    Write-Step "首次运行：创建 Python 虚拟环境"
    py -m venv (Join-Path $backend ".venv")
}

# 2. 后端依赖（按导入是否成功判断，避免每次重复安装）
& $venvPython -c "import fastapi, uvicorn, langchain_openai" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Step "安装后端依赖（首次可能需要几分钟）"
    & $venvPython -m pip install --upgrade pip
    & $venvPython -m pip install -r $requirements
}

# 3. 前端依赖
if (-not (Test-Path (Join-Path $frontend "node_modules"))) {
    Write-Step "安装前端依赖（首次可能需要几分钟）"
    Push-Location $frontend
    try {
        npm install
    }
    finally {
        Pop-Location
    }
}

# 4. 分别启动前后端
Write-Step "启动后端：http://127.0.0.1:8000"
Start-Process powershell -ArgumentList @(
    "-NoExit",
    "-Command",
    "`$Host.UI.RawUI.WindowTitle = '知页 · 后端'; Set-Location -LiteralPath '$backend'; & '$venvPython' -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload"
)

Start-Sleep -Seconds 2

Write-Step "启动前端：http://127.0.0.1:5173"
Start-Process powershell -ArgumentList @(
    "-NoExit",
    "-Command",
    "`$Host.UI.RawUI.WindowTitle = '知页 · 前端'; Set-Location -LiteralPath '$frontend'; npm run dev -- --host 127.0.0.1"
)

Start-Sleep -Seconds 3
Start-Process "http://127.0.0.1:5173"

Write-Host ""
Write-Host "知页已启动，浏览器会自动打开。" -ForegroundColor Green
Write-Host "关闭新开的「知页 · 后端」和「知页 · 前端」窗口即可停止服务。" -ForegroundColor Green
