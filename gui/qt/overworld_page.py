"""Qt view of the overworld's map: the picture of both worlds, fitted to the tab, with a marker on each entrance and a
square on each check."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QLineF, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from gui.Doors import overworld, pictures
from gui.Doors.style import BACKGROUND
from gui.qt.graph_page import draw_dot, draw_player, draw_square, pixmap
from gui.qt.items_panel import picture

if TYPE_CHECKING:
    from DoorsTracker import MainWindow
    from gui.Doors.tracker import OverworldMap


class OverworldPage(QWidget):
    """The overworld's tab. Draws an OverworldMap and passes the clicks on it to that map."""

    def __init__(self, top: MainWindow, overworld_map: OverworldMap):
        super().__init__()
        self.top = top
        self.overworld_map = overworld_map
        self._picture = pixmap(pictures.overworld())
        self._spot_under_mouse: overworld.Spot | None = None
        self.setMouseTracking(True)  # mouse moves are reported with no button down, for the status line

    def map_changed(self) -> None:
        """Anything on the OverworldMap may have changed."""
        self.update()
        # The status line is shared with the other tabs
        if self.isVisible():
            self._show_status()

    def _show_status(self) -> None:
        self.top.status.setText(overworld.status_text(self.overworld_map.model, self._spot_under_mouse))

    def view(self) -> overworld.View:
        """The page's area. The window draws the settings panels' tabs over its top right corner. This page has no
        items panel."""
        return overworld.View(self.width(), self.height(), *self.top.panels.tabs_size())

    def _spot_at(self, position: QPointF) -> overworld.Spot | None:
        return overworld.spot_at(self.overworld_map.model, position.x(), position.y(), self.view())

    def _set_spot_under_mouse(self, spot: overworld.Spot | None) -> None:
        if spot != self._spot_under_mouse:
            self._spot_under_mouse = spot
            self.update()
        self._show_status()

    def paintEvent(self, event):
        model = self.overworld_map.model
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(BACKGROUND))
        fitted = overworld.fit(self.view())
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        # Everything is drawn in picture pixels, scaled to the fit
        painter.translate(fitted.left, fitted.top)
        painter.scale(fitted.scale, fitted.scale)
        painter.drawPixmap(QRectF(0, 0, overworld.PICTURE_WIDTH, overworld.PICTURE_HEIGHT), self._picture, QRectF(self._picture.rect()))
        for line in overworld.cave_lines(model, self._spot_under_mouse):
            ends = QLineF(line.x, line.y, line.other_x, line.other_y)
            arrowhead = QPolygonF([QPointF(*corner) for corner in line.arrowhead])
            # The line and its arrowhead in the colour of their edge, wider, and then in their own colour on top
            for colour, width, arrowhead_outline in ((line.edge, line.edge_width, line.edge_width - line.width), (line.colour, line.width, 0)):
                painter.setPen(QPen(QColor(colour), width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.drawLine(ends)
                # A pen of width 0 would still draw a line one pixel wide
                painter.setPen(QPen(QColor(colour), arrowhead_outline) if arrowhead_outline else Qt.PenStyle.NoPen)
                painter.setBrush(QColor(colour))
                painter.drawPolygon(arrowhead)
        for square in overworld.check_squares(model, self._spot_under_mouse):
            draw_square(painter, square.x, square.y, square.side, square.colours.fill, square.colours.outline, square.outline)
        for marker in overworld.markers(model, self._spot_under_mouse):
            draw_dot(painter, marker.x, marker.y, marker.look)
        for square in overworld.medallion_squares(model, self._spot_under_mouse):
            draw_square(painter, square.x, square.y, square.side, square.fill, square.edge, square.outline)
            inside = QRectF(square.x - square.side / 2, square.y - square.side / 2, square.side, square.side)
            if square.picture is None:
                font = painter.font()
                font.setPixelSize(round(square.side * 0.8))
                font.setBold(True)
                painter.setFont(font)
                painter.drawText(inside, Qt.AlignmentFlag.AlignCenter, "?")
            else:
                medallion = picture(square.picture)
                painter.drawPixmap(inside, medallion, QRectF(medallion.rect()))
        player = overworld.player_on_picture(model)
        if player is not None:
            draw_player(painter, *player, self.top.player_head())

    def showEvent(self, event):
        super().showEvent(event)
        self.overworld_map.tracker.show(overworld.TAB)

    def mousePressEvent(self, event):
        spot = self._spot_at(event.position())
        if event.button() == Qt.MouseButton.LeftButton:
            self.top.run(self.overworld_map.click(spot))
        elif event.button() == Qt.MouseButton.RightButton:
            self.top.run(self.overworld_map.right_click(spot))

    def mouseMoveEvent(self, event):
        self._set_spot_under_mouse(self._spot_at(event.position()))

    def leaveEvent(self, event):
        self._set_spot_under_mouse(None)
        super().leaveEvent(event)
