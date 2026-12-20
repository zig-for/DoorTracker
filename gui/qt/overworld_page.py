"""Qt view of the overworld's map: the picture of both worlds, fitted to the tab, with a marker on each entrance and a
square on each check."""

from __future__ import annotations

from functools import cache
from typing import TYPE_CHECKING

from PySide6.QtCore import QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QFontDatabase, QPainter, QPainterPath, QPen, QTransform
from PySide6.QtWidgets import QWidget

from gui.Doors import overworld
from gui.Doors.choices import INTERIOR_PICTURE_SIDE
from gui.Doors.style import BACKGROUND
from gui.qt.graph_page import dot_outline, draw_dot, draw_player, draw_square

if TYPE_CHECKING:
    from DoorsTracker import MainWindow
    from gui.Doors.tracker import OverworldMap


# The side of the square that the picture of an interior's room is made to fit in, for the preview of what an entrance
# leads to. It is drawn scaled to the preview's size on the map
INTERIOR_PREVIEW_PIXMAP_SIDE = INTERIOR_PICTURE_SIDE * 2


@cache
def load_dungeon_count_font() -> None:
    """Make the font of the map's text known to Qt by its name. Done once."""
    QFontDatabase.addApplicationFont(str(overworld.DUNGEON_COUNT_FONT_FILE))


def draw_map_text(painter: QPainter, text: overworld.MapText) -> None:
    """Draw a line of text with an outline, centred on its x with its baseline on its y."""
    load_dungeon_count_font()
    font = QFont(text.font)
    font.setBold(True)
    font.setPixelSize(round(text.height))
    # The text as a shape, so that it can be outlined
    shape = QPainterPath()
    shape.addText(0, 0, font, text.text)
    shape.translate(text.x - shape.boundingRect().center().x(), text.y)
    painter.setPen(QPen(QColor(text.edge), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(shape)
    painter.fillPath(shape, QColor(text.colour))


class OverworldPage(QWidget):
    """The overworld's tab. Draws an OverworldMap and passes the clicks on it to that map."""

    def __init__(self, top: MainWindow, overworld_map: OverworldMap):
        super().__init__()
        self.top = top
        self.overworld_map = overworld_map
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
        world_picture = self.top.assets.overworld(model.is_inverted)
        picture_left, picture_top, picture_width, _picture_height = overworld.PICTURE_WITH_BORDER
        pixmap_pixels_per_picture_pixel = world_picture.width() / picture_width
        # The picture repeated where the page shows more than the picture. Before the picture, as each fill goes a
        # little under it
        for fill in overworld.fills_past_picture(self.view()):
            tile_left, tile_top, tile_width, tile_height = fill.tile
            in_picture = (tile_left - picture_left, tile_top - picture_top, tile_width, tile_height)
            in_pixmap = QRect(*(round(length * pixmap_pixels_per_picture_pixel) for length in in_picture))
            brush = QBrush(self.top.assets.overworld_tile(model.is_inverted, in_pixmap))
            brush.setTransform(QTransform.fromTranslate(tile_left, tile_top).scale(1 / pixmap_pixels_per_picture_pixel, 1 / pixmap_pixels_per_picture_pixel))
            painter.fillRect(QRectF(*fill.filled), brush)
        painter.drawPixmap(QRectF(*overworld.PICTURE_WITH_BORDER), world_picture, QRectF(world_picture.rect()))
        line_groups = overworld.cave_line_groups(overworld.cave_lines(model, self._spot_under_mouse))

        def draw_line_group(group: list[overworld.CaveLine]) -> None:
            # The group's lines in the colour of their edge, wider, and then all of them in their own colour on top:
            # lines that meet have no edge between them. Their chevrons are drawn over them
            painter.setBrush(Qt.BrushStyle.NoBrush)
            for is_edge in (True, False):
                for line in group:
                    colour, width = (line.edge, line.edge_width) if is_edge else (line.colour, line.width)
                    painter.setPen(QPen(QColor(colour), width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
                    path = QPainterPath(QPointF(line.x, line.y))
                    path.cubicTo(line.control_x, line.control_y, line.other_control_x, line.other_control_y, line.other_x, line.other_y)
                    painter.drawPath(path)
            for line in group:
                painter.setPen(QPen(QColor(line.chevron_colour), line.chevron_width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
                chevrons = QPainterPath()
                for back_corner, point, other_back_corner in line.chevrons:
                    chevrons.moveTo(*back_corner)
                    chevrons.lineTo(*point)
                    chevrons.lineTo(*other_back_corner)
                painter.drawPath(chevrons)
        squares = overworld.check_squares(model, self._spot_under_mouse)
        markers = overworld.markers(model, self._spot_under_mouse)
        icons = overworld.map_icons(model, self._spot_under_mouse) + overworld.dungeon_count_pictures(model)

        def draw_icon(icon: overworld.MapIcon) -> None:
            if icon.disc is not None:
                draw_dot(painter, icon.x, icon.y, icon.disc)
            item = self.top.assets.pixmap_of(icon.picture)
            assert item is not None
            # As large as fits in the square with the picture's own proportions
            scale = icon.side / max(item.width(), item.height())
            width, height = item.width() * scale, item.height() * scale
            painter.drawPixmap(QRectF(icon.x - width / 2, icon.y - height / 2, width, height), item, QRectF(item.rect()))

        # What the mouse is over is drawn after all the others, on top of them: the lines of the cave or dungeon that
        # the entrance under the mouse leads into, and then that entrance's marker
        for is_under_mouse in (False, True):
            for group in line_groups:
                if group[0].is_under_mouse == is_under_mouse:
                    draw_line_group(group)
            for square in squares:
                if square.is_under_mouse == is_under_mouse:
                    draw_square(painter, square.x, square.y, square.side, square.colours.fill, square.colours.outline, square.outline)
            for marker in markers:
                if marker.is_under_mouse != is_under_mouse:
                    continue
                # What a marker holds is drawn with it, so that a marker over it covers both
                draw_dot(painter, marker.x, marker.y, marker.look)
                for text in marker.texts:
                    draw_map_text(painter, text)
                if marker.icon is not None:
                    # The icon is cut to the dot's shape, and the dot's outline is drawn again over it
                    painter.save()
                    painter.setClipPath(dot_outline(marker.x, marker.y, marker.look), Qt.ClipOperation.IntersectClip)
                    draw_icon(marker.icon)
                    painter.restore()
                    draw_dot(painter, marker.x, marker.y, marker.look, filled=False)
            for icon in icons:
                if icon.is_under_mouse == is_under_mouse:
                    draw_icon(icon)
        for outline in overworld.start_houses(model):
            painter.setBrush(Qt.BrushStyle.NoBrush)
            for colour, width in ((outline.edge, outline.edge_width), (outline.colour, outline.width)):
                painter.setPen(QPen(QColor(colour), width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
                for line in outline.lines:
                    painter.drawPolyline([QPointF(x, y) for x, y in line])
        for text in overworld.dungeon_counts(model):
            draw_map_text(painter, text)
        player = overworld.player_on_picture(model)
        if player is not None:
            draw_player(painter, *player, self.top.player_head())
        # What the entrance under the mouse leads to, on top of everything else
        preview = overworld.interior_preview(model, self._spot_under_mouse)
        if preview is not None:
            painter.setPen(QPen(QColor(preview.edge), preview.outline))
            painter.setBrush(QColor(preview.fill))
            painter.drawRect(QRectF(preview.left, preview.top, preview.width, preview.height))
            room = None
            if preview.pictured_interior is not None:
                room = self.top.assets.interior(preview.pictured_interior, INTERIOR_PREVIEW_PIXMAP_SIDE)
            elif preview.pictured_tile is not None:
                room = self.top.assets.tile(preview.pictured_tile, INTERIOR_PREVIEW_PIXMAP_SIDE)
            if room is not None:
                in_box = QRectF(preview.picture_left, preview.picture_top, preview.picture_width, preview.picture_height)
                painter.drawPixmap(in_box, room, QRectF(room.rect()))
            for line in preview.name_lines:
                draw_map_text(painter, line)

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
