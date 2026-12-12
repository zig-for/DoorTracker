"""Qt view of the overworld's map: the picture of both worlds, fitted to the tab, with a marker on each entrance."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import QWidget

from gui.Doors import overworld
from gui.Doors.style import BACKGROUND
from gui.qt.graph_page import draw_dot, draw_player

if TYPE_CHECKING:
    from DoorsTracker import MainWindow
    from gui.Doors.tracker import OverworldMap


class OverworldPage(QWidget):
    """The overworld's tab. Draws an OverworldMap and passes the clicks on it to that map."""

    def __init__(self, top: MainWindow, overworld_map: OverworldMap):
        super().__init__()
        self.top = top
        self.overworld_map = overworld_map
        self._picture = QPixmap(str(overworld.PICTURE_FILE))
        self._entrance_under_mouse: str | None = None
        self.setMouseTracking(True)  # mouse moves are reported with no button down, for the status line
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)  # key presses are reported once the page has been clicked

    def map_changed(self) -> None:
        """Anything on the OverworldMap may have changed."""
        self.update()
        # The status line is shared with the other tabs
        if self.isVisible():
            self._show_status()

    def _show_status(self) -> None:
        self.top.status.setText(overworld.status_text(self.overworld_map.model, self._entrance_under_mouse))

    def _entrance_at(self, position: QPointF) -> str | None:
        return overworld.entrance_at(position.x(), position.y(), self.width(), self.height())

    def _set_entrance_under_mouse(self, entrance: str | None) -> None:
        if entrance != self._entrance_under_mouse:
            self._entrance_under_mouse = entrance
            self.update()
        self._show_status()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(BACKGROUND))
        fitted = overworld.fit(self.width(), self.height())
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        drawn_in = QRectF(fitted.left, fitted.top, overworld.PICTURE_WIDTH * fitted.scale, overworld.PICTURE_HEIGHT * fitted.scale)
        painter.drawPixmap(drawn_in, self._picture, QRectF(self._picture.rect()))
        for marker in overworld.markers(self.overworld_map.model, self._entrance_under_mouse):
            draw_dot(painter, *fitted.view_point(marker.x, marker.y), marker.look)
        player = overworld.player_on_picture(self.overworld_map.model)
        if player is not None:
            draw_player(painter, *fitted.view_point(*player), self.top.player_head())

    def showEvent(self, event):
        super().showEvent(event)
        self.overworld_map.tracker.show(overworld.TAB)

    def mousePressEvent(self, event):
        entrance = self._entrance_at(event.position())
        if event.button() == Qt.MouseButton.LeftButton:
            self.overworld_map.click(entrance)
        elif event.button() == Qt.MouseButton.RightButton:
            self.top.run(self.overworld_map.right_click(entrance))

    def mouseMoveEvent(self, event):
        self._set_entrance_under_mouse(self._entrance_at(event.position()))

    def leaveEvent(self, event):
        self._set_entrance_under_mouse(None)
        super().leaveEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.overworld_map.cancel_selection()
        else:
            super().keyPressEvent(event)
