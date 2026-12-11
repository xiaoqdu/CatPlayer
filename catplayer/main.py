"""桌面猫头播放器 v4 —— 平面卡通矢量版（含身体 + 文字牌）。

造型参考招财猫：大头张嘴（嘴是播放器画面）、小身子、前爪抱一块牌子，
牌子上可以显示文字（默认跟随当前播放标题，也可自定义）。

层次：
    主窗口 CatPlayer —— 透明置顶，只放嘴部画面区（mpv --wid 嵌入）
    皮肤层 CatSkin   —— 矢量绘制猫 + 牌子文字 + 嘴部镂空，鼠标穿透
"""
import math
import os
import re
import subprocess
import sys
import time

__version__ = '1.1.1'
APP_NAME = 'CatPlayer'

FROZEN = bool(getattr(sys, 'frozen', False))
if FROZEN:
    # 装好之后：程序在安装目录（自带 mpv、插件），可写数据放 LOCALAPPDATA
    BASE = os.path.dirname(os.path.abspath(sys.executable))
    DATA = os.path.join(os.environ.get('LOCALAPPDATA') or BASE, 'CatPlayer')
else:
    BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    DATA = os.path.join(BASE, 'catplayer')
try:
    os.makedirs(DATA, exist_ok=True)
except Exception:
    pass
sys.path.insert(0, os.path.join(BASE, '.pylibs'))
sys.path.insert(0, os.path.join(BASE, 'yt-dlp'))

import yt_dlp  # noqa: E402

# pythonw 下没有控制台，stdout/stderr 可能是 None，直接 print 会抛异常（插件请求会因此断连）
if sys.stdout is None:
    sys.stdout = open(os.devnull, 'w')
if sys.stderr is None:
    sys.stderr = open(os.devnull, 'w')

# pythonw 下 stdout 是块缓冲，日志会攒着不落盘，改成逐行
try:
    sys.stdout.reconfigure(line_buffering=True)
    sys.stderr.reconfigure(line_buffering=True)
except Exception:
    pass

# 可切换外观：收录机 / 电视机 / 猫本体（cat 的绘制仍留在这个文件里）
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import skins  # noqa: E402
from skins import SKIN_LABELS, SKIN_ORDER, judge_skin, load_rules, make_skin  # noqa: E402
from PySide6.QtCore import (QEvent, QObject, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer,  # noqa: E402
                            QThread, Signal)
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QImage, QLinearGradient,  # noqa: E402
                           QPainter, QPainterPath, QPen, QPixmap, QPolygonF)
from PySide6.QtWidgets import (QApplication, QCheckBox, QDialog, QInputDialog, QLabel,  # noqa: E402
                               QListWidget, QListWidgetItem, QMenu, QPushButton, QToolTip,
                               QStyledItemDelegate, QStyle, QStyleOptionViewItem,
                               QSystemTrayIcon, QVBoxLayout, QWidget, QHBoxLayout)

def find_mpv():
    """找 mpv：先找安装目录自带的，再找本机装的，最后赌一把 PATH。"""
    cands = [os.path.join(BASE, 'mpv', 'mpv.exe'),
             os.path.join(BASE, 'mpv.exe'),
             r'C:\Program Files\MPV Player\mpv.exe',
             r'C:\Program Files (x86)\MPV Player\mpv.exe']
    for c in cands:
        if os.path.isfile(c):
            return c
    return 'mpv'


MPV = find_mpv()
W = 560
H = 780

LOG_PATH = os.path.join(DATA, 'app.log')


def log(msg):
    """pythonw 下 stdout 不可靠，关键事件单独落一个日志文件。"""
    try:
        import time as _t
        with open(LOG_PATH, 'a', encoding='utf-8') as f:
            f.write(f'[{_t.strftime("%H:%M:%S")}] {msg}\n')
    except Exception:
        pass

# 平面卡通配色
FUR = QColor('#F6A759')
CREAM = QColor('#FFF3E0')
EAR_IN = QColor('#F7B2B6')
NOSE = QColor('#EF7387')
EYE = QColor('#3A2822')
LINE = QColor('#8A4A22')
BLUSH = QColor('#F794A0')
MOUTH = QColor('#3B1C20')
TONGUE = QColor('#E97384')
BOARD = QColor('#FFE6BE')
BOARD_DK = QColor('#E7BC85')
GOLD = QColor('#F2C14E')
GOLD_DK = QColor('#C99A2E')
TEXT = QColor('#7B3F1C')

# 鼠标停在铃铛上时的说明文字
BELL_TIPS = {
    'hide': '隐藏猫猫（收进托盘）',
    'mute': '静音 / 取消静音',
    'bell': '打开歌单',
    'lips': '合上嘴 / 张开嘴',
    'settings': '打开设置',
}


def rounded_triangle(p1, p2, p3, r=9.0):
    path = QPainterPath()
    pts = [p1, p2, p3]
    for i in range(3):
        prev, cur, nxt = pts[i - 1], pts[i], pts[(i + 1) % 3]
        v1, v2 = prev - cur, nxt - cur
        l1, l2 = math.hypot(v1.x(), v1.y()), math.hypot(v2.x(), v2.y())
        a = cur + v1 * (min(r, l1 / 2) / l1)
        b = cur + v2 * (min(r, l2 / 2) / l2)
        if i == 0:
            path.moveTo(a)
        else:
            path.lineTo(a)
        path.quadTo(cur, b)
    path.closeSubpath()
    return path


def geometry(w, h):
    cx = w / 2.0
    head_cy, head_rx, head_ry = h * 0.320, w * 0.365, h * 0.245
    g = {}

    head = QPainterPath()
    head.addEllipse(QPointF(cx, head_cy), head_rx, head_ry)
    for dx in (-1, 1):
        c = QPainterPath()
        c.addEllipse(QPointF(cx + dx * w * 0.250, head_cy + h * 0.090), w * 0.152, w * 0.152)
        head = head.united(c)

    ear_l = rounded_triangle(
        QPointF(cx - w * 0.330, head_cy - head_ry * 0.42),
        QPointF(cx - w * 0.295, head_cy - head_ry * 1.22),
        QPointF(cx - w * 0.125, head_cy - head_ry * 0.72), 15)
    ear_r = rounded_triangle(
        QPointF(cx + w * 0.330, head_cy - head_ry * 0.42),
        QPointF(cx + w * 0.295, head_cy - head_ry * 1.22),
        QPointF(cx + w * 0.125, head_cy - head_ry * 0.72), 15)

    # 身体
    body = QPainterPath()
    body.addEllipse(QPointF(cx, h * 0.700), w * 0.255, h * 0.185)
    feet_l = QRectF(cx - w * 0.268, h * 0.845, w * 0.205, h * 0.085)
    feet_r = QRectF(cx + w * 0.063, h * 0.845, w * 0.205, h * 0.085)

    g['silhouette'] = head.united(ear_l).united(ear_r).united(body)
    g['ear_l'], g['ear_r'] = ear_l, ear_r
    g['ear_in_l'] = rounded_triangle(
        QPointF(cx - w * 0.285, head_cy - head_ry * 0.52),
        QPointF(cx - w * 0.268, head_cy - head_ry * 1.02),
        QPointF(cx - w * 0.175, head_cy - head_ry * 0.75), 9)
    g['ear_in_r'] = rounded_triangle(
        QPointF(cx + w * 0.285, head_cy - head_ry * 0.52),
        QPointF(cx + w * 0.268, head_cy - head_ry * 1.02),
        QPointF(cx + w * 0.175, head_cy - head_ry * 0.75), 9)

    g['head'] = head
    g['body'] = body
    g['feet_l'], g['feet_r'] = feet_l, feet_r
    g['belly'] = QRectF(cx - w * 0.175, h * 0.660, w * 0.350, h * 0.185)
    g['muzzle'] = QRectF(cx - w * 0.175, head_cy - h * 0.076, w * 0.350, h * 0.100)
    g['eye_l'] = QRectF(cx - w * 0.198, head_cy - h * 0.150, w * 0.104, w * 0.114)
    g['eye_r'] = QRectF(cx + w * 0.094, head_cy - h * 0.150, w * 0.104, w * 0.114)
    g['blush_l'] = QRectF(cx - w * 0.325, head_cy - h * 0.028, w * 0.100, w * 0.055)
    g['blush_r'] = QRectF(cx + w * 0.225, head_cy - h * 0.028, w * 0.100, w * 0.055)
    g['nose'] = QPointF(cx, head_cy - h * 0.042)
    # 16:9 的嘴（屏幕），下方一排大牙，每颗牙是一个按钮
    mw = w * 0.460
    mh = mw * 9.0 / 16.0
    g['mouth'] = QRectF(cx - mw / 2, head_cy + h * 0.020, mw, mh)
    g['mouth_radius'] = 14

    # 耳朵转动的支点（耳根）
    g['ear_base_l'] = QPointF(cx - w * 0.315, head_cy - head_ry * 0.46)
    g['ear_base_r'] = QPointF(cx + w * 0.315, head_cy - head_ry * 0.46)

    # 项圈绳：五只铃铛串在同一根绳上（正中是歌单，往两边依次排开）
    A = w * 0.270
    ny0 = g['mouth'].bottom() + 12
    ny1 = g['mouth'].bottom() + 32
    g['neck_l'] = QPointF(cx - A, ny0)
    g['neck_r'] = QPointF(cx + A, ny0)
    g['neck_ctrl'] = QPointF(cx, ny1)
    # 五只铃铛一样大：中心 + 左右各两只
    bw_ = w * 0.072
    rr_ = bw_ * 0.34
    step_ = w * 0.115
    for key, k in (('hide', -2), ('mute', -1), ('bell', 0), ('lips', 1), ('settings', 2)):
        bx_ = cx + k * step_
        t_ = (bx_ - (cx - A)) / (2 * A)             # 弧线上这一点的高度
        ry_ = ny0 + 2 * t_ * (1 - t_) * (ny1 - ny0)
        g[key] = QRectF(bx_ - bw_ / 2, ry_ + rr_ * 0.42, bw_, bw_)
    # 皇冠（坐在头顶）
    cy0 = head_cy - head_ry * 1.24
    crown = QPolygonF([
        QPointF(cx - w * 0.085, cy0 + h * 0.042),
        QPointF(cx - w * 0.085, cy0),
        QPointF(cx - w * 0.042, cy0 + h * 0.024),
        QPointF(cx, cy0 - h * 0.012),
        QPointF(cx + w * 0.042, cy0 + h * 0.024),
        QPointF(cx + w * 0.085, cy0),
        QPointF(cx + w * 0.085, cy0 + h * 0.042),
    ])
    g['crown'] = crown

    # 牌子（胸前，绘制时压在最前）+ 双手抱着牌子
    g['board'] = QRectF(cx - w * 0.230, h * 0.700, w * 0.460, h * 0.148)
    bp = g['board']
    g['paw_l'] = QRectF(bp.left() - w * 0.026, bp.top() + bp.height() * 0.40, w * 0.088, w * 0.082)
    g['paw_r'] = QRectF(bp.right() - w * 0.062, bp.top() + bp.height() * 0.40, w * 0.088, w * 0.082)
    g['arm_l'] = (QPointF(cx - w * 0.252, h * 0.720), g['paw_l'].center())
    g['arm_r'] = (QPointF(cx + w * 0.252, h * 0.720), g['paw_r'].center())
    return g


LANGS = ['zh-Hans', 'zh-CN', 'zh', 'zh-Hant', 'en', 'en-US']


def _ts(s):
    """把 00:01:02.500 / 01:02,500 转成秒。"""
    s = s.strip().replace(',', '.')
    parts = s.split(':')
    try:
        parts = [float(x) for x in parts]
    except ValueError:
        return None
    t = 0.0
    for p in parts:
        t = t * 60 + p
    return t


def _parse_vtt(data):
    cues, cur = [], None
    lines = data.splitlines()
    i = 0
    while i < len(lines):
        ln = lines[i].strip()
        if '-->' in ln:
            a, b = ln.split('-->')
            b = b.split(' ')[0]
            s, e = _ts(a), _ts(b)
            i += 1
            txt = []
            while i < len(lines) and lines[i].strip():
                t = lines[i].strip()
                if not t.startswith(('NOTE', 'STYLE')) and '<' in t:
                    t = __import__('re').sub(r'<[^>]+>', '', t)
                txt.append(t)
                i += 1
            body = ' '.join(x for x in txt if x)
            body = __import__('re').sub(r'\s+', ' ', body).strip()
            if s is not None and e is not None and body:
                if cues and cues[-1][2] == body:
                    cues[-1] = (cues[-1][0], e, body)
                else:
                    cues.append((s, e, body))
        i += 1
    return cues


def _parse_json3(data):
    import json as _json
    cues = []
    try:
        obj = _json.loads(data)
    except Exception:
        return cues
    for ev in obj.get('events') or []:
        segs = ev.get('segs') or []
        txt = ''.join(s.get('utf8', '') for s in segs).strip()
        txt = __import__('re').sub(r'\s+', ' ', txt)
        if not txt or txt.startswith('['):
            continue
        s = ev.get('tStartMs', 0) / 1000.0
        e = s + ev.get('dDurationMs', 2000) / 1000.0
        if cues and cues[-1][2] == txt:
            cues[-1] = (cues[-1][0], e, txt)
        else:
            cues.append((s, e, txt))
    return cues


def _parse_subs(sub):
    """sub: {'ext','url'|'data','http_headers'} -> [(start,end,text)]"""
    import urllib.request
    ext = (sub.get('ext') or '').lower()
    raw = sub.get('data')
    if not raw:
        url = sub.get('url')
        if not url:
            return []
        req = urllib.request.Request(url, headers=sub.get('http_headers') or {})
        with urllib.request.urlopen(req, timeout=20) as r:
            raw = r.read().decode('utf-8', 'ignore')
    if ext in ('json3', 'json'):
        return _parse_json3(raw)
    return _parse_vtt(raw)


class ResolveThread(QThread):
    done = Signal(dict, str)

    def __init__(self, url, ctx=None):
        super().__init__()
        self.url = url
        self.ctx = ctx or {}

    def _opts(self, headers, cookiefile):
        opts = {'quiet': True, 'no_warnings': True, 'format': 'bv*+ba/b',
                'noplaylist': True, 'skip_download': True, 'socket_timeout': 12,
                'writesubtitles': True, 'writeautomaticsub': True,
                'subtitleslangs': LANGS, 'logger': _QuietLogger()}
        if headers:
            opts['http_headers'] = headers
        if cookiefile:
            opts['cookiefile'] = cookiefile
        return opts

    def run(self):
        t0 = time.time()
        info = None
        last_err = ''
        if is_douyin(self.url):
            try:
                r = dy_resolve(self.url)
                info = {'id': r.get('id') or '', 'title': r.get('title') or '',
                        'duration': r.get('duration') or 0,
                        'url': r['url'], 'format_id': 'douyin-cdp',
                        'vcodec': 'h264', 'acodec': 'aac', 'protocol': 'https',
                        'ext': 'mp4', 'http_headers': {'Referer': r['referer'],
                                                       'User-Agent': r['ua']},
                        '_cat_cues': [], '_cat_label': '抖音 CDP 直链'}
                plog(kind='pstep', text='抖音直链已就绪，交给 mpv')
                self.done.emit(info, '')
            except Exception as e:
                msg = str(e)[:110] or type(e).__name__
                plog(kind='pstep', text=f'抖音取流失败：{msg}')
                self.done.emit({}, msg)
            return
        if is_kuaishou(self.url):
            try:
                r = ks_resolve(self.url)
                info = {'id': r.get('id') or '', 'title': r.get('title') or '',
                        'duration': r.get('duration') or 0,
                        'url': r['url'], 'format_id': 'kuaishou-web',
                        'vcodec': 'h264', 'acodec': 'aac', 'protocol': 'https',
                        'ext': 'mp4', 'http_headers': {'Referer': r['referer'],
                                                       'User-Agent': r['ua']},
                        '_cat_cues': [], '_cat_label': '快手直链'}
                plog(kind='pstep', text='快手直链已就绪，交给 mpv')
                self.done.emit(info, '')
            except Exception as e:
                msg = str(e)[:110] or type(e).__name__
                plog(kind='pstep', text=f'快手取流失败：{msg}')
                self.done.emit({}, msg)
            return
        attempts = resolve_attempts(self.url, self.ctx)
        for label, headers, cookiefile in attempts:
            plog(kind='pstep', text=f'尝试【{label}】解析')
            try:
                with yt_dlp.YoutubeDL(self._opts(headers, cookiefile)) as ydl:
                    info = ydl.extract_info(self.url, download=False)
                if info:
                    plog(kind='pstep', text=f'【{label}】成功，用时 {time.time() - t0:.1f}s')
                    self._hd = headers
                    self._cf = cookiefile
                    self._label = label
                    break
            except Exception as e:
                last_err = (str(e).replace('ERROR: ', '').strip() or type(e).__name__)[:110]
                plog(kind='pstep', text=f'【{label}】没成：{last_err}')
                info = None
                low = last_err.lower()
                # 这些是「链接本身不成立」，换匿名也一样，别白等三轮
                if ('unsupported url' in low or 'is not a valid url' in low
                        or 'no video formats' in low):
                    plog(kind='pstep', text='这个链接本身就取不到流，不再尝试其它方式')
                    break
        if not info:
            self.done.emit({}, last_err or '取不到播放流')
            return
        try:
            if info.get('_type') == 'playlist':
                n = len(info.get('entries') or [])
                plog(kind='pstep', text=f'链接是列表页，共 {n} 条，取第一条')
                info = next(iter(info.get('entries') or []), None)
            if not info:
                raise RuntimeError('解析结果为空')
            plog(kind='pstep', text=f'站点识别：{info.get("extractor_key") or info.get("extractor") or "未知"}')
            dur = info.get('duration')
            plog(kind='pstep', text='标题：' + str(info.get('title') or '（空）')[:46]
                                    + (f' · 时长 {int(dur // 60)}:{int(dur % 60):02d}' if dur else '')
                                    + (' · 直播' if info.get('is_live') else ''))
            fmts = info.get('formats') or []
            if fmts:
                plog(kind='pstep', text=f'站点给出 {len(fmts)} 条流，按 bv*+ba/b 规则挑选')
            cues = []
            subs = info.get('requested_subtitles') or {}
            order = [l for l in LANGS if l in subs] + [l for l in subs if l not in LANGS]
            for lang in order:
                try:
                    cues = _parse_subs(subs[lang])
                except Exception as e:
                    print('字幕读取失败', lang, e)
                    cues = []
                if cues:
                    print(f'字幕: {lang} 共 {len(cues)} 条')
                    plog(kind='pstep', text=f'字幕 {lang}：{len(cues)} 条（当歌词滚动用）')
                    break
            if not cues:
                plog(kind='pstep', text='没有可用字幕，牌子上显示标题')
            info['_cat_cues'] = cues
            info['_cat_label'] = getattr(self, '_label', '')
            self.done.emit(info, '')
        except Exception as e:
            plog(kind='pstep', text=f'解析抛错：{type(e).__name__}')
            self.done.emit({}, f'{type(e).__name__}: {e}')


class MouthArea(QWidget):
    def __init__(self, parent, rect, inflate=0):
        super().__init__(parent)
        self.setGeometry(rect)
        self.inflate = inflate
        self.mode = 'idle'
        self.phase = 0.0
        self.paused = False
        t = QTimer(self)
        t.timeout.connect(self.tick)
        t.start(45)

    def set_mode(self, mode):
        self.mode = mode
        self.update()

    def set_paused(self, paused):
        paused = bool(paused)
        if paused != self.paused:
            self.paused = paused
            self.update()

    def tick(self):
        if self.mode in ('audio', 'loading') and not self.paused:
            self.phase += 0.2
            self.update()

    def paintEvent(self, ev):
        if self.mode == 'video':
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width() - 2 * self.inflate, self.height() - 2 * self.inflate
        p.translate(self.inflate, self.inflate)
        if self.mode == 'loading':
            self.paint_loading(p, w, h)
            return
        hh = h * (0.55 + 0.3 * abs(math.sin(self.phase))) if self.mode == 'audio' else h * 0.86
        p.setPen(Qt.NoPen)
        p.setBrush(MOUTH)
        p.drawRoundedRect(QRectF(0, (h - hh) / 2, w, hh), 14, 14)
        if self.mode == 'audio':
            p.setBrush(TONGUE)
            p.drawRoundedRect(QRectF(w * 0.33, h / 2 + hh * 0.18, w * 0.34, hh * 0.3), 10, 10)

    def paint_loading(self, p, w, h):
        """加载中：嘴里一排跳动的音柱 + 一圈呼吸光，像在“清嗓子准备唱”。

        所有元素都收在窗口内部，并按圆角裁掉，避免顶到窗边露出直角。
        """
        full = QPainterPath()
        full.addRoundedRect(QRectF(0, 0, w, h), 14, 14)
        p.save()
        p.setClipPath(full)
        p.setPen(Qt.NoPen)
        p.setBrush(MOUTH)
        p.drawPath(full)

        # 呼吸光晕（内缩，别顶到边）
        glow = 0.10 + 0.10 * abs(math.sin(self.phase * 0.9))
        p.setBrush(QColor(242, 193, 78, int(glow * 255)))
        p.drawRoundedRect(QRectF(w * 0.12, h * 0.18, w * 0.76, h * 0.56), 10, 10)

        # 音柱：整体只占窗口高度的一半左右，宽度也收窄
        n = 5
        bw = w * 0.048
        gap = w * 0.026
        total = n * bw + (n - 1) * gap
        x0 = (w - total) / 2
        cy = h * 0.46                   # 音柱中线略偏上，给底部小点留位置
        for i in range(n):
            k = abs(math.sin(self.phase * 1.15 + i * 0.62))
            bh = h * (0.12 + 0.34 * k)  # 最高 0.46h，稳稳在窗口内
            x = x0 + i * (bw + gap)
            p.setBrush(QColor(246, 167, 89) if i % 2 == 0 else GOLD)
            p.drawRoundedRect(QRectF(x, cy - bh / 2, bw, bh), bw / 2, bw / 2)

        # 底部一排小点，节奏跑动的“加载进度”
        p.setBrush(QColor(255, 243, 224, 200))
        dot_y = h * 0.80
        for i in range(3):
            on = int(self.phase * 3) % 3 == i
            r = 2.0 if on else 1.4
            cx = w / 2 + (i - 1) * w * 0.040
            p.drawEllipse(QRectF(cx - r, dot_y - r, r * 2, r * 2))
        p.restore()


# 提示气泡尖角的高度（像素）
TAIL = 9


class CatSkin(QWidget):
    drag_to = Signal(object)      # 拖动：新的全局坐标
    dbl = Signal()
    ctx = Signal(object)          # 右键：全局坐标
    wheel = Signal(int)
    bell = Signal()               # 点击正中那只：打开歌单
    mute_toggled = Signal()       # 静音开关
    lips_toggled = Signal()       # 合上 / 张开嘴
    hide_clicked = Signal()       # 隐藏猫猫（收进托盘）
    settings_clicked = Signal()   # 打开设置
    skin_changed = Signal(str)    # 换肤：外层要跟着挪 mpv 画面区

    def __init__(self, size, scale=1.0, skin_key='cat'):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        # 所有几何都按基准尺寸 W×H 算，绘制时整体 scale，改缩放比只要改这里
        self.s = float(scale)
        self.resize(max(1, round(W * self.s)), max(1, round(H * self.s)))
        self.hover = 1.0
        # 外观：cat 走下面这一整套猫的绘制，其余皮肤交给 skins.py 的渲染器
        self.skin_key = 'cat'
        self.renderer = make_skin('cat', geometry)
        self.g = self.renderer.geometry(W, H)
        self.shadow = self._make_shadow()

        self.text = '平安喜乐'
        self.cues = []          # [(start, end, text)] 字幕 / 歌词
        self.cue_idx = -1
        self.mouth_mode = 'idle'
        self.font = QFont('Microsoft YaHei UI')
        self.font.setBold(True)
        self._drag = None
        # 动画状态
        self.blink = 0
        self._blink_wait = 80
        self.ear_phase = 0.0
        self.ear_angle = 0.0
        self.playing = False
        self.has_media = False     # 有曲子载入过（区别于待机黑嘴）
        self.bell_hover = False
        self.flash_text = ''
        self.flash_frames = 0
        self.muted = False
        self.mouth_shut = False
        self.loading = False
        self.hot_btn = ''
        self.tip_key = ''         # 当前鼠标停在哪个铃铛上（用来换提示气泡）
        self.tip_text = ''
        self.tip_anchor = QRectF()
        self.anim_phase = 0.0
        self.bell_anim = 0        # 剩余帧数
        self.bell_frames = 0      # 动画总帧数
        t = QTimer(self)
        t.timeout.connect(self.tick_anim)
        t.start(50)
        QTimer.singleShot(60, self._apply_mask)

    def tick_anim(self):
        self.ear_phase += 0.07
        self.ear_angle = math.sin(self.ear_phase) * 3.5
        self.anim_phase += 1.0          # 牌子呼吸光等共用相位
        if self.bell_anim > 0:
            self.bell_anim -= 1
        if self.flash_frames > 0:
            self.flash_frames -= 1
        if self.blink > 0:
            self.blink -= 1
        else:
            self._blink_wait -= 1
            if self._blink_wait <= 0:
                self.blink = 4
                self._blink_wait = 60 + int(abs(math.sin(self.ear_phase * 1.7)) * 110)
        self.update()

    def draw_mini_bell(self, p, r, kind, active):
        """项圈上的功能铃铛：尺寸和造型跟中间那只一模一样，球面上带一个小符号。
        active（已静音 / 已合嘴）时整个镀金，一眼能看出当前状态。"""
        hot = (self.hot_btn == kind)
        bw, bh = r.width(), r.height()
        cx = r.center().x()

        if hot:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(242, 193, 78, 90))
            p.drawEllipse(r.adjusted(-5, -5, 5, 5))

        # 挂环（和主铃铛同样的比例，穿在项圈绳上）
        rr = bh * 0.34
        ring = QRectF(cx - rr / 2, r.top() - rr * 0.92, rr, rr)
        p.setPen(QPen(GOLD_DK if active else QColor('#A9793F'), 2.0))
        p.setBrush(QColor('#FFD873') if active else QColor('#FFF6E7'))
        p.drawEllipse(ring)

        # 球身
        ball = QRectF(r.left(), r.top(), bw, bh)
        if active:
            grad = QLinearGradient(ball.topLeft(), ball.bottomRight())
            grad.setColorAt(0.0, QColor('#FFE8A6'))
            grad.setColorAt(0.42, GOLD)
            grad.setColorAt(1.0, QColor('#CF9A2A'))
            p.setBrush(grad)
            p.setPen(QPen(GOLD_DK, 2.2))
        else:
            p.setBrush(QColor('#FFF6E7') if not hot else QColor('#FFE9C6'))
            p.setPen(QPen(QColor('#B08A55'), 2.2))
        p.drawEllipse(ball)

        # 球面高光（激活时才有金属感，未激活保持素净）
        if active:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 165))
            p.drawEllipse(QRectF(ball.left() + bw * 0.20, ball.top() + bh * 0.14,
                                 bw * 0.26, bh * 0.18))

        # 横缝 + 底下的小铃舌：不管激活与否都画，保证一眼就是铃铛而不是圆饼
        seam_col = QColor('#B8862A') if active else QColor('#C79A62')
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(seam_col, 1.8, Qt.SolidLine, Qt.RoundCap))
        seam2 = QPainterPath()
        seam2.moveTo(r.left() + bw * 0.14, ball.top() + bh * 0.70)
        seam2.quadTo(r.center().x(), ball.top() + bh * 0.82, r.right() - bw * 0.14,
                     ball.top() + bh * 0.70)
        p.drawPath(seam2)
        p.setPen(QPen(seam_col, 1.6))
        p.setBrush(QColor('#E8B94B') if active else QColor('#FFF6E7'))
        p.drawEllipse(QRectF(r.center().x() - bw * 0.09, ball.bottom() - bh * 0.08,
                             bw * 0.18, bh * 0.18))

        # 球面上的功能符号（略微偏上，避开下面的横缝）
        c = QPointF(ball.center().x(), ball.center().y() - bh * 0.10)
        s = bw * 0.20
        ink = QColor('#7B3F1C')
        p.save()
        p.setPen(QPen(ink, 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        if kind == 'mute':
            if active:
                # 已静音：一道斜杠
                p.drawLine(QPointF(c.x() - s * 1.1, c.y() + s * 1.1),
                           QPointF(c.x() + s * 1.1, c.y() - s * 1.1))
            else:
                # 有声音：一道小音波弧
                p.drawArc(QRectF(c.x() - s * 0.6, c.y() - s * 1.2, s * 1.4, s * 2.4),
                          -60 * 16, 120 * 16)
        elif kind == 'lips':
            if active:
                # 已合嘴：平直的一道唇线
                p.drawLine(QPointF(c.x() - s * 0.95, c.y()), QPointF(c.x() + s * 0.95, c.y()))
            else:
                # 张着嘴：一道下弯的唇线
                path = QPainterPath()
                path.moveTo(c.x() - s * 0.95, c.y() - s * 0.3)
                path.quadTo(c.x(), c.y() + s * 1.0, c.x() + s * 0.95, c.y() - s * 0.3)
                p.drawPath(path)
        elif kind == 'hide':
            # 收进托盘：一个向下的箭头
            p.drawLine(QPointF(c.x(), c.y() - s * 1.25), QPointF(c.x(), c.y() + s * 0.55))
            p.drawLine(QPointF(c.x() - s * 0.62, c.y() - s * 0.12),
                       QPointF(c.x(), c.y() + s * 0.55))
            p.drawLine(QPointF(c.x() + s * 0.62, c.y() - s * 0.12),
                       QPointF(c.x(), c.y() + s * 0.55))
        else:
            # 设置：两根滑杆，各带一个圆点旋钮
            for dy, dx in ((-s * 0.62, -s * 0.35), (s * 0.62, s * 0.35)):
                p.drawLine(QPointF(c.x() - s * 1.05, c.y() + dy),
                           QPointF(c.x() + s * 1.05, c.y() + dy))
                p.setBrush(ink)
                p.drawEllipse(QPointF(c.x() + dx, c.y() + dy), s * 0.42, s * 0.42)
                p.setBrush(Qt.NoBrush)
        p.restore()

    def draw_tip(self, p):
        """铃铛说明气泡：画在皮肤最上层，压住猫身和牌子，位置自动收在猫身轮廓内。"""
        f = QFont(self.font)
        f.setBold(False)
        f.setPointSize(17)
        p.setFont(f)
        fm = p.fontMetrics()
        tw = fm.horizontalAdvance(self.tip_text)
        pad_x, pad_y = 16, 9
        wd = tw + pad_x * 2
        ht = fm.height() + pad_y * 2
        anchor = self.tip_anchor if not self.tip_anchor.isNull() else self.g['bell']
        bx = anchor.center().x() - wd / 2
        # 夹在猫身范围内，避免气泡伸出轮廓被窗口遮罩裁掉
        bx = max(W * 0.10, min(W * 0.90 - wd, bx))
        by = anchor.bottom() + 14
        rect = QRectF(bx, by, wd, ht)
        ax = max(rect.left() + 16, min(rect.right() - 16, anchor.center().x()))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 247, 234, 246))
        p.drawRoundedRect(rect, ht / 2, ht / 2)
        p.drawPolygon(QPolygonF([QPointF(ax - 8, rect.top() + 2),
                                 QPointF(ax + 8, rect.top() + 2),
                                 QPointF(ax, rect.top() - TAIL + 2)]))
        p.setPen(QPen(BOARD_DK, 1.8))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(rect.adjusted(1, 1, -1, -1), ht / 2, ht / 2)
        p.setPen(QColor('#7B3F1C'))
        p.drawText(rect, Qt.AlignCenter, self.tip_text)

    def ring_bell(self):
        self.bell_frames = 26
        self.bell_anim = 26

    def bell_transform(self):
        """铃铛被点后的摆动：角度按帧衰减的正弦，顺带一点点放大回弹。"""
        if self.bell_frames <= 0 or self.bell_anim <= 0:
            return 0.0, 1.0
        progress = 1.0 - self.bell_anim / self.bell_frames      # 0 -> 1
        decay = (1.0 - progress) ** 1.6
        angle = math.sin(progress * math.pi * 6) * 22 * decay
        scale = 1.0 + 0.16 * math.sin(progress * math.pi)
        return angle, scale

    def bell_hit(self):
        """铃铛的点击区：铃身 + 上面那个挂环，整个算一块。"""
        b = self.g['bell']
        return QRectF(b.left() - 9, b.top() - b.height() * 0.55,
                      b.width() + 18, b.height() * 1.55)

    def set_playing(self, playing):
        self.playing = playing
        self.update()

    def set_media(self, on):
        """是否有曲子载入：待机时嘴是黑洞口，不该出暂停标。"""
        self.has_media = bool(on)
        self.update()

    # 只有猫身体本身接收鼠标，其余空区仍然穿透给桌面
    def _apply_mask(self):
        pm = self.grab()
        self.setMask(pm.mask())

    # ---- 换肤 ----
    def set_skin(self, key):
        """切换外观：只换渲染器和几何，窗口、缩放、交互全都不动。"""
        key = (key or 'cat').lower()
        key = skins.norm_skin(key)      # 还没实现的皮肤 → 退回猫
        self.skin_key = key
        self.renderer = make_skin(key, geometry)
        self.g = self.renderer.geometry(W, H)
        self.hot_btn = ''
        self.tip_key = ''
        self.tip_text = ''
        self.update()
        QTimer.singleShot(30, self._apply_mask)
        self.skin_changed.emit(key)

    def set_scale(self, s):
        s = min(1.5, max(0.3, float(s)))
        if abs(s - self.s) < 1e-6:
            return
        self.s = s
        self.resize(max(1, round(W * s)), max(1, round(H * s)))
        self.update()
        QTimer.singleShot(40, self._apply_mask)

    # ---- 鼠标：整只猫都可拖 ----
    def bpos(self, pos):
        """屏幕窗口坐标 → 基准绘制坐标（缩放倍率还原）。"""
        return QPointF(pos.x() / self.s, pos.y() / self.s)

    def mousePressEvent(self, ev):
        pos = self.bpos(ev.position())
        if ev.button() == Qt.LeftButton and self.bell_hit().contains(pos):
            self.ring_bell()
            self.bell.emit()
            return
        if ev.button() == Qt.LeftButton:
            for key, sig in (('hide', self.hide_clicked), ('mute', self.mute_toggled),
                             ('lips', self.lips_toggled), ('settings', self.settings_clicked)):
                if self.g[key].adjusted(-6, -6, 6, 6).contains(pos):
                    self.tip_text = ''
                    self.tip_key = ''
                    self.update()
                    QTimer.singleShot(0, self._apply_mask)
                    sig.emit()
                    return
            self._drag = ev.globalPosition().toPoint() - self.pos()
        elif ev.button() == Qt.RightButton:
            self.ctx.emit(ev.globalPosition().toPoint())

    def mouseMoveEvent(self, ev):
        if self._drag is not None:
            if self.tip_text:
                self.tip_text = ''
                self.tip_key = ''
                QTimer.singleShot(0, self._apply_mask)
            self.drag_to.emit(ev.globalPosition().toPoint() - self._drag)
            return
        pos = self.bpos(ev.position())
        btn = ''
        for key in ('hide', 'mute', 'lips', 'settings'):
            if self.g[key].adjusted(-6, -6, 6, 6).contains(pos):
                btn = key
                break
        if btn != self.hot_btn:
            self.hot_btn = btn
            self.update()
        # 鼠标停在哪只铃铛上，就在它下面画一条说明（同一窗口内最上层，遮不住）
        key = btn or ('bell' if self.bell_hit().contains(pos) else '')
        if key != self.tip_key:
            self.tip_key = key
            self.tip_text = BELL_TIPS.get(key, '')
            self.tip_anchor = QRectF(self.g.get(key) or self.g['bell'])
            self.update()
            # 气泡可能伸出猫身轮廓，重算一次窗口遮罩，免得被裁掉半截
            QTimer.singleShot(0, self._apply_mask)
        over_bell = self.bell_hit().contains(pos)
        if over_bell != self.bell_hover:
            self.bell_hover = over_bell
            self.update()
        want_hand = bool(over_bell or btn)
        if want_hand and self.cursor().shape() != Qt.PointingHandCursor:
            self.setCursor(Qt.PointingHandCursor)
        elif not want_hand and self.cursor().shape() != Qt.ArrowCursor:
            self.setCursor(Qt.ArrowCursor)

    def mouseReleaseEvent(self, ev):
        self._drag = None

    def leaveEvent(self, ev):
        """鼠标离开猫身：收起说明气泡和高亮。"""
        if self.tip_text or self.hot_btn:
            self.tip_text = ''
            self.tip_key = ''
            self.hot_btn = ''
            self.update()
            QTimer.singleShot(0, self._apply_mask)

    def mouseDoubleClickEvent(self, ev):
        self.dbl.emit()

    def wheelEvent(self, ev):
        self.wheel.emit(ev.angleDelta().y())

    # ---- 文字 ----
    def set_text(self, text):
        text = text or ''
        if text != self.text:
            self.text = text
            self.update()

    def set_cues(self, cues):
        self.cues = cues or []
        self.cue_idx = -1

    def set_time(self, t):
        """按播放进度切换牌子上的字幕 / 歌词。"""
        if not self.cues or t is None:
            return
        if 0 <= self.cue_idx < len(self.cues):
            s, e, _ = self.cues[self.cue_idx]
            if s - 0.2 <= t <= e + 0.2:
                return
        idx = -1
        for i, (s, e, _) in enumerate(self.cues):
            if s <= t <= e:
                idx = i
                break
        if idx != self.cue_idx:
            self.cue_idx = idx
            if idx >= 0:
                self.set_text(self.cues[idx][2])

    def set_mouth_mode(self, mode):
        self.mouth_mode = mode

    def set_loading(self, on):
        """加载中：牌子文字会被外部按帧改写，皮肤只记一下状态用于绘制提示点。"""
        self.loading = bool(on)
        self.update()
        self.update()

    def set_muted(self, muted):
        self.muted = bool(muted)
        self.update()

    def set_mouth_shut(self, shut):
        self.mouth_shut = bool(shut)
        self.update()

    @staticmethod
    def _wrap(text, fm, width):
        lines, cur = [], ''
        for ch in text:
            if ch == '\n':
                lines.append(cur)
                cur = ''
                continue
            if fm.horizontalAdvance(cur + ch) > width and cur:
                lines.append(cur)
                cur = ch
            else:
                cur += ch
        if cur:
            lines.append(cur)
        return lines

    def _layout_text(self):
        """牌子文字排版：最多两行，按可用空间自动选字号，超出则末行省略。"""
        board = self.g['board']
        inner_w, inner_h = board.width() - 58, board.height() - 20
        if not self.text:
            return None, []
        for size in range(30, 12, -1):
            f = QFont(self.font)
            f.setPixelSize(size)
            fm = QFontMetrics(f)
            lines = self._wrap(self.text, fm, inner_w)
            if len(lines) <= 2 and len(lines) * fm.height() <= inner_h:
                return f, lines
        f = QFont(self.font)
        f.setPixelSize(13)
        fm = QFontMetrics(f)
        lines = self._wrap(self.text, fm, inner_w)[:2]
        if lines:
            last = lines[-1]
            while last and fm.horizontalAdvance(last + '…') > inner_w:
                last = last[:-1]
            lines[-1] = last + '…'
        return f, lines

    # ---- 绘制 ----
    def _silhouette_image(self):
        # 阴影按基准尺寸画，绘制时跟主体一起缩放，改缩放比不用重建
        img = QImage(W, H, QImage.Format_ARGB32_Premultiplied)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(Qt.white)
        p.drawPath(self.g['silhouette'])
        p.drawEllipse(self.g['feet_l'])
        p.drawEllipse(self.g['feet_r'])
        p.end()
        return img

    def _make_shadow(self):
        src = self._silhouette_image()
        w, h = src.width(), src.height()
        # 两次降采样得到更紧凑的柔和边缘，避免阴影糊成一大片
        small = src.scaled(max(1, w // 16), max(1, h // 16), Qt.IgnoreAspectRatio,
                           Qt.SmoothTransformation)
        small = small.scaled(max(1, w // 26), max(1, h // 26), Qt.IgnoreAspectRatio,
                             Qt.SmoothTransformation)
        blurred = small.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        sh = QImage(W, H, QImage.Format_ARGB32_Premultiplied)
        sh.fill(Qt.transparent)
        p = QPainter(sh)
        p.fillRect(sh.rect(), QColor(38, 20, 12, 150))
        p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        p.drawImage(0, 0, blurred)
        p.end()
        return QPixmap.fromImage(sh)

    def paintEvent(self, ev):
        # 经典猫（老绘制）只在 --skin legacycat 时用，默认外观走下面的渲染器
        if self.skin_key == 'legacycat':
            self._paint_legacy_cat()
            return
        # 其余外观（含抽象猫）：整套由 skins.py 的渲染器画，交互仍在当前窗口
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.scale(self.s, self.s)
        self.renderer.draw(p, self)
        if self.tip_text:
            self.draw_tip(p)
        p.end()

    def _paint_legacy_cat(self):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        # 全部按基准尺寸 W×H 绘制，整体缩放到当前倍率
        p.scale(self.s, self.s)
        g = self.g

        # 不再做悬停缩放：缩放会让挖洞椭圆和下面 mpv 矩形错位，露出直边
        p.drawPixmap(3, 9, self.shadow)

        # 身体
        p.setPen(QPen(LINE, 2.4))
        p.setBrush(FUR)
        p.drawPath(g['body'])
        p.setPen(Qt.NoPen)
        p.setBrush(CREAM)
        p.drawEllipse(g['belly'])

        # 脚掌（最先画，被身体和牌子遮住一部分；正面那版在牌子后面再画）
        p.setPen(QPen(LINE, 2.4))
        p.setBrush(FUR)
        p.drawEllipse(g['feet_l'])
        p.drawEllipse(g['feet_r'])

        # 耳朵（会摆动）+ 头
        for path, inner, base, sign in ((g['ear_l'], g['ear_in_l'], g['ear_base_l'], -1),
                                        (g['ear_r'], g['ear_in_r'], g['ear_base_r'], 1)):
            p.save()
            p.translate(base)
            p.rotate(self.ear_angle * sign)
            p.translate(-base)
            p.setPen(QPen(LINE, 2.4))
            p.setBrush(FUR)
            p.drawPath(path)
            p.setPen(Qt.NoPen)
            p.setBrush(EAR_IN)
            p.drawPath(inner)
            p.restore()
        p.setPen(QPen(LINE, 2.4))
        p.setBrush(FUR)
        p.drawPath(g['head'])

        # 口鼻区
        p.setPen(Qt.NoPen)
        p.setBrush(CREAM)
        p.drawEllipse(g['muzzle'])

        # 腮红
        p.setBrush(QColor(BLUSH.red(), BLUSH.green(), BLUSH.blue(), 110))
        p.drawEllipse(g['blush_l'])
        p.drawEllipse(g['blush_r'])

        # 眼睛（会眨）
        if self.blink > 0:
            p.setPen(QPen(EYE, 4.2, Qt.SolidLine, Qt.RoundCap))
            p.setBrush(Qt.NoBrush)
            for r in (g['eye_l'], g['eye_r']):
                path = QPainterPath()
                path.moveTo(r.left() + 4, r.center().y() + 6)
                path.quadTo(r.center().x(), r.center().y() - 10, r.right() - 4, r.center().y() + 6)
                p.drawPath(path)
        else:
            p.setPen(Qt.NoPen)
            p.setBrush(EYE)
            p.drawEllipse(g['eye_l'])
            p.drawEllipse(g['eye_r'])
            p.setBrush(Qt.white)
            for r in (g['eye_l'], g['eye_r']):
                p.drawEllipse(QRectF(r.x() + r.width() * 0.28, r.y() + r.height() * 0.20,
                                     r.width() * 0.34, r.width() * 0.30))

        # 鼻子
        n = g['nose']
        p.setPen(Qt.NoPen)
        p.setBrush(NOSE)
        p.drawPolygon(QPolygonF([QPointF(n.x(), n.y() + 6.5),
                                 QPointF(n.x() - 9, n.y() - 2),
                                 QPointF(n.x() + 9, n.y() - 2)]))

        # 胡须
        p.setPen(QPen(QColor('#B06A33'), 2.4, Qt.SolidLine, Qt.RoundCap))
        for i, dy in enumerate((-8, 5, 18)):
            y = n.y() + dy
            p.drawLine(QPointF(n.x() - 40, y), QPointF(n.x() - 118, y - 16 + i * 10))
            p.drawLine(QPointF(n.x() + 40, y), QPointF(n.x() + 118, y - 16 + i * 10))

        # 项圈绳：把三只铃铛串在一块
        neck = QPainterPath(g['neck_l'])
        neck.quadTo(g['neck_ctrl'], g['neck_r'])
        p.setPen(QPen(QColor('#A45B26'), 4.0, Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        p.drawPath(neck)

        # 铃铛（点击打开歌单）：挂环 + 颈绳 + 球身 + 中间横缝 + 底下铃舌
        bell = g['bell']
        angle, scale = self.bell_transform()
        p.save()
        pivot = QPointF(bell.center().x(), bell.top())
        p.translate(pivot)
        p.rotate(angle)
        p.scale(scale, scale)
        p.translate(-pivot)

        bx, by_ = bell.center().x(), bell.center().y()
        bw, bh = bell.width(), bell.height()
        if self.bell_hover or self.bell_anim > 0:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(242, 193, 78, 80))
            p.drawEllipse(bell.adjusted(-7, -7, 7, 7))

        # 顶部挂环（空心小圆环，穿在项圈绳上）
        rr = bh * 0.34
        ring = QRectF(bx - rr / 2, bell.top() - rr * 0.92, rr, rr)
        ring_path = QPainterPath()
        ring_path.addEllipse(ring)
        ring_path.addEllipse(ring.adjusted(rr * 0.34, rr * 0.34, -rr * 0.34, -rr * 0.34))
        ring_path.setFillRule(Qt.OddEvenFill)
        p.setPen(QPen(GOLD_DK, 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(QColor('#FFD873') if not self.bell_hover else QColor('#FFE79B'))
        p.drawPath(ring_path)

        # 球身：左上亮、右下暗，做出金属感
        grad = QLinearGradient(bell.topLeft(), bell.bottomRight())
        grad.setColorAt(0.0, QColor('#FFE8A6'))
        grad.setColorAt(0.42, GOLD)
        grad.setColorAt(1.0, QColor('#CF9A2A'))
        p.setPen(QPen(GOLD_DK, 2.6))
        p.setBrush(grad)
        p.drawEllipse(bell)

        # 中间那道横缝（招财猫铃铛最标志性的一笔）：微微下弯 + 两端圆钉
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor('#B8862A'), 3.0, Qt.SolidLine, Qt.RoundCap))
        seam = QPainterPath()
        seam.moveTo(bx - bw * 0.40, by_ + bh * 0.00)
        seam.quadTo(bx, by_ + bh * 0.17, bx + bw * 0.40, by_ + bh * 0.00)
        p.drawPath(seam)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor('#B8862A'))
        p.drawEllipse(QPointF(bx - bw * 0.40, by_ + bh * 0.00), bw * 0.062, bw * 0.062)
        p.drawEllipse(QPointF(bx + bw * 0.40, by_ + bh * 0.00), bw * 0.062, bw * 0.062)

        # 竖分线：缝心里往下引一道，铃铛的下半就像一个独立的小盖子
        p.setPen(QPen(QColor('#B8862A'), 2.2, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(bx, by_ + bh * 0.12), QPointF(bx, bell.bottom() - bh * 0.06))

        # 顺时针方向的弧光：一道细亮边，让球身更像黄铜
        p.setPen(QPen(QColor(255, 255, 255, 120), 2.2, Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        arc = QRectF(bell.left() + bw * 0.16, bell.top() + bh * 0.16, bw * 0.68, bh * 0.68)
        p.drawArc(arc, 110 * 16, 60 * 16)

        # 左上高光
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 175))
        p.drawEllipse(QRectF(bx - bw * 0.30, by_ - bh * 0.36, bw * 0.26, bh * 0.18))

        # 铃舌：从球底探出来的一颗小圆珠，带描边，看得出来是"能响"的
        p.setPen(QPen(GOLD_DK, 1.8))
        p.setBrush(QColor('#E8B94B'))
        p.drawEllipse(QRectF(bx - bw * 0.11, bell.bottom() - bh * 0.10,
                             bw * 0.22, bh * 0.22))
        p.restore()

        # 项圈上其余四只铃铛：左二＝隐藏、左一＝静音，右一＝合嘴、右二＝设置
        self.draw_mini_bell(p, g['hide'], 'hide', False)
        self.draw_mini_bell(p, g['mute'], 'mute', self.muted)
        self.draw_mini_bell(p, g['lips'], 'lips', self.mouth_shut)
        self.draw_mini_bell(p, g['settings'], 'settings', False)

        # 悬停铃铛的说明气泡在整只猫画完之后统一绘制（见 draw_tip）

        # 皇冠
        crown_pen = QPen(GOLD_DK, 2.4)
        crown_pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(crown_pen)
        p.setBrush(GOLD)
        p.drawPolygon(g['crown'])

        # 镂空嘴洞（方形屏幕）；合上嘴时不留洞，改画一条闭唇线
        mouth_path = QPainterPath()
        mouth_path.addRoundedRect(g['mouth'], 14, 14)
        if not self.mouth_shut:
            p.setCompositionMode(QPainter.CompositionMode_DestinationOut)
            p.setBrush(Qt.black)
            p.setPen(Qt.NoPen)
            p.drawPath(mouth_path)
            p.setCompositionMode(QPainter.CompositionMode_SourceOver)

        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(LINE, 3.6))
        if not self.mouth_shut:
            p.drawPath(mouth_path)

        # 合嘴状态：在嘴的位置画一条柔和的闭合唇线
        if self.mouth_shut:
            mr = g['mouth']
            p.save()
            p.setPen(QPen(LINE, 5, Qt.SolidLine, Qt.RoundCap))
            path = QPainterPath()
            path.moveTo(mr.center().x() - mr.width() * 0.26, mr.center().y())
            path.quadTo(mr.center().x(), mr.center().y() + mr.height() * 0.24,
                        mr.center().x() + mr.width() * 0.26, mr.center().y())
            p.drawPath(path)
            p.restore()

        # 暂停时嘴中央叠一个半透明暂停标（牙齿按钮去掉后，这是唯一的状态提示）
        if (not self.mouth_shut) and self.has_media and self.mouth_mode == 'video' and not self.playing:
            mr = g['mouth']
            cx, cy = mr.center().x(), mr.center().y()
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 96))
            p.drawEllipse(QRectF(cx - 27, cy - 27, 54, 54))
            p.setBrush(QColor(255, 255, 255, 228))
            p.drawRoundedRect(QRectF(cx - 11, cy - 15, 8, 30), 3, 3)
            p.drawRoundedRect(QRectF(cx + 3, cy - 15, 8, 30), 3, 3)

        # 舌头只在没有画面时出现，避免糊在视频上
        if self.mouth_mode != 'video' and not self.mouth_shut:
            p.save()
            p.setClipPath(mouth_path)
            p.setPen(Qt.NoPen)
            p.setBrush(TONGUE)
            mr = g['mouth']
            p.drawChord(QRectF(mr.center().x() - mr.width() * 0.18,
                               mr.bottom() - mr.height() * 0.22,
                               mr.width() * 0.36, mr.height() * 0.22), 180 * 16, 180 * 16)
            p.restore()

        # 双臂：先粗描边色再盖毛色，得到带描边的圆头手臂
        for a, b in (g['arm_l'], g['arm_r']):
            p.setPen(QPen(LINE, w_arm := 0.090 * W, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(a, b)
            p.setPen(QPen(FUR, w_arm - 5, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(a, b)

        # 牌子（胸前，最前层）
        board = g['board']
        # 加载中：牌子外圈加一层呼吸光，提示“正在准备”
        if self.loading:
            phase = (math.sin(getattr(self, 'anim_phase', 0.0) * 0.12) + 1) / 2
            glow = QColor(242, 193, 78, int(40 + 55 * phase))
            p.setPen(QPen(glow, 7))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(board.adjusted(-4, -4, 4, 4), 17, 17)
        p.setPen(QPen(BOARD_DK, 3))
        p.setBrush(BOARD)
        p.drawRoundedRect(board, 14, 14)
        p.setPen(QPen(BOARD_DK, 2))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(board.adjusted(7, 7, -7, -7), 9, 9)

        # 牌子文字（最多两行，自动字号）
        font, lines = self._layout_text()
        if lines:
            p.setFont(font)
            p.setPen(TEXT)
            fm = QFontMetrics(font)
            inner = board.adjusted(29, 9, -29, -9)
            total_h = len(lines) * fm.height()
            y = inner.center().y() - total_h / 2 + fm.ascent()
            p.save()
            p.setClipRect(inner)
            for ln in lines:
                x = inner.center().x() - fm.horizontalAdvance(ln) / 2
                p.drawText(QPointF(x, y), ln)
                y += fm.height()
            p.restore()

        # 两只前爪压在牌子左右两边（抱着牌子）
        p.setPen(QPen(LINE, 2.4))
        p.setBrush(FUR)
        for r in (g['paw_l'], g['paw_r']):
            p.drawEllipse(r)
            p.setPen(QPen(LINE, 2.0, Qt.SolidLine, Qt.RoundCap))
            cx0 = r.center().x()
            for k in (-1, 1):
                p.drawLine(QPointF(cx0 + k * r.width() * 0.17, r.bottom() - r.height() * 0.32),
                           QPointF(cx0 + k * r.width() * 0.17, r.bottom() - r.height() * 0.14))
            p.setPen(QPen(LINE, 2.4))

        # 操作反馈：状态提示浮在牌子上，画在最上层，不被爪子/文字盖住
        if self.flash_frames > 0 and self.flash_text:
            max_w = W * 0.54                # 不能超过猫身宽度，否则被窗口掩码裁掉
            txt = self.flash_text
            f = QFont(self.font)
            f.setPixelSize(17)
            p.setFont(f)
            fm = QFontMetrics(f)
            one = fm.horizontalAdvance(txt) + 32
            alpha = 248 if self.flash_frames > 6 else max(0, int(248 * self.flash_frames / 6))
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(90, 44, 18, alpha))       # 深咖底
            if one <= max_w:                            # 一行装得下
                tw, th = one, 36
                pill = QRectF(board.center().x() - tw / 2, board.center().y() - th / 2, tw, th)
                p.drawRoundedRect(pill, th / 2, th / 2)
                p.setPen(QColor(255, 243, 224, alpha))  # 奶油白字
                p.drawText(pill, Qt.AlignCenter, txt)
            else:                                       # 太长就折成两行，别把字撑出猫身
                tw, th = max_w, 54
                pill = QRectF(board.center().x() - tw / 2, board.center().y() - th / 2, tw, th)
                p.drawRoundedRect(pill, 16, 16)
                p.setPen(QColor(255, 243, 224, alpha))
                p.drawText(pill.adjusted(14, 4, -14, -4), Qt.AlignCenter | Qt.TextWordWrap, txt)

        # 铃铛说明气泡：最后画，确保压在猫身、爪子和牌子之上
        if self.tip_text:
            self.draw_tip(p)


import threading
import time as _time


class Ipc:
    """mpv IPC 客户端（ctypes + 单线程轮询，全异步）。

    踩过的坑（都验证过，别再回退）：
    1. Windows 命名管道**不能并发读写同一个同步句柄**：一个线程阻塞在 ReadFile 上时，
       另一个线程的 WriteFile 会永远挂住 —— 也就是说命令根本发不出去，按钮点了没反应。
       解法：单线程 + PeekNamedPipe 轮询，有数据才 ReadFile，读写都在同一个线程里。
    2. 开两个句柄（一个读一个写）也不行，mpv 的管道只接受一条连接。
    3. UI 线程绝不能等回包，只读缓存字段（paused / time_pos / duration / volume）。
    """

    GENERIC_READ = 0x80000000
    GENERIC_WRITE = 0x40000000
    OPEN_EXISTING = 3
    PIPE_BUSY = 231

    def __init__(self, path):
        import ctypes
        from ctypes import wintypes
        self.k32 = ctypes.WinDLL('kernel32', use_last_error=True)
        self.k32.CreateFileW.restype = wintypes.HANDLE
        self.k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                         wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD,
                                         wintypes.HANDLE]
        self.h = None
        # 必须显式声明句柄类型，否则 64 位句柄会被 ctypes 截成 32 位，peek/read 全部失败
        self.k32.WriteFile.argtypes = [wintypes.HANDLE, wintypes.LPCVOID, wintypes.DWORD,
                                       wintypes.LPDWORD, wintypes.LPVOID]
        self.k32.WriteFile.restype = wintypes.BOOL
        self.k32.ReadFile.argtypes = [wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD,
                                      wintypes.LPDWORD, wintypes.LPVOID]
        self.k32.ReadFile.restype = wintypes.BOOL
        self.k32.PeekNamedPipe.argtypes = [wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD,
                                           wintypes.LPDWORD, wintypes.LPDWORD, wintypes.LPVOID]
        self.k32.PeekNamedPipe.restype = wintypes.BOOL
        self.k32.CloseHandle.argtypes = [wintypes.HANDLE]
        self.lock = threading.Lock()
        self.outq = []
        self.want = {}
        self.req_id = 0
        self.replies = {}
        self.stopped = False
        self.time_pos = None
        self.paused = False
        self.duration = None
        self.volume = 100
        self.alive = False
        for _ in range(200):
            h = self.k32.CreateFileW(path, self.GENERIC_READ | self.GENERIC_WRITE, 0, None,
                                     self.OPEN_EXISTING, 0, None)
            if h and h != wintypes.HANDLE(-1).value:
                self.h = h
                break
            if ctypes.get_last_error() not in (self.PIPE_BUSY, 2):
                _time.sleep(0.05)
            else:
                _time.sleep(0.1)
        if self.h is None:
            print('IPC 连接失败: ' + path)
            return
        self.alive = True
        threading.Thread(target=self._loop, daemon=True).start()

    def _write(self, payload):
        import ctypes
        from ctypes import wintypes
        n = wintypes.DWORD(0)
        ok = self.k32.WriteFile(self.h, payload, len(payload), ctypes.byref(n), None)
        return bool(ok)

    def _peek(self):
        import ctypes
        from ctypes import wintypes
        avail = wintypes.DWORD(0)
        ok = self.k32.PeekNamedPipe(self.h, None, 0, None, ctypes.byref(avail), None)
        return avail.value if ok else -1

    def _read(self, size):
        import ctypes
        from ctypes import wintypes
        buf = ctypes.create_string_buffer(size)
        got = wintypes.DWORD(0)
        ok = self.k32.ReadFile(self.h, buf, size, ctypes.byref(got), None)
        if not ok:
            return b''
        return buf.raw[:got.value]

    def _send(self, command):
        if not self.alive:
            return None
        with self.lock:
            self.req_id += 1
            rid = self.req_id
            self.outq.append((json.dumps({'command': command, 'request_id': rid}) + '\n').encode())
        return rid

    def cmd(self, command):
        """只入队，UI 线程随时可以调用，立即返回。"""
        return self._send(command)

    def _loop(self):
        try:
            self._loop_inner()
        except Exception as e:
            import traceback
            traceback.print_exc()
            print('IPC 线程异常退出: %r' % (e,))

    def _loop_inner(self):
        buf = b''
        tick = 0
        while not self.stopped:
            with self.lock:
                pending, self.outq = self.outq, []
            for payload in pending:
                if not self._write(payload):
                    self.alive = False
                    return
            avail = self._peek()
            if avail < 0:
                self.alive = False
                return
            if avail:
                buf += self._read(avail)
                while b'\n' in buf:
                    line, buf = buf.split(b'\n', 1)
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        msg = json.loads(line.decode('utf-8', 'ignore'))
                    except Exception:
                        continue
                    rid = msg.get('request_id')
                    if rid is not None:
                        # mpv 成功时返回 "error":"success"，这是非空字符串，
                        # 直接 if not error 会把所有正常回包当成失败丢掉（踩过）。
                        err = msg.get('error')
                        ok = err is None or err == 'success'
                        self.replies[rid] = msg.get('data') if ok else None
            # 每 0.2s 刷新一次状态属性
            tick += 1
            if tick % 20 == 0:
                for prop, field in (('time-pos', 'time_pos'), ('pause', 'paused'),
                                    ('duration', 'duration'), ('volume', 'volume')):
                    rid = self._send(['get_property', prop])
                    if rid is not None:
                        with self.lock:
                            self.want[rid] = field
            self._apply_replies()
            _time.sleep(0.01)

    def _apply_replies(self):
        for rid in list(self.replies.keys()):
            v = self.replies.pop(rid, None)
            field = self.want.pop(rid, None)
            if v is None or field is None:
                continue
            if field == 'paused' and isinstance(v, bool):
                self.paused = v
            elif field in ('time_pos', 'duration', 'volume') and isinstance(v, (int, float)):
                setattr(self, field, float(v))

    def close(self):
        self.stopped = True
        self.alive = False
        try:
            self.k32.CloseHandle(self.h)
        except Exception:
            pass


import json
import queue


class Playlist:
    """歌单：只存 url + title，落到 playlist.json。

    另外维护一份 history.json：从歌单里删掉的条目先挪到「历史」，
    历史里再删一次才算彻底删除。历史里的条目可以一键加回歌单。
    """

    HISTORY_MAX = 500

    def __init__(self, path):
        self.path = path
        self.hpath = os.path.join(os.path.dirname(path) or '.', 'history.json')
        self.items = []
        self.history = []
        self.load()
        self.load_history()

    def load_history(self):
        try:
            with open(self.hpath, 'r', encoding='utf-8') as f:
                data = json.load(f)
            self.history = [d for d in data if isinstance(d, dict) and d.get('url')]
        except Exception:
            self.history = []

    def save_history(self):
        try:
            with open(self.hpath, 'w', encoding='utf-8') as f:
                json.dump(self.history, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print('历史保存失败', e)

    def push_history(self, it):
        """把一条被删掉的记录放进历史（同 URL 只留最新一条）。"""
        u = (it or {}).get('url')
        if not u:
            return
        self.history = [h for h in self.history if h.get('url') != u]
        rec = {'url': u, 'title': it.get('title') or u,
               'del_at': time.strftime('%Y-%m-%d %H:%M')}
        if it.get('ctx'):
            rec['ctx'] = it['ctx']       # 以后加回歌单还能直接播（列表里不显示）
        self.history.insert(0, rec)
        del self.history[self.HISTORY_MAX:]
        self.save_history()

    def drop_history(self, idx):
        """历史里再删一次 = 彻底删除。"""
        if 0 <= idx < len(self.history):
            self.history.pop(idx)
            self.save_history()

    def restore(self, idx):
        """把历史里的一条加回歌单；已在歌单里就只清掉历史那条。"""
        if not (0 <= idx < len(self.history)):
            return False
        h = self.history[idx]
        u = h['url']
        existed = self.get(u) is not None
        if not existed:
            item = {'url': u, 'title': h.get('title') or u}
            if h.get('ctx'):
                item['ctx'] = h['ctx']
            self.items.append(item)
            self.save()
        self.drop_history(idx)
        return not existed

    def load(self):
        try:
            with open(self.path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            self.items = [d for d in data if isinstance(d, dict) and d.get('url')]
        except Exception:
            self.items = []
        # 老记录里的抖音变体链接（jingxuan?modal_id= / 主页 ?modal_id=）统一成 /video/<id>
        changed = False
        seen = []
        for it in self.items:
            nu = normalize_url(it['url'])
            if nu != it['url']:
                it['old_url'] = it['url']
                it['url'] = nu
                changed = True
            if nu in seen:
                continue
            seen.append(nu)
        if changed:
            self.items = [i for i in self.items if i['url'] in seen]
            self.save()

    def save(self):
        try:
            with open(self.path, 'w', encoding='utf-8') as f:
                json.dump(self.items, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print('歌单保存失败', e)

    def add(self, url, title='', ctx=None):
        for it in self.items:
            if it['url'] == url:
                # 已在歌单里：顺手把这次抓到的 cookie / referer 刷新一遍
                if ctx:
                    it['ctx'] = ctx
                    if title and not it.get('title'):
                        it['title'] = title
                    self.save()
                return False
        item = {'url': url, 'title': title or url}
        if ctx:
            item['ctx'] = ctx          # cookies / referer / ua，只给播放和解析用，列表不显示
        self.items.append(item)
        self.save()
        # 这条之前被删过（在历史里）？加回来就把历史里那条清掉，免得两边重复
        if any(h.get('url') == url for h in self.history):
            self.history = [h for h in self.history if h.get('url') != url]
            self.save_history()
        return True

    def get(self, url):
        for i in self.items:
            if i['url'] == url:
                return i
        return None

    def remove(self, idx):
        """从歌单删掉 → 挪进历史（历史里再删才是彻底删掉）。"""
        if 0 <= idx < len(self.items):
            it = self.items.pop(idx)
            self.save()
            self.push_history(it)
            return it
        return None

    def move(self, src, dst):
        if 0 <= src < len(self.items):
            item = self.items.pop(src)
            self.items.insert(max(0, min(dst, len(self.items))), item)
            self.save()


SITE_NAMES = {
    'bilibili.com': '哔哩哔哩', 'b23.tv': '哔哩哔哩',
    'youtube.com': 'YouTube', 'youtu.be': 'YouTube',
    'music.163.com': '网易云音乐', 'y.qq.com': 'QQ音乐',
    'douyin.com': '抖音', 'kuaishou.com': '快手',
    'ixigua.com': '西瓜视频', 'weibo.com': '微博',
    'xhslink.com': '小红书', 'xiaohongshu.com': '小红书',
    'kuwo.cn': '酷我音乐', 'kugou.com': '酷狗音乐',
    'migu.cn': '咪咕音乐', 'vimeo.com': 'Vimeo',
}


def site_of(url):
    """从链接里取出站点：返回 (展示名, 域名)。"""
    from urllib.parse import urlparse
    try:
        host = (urlparse(url).netloc or '').lower()
    except Exception:
        host = ''
    if host.startswith('www.'):
        host = host[4:]
    if not host:
        return '本地', ''
    for key, name in SITE_NAMES.items():
        if host == key or host.endswith('.' + key):
            return name, key
    return host, host


def open_in_browser(url):
    """用系统默认浏览器打开链接。"""
    try:
        if os.path.exists(url):
            os.startfile(url)                      # noqa: S606
        else:
            os.startfile(url)                      # noqa: S606
        return True
    except Exception:
        try:
            import webbrowser
            webbrowser.open(url)
            return True
        except Exception:
            return False


class RowDelegate(QStyledItemDelegate):
    """歌单条目：左侧圆形“打开网页”图标，中间标题，右侧站点名。"""

    def sizeHint(self, opt, idx):
        return QSize(0, 46)

    def paint(self, p, opt, idx):
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(opt.rect).adjusted(2, 3, -2, -3)
        selected = bool(opt.state & QStyle.State_Selected)
        hover = bool(opt.state & QStyle.State_MouseOver)
        if selected:
            bg, border = QColor('#FFD79B'), QColor('#D79A4E')
        elif hover:
            bg, border = QColor('#FFE9C7'), QColor('#E7BC85')
        else:
            bg, border = QColor('#FFF4E2'), QColor('#EFD3A8')
        p.setPen(QPen(border, 1.4))
        p.setBrush(bg)
        p.drawRoundedRect(r, 10, 10)

        # 左侧：打开原网页的圆形图标
        icon_r = QRectF(r.left() + 8, r.center().y() - 13, 26, 26)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor('#F6A759'))
        p.drawEllipse(icon_r)
        p.setPen(QPen(QColor('#FFFFFF'), 1.9, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        cx, cy = icon_r.center().x(), icon_r.center().y()
        p.drawLine(QPointF(cx - 4.5, cy + 4.5), QPointF(cx + 4.5, cy - 4.5))
        p.drawLine(QPointF(cx - 1.5, cy - 4.5), QPointF(cx + 4.5, cy - 4.5))
        p.drawLine(QPointF(cx + 4.5, cy - 4.5), QPointF(cx + 4.5, cy + 1.5))

        # 中间标题
        title = idx.data(Qt.DisplayRole) or ''
        site = idx.data(Qt.UserRole + 2) or ''
        site_font = QFont('Microsoft YaHei UI')
        site_font.setPixelSize(11)
        site_w = QFontMetrics(site_font).horizontalAdvance(site) + 10
        text_left = icon_r.right() + 9
        text_right = r.right() - 10 - site_w
        p.setFont(QFont('Microsoft YaHei UI', 12))
        p.setPen(QColor('#7B3F1C'))
        fm = QFontMetrics(p.font())
        tw = text_right - text_left
        tt = fm.elidedText(title, Qt.ElideRight, int(tw))
        p.drawText(QRectF(text_left, r.top() + 6, tw, r.height() - 12),
                   Qt.AlignVCenter | Qt.AlignLeft, tt)

        # 右侧站点名
        p.setFont(site_font)
        p.setPen(QColor('#A9764C'))
        p.drawText(QRectF(text_right, r.top(), site_w, r.height()),
                   Qt.AlignVCenter | Qt.AlignRight, site)
        p.restore()


class PlaylistWindow(QWidget):
    """跟随猫的悬浮歌单窗。"""

    picked = Signal(str)
    toast = Signal(str)
    play_all = Signal()
    probe_toggle = Signal()
    moved = Signal()

    def __init__(self, store):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.store = store
        self.setFixedSize(380, 470)
        self.setWindowTitle('歌单')

        self.list = QListWidget(self)
        self.list.setGeometry(16, 62, 348, 336)
        self.list.setItemDelegate(RowDelegate(self.list))
        self.list.setStyleSheet('''
            QListWidget { background: transparent; border: none; outline: none; }
            QListWidget::item { background: transparent; }
        ''')
        self.list.setMouseTracking(True)
        self.list.viewport().installEventFilter(self)
        self.list.setDragDropMode(QListWidget.InternalMove)
        self.list.setDefaultDropAction(Qt.MoveAction)
        self.list.itemDoubleClicked.connect(self._play)
        self.list.model().rowsMoved.connect(self._reorder)

        self.mode = 'list'          # 'list' = 歌单，'history' = 已删除的历史
        self.hint = QLabel('双击播放 · Del 删到历史', self)
        self.hint.setGeometry(18, 410, 172, 26)
        self.hint.setStyleSheet(f'color: {TEXT.name()}; font-family: "Microsoft YaHei UI"; font-size: 11px;')

        small_btn = f'''
            QPushButton {{ background: #FFF7EA; color: {TEXT.name()};
                          border: 1.4px solid {BOARD_DK.name()}; border-radius: 9px;
                          font-family: "Microsoft YaHei UI"; font-size: 12px; }}
            QPushButton:hover {{ background: #FFE9C6; }}
            QPushButton:pressed {{ background: #F3D3A6; }}
        '''

        # 历史：删掉的歌先躺这儿，双击就能加回歌单；在历史里再删才是彻底删除
        self.btn_hist = QPushButton('历史 ▸', self)
        self.btn_hist.setGeometry(190, 408, 66, 28)
        self.btn_hist.setCursor(Qt.PointingHandCursor)
        self.btn_hist.setStyleSheet(small_btn)
        self.btn_hist.clicked.connect(self.toggle_history)

        # 底部：展开/收起「播放探测日志」，展开时紧贴在歌单窗下方
        self.btn_log = QPushButton('日志 ▾', self)
        self.btn_log.setGeometry(262, 408, 100, 28)
        self.btn_log.setCursor(Qt.PointingHandCursor)
        self.btn_log.setStyleSheet(small_btn)
        self.btn_log.clicked.connect(self.probe_toggle.emit)

        # 顺序播放的入口：一颗明显的「▶ 全部播放」
        self.btn_all = QPushButton('▶ 全部播放', self)
        self.btn_all.setGeometry(258, 20, 104, 28)
        self.btn_all.setCursor(Qt.PointingHandCursor)
        self.btn_all.setStyleSheet(f'''
            QPushButton {{ background: {FUR.name()}; color: #4A2410; border: none;
                          border-radius: 9px; font-family: "Microsoft YaHei UI";
                          font-size: 12px; font-weight: bold; }}
            QPushButton:hover {{ background: {GOLD.name()}; }}
            QPushButton:pressed {{ background: #E08B3C; }}
        ''')
        self.btn_all.clicked.connect(self.play_all.emit)

        self.refresh()

    def toggle_history(self):
        self.mode = 'list' if self.mode == 'history' else 'history'
        self.list.setCurrentRow(-1)
        self.refresh()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(1, 1, self.width() - 2, self.height() - 2)
        p.setPen(QPen(BOARD_DK, 3))
        p.setBrush(BOARD)
        p.drawRoundedRect(r, 18, 18)
        p.setPen(QPen(BOARD_DK, 2))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(r.adjusted(7, 7, -7, -7), 13, 13)
        p.setFont(QFont('Microsoft YaHei UI', 13, QFont.Bold))
        p.setPen(TEXT)
        title = (f'历史 · {len(self.store.history)} 条' if self.mode == 'history'
                 else f'歌单 · {len(self.store.items)} 首')
        p.drawText(QRectF(20, 16, 230, 34), Qt.AlignVCenter, title)
        p.setPen(QPen(LINE, 2))
        p.drawLine(QPointF(20, 54), QPointF(self.width() - 20, 54))

    def refresh(self):
        hist = self.mode == 'history'
        src = self.store.history if hist else self.store.items
        cur = self.list.currentRow()
        self.list.blockSignals(True)
        self.list.clear()
        for it in src:
            name, site = site_of(it['url'])
            item = QListWidgetItem(it.get('title') or it['url'])
            item.setData(Qt.UserRole, it['url'])            # 播放用
            item.setData(Qt.UserRole + 1, site)             # 域名
            item.setData(Qt.UserRole + 2, name)             # 站点显示名
            tip = f'{it.get("title") or it["url"]}\n{site}\n{it["url"]}'
            if hist:
                tip += f'\n删除于 {it.get("del_at", "未知")}'
            item.setToolTip(tip)
            item.setSizeHint(QSize(0, 46))
            self.list.addItem(item)
        self.list.blockSignals(False)
        if 0 <= cur < self.list.count():
            self.list.setCurrentRow(cur)

        # 两种模式下的按钮/提示语义不一样
        self.btn_hist.setText('← 返回歌单' if hist else '历史 ▸')
        self.hint.setText('双击加回歌单 · Del 彻底删除' if hist
                          else '双击播放 · Del 删到历史')
        self.btn_all.setVisible(not hist)
        self.list.setDragDropMode(
            QListWidget.NoDragDrop if hist else QListWidget.InternalMove)

        # 高度跟着条目数量走，空歌单也不留一大片空白
        h = max(220, min(470, 132 + max(1, len(src)) * 44))
        if self.height() != h:
            self.setFixedSize(380, h)
            self.list.setGeometry(16, 62, 348, h - 126)
            self.hint.setGeometry(18, h - 62, 172, 26)
            self.btn_hist.setGeometry(190, h - 66, 66, 28)
            self.btn_log.setGeometry(262, h - 66, 100, 28)
            self.moved.emit()          # 高度变了，贴着的日志窗要跟着挪
        self.update()

    def set_log_open(self, on):
        self.btn_log.setText('探测日志 ▴' if on else '探测日志 ▾')

    def _play(self, item):
        if not item:
            return
        if self.mode == 'history':
            self._restore(self.list.currentRow())
            return
        self.picked.emit(item.data(Qt.UserRole))

    def _restore(self, row):
        """历史里双击一条：加回歌单。"""
        if not (0 <= row < len(self.store.history)):
            return
        title = self.store.history[row].get('title') or ''
        added = self.store.restore(row)
        self.toast.emit(('已加回歌单 · ' if added else '本来就在歌单里 · ') + (title or '')[:24])
        self.refresh()

    # 点击左侧圆形图标 → 用默认浏览器打开原网页
    def eventFilter(self, obj, ev):
        if obj is self.list.viewport() and ev.type() == QEvent.MouseButtonRelease:
            pos = ev.position().toPoint()
            idx = self.list.indexAt(pos)
            if idx.isValid():
                rect = self.list.visualRect(idx)
                icon = QRect(rect.left() + 8, rect.center().y() - 13, 26, 26)
                if icon.adjusted(-3, -3, 3, 3).contains(pos):
                    url = idx.data(Qt.UserRole)
                    if url:
                        ok = open_in_browser(url)
                        self.toast.emit(('已在浏览器打开' if ok else '打开失败') + ' · '
                                        + (idx.data(Qt.UserRole + 2) or ''))
                    return True
        return super().eventFilter(obj, ev)

    def _reorder(self, *args):
        if self.mode == 'history':
            self.refresh()
            return
        urls = [self.list.item(i).data(Qt.UserRole) for i in range(self.list.count())]
        by_url = {i['url']: i for i in self.store.items}
        self.store.items = [by_url[u] for u in urls if u in by_url]
        self.store.save()
        self.refresh()

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key_Delete:
            row = self.list.currentRow()
            if row >= 0:
                if self.mode == 'history':
                    t = self.store.history[row].get('title') or ''
                    self.store.drop_history(row)       # 历史里再删 = 彻底删除
                    self.toast.emit('已彻底删除 · ' + t[:24])
                else:
                    self.store.remove(row)             # 删到历史，不真删
                self.refresh()

    def mousePressEvent(self, ev):
        self._drag = ev.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, ev):
        if getattr(self, '_drag', None) is not None:
            self.move(ev.globalPosition().toPoint() - self._drag)
            self.moved.emit()

    def mouseReleaseEvent(self, ev):
        self._drag = None


class _QuietLogger:
    """yt-dlp 默认往 stdout/stderr 写日志，pythonw 下写失败会把真正的错误吞掉。"""

    def debug(self, msg):
        pass

    def info(self, msg):
        pass

    def warning(self, msg):
        pass

    def error(self, msg):
        pass


def ctx_headers(ctx, with_cookie=True):
    """把歌单里存的 ctx（referer / ua / cookie）翻成请求头字典。

    with_cookie=False：喂给 yt-dlp 时不要 Cookie 头——它会给这种用法打 Deprecated
    警告，pythonw 下写 stderr 会抛 OSError；cookie 改走 cookies.txt 文件。
    """
    if not isinstance(ctx, dict):
        return {}
    h = {}
    ref = (ctx.get('referer') or '').strip()
    if ref:
        h['Referer'] = ref
    ua = (ctx.get('ua') or '').strip()
    if ua:
        h['User-Agent'] = ua
    cookie = ctx.get('cookie') or ''
    if cookie and with_cookie:
        h['Cookie'] = cookie
    return h


COOKIE_DIR = os.path.join(DATA, 'cookies')


def write_cookiefile(url, ctx):
    """把插件抓到的 cookie 写成 Netscape cookies.txt，交给 yt-dlp 自己管。

    这是最可靠的方式：域名/路径/过期时间都由 yt-dlp 判定，不会因为手拼
    Cookie 头被判 Deprecated，也不会把 cookie 送到不该送的域名上。
    """
    if not isinstance(ctx, dict):
        return ''
    raw = ctx.get('raw') or []
    cookie = ctx.get('cookie') or ''
    if not raw and not cookie:
        return ''
    try:
        from urllib.parse import urlparse
        host = (urlparse(url).netloc or '').split(':')[0].lower()
    except Exception:
        host = ''
    if not host:
        return ''
    lines = ['# Netscape HTTP Cookie File', '# 由猫头播放器从浏览器插件抓取，仅本机使用', '']
    if raw:
        for c in raw:
            name = str(c.get('name') or '')
            if not name:
                continue
            val = str(c.get('value') or '')
            dom = str(c.get('domain') or ('.' + host))
            path = str(c.get('path') or '/')
            secure = 'TRUE' if c.get('secure') else 'FALSE'
            http_only = 'TRUE' if c.get('httpOnly') else 'FALSE'
            exp = c.get('expires')
            try:
                exp = int(float(exp)) if exp else 0
            except Exception:
                exp = 0
            sub = 'TRUE' if dom.startswith('.') else 'FALSE'
            lines.append('\t'.join([dom, sub, path, secure, str(exp), name, val]))
    else:
        for pair in cookie.split(';'):
            if '=' not in pair:
                continue
            k, v = pair.split('=', 1)
            lines.append('\t'.join(['.' + host, 'TRUE', '/', 'TRUE', '0', k.strip(), v.strip()]))
    if len(lines) <= 3:
        return ''
    try:
        os.makedirs(COOKIE_DIR, exist_ok=True)
        path = os.path.join(COOKIE_DIR, host.replace(':', '_') + '.txt')
        with open(path, 'w', encoding='utf-8', newline='\n') as f:
            f.write('\n'.join(lines) + '\n')
        return path
    except Exception:
        return ''


def resolve_attempts(url, ctx):
    """取流的三级尝试：cookie 文件 → 只带 Referer/UA → 完全匿名。

    很多站点（B 站、抖音）匿名就能出流，带错 cookie 反而会被拒；所以不能只试一种。
    """
    attempts = []
    cf = write_cookiefile(url, ctx)
    hd = ctx_headers(ctx, with_cookie=False)
    if cf:
        attempts.append(('cookies.txt + Referer/UA', hd, cf))
    if hd:
        attempts.append(('只带 Referer/UA', hd, None))
    attempts.append(('完全匿名', {}, None))
    return attempts


def dy_aweme_id(u):
    """从各种抖音链接里抠出 aweme_id：modal_id / /video/ / /note/ / vid= / 纯数字。"""
    import re as _re
    s = str(u or '')
    for pat in (r'modal_id=(\d{15,25})', r'/video/(\d{15,25})', r'/note/(\d{15,25})',
                r'[?&]vid=(\d{15,25})', r'item_ids=(\d{15,25})'):
        m = _re.search(pat, s)
        if m:
            return m.group(1)
    if _re.fullmatch(r'\d{15,25}', s.strip()):
        return s.strip()
    return ''


def normalize_url(u):
    """把「精选页 + modal_id」这类变体收成标准单条地址。

    抖音的 jingxuan?modal_id=xxx / 主页 ?modal_id=xxx / note/xxx，统一成
    https://www.douyin.com/video/<aweme_id>——这才是能被识别、能被探测的形式。
    """
    s = str(u or '').strip()
    if not s:
        return s
    low = s.lower()
    if 'douyin.com' in low or 'iesdouyin' in low:
        vid = dy_aweme_id(s)
        if vid:
            out = f'https://www.douyin.com/video/{vid}'
            if out != s:
                plog(kind='step', text=f'链接规范化：{s[:60]} → {out}')
            return out
    if is_kuaishou(s):
        pid = ks_photo_id(s)
        if pid:
            out = f'https://www.kuaishou.com/short-video/{pid}'
            if out != s:
                plog(kind='step', text=f'链接规范化：{s[:60]} → {out}')
            return out
    return s


def is_douyin(u):
    low = str(u or '').lower()
    return 'douyin.com' in low or 'iesdouyin' in low


def is_kuaishou(u):
    low = str(u or '').lower()
    return 'kuaishou.com' in low or 'chenzhongtech.com' in low


def ks_photo_id(u):
    """从快手链接里抠作品 ID：/short-video/<id>、/fw/photo/<id>、?photoId=<id>、纯 ID。"""
    import re as _re
    s = str(u or '')
    for pat in (r'/short-video/([A-Za-z0-9_-]{8,32})', r'/fw/photo/([A-Za-z0-9_-]{8,32})',
                r'/photo/([A-Za-z0-9_-]{8,32})', r'[?&]photoId=([A-Za-z0-9_-]{8,32})'):
        m = _re.search(pat, s)
        if m:
            return m.group(1)
    if _re.fullmatch(r'[A-Za-z0-9_-]{10,32}', s.strip()):
        return s.strip()
    return ''


KS_UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
         '(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36')


def ks_resolve(url):
    """快手：抓分享页里自带的 photoUrl（mp4 直链）。

    yt-dlp 没有快手解析器，网页 graphql 接口要 did + 签名，所以直接读页面里
    APOLLO_STATE 的 photoUrl——足够稳，也不用开浏览器。
    """
    import re as _re
    import urllib.request

    pid = ks_photo_id(url)
    if not pid:
        raise RuntimeError('这条快手链接里没有作品 ID')
    plog(kind='pstep', text=f'快手专用通道：作品 {pid}（yt-dlp 无快手解析器，改读分享页直链）')
    t0 = time.time()
    last = ''
    for page in (f'https://v.m.chenzhongtech.com/fw/photo/{pid}',
                 f'https://www.kuaishou.com/short-video/{pid}'):
        try:
            req = urllib.request.Request(page, headers={
                'User-Agent': KS_UA, 'Referer': 'https://www.kuaishou.com/',
                'Accept-Language': 'zh-CN,zh;q=0.9'})
            html = urllib.request.urlopen(req, timeout=15).read().decode('utf-8', 'ignore')
        except Exception as e:
            last = f'{type(e).__name__}: {e}'[:90]
            plog(kind='pstep', text=f'页面打不开（{page.split("/")[2]}）：{last}')
            continue
        plain = html.replace('\\u002F', '/').replace('\\/', '/')
        m = _re.search(r'"photoUrl":"(https?://[^"]+?\.mp4[^"]*)"', plain)
        if not m:
            last = '页面里没有 photoUrl'
            plog(kind='pstep', text=f'{last}（{len(html)} 字节）')
            continue
        purl = m.group(1).replace('\\u0026', '&')
        title = ''
        t = _re.search(r'"caption":"([^"]{0,300})"', plain)
        if t:
            raw = t.group(1)
            try:
                import json as _json
                title = _json.loads('"' + raw + '"')
            except Exception:
                title = raw
        dur = 0
        d = _re.search(r'"duration":(\d+)', plain)
        if d and int(d.group(1)) > 1000:
            dur = round(int(d.group(1)) / 1000.0, 1)
        plog(kind='pstep', text=f'取到直链（{time.time() - t0:.1f}s）：{purl.split("?")[0][:78]}')
        if dur:
            plog(kind='pstep', text=f'时长 {dur}s，标题「{(title or "")[:40]}」')
        return {'url': purl, 'title': (title or '').strip() or f'快手 {pid}',
                'duration': dur, 'id': pid,
                'referer': 'https://www.kuaishou.com/', 'ua': KS_UA}
    raise RuntimeError(last or '快手页面里没找到播放地址')


def dy_resolve(url):
    """抖音走 CDP：让真浏览器跑 JS 生成签名，截 aweme/detail 拿 play_addr。"""
    import importlib
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    try:
        mod = importlib.import_module('dy_probe')
    except Exception:
        import dy_probe as mod
    vid = dy_aweme_id(url)
    if not vid:
        raise RuntimeError('这条抖音链接里没有视频 ID')
    plog(kind='pstep', text=f'抖音专用通道：用 Chrome/Edge 无头浏览器打开 /video/{vid} 截播放地址')
    r = mod.douyin_play_url(vid)
    plog(kind='pstep', text=f'截到直链：{r["url"].split("?")[0][:78]}')
    if r.get('duration'):
        plog(kind='pstep', text=f'时长 {r["duration"]}s')
    return r


class LogHub(QObject):
    """探测日志中转：HTTP 线程里 push，主线程的日志窗口接收后追加显示。"""
    added = Signal(dict)

    def __init__(self):
        super().__init__()
        self.buffer = []      # 窗口还没开时也留一份，打开后能回放

    def push(self, e):
        self.buffer.append(e)
        if len(self.buffer) > 400:
            self.buffer = self.buffer[-400:]
        self.added.emit(e)


LOG_HUB = None


def plog(**kw):
    """写一条探测日志（同时落 app.log 文件 + 推给界面窗口）。"""
    try:
        kw.setdefault('t', time.strftime('%H:%M:%S'))
        if LOG_HUB is not None:
            LOG_HUB.push(kw)
        kind = kw.get('kind')
        if kind == 'end':
            log(f"入库 {kw.get('url','')} -> {'OK' if kw.get('ok') else 'FAIL'} "
                f"{kw.get('ms', 0)}ms {kw.get('text','')}")
        elif kind == 'pend':
            log(f"播放 {kw.get('url','')} -> {'OK' if kw.get('ok') else 'FAIL'} "
                f"{kw.get('ms', 0)}ms {kw.get('text','')}")
        elif kind == 'pstart':
            log(f"取流开始 {kw.get('url','')} [{kw.get('site','')}] {kw.get('text','')}")
        elif kind == 'pstep':
            # 关键步骤也落盘：出问题时能靠 app.log 单文件复盘（以前只进界面窗口）
            log(f"  · {kw.get('text','')}")
    except Exception:
        pass


def probe_playable(url, timeout=25.0, ctx=None):
    """添加前先试一下：能拿到真正可播放的流才算这个链接有效。

    按 cookies.txt → 只带 Referer/UA → 完全匿名 依次尝试，第一个成功就收。
    返回 (ok, 标题或原因)。用线程池卡超时，避免某个站点把请求拖死。
    """
    import concurrent.futures as cf

    if is_douyin(url):
        plog(kind='step', text='抖音链接：yt-dlp 匿名/伪 cookie 都过不了签名校验，改用 CDP 真浏览器取流')
        t0 = time.time()
        ex = cf.ThreadPoolExecutor(max_workers=1)
        try:
            r = ex.submit(dy_resolve, url).result(timeout=timeout + 35)
            plog(kind='step', text=f'CDP 取流成功，用时 {time.time() - t0:.1f}s')
            return True, (r.get('title') or '').strip()
        except cf.TimeoutError:
            return False, '抖音页面加载超时（可能弹了验证码），打开一次浏览器再试'
        except Exception as e:
            msg = str(e)[:110] or type(e).__name__
            plog(kind='step', text=f'CDP 取流失败：{msg}')
            return False, msg
        finally:
            ex.shutdown(wait=False)

    if is_kuaishou(url):
        plog(kind='step', text='快手链接：yt-dlp 没有快手解析器，改读分享页自带的 mp4 直链')
        t0 = time.time()
        try:
            r = ks_resolve(url)
            plog(kind='step', text=f'快手取流成功，用时 {time.time() - t0:.1f}s')
            return True, (r.get('title') or '').strip()
        except Exception as e:
            msg = str(e)[:110] or type(e).__name__
            plog(kind='step', text=f'快手取流失败：{msg}')
            return False, msg

    def one(attempt_label, headers, cookiefile, t0):
        opts = {
            'quiet': True,
            'no_warnings': True,
            'skip_download': True,
            'noplaylist': True,
            'cachedir': False,
            'socket_timeout': 8,
            'retries': 1,
            'extractor_retries': 0,
            'ignoreerrors': False,
            'no_color': True,
            'logger': _QuietLogger(),
        }
        if headers:
            opts['http_headers'] = headers
        if cookiefile:
            opts['cookiefile'] = cookiefile
        plog(kind='step', text=f'尝试【{attempt_label}】解析（extractor={extractor_name(url) or "未匹配"}）')
        with yt_dlp.YoutubeDL(opts) as y:
            info = y.extract_info(url, download=False)
        if not info:
            raise RuntimeError('没解析到内容')
        return info

    def work():
        t0 = time.time()
        last_err = '取不到播放流'
        for label, hd, cf in resolve_attempts(url, ctx):
            try:
                info = one(label, hd, cf, t0)
            except Exception as e:
                last_err = (str(e).replace('ERROR: ', '').strip() or type(e).__name__)[:110]
                plog(kind='step', text=f'【{label}】没成：{last_err}')
                continue
            plog(kind='step', text=f'【{label}】成功，用时 {time.time() - t0:.1f}s')
            # 播放列表链接：取第一条
            if info.get('_type') == 'playlist' or (info.get('entries') and not info.get('formats')):
                entries = [e for e in (info.get('entries') or []) if e]
                plog(kind='step', text=f'这是播放列表，共 {len(entries)} 条，取第一条')
                if not entries:
                    return False, '播放列表里没有可播放的条目'
                info = entries[0]
            parts = info.get('requested_formats') or info.get('formats') or [info]
            media = [f for f in parts
                     if (f.get('url') or f.get('manifest_url'))
                     and (f.get('vcodec') not in (None, 'none') or f.get('acodec') not in (None, 'none'))]
            plog(kind='step', text=f'候选流 {len(parts)} 个，其中可播放 {len(media)} 个')
            if not media:
                return False, '没有可播放的音视频流'
            return True, str(info.get('title') or '').strip()
        return False, last_err

    ex = cf.ThreadPoolExecutor(max_workers=1)
    try:
        return ex.submit(work).result(timeout=timeout)
    except cf.TimeoutError:
        return False, '解析超时，这个链接可能取不到播放流'
    except Exception as e:
        msg = str(e).replace('ERROR: ', '').strip()
        low = msg.lower()
        # 常见原因翻成人话，插件里直接显示这句
        if 'unsupported url' in low:
            msg = '这个页面不是视频/音乐页，取不到播放流'
        elif 'private' in low or 'login' in low or 'sign in' in low:
            msg = '需要登录才能拿到播放流'
        elif 'not available' in low or 'unavailable' in low:
            msg = '这条内容当前不可播放（地区限制或已下架）'
        elif 'errno' in low:
            msg = '解析出错了，稍后再试'
        return False, (msg[:110] or type(e).__name__)
    finally:
        ex.shutdown(wait=False)


SITE_LABELS = [
    (r'bilibili\.com', '哔哩哔哩'),
    (r'youtube\.com|youtu\.be', 'YouTube'),
    (r'music\.163\.com', '网易云音乐'),
    (r'y\.qq\.com', 'QQ 音乐'),
    (r'douyin\.com|iesdouyin\.com', '抖音'),
    (r'kuaishou\.com', '快手'),
    (r'ixigua\.com', '西瓜视频'),
    (r'music\.apple\.com', 'Apple Music'),
    (r'vimeo\.com', 'Vimeo'),
    (r'weibo\.com|weibo\.cn', '微博'),
    (r'xiaohongshu\.com|xhslink\.com', '小红书'),
    (r'kuwo\.cn', '酷我音乐'),
    (r'migu\.com', '咪咕音乐'),
    (r'qq\.com', '腾讯视频'),
    (r'iqiyi\.com', '爱奇艺'),
    (r'youku\.com', '优酷'),
    (r'twitch\.tv', 'Twitch'),
    (r'soundcloud\.com', 'SoundCloud'),
]

_EXTRACTORS = None


def extractor_name(url):
    """用 yt-dlp 的站点匹配表看一眼这个域名它认不认识（纯本地正则，不联网）。"""
    global _EXTRACTORS
    try:
        if _EXTRACTORS is None:
            _EXTRACTORS = list(yt_dlp.extractor.gen_extractors())
        for ie in _EXTRACTORS:
            name = getattr(ie, 'IE_NAME', '') or ''
            if name in ('generic', 'Generic') or name.startswith('generic'):
                continue
            if ie.suitable(url):
                return name
    except Exception:
        pass
    return ''


def classify_url(url):
    """判断链接类型、能不能加进歌单。纯本地规则，插件一打开就能立刻显示。"""
    from urllib.parse import urlparse, parse_qs

    u = (url or '').strip()
    if not u:
        return {'kind': 'invalid', 'label': '空链接', 'addable': False,
                'hint': '当前标签页没有可用链接', 'site': ''}

    if not u.lower().startswith('http'):
        return {'kind': 'invalid', 'label': '不是网页链接', 'addable': False,
                'hint': '只能在视频/音乐网页上用这个插件', 'site': ''}

    try:
        pr = urlparse(u)
    except Exception:
        pr = None
    host = ((pr.netloc if pr else '') or '').lower()
    path = ((pr.path if pr else '') or '')
    q = parse_qs(pr.query) if pr else {}
    low = u.lower()
    lowpath = path.lower()

    site = ''
    for pat, name in SITE_LABELS:
        if re.search(pat, host):
            site = name
            break
    if not site:
        site = host.replace('www.', '')

    def out(kind, label, addable, hint):
        return {'kind': kind, 'label': label, 'addable': addable,
                'hint': hint, 'site': site}

    # 1) 直播
    if '/live/' in lowpath or lowpath.startswith('/live') or 'live.bilibili' in host or 'live=1' in lowpath:
        return out('live', '直播页', False,
                   '直播流不是点播内容，加进歌单没法按首播放')

    # 2) 站点首页 / 首页推荐流
    if lowpath in ('', '/') and site != host:
        return out('home', '站点首页', False,
                   '首页是推荐流，打开具体某个视频/某一集再加')

    # 3) 有明确的"某一条内容"标记（抖音弹窗 modal_id、B 站 BV、YouTube v=）
    strong_single = ('modal_id=', '/video/', '/note/', '/song', '/mv/', '/bangumi/play/',
                     '/ep', 'watch?v=', 'youtu.be/', '/videos/', '/clip/', '/audio/',
                     '/short-video/', '/fw/photo/')
    if any(h in low for h in strong_single):
        return out('single', '单条视频/音频', True, '可以加，猫会先试着解析再入歌单')

    # 3) 搜索 / 发现 / 推荐流
    if ('/search' in lowpath or '/results' in lowpath or '/so/' in lowpath
            or 'keyword=' in low or '/discover' in lowpath or '/explore' in lowpath):
        return out('search', '搜索/发现页', False,
                   '这是列表页，不是具体某一条视频')

    # 4) 作者主页 / 用户空间
    if ('/user/' in lowpath or '/@' in lowpath or '/space/' in lowpath or '/channel/' in lowpath
            or '/profile' in lowpath or '/member/' in lowpath
            or host.startswith('space.') or host.startswith('channel.')):
        return out('profile', '用户主页', False,
                   '主页里是很多条视频，取不到单条播放流；请点开具体某一集再加')

    # 5) 播放列表 / 收藏夹 / 合集
    if ('/playlist' in lowpath or '/collection' in lowpath or '/favlist' in lowpath
            or '/medialist' in lowpath or 'list=' in low or '/album' in lowpath
            or '/toplist' in lowpath):
        return out('list', '播放列表/合集', True,
                   '会把列表第一条加进来；想加整张列表得逐条打开')

    # 6) 站点 yt-dlp 认不认识，能识别就按可播处理（详情页多半是单条）
    ex = extractor_name(u)
    if ex:
        return out('single', '单条视频/音频', True,
                   f'可以加（{ex} 支持这个站点），猫会先试着解析')

    return out('unknown', '普通网页', True,
               '不确定是不是视频页，加的时候会先试着解析，解析不出来就不入库')


def build_ctx(raw):
    """把插件发来的登录态整理成歌单里存的一份 ctx（只存，不显示）。"""
    if not isinstance(raw, dict):
        return {}
    out = {}
    ref = str(raw.get('referer') or '').strip()
    if ref:
        out['referer'] = ref[:600]
    ua = str(raw.get('ua') or '').strip()
    if ua:
        out['ua'] = ua[:400]
    cookie = str(raw.get('cookie') or '').strip()
    pairs = raw.get('cookies')
    rich = []
    if isinstance(pairs, list):
        for p in pairs:
            if isinstance(p, (list, tuple)) and len(p) >= 2 and p[0]:
                rich.append({'name': str(p[0]), 'value': str(p[1])})
            elif isinstance(p, dict) and p.get('name'):
                rich.append({'name': str(p['name']), 'value': str(p.get('value', '')),
                             'domain': p.get('domain'), 'path': p.get('path'),
                             'expires': p.get('expires') or p.get('expirationDate'),
                             'secure': p.get('secure'), 'httpOnly': p.get('httpOnly')})
    if not cookie and rich:
        cookie = '; '.join(f"{c['name']}={c['value']}" for c in rich)
    if cookie:
        out['cookie'] = cookie[:60000]      # 别让单条记录无限膨胀
        out['cookie_count'] = len(rich) if rich else cookie.count('=')
    if rich:
        out['raw'] = rich[:300]             # 原始字段（域名/路径/过期），用来写 cookies.txt
    out['saved_at'] = time.strftime('%Y-%m-%d %H:%M:%S')
    return out


class HttpBridge(threading.Thread):
    """只监听 127.0.0.1 的小接口，给浏览器插件加链接用。"""

    def __init__(self, port, inbox, list_getter, notices=None):
        super().__init__(daemon=True)
        self.port = port
        self.inbox = inbox
        self.notices = notices
        self.list_getter = list_getter
        self.server = None

    def run(self):
        import http.server
        bridge = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def _cors(self):
                self.send_header('Access-Control-Allow-Origin', '*')
                self.send_header('Access-Control-Allow-Headers', 'Content-Type')
                self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')

            def do_OPTIONS(self):
                self.send_response(204)
                self._cors()
                self.end_headers()

            def do_GET(self):
                import json as _json
                if self.path.startswith('/list'):
                    body = _json.dumps(bridge.list_getter(), ensure_ascii=False).encode()
                    self.send_response(200)
                    self._cors()
                    self.send_header('Content-Type', 'application/json; charset=utf-8')
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self._cors()
                    self.end_headers()

            def do_POST(self):
                import json as _json
                n = int(self.headers.get('Content-Length') or 0)
                raw = self.rfile.read(n) if n else b'{}'
                try:
                    data = _json.loads(raw.decode('utf-8', 'ignore'))
                except Exception:
                    data = {}

                def reply(code, payload):
                    body = _json.dumps(payload, ensure_ascii=False).encode()
                    self.send_response(code)
                    self._cors()
                    self.send_header('Content-Type', 'application/json; charset=utf-8')
                    self.send_header('Content-Length', str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

                if self.path.startswith('/classify') and data.get('url'):
                    u = normalize_url(str(data['url']).strip())
                    info = classify_url(u)
                    reply(200, dict({'ok': True, 'url': u}, **info))
                    return

                if self.path.startswith('/add') and data.get('url'):
                    url = normalize_url(str(data['url']).strip())
                    t0 = time.time()
                    cls = classify_url(url)
                    # 明确不是"某一条内容"的页面，直接拒，不用等解析超时
                    if not cls['addable']:
                        text = f"{cls['label']}：{cls['hint']}"
                        plog(kind='start', url=url, site=cls['site'], label=cls['label'])
                        plog(kind='step', text='链接类型判定为不可播放，跳过解析')
                        plog(kind='end', url=url, ok=False, ms=int((time.time() - t0) * 1000),
                             text=text)
                        if bridge.notices is not None:
                            bridge.notices.put(text)
                        reply(400, {'ok': False, 'error': text, 'label': cls['label'],
                                    'site': cls['site']})
                        return
                    plog(kind='start', url=url, site=cls['site'], label=cls['label'])
                    ctx = build_ctx(data.get('ctx'))
                    if ctx.get('cookie'):
                        plog(kind='step', text=f'插件带来 cookie {len(ctx["cookie"])} 字节、'
                                               f'{ctx.get("cookie_count", 0)} 条，登录态随歌单一起保存')
                    # 先验证能不能真的播放，播不了就不进歌单
                    ok, msg = probe_playable(url, ctx=ctx)
                    plog(kind='end', url=url, ok=ok, ms=int((time.time() - t0) * 1000),
                         text=msg)
                    if not ok:
                        try:
                            print(f'链接不可播放，已拒绝: {url} | {msg}', flush=True)
                        except Exception:
                            pass
                        if bridge.notices is not None:
                            bridge.notices.put(msg)
                        reply(400, {'ok': False, 'error': msg, 'label': cls['label'],
                                    'site': cls['site']})
                        return
                    bridge.inbox.put((url, data.get('title') or msg or '', ctx))
                    reply(200, {'ok': True, 'title': msg, 'label': cls['label'],
                                'site': cls['site'],
                                'cookie_saved': bool(ctx.get('cookie'))})
                else:
                    reply(400, {'ok': False, 'error': '缺少 url'})

            def log_message(self, *a):
                pass

        try:
            self.server = http.server.ThreadingHTTPServer(('127.0.0.1', self.port), Handler)
            self.server.serve_forever()
        except Exception as e:
            print('本地接收端口未启动：', e)


SETTINGS_PATH = os.path.join(DATA, 'settings.json')
DEFAULT_SETTINGS = {'scale': 0.35, 'autocrop': True, 'startup_hidden': False,
                    'corner': True, 'skin': 'cat', 'auto_skin': True,
                    'autostart': False}
SCALE_CHOICES = [(0.30, '30%（迷你）'), (0.35, '35%（默认，小猫咪）'), (0.40, '40%'),
                 (0.50, '50%'), (0.60, '60%'),
                 (0.75, '75%'), (1.00, '100%（原始大小）'), (1.25, '125%')]

# 自动选外观的规则表（外置，改完重启生效）
SKIN_RULES_PATH = os.path.join(DATA, 'skins_rules.json')


def load_settings():
    s = dict(DEFAULT_SETTINGS)
    try:
        with open(SETTINGS_PATH, 'r', encoding='utf-8') as f:
            d = json.load(f)
        if isinstance(d, dict):
            s.update({k: v for k, v in d.items() if k in DEFAULT_SETTINGS})
    except Exception:
        pass
    try:
        s['scale'] = min(1.5, max(0.3, float(s['scale'])))
    except Exception:
        s['scale'] = 0.35
    s['corner'] = bool(s.get('corner', True))
    if s.get('skin') not in SKIN_ORDER:
        s['skin'] = 'cat'
    # 开机自启以注册表为准：手工删过启动项，界面就不该还显示勾着
    s['autostart'] = autostart_enabled()
    return s


def save_settings(d):
    try:
        with open(SETTINGS_PATH, 'w', encoding='utf-8') as f:
            json.dump(d, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print('设置保存失败', e)


# ---------------- 开机自启（HKCU\...\Run） ----------------
RUN_KEY = r'Software\Microsoft\Windows\CurrentVersion\Run'
RUN_NAME = 'CatPlayer'


def launch_command():
    """自启时执行的命令行：打包版直接跑 exe，源码版用 pythonw 跑脚本。"""
    if getattr(sys, 'frozen', False):
        return '"%s" --boot' % sys.executable
    pyw = os.path.join(os.path.dirname(sys.executable), 'pythonw.exe')
    if not os.path.isfile(pyw):
        pyw = sys.executable
    return '"%s" "%s" --boot' % (pyw, os.path.abspath(__file__))


def autostart_enabled():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            v, _ = winreg.QueryValueEx(k, RUN_NAME)
            return bool(str(v).strip())
    except Exception:
        return False


def set_autostart(on):
    """写/删注册表启动项，返回 (是否成功, 失败原因)。"""
    import winreg
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            if on:
                winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, launch_command())
            else:
                try:
                    winreg.DeleteValue(k, RUN_NAME)
                except FileNotFoundError:
                    pass
                except OSError:
                    pass
        return True, ''
    except Exception as e:
        return False, str(e)


def make_tray_icon():
    """托盘图标：一只小橘猫头，跟窗口里的造型一致。"""
    from PySide6.QtGui import QIcon
    pm = QPixmap(64, 64)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(64 / 100.0, 64 / 100.0)
    p.setPen(QPen(LINE, 3.2))
    p.setBrush(FUR)
    for pts in (((14, 34), (22, 6), (38, 24)), ((86, 34), (78, 6), (62, 24))):
        p.drawPolygon(QPolygonF([QPointF(*pts[0]), QPointF(*pts[1]), QPointF(*pts[2])]))
    p.drawEllipse(QRectF(8, 18, 84, 70))
    p.setPen(Qt.NoPen)
    p.setBrush(QColor('#FFF3E0'))
    p.drawEllipse(QRectF(30, 58, 40, 24))
    p.setBrush(EYE)
    p.drawEllipse(QRectF(28, 36, 13, 15))
    p.drawEllipse(QRectF(59, 36, 13, 15))
    p.setBrush(NOSE)
    p.drawEllipse(QRectF(45, 56, 10, 7))
    p.end()
    return QIcon(pm)


class SettingsDialog(QDialog):
    """设置窗：缩放比率 + 几个开关。"""

    def __init__(self, parent, settings):
        super().__init__(parent, Qt.FramelessWindowHint | Qt.Dialog | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedSize(380, 344)
        self.setWindowTitle('设置')
        self.settings = dict(settings)

        self.panel = QWidget(self)
        self.panel.setGeometry(0, 0, 380, 344)
        self.panel.setStyleSheet(f'''
            QWidget {{ background: {BOARD.name()}; border-radius: 18px; }}
            QLabel {{ color: {TEXT.name()}; font-family: "Microsoft YaHei UI"; font-size: 13px;
                      background: transparent; }}
            QComboBox {{ background: #FFF7EA; color: {TEXT.name()}; border: 1.6px solid {BOARD_DK.name()};
                         border-radius: 9px; padding: 4px 8px; font-family: "Microsoft YaHei UI";
                         font-size: 13px; }}
            QComboBox QAbstractItemView {{ background: #FFF7EA; color: {TEXT.name()};
                         selection-background-color: #FFD79B; font-size: 13px; }}
            QCheckBox {{ color: {TEXT.name()}; font-family: "Microsoft YaHei UI"; font-size: 13px;
                         background: transparent; spacing: 8px; }}
            QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: 5px;
                         border: 1.6px solid {BOARD_DK.name()}; background: #FFF7EA; }}
            QCheckBox::indicator:checked {{ background: {FUR.name()}; border-color: {LINE.name()}; }}
            QPushButton {{ background: {FUR.name()}; color: #FFFFFF; border: none; border-radius: 10px;
                         font-family: "Microsoft YaHei UI"; font-size: 13px; padding: 7px 0; }}
            QPushButton:hover {{ background: #FFB86B; }}
        ''')

        lay = QVBoxLayout(self.panel)
        lay.setContentsMargins(22, 18, 22, 16)
        lay.setSpacing(12)

        title = QLabel('设置')
        f = QFont('Microsoft YaHei UI')
        f.setPixelSize(17)
        f.setBold(True)
        title.setFont(f)
        lay.addWidget(title)

        from PySide6.QtWidgets import QComboBox
        row = QHBoxLayout()
        row.addWidget(QLabel('猫咪大小'))
        self.scale_box = QComboBox()
        for val, label in SCALE_CHOICES:
            self.scale_box.addItem(label, val)
        cur = min(SCALE_CHOICES, key=lambda x: abs(x[0] - float(self.settings.get('scale', 0.35))))
        self.scale_box.setCurrentIndex(SCALE_CHOICES.index(cur))
        row.addWidget(self.scale_box, 1)
        lay.addLayout(row)

        self.corner_chk = QCheckBox('待在屏幕右下角（桌面宠物）')
        self.corner_chk.setChecked(bool(self.settings.get('corner', True)))
        lay.addWidget(self.corner_chk)

        self.crop_chk = QCheckBox('自动裁剪黑边')
        self.crop_chk.setChecked(bool(self.settings.get('autocrop', True)))
        lay.addWidget(self.crop_chk)

        self.hidden_chk = QCheckBox('启动后隐藏到托盘（点图标再出来）')
        self.hidden_chk.setChecked(bool(self.settings.get('startup_hidden', False)))
        lay.addWidget(self.hidden_chk)

        self.autostart_chk = QCheckBox('开机自动启动（启动后躲在托盘，不弹窗）')
        self.autostart_chk.setChecked(bool(self.settings.get('autostart', False)))
        lay.addWidget(self.autostart_chk)

        lay.addStretch(1)
        btns = QHBoxLayout()
        cancel = QPushButton('取消')
        cancel.setStyleSheet(f'QPushButton {{ background: #FFF7EA; color: {TEXT.name()}; }}')
        ok = QPushButton('保存')
        btns.addWidget(cancel)
        btns.addWidget(ok)
        lay.addLayout(btns)
        cancel.clicked.connect(self.reject)
        ok.clicked.connect(self.accept)

    def result_settings(self):
        d = dict(self.settings)
        d['scale'] = float(self.scale_box.currentData())
        d['corner'] = self.corner_chk.isChecked()
        d['autocrop'] = self.crop_chk.isChecked()
        d['startup_hidden'] = self.hidden_chk.isChecked()
        d['autostart'] = self.autostart_chk.isChecked()
        return d

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(BOARD_DK, 3))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(1.5, 1.5, self.width() - 3, self.height() - 3), 18, 18)


class ProbeLogWindow(QWidget):
    """链接探测日志：插件每次加链接的判定、解析步骤、耗时、结果，实时滚动显示。"""

    def __init__(self, parent=None):
        super().__init__(parent, Qt.Tool | Qt.WindowStaysOnTopHint | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedSize(560, 380)
        self.setWindowTitle('播放探测日志')
        self.ok_count = 0
        self.fail_count = 0
        self.play_ok = 0
        self.play_fail = 0
        self._drag = None

        from PySide6.QtWidgets import QPlainTextEdit
        self.panel = QWidget(self)
        self.panel.setGeometry(0, 0, 560, 380)
        self.panel.setStyleSheet(f'''
            QWidget {{ background: {BOARD.name()}; border-radius: 16px; }}
            QLabel {{ color: {TEXT.name()}; font-family: "Microsoft YaHei UI"; font-size: 13px;
                      background: transparent; }}
            QPushButton {{ background: #FFF7EA; color: {TEXT.name()};
                           border: 1.4px solid {BOARD_DK.name()}; border-radius: 8px;
                           font-family: "Microsoft YaHei UI"; font-size: 12px; padding: 3px 10px; }}
            QPushButton:hover {{ background: #FFE9C6; }}
            QPlainTextEdit {{ background: #4A2413; color: #FFE6BE; border: none; border-radius: 10px;
                              font-family: Consolas, "Microsoft YaHei UI"; font-size: 12px;
                              padding: 8px; selection-background-color: #8A4A22; }}
        ''')

        lay = QVBoxLayout(self.panel)
        lay.setContentsMargins(16, 12, 16, 14)
        lay.setSpacing(8)

        head = QHBoxLayout()
        t = QLabel('播放探测日志')
        f = QFont('Microsoft YaHei UI')
        f.setPixelSize(15)
        f.setBold(True)
        t.setFont(f)
        head.addWidget(t)
        self.stat = QLabel('入库 成功0/拒绝0 · 播放 成功0/失败0')
        self.stat.setStyleSheet(f'color: #A9764C; font-size: 12px;')
        head.addWidget(self.stat)
        head.addStretch(1)
        clear = QPushButton('清空')
        clear.clicked.connect(self.clear)
        head.addWidget(clear)
        lay.addLayout(head)

        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        self.view.setLineWrapMode(QPlainTextEdit.WidgetWidth)
        self.view.setMaximumBlockCount(600)
        lay.addWidget(self.view, 1)

        hint = QLabel('站点 → 解析 → 选流 → 直链 → mpv', self)
        hint.setStyleSheet('color: #A9764C; font-size: 11px; background: transparent;')
        lay.addWidget(hint)

        if LOG_HUB is not None:
            LOG_HUB.added.connect(self.on_entry)
            for e in list(LOG_HUB.buffer):      # 回放窗口打开前的记录
                self.on_entry(e)

    # ---- 日志渲染 ----
    def resize_panel(self, w, h):
        """贴到歌单下面时改成和歌单一样的宽度。"""
        w = max(320, int(w))
        h = max(200, int(h))
        if self.width() == w and self.height() == h:
            return
        self.setFixedSize(w, h)
        self.panel.setGeometry(0, 0, w, h)

    def on_entry(self, e):
        kind = e.get('kind')
        t = e.get('t', '')
        if kind in ('start', 'pstart'):
            tag = '入库' if kind == 'start' else '播放'
            site = e.get('site') or ''
            label = e.get('label') or ''
            url = e.get('url') or ''
            if len(url) > 74:
                url = url[:74] + '…'
            head = f'{t}  ── [{tag}] {e.get("text") or ""}'
            if site or label:
                head += f'  [{site}{" · " + label if label else ""}]'
            self.view.appendPlainText(head)
            self.view.appendPlainText(f'          {url}')
        elif kind in ('step', 'pstep'):
            self.view.appendPlainText(f'          · {e.get("text", "")}')
        elif kind in ('end', 'pend'):
            ok = bool(e.get('ok'))
            if kind == 'end':
                if ok:
                    self.ok_count += 1
                else:
                    self.fail_count += 1
                mark = '✔ 已加入歌单' if ok else '✘ 拒绝入库'
            else:
                if ok:
                    self.play_ok += 1
                else:
                    self.play_fail += 1
                mark = '▶ 出流成功' if ok else '✘ 播放探测失败'
            self.stat.setText(f'入库 成功{self.ok_count}/拒绝{self.fail_count} · '
                              f'播放 成功{self.play_ok}/失败{self.play_fail}')
            self.view.appendPlainText(f'{t}  {mark}  {e.get("ms", 0)}ms  {e.get("text", "")}')
            self.view.appendPlainText('')
        self.view.verticalScrollBar().setValue(self.view.verticalScrollBar().maximum())

    def clear(self):
        self.view.clear()
        self.ok_count = self.fail_count = 0
        self.play_ok = self.play_fail = 0
        self.stat.setText('入库 成功0/拒绝0 · 播放 成功0/失败0')

    # ---- 圆角描边 + 拖动 ----
    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(BOARD_DK, 3))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(1.5, 1.5, self.width() - 3, self.height() - 3), 16, 16)

    def mousePressEvent(self, ev):
        self._drag = ev.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, ev):
        if self._drag is not None:
            self.move(ev.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, ev):
        self._drag = None


class CatPlayer(QWidget):
    def __init__(self, url=None):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle('猫头播放器')

        self.settings = load_settings()
        self.skin_rules = load_rules(SKIN_RULES_PATH)
        self.scale = float(self.settings['scale'])
        self.resize(max(1, round(W * self.scale)), max(1, round(H * self.scale)))

        g = geometry(W, H)
        self.base_mouth = g['mouth']
        # mpv 画面比挖洞椭圆内缩 4px：mpv 的原生窗口偶尔会压到皮肤层上面，
        # 内缩后即使溢出也落在椭圆内部，不会在脸上露出矩形直角。
        self.mouth_pad = -4
        self.mouth_rect = self._scaled_mouth()
        self.mouth = MouthArea(self, self.mouth_rect, self.mouth_pad)
        self.skin = CatSkin((W, H), self.scale)
        self.skin.move(self.pos())
        self.skin.drag_to.connect(self.on_drag)
        self.skin.dbl.connect(self.toggle_playlist)
        self.skin.wheel.connect(self.on_wheel)
        self.skin.bell.connect(self.toggle_playlist)
        self.skin.mute_toggled.connect(self.toggle_mute)
        self.skin.lips_toggled.connect(self.toggle_mouth)
        self.skin.hide_clicked.connect(self.hide_to_tray)
        self.skin.settings_clicked.connect(self.open_settings)
        self.skin.skin_changed.connect(self.on_skin_changed)
        want_skin = self.settings.get('skin', 'cat')
        if want_skin != 'cat':
            self.skin.set_skin(want_skin)
        self.skin.show()

        # 歌单 + 本地接收端（浏览器插件往这里塞链接）
        self.playlist = Playlist(os.path.join(DATA, 'playlist.json'))
        self.plist_win = None
        self.inbox = queue.Queue()
        self.notices = queue.Queue()      # 插件那边被拒的链接，轮到 UI 线程去提示
        self.bridge = HttpBridge(8765, self.inbox,
                                 lambda: [{'url': i['url'], 'title': i['title']}
                                          for i in self.playlist.items],
                                 self.notices)
        self.bridge.start()
        self.inbox_timer = QTimer(self)
        self.inbox_timer.timeout.connect(self.drain_inbox)
        self.inbox_timer.start(400)

        self.mpv = None
        self.ipc = None
        self.thread = None
        self._drag = None
        self.custom_text = None
        self.cues = []
        self.autocrop_on = bool(self.settings.get('autocrop', True))
        self.muted = False
        self.mouth_shut = False
        self._modal = 0          # >0 表示有对话框/菜单开着，暂停置顶强化
        self.probe_win = None    # 链接探测日志窗（按需创建）
        self.queue_on = False    # 顺序播放模式
        self._pipe_seq = 1       # mpv IPC 管道名每次起播都换一个，避免复用旧管道
        self._cur_pipe = ''      # 当前这条管道名（断连重连时要用）
        self._gen = 0            # 解析代次：只有最新一次的解析结果才算数
        self._threads = []       # 未结束的解析线程（防止 Qt 提前析构导致整进程挂掉）
        self._mpv_t0 = None      # 本次 mpv 启动时刻（用来判断"起了但放不出来"）
        self._load_t0 = None     # 本次加载开始时刻（用来兜底解析超时）
        self.cur_url = None
        self._loading = False
        self._load_name = ''
        self._load_step = 0
        self._load_shown = 0

        self.tick_timer = QTimer(self)
        self.tick_timer.timeout.connect(self.poll_time)
        self.tick_timer.start(180)

        t = QTimer(self)
        t.timeout.connect(self.keep_on_top)
        t.start(900)

        if self.settings.get('corner'):
            QTimer.singleShot(0, self.snap_corner)

        if url:
            QTimer.singleShot(300, lambda: self.play(url))

    def on_drag(self, pos):
        """拖猫：猫自己移动，歌单和贴底的日志窗按相对位置跟随（见 moveEvent）。"""
        self.move(pos)
        self.sync_children()

    # ---- 缩放 ----
    def _scaled_mouth(self):
        r = self.base_mouth.toRect()
        s = self.scale
        out = QRect(round(r.x() * s), round(r.y() * s),
                    round(r.width() * s), round(r.height() * s))
        return out.adjusted(4, 4, -4, -4)

    def sync_children(self):
        """皮肤层和嘴部窗口永远跟主窗口同位置，缩放/拖动后都要对齐。"""
        self.skin.move(self.pos())
        self.mouth.setGeometry(self._scaled_mouth())

    def choose_skin(self, key):
        """手动换肤（托盘菜单 / 命令行）：当前这条记成"手动指定"，自动判定不再覆盖它。"""
        self.skin.set_skin(key)
        it = self.playlist.get(self.cur_url or '')
        if it is not None:
            it['skin'] = self.skin.skin_key
            it['skin_manual'] = True
            self.playlist.save()
        self.flash('外观：' + SKIN_LABELS.get(key, key))

    def toggle_auto_skin(self, checked=None):
        on = (not self.settings.get('auto_skin', True)) if checked is None else bool(checked)
        self.settings['auto_skin'] = on
        save_settings(self.settings)
        self.flash('自动选外观：' + ('开' if on else '关'))

    def toggle_autostart(self, checked=None):
        """托盘里的开关：写注册表 Run 项，成功后同步设置文件。"""
        want = (not self.settings.get('autostart', False)) if checked is None else bool(checked)
        ok, err = set_autostart(want)
        if not ok:
            log('开机自启写入失败: ' + err)
            self.flash('自启没设上 · 可能被安全软件拦了', 60)
            return
        self.settings['autostart'] = want
        save_settings(self.settings)
        plog(kind='pstep', text='开机自启：' + ('已开启' if want else '已关闭'))
        self.flash('开机自启：' + ('开' if want else '关'))

    def auto_pick_skin(self, info, title=''):
        """按链接类型自动选外观：手动指定 > 规则打分 > 兜底。"""
        item = self.playlist.get(self.cur_url or '')
        if item is not None and item.get('skin_manual'):
            key = skins.norm_skin(item.get('skin'))
            hit = '手动指定'
        elif not self.settings.get('auto_skin', True):
            key, hit = 'cat', '自动选外观已关闭'
        else:
            key, hit = judge_skin(self.cur_url or '', info, title, self.skin_rules)
        if item is not None and not item.get('skin_manual'):
            if item.get('skin') != key:
                item['skin'] = key
                self.playlist.save()
        if key != self.skin.skin_key:
            self.skin.set_skin(key)
        plog(kind='pstep', text=f'外观自动选择：{SKIN_LABELS.get(key, key)}（{hit}）')
        return key

    def on_skin_changed(self, key):
        """换肤后把 mpv 的画面区挪到新皮肤报的屏幕位置（mpv 不用重启）。"""
        self.settings['skin'] = key
        save_settings(self.settings)
        self.base_mouth = QRectF(self.skin.g['mouth'])
        self.mouth.setGeometry(self._scaled_mouth())
        if self.isVisible() and not getattr(self, 'mouth_shut', False):
            self.mouth.show()
        print('换肤:', key)

    def apply_scale(self, scale):
        scale = min(1.5, max(0.3, float(scale)))
        if abs(scale - self.scale) < 1e-6:
            return
        pos = self.pos()
        self.scale = scale
        self.resize(max(1, round(W * scale)), max(1, round(H * scale)))
        self.skin.set_scale(scale)
        self.skin.move(pos)
        self.mouth.setGeometry(self._scaled_mouth())
        self.settings['scale'] = scale
        save_settings(self.settings)
        if self.settings.get('corner'):
            self.snap_corner()
        # 缩放后不再把歌单拽回固定位置，保持用户摆好的相对位置

    # ---- 贴在屏幕右下角（桌面宠物） ----
    def snap_corner(self, margin=6):
        """把猫摆到工作区右下角；工作区已排除任务栏，不会压在任务栏下面。"""
        try:
            from PySide6.QtGui import QGuiApplication
            scr = QGuiApplication.screenAt(self.geometry().center()) or QGuiApplication.primaryScreen()
            av = scr.availableGeometry()
            x = av.right() - self.width() - margin
            y = av.bottom() - self.height() - margin
            x = max(av.left(), x)
            y = max(av.top(), y)
            self.move(x, y)
            self.sync_children()
        except Exception as e:
            print('贴右下角失败', e)

    # ---- 托盘 ----
    def hide_to_tray(self):
        if self.plist_win:
            self.plist_win.hide()
        if getattr(self, '_probe_docked', False) and self.probe_win:
            self.probe_win.hide()
            self._probe_docked = False
            if self.plist_win:
                self.plist_win.set_log_open(False)
        self.mouth.hide()
        self.skin.hide()
        self.hide()

    def show_from_tray(self):
        self.show()
        self.skin.show()
        if not self.mouth_shut:
            self.mouth.show()
        if self.settings.get('corner'):
            self.snap_corner()
        self.sync_children()
        self.keep_on_top()

    def toggle_visible(self):
        if self.isVisible():
            self.hide_to_tray()
        else:
            self.show_from_tray()

    def set_tray(self, tray):
        self.tray = tray

    # ---- 弹窗/菜单期间：暂停置顶强化 ----
    # 猫窗和皮肤层都是 WS_EX_TOPMOST，且每 0.9s 被 SetWindowPos 顶一次，
    # 后开的对话框会被压在下面；mpv 画面更是独立 HWND。所以弹窗期间：
    # 藏掉 mpv 画面、停掉置顶强化，让对话框真正落在最上层。
    def enter_modal(self):
        self._modal += 1
        if self._modal == 1:
            self.mouth.hide()

    def exit_modal(self):
        self._modal = max(0, self._modal - 1)
        if self._modal == 0:
            if not self.mouth_shut and self.isVisible():
                self.mouth.show()
            self.keep_on_top()

    # ---- 链接探测日志 ----
    def open_probe_log(self):
        """非模态，可以一直开着看插件加链接的实时流程。"""
        if self.probe_win is None:
            self.probe_win = ProbeLogWindow(None)
            self.probe_win.move(max(20, self.x() - 580), self.y() + 40)
            self._probe_docked = False
        self.probe_win.show()
        self.probe_win.raise_()
        self.probe_win.activateWindow()

    # ---- 歌单底部「探测日志」按钮：展开后紧贴歌单窗下方 ----
    def dock_probe_under_playlist(self):
        if self.probe_win is None or self.plist_win is None:
            return
        pw = self.plist_win
        w = pw.width()
        h = max(240, min(320, self.probe_win.height()))
        self.probe_win.resize_panel(w, h)
        self.probe_win.move(pw.x(), pw.y() + pw.height() - 2)
        self._probe_docked = True
        pw.set_log_open(True)

    def _follow_playlist_move(self):
        """歌单窗被拖动或高度变了，贴着的日志窗跟着走。"""
        if getattr(self, '_probe_docked', False) and self.probe_win and self.probe_win.isVisible():
            self.dock_probe_under_playlist()

    def toggle_probe_from_playlist(self):
        if self.probe_win is None:
            self.probe_win = ProbeLogWindow(None)
        if self.probe_win.isVisible() and getattr(self, '_probe_docked', False):
            self.probe_win.hide()
            self._probe_docked = False
            if self.plist_win:
                self.plist_win.set_log_open(False)
            return
        self._probe_docked = True
        self.probe_win.show()
        self.dock_probe_under_playlist()
        self.probe_win.raise_()
        if self.plist_win:
            self.plist_win.raise_()       # 歌单压在日志上面，按钮不被挡
        self.probe_win.activateWindow()

    # ---- 设置 ----
    def open_settings(self):
        dlg = SettingsDialog(None, self.settings)
        dlg.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        dlg.move(self.x() + (self.width() - dlg.width()) // 2, self.y() + 40)
        log('打开设置窗 %s' % dlg.geometry())
        self.enter_modal()
        try:
            dlg.show()
            dlg.raise_()
            dlg.activateWindow()
            result = dlg.exec()
        finally:
            self.exit_modal()
        if result == QDialog.Accepted:
            d = dlg.result_settings()
            self.settings.update(d)
            save_settings(self.settings)
            self.apply_scale(d['scale'])
            self.autocrop_on = bool(d['autocrop'])
            self.settings['corner'] = bool(d['corner'])
            save_settings(self.settings)
            if self.settings['corner']:
                self.snap_corner()
            ok, err = set_autostart(bool(d.get('autostart')))
            if ok:
                self.settings['autostart'] = bool(d.get('autostart'))
                save_settings(self.settings)
                self.flash('设置已保存')
            else:
                log('开机自启写入失败: ' + err)
                self.flash('自启没设上 · 可能被安全软件拦了', 60)

    # ---- 歌单 ----
    def drain_inbox(self):
        while True:
            try:
                url, title, ctx = self.inbox.get_nowait()
            except queue.Empty:
                break
            except ValueError:
                continue
            self.add_to_playlist(url, title, ctx)
        while True:
            try:
                reason = self.notices.get_nowait()
            except queue.Empty:
                return
            # 播不了的链接直接挡在歌单外，牌子给一句短提示
            brief = str(reason).strip()
            if len(brief) > 20:
                brief = brief[:20] + '…'
            log('插件拒绝提示: ' + brief)
            self.flash('播不了 · ' + brief, 60)

    def add_to_playlist(self, url, title='', ctx=None):
        added = self.playlist.add(url, title, ctx)
        if self.plist_win:
            self.plist_win.refresh()
        print(('已加入歌单: ' if added else '歌单里已有: ') + (title or url))
        # 插件那边点一下，猫这边要有回执，否则不知道到底收没收到
        name = (title or url)
        if len(name) > 16:
            name = name[:16] + '…'
        self.flash(('已加入歌单 · ' + name) if added else ('歌单已有 · ' + name))
        if added and self.mpv is None:
            self.play(url)

    def toggle_playlist(self):
        if self.plist_win and self.plist_win.isVisible():
            self.plist_win.hide()
            # 贴在底下的日志窗一起收起来
            if getattr(self, '_probe_docked', False) and self.probe_win:
                self.probe_win.hide()
                self._probe_docked = False
                self.plist_win.set_log_open(False)
            return
        if not self.plist_win:
            self.plist_win = PlaylistWindow(self.playlist)
            self.plist_win.picked.connect(self.play)
            self.plist_win.play_all.connect(self.play_all)
            self.plist_win.toast.connect(self.flash)
            self.plist_win.probe_toggle.connect(self.toggle_probe_from_playlist)
            self.plist_win.moved.connect(self._follow_playlist_move)
        self.plist_win.refresh()
        self.plist_win.move(self.x() + self.width() + 8, self.y() + 120)
        self.plist_win.show()
        self.plist_win.raise_()
        try:
            import ctypes
            ctypes.windll.user32.SetWindowPos(int(self.plist_win.winId()), -1, 0, 0, 0, 0, 0x13)
        except Exception:
            pass

    def on_wheel(self, delta):
        if self.ipc:
            self.ipc.cmd(['add', 'volume', 2 if delta > 0 else -2])

    def toggle_pause(self):
        """播放 / 暂停（右键菜单和托盘用）。IPC 那条管道断了就顺手重连一次。"""
        if not self.ipc or not getattr(self.ipc, 'alive', False):
            if self.mpv is not None and self.mpv.poll() is None:
                try:
                    self.ipc = Ipc(self._cur_pipe or (r'\\.\pipe\catplayer_%d' % os.getpid()))
                    self.flash('已连上播放器')
                except Exception:
                    self.flash('播放控制断开，先点停止再重播')
                return
            self.flash('还没在播放')
            return
        # 用缓存值取反并立刻更新界面，避免 0.2 秒内连点互相抵消
        target = not self.ipc.paused
        self.ipc.cmd(['set', 'pause', 'yes' if target else 'no'])
        self.ipc.paused = target
        self.skin.set_playing(not target)
        self.flash('暂停' if target else '播放')

    def toggle_mute(self):
        """静音开关：mpv 的 mute 属性，跟音量互不影响。"""
        self.muted = not self.muted
        if self.ipc and getattr(self.ipc, 'alive', False):
            self.ipc.cmd(['set', 'mute', 'yes' if self.muted else 'no'])
        self.skin.set_muted(self.muted)
        self.flash('已静音' if self.muted else '取消静音')

    def toggle_mouth(self):
        """合嘴 / 张嘴：合上时把嘴部画面一起藏起来，只剩一道闭唇线。"""
        self.mouth_shut = not self.mouth_shut
        self.skin.set_mouth_shut(self.mouth_shut)
        if self.mouth_shut:
            self.mouth.hide()
        else:
            self.mouth.show()
        # 嘴洞是画在皮肤上的镂空，状态变了要重算一次窗口掩码
        QTimer.singleShot(30, self.skin._apply_mask)
        self.flash('合上嘴' if self.mouth_shut else '张开嘴')

    def flash(self, msg, frames=24):
        """在牌子位置临时浮出一行状态提示（默认 1.2 秒，报错给久一点）。"""
        log('flash: ' + msg)
        self.skin.flash_text = msg
        self.skin.flash_frames = frames
        self.skin.update()

    def poll_time(self):
        if self._loading:
            self._load_shown += 1
            if self._load_shown % 3 == 0:      # 约 0.5 秒走一格点点
                self._load_step += 1
                self.skin.set_text(self._loading_text())
        # 解析卡死兜底：抖音 CDP 之类偶尔长时间不返回，别让顺序播放定格在这一首
        if self._loading and getattr(self, '_load_t0', None) \
                and time.time() - self._load_t0 > 65:
            self._load_t0 = None
            self._gen = getattr(self, '_gen', 0) + 1      # 让迟到的结果作废
            plog(kind='pstep', text='解析超过 65 秒没有结果，按失败处理，跳过这一首')
            self.end_loading()
            self.skin.set_text('这首取不到流')
            if self.queue_on:
                QTimer.singleShot(800, self.next_song)
        # mpv 放完就退出了：进程消失 = 一条播完，顺序播放时接着下一首
        if self.mpv is not None and self.mpv.poll() is not None:
            proc = self.mpv
            self.mpv = None
            self.ipc = None
            print(f'mpv 已退出 code={proc.returncode}', flush=True)
            self.skin.set_playing(False)
            self.skin.set_mouth_mode('idle')
            self.mouth.set_mode('idle')
            self.mouth.set_paused(False)
            if self.queue_on:
                self.next_song()
            return
        if not self.ipc or not getattr(self.ipc, 'alive', False):
            return
        # 起了 mpv 但 30 秒拿不到时间轴：直链失效/卡在缓冲，顺序播放时跳过
        if (self.queue_on and getattr(self, '_mpv_t0', None) and self.mpv is not None
                and getattr(self.ipc, 'time_pos', None) is None
                and time.time() - self._mpv_t0 > 30):
            self._mpv_t0 = None
            plog(kind='pstep', text='起播 30 秒没有时间进度，判定这条流放不出来，跳下一首')
            self.stop()
            QTimer.singleShot(600, self.next_song)
            return
        # 播放 / 暂停状态以 mpv 为准，反推到界面（牙齿图标、嘴部动画都跟它走）
        paused = bool(getattr(self.ipc, 'paused', False))
        if paused == self.skin.playing:
            self.skin.set_playing(not paused)
        self.mouth.set_paused(paused)
        if not self.cues:
            return
        t = getattr(self.ipc, 'time_pos', None)
        if isinstance(t, float):
            self.skin.set_time(t)

    def keep_on_top(self):
        if getattr(self, '_modal', 0):
            return          # 有对话框开着，别再把自己顶到最上层
        if self.probe_win and self.probe_win.isVisible():
            return          # 日志窗开着时也别抢它的层级
        self.raise_()
        self.skin.raise_()
        # raise_() 有时压不住 mpv 的原生子窗口，用 Win32 把皮肤钉在最上层
        try:
            import ctypes
            ctypes.windll.user32.SetWindowPos(int(self.skin.winId()), -1, 0, 0, 0, 0, 0x13)
        except Exception:
            pass

    def moveEvent(self, ev):
        if hasattr(self, 'skin'):
            self.skin.move(self.pos())
        # 拖着猫走时，歌单和贴底的探测日志跟着一起平移，相对位置不变
        prev = getattr(self, '_last_pos', None)
        cur = self.pos()
        self._last_pos = cur
        if prev is not None and cur != prev and not getattr(self, '_child_sync', False):
            delta = cur - prev
            pw = getattr(self, 'plist_win', None)
            self._child_sync = True
            try:
                if pw is not None and pw.isVisible():
                    pw.move(pw.pos() + delta)
                probe = getattr(self, 'probe_win', None)
                if (probe is not None and probe.isVisible()
                        and getattr(self, '_probe_docked', False)):
                    self._follow_playlist_move()
            finally:
                self._child_sync = False
        super().moveEvent(ev)

    def enterEvent(self, ev):
        self.skin.hover = 1.025
        self.skin.update()

    def leaveEvent(self, ev):
        self.skin.hover = 1.0
        self.skin.update()

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            self._drag = ev.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, ev):
        if self._drag is not None:
            self.move(ev.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, ev):
        self._drag = None

    def mouseDoubleClickEvent(self, ev):
        self.ask_url()

    def wheelEvent(self, ev):
        if self.ipc:
            self.send_ipc(['add', 'volume', 2 if ev.angleDelta().y() > 0 else -2])

    def ask_url(self):
        # 对话框居中于屏幕，父窗口传 None；弹窗期间藏掉 mpv 画面并停掉置顶强化，
        # 否则嘴部原生画面和猫窗会把输入框压住。
        self.enter_modal()
        try:
            text, ok = QInputDialog.getText(None, '猫头播放器', '粘贴视频 / 音乐链接：')
        finally:
            self.exit_modal()
        if ok and text.strip():
            self.play(text.strip())

    def ask_text(self):
        self.enter_modal()
        try:
            text, ok = QInputDialog.getText(None, '牌子文字', '输入要显示的文字：',
                                            text=self.skin.text)
        finally:
            self.exit_modal()
        if ok:
            self.custom_text = text.strip() or None
            self.skin.set_text(self.custom_text or '')

    def follow_title(self):
        self.custom_text = None
        self.skin.set_text(self._last_title)

    _last_title = '平安喜乐'

    # ---- 播放 / 顺序播放 ----
    def play(self, url):
        """单条播放：手动点某一条，退出顺序播放模式。"""
        self.queue_on = False
        self.cur_url = url
        self.start_url(url)

    def play_all(self):
        """歌单顺序播放：从第一条开始，一条放完自动接下一首。"""
        items = self.playlist.items
        if not items:
            self.flash('歌单还是空的')
            return
        self.queue_on = True
        self.cur_url = items[0]['url']
        self.flash(f'顺序播放 · 共 {len(items)} 首')
        self.start_url(self.cur_url)

    def next_song(self):
        """顺序播放里推进到下一首；到末尾就收尾。"""
        items = self.playlist.items
        urls = [i['url'] for i in items]
        if self.cur_url not in urls:
            self.queue_on = False
            return False
        i = urls.index(self.cur_url) + 1
        if i >= len(urls):
            self.queue_on = False
            self.flash('歌单已放完')
            return False
        self.cur_url = urls[i]
        self.flash(f'下一首 · {i + 1}/{len(urls)}')
        self.start_url(self.cur_url, auto=True)
        return True

    def start_url(self, url, auto=False):
        url = normalize_url(url)
        self.stop()
        self.begin_loading(url)
        idx = ''
        urls = [i['url'] for i in self.playlist.items]
        if url in urls:
            idx = f'第 {urls.index(url) + 1}/{len(urls)} 首'
        site = site_of(url)[0]
        self._play_t0 = time.time()
        plog(kind='pstart', url=url, site=site, label='顺序播放' if auto else '',
             text=f'开始取播放地址 {idx}'.strip())
        item = self.playlist.get(url)
        ctx = (item.get('ctx') if item else {}) or {}
        hd = ctx_headers(ctx, with_cookie=False)
        if ctx.get('cookie'):
            plog(kind='pstep', text=f'带上歌单里存的登录态：cookie {len(ctx.get("cookie", ""))} 字节、'
                                    f'referer {"有" if hd.get("Referer") else "无"}')
        else:
            plog(kind='pstep', text='歌单里没存登录态，按匿名请求解析')
        self.thread = ResolveThread(url, ctx)
        self._gen = getattr(self, '_gen', 0) + 1
        gen = self._gen
        self.thread.done.connect(lambda i, e, g=gen: self.on_resolved(i, e, g))
        self.thread.start()
        # 旧线程最近一次解析可能还没收尾，留着引用别让 Qt 提前析构（否则 QThread 报
        # "Destroyed while thread is still running" 整进程直接挂掉）
        self._threads = [t for t in getattr(self, '_threads', []) if t.isRunning()]
        self._threads.append(self.thread)

    # ---- 加载态：牌子报进度 + 嘴里跳音柱 ----
    def begin_loading(self, url):
        name = ''
        for it in self.playlist.items:
            if it['url'] == url:
                name = it.get('title') or ''
                break
        if not name:
            try:
                from urllib.parse import urlparse
                name = urlparse(url).hostname or url
            except Exception:
                name = url
        self._loading = True
        self._load_t0 = time.time()
        self._load_name = name
        self._load_step = 0
        self._load_shown = 0
        self.mouth.set_mode('loading')
        self.skin.set_mouth_mode('video')   # 让皮肤只留洞，别再画舌头盖住动画
        self.skin.set_loading(True)
        self.skin.set_text(self._loading_text())

    def _loading_text(self):
        dots = '·' * (self._load_step % 4)
        return f'正在加载 · {self._load_name}{dots}'

    def end_loading(self):
        if not self._loading:
            return
        self._loading = False
        self.skin.set_loading(False)
        self.mouth.set_mode('idle')
        self.skin.set_mouth_mode('idle')

    def on_resolved(self, info, err, gen=None):
        # 外面再包一层：这里整段是"起播"最关键的一段，任何异常都不能让程序静默定住，
        # 一律记进 app.log 并（顺序播放时）跳到下一首
        try:
            self._on_resolved(info, err, gen)
        except Exception as e:
            import traceback
            log('on_resolved 异常：\n' + traceback.format_exc())
            print('on_resolved 异常', e, flush=True)
            self.end_loading()
            self.skin.set_text('起播失败')
            if self.queue_on:
                QTimer.singleShot(900, self.next_song)

    def _on_resolved(self, info, err, gen=None):
        if gen is not None and gen != getattr(self, '_gen', 0):
            # 上一次被放弃的解析（超时/换歌）晚到的结果，别拿它去起播
            print(f'忽略过期解析结果 gen={gen}', flush=True)
            plog(kind='pstep', text='丢弃一次过期解析结果（已经换了目标歌曲）')
            return
        if err:
            print('解析失败:', err)
            plog(kind='pend', url=self.cur_url or '', ok=False,
                 ms=int((time.time() - getattr(self, '_play_t0', time.time())) * 1000),
                 text='解析失败：' + str(err)[:80])
            self.end_loading()
            self.skin.set_text('解析失败')
            # 顺序播放时某一条解析不了，跳过它继续，不要整条链断掉
            if self.queue_on:
                QTimer.singleShot(900, self.next_song)
            return
        self.end_loading()
        parts = info.get('requested_formats') or [info]
        video = next((f for f in parts if f.get('vcodec') not in (None, 'none')), None)
        audio = next((f for f in parts if f.get('acodec') not in (None, 'none')), None)
        title = str(info.get('title') or '').strip()

        # 把选中的流写进日志：格式 id / 分辨率或码率 / 真实直链（截断）
        def brief(f, kind):
            if not f:
                return ''
            url = f.get('url') or f.get('manifest_url') or ''
            head = url.split('?')[0]
            if len(head) > 88:
                head = head[:88] + '…'
            if kind == 'v':
                q = f"{f.get('width')}x{f.get('height')}" if f.get('width') else f.get('format_note', '')
            else:
                q = f"{f.get('abr') or f.get('tbr') or ''}kbps"
            proto = f.get('protocol') or ''
            return f'format {f.get("format_id", "?")} · {q} · {proto} · {head}'

        if video:
            plog(kind='pstep', text='选中视频流：' + brief(video, 'v'))
        if audio and audio is not video:
            plog(kind='pstep', text='选中音频流：' + brief(audio, 'a'))
        if not video and audio:
            plog(kind='pstep', text='纯音频，mpv 不开视频窗')
        print(f"标题: {title} | 视频: {bool(video)} | 音频: {bool(audio)}")
        self._last_title = title or '平安喜乐'
        self.cues = info.get('_cat_cues') or []
        self.skin.set_cues(self.cues)
        if self.custom_text:
            self.skin.set_text(self.custom_text)
        elif self.cues:
            self.skin.set_text(self.cues[0][2])   # 等时间轴追上再逐句切换
        else:
            self.skin.set_text(self._last_title)

        # 按内容类型自动换外观（必须在起 mpv 之前，画面区位置才对得上）
        self.auto_pick_skin(info, title)

        headers = {}
        for f in parts:
            headers.update(f.get('http_headers') or {})
        # 歌单里存的 cookie / referer 优先补上（需要登录的站点靠这个才能播）
        item = self.playlist.get(self.cur_url or '')
        if item:
            for k, v in ctx_headers(item.get('ctx')).items():
                headers.setdefault(k, v)

        ipc = r'\\.\pipe\catplayer_%d_%d' % (os.getpid(), self._pipe_seq)
        self._pipe_seq = self._pipe_seq + 1
        self._cur_pipe = ipc
        common = [MPV, '--no-osc', '--no-input-default-bindings', '--no-border',
                  '--really-quiet', f'--input-ipc-server={ipc}',
                  '--panscan=1.0', '--keepaspect=no',   # 铺满嘴洞，不留信箱黑边
                  '--background-color=#3B1C20',
                  '--title=' + (title or 'catplayer')]
        if headers:
            common.append('--http-header-fields=' +
                          ','.join(f'{k}: {v}' for k, v in headers.items() if ',' not in str(v)))

        if video:
            main = video.get('url') or video.get('manifest_url')
            cmd = common + [main, f'--wid={int(self.mouth.winId())}', '--force-window=yes']
            if audio:
                cmd.append('--audio-file=' + (audio.get('url') or audio.get('manifest_url')))
            self.mouth.set_mode('video')
            self.skin.set_mouth_mode('video')
        else:
            main = audio.get('url') if audio else info.get('url')
            cmd = common + [main, '--no-video', '--vo=null']
            self.mouth.set_mode('audio')
            self.skin.set_mouth_mode('audio')

        errf = open(os.path.join(DATA, 'mpv.log'), 'w', encoding='utf-8')
        try:
            self.mpv = subprocess.Popen(cmd, stdout=subprocess.DEVNULL,
                                        creationflags=(0x08000000 if os.name == 'nt' else 0),
                                        stderr=errf)
        finally:
            errf.close()          # 句柄已复制给子进程，父进程别一直占着（连播几十首会漏句柄）
        self._mpv_t0 = time.time()
        self._load_t0 = None
        self.ipc = Ipc(ipc)
        # 起播就把状态转成"正在播放"：否则暂停标一直画出来，点下去反而变成暂停
        self.ipc.paused = False
        self.skin.set_playing(True)
        self.skin.set_media(True)
        self.mouth.set_paused(False)
        hdr = [k for k in ('Cookie', 'Referer', 'User-Agent') if headers.get(k)]
        plog(kind='pstep', text=f'取流用的方案：{info.get("_cat_label") or "未知"}')
        plog(kind='pstep', text=f'启动 mpv {"（带 " + "/".join(hdr) + "）" if hdr else "（无自定义头）"}'
                                f' · {"视频+音频" if video and audio else "单流"}')
        plog(kind='pend', url=self.cur_url or '', ok=True,
             ms=int((time.time() - getattr(self, '_play_t0', time.time())) * 1000),
             text=(title or '')[:40])
        QTimer.singleShot(600, self.keep_on_top)
        if video:
            QTimer.singleShot(3200, self.autocrop)

    # 有些片源自带黑边（4:3 塞进 16:9 画布），抓一帧量一下再裁掉
    def autocrop(self):
        if not self.ipc or not self.autocrop_on:
            return
        path = os.path.join(DATA, '_frame.png')
        if os.path.exists(path):
            try:
                os.remove(path)
            except Exception:
                pass
        self.ipc.cmd(['screenshot-to-file', path, 'video'])
        QTimer.singleShot(1400, lambda: self._apply_crop(path, 0))

    def _apply_crop(self, path, attempt=0):
        if not self.ipc or not self.autocrop_on:
            return
        try:
            if not os.path.exists(path):
                if attempt < 3:
                    QTimer.singleShot(700, lambda: self._apply_crop(path, attempt + 1))
                return
            img = QImage(path)
            w, h = img.width(), img.height()
            if w < 32 or h < 32:
                if attempt < 3:
                    os.remove(path)
                    QTimer.singleShot(900, lambda: self._apply_crop(path, attempt + 1))
                return

            def dark_col(x):
                for y in range(4, h, max(6, h // 40)):
                    c = img.pixelColor(x, y)
                    if max(c.red(), c.green(), c.blue()) > 22:
                        return False
                return True

            def dark_row(y):
                for x in range(4, w, max(6, w // 40)):
                    c = img.pixelColor(x, y)
                    if max(c.red(), c.green(), c.blue()) > 22:
                        return False
                return True

            left = 0
            while left < w * 0.35 and dark_col(left):
                left += 2
            right = 0
            while right < w * 0.35 and dark_col(w - 1 - right):
                right += 2
            top = 0
            while top < h * 0.25 and dark_row(top):
                top += 2
            bottom = 0
            while bottom < h * 0.25 and dark_row(h - 1 - bottom):
                bottom += 2

            # 左右或上下成对出现、且左右/上下宽度接近，才认为是黑边
            lr = left >= w * 0.015 and right >= w * 0.015 and abs(left - right) <= w * 0.02
            tb = top >= h * 0.015 and bottom >= h * 0.015 and abs(top - bottom) <= h * 0.02
            if not lr:
                left = right = 0
            if not tb:
                top = bottom = 0
            if left == right == top == bottom == 0:
                print('未检测到黑边')
                return
            cw, ch = w - left - right, h - top - bottom
            print(f'检测到黑边 左{left} 右{right} 上{top} 下{bottom} -> 裁剪 {cw}x{ch}')
            self.ipc.cmd(['vf', 'remove', '@catcrop'])
            self.ipc.cmd(['vf', 'add', f'@catcrop:crop={cw}:{ch}:{left}:{top}'])
        except Exception as e:
            print('自动裁剪失败', e)

    def toggle_autocrop(self):
        self.autocrop_on = not self.autocrop_on
        if not self.autocrop_on and self.ipc:
            self.ipc.cmd(['vf', 'remove', '@catcrop'])
        elif self.autocrop_on and self.ipc:
            self.autocrop()

    def send_ipc(self, cmd):
        if self.ipc:
            self.ipc.cmd(cmd)

    def stop(self):
        ipc, proc = self.ipc, self.mpv
        self.ipc, self.mpv = None, None
        if ipc:
            ipc.cmd(['quit'])
            QTimer.singleShot(700, ipc.close)
        if proc:
            def reap():
                if proc.poll() is None:
                    proc.kill()
            QTimer.singleShot(900, reap)
        self.cues = []
        self.skin.set_cues([])
        self.skin.set_playing(False)
        self.skin.set_media(False)
        self.mouth.set_mode('idle')
        self.skin.set_mouth_mode('idle')

    def quit(self):
        self.stop()
        if getattr(self, 'tray', None):
            self.tray.hide()
        self.skin.close()
        QApplication.quit()

    def closeEvent(self, ev):
        self.stop()
        self.skin.close()
        super().closeEvent(ev)


def _install_crash_hook():
    """pythonw 下没有控制台，未捕获异常会直接消失。落一份 crash.log，排查有据可依。"""
    def hook(t, v, tb):
        try:
            import traceback
            with open(os.path.join(DATA, 'crash.log'), 'a', encoding='utf-8') as f:
                f.write(time.strftime('[%Y-%m-%d %H:%M:%S] ') +
                        ''.join(traceback.format_exception(t, v, tb)))
        except Exception:
            pass
    sys.excepthook = hook


def _fix_streams():
    """无窗打包版/重定向时 stdout 可能是 None 或者 GBK，print 里带 emoji 会抛
    UnicodeEncodeError，把起播这种关键流程直接打断（以前就是它让连播静默卡死）。
    统一换成 utf-8 + errors=replace 的流，任何字符都不会再抛异常。"""
    for name in ('stdout', 'stderr'):
        st = getattr(sys, name, None)
        try:
            if st is None:
                raise OSError('no stream')
            st.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            try:
                p = os.path.join(DATA, name + '.log')
                if os.path.exists(p) and os.path.getsize(p) > 2 * 1024 * 1024:
                    open(p, 'w').close()
                setattr(sys, name, open(p, 'a', encoding='utf-8', errors='replace'))
            except Exception:
                try:
                    setattr(sys, name, open(os.devnull, 'w', encoding='utf-8'))
                except Exception:
                    pass


def main():
    global LOG_HUB
    _fix_streams()
    _install_crash_hook()
    if '--version' in sys.argv:
        print(f'CatPlayer {__version__}')
        return
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)   # 关掉猫窗也要靠托盘活着
    LOG_HUB = LogHub()                     # 插件探测日志的中转（须在主线程建）
    url = next((a for a in sys.argv[1:] if a.startswith(('http://', 'https://'))), None)
    w = CatPlayer(url)
    w.move(220, 80)

    # 系统托盘：点图标显示/隐藏，右键菜单有设置和退出
    tray = QSystemTrayIcon(make_tray_icon(), app)
    tray.setToolTip('猫头播放器')
    tmenu = QMenu()
    tmenu.addAction('显示 / 隐藏猫', w.toggle_visible)
    skin_menu = tmenu.addMenu('外观')
    for key in SKIN_ORDER:
        act = skin_menu.addAction(SKIN_LABELS[key])
        act.setCheckable(True)
        act.setChecked(w.settings.get('skin', 'cat') == key)
        act.triggered.connect(lambda _c=False, k=key: w.choose_skin(k))
    skin_menu.addSeparator()
    auto_act = skin_menu.addAction('按内容类型自动选')
    auto_act.setCheckable(True)
    auto_act.setChecked(bool(w.settings.get('auto_skin', True)))
    auto_act.triggered.connect(w.toggle_auto_skin)
    tmenu.addAction('播放探测日志…', w.open_probe_log)
    start_act = tmenu.addAction('开机自动启动')
    start_act.setCheckable(True)
    start_act.setChecked(bool(w.settings.get('autostart', False)))
    start_act.triggered.connect(w.toggle_autostart)
    tmenu.addAction('设置…', w.open_settings)
    tmenu.addSeparator()
    tmenu.addAction('退出', w.quit)
    tray.setContextMenu(tmenu)
    tray.activated.connect(
        lambda reason: w.toggle_visible() if reason == QSystemTrayIcon.Trigger else None)
    tray.show()
    w.set_tray(tray)

    if w.settings.get('startup_hidden') or '--boot' in sys.argv:
        w.hide_to_tray()
    else:
        w.show()
        w.sync_children()
        w.raise_()
        w.skin.raise_()
    # 静默启动：不再弹链接输入框，加链接一律走浏览器插件（127.0.0.1:8765/add）。
    # 只有命令行显式带了链接才直接播。
    if '--settings' in sys.argv:
        QTimer.singleShot(800, w.open_settings)
    if '--probe-log' in sys.argv:
        QTimer.singleShot(600, w.open_probe_log)
    for i, a in enumerate(sys.argv):      # 调试：--skin boombox / tv / cat
        if a == '--skin' and i + 1 < len(sys.argv):
            QTimer.singleShot(100, lambda k=sys.argv[i + 1]: w.choose_skin(k))
    if '--playlist' in sys.argv:
        QTimer.singleShot(900, w.toggle_playlist)
    if '--dock-log' in sys.argv:          # 调试：歌单 + 贴底日志一起打开
        QTimer.singleShot(1200, w.toggle_probe_from_playlist)
    if '--play-all' in sys.argv:          # 调试/自动化：启动即从头顺序播放整个歌单
        QTimer.singleShot(1500, w.play_all)
    for i, a in enumerate(sys.argv):      # 调试：--quit-after 6 秒后走「托盘退出」的同一条路径
        if a == '--quit-after' and i + 1 < len(sys.argv):
            try:
                secs = max(1, int(sys.argv[i + 1]))
            except ValueError:
                secs = 5
            QTimer.singleShot(secs * 1000, w.quit)
    sys.exit(app.exec())


if __name__ == '__main__':
    main()



