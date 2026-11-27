"""卡通小人 + 小键盘的绘制与动画状态机。

全部用 QPainter 矢量绘制，无外部图片素材。状态机由外部 60fps 定时器
调用 tick() 推进，paintEvent() 负责渲染。
"""
from __future__ import annotations

import math
import random

from PyQt6.QtCore import QPoint, QPointF, QRectF, Qt
from PyQt6.QtGui import (QColor, QFont, QLinearGradient, QPainter,
                         QPainterPath, QPen, QPolygonF)
from PyQt6.QtWidgets import QWidget

# ---- 画布 / 几何常量 ----
WIDGET_W = 320
WIDGET_H = 380

HEAD_X, HEAD_Y = 160, 142      # 头部中心
HEAD_R = 46                    # 头部半径
EYE_L = QPointF(143, 137)      # 左眼中心
EYE_R = QPointF(177, 137)      # 右眼中心
EYE_RADIUS = 11                # 眼白半径
PUPIL_RADIUS = 5               # 瞳孔半径
PUPIL_MAX_OFFSET = EYE_RADIUS - PUPIL_RADIUS - 1  # 瞳孔最大偏移

# 键盘（逻辑坐标，绘制时经透视投影到屏幕）
KEY_W = 24
KEY_H = 20
KEY_GAP = 3
KB_TOP = 288
KB_BASE_LOGICAL = QRectF(12, 282, WIDGET_W - 24, 92)  # 键盘底板（逻辑矩形）

# 透视投影参数：键盘向后倾斜朝向小人 —— 远端（靠近小人的顶部）更窄，
# 并向地平线收敛；近端（靠近用户的底部）保持原尺寸。
KB_ROW_TOP = KB_TOP + KEY_H / 2                              # 第一行逻辑中心 y
KB_ROW_BOT = KB_TOP + 3 * (KEY_H + KEY_GAP) + KEY_H / 2      # 最后一行逻辑中心 y
KB_TOP_SCALE = 0.72   # 远端水平缩放
KB_TOP_DEPTH = 0.72   # 远端纵向缩放（向地平线收敛）
KB_VANISH_Y = 250.0   # 地平线 y：键盘远端向此收敛

# ---- 颜色 ----
SKIN = QColor("#FFD7B0")
SKIN_DARK = QColor("#E8B98C")
HAIR = QColor("#3E2A18")
SHIRT = QColor("#5B9BD5")
SHIRT_DARK = QColor("#3E7BB8")
KB_PANEL = QColor("#2E2E31")
KEY_DEFAULT = QColor("#EFEFEF")
KEY_PRESSED = QColor("#FFD24D")
KEY_TEXT = QColor("#333333")
OUTLINE = QColor("#2B2B2B")
WHITE = QColor("#FFFFFF")


# ---- 帧率无关的缓动工具 ----
def _approach(cur: float, target: float, k: float, dt: float) -> float:
    """以速率 k(/秒) 指数逼近 target。"""
    return target + (cur - target) * math.exp(-k * dt)


def _approach_point(cur: QPointF, target: QPointF, k: float, dt: float) -> QPointF:
    return QPointF(
        _approach(cur.x(), target.x(), k, dt),
        _approach(cur.y(), target.y(), k, dt),
    )


def _build_layout() -> dict[str, tuple[float, float, float, float]]:
    """构建键位布局：返回 键名 -> (中心x, 中心y, 宽, 高)。"""
    layout: dict[str, tuple[float, float, float, float]] = {}
    rows = ["qwertyuiop", "asdfghjkl", "zxcvbnm"]
    for r, row in enumerate(rows):
        n = len(row)
        row_w = n * KEY_W + (n - 1) * KEY_GAP
        start_x = (WIDGET_W - row_w) / 2
        cy = KB_TOP + r * (KEY_H + KEY_GAP) + KEY_H / 2
        for i, ch in enumerate(row):
            cx = start_x + i * (KEY_W + KEY_GAP) + KEY_W / 2
            layout[ch] = (cx, cy, KEY_W, KEY_H)
    # 底行：退格 / 空格 / 回车
    by = KB_TOP + 3 * (KEY_H + KEY_GAP) + KEY_H / 2
    layout["backspace"] = (WIDGET_W / 2 - 92, by, 46, KEY_H)
    layout["space"] = (WIDGET_W / 2, by, 104, KEY_H)
    layout["enter"] = (WIDGET_W / 2 + 92, by, 46, KEY_H)
    return layout


# 键位上显示的短标签
_KEY_LABELS = {
    "backspace": "⌫",
    "space": "space",
    "enter": "⏎",
}

# 键帽配色分类（参考 KuroCat：base 奶油白 / mod 暖灰 / accent 橙点缀）
_KEY_ACCENT = {
    "space": "accent",       # 空格键用橙色点缀
    "backspace": "mod",      # 修饰键用暖灰
    "enter": "mod",
}


def _key_accent(name: str) -> str:
    return _KEY_ACCENT.get(name, "base")


def _keycap_colors(accent: str, pressed: bool) -> dict[str, QColor]:
    """返回键帽各部位颜色：顶面顶/底、侧壁、文字。"""
    if accent == "accent":
        top_top, top_bot, wall, text = "#ffb24d", "#f59b2e", "#b86f15", "#ffffff"
    elif accent == "mod":
        top_top, top_bot, wall, text = "#f3f1e9", "#e6e4db", "#bcb9ab", "#2b2d34"
    else:  # base
        top_top, top_bot, wall, text = "#fffdf6", "#f9f8f3", "#cdcabb", "#2b2d34"
    if pressed:
        # 按下时整体压暗，模拟键帽下沉后受光减少
        return {
            "top_top": QColor(top_top).darker(118),
            "top_bot": QColor(top_bot).darker(118),
            "wall": QColor(wall).darker(125),
            "text": QColor(text).darker(125),
        }
    return {
        "top_top": QColor(top_top),
        "top_bot": QColor(top_bot),
        "wall": QColor(wall),
        "text": QColor(text),
    }


class CharacterWidget(QWidget):
    """绘制小人 + 键盘，并维护动画状态。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.layout: dict[str, tuple[float, float, float, float]] = _build_layout()
        self.setFixedSize(WIDGET_W, WIDGET_H)
        self.setAutoFillBackground(False)

        # ---- 动画状态 ----
        self.t = 0.0
        self.breathe_phase = 0.0          # 呼吸相位
        self.next_blink = random.uniform(2.0, 4.0)  # 距下次眨眼秒数
        self.blink_amount = 0.0           # 0=睁眼 1=闭眼
        self.blink_closing = False

        self.pupil_target = QPointF(0.0, 0.0)   # 瞳孔目标偏移
        self.pupil_current = QPointF(0.0, 0.0)  # 瞳孔当前偏移（平滑跟随）

        self.pressed_key: str | None = None
        self.press_target = 0.0            # 按压目标 0/1
        self.press_amount = 0.0            # 当前按压深度 0~1

        self.startle_amount = 0.0          # 点击反应强度 0~1，衰减

        self.hand_l = self._key_center("f")
        self.hand_r = self._key_center("j")

    # ---- 对外接口（由 hook 信号驱动）----
    def press_key(self, name: str) -> None:
        if name not in self.layout:
            return
        self.pressed_key = name
        self.press_target = 1.0

    def release_key(self, name: str) -> None:
        if name == self.pressed_key:
            self.press_target = 0.0

    def set_mouse_pos(self, gx: int, gy: int) -> None:
        """根据全局光标坐标设置瞳孔目标偏移（只取方向）。"""
        eye_global = self.mapToGlobal(QPoint(int(HEAD_X), int(HEAD_Y)))
        dx = gx - eye_global.x()
        dy = gy - eye_global.y()
        length = math.hypot(dx, dy)
        if length < 1.0:
            self.pupil_target = QPointF(0.0, 0.0)
        else:
            self.pupil_target = QPointF(
                dx / length * PUPIL_MAX_OFFSET,
                dy / length * PUPIL_MAX_OFFSET,
            )

    def startle(self) -> None:
        self.startle_amount = 1.0

    # ---- 状态推进（每帧调用）----
    def tick(self, dt_ms: int) -> None:
        dt = max(0.0001, dt_ms / 1000.0)
        self.t += dt
        self.breathe_phase += dt * 1.5

        self._update_blink(dt)

        # 瞳孔平滑跟随
        self.pupil_current = _approach_point(self.pupil_current, self.pupil_target, 14.0, dt)

        # 按压深度
        self.press_amount = _approach(self.press_amount, self.press_target, 22.0, dt)
        if self.press_target == 0.0 and self.press_amount < 0.01:
            self.pressed_key = None
            self.press_amount = 0.0

        # 点击反应衰减
        self.startle_amount = _approach(self.startle_amount, 0.0, 5.0, dt)

        # 手部位置插值（一律使用翻转后的屏幕坐标，与键盘绘制对齐）
        # 键盘 180° 翻转后 f/j 的屏幕左右位置会互换，按 x 排序保证左肩的
        # 手始终在屏幕左侧、右肩的手始终在右侧，避免两臂交叉
        f_pt = self._key_center("f")
        j_pt = self._key_center("j")
        if f_pt.x() <= j_pt.x():
            rest_l, rest_r = f_pt, j_pt
        else:
            rest_l, rest_r = j_pt, f_pt
        if self.pressed_key and self.pressed_key in self.layout:
            target = self._key_center(self.pressed_key)
            target = QPointF(target.x(), target.y() + self.press_amount * 5)
            if target.x() < WIDGET_W / 2:
                t_l, t_r = target, rest_r
            else:
                t_l, t_r = rest_l, target
        else:
            t_l, t_r = rest_l, rest_r
        self.hand_l = _approach_point(self.hand_l, t_l, 20.0, dt)
        self.hand_r = _approach_point(self.hand_r, t_r, 20.0, dt)

        # 请求重绘：状态变更后必须显式触发 paintEvent，否则画面停在初始帧
        self.update()

    def _update_blink(self, dt: float) -> None:
        self.next_blink -= dt
        if self.blink_closing:
            self.blink_amount = _approach(self.blink_amount, 1.0, 12.0, dt)
            if self.blink_amount > 0.98:
                self.blink_closing = False
        elif self.blink_amount > 0.001:
            self.blink_amount = _approach(self.blink_amount, 0.0, 12.0, dt)
        else:
            self.blink_amount = 0.0
            if self.next_blink <= 0:
                self.blink_closing = True
                self.next_blink = random.uniform(2.5, 5.5)

    def _kb_project(self, cx: float, cy: float, kw: float, kh: float
                    ) -> tuple[float, float, float, float]:
        """把逻辑键盘坐标透视投影到屏幕坐标。

        远端（靠近小人的顶部）更窄、并向地平线收敛；近端（靠近用户的底部）
        保持原尺寸。返回 (屏幕中心x, 屏幕中心y, 屏幕宽, 屏幕高)。
        """
        span = KB_ROW_BOT - KB_ROW_TOP
        t = (cy - KB_ROW_TOP) / span if span else 0.0
        scale = KB_TOP_SCALE + (1.0 - KB_TOP_SCALE) * t
        depth = KB_TOP_DEPTH + (1.0 - KB_TOP_DEPTH) * t
        sx = WIDGET_W / 2 + (cx - WIDGET_W / 2) * scale
        sy = KB_VANISH_Y + (cy - KB_VANISH_Y) * depth
        return sx, sy, kw * scale, kh * depth

    def _kb_center(self) -> tuple[float, float]:
        """键盘底板中心的屏幕坐标，用作 180° 反转的旋转中心。"""
        cx = WIDGET_W / 2
        cy = (KB_BASE_LOGICAL.top() + KB_BASE_LOGICAL.bottom()) / 2
        sx, sy, _, _ = self._kb_project(cx, cy, 0.0, 0.0)
        return sx, sy

    def _key_center(self, name: str) -> QPointF:
        info = self.layout.get(name)
        if not info:
            sx, sy, _, _ = self._kb_project(WIDGET_W / 2, 320.0, 0.0, 0.0)
        else:
            cx, cy, _, _ = info
            sx, sy, _, _ = self._kb_project(cx, cy, 0.0, 0.0)
        # 整个键盘 180° 反转（关于键盘中心）：键面朝向小人，用户看到的字母
        # 上下颠倒 + 左右镜像，手部落点同步反转
        kcx, kcy = self._kb_center()
        return QPointF(2.0 * kcx - sx, 2.0 * kcy - sy)

    # ---- 绘制 ----
    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        # 呼吸位移 + 点击惊跳（只作用于小人，不作用于键盘）
        breathe = math.sin(self.breathe_phase) * 2.0
        jump = -self.startle_amount * 8.0

        # 分层绘制：身体在键盘后面（下半身被键盘自然遮挡），手在键盘前面
        # （搭在键上），避免身体挡住键盘。呼吸位移只作用于小人，键盘不动。
        p.save()
        p.translate(0.0, breathe + jump)
        self._draw_body(p)
        p.restore()

        self._draw_keyboard(p)

        p.save()
        p.translate(0.0, breathe + jump)
        self._draw_arms(p)
        p.restore()

    # ---- 键盘 ----
    def _kb_trapezoid(self, rect: QRectF) -> QPolygonF:
        """把逻辑矩形投影成屏幕上的梯形（上窄下宽）。"""
        tl = self._kb_project(rect.left(), rect.top(), 0.0, 0.0)
        tr = self._kb_project(rect.right(), rect.top(), 0.0, 0.0)
        br = self._kb_project(rect.right(), rect.bottom(), 0.0, 0.0)
        bl = self._kb_project(rect.left(), rect.bottom(), 0.0, 0.0)
        return QPolygonF([QPointF(tl[0], tl[1]), QPointF(tr[0], tr[1]),
                          QPointF(br[0], br[1]), QPointF(bl[0], bl[1])])

    def _draw_keyboard(self, p: QPainter) -> None:
        # 梯形底板保持原透视方向（远端窄、近端宽），不参与反转，
        # 这样键盘在空间里的放置姿态不变。
        p.setPen(Qt.PenStyle.NoPen)
        # 深色外框（投影边）
        p.setBrush(QColor("#18191d"))
        p.drawPolygon(self._kb_trapezoid(KB_BASE_LOGICAL))
        # 内层面板：顶暗底亮的渐变，营造桌面反光与内凹感
        panel = self._kb_trapezoid(KB_BASE_LOGICAL.adjusted(2, 2, -2, -2))
        br = panel.boundingRect()
        pg = QLinearGradient(0, br.top(), 0, br.bottom())
        pg.setColorAt(0.0, QColor("#34353b"))
        pg.setColorAt(1.0, QColor("#24252a"))
        p.setBrush(pg)
        p.drawPolygon(panel)
        # 面板顶沿高光线
        p.setPen(QPen(QColor(255, 255, 255, 28), 1.0))
        p.drawLine(QPointF(br.left() + 6, br.top() + 1.5),
                   QPointF(br.right() - 6, br.top() + 1.5))
        p.setPen(Qt.PenStyle.NoPen)

        kcx, kcy = self._kb_center()
        label_font = QFont()
        label_font.setPointSize(7)
        p.setFont(label_font)

        # 键位在屏幕空间绘制（几何不参与整体翻转，保证 3D 渐变方向正确），
        # 位置通过关于键盘中心 180° 翻转得到；仅字母标签单独翻转，
        # 呈现“隔着桌子看对面键盘”的背面视角。
        for name, (cx, cy, kw, kh) in self.layout.items():
            pressed = name == self.pressed_key and self.press_amount > 0.25
            sx, sy, sw, sh = self._kb_project(cx, cy, kw, kh)
            rect = QRectF(2 * kcx - sx - sw / 2, 2 * kcy - sy - sh / 2, sw, sh)
            if pressed:
                rect.translate(0, self.press_amount * 3)  # 屏幕向下沉
            self._draw_keycap(p, rect, _key_accent(name), pressed)

            label = _KEY_LABELS.get(name, name.upper() if len(name) == 1 else "")
            if label:
                colors = _keycap_colors(_key_accent(name), pressed)
                p.setPen(colors["text"])
                c = rect.center()
                p.save()
                p.translate(c.x(), c.y())
                p.scale(-1.0, -1.0)
                p.translate(-c.x(), -c.y())
                p.drawText(rect, Qt.AlignmentFlag.AlignCenter, label)
                p.restore()

    def _draw_keycap(self, p: QPainter, rect: QRectF, accent: str,
                     pressed: bool) -> None:
        """绘制立体键帽：深色侧壁（前唇）+ 顶亮底暗渐变顶面 + 边缘明暗线。"""
        colors = _keycap_colors(accent, pressed)
        radius = 3.0
        lift = 0.0 if pressed else 2.0  # 未按下时顶面抬高，露出前壁

        p.setPen(Qt.PenStyle.NoPen)
        # 1) 侧壁 / 前唇：顶面下方露出的深色带，营造凸起
        p.setBrush(colors["wall"])
        p.drawRoundedRect(rect.translated(0, 2.0), radius, radius)

        # 2) 顶面渐变（上亮下暗，模拟 PBT 键帽的雕刻凹面光泽）
        top = rect.translated(0, -lift)
        grad = QLinearGradient(top.topLeft(), top.bottomLeft())
        grad.setColorAt(0.0, colors["top_top"])
        grad.setColorAt(1.0, colors["top_bot"])
        p.setBrush(grad)
        p.drawRoundedRect(top, radius, radius)

        # 3) 顶部高光线 + 底部阴影线，增强立体感
        p.setPen(QPen(QColor(255, 255, 255, 90 if not pressed else 30), 1.0))
        p.drawLine(QPointF(top.left() + 2.5, top.top() + 1.5),
                   QPointF(top.right() - 2.5, top.top() + 1.5))
        p.setPen(QPen(QColor(0, 0, 0, 55 if not pressed else 90), 1.0))
        p.drawLine(QPointF(top.left() + 2.5, top.bottom() - 1.5),
                   QPointF(top.right() - 2.5, top.bottom() - 1.5))
        p.setPen(Qt.PenStyle.NoPen)

    # ---- 小人 ----
    def _draw_body(self, p: QPainter) -> None:
        outline = QPen(OUTLINE, 1.5)
        outline.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        outline.setCapStyle(Qt.PenCapStyle.RoundCap)

        # 躯干（T恤）
        torso = QPainterPath()
        torso.addRoundedRect(QRectF(95, 188, 130, 120), 28, 28)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(SHIRT)
        p.drawPath(torso)
        # 领口
        p.setBrush(SHIRT_DARK)
        collar = QPainterPath()
        collar.moveTo(140, 190)
        collar.quadTo(160, 208, 180, 190)
        collar.lineTo(172, 205)
        collar.quadTo(160, 214, 148, 205)
        collar.closeSubpath()
        p.drawPath(collar)

        # 脖子
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(SKIN_DARK)
        p.drawRoundedRect(QRectF(148, 172, 24, 24), 6, 6)

        # 头部
        p.setPen(outline)
        p.setBrush(SKIN)
        p.drawEllipse(QPointF(HEAD_X, HEAD_Y), HEAD_R, HEAD_R)

        # 头发（覆盖头顶的弧）
        hair = QPainterPath()
        hair.moveTo(HEAD_X - HEAD_R + 4, HEAD_Y - 6)
        hair.quadTo(HEAD_X - HEAD_R - 2, HEAD_Y - HEAD_R - 4, HEAD_X, HEAD_Y - HEAD_R - 2)
        hair.quadTo(HEAD_X + HEAD_R + 2, HEAD_Y - HEAD_R - 4, HEAD_X + HEAD_R - 4, HEAD_Y - 6)
        hair.quadTo(HEAD_X + HEAD_R - 14, HEAD_Y - HEAD_R + 8, HEAD_X, HEAD_Y - HEAD_R + 10)
        hair.quadTo(HEAD_X - HEAD_R + 14, HEAD_Y - HEAD_R + 8, HEAD_X - HEAD_R + 4, HEAD_Y - 6)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(HAIR)
        p.drawPath(hair)

        # 眼睛
        eye_open = 1.0 - self.blink_amount
        startle_dilate = 1.0 + self.startle_amount * 0.4
        for eye in (EYE_L, EYE_R):
            if eye_open > 0.05:
                ry = EYE_RADIUS * eye_open
                p.setPen(outline)
                p.setBrush(WHITE)
                p.drawEllipse(eye, EYE_RADIUS, ry)
                # 瞳孔
                pup = eye + self.pupil_current
                pr = PUPIL_RADIUS * startle_dilate
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor("#222222"))
                p.drawEllipse(pup, pr, pr)
                # 高光
                p.setBrush(WHITE)
                p.drawEllipse(QPointF(pup.x() - pr * 0.35, pup.y() - pr * 0.35), pr * 0.35, pr * 0.35)
            else:
                # 闭眼：画一条弯线
                p.setPen(QPen(OUTLINE, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.setBrush(Qt.BrushStyle.NoBrush)
                path = QPainterPath()
                path.moveTo(eye.x() - EYE_RADIUS, eye.y())
                path.quadTo(eye.x(), eye.y() + 4, eye.x() + EYE_RADIUS, eye.y())
                p.drawPath(path)

        # 嘴巴（微笑）
        p.setPen(QPen(QColor("#B56B4A"), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.setBrush(Qt.BrushStyle.NoBrush)
        mouth = QPainterPath()
        mouth.moveTo(HEAD_X - 12, HEAD_Y + 18)
        mouth.quadTo(HEAD_X, HEAD_Y + 30, HEAD_X + 12, HEAD_Y + 18)
        p.drawPath(mouth)

        # 脸颊腮红
        p.setPen(Qt.PenStyle.NoPen)
        blush = QColor("#FF9AA2")
        for cx in (HEAD_X - 26, HEAD_X + 26):
            c = QColor(blush)
            c.setAlpha(120)
            p.setBrush(c)
            p.drawEllipse(QPointF(cx, HEAD_Y + 12), 7, 5)

        # 点击反应：头顶感叹号
        if self.startle_amount > 0.25:
            alpha = int(min(255, self.startle_amount * 255))
            p.setPen(QPen(QColor(220, 60, 60, alpha), 4))
            p.setFont(QFont("Arial", 20, QFont.Weight.Bold))
            p.drawText(QRectF(HEAD_X + 30, HEAD_Y - 70, 30, 30),
                       Qt.AlignmentFlag.AlignCenter, "!")

    def _draw_arms(self, p: QPainter) -> None:
        """手臂 + 手：画在键盘之上，呈现手搭在键上的效果。"""
        outline = QPen(OUTLINE, 1.5)
        outline.setCapStyle(Qt.PenCapStyle.RoundCap)
        shoulder_l = QPointF(108, 214)
        shoulder_r = QPointF(212, 214)
        arm_pen = QPen(SKIN, 13)
        arm_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(arm_pen)
        p.drawLine(shoulder_l, self.hand_l)
        p.drawLine(shoulder_r, self.hand_r)
        # 手
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(SKIN)
        p.drawEllipse(self.hand_l, 10, 10)
        p.drawEllipse(self.hand_r, 10, 10)
        p.setPen(outline)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(self.hand_l, 10, 10)
        p.drawEllipse(self.hand_r, 10, 10)
