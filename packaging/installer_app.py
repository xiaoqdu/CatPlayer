"""猫头播放器安装程序（PySide6 界面，打包成单个 CatPlayerSetup.exe）。

为什么不用 Inno/NSIS：这台机器上没有这两个工具链；自己写安装器能把
「关闭旧进程 / 保留用户歌单 / 写卸载项 / 建快捷方式」做成显式步骤，也方便自动化验证。

用法：
    CatPlayerSetup.exe                  # 图形界面安装
    CatPlayerSetup.exe --silent         # 静默安装到默认目录并启动
    CatPlayerSetup.exe --dir=D:\\x      # 指定安装目录
    CatPlayerSetup.exe --no-launch
"""
import os
import shutil
import subprocess
import sys
import time
import zipfile

# 打包成无控制台程序后，每次调 taskkill / powershell 都会闪一个 DOS 黑窗；
# CREATE_NO_WINDOW 让子进程完全不带控制台。
CREATE_NO_WINDOW = 0x08000000 if os.name == 'nt' else 0

APP_EXE = 'CatPlayer.exe'
APP_NAME = 'CatPlayer'
DISPLAY = '猫头播放器'
VERSION = '1.2.1'
REG_UNINST = r'Software\Microsoft\Windows\CurrentVersion\Uninstall\CatPlayer'

ARGS = list(sys.argv[1:])
SILENT = '--silent' in ARGS
NO_LAUNCH = '--no-launch' in ARGS
DIR_ARG = ''
for a in ARGS:
    if a.startswith('--dir='):
        DIR_ARG = a.split('=', 1)[1].strip('"')

FUR = '#F6A759'
BOARD = '#FFE6BE'
BOARD_DK = '#E7BC85'
TEXT = '#7B3F1C'
LINE = '#8A4A22'


def resource(name):
    base = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, name)


def default_dir():
    base = os.environ.get('LOCALAPPDATA') or os.path.expanduser('~')
    return os.path.join(base, 'Programs', APP_NAME)


def data_dir():
    base = os.environ.get('LOCALAPPDATA') or os.path.expanduser('~')
    return os.path.join(base, APP_NAME)


def kill_running():
    try:
        subprocess.run(['taskkill', '/F', '/IM', APP_EXE],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       creationflags=CREATE_NO_WINDOW, timeout=15)
    except Exception:
        pass
    time.sleep(0.6)


def make_shortcut(lnk_path, target, icon=None):
    icon = icon or target
    ps = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut('%s');"
          "$s.TargetPath='%s';$s.WorkingDirectory='%s';$s.IconLocation='%s,0';$s.Save()"
          % (lnk_path, target, os.path.dirname(target), icon))
    try:
        subprocess.run(['powershell', '-NoProfile', '-NonInteractive', '-Command', ps],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       creationflags=CREATE_NO_WINDOW, timeout=40)
        return True
    except Exception:
        return False


def shortcut_paths():
    out = []
    desk = os.path.join(os.path.expanduser('~'), 'Desktop')
    if os.path.isdir(desk):
        out.append(os.path.join(desk, DISPLAY + '.lnk'))
    start = os.path.join(os.environ.get('APPDATA', ''), 'Microsoft', 'Windows',
                         'Start Menu', 'Programs')
    if os.path.isdir(start):
        out.append(os.path.join(start, DISPLAY + '.lnk'))
    return out


UNINSTALL_VBS = r'''On Error Resume Next
' 猫头播放器卸载脚本：由 wscript 跑，全程无控制台窗口
' 注意：下面这一大段是 Python 原始字符串，反斜杠只能写单个。
' 早先写成两个反斜杠时，reg.exe 收到 HKCU\\Software\\...，认不出来直接失败，
' 而 On Error Resume Next 把错误吞掉了，于是卸载完卸载项和自启项都还留着。
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
sh.Run "cmd /c taskkill /F /IM CatPlayer.exe", 0, True
WScript.Sleep 1500
desk = sh.SpecialFolders("Desktop")
If fso.FileExists(desk & "\猫头播放器.lnk") Then fso.DeleteFile desk & "\猫头播放器.lnk", True
sm = sh.SpecialFolders("StartMenu") & "\Programs\猫头播放器.lnk"
If fso.FileExists(sm) Then fso.DeleteFile sm, True
sh.Run "reg delete ""HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\CatPlayer"" /f", 0, True
sh.Run "reg delete ""HKCU\Software\Microsoft\Windows\CurrentVersion\Run"" /v CatPlayer /f", 0, True
dir = fso.GetParentFolderName(WScript.ScriptFullName)
sh.Run "cmd /c rmdir /S /Q """ & dir & """", 0, False
'''


def write_uninstaller(target):
    """卸载脚本用 VBS 而不是 bat：wscript 跑起来不带任何控制台窗口。"""
    path = os.path.join(target, 'uninstall.vbs')
    try:
        with open(path, 'w', encoding='gbk', errors='replace') as f:
            f.write(UNINSTALL_VBS)
        return path
    except Exception:
        return ''


def register_uninstall(target, size_kb):
    import winreg
    try:
        key = winreg.CreateKey(winreg.HKEY_CURRENT_USER, REG_UNINST)
        exe = os.path.join(target, APP_EXE)
        vals = {
            'DisplayName': f'{DISPLAY} {VERSION}',
            'DisplayIcon': exe,
            'DisplayVersion': VERSION,
            'Publisher': 'CatPlayer',
            'InstallLocation': target,
            'UninstallString': 'wscript.exe //nologo "%s"' % os.path.join(target, 'uninstall.vbs'),
            'NoModify': 1,
            'NoRepair': 1,
            'EstimatedSize': int(size_kb),
        }
        for k, v in vals.items():
            if isinstance(v, int):
                winreg.SetValueEx(key, k, 0, winreg.REG_DWORD, v)
            else:
                winreg.SetValueEx(key, k, 0, winreg.REG_SZ, v)
        winreg.CloseKey(key)
        return True
    except Exception:
        return False


def extract(target, progress=None):
    zpath = resource('payload.zip')
    with zipfile.ZipFile(zpath) as z:
        names = z.namelist()
        total = len(names) or 1
        for i, n in enumerate(names):
            z.extract(n, target)
            if progress and i % 60 == 0:
                progress(i / total * 0.85)
    return len(names)


def seed_data():
    """首次安装才放示例歌单，别覆盖用户已经在用的数据。"""
    try:
        dd = data_dir()
        os.makedirs(dd, exist_ok=True)
        src = resource(os.path.join('initial', 'playlist.json'))
        dst = os.path.join(dd, 'playlist.json')
        if os.path.isfile(src) and not os.path.isfile(dst):
            shutil.copy2(src, dst)
    except Exception:
        pass


def install(target, progress=None, log=None):
    say = log or (lambda s: None)
    say('检查并关闭正在运行的旧版本…')
    kill_running()
    os.makedirs(target, exist_ok=True)
    say('解压程序文件（约 100 MB，稍等）…')
    n = extract(target, progress)
    say(f'解压完成，共 {n} 个文件')
    if progress:
        progress(0.90)
    say('准备默认歌单…')
    seed_data()
    exe = os.path.join(target, APP_EXE)
    say('创建桌面与开始菜单快捷方式…')
    for lnk in shortcut_paths():
        make_shortcut(lnk, exe, os.path.join(target, 'app.ico'))
    if progress:
        progress(0.94)
    say('登记到「应用和功能」（可正常卸载）…')
    write_uninstaller(target)
    size = 0
    for root, dirs, files in os.walk(target):
        for f in files:
            try:
                size += os.path.getsize(os.path.join(root, f))
            except Exception:
                pass
    register_uninstall(target, size // 1024)
    if progress:
        progress(1.0)
    say('安装完成')
    return exe


def run_gui():
    from PySide6.QtCore import Qt, QThread, Signal
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import (QApplication, QCheckBox, QFileDialog, QHBoxLayout,
                                   QLabel, QLineEdit, QMessageBox, QProgressBar,
                                   QPushButton, QVBoxLayout, QWidget)

    class Worker(QThread):
        prog = Signal(float)
        msg = Signal(str)
        done = Signal(bool, str)

        def __init__(self, target):
            super().__init__()
            self.target = target

        def run(self):
            try:
                exe = install(self.target, self.prog.emit, self.msg.emit)
                self.done.emit(True, exe)
            except Exception as e:
                self.done.emit(False, f'{type(e).__name__}: {e}')

    app = QApplication.instance() or QApplication(sys.argv)
    w = QWidget()
    w.setWindowTitle(f'{DISPLAY} 安装程序')
    w.setFixedSize(600, 340)
    w.setStyleSheet(f'''
        QWidget {{ background: {BOARD}; font-family: "Microsoft YaHei UI"; color: {TEXT}; }}
        QLabel#t {{ font-size: 22px; font-weight: bold; }}
        QLabel#s {{ font-size: 11px; color: #9A6B3F; }}
        QLineEdit {{ background: #FFF7EA; border: 1.6px solid {BOARD_DK};
                     border-radius: 8px; padding: 6px 8px; font-family: Consolas; font-size: 11px; }}
        QPushButton {{ background: #FFF7EA; border: 1.6px solid {BOARD_DK}; border-radius: 9px;
                       padding: 7px 14px; font-size: 12px; }}
        QPushButton#main {{ background: {FUR}; border: none; color: #4A2408;
                            font-size: 14px; font-weight: bold; padding: 10px 26px; }}
        QPushButton:hover {{ background: #FFB86B; }}
        QProgressBar {{ background: #FFF7EA; border: 1.6px solid {BOARD_DK}; border-radius: 8px;
                        height: 16px; text-align: center; font-size: 10px; }}
        QProgressBar::chunk {{ background: {FUR}; border-radius: 6px; }}
    ''')
    try:
        w.setWindowIcon(QIcon(resource('app.ico')))
    except Exception:
        pass

    lay = QVBoxLayout(w)
    lay.setContentsMargins(22, 18, 22, 16)
    lay.setSpacing(10)

    t = QLabel(DISPLAY)
    t.setObjectName('t')
    lay.addWidget(t)
    s = QLabel(f'版本 {VERSION} · 桌面常驻的猫形播放器，自带 mpv 与解析引擎，装完即可用')
    s.setObjectName('s')
    lay.addWidget(s)

    row = QHBoxLayout()
    row.addWidget(QLabel('安装目录'))
    path = QLineEdit(DIR_ARG or default_dir())
    row.addWidget(path, 1)
    browse = QPushButton('浏览…')
    row.addWidget(browse)
    lay.addLayout(row)

    bar = QProgressBar()
    bar.setRange(0, 1000)
    bar.setValue(0)
    lay.addWidget(bar)

    status = QLabel('点「开始安装」，装好后桌面会多一只猫。')
    status.setWordWrap(True)
    lay.addWidget(status)

    launch = QCheckBox('安装完成后立刻启动')
    launch.setChecked(not NO_LAUNCH)
    lay.addWidget(launch)
    lay.addStretch(1)

    row2 = QHBoxLayout()
    row2.addStretch(1)
    quit_btn = QPushButton('退出')
    go_btn = QPushButton('开始安装')
    go_btn.setObjectName('main')
    row2.addWidget(quit_btn)
    row2.addWidget(go_btn)
    lay.addLayout(row2)

    def pick():
        d = QFileDialog.getExistingDirectory(w, '选择安装目录', path.text())
        if d:
            path.setText(d.replace('/', '\\'))

    browse.clicked.connect(pick)
    quit_btn.clicked.connect(w.close)

    state = {'worker': None}

    def on_prog(v):
        bar.setValue(int(v * 1000))

    def on_msg(m):
        status.setText(m)

    def on_done(ok, info):
        go_btn.setEnabled(True)
        go_btn.setText('完成关闭')
        try:
            go_btn.clicked.disconnect()
        except Exception:
            pass
        go_btn.clicked.connect(w.close)
        if ok:
            bar.setValue(1000)
            status.setText(f'装好了：{info}\n桌面和开始菜单里都有「{DISPLAY}」；以后想删，在「设置 → 应用」里卸载。')
            if launch.isChecked():
                subprocess.Popen([info], cwd=os.path.dirname(info), creationflags=CREATE_NO_WINDOW)
        else:
            status.setText('安装失败：' + info)
            QMessageBox.warning(w, '安装失败', info)

    def go():
        target = path.text().strip().rstrip('\\')
        if len(target) < 4:
            QMessageBox.warning(w, '目录不合法', '请选一个有效的安装目录。')
            return
        go_btn.setEnabled(False)
        go_btn.setText('安装中…')
        status.setText('开始安装…')
        wk = Worker(target)
        wk.prog.connect(on_prog)
        wk.msg.connect(on_msg)
        wk.done.connect(on_done)
        state['worker'] = wk
        wk.start()

    go_btn.clicked.connect(go)
    w.show()
    return app.exec()


def main():
    if SILENT:
        target = DIR_ARG or default_dir()
        exe = install(target, None, lambda s: print(s, flush=True))
        if not NO_LAUNCH:
            subprocess.Popen([exe], cwd=target, creationflags=CREATE_NO_WINDOW)
        return 0
    return run_gui()


if __name__ == '__main__':
    sys.exit(main() or 0)