"""生成安装包/快捷方式用的 app.ico（多尺寸），图案跟托盘图标一致。"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'catplayer'))
sys.path.insert(0, os.path.join(ROOT, '.pylibs'))

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QApplication

app = QApplication.instance() or QApplication(sys.argv)

import main as app_main  # noqa: E402

FUR, LINE, EYE, NOSE = app_main.FUR, app_main.LINE, app_main.EYE, app_main.NOSE


def render(size=256):
    """按 100 单位坐标绘制，放大到任意尺寸都清晰。"""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(size / 100.0, size / 100.0)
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
    return pm


png = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'app_256.png')
render(256).save(png, 'PNG')
print('png ->', png)

from PIL import Image  # noqa: E402

im = Image.open(png).convert('RGBA')
ico = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'app.ico')
im.save(ico, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print('ico ->', ico, os.path.getsize(ico))