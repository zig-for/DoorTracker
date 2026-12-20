"""Qt view of the Caves tab: the rooms of the caves and houses, with their pots and enemies that are checks."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QWidget

from gui.Doors import caves, overworld
from gui.Doors.checks import Drop
from gui.Doors.rooms import SUPERTILE
from gui.qt.graph_page import draw_pixel_art, draw_square
from gui.qt.overworld_page import draw_map_text

if TYPE_CHECKING:
    from DoorsTracker import MainWindow
    from gui.Doors.tracker import Tracker


class CavesPage(QWidget):
    """The Caves tab. Draws caves.scene, and marks the pot or enemy clicked as collected."""

    def __init__(self, top: MainWindow, tracker: Tracker):
        super().__init__()
        self.top = top
        self.tracker = tracker
        self._drop_under_mouse: Drop | None = None
        self.setMouseTracking(True)  # mouse moves are reported with no button down, for the status line

    def map_changed(self) -> None:
        """Anything drawn may have changed."""
        self.update()
        # The status line is shared with the other tabs
        if self.isVisible():
            self._show_status()

    def _show_status(self) -> None:
        self.top.status.setText(caves.status_text(self.tracker.overworld.model, self._drop_under_mouse))

    def view(self) -> overworld.View:
        """The page's area. The window draws the settings panels' tabs over its top right corner. This page has no
        items panel."""
        return overworld.View(self.width(), self.height(), *self.top.panels.tabs_size())

    def _drop_at(self, position: QPointF) -> Drop | None:
        return caves.drop_at(self.tracker.overworld.model, position.x(), position.y(), self.view())

    def _set_drop_under_mouse(self, drop: Drop | None) -> None:
        if drop != self._drop_under_mouse:
            self._drop_under_mouse = drop
            self.update()
        self._show_status()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(caves.BACKGROUND))
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        scene = caves.scene(self.tracker.overworld.model, self.view(), self._drop_under_mouse)
        for room in scene.rooms:
            # The supertile's pixmap is of the size that suits the size drawn, and the part is cut from it
            supertile = self.top.assets.tile(room.tile, room.width * SUPERTILE / room.part[2])
            pixmap_pixels_per_pixel = supertile.width() / SUPERTILE
            part = QRectF(*(length * pixmap_pixels_per_pixel for length in room.part))
            painter.drawPixmap(QRectF(room.x, room.y, room.width, room.height), supertile, part)
        for name in scene.names:
            draw_map_text(painter, name)
        for check in scene.checks:
            draw_square(painter, check.x, check.y, check.side, check.fill, check.edge, check.outline)
            pixmap = self.top.assets.pixmap_of(check.picture)
            assert pixmap is not None
            tall = check.picture_height
            wide = tall * pixmap.width() / pixmap.height()
            painter.setOpacity(check.picture_opacity)
            draw_pixel_art(painter, QRectF(check.x - wide / 2, check.y - tall / 2, wide, tall), pixmap)
            painter.setOpacity(1.0)

    def showEvent(self, event):
        super().showEvent(event)
        self.tracker.show(caves.TAB)

    def mousePressEvent(self, event):
        drop = self._drop_at(event.position())
        if drop is not None and event.button() in (Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton):
            # A click marks it collected, and a right click takes that back
            self.tracker.set_collected(drop.name, event.button() == Qt.MouseButton.LeftButton)

    def mouseMoveEvent(self, event):
        self._set_drop_under_mouse(self._drop_at(event.position()))

    def leaveEvent(self, event):
        self._set_drop_under_mouse(None)
        super().leaveEvent(event)
