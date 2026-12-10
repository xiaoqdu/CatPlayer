# 一键构建：主程序 -> payload.zip -> 两个安装包
# 用法：pwsh -File packaging\build.ps1
$ErrorActionPreference = 'Stop'
$ROOT = Split-Path -Parent $PSScriptRoot
Set-Location $ROOT

# 找 Python：环境变量 CATPLAYER_PY > packaging\.python_path（本地私有，不入库）
# > 项目 .venv > PATH 里的 python
$PY = $env:CATPLAYER_PY
if (-not $PY -and (Test-Path (Join-Path $PSScriptRoot '.python_path'))) {
    $PY = (Get-Content (Join-Path $PSScriptRoot '.python_path') -Raw).Trim()
}
if (-not $PY -and (Test-Path (Join-Path $ROOT '.venv\Scripts\python.exe'))) {
    $PY = Join-Path $ROOT '.venv\Scripts\python.exe'
}
if (-not $PY) {
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd) { $PY = $cmd.Source }
}
if (-not $PY -or -not (Test-Path $PY)) {
    throw "找不到 python.exe：请设置环境变量 CATPLAYER_PY，或把路径写进 packaging\.python_path"
}
$DIST = Join-Path $ROOT 'dist'
$APP = Join-Path $DIST 'CatPlayer'
$PKG = Join-Path $ROOT 'packaging'
$OUT = Join-Path $DIST 'installer'
$WORK = Join-Path $ROOT 'build'

function Step($t) { Write-Host "`n=== $t ===" -ForegroundColor Cyan }

Step '1/6 生成图标'
& $PY (Join-Path $PKG 'make_icon.py')

Step '2/6 PyInstaller 打包主程序'
& $PY -m PyInstaller (Join-Path $PKG 'app.spec') --noconfirm --distpath $DIST --workpath (Join-Path $WORK 'pyi') | Out-Null
if (-not (Test-Path (Join-Path $APP 'CatPlayer.exe'))) { throw '主程序打包失败' }

Step '3/6 塞入 mpv、图标、插件源码'
$mpv = Join-Path $APP 'mpv'
New-Item -ItemType Directory -Force -Path $mpv | Out-Null
Copy-Item 'C:\Program Files\MPV Player\mpv.exe' $mpv -Force
Copy-Item 'C:\Program Files\MPV Player\mpv.com' $mpv -Force
Copy-Item 'C:\Program Files\MPV Player\d3dcompiler_43.dll' $mpv -Force
Copy-Item (Join-Path $PKG 'app.ico') $APP -Force
$extDst = Join-Path $APP 'extension'
if (Test-Path $extDst) { Remove-Item $extDst -Recurse -Force }
Copy-Item (Join-Path $ROOT 'catplayer\extension') $extDst -Recurse -Force

Step '4/6 打包 payload.zip'
$payDir = Join-Path $WORK 'payload'
if (Test-Path $payDir) { Remove-Item $payDir -Recurse -Force }
New-Item -ItemType Directory -Force -Path $payDir | Out-Null
Copy-Item (Join-Path $APP '*') $payDir -Recurse -Force
New-Item -ItemType Directory -Force -Path (Join-Path $payDir 'initial') | Out-Null
Copy-Item (Join-Path $ROOT 'catplayer\playlist.json') (Join-Path $payDir 'initial\playlist.json') -Force
Copy-Item (Join-Path $PKG 'app.ico') $payDir -Force
$zip = Join-Path $PKG 'payload.zip'
if (Test-Path $zip) { Remove-Item $zip -Force }
Compress-Archive -Path (Join-Path $payDir '*') -DestinationPath $zip -CompressionLevel Optimal
"payload.zip: {0:N1} MB" -f ((Get-Item $zip).Length / 1MB) | Write-Host

Step '5/6 打包 主程序安装包'
& $PY -m PyInstaller (Join-Path $PKG 'installer_app.py') --onefile --windowed --noconfirm `
    --name CatPlayerSetup --icon (Join-Path $PKG 'app.ico') `
    --distpath $OUT --workpath (Join-Path $WORK 'pyi_setup') --specpath $WORK `
    --paths (Join-Path $ROOT '.pylibs') --exclude-module tkinter `
    --add-data "$zip;." --add-data "$(Join-Path $PKG 'app.ico');." `
    --add-data "$(Join-Path $ROOT 'catplayer\playlist.json');initial" | Out-Null

Step '6/6 打包 插件安装包'
& $PY -m PyInstaller (Join-Path $PKG 'installer_ext.py') --onefile --windowed --noconfirm `
    --name CatPlayerExtensionSetup --icon (Join-Path $PKG 'app.ico') `
    --distpath $OUT --workpath (Join-Path $WORK 'pyi_ext') --specpath $WORK `
    --paths (Join-Path $ROOT '.pylibs') --exclude-module tkinter `
    --add-data "$(Join-Path $ROOT 'catplayer\extension');extension" `
    --add-data "$(Join-Path $PKG 'app.ico');." | Out-Null

Write-Host "`n=== 产物 ===" -ForegroundColor Green
Get-ChildItem $OUT -Filter *.exe | ForEach-Object { "{0}  {1:N1} MB" -f $_.Name, ($_.Length / 1MB) }
