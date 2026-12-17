# -*- mode: python ; coding: utf-8 -*-
"""猫头播放器主程序打包配置（onedir + 自带 mpv）。"""
import os
import sys

from PyInstaller.utils.hooks import collect_submodules

SPEC_DIR = os.path.dirname(os.path.abspath(SPEC))
ROOT = os.path.dirname(SPEC_DIR)
PYLIBS = os.path.join(ROOT, '.pylibs')
YTD = os.path.join(ROOT, 'yt-dlp')
ENTRY = os.path.join(ROOT, 'catplayer', 'main.py')
ICON = os.path.join(SPEC_DIR, 'app.ico')

# 让 collect_submodules 能在 spec 里真正 import 到这两个第三方目录
for _p in (PYLIBS, YTD):
    if _p not in sys.path:
        sys.path.insert(0, _p)

hidden = []
hidden += collect_submodules('yt_dlp')
hidden += collect_submodules('websocket')
hidden += ['pagetools', 'dy_probe', 'youku_probe', 'plugins', 'plugin_ctx', 'sniff', 'search']

# 内置插件目录必须随包带过去：用户插件在 %LOCALAPPDATA%\CatPlayer\plugins，
# 内置的这几个（抖音/快手/优酷/B站/yt-dlp 兜底）是产品自带的
PLUGINS_BUILTIN = os.path.join(ROOT, 'catplayer', 'plugins_builtin')
datas = [(PLUGINS_BUILTIN, 'plugins_builtin')]

excludes = [
    'tkinter', 'unittest', 'pydoc', 'pdb', 'PIL', 'numpy', 'setuptools', 'pip',
    'PySide6.QtWebEngineCore', 'PySide6.QtWebEngineWidgets', 'PySide6.QtWebEngineQuick',
    'PySide6.QtQuick', 'PySide6.QtQuick3D', 'PySide6.QtQml', 'PySide6.QtQuickWidgets',
    'PySide6.QtMultimedia', 'PySide6.QtMultimediaWidgets', 'PySide6.Qt3DCore',
    'PySide6.Qt3DRender', 'PySide6.QtCharts', 'PySide6.QtDataVisualization',
    'PySide6.QtDesigner', 'PySide6.QtHelp', 'PySide6.QtTest', 'PySide6.QtBluetooth',
    'PySide6.QtPositioning', 'PySide6.QtSql', 'PySide6.QtOpenGLFunctions', 'PySide6.QtPdf',
]

a = Analysis(
    [ENTRY],
    pathex=[ROOT, PYLIBS, YTD, os.path.join(ROOT, 'catplayer')],
    binaries=[],
    datas=datas,
    hiddenimports=hidden,
    hookspath=[SPEC_DIR],
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='CatPlayer',
    debug=False,
    strip=False,
    upx=False,
    console=False,
    icon=ICON,
    version=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name='CatPlayer',
)