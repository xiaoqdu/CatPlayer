"""可切换外观（皮肤）渲染器。

设计约定（新增皮肤必须满足，否则换肤后就是坏的）：
1. 基准坐标固定 BASE_W x BASE_H，绘制时外层已按缩放比 scale，这里只按基准画。
2. geometry(w, h) 必须返回这些 key：
     mouth        —— mpv 画面区（16:9 左右的矩形），播放时会被挖空
     board        —— 文字区（标题 / 歌词）
     hide / mute / bell / lips / settings —— 5 个功能铃铛的矩形
     silhouette   —— 整体轮廓（用于投影）
3. draw(p, st) 只负责画，不改任何状态；状态从 st（CatSkin 实例）只读：
     st.text, st.muted, st.mouth_shut, st.loading, st.playing,
     st.has_media, st.mouth_mode, st.hot_btn, st.flash_text,
     st.flash_frames, st.anim_phase, st.bell_anim, st.bell_frames
4. 鼠标热区、拖拽、缩放、遮罩全部由外层 shell 负责，皮肤不用管。
"""
import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPolygonF, QRadialGradient)

BASE_W, BASE_H = 560, 780

LINE = QColor('#8A4A22')
LINE_DK = QColor('#5E3117')
FUR = QColor('#F6A759')
FUR_DK = QColor('#E08A3E')
GOLD = QColor('#F2C14E')
GOLD_DK = QColor('#C99A2E')
CREAM = QColor('#FFF6E7')
WOOD = QColor('#C98B52')
WOOD_DK = QColor('#A66C3B')
SCREEN = QColor('#3B1C20')
TEXT = QColor('#7B3F1C')


# ---------------------------------------------------------------- 通用零件

def draw_bell(p, r, kind, active=False, hot=False):
    """项目统一的功能铃铛：挂环 + 球身 + 横缝 + 铃舌 + 球面符号。"""
    bw, bh = r.width(), r.height()
    cx = r.center().x()

    if hot:
        # 聚焦：暖光托底 + 金环 + 放大 6%，和猫皮肤保持同一套反馈
        cy = r.center().y()
        g = QRadialGradient(QPointF(cx, cy), bw * 0.98)
        g.setColorAt(0.0, QColor(255, 232, 168, 165))
        g.setColorAt(0.55, QColor(255, 205, 118, 80))
        g.setColorAt(1.0, QColor(255, 190, 92, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(g)
        p.drawEllipse(QPointF(cx, cy), bw * 0.98, bh * 0.98)
        r = QRectF(r).adjusted(-bw * 0.06, -bh * 0.06, bw * 0.06, bh * 0.06)
        bw, bh = r.width(), r.height()
        cx = r.center().x()
        cy = r.center().y()
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(255, 240, 175, 235), 2.4))
        p.drawEllipse(QRectF(cx - bw * 0.63, cy - bh * 0.63, bw * 1.26, bh * 1.26))

    rr = bh * 0.34
    ring = QRectF(cx - rr / 2, r.top() - rr * 0.92, rr, rr)
    p.setPen(QPen(GOLD_DK if active else QColor('#A9793F'), 2.0))
    p.setBrush(QColor('#FFD873') if active else CREAM)
    p.drawEllipse(ring)

    ball = QRectF(r.left(), r.top(), bw, bh)
    if active:
        grad = QLinearGradient(ball.topLeft(), ball.bottomRight())
        grad.setColorAt(0.0, QColor('#FFE8A6'))
        grad.setColorAt(0.42, GOLD)
        grad.setColorAt(1.0, QColor('#CF9A2A'))
        p.setBrush(grad)
        p.setPen(QPen(GOLD_DK, 2.2))
    else:
        p.setBrush(CREAM)
        p.setPen(QPen(QColor('#B08A55'), 2.2))
    p.drawEllipse(ball)

    # 横缝 + 底部铃舌
    seam = QColor('#C79A62') if not active else QColor('#B8862A')
    p.setPen(QPen(seam, 1.8))
    p.setBrush(Qt.NoBrush)
    p.drawArc(QRectF(ball.left() + bw * 0.08, ball.top() + bh * 0.30,
                     bw * 0.84, bh * 0.52), 200 * 16, 140 * 16)
    p.setPen(Qt.NoPen)
    p.setBrush(seam)
    p.drawEllipse(QRectF(cx - bw * 0.11, ball.bottom() - bh * 0.20,
                         bw * 0.22, bh * 0.20))

    # 球面符号
    ink = QColor('#8A5A22') if not active else QColor('#7A4E0E')
    p.setPen(QPen(ink, max(1.6, bw * 0.05), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(Qt.NoBrush)
    sy = ball.center().y() - bh * 0.02
    if kind == 'mute':
        # 小喇叭 + 声波；静音时加一道斜杠
        horn = QPainterPath()
        horn.moveTo(cx - bw * 0.20, sy - bh * 0.05)
        horn.lineTo(cx - bw * 0.07, sy - bh * 0.05)
        horn.lineTo(cx + bw * 0.05, sy - bh * 0.18)
        horn.lineTo(cx + bw * 0.05, sy + bh * 0.18)
        horn.lineTo(cx - bw * 0.07, sy + bh * 0.05)
        horn.lineTo(cx - bw * 0.20, sy + bh * 0.05)
        horn.closeSubpath()
        p.setBrush(ink if not active else QColor(ink.red(), ink.green(), ink.blue(), 120))
        p.drawPath(horn)
        p.setBrush(Qt.NoBrush)
        p.drawArc(QRectF(cx + bw * 0.08, sy - bh * 0.12, bw * 0.16, bh * 0.24),
                  -60 * 16, 120 * 16)
        if active:
            p.drawLine(QPointF(cx - bw * 0.16, sy - bh * 0.17),
                       QPointF(cx + bw * 0.20, sy + bh * 0.17))
    elif kind == 'lips':
        if active:
            p.drawLine(QPointF(cx - bw * 0.18, sy), QPointF(cx + bw * 0.18, sy))
        else:
            path = QPainterPath()
            path.moveTo(cx - bw * 0.18, sy - bh * 0.04)
            path.quadTo(cx, sy + bh * 0.16, cx + bw * 0.18, sy - bh * 0.04)
            p.drawPath(path)
    elif kind == 'hide':
        p.drawLine(QPointF(cx, sy - bh * 0.13), QPointF(cx, sy + bh * 0.10))
        p.drawLine(QPointF(cx - bw * 0.14, sy - bh * 0.01),
                   QPointF(cx, sy + bh * 0.13))
        p.drawLine(QPointF(cx + bw * 0.14, sy - bh * 0.01),
                   QPointF(cx, sy + bh * 0.13))
    elif kind == 'settings':
        for dy in (-bh * 0.09, bh * 0.09):
            p.drawLine(QPointF(cx - bw * 0.16, sy + dy), QPointF(cx + bw * 0.16, sy + dy))
            p.setBrush(ink)
            p.drawEllipse(QPointF(cx + (bw * 0.06 if dy < 0 else -bw * 0.06), sy + dy), 2.4, 2.4)
            p.setBrush(Qt.NoBrush)
    else:  # bell：招财猫的竖分线 + 两端圆钉
        p.drawLine(QPointF(cx - bw * 0.26, ball.top() + bh * 0.46),
                   QPointF(cx + bw * 0.26, ball.top() + bh * 0.46))
        p.setBrush(ink)
        p.setPen(Qt.NoPen)
        p.drawEllipse(QPointF(cx - bw * 0.26, ball.top() + bh * 0.46), 2.2, 2.2)
        p.drawEllipse(QPointF(cx + bw * 0.26, ball.top() + bh * 0.46), 2.2, 2.2)
        p.setPen(QPen(QColor(255, 255, 255, 160), 1.8))
        p.drawArc(QRectF(ball.left() + bw * 0.16, ball.top() + bh * 0.16,
                         bw * 0.44, bh * 0.44), 40 * 16, 90 * 16)


def punch_screen(p, rect, radius=14):
    """把画面区挖空，mpv 的原生窗口从洞里露出。"""
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    p.setCompositionMode(QPainter.CompositionMode_DestinationOut)
    p.setBrush(Qt.black)
    p.setPen(Qt.NoPen)
    p.drawPath(path)
    p.setCompositionMode(QPainter.CompositionMode_SourceOver)


def draw_board_wave(p, st, board, color=None, max_h=30.0):
    """文字区底部的频谱：跟着实时电平跳，像老式机身的电平指示排灯。

    静音或暂停时电平归零，只剩一排几乎不动的小短条，不会突然消失。
    """
    inner = board.adjusted(9, 6, -9, -6)
    if inner.width() < 48 or inner.height() < 30:
        return
    lv = float(getattr(st, 'level', 0.0) or 0.0)
    pk = float(getattr(st, 'level_peak', lv) or 0.0)
    ph = float(getattr(st, 'anim_phase', 0.0))
    ink = QColor(color or TEXT)
    n = max(8, int(inner.width() // 10))
    gap = 3.4
    bw = max(2.0, (inner.width() - gap * (n - 1)) / n)
    base = inner.bottom() - 1
    # 高度取上限，长面板里别铺满整个牌子，只占底部一条
    maxh = min(inner.height() * 0.42, max_h)
    p.save()
    p.setPen(Qt.NoPen)
    for i in range(n):
        seed = i * 0.78
        # 两路正弦叠相位，各条错开，看着才像真频谱而不是整体上下抽
        env = 0.5 + 0.5 * math.sin(ph * 0.55 + seed * 1.9)
        env = env ** 1.7
        amp = 0.10 + 0.90 * lv * env + 0.25 * pk * env
        h = max(1.8, maxh * min(1.0, amp))
        c = QColor(ink)
        c.setAlpha(int(38 + 82 * min(1.0, lv * 1.2 + 0.18)))
        p.setBrush(c)
        x = inner.left() + i * (bw + gap)
        p.drawRoundedRect(QRectF(x, base - h, bw, h), bw / 2.0, bw / 2.0)
    p.restore()


def draw_board_text(p, st, board, color=None):
    """文字区排版：最多两行，自动字号（和猫的牌子一致的行为）。"""
    ink = color or TEXT
    draw_board_wave(p, st, board, ink)
    if not st.text:
        return
    lv = float(getattr(st, 'level', 0.0) or 0.0)
    ph = float(getattr(st, 'anim_phase', 0.0))
    inner = board.adjusted(16, 10, -16, -10)
    font = QFont(st.font)
    chosen = None
    lines = []
    for size in range(26, 11, -1):
        f = QFont(st.font)
        f.setPixelSize(size)
        fm = QFontMetrics(f)
        ls = st._wrap(st.text, fm, inner.width())
        if len(ls) <= 2 and len(ls) * fm.height() <= inner.height():
            chosen, lines = f, ls
            break
    if chosen is None:
        chosen = QFont(st.font)
        chosen.setPixelSize(12)
        fm = QFontMetrics(chosen)
        lines = st._wrap(st.text, fm, inner.width())[:2]
    p.setFont(chosen)
    p.setPen(ink)
    fm = QFontMetrics(chosen)
    total = len(lines) * fm.height()
    # 文字跟着电平轻轻起伏，像被底下的声浪托着
    bob = math.sin(ph * 0.9) * 1.8 * lv + math.sin(ph * 2.3) * 0.7 * lv
    y = inner.center().y() - total / 2 + fm.ascent() + bob
    for ln in lines:
        x = inner.center().x() - fm.horizontalAdvance(ln) / 2
        p.drawText(QPointF(x, y), ln)
        y += fm.height()


def draw_flash(p, st, w, h):
    """操作反馈（"已静音"之类）：底部居中一条深咖药丸。"""
    if st.flash_frames <= 0 or not st.flash_text:
        return
    f = QFont(st.font)
    f.setPixelSize(17)
    p.setFont(f)
    fm = QFontMetrics(f)
    txt = st.flash_text
    tw = min(w * 0.62, fm.horizontalAdvance(txt) + 32)
    th = 36
    alpha = 248 if st.flash_frames > 6 else max(0, int(248 * st.flash_frames / 6))
    r = QRectF(w / 2 - tw / 2, h * 0.915 - th / 2, tw, th)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(90, 44, 18, alpha))
    p.drawRoundedRect(r, th / 2, th / 2)
    p.setPen(QColor(255, 243, 224, alpha))
    p.drawText(r, Qt.AlignCenter, txt)


def draw_play_state(p, st, mouth):
    """暂停标 / 加载光：所有皮肤共用。"""
    if st.loading:
        phase = (math.sin(st.anim_phase * 0.12) + 1) / 2
        p.setPen(QPen(QColor(242, 193, 78, int(40 + 70 * phase)), 7))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(mouth.adjusted(-5, -5, 5, 5), 18, 18)
    if (not st.mouth_shut) and st.has_media and st.mouth_mode == 'video' and not st.playing:
        cx, cy = mouth.center().x(), mouth.center().y()
        side = min(mouth.width(), mouth.height()) * 0.30
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 96))
        p.drawEllipse(QRectF(cx - side, cy - side, side * 2, side * 2))
        p.setBrush(QColor(255, 255, 255, 228))
        p.drawRoundedRect(QRectF(cx - side * 0.42, cy - side * 0.56, side * 0.30, side * 1.12), 3, 3)
        p.drawRoundedRect(QRectF(cx + side * 0.12, cy - side * 0.56, side * 0.30, side * 1.12), 3, 3)


def soft_shadow(p, path, dx=6, dy=10, layers=5):
    """柔和投影：多层低透明度描边，别叠成黑边。"""
    for i in range(layers, 0, -1):
        p.save()
        p.translate(dx, dy)
        p.setPen(QPen(QColor(38, 20, 12, 16), i * 3.2))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        p.restore()


# ---------------------------------------------------------------- 接口

class SkinBase:
    key = 'base'
    label = '皮肤'

    def __init__(self):
        self.g = {}

    # --- 子类实现 ---
    def compute(self, w, h):
        raise NotImplementedError

    def draw(self, p, st):
        raise NotImplementedError

    # --- 通用 ---
    def geometry(self, w, h):
        if not self.g or self._w != w or self._h != h:
            self._w, self._h = w, h
            self.g = self.compute(w, h)
        return self.g

    def crown_hit(self):
        """可点击换肤的区域：每一套皮肤都在头上画了皇冠，直接用那块几何。"""
        g = self.g
        if not g or 'crown' not in g:
            return None
        r = g['crown'].boundingRect().adjusted(-14, -16, 14, 16)
        # 别把热区算到窗口外面去，否则那一圈点不动
        return r.intersected(QRectF(0, 0, self._w or 0, self._h or 0))


# ---------------------------------------------------------------- 收录机

class BoomboxSkin(SkinBase):
    """双喇叭收录机：音乐 / MV 用。喇叭会随音频能量推拉。"""
    key = 'boombox'
    label = '收录机'

    def compute(self, w, h):
        g = {}
        body = QPainterPath()
        body.addRoundedRect(QRectF(w * 0.060, h * 0.190, w * 0.880, h * 0.745), 34, 34)

        # 猫耳朵（保留品牌特征，收在机身顶上，底边压进机身）
        ear_l = QPolygonF([QPointF(w * 0.128, h * 0.212),
                           QPointF(w * 0.196, h * 0.104),
                           QPointF(w * 0.282, h * 0.212)])
        ear_r = QPolygonF([QPointF(w * 0.718, h * 0.212),
                           QPointF(w * 0.804, h * 0.104),
                           QPointF(w * 0.872, h * 0.212)])
        sil = QPainterPath()
        sil.addPath(body)
        for e in (ear_l, ear_r):
            ep = QPainterPath()
            ep.addPolygon(e)
            ep.closeSubpath()
            sil = sil.united(ep)
        g['silhouette'] = sil
        g['body'] = QRectF(w * 0.060, h * 0.190, w * 0.880, h * 0.745)
        g['ear_l'], g['ear_r'] = ear_l, ear_r

        g['tape'] = QRectF(w * 0.120, h * 0.200, w * 0.760, h * 0.052)
        g['mouth'] = QRectF(w * 0.285, h * 0.268, w * 0.430, w * 0.430 * 9 / 16)
        g['speaker_l'] = QPointF(w * 0.196, h * 0.600)
        g['speaker_r'] = QPointF(w * 0.804, h * 0.600)
        g['speaker_rad'] = w * 0.128
        g['board'] = QRectF(w * 0.345, h * 0.500, w * 0.310, h * 0.275)
        g['crown'] = QPolygonF([QPointF(w * 0.428, h * 0.150),
                                QPointF(w * 0.428, h * 0.108),
                                QPointF(w * 0.468, h * 0.132),
                                QPointF(w * 0.500, h * 0.098),
                                QPointF(w * 0.532, h * 0.132),
                                QPointF(w * 0.572, h * 0.108),
                                QPointF(w * 0.572, h * 0.150)])
        # 5 只铃铛挂在机身下沿，等距
        bw = w * 0.080
        y = h * 0.815
        for key, k in (('hide', -2), ('mute', -1), ('bell', 0), ('lips', 1), ('settings', 2)):
            g[key] = QRectF(w / 2 + k * w * 0.125 - bw / 2, y, bw, bw)
        # 底部两只猫爪
        g['paw_l'] = QRectF(w * 0.105, h * 0.905, w * 0.105, w * 0.080)
        g['paw_r'] = QRectF(w * 0.790, h * 0.905, w * 0.105, w * 0.080)
        g['knob'] = QRectF(w * 0.800, h * 0.215, w * 0.100, w * 0.100)
        return g

    def draw(self, p, st):
        g = self.g
        w, h = BASE_W, BASE_H
        p.setRenderHint(QPainter.Antialiasing, True)
        soft_shadow(p, g['silhouette'])

        # 耳朵（圆角，内耳只露一小片）
        for key in ('ear_l', 'ear_r'):
            poly = g[key]
            p.setPen(QPen(LINE, 3.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(FUR)
            p.drawPolygon(poly)
            c = QPointF((poly[0].x() + poly[1].x() + poly[2].x()) / 3,
                        (poly[0].y() + poly[1].y() + poly[2].y()) / 3)
            inner_pts = [QPointF(c.x() + (pt.x() - c.x()) * 0.40,
                                 c.y() + (pt.y() - c.y()) * 0.40 + w * 0.012) for pt in poly]
            p.setPen(Qt.NoPen)
            p.setBrush(QColor('#F794A0'))
            p.drawPolygon(QPolygonF(inner_pts))

        # 皇冠
        p.setPen(QPen(GOLD_DK, 2.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(GOLD)
        p.drawPolygon(g['crown'])

        # 机身
        body = QRectF(g['body'])
        p.setPen(QPen(LINE, 3.4))
        grad = QLinearGradient(body.topLeft(), body.bottomLeft())
        grad.setColorAt(0.0, QColor('#FFCE93'))
        grad.setColorAt(1.0, FUR)
        p.setBrush(grad)
        p.drawRoundedRect(body, 28, 28)

        # 顶部卡带窗：两个卷带轮 + 中间观察窗
        tape = QRectF(g['tape'])
        p.setPen(QPen(WOOD_DK, 2.0))
        p.setBrush(QColor('#8E5A31'))
        p.drawRoundedRect(tape, 12, 12)
        for fx in (0.30, 0.70):
            c = QPointF(tape.left() + tape.width() * fx, tape.center().y())
            p.setPen(QPen(QColor('#4E2B17'), 2.0))
            p.setBrush(QColor('#FFD9A8'))
            p.drawEllipse(c, w * 0.017, w * 0.017)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor('#7A4526'))
            p.drawEllipse(c, w * 0.008, w * 0.008)
        p.setPen(QPen(QColor(255, 255, 255, 60), 1.6))
        p.setBrush(QColor(255, 255, 255, 26))
        p.drawRoundedRect(QRectF(tape.left() + tape.width() * 0.40, tape.top() + tape.height() * 0.22,
                                 tape.width() * 0.20, tape.height() * 0.56), 6, 6)

        # 屏幕外框
        mouth = QRectF(g['mouth'])
        p.setPen(QPen(LINE, 3.0))
        p.setBrush(QColor('#5B3018'))
        p.drawRoundedRect(mouth.adjusted(-9, -9, 9, 9), 23, 23)

        # 双喇叭
        rad = g['speaker_rad']
        for c in (g['speaker_l'], g['speaker_r']):
            p.setPen(QPen(LINE, 3.0))
            p.setBrush(QColor('#E9A863'))
            p.drawEllipse(c, rad, rad)
            p.setBrush(QColor('#7A4526'))
            p.setPen(QPen(LINE_DK, 2.0))
            p.drawEllipse(c, rad * 0.78, rad * 0.78)
            # 网罩同心圆
            p.setPen(QPen(QColor(255, 236, 208, 120), 1.6))
            p.setBrush(Qt.NoBrush)
            for k in (0.22, 0.40, 0.58, 0.72):
                p.drawEllipse(c, rad * k, rad * k)
            p.setBrush(QColor('#4E2B17'))
            p.setPen(Qt.NoPen)
            p.drawEllipse(c, rad * 0.30, rad * 0.30)
            p.setBrush(QColor(255, 255, 255, 40))
            p.drawEllipse(QRectF(c.x() - rad * 0.26, c.y() - rad * 0.34,
                                 rad * 0.30, rad * 0.18))

        # 木纹面板（文字区）
        board = QRectF(g['board'])
        p.setPen(QPen(WOOD_DK, 3.0))
        p.setBrush(WOOD)
        p.drawRoundedRect(board, 12, 12)
        p.setPen(QPen(QColor(255, 226, 188, 90), 1.6))
        for i in range(1, 5):
            y = board.top() + board.height() * i / 5.0
            p.drawLine(QPointF(board.left() + 10, y), QPointF(board.right() - 10, y))
        p.setPen(QPen(QColor('#FFE6BE'), 2.0))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(board.adjusted(6, 6, -6, -6), 9, 9)
        draw_board_text(p, st, board)

        # 右上角音量旋钮
        knob = QRectF(g['knob'])
        p.setPen(QPen(LINE, 2.4))
        p.setBrush(QColor('#FFE2B8'))
        p.drawEllipse(knob)
        p.setPen(QPen(LINE, 2.0))
        p.drawLine(knob.center(), QPointF(knob.center().x() + knob.width() * 0.28,
                                          knob.center().y() - knob.height() * 0.26))

        # 猫爪：小圆掌 + 三颗肉垫，压在机身下沿
        p.setPen(QPen(LINE, 2.4))
        p.setBrush(FUR)
        for r in (g['paw_l'], g['paw_r']):
            p.drawEllipse(r)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor('#F794A0'))
            for dx in (-0.24, 0.0, 0.24):
                p.drawEllipse(QPointF(r.center().x() + r.width() * dx,
                                      r.center().y() + r.height() * 0.12),
                              r.width() * 0.065, r.height() * 0.075)
            p.setPen(QPen(LINE, 2.4))
            p.setBrush(FUR)

        # 画面挖空 + 状态层
        if not st.mouth_shut:
            punch_screen(p, mouth, 14)
        else:
            p.setPen(Qt.NoPen)
            p.setBrush(SCREEN)
            p.drawRoundedRect(mouth, 14, 14)
        draw_play_state(p, st, mouth)

        # 5 只铃铛
        for key in ('hide', 'mute', 'bell', 'lips', 'settings'):
            active = (key == 'mute' and st.muted) or (key == 'lips' and st.mouth_shut)
            draw_bell(p, g[key], key, active, (getattr(st, 'bell_hover', False) if key == 'bell' else st.hot_btn == key))

        draw_flash(p, st, w, h)


# ---------------------------------------------------------------- 电视机

class TVSkin(SkinBase):
    """老式电视机：新闻 / 时事 / 直播用。天线随声音轻晃。"""
    key = 'tv'
    label = '电视机'

    def compute(self, w, h):
        g = {}
        body = QRectF(w * 0.065, h * 0.200, w * 0.870, h * 0.720)
        sil = QPainterPath()
        sil.addRoundedRect(body.adjusted(-2, -2, 2, 2), 30, 30)
        g['silhouette'] = sil
        g['body'] = body
        g['screen'] = QRectF(w * 0.150, h * 0.245, w * 0.700, w * 0.700 * 9 / 16)
        g['mouth'] = QRectF(g['screen'])
        g['panel'] = QRectF(w * 0.150, h * 0.560, w * 0.700, h * 0.245)
        g['board'] = QRectF(w * 0.180, h * 0.585, w * 0.470, h * 0.190)
        g['knob1'] = QRectF(w * 0.690, h * 0.600, w * 0.110, w * 0.110)
        g['knob2'] = QRectF(w * 0.690, h * 0.735, w * 0.110, w * 0.110)
        g['crown'] = QPolygonF([QPointF(w * 0.428, h * 0.175),
                                QPointF(w * 0.428, h * 0.132),
                                QPointF(w * 0.468, h * 0.156),
                                QPointF(w * 0.500, h * 0.122),
                                QPointF(w * 0.532, h * 0.156),
                                QPointF(w * 0.572, h * 0.132),
                                QPointF(w * 0.572, h * 0.175)])
        g['ant_l'] = (QPointF(w * 0.300, h * 0.205), QPointF(w * 0.180, h * 0.055))
        g['ant_r'] = (QPointF(w * 0.700, h * 0.205), QPointF(w * 0.820, h * 0.055))
        bw = w * 0.080
        y = h * 0.815
        for key, k in (('hide', -2), ('mute', -1), ('bell', 0), ('lips', 1), ('settings', 2)):
            g[key] = QRectF(w / 2 + k * w * 0.125 - bw / 2, y, bw, bw)
        g['foot_l'] = QRectF(w * 0.150, h * 0.925, w * 0.150, h * 0.035)
        g['foot_r'] = QRectF(w * 0.700, h * 0.925, w * 0.150, h * 0.035)
        return g

    def draw(self, p, st):
        g = self.g
        w, h = BASE_W, BASE_H
        p.setRenderHint(QPainter.Antialiasing, True)
        soft_shadow(p, g['silhouette'])

        # 天线：随动画轻微摆
        sway = math.sin(st.anim_phase * 0.05) * 3.0
        for (a, b) in (g['ant_l'], g['ant_r']):
            tip = QPointF(b.x() + sway * (1 if b.x() > a.x() else -1), b.y())
            p.setPen(QPen(LINE, 4.0, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(a, tip)
            p.setPen(QPen(LINE, 2.0))
            p.setBrush(CREAM)
            p.drawEllipse(tip, 7, 7)

        # 皇冠
        p.setPen(QPen(GOLD_DK, 2.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(GOLD)
        p.drawPolygon(g['crown'])

        # 机身
        body = QRectF(g['body'])
        p.setPen(QPen(LINE, 3.6))
        grad = QLinearGradient(body.topLeft(), body.bottomLeft())
        grad.setColorAt(0.0, QColor('#FFD19A'))
        grad.setColorAt(1.0, FUR)
        p.setBrush(grad)
        p.drawRoundedRect(body, 30, 30)
        p.setPen(QPen(QColor(255, 255, 255, 60), 2.0))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(body.adjusted(9, 9, -9, -9), 24, 24)

        # 屏幕外框
        screen = QRectF(g['screen'])
        p.setPen(QPen(LINE, 3.2))
        p.setBrush(QColor('#5B3018'))
        p.drawRoundedRect(screen.adjusted(-12, -12, 12, 12), 30, 30)

        # 控制面板
        panel = QRectF(g['panel'])
        p.setPen(QPen(WOOD_DK, 2.6))
        p.setBrush(QColor('#F3B877'))
        p.drawRoundedRect(panel, 14, 14)

        # 文字区（面板左侧的浅色小屏）
        board = QRectF(g['board'])
        p.setPen(QPen(WOOD_DK, 2.4))
        p.setBrush(QColor('#FFF3DC'))
        p.drawRoundedRect(board, 10, 10)
        draw_board_text(p, st, board)

        # 两个旋钮
        for i, key in enumerate(('knob1', 'knob2')):
            knob = QRectF(g[key])
            p.setPen(QPen(LINE, 2.6))
            p.setBrush(QColor('#FFE2B8'))
            p.drawEllipse(knob)
            p.setPen(QPen(LINE, 2.0))
            ang = math.radians(-40 + (i * 30) + math.sin(st.anim_phase * 0.04 + i) * 6)
            p.drawLine(knob.center(),
                       QPointF(knob.center().x() + math.cos(ang) * knob.width() * 0.32,
                               knob.center().y() + math.sin(ang) * knob.height() * 0.32))
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 70))
            p.drawEllipse(QRectF(knob.left() + knob.width() * 0.22,
                                 knob.top() + knob.height() * 0.18,
                                 knob.width() * 0.26, knob.height() * 0.20))

        # 底部支脚
        p.setPen(QPen(LINE, 2.6))
        p.setBrush(FUR_DK)
        for key in ('foot_l', 'foot_r'):
            p.drawRoundedRect(g[key], 8, 8)

        # 画面
        if not st.mouth_shut:
            punch_screen(p, screen, 18)
        else:
            p.setPen(Qt.NoPen)
            p.setBrush(SCREEN)
            p.drawRoundedRect(screen, 18, 18)
        draw_play_state(p, st, screen)

        # 铃铛
        for key in ('hide', 'mute', 'bell', 'lips', 'settings'):
            active = (key == 'mute' and st.muted) or (key == 'lips' and st.mouth_shut)
            draw_bell(p, g[key], key, active, (getattr(st, 'bell_hover', False) if key == 'bell' else st.hot_btn == key))

        draw_flash(p, st, w, h)


# ---------------------------------------------------------------- 收音机

class RadioSkin(SkinBase):
    """台式收音机：播客 / 有声书 / 相声评书。指针随播放缓缓移动。"""
    key = 'radio'
    label = '收音机'

    def compute(self, w, h):
        g = {}
        body = QRectF(w * 0.075, h * 0.215, w * 0.850, h * 0.700)
        sil = QPainterPath()
        sil.addRoundedRect(body.adjusted(-2, -2, 2, 2), 28, 28)
        for e in ('ear_l', 'ear_r'):
            pass
        ear_l = QPolygonF([QPointF(w * 0.150, h * 0.230),
                           QPointF(w * 0.212, h * 0.132),
                           QPointF(w * 0.290, h * 0.230)])
        ear_r = QPolygonF([QPointF(w * 0.710, h * 0.230),
                           QPointF(w * 0.788, h * 0.132),
                           QPointF(w * 0.850, h * 0.230)])
        for e in (ear_l, ear_r):
            ep = QPainterPath()
            ep.addPolygon(e)
            ep.closeSubpath()
            sil = sil.united(ep)
        g['silhouette'] = sil
        g['body'] = body
        g['ear_l'], g['ear_r'] = ear_l, ear_r
        g['crown'] = QPolygonF([QPointF(w * 0.440, h * 0.180),
                                QPointF(w * 0.440, h * 0.142),
                                QPointF(w * 0.472, h * 0.164),
                                QPointF(w * 0.500, h * 0.134),
                                QPointF(w * 0.528, h * 0.164),
                                QPointF(w * 0.560, h * 0.142),
                                QPointF(w * 0.560, h * 0.180)])
        g['dial'] = QRectF(w * 0.135, h * 0.250, w * 0.730, h * 0.078)
        g['mouth'] = QRectF(w * 0.545, h * 0.400, w * 0.320, w * 0.320 * 9 / 16)
        g['speaker'] = QPointF(w * 0.290, h * 0.570)
        g['speaker_rad'] = w * 0.128
        g['board'] = QRectF(w * 0.500, h * 0.625, w * 0.330, h * 0.150)
        g['knob'] = QRectF(w * 0.845, h * 0.582, w * 0.085, w * 0.085)
        bw = w * 0.078
        y = h * 0.790
        for key, k in (('hide', -2), ('mute', -1), ('bell', 0), ('lips', 1), ('settings', 2)):
            g[key] = QRectF(w / 2 + k * w * 0.118 - bw / 2, y, bw, bw)
        return g

    def draw(self, p, st):
        g = self.g
        w, h = BASE_W, BASE_H
        p.setRenderHint(QPainter.Antialiasing, True)
        soft_shadow(p, g['silhouette'])

        for key in ('ear_l', 'ear_r'):
            p.setPen(QPen(LINE, 3.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(FUR)
            p.drawPolygon(g[key])
        p.setPen(QPen(GOLD_DK, 2.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(GOLD)
        p.drawPolygon(g['crown'])

        # 木壳
        body = QRectF(g['body'])
        grad = QLinearGradient(body.topLeft(), body.bottomLeft())
        grad.setColorAt(0.0, QColor('#D9A268'))
        grad.setColorAt(1.0, QColor('#B87F45'))
        p.setPen(QPen(LINE, 3.4))
        p.setBrush(grad)
        p.drawRoundedRect(body, 28, 28)
        p.setPen(QPen(QColor(255, 226, 188, 60), 1.4))
        for i in range(1, 7):
            y = body.top() + body.height() * i / 7.0
            p.drawLine(QPointF(body.left() + 12, y), QPointF(body.right() - 12, y))

        # 刻度盘
        dial = QRectF(g['dial'])
        p.setPen(QPen(LINE, 2.6))
        p.setBrush(QColor('#FFEFD2'))
        p.drawRoundedRect(dial, 10, 10)
        p.setPen(QPen(QColor('#8A6B45'), 1.4))
        for i in range(1, 21):
            x = dial.left() + dial.width() * i / 21.0
            long = i % 5 == 0
            p.drawLine(QPointF(x, dial.top() + (7 if long else 12)),
                       QPointF(x, dial.bottom() - (7 if long else 12)))
        # 指针：随播放相位慢慢走
        frac = 0.15 + 0.7 * ((math.sin(st.anim_phase * 0.012) + 1) / 2)
        px = dial.left() + dial.width() * frac
        p.setPen(QPen(QColor('#C0392B'), 2.6))
        p.drawLine(QPointF(px, dial.top() + 4), QPointF(px, dial.bottom() - 4))

        # 布质喇叭
        c = g['speaker']
        rad = g['speaker_rad']
        p.setPen(QPen(LINE, 3.0))
        p.setBrush(QColor('#E9C79C'))
        p.drawEllipse(c, rad, rad)
        p.setPen(QPen(QColor('#A67C52'), 2.0))
        p.setBrush(QColor('#C9A47A'))
        p.drawEllipse(c, rad * 0.86, rad * 0.86)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor('#8A6B45'))
        for ring in (0.22, 0.42, 0.62):
            n = int(6 + ring * 22)
            for i in range(n):
                a = 2 * math.pi * i / n
                p.drawEllipse(QPointF(c.x() + math.cos(a) * rad * ring,
                                      c.y() + math.sin(a) * rad * ring), 1.9, 1.9)

        # 画面
        mouth = QRectF(g['mouth'])
        p.setPen(QPen(LINE, 3.0))
        p.setBrush(QColor('#5B3A22'))
        p.drawRoundedRect(mouth.adjusted(-8, -8, 8, 8), 20, 20)

        # 文字纸牌
        board = QRectF(g['board'])
        p.setPen(QPen(QColor('#8A6B45'), 2.4))
        p.setBrush(QColor('#FFF3DC'))
        p.drawRoundedRect(board, 10, 10)
        draw_board_text(p, st, board)

        # 调谐旋钮
        knob = QRectF(g['knob'])
        p.setPen(QPen(LINE, 2.4))
        p.setBrush(QColor('#F3E3C8'))
        p.drawEllipse(knob)
        p.setPen(QPen(LINE, 2.0))
        p.drawLine(knob.center(), QPointF(knob.center().x() + knob.width() * 0.26,
                                          knob.center().y() - knob.height() * 0.24))

        if not st.mouth_shut:
            punch_screen(p, mouth, 14)
        else:
            p.setPen(Qt.NoPen)
            p.setBrush(SCREEN)
            p.drawRoundedRect(mouth, 14, 14)
        draw_play_state(p, st, mouth)

        for key in ('hide', 'mute', 'bell', 'lips', 'settings'):
            active = (key == 'mute' and st.muted) or (key == 'lips' and st.mouth_shut)
            draw_bell(p, g[key], key, active, (getattr(st, 'bell_hover', False) if key == 'bell' else st.hot_btn == key))

        draw_flash(p, st, w, h)


# ---------------------------------------------------------------- 影院银幕

class CinemaSkin(SkinBase):
    """红丝绒幕布 + 银幕：电影 / 剧集 / 番剧 / 纪录片。"""
    key = 'cinema'
    label = '影院'

    def compute(self, w, h):
        g = {}
        g['curtain'] = QRectF(w * 0.050, h * 0.155, w * 0.900, h * 0.760)
        sil = QPainterPath()
        sil.addRoundedRect(g['curtain'].adjusted(-2, -2, 2, 2), 18, 18)
        g['silhouette'] = sil
        g['screen'] = QRectF(w * 0.140, h * 0.240, w * 0.720, w * 0.720 * 9 / 16)
        g['mouth'] = QRectF(g['screen'])
        g['board'] = QRectF(w * 0.180, h * 0.605, w * 0.640, h * 0.125)
        g['crown'] = QPolygonF([QPointF(w * 0.446, h * 0.128),
                                QPointF(w * 0.446, h * 0.094),
                                QPointF(w * 0.474, h * 0.114),
                                QPointF(w * 0.500, h * 0.088),
                                QPointF(w * 0.526, h * 0.114),
                                QPointF(w * 0.554, h * 0.094),
                                QPointF(w * 0.554, h * 0.128)])
        bw = w * 0.076
        y = h * 0.800
        for key, k in (('hide', -2), ('mute', -1), ('bell', 0), ('lips', 1), ('settings', 2)):
            g[key] = QRectF(w / 2 + k * w * 0.120 - bw / 2, y, bw, bw)
        return g

    def draw(self, p, st):
        g = self.g
        w, h = BASE_W, BASE_H
        p.setRenderHint(QPainter.Antialiasing, True)
        soft_shadow(p, g['silhouette'])

        # 皇冠
        p.setPen(QPen(GOLD_DK, 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(GOLD)
        p.drawPolygon(g['crown'])

        # 幕布本体 + 竖褶皱
        cur = QRectF(g['curtain'])
        grad = QLinearGradient(cur.topLeft(), cur.bottomLeft())
        grad.setColorAt(0.0, QColor('#A9323F'))
        grad.setColorAt(1.0, QColor('#7C1F2B'))
        p.setPen(QPen(QColor('#5E1420'), 3.4))
        p.setBrush(grad)
        p.drawRoundedRect(cur, 18, 18)
        n = 9
        p.save()
        for i in range(n):
            x = cur.left() + cur.width() * (i + 0.5) / n
            fold = QColor(0, 0, 0, 26) if i % 2 == 0 else QColor(255, 255, 255, 16)
            fp = QPen(fold, cur.width() / n * 0.42)
            fp.setCapStyle(Qt.FlatCap)
            p.setPen(fp)
            p.drawLine(QPointF(x, cur.top() + 8), QPointF(x, cur.bottom() - 8))
        p.restore()

        # 顶部帷幔
        val = QRectF(cur.left(), cur.top(), cur.width(), h * 0.052)
        p.save()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor('#C63B49'))
        p.drawRoundedRect(val, 14, 14)
        p.restore()
        p.setPen(QPen(GOLD, 2.0))
        p.setBrush(Qt.NoBrush)
        for i in range(10):
            x0 = val.left() + val.width() * (i + 0.5) / 10.0
            p.setPen(QPen(GOLD_DK, 1.6))
            p.setBrush(GOLD)
            p.drawEllipse(QPointF(x0, val.bottom() + 3), 4.5, 4.5)

        # 银幕外框
        scr = QRectF(g['screen'])
        p.setPen(QPen(GOLD_DK, 3.2))
        p.setBrush(QColor('#26140F'))
        p.drawRoundedRect(scr.adjusted(-10, -10, 10, 10), 8, 8)

        # 文字条（银幕下的字幕位）
        board = QRectF(g['board'])
        p.setPen(QPen(QColor('#5E1420'), 2.0))
        p.setBrush(QColor(20, 10, 8, 190))
        p.drawRoundedRect(board, 8, 8)
        draw_board_text(p, st, board, QColor('#FFE9C9'))

        if not st.mouth_shut:
            punch_screen(p, scr, 6)
        else:
            p.setPen(Qt.NoPen)
            p.setBrush(SCREEN)
            p.drawRoundedRect(scr, 6, 6)
        draw_play_state(p, st, scr)

        for key in ('hide', 'mute', 'bell', 'lips', 'settings'):
            active = (key == 'mute' and st.muted) or (key == 'lips' and st.mouth_shut)
            draw_bell(p, g[key], key, active, (getattr(st, 'bell_hover', False) if key == 'bell' else st.hot_btn == key))

        draw_flash(p, st, w, h)


# ---------------------------------------------------------------- 黑板

class BoardSkin(SkinBase):
    """黑板 + 粉笔槽：课程 / 讲座 / 科普 / 教程。"""
    key = 'board'
    label = '黑板'

    def compute(self, w, h):
        g = {}
        g['frame'] = QRectF(w * 0.065, h * 0.200, w * 0.870, h * 0.690)
        sil = QPainterPath()
        sil.addRoundedRect(g['frame'].adjusted(-2, -2, 2, 2), 20, 20)
        g['silhouette'] = sil
        g['inner'] = QRectF(w * 0.105, h * 0.235, w * 0.790, h * 0.590)
        g['mouth'] = QRectF(w * 0.185, h * 0.270, w * 0.630, w * 0.630 * 9 / 16)
        g['board'] = QRectF(w * 0.150, h * 0.565, w * 0.700, h * 0.165)
        g['tray'] = QRectF(w * 0.090, h * 0.845, w * 0.820, h * 0.045)
        g['crown'] = QPolygonF([QPointF(w * 0.446, h * 0.172),
                                QPointF(w * 0.446, h * 0.138),
                                QPointF(w * 0.474, h * 0.158),
                                QPointF(w * 0.500, h * 0.132),
                                QPointF(w * 0.526, h * 0.158),
                                QPointF(w * 0.554, h * 0.138),
                                QPointF(w * 0.554, h * 0.172)])
        bw = w * 0.076
        y = h * 0.760
        for key, k in (('hide', -2), ('mute', -1), ('bell', 0), ('lips', 1), ('settings', 2)):
            g[key] = QRectF(w / 2 + k * w * 0.120 - bw / 2, y, bw, bw)
        return g

    def draw(self, p, st):
        g = self.g
        w, h = BASE_W, BASE_H
        p.setRenderHint(QPainter.Antialiasing, True)
        soft_shadow(p, g['silhouette'])

        p.setPen(QPen(GOLD_DK, 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(GOLD)
        p.drawPolygon(g['crown'])

        # 木框
        frame = QRectF(g['frame'])
        p.setPen(QPen(LINE, 3.4))
        grad = QLinearGradient(frame.topLeft(), frame.bottomLeft())
        grad.setColorAt(0.0, QColor('#D9A268'))
        grad.setColorAt(1.0, QColor('#B87F45'))
        p.setBrush(grad)
        p.drawRoundedRect(frame, 20, 20)

        # 黑板面
        inner = QRectF(g['inner'])
        p.setPen(QPen(QColor('#1E3527'), 2.4))
        p.setBrush(QColor('#2F4F3A'))
        p.drawRoundedRect(inner, 8, 8)
        # 黑板擦痕
        p.setPen(QPen(QColor(255, 255, 255, 16), 6, Qt.SolidLine, Qt.RoundCap))
        for i in range(4):
            y0 = inner.top() + inner.height() * (0.12 + i * 0.22)
            p.drawLine(QPointF(inner.left() + 24, y0), QPointF(inner.left() + 150, y0 + 6))

        mouth = QRectF(g['mouth'])
        p.setPen(QPen(QColor('#F1EAD9'), 2.6))
        p.setBrush(QColor('#22382A'))
        p.drawRoundedRect(mouth.adjusted(-7, -7, 7, 7), 8, 8)

        board = QRectF(g['board'])
        draw_board_text(p, st, board, QColor('#F4F1DE'))

        # 粉笔槽 + 两支粉笔
        tray = QRectF(g['tray'])
        p.setPen(QPen(WOOD_DK, 2.4))
        p.setBrush(QColor('#C98B52'))
        p.drawRoundedRect(tray, 8, 8)
        for i, col in enumerate(('#FFFDF5', '#F2C14E')):
            r = QRectF(tray.left() + tray.width() * (0.20 + i * 0.16),
                       tray.top() + tray.height() * 0.22, w * 0.075, w * 0.024)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(col))
            p.drawRoundedRect(r, 5, 5)

        if not st.mouth_shut:
            punch_screen(p, mouth, 6)
        else:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor('#22382A'))
            p.drawRoundedRect(mouth, 6, 6)
        draw_play_state(p, st, mouth)

        for key in ('hide', 'mute', 'bell', 'lips', 'settings'):
            active = (key == 'mute' and st.muted) or (key == 'lips' and st.mouth_shut)
            draw_bell(p, g[key], key, active, (getattr(st, 'bell_hover', False) if key == 'bell' else st.hot_btn == key))

        draw_flash(p, st, w, h)


# ---------------------------------------------------------------- 掌机

class HandheldSkin(SkinBase):
    """掌机：游戏实况 / 攻略 / 电竞。"""
    key = 'handheld'
    label = '掌机'

    def compute(self, w, h):
        g = {}
        g['body'] = QRectF(w * 0.170, h * 0.135, w * 0.660, h * 0.790)
        sil = QPainterPath()
        sil.addRoundedRect(g['body'].adjusted(-2, -2, 2, 2), 36, 36)
        ear_l = QPolygonF([QPointF(w * 0.205, h * 0.150),
                           QPointF(w * 0.250, h * 0.075),
                           QPointF(w * 0.310, h * 0.150)])
        ear_r = QPolygonF([QPointF(w * 0.690, h * 0.150),
                           QPointF(w * 0.750, h * 0.075),
                           QPointF(w * 0.795, h * 0.150)])
        for e in (ear_l, ear_r):
            ep = QPainterPath()
            ep.addPolygon(e)
            ep.closeSubpath()
            sil = sil.united(ep)
        g['silhouette'] = sil
        g['ear_l'], g['ear_r'] = ear_l, ear_r
        g['crown'] = QPolygonF([QPointF(w * 0.446, h * 0.118),
                                QPointF(w * 0.446, h * 0.084),
                                QPointF(w * 0.474, h * 0.104),
                                QPointF(w * 0.500, h * 0.078),
                                QPointF(w * 0.526, h * 0.104),
                                QPointF(w * 0.554, h * 0.084),
                                QPointF(w * 0.554, h * 0.118)])
        g['screen'] = QRectF(w * 0.235, h * 0.200, w * 0.530, w * 0.530 * 9 / 16)
        g['mouth'] = QRectF(g['screen'])
        g['board'] = QRectF(w * 0.235, h * 0.440, w * 0.530, h * 0.085)
        g['dpad'] = QPointF(w * 0.305, h * 0.630)
        g['btn_a'] = QPointF(w * 0.688, h * 0.600)
        g['btn_b'] = QPointF(w * 0.760, h * 0.655)
        g['holes'] = QPointF(w * 0.720, h * 0.760)
        bw = w * 0.072
        y = h * 0.800
        for key, k in (('hide', -2), ('mute', -1), ('bell', 0), ('lips', 1), ('settings', 2)):
            g[key] = QRectF(w / 2 + k * w * 0.112 - bw / 2, y, bw, bw)
        return g

    def draw(self, p, st):
        g = self.g
        w, h = BASE_W, BASE_H
        p.setRenderHint(QPainter.Antialiasing, True)
        soft_shadow(p, g['silhouette'])

        for key in ('ear_l', 'ear_r'):
            p.setPen(QPen(LINE, 3.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(FUR)
            p.drawPolygon(g[key])
        p.setPen(QPen(GOLD_DK, 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(GOLD)
        p.drawPolygon(g['crown'])

        body = QRectF(g['body'])
        grad = QLinearGradient(body.topLeft(), body.bottomLeft())
        grad.setColorAt(0.0, QColor('#D9D2E8'))
        grad.setColorAt(1.0, QColor('#B7ACC9'))
        p.setPen(QPen(LINE, 3.4))
        p.setBrush(grad)
        p.drawRoundedRect(body, 36, 36)
        p.setPen(QPen(QColor(255, 255, 255, 70), 2.0))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(body.adjusted(10, 10, -10, -10), 28, 28)

        # 屏幕
        scr = QRectF(g['screen'])
        p.setPen(QPen(LINE, 3.0))
        p.setBrush(QColor('#40354A'))
        p.drawRoundedRect(scr.adjusted(-10, -10, 10, 10), 14, 14)

        # 屏幕下方状态条
        board = QRectF(g['board'])
        p.setPen(QPen(QColor('#8C82A0'), 2.0))
        p.setBrush(QColor('#F4F0FF'))
        p.drawRoundedRect(board, 8, 8)
        draw_board_text(p, st, board)

        # 十字键
        d = g['dpad']
        arm = w * 0.052
        p.setPen(Qt.NoPen)
        p.setBrush(QColor('#4A4257'))
        p.drawRoundedRect(QRectF(d.x() - arm / 2, d.y() - arm * 1.5, arm, arm * 3), 5, 5)
        p.drawRoundedRect(QRectF(d.x() - arm * 1.5, d.y() - arm / 2, arm * 3, arm), 5, 5)
        p.setBrush(QColor(255, 255, 255, 50))
        p.drawEllipse(d, arm * 0.30, arm * 0.30)

        # AB 键
        for c, label, col in ((g['btn_a'], 'A', '#E8737F'), (g['btn_b'], 'B', '#F2C14E')):
            p.setPen(QPen(LINE, 2.4))
            p.setBrush(QColor(col))
            p.drawEllipse(c, w * 0.040, w * 0.040)
            f = QFont(st.font)
            f.setPixelSize(15)
            f.setBold(True)
            p.setFont(f)
            p.setPen(QColor('#5E3117'))
            p.drawText(QRectF(c.x() - w * 0.040, c.y() - w * 0.040, w * 0.080, w * 0.080),
                       Qt.AlignCenter, label)

        # 侧面装饰线（放在 AB 键外侧，避开铃铛）
        p.setPen(QPen(QColor(108, 99, 124, 170), 3.0, Qt.SolidLine, Qt.RoundCap))
        for i in range(3):
            x0 = w * 0.795 + i * w * 0.014
            p.drawLine(QPointF(x0, h * 0.735), QPointF(x0 + w * 0.006, h * 0.775))

        if not st.mouth_shut:
            punch_screen(p, scr, 8)
        else:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor('#40354A'))
            p.drawRoundedRect(scr, 8, 8)
        draw_play_state(p, st, scr)

        for key in ('hide', 'mute', 'bell', 'lips', 'settings'):
            active = (key == 'mute' and st.muted) or (key == 'lips' and st.mouth_shut)
            draw_bell(p, g[key], key, active, (getattr(st, 'bell_hover', False) if key == 'bell' else st.hot_btn == key))

        draw_flash(p, st, w, h)


# ---------------------------------------------------------------- 导播台

class StudioSkin(SkinBase):
    """导播台：直播 / 带货 / 连麦。ON AIR 灯呼吸闪烁，推子随动画微动。"""
    key = 'studio'
    label = '导播台'

    def compute(self, w, h):
        g = {}
        g['body'] = QRectF(w * 0.055, h * 0.190, w * 0.890, h * 0.730)
        sil = QPainterPath()
        sil.addRoundedRect(g['body'].adjusted(-2, -2, 2, 2), 18, 18)
        g['silhouette'] = sil
        g['monitor'] = QRectF(w * 0.270, h * 0.250, w * 0.460, w * 0.460 * 9 / 16)
        g['mouth'] = QRectF(g['monitor'])
        g['mon_l'] = QRectF(w * 0.085, h * 0.255, w * 0.160, w * 0.160 * 9 / 16)
        g['mon_r'] = QRectF(w * 0.755, h * 0.255, w * 0.160, w * 0.160 * 9 / 16)
        g['air'] = QPointF(w * 0.105, h * 0.222)
        g['board'] = QRectF(w * 0.120, h * 0.545, w * 0.760, h * 0.145)
        g['crown'] = QPolygonF([QPointF(w * 0.446, h * 0.160),
                                QPointF(w * 0.446, h * 0.126),
                                QPointF(w * 0.474, h * 0.146),
                                QPointF(w * 0.500, h * 0.120),
                                QPointF(w * 0.526, h * 0.146),
                                QPointF(w * 0.554, h * 0.126),
                                QPointF(w * 0.554, h * 0.160)])
        bw = w * 0.070
        y = h * 0.845
        for key, k in (('hide', -2), ('mute', -1), ('bell', 0), ('lips', 1), ('settings', 2)):
            g[key] = QRectF(w / 2 + k * w * 0.112 - bw / 2, y, bw, bw)
        return g

    def draw(self, p, st):
        g = self.g
        w, h = BASE_W, BASE_H
        p.setRenderHint(QPainter.Antialiasing, True)
        soft_shadow(p, g['silhouette'])

        p.setPen(QPen(GOLD_DK, 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(GOLD)
        p.drawPolygon(g['crown'])

        body = QRectF(g['body'])
        grad = QLinearGradient(body.topLeft(), body.bottomLeft())
        grad.setColorAt(0.0, QColor('#4A4A57'))
        grad.setColorAt(1.0, QColor('#2E2E38'))
        p.setPen(QPen(QColor('#1B1B22'), 3.4))
        p.setBrush(grad)
        p.drawRoundedRect(body, 18, 18)
        p.setPen(QPen(QColor(255, 255, 255, 34), 1.6))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(body.adjusted(8, 8, -8, -8), 12, 12)

        # ON AIR 灯（呼吸）
        air = g['air']
        pulse = (math.sin(st.anim_phase * 0.10) + 1) / 2
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(230, 60, 60, int(60 + 90 * pulse)))
        p.drawEllipse(air, w * 0.030, w * 0.030)
        p.setBrush(QColor('#E84040'))
        p.drawEllipse(air, w * 0.018, w * 0.018)
        f = QFont(st.font)
        f.setPixelSize(12)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor('#FFB3B3'))
        p.drawText(QRectF(air.x() + w * 0.030, air.y() - h * 0.014, w * 0.170, h * 0.028),
                   Qt.AlignVCenter | Qt.AlignLeft, 'ON AIR')

        # 主监视器
        mon = QRectF(g['mouth'])
        p.setPen(QPen(QColor('#12121A'), 3.2))
        p.setBrush(QColor('#0E0E14'))
        p.drawRoundedRect(mon.adjusted(-10, -10, 10, 10), 8, 8)

        # 两侧小监视器
        for key in ('mon_l', 'mon_r'):
            r = QRectF(g[key])
            p.setPen(QPen(QColor('#12121A'), 2.6))
            p.setBrush(QColor('#1B1B24'))
            p.drawRoundedRect(r, 6, 6)
            p.setPen(QPen(QColor(120, 200, 255, 60), 1.6))
            p.setBrush(Qt.NoBrush)
            for i in range(3):
                y0 = r.top() + r.height() * (0.28 + i * 0.22)
                p.drawLine(QPointF(r.left() + 8, y0), QPointF(r.right() - 8, y0))

        # 文字面板
        board = QRectF(g['board'])
        p.setPen(QPen(QColor('#12121A'), 2.4))
        p.setBrush(QColor('#1F1F28'))
        p.drawRoundedRect(board, 8, 8)
        draw_board_text(p, st, board, QColor('#EAF2FF'))

        # 推子
        fx0 = board.left() + w * 0.050
        for i in range(5):
            x = fx0 + i * w * 0.150
            p.setPen(QPen(QColor('#6A6A7A'), 3.0))
            p.drawLine(QPointF(x, h * 0.720), QPointF(x, h * 0.800))
            pos = 0.25 + 0.5 * ((math.sin(st.anim_phase * 0.03 + i * 1.3) + 1) / 2)
            y = h * 0.720 + (h * 0.080) * pos
            p.setPen(Qt.NoPen)
            p.setBrush(QColor('#E9E4D8'))
            p.drawRoundedRect(QRectF(x - w * 0.020, y - h * 0.012, w * 0.040, h * 0.024), 5, 5)

        if not st.mouth_shut:
            punch_screen(p, mon, 6)
        else:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor('#0E0E14'))
            p.drawRoundedRect(mon, 6, 6)
        draw_play_state(p, st, mon)

        for key in ('hide', 'mute', 'bell', 'lips', 'settings'):
            active = (key == 'mute' and st.muted) or (key == 'lips' and st.mouth_shut)
            draw_bell(p, g[key], key, active, (getattr(st, 'bell_hover', False) if key == 'bell' else st.hot_btn == key))

        draw_flash(p, st, w, h)


# ---------------------------------------------------------------- 竖屏手机

class PhoneSkin(SkinBase):
    """竖屏手机：Vlog / 美食 / 萌宠 / 搞笑 这类竖屏短视频。"""
    key = 'phone'
    label = '竖屏手机'

    def compute(self, w, h):
        g = {}
        g['body'] = QRectF(w * 0.235, h * 0.075, w * 0.530, h * 0.790)
        sil = QPainterPath()
        sil.addRoundedRect(g['body'].adjusted(-2, -2, 2, 2), 44, 44)
        ear_l = QPolygonF([QPointF(w * 0.262, h * 0.096),
                           QPointF(w * 0.300, h * 0.022),
                           QPointF(w * 0.352, h * 0.096)])
        ear_r = QPolygonF([QPointF(w * 0.648, h * 0.096),
                           QPointF(w * 0.700, h * 0.022),
                           QPointF(w * 0.738, h * 0.096)])
        for e in (ear_l, ear_r):
            ep = QPainterPath()
            ep.addPolygon(e)
            ep.closeSubpath()
            sil = sil.united(ep)
        g['silhouette'] = sil
        g['ear_l'], g['ear_r'] = ear_l, ear_r
        g['crown'] = QPolygonF([QPointF(w * 0.450, h * 0.058),
                                QPointF(w * 0.450, h * 0.026),
                                QPointF(w * 0.476, h * 0.044),
                                QPointF(w * 0.500, h * 0.020),
                                QPointF(w * 0.524, h * 0.044),
                                QPointF(w * 0.550, h * 0.026),
                                QPointF(w * 0.550, h * 0.058)])
        g['screen'] = QRectF(w * 0.262, h * 0.108, w * 0.476, h * 0.610)
        g['mouth'] = QRectF(g['screen'])
        g['notch'] = QRectF(w * 0.428, h * 0.098, w * 0.144, h * 0.026)
        g['board'] = QRectF(w * 0.262, h * 0.722, w * 0.476, h * 0.055)
        g['homebar'] = QRectF(w * 0.420, h * 0.785, w * 0.160, h * 0.010)
        bw = w * 0.052
        y = h * 0.818
        for key, k in (('hide', -2), ('mute', -1), ('bell', 0), ('lips', 1), ('settings', 2)):
            g[key] = QRectF(w / 2 + k * w * 0.108 - bw / 2, y, bw, bw)
        return g

    def draw(self, p, st):
        g = self.g
        w, h = BASE_W, BASE_H
        p.setRenderHint(QPainter.Antialiasing, True)
        soft_shadow(p, g['silhouette'], dx=5, dy=9)

        for key in ('ear_l', 'ear_r'):
            p.setPen(QPen(LINE, 3.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(FUR)
            p.drawPolygon(g[key])
        p.setPen(QPen(GOLD_DK, 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(GOLD)
        p.drawPolygon(g['crown'])

        body = QRectF(g['body'])
        grad = QLinearGradient(body.topLeft(), body.bottomLeft())
        grad.setColorAt(0.0, QColor('#4A4753'))
        grad.setColorAt(1.0, QColor('#2B2933'))
        p.setPen(QPen(QColor('#17161D'), 3.2))
        p.setBrush(grad)
        p.drawRoundedRect(body, 44, 44)
        p.setPen(QPen(QColor(255, 255, 255, 40), 2.0))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(body.adjusted(7, 7, -7, -7), 38, 38)

        scr = QRectF(g['screen'])
        p.setPen(Qt.NoPen)
        p.setBrush(QColor('#101018'))
        p.drawRoundedRect(scr, 26, 26)

        # 刘海
        notch = QRectF(g['notch'])
        p.setPen(Qt.NoPen)
        p.setBrush(QColor('#17161D'))
        p.drawRoundedRect(notch, 9, 9)

        if not st.mouth_shut:
            punch_screen(p, scr, 24)
        else:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor('#101018'))
            p.drawRoundedRect(scr, 24, 24)
        draw_play_state(p, st, scr)

        # 屏幕上的文字浮层：必须画在挖空之后，否则会被一起擦掉
        board = QRectF(g['board'])
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 160))
        p.drawRoundedRect(board, 12, 12)
        draw_board_text(p, st, board, QColor('#F6F1E8'))

        # home bar
        hb = QRectF(g['homebar'])
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 60))
        p.drawRoundedRect(hb, hb.height() / 2, hb.height() / 2)

        for key in ('hide', 'mute', 'bell', 'lips', 'settings'):
            active = (key == 'mute' and st.muted) or (key == 'lips' and st.mouth_shut)
            draw_bell(p, g[key], key, active, (getattr(st, 'bell_hover', False) if key == 'bell' else st.hot_btn == key))

        draw_flash(p, st, w, h)


# ---------------------------------------------------------------- 猫（抽象版，默认外观）

class AbstractCatSkin(SkinBase):
    """默认外观：和其余八套同一套抽象语言——圆角机身、猫耳、皇冠、画面区、胸前牌、项圈五铃铛。"""

    key = 'cat'
    label = '猫猫'

    def compute(self, w, h):
        g = {}
        g['body'] = QRectF(w * 0.150, h * 0.105, w * 0.700, h * 0.695)
        g['radius'] = w * 0.072
        sil = QPainterPath()
        sil.addRoundedRect(g['body'].adjusted(-2, -2, 2, 2), g['radius'], g['radius'])
        ear_l = QPolygonF([QPointF(w * 0.194, h * 0.178),
                           QPointF(w * 0.224, h * 0.040),
                           QPointF(w * 0.304, h * 0.178)])
        ear_r = QPolygonF([QPointF(w * 0.806, h * 0.178),
                           QPointF(w * 0.776, h * 0.040),
                           QPointF(w * 0.696, h * 0.178)])
        for e in (ear_l, ear_r):
            ep = QPainterPath()
            ep.addPolygon(e)
            ep.closeSubpath()
            sil = sil.united(ep)
        g['silhouette'] = sil
        g['ear_l'], g['ear_r'] = ear_l, ear_r
        g['ear_in_l'] = QPolygonF([QPointF(w * 0.216, h * 0.168),
                                   QPointF(w * 0.228, h * 0.086),
                                   QPointF(w * 0.276, h * 0.168)])
        g['ear_in_r'] = QPolygonF([QPointF(w * 0.784, h * 0.168),
                                   QPointF(w * 0.772, h * 0.086),
                                   QPointF(w * 0.724, h * 0.168)])
        g['crown'] = QPolygonF([QPointF(w * 0.442, h * 0.080),
                                QPointF(w * 0.442, h * 0.040),
                                QPointF(w * 0.472, h * 0.062),
                                QPointF(w * 0.500, h * 0.032),
                                QPointF(w * 0.528, h * 0.062),
                                QPointF(w * 0.558, h * 0.040),
                                QPointF(w * 0.558, h * 0.080)])
        g['eye_l'] = QPointF(w * 0.372, h * 0.168)
        g['eye_r'] = QPointF(w * 0.628, h * 0.168)
        g['eye_r2'] = w * 0.036
        g['nose'] = QPointF(w * 0.500, h * 0.192)
        g['screen'] = QRectF(w * 0.220, h * 0.215, w * 0.560, w * 0.560 * 9 / 16)
        g['mouth'] = QRectF(g['screen'])
        g['board'] = QRectF(w * 0.180, h * 0.470, w * 0.640, h * 0.110)
        g['collar'] = QRectF(w * 0.185, h * 0.575, w * 0.630, h * 0.075)
        bw = w * 0.074
        y = h * 0.612
        for key, k in (('hide', -2), ('mute', -1), ('bell', 0), ('lips', 1), ('settings', 2)):
            g[key] = QRectF(w / 2 + k * w * 0.112 - bw / 2, y, bw, bw)
        g['feet_l'] = QRectF(w * 0.205, h * 0.700, w * 0.150, h * 0.078)
        g['feet_r'] = QRectF(w * 0.645, h * 0.700, w * 0.150, h * 0.078)
        return g

    def crown_hit(self):
        """皇冠就是换肤开关：点击区比图形放宽一点，皇冠尖角也能点到。"""
        g = self.g
        if not g or 'crown' not in g:
            return None
        return g['crown'].boundingRect().adjusted(-14, -16, 14, 16)

    def draw(self, p, st):
        g = self.g
        w, h = BASE_W, BASE_H
        p.setRenderHint(QPainter.Antialiasing, True)
        soft_shadow(p, g['silhouette'])

        # 猫耳
        for key in ('ear_l', 'ear_r'):
            p.setPen(QPen(LINE, 3.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(FUR)
            p.drawPolygon(g[key])
        p.setPen(Qt.NoPen)
        p.setBrush(QColor('#FFD9B0'))
        p.drawPolygon(g['ear_in_l'])
        p.drawPolygon(g['ear_in_r'])

        # 皇冠（也是换肤按钮：悬停发光，点击弹一下）
        chot = bool(getattr(st, 'crown_hot', False))
        cpulse = float(getattr(st, 'crown_pulse', 0) or 0)
        cb = g['crown'].boundingRect()
        if chot or cpulse > 0:
            # 用加宽描边做随形的外发光，别用椭圆光斑（会和机身拼成一块补丁）
            lvl = 1.0 if chot else min(1.0, cpulse / 8.0)
            p.setBrush(Qt.NoBrush)
            for wd, al in ((11, int(38 * lvl)), (7, int(70 * lvl)), (4, int(120 * lvl))):
                p.setPen(QPen(QColor(255, 236, 150, al), wd, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                p.drawPolygon(g['crown'])
        if cpulse > 0:
            k = min(1.0, cpulse / 10.0)
            p.save()
            p.translate(cb.center())
            sc = 1.0 + 0.22 * math.sin(k * math.pi)
            p.scale(sc, sc)
            p.translate(-cb.center())
        p.setPen(QPen(GOLD_DK, 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(QColor('#FFDC6A') if chot else GOLD)
        p.drawPolygon(g['crown'])
        if chot or cpulse > 0:
            # 一圈亮边，让"这里能点"更明确
            p.setPen(QPen(QColor(255, 250, 210, 190 if chot else 120), 1.6))
            p.setBrush(Qt.NoBrush)
            p.drawPolygon(g['crown'])
        if cpulse > 0:
            p.restore()

        # 机身
        body = QRectF(g['body'])
        grad = QLinearGradient(body.topLeft(), body.bottomLeft())
        grad.setColorAt(0.0, QColor('#FBB86B'))
        grad.setColorAt(1.0, QColor('#EE9A4A'))
        p.setPen(QPen(LINE, 3.4))
        p.setBrush(grad)
        p.drawRoundedRect(body, g['radius'], g['radius'])
        p.setPen(QPen(QColor(255, 255, 255, 46), 2.0))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(body.adjusted(8, 8, -8, -8), g['radius'] * 0.86, g['radius'] * 0.86)

        # 眼睛 + 鼻子 + 胡须
        er = g['eye_r2']
        # 音响震动：电平越高，眼睛鼓得越大、抖动越猛，像被低音顶着往外弹
        lv = float(getattr(st, 'level', 0.0) or 0.0)
        peak = float(getattr(st, 'level_peak', lv) or 0.0)
        ph = float(getattr(st, 'anim_phase', 0.0))
        if lv > 0.02:
            # 主震：跟相位走的上下抖，幅度随电平；再叠一层高频小抖，像喇叭震膜
            jit_y = math.sin(ph * 1.15) * 2.6 * lv + math.sin(ph * 4.7) * 0.9 * lv
            jit_x = math.sin(ph * 0.83 + 1.3) * 1.4 * lv
            scl = 1.0 + 0.16 * lv          # 眼睛整体胀大
            sq = 1.0 + 0.10 * lv           # 纵向再拉一点，制造"被震开"的错觉
        else:
            jit_y = jit_x = 0.0
            scl = sq = 1.0
        for c in (g['eye_l'], g['eye_r']):
            cx = c.x() + jit_x
            cy = c.y() + jit_y
            # 震动光晕：电平冲上来时眼睛外圈发暖光（环状，别糊在眼珠上）
            if peak > 0.05:
                r2 = er * (2.35 + 0.55 * peak)
                halo = QRadialGradient(QPointF(cx, cy), r2)
                a = int(min(170, 200 * peak))
                halo.setColorAt(0.0, QColor(255, 235, 190, int(a * 0.30)))
                halo.setColorAt(0.50, QColor(255, 214, 150, a))
                halo.setColorAt(0.80, QColor(255, 186, 110, int(a * 0.45)))
                halo.setColorAt(1.0, QColor(255, 170, 90, 0))
                ring = QPainterPath()
                ring.addEllipse(QPointF(cx, cy), r2, r2)
                inner = QPainterPath()
                inner.addEllipse(QPointF(cx, cy), er * 1.16 * scl, er * 1.16 * scl * sq)
                p.setPen(Qt.NoPen)
                p.setBrush(halo)
                p.drawPath(ring.subtracted(inner))
            p.setPen(Qt.NoPen)
            p.setBrush(QColor('#3A1F14'))
            p.drawEllipse(QPointF(cx, cy), er * scl, er * 1.06 * scl * sq)
            # 高光跟着抖一点点，眼睛就有"在震"的活气（不是整块在平移）
            p.setBrush(QColor(255, 255, 255, 210))
            p.drawEllipse(QPointF(cx - er * 0.32 + jit_x * 0.6, cy - er * 0.38 + jit_y * 0.6),
                          er * 0.26 * scl, er * 0.26 * scl)
        n = g['nose']
        p.setPen(QPen(QColor('#B4602F'), 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(QColor('#E27F6B'))
        p.drawPolygon(QPolygonF([QPointF(n.x() - w * 0.020, n.y() - h * 0.007),
                                 QPointF(n.x() + w * 0.020, n.y() - h * 0.007),
                                 QPointF(n.x(), n.y() + h * 0.013)]))
        p.setPen(QPen(QColor(122, 62, 26, 200), 2.4, Qt.SolidLine, Qt.RoundCap))
        for side in (-1, 1):
            for i, dy in enumerate((-0.010, 0.006)):
                x0 = w * (0.500 + side * 0.070)
                x1 = w * (0.500 + side * 0.192)
                p.drawLine(QPointF(x0, h * (0.196 + dy)), QPointF(x1, h * (0.189 + dy * 1.8)))

        # 画面区（嘴）
        scr = QRectF(g['screen'])
        p.setPen(QPen(LINE, 3.0))
        p.setBrush(SCREEN)
        p.drawRoundedRect(scr, 16, 16)
        if not st.mouth_shut:
            punch_screen(p, scr, 15)
        else:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor('#2A1216'))
            p.drawRoundedRect(scr, 15, 15)
        draw_play_state(p, st, scr)

        # 项圈
        col = QRectF(g['collar'])
        path = QPainterPath()
        path.moveTo(col.left(), col.top() + col.height() * 0.30)
        path.quadTo(col.center().x(), col.bottom() + col.height() * 0.20,
                    col.right(), col.top() + col.height() * 0.30)
        p.setPen(QPen(LINE, 3.4, Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)

        # 胸前牌
        board = QRectF(g['board'])
        p.setPen(QPen(QColor('#B98450'), 2.4))
        p.setBrush(CREAM)
        p.drawRoundedRect(board, 10, 10)
        p.setPen(QPen(QColor(0, 0, 0, 16), 1.4))
        for i in (0.30, 0.70):
            yy = board.top() + board.height() * i
            p.drawLine(QPointF(board.left() + 10, yy), QPointF(board.right() - 10, yy))
        draw_board_text(p, st, board, TEXT)

        # 爪子
        for key in ('feet_l', 'feet_r'):
            f = QRectF(g[key])
            p.setPen(QPen(LINE, 2.6))
            p.setBrush(FUR)
            p.drawEllipse(f)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor('#F794A0'))
            cx = f.center().x()
            cy = f.center().y() + f.height() * 0.10
            p.drawEllipse(QPointF(cx, cy), f.width() * 0.115, f.height() * 0.115)
            for dx in (-0.22, 0.22):
                p.drawEllipse(QPointF(cx + f.width() * dx, cy - f.height() * 0.17),
                              f.width() * 0.078, f.height() * 0.078)

        # 五只铃铛
        for key in ('hide', 'mute', 'bell', 'lips', 'settings'):
            active = (key == 'mute' and st.muted) or (key == 'lips' and st.mouth_shut)
            draw_bell(p, g[key], key, active, (getattr(st, 'bell_hover', False) if key == 'bell' else st.hot_btn == key))

        draw_flash(p, st, w, h)


# ---------------------------------------------------------------- 猫（原有外观的包装）

class CatRenderer(SkinBase):
    """经典猫（legacycat）：几何直接复用 main.geometry()，绘制走 main 的老绘制代码。"""
    key = 'legacycat'
    label = '猫猫（经典）'

    def __init__(self, geom_func):
        super().__init__()
        self._geom = geom_func

    def compute(self, w, h):
        return self._geom(w, h)

    def draw(self, p, st):
        # 老绘制要自己开 QPainter，见 main.CatSkin.paintEvent 的 legacycat 分支
        pass


REGISTRY = {}


def register(cls):
    REGISTRY[cls.key] = cls
    return cls


def make_skin(key, geom_func=None):
    key = norm_skin(key)
    if key == 'legacycat':
        return CatRenderer(geom_func)
    cls = {'cat': AbstractCatSkin, 'boombox': BoomboxSkin, 'tv': TVSkin,
           'radio': RadioSkin, 'cinema': CinemaSkin, 'board': BoardSkin,
           'handheld': HandheldSkin, 'studio': StudioSkin, 'phone': PhoneSkin}.get(key)
    return cls() if cls else AbstractCatSkin()


SKIN_ORDER = ['cat', 'boombox', 'tv', 'radio', 'cinema', 'board', 'handheld', 'studio', 'phone']
SKIN_LABELS = {'cat': '猫猫', 'boombox': '收录机', 'tv': '电视机', 'radio': '收音机',
               'cinema': '影院', 'board': '黑板', 'handheld': '掌机',
               'studio': '导播台', 'phone': '竖屏手机', 'legacycat': '猫猫（经典）'}

# 已经画出来的皮肤。规则里指向还没实现的皮肤时，一律退回 cat，避免出现空白窗口。
# legacycat 保留给老绘制（--skin legacycat），不进菜单，不在 SKIN_ORDER 里。
IMPLEMENTED = tuple(SKIN_ORDER) + ('legacycat',)


# ---------------------------------------------------------------- 自动判定

DEFAULT_RULES = {
    "default": "cat",
    "rules": [
        {"skin": "radio", "w": 10,
         "category": ["Podcasts"],
         "tag": ["播客", "电台", "有声书", "相声", "评书", "访谈节目"]},
        {"skin": "boombox", "w": 10,
         "site": ["music.163.com", "y.qq.com", "kuwo.cn", "kugou.com", "migu.cn"],
         "category": ["Music"],
         "tag": ["音乐", "歌曲", "MV", "翻唱", "纯音乐", "演奏", "音乐现场"],
         "title": ["音乐", "歌曲", "歌单", "听歌", "BGM", "伴奏", "翻唱", "演唱会", "合唱"]},
        {"skin": "tv", "w": 10,
         "site": ["news.cctv.com", "finance.sina.com.cn"],
         "category": ["News & Politics"],
         "tag": ["新闻", "时事", "财经", "发布会", "访谈"],
         "title": ["新闻联播", "焦点访谈", "发布会", "记者会"]},
        {"skin": "studio", "w": 8,
         "site": ["live.douyin.com", "live.kuaishou.com", "live.yy.com"],
         "tag": ["直播", "带货", "连麦", "直播带货"]},
        {"skin": "cinema", "w": 9,
         "category": ["Film & Animation", "Movies", "Shows"],
         "tag": ["电影", "剧集", "番剧", "纪录片", "预告", "花絮"]},
        {"skin": "board", "w": 9,
         "category": ["Education", "Science & Technology", "Howto & Style"],
         "tag": ["教程", "课程", "讲座", "科普", "教学", "编程", "考研"]},
        {"skin": "handheld", "w": 9,
         "category": ["Gaming"],
         "tag": ["游戏", "实况", "攻略", "电竞", "开箱"]},
        {"skin": "phone", "w": 6,
         "tag": ["Vlog", "美食", "萌宠", "搞笑", "旅行", "穿搭", "日常"]}
    ]
}


def load_rules(path):
    """读外置规则表；文件不存在就写一份默认的，方便用户直接改。"""
    import json
    import os
    try:
        if os.path.isfile(path):
            with open(path, 'r', encoding='utf-8') as f:
                d = json.load(f)
            if isinstance(d, dict) and isinstance(d.get('rules'), list):
                return d
        else:
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(DEFAULT_RULES, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print('规则表读取失败，用内置规则', e)
    return DEFAULT_RULES


def norm_skin(key):
    key = (key or 'cat').lower()
    return key if key in IMPLEMENTED else 'cat'


def judge_skin(url, info=None, title='', rules=None):
    """按站点 / 分类 / 标签 / 标题打分选皮肤。

    返回 (皮肤 key, 命中说明)。没有规则命中时走兜底：
    直播 → 导播台；抖音快手的短视频 → 猫；超长视频 → 猫。
    """
    from urllib.parse import urlparse
    rules = rules or DEFAULT_RULES
    info = info or {}
    try:
        host = (urlparse(url or '').netloc or '').lower()
    except Exception:
        host = ''
    if host.startswith('www.'):
        host = host[4:]
    tags = [str(t) for t in (info.get('tags') or [])]
    cats = [str(c) for c in (info.get('categories') or [])]
    ttl = title or str(info.get('title') or '')

    best, best_score, best_hit = rules.get('default', 'cat'), 0, ''
    for r in rules.get('rules') or []:
        w = int(r.get('w') or 1)
        score, hits = 0, []
        for s in r.get('site') or []:
            if s and s.lower() in host:
                score += w
                hits.append('站点 ' + s)
        for c in r.get('category') or []:
            if any(c.lower() in x.lower() for x in cats):
                score += w
                hits.append('分类 ' + c)
        for t in r.get('tag') or []:
            if any(t in x for x in tags):
                score += w
                hits.append('标签 ' + t)
        for k in r.get('title') or []:
            if k and k in ttl:
                score += w
                hits.append('标题 ' + k)
        if score > best_score:
            best, best_score, best_hit = r.get('skin') or 'cat', score, '、'.join(hits[:2])

    if best_score == 0:
        dur = info.get('duration') or 0
        if info.get('is_live'):
            best, best_hit = 'studio', '兜底：直播'
        elif dur and dur < 240 and ('douyin' in host or 'kuaishou' in host):
            best, best_hit = 'cat', '兜底：短视频'
        elif dur and dur > 1500:
            best, best_hit = 'cat', '兜底：长视频'
        else:
            best, best_hit = rules.get('default', 'cat'), '兜底：默认'
    raw = best
    key = norm_skin(best)
    if key != raw:
        best_hit = (best_hit + f'；{raw} 皮肤还没做，先用猫').lstrip('；')
    return key, best_hit