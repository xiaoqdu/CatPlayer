"""浏览器插件一键安装包（Chrome / Edge，PySide6 界面，打包成单个 exe）。

Chrome 137 起移除了 --load-extension 与注册表侧载 crx 的口子，非商店扩展只能由用户在
扩展管理页亲手「加载已解压的扩展程序」。所以这个包把能自动的做满：
  解压到固定目录 → 打开浏览器扩展页 → 在资源管理器里定位目录 → 事后检测是否装好

用法：
    CatPlayerExtensionSetup.exe             # 图形界面
    CatPlayerExtensionSetup.exe --silent    # 只解压 + 打开页面（自动化验证用）
"""
import json
import os
import shutil
import subprocess
import sys

CREATE_NO_WINDOW = 0x08000000 if os.name == 'nt' else 0

DISPLAY = '猫猫播放器浏览器插件'
VERSION = '1.3.1'
EXT_NAME_HINT = '猫猫播放器'

ARGS = list(sys.argv[1:])
SILENT = '--silent' in ARGS

FUR = '#F6A759'
BOARD = '#FFE6BE'
BOARD_DK = '#E7BC85'
TEXT = '#7B3F1C'


def resource(name):
    base = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, name)


def target_dir():
    base = os.environ.get('LOCALAPPDATA') or os.path.expanduser('~')
    return os.path.join(base, 'CatPlayer', 'Extension')


def browsers():
    out = []
    local = os.environ.get('LOCALAPPDATA', '')
    pf = os.environ.get('ProgramFiles', r'C:\Program Files')
    pf86 = os.environ.get('ProgramFiles(x86)', r'C:\Program Files (x86)')
    cands = [
        ('Chrome', [os.path.join(pf, r'Google\Chrome\Application\chrome.exe'),
                    os.path.join(pf86, r'Google\Chrome\Application\chrome.exe'),
                    os.path.join(local, r'Google\Chrome\Application\chrome.exe')],
         'chrome://extensions/', os.path.join(local, r'Google\Chrome\User Data')),
        ('Edge', [os.path.join(pf86, r'Microsoft\Edge\Application\msedge.exe'),
                  os.path.join(pf, r'Microsoft\Edge\Application\msedge.exe')],
         'edge://extensions/', os.path.join(local, r'Microsoft\Edge\User Data')),
    ]
    for name, paths, url, udd in cands:
        for p in paths:
            if os.path.isfile(p):
                out.append((name, p, url, udd))
                break
    return out


def install_files():
    src = resource('extension')
    if not os.path.isdir(src):
        src = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..',
                           'catplayer', 'extension')
    dst = target_dir()
    if os.path.isdir(dst):
        shutil.rmtree(dst, ignore_errors=True)
    shutil.copytree(src, dst)
    return dst


def open_ext_page(br):
    name, exe, url, _ = br
    try:
        subprocess.Popen([exe, url], close_fds=True, creationflags=CREATE_NO_WINDOW)
        return True
    except Exception:
        return False


def open_folder(path):
    try:
        subprocess.Popen(['explorer', '/select,', os.path.join(path, 'manifest.json')],
                         creationflags=CREATE_NO_WINDOW)
        return True
    except Exception:
        try:
            os.startfile(path)
            return True
        except Exception:
            return False


def detect(br):
    """读浏览器的扩展配置，看这个插件是不是已经加载并启用了。

    这里有个坑值得记下来：用户从扩展页「加载已解压的扩展程序」装进来的插件，
    记录落在 **Secure Preferences** 的 extensions.settings 里，而且这一条
    **不带 manifest 字段、也没有 state 字段**（只有 location=8、path、
    service_worker_registration_info.version）。早期版本靠 manifest.name 去认，
    所以永远认不出来——「检测一下」对真实安装 100% 失效。
    现在改成三路认亲：path 等于本程序的扩展目录 / manifest 名字带提示 / 版本记录存在。
    """
    name, exe, url, udd = br
    want = os.path.normcase(os.path.normpath(target_dir()))
    found = []
    seen = set()
    profs = ['Default']
    try:
        for d in os.listdir(udd):
            if d.startswith('Profile'):
                profs.append(d)
    except Exception:
        pass
    for prof in profs:
        for fn in ('Preferences', 'Secure Preferences'):
            p = os.path.join(udd, prof, fn)
            if not os.path.isfile(p):
                continue
            try:
                with open(p, 'r', encoding='utf-8', errors='ignore') as f:
                    d = json.load(f)
            except Exception:
                continue
            settings = ((d.get('extensions') or {}).get('settings') or {})
            for eid, info in settings.items():
                if eid in seen:
                    continue
                mf = (info.get('manifest') or {})
                nm = str(mf.get('name') or '')
                ep = str(info.get('path') or '')
                ver = str(((info.get('service_worker_registration_info') or {}).get('version'))
                          or mf.get('version') or '')
                same_dir = bool(ep) and os.path.normcase(os.path.normpath(ep)) == want
                if not (same_dir or EXT_NAME_HINT in nm
                        or ('CatPlayer' in ep and 'Extension' in ep)):
                    continue
                # 没有 state 字段时，用 disable_reasons 判断是否被停用
                reasons = info.get('disable_reasons')
                if isinstance(info.get('state'), int):
                    enabled = int(info['state']) == 1
                else:
                    enabled = not (reasons if isinstance(reasons, list) else [])
                seen.add(eid)
                found.append((eid, nm or ver or '猫猫播放器插件', 1 if enabled else 0,
                              ep, ver))
    return found


def run_silent():
    dst = install_files()
    print('扩展已复制到:', dst, flush=True)
    brs = browsers()
    print('检测到浏览器:', [b[0] for b in brs] or '无', flush=True)
    for br in brs:
        open_ext_page(br)
    open_folder(dst)
    print('请在扩展页打开「开发者模式」→「加载已解压的扩展程序」→ 选择上面的目录', flush=True)


STEPS = ('这个程序会自动做完这些事：\n'
         '  1) 把插件解压到下面这个目录\n'
         '  2) 打开 Chrome / Edge 的扩展管理页\n'
         '  3) 在资源管理器里定位到插件目录\n\n'
         '浏览器从 137 版开始不允许程序替用户装扩展，所以最后两步要你亲手点：\n'
         '  ① 扩展页右上角打开「开发者模式」\n'
         '  ② 点「加载已解压的扩展程序」，选中上面那个目录\n\n'
         '装好后回来点「检测一下」，能读到插件就说明成了。')


def run_gui():
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import (QApplication, QHBoxLayout, QLabel, QMessageBox,
                                   QPlainTextEdit, QPushButton, QVBoxLayout, QWidget)

    app = QApplication.instance() or QApplication(sys.argv)
    w = QWidget()
    w.setWindowTitle(f'{DISPLAY} · 安装')
    w.setFixedSize(620, 470)
    w.setStyleSheet(f'''
        QWidget {{ background: {BOARD}; font-family: "Microsoft YaHei UI"; color: {TEXT}; }}
        QLabel#t {{ font-size: 20px; font-weight: bold; }}
        QLabel#s {{ font-size: 11px; color: #9A6B3F; }}
        QPlainTextEdit {{ background: #FFF7EA; border: 1.6px solid {BOARD_DK}; border-radius: 10px;
                          padding: 8px; font-size: 12px; }}
        QPushButton {{ background: #FFF7EA; border: 1.6px solid {BOARD_DK}; border-radius: 9px;
                       padding: 8px 14px; font-size: 12px; }}
        QPushButton#main {{ background: {FUR}; border: none; color: #4A2408;
                            font-size: 14px; font-weight: bold; padding: 11px 26px; }}
        QPushButton:hover {{ background: #FFB86B; }}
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
    s = QLabel(f'版本 {VERSION} · Chrome / Edge 通用 · 装好后在网页上点浏览器右上角的猫头就能加链接')
    s.setObjectName('s')
    lay.addWidget(s)

    info = QLabel('安装位置：' + target_dir())
    info.setWordWrap(True)
    info.setStyleSheet('font-size: 11px; color: #9A6B3F;')
    lay.addWidget(info)

    box = QPlainTextEdit()
    box.setPlainText(STEPS)
    box.setReadOnly(True)
    lay.addWidget(box, 1)

    row = QHBoxLayout()
    open_dir = QPushButton('打开插件目录')
    check_btn = QPushButton('检测一下')
    check_btn.setEnabled(False)
    go = QPushButton('一键安装')
    go.setObjectName('main')
    row.addWidget(open_dir)
    row.addStretch(1)
    row.addWidget(check_btn)
    row.addWidget(go)
    lay.addLayout(row)

    def do_check():
        brs = browsers()
        got = []
        for br in brs:
            hits = detect(br)
            if hits:
                eid, nm, en, path, ver = hits[0]
                state_txt = '已启用' if en else '被停用了（在扩展页点一下开关）'
                got.append(f'{br[0]}：已装 · {state_txt} · 版本 {ver or "未知"} · ID {eid[:8]}…')
        if got:
            box.setPlainText('检测结果：\n' + '\n'.join(got) +
                             '\n\n插件已在浏览器里启用。打开任意视频页，点右上角猫头图标或按 Alt+Shift+A 试试。')
        else:
            box.setPlainText('还没检测到插件。\n\n常见原因：\n'
                             '· 开发者模式没打开\n'
                             '· 选目录时选错了一层（要选到含 manifest.json 的那一层）\n'
                             '· 装完没刷新扩展页（点扩展页的刷新箭头）\n'
                             '· 装完没重启浏览器（加载解压扩展要重启才会写进配置）\n\n'
                             '插件不是必须的：猫猫播放器本身右键「手动输入链接」也能加，插件只是省事。')

    def do_install():
        go.setEnabled(False)
        go.setText('安装中…')
        try:
            dst = install_files()
            brs = browsers()
            opened = [b[0] for b in brs if open_ext_page(b)]
            open_folder(dst)
            lines = [f'插件已解压到：\n{dst}\n']
            if opened:
                lines.append('已打开扩展管理页：' + '、'.join(opened))
            else:
                lines.append('没找到 Chrome / Edge，装好浏览器后手动打开 chrome://extensions')
            lines += ['', '接下来两步：', '① 扩展页右上角打开「开发者模式」',
                      '② 点「加载已解压的扩展程序」，选中上面的目录', '',
                      '弄完点右下角「检测一下」。']
            box.setPlainText('\n'.join(lines))
            check_btn.setEnabled(True)
        except Exception as e:
            box.setPlainText(f'安装失败：{type(e).__name__}: {e}')
            QMessageBox.warning(w, '安装失败', f'{type(e).__name__}: {e}')
        go.setEnabled(True)
        go.setText('重新安装')

    go.clicked.connect(do_install)
    check_btn.clicked.connect(do_check)
    open_dir.clicked.connect(lambda: open_folder(target_dir()))

    w.show()
    return app.exec()


def main():
    if SILENT:
        run_silent()
        return 0
    return run_gui()


if __name__ == '__main__':
    sys.exit(main() or 0)