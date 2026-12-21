"""The picker dialogs for icons, bosses, enemies, supertiles and what an overworld entrance leads to. After exec(),
choice holds what was picked."""

from collections.abc import Container, Mapping
from types import MappingProxyType

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtWidgets import QDialog, QGridLayout, QLabel, QTabWidget, QToolButton, QVBoxLayout, QWidget

from gui.Doors import overworld, rooms
from gui.Doors.bosses import BOSSES
from gui.Doors.choices import CLEAR, ENEMY_CHOICES, ICON_ROWS, INTERIOR_PICTURE_SIDE, WAY_IN_TEXTS, interior_choices, tile_pages
from gui.Doors.kill_rooms import PICKS, picker_picture


class Picker(QDialog):
    """A grid of buttons. Clicking one sets choice to the button's name and accepts the dialog."""

    def __init__(self, parent, title):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.choice = None
        self.grid = QGridLayout(self)
        self.grid.setSpacing(2)

    def _pick(self):
        self.choice = self.sender().objectName()
        self.accept()

    def _button(
        self, name: str, picture: QPixmap | None, side: int, taken: bool = False, text: str | None = None, faint: bool = False
    ) -> QToolButton:
        """A button for name. It shows picture scaled to side pixels without smoothing. If picture is None it shows
        text, or the name if no text is given. taken: the button is disabled and darkened. faint: the button is
        darkened like a disabled one, and can still be clicked."""
        button = QToolButton()
        if picture is None:
            button.setText(text or name)
            if text:
                button.setToolTip(name.replace("_", " "))
            if faint:
                # The colour is read from the dialog: the button has no parent yet, so its own palette is not the
                # one it will be drawn with
                palette = button.palette()
                palette.setColor(QPalette.ColorRole.ButtonText, self.palette().color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText))
                button.setPalette(palette)
        else:
            picture = picture.scaled(side, side, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.FastTransformation)
            darkened = QPixmap(picture)
            painter = QPainter(darkened)
            painter.fillRect(darkened.rect(), QColor(0, 0, 0, 190))
            painter.end()
            icon = QIcon(darkened if faint else picture)
            if taken:
                # Qt's default disabled icon is too pale, so use the darkened picture for the disabled state
                icon.addPixmap(darkened, QIcon.Mode.Disabled)
            button.setIcon(icon)
            button.setIconSize(QSize(side, side))
            button.setToolTip(name.replace("_", " "))
        button.setEnabled(not taken)
        # _pick reads the name from the clicked button's objectName. clicked is not connected to a lambda holding the
        # name, because a lambda that captures a widget keeps it alive after it closes
        button.setObjectName(name)
        button.clicked.connect(self._pick)
        return button


class IconPicker(Picker):
    """Picks an icon for a door of a dungeon's map, or for an entrance of the overworld's."""

    SIDE = 32

    def __init__(
        self,
        parent,
        assets,
        ways_in: Mapping[str, int] = MappingProxyType({}),
        taken: Container[str] = (),
        title: str = "Annotate door",
        has_clear_button: bool = False,
    ):
        """ways_in: the last row, as DungeonMap.ways_in gives it. An entrance of the overworld has none. taken:
        entrances already on the map. Their buttons are disabled. has_clear_button: a Clear button, which gives
        CLEAR, is at the right end of the last row of icons, which is not full."""
        super().__init__(parent, title)
        if has_clear_button:
            last_column = max(len(names) for names in ICON_ROWS) - 1
            self.grid.addWidget(self._button(CLEAR, None, 0), len(ICON_ROWS) - 1, last_column - 1, 1, 2, Qt.AlignmentFlag.AlignRight)
        picture_button_size = QSize()
        for row, names in enumerate(ICON_ROWS):
            for column, name in enumerate(names):
                picture_button = self._button(name, assets.icon(name), self.SIDE)
                picture_button_size = picture_button.sizeHint()
                self.grid.addWidget(picture_button, row, column)
        if ways_in:
            self.grid.setRowMinimumHeight(len(ICON_ROWS), 8)  # a gap above the ways_in row
        for name, column in ways_in.items():
            picture = None if name in WAY_IN_TEXTS else assets.icon(name)
            button = self._button(name, picture, self.SIDE, name in taken, WAY_IN_TEXTS.get(name))
            # A button with text is as big as one with a picture, so that the columns stay the same width
            button.setFixedSize(picture_button_size)
            self.grid.addWidget(button, len(ICON_ROWS) + 1, column)


class InteriorPicker(Picker):
    """Picks what an entrance of the overworld leads to."""

    DUNGEON_BUTTON_SIDE = 40
    GAP_BETWEEN_GRIDS = 8
    TEXT_ON_PICTURE_PIXELS = 9  # the height of the font of a picture's text

    def __init__(self, parent, assets, entrance: str, already_found: Container[str] = (), interiors: frozenset[str] = overworld.LEADS_TO_NAMES):
        """already_found: the interiors that an entrance has been found to lead to (Overworld.interiors_found). Their
        buttons are darkened like a disabled button, and can still be clicked. interiors: the only ones to offer
        (Overworld.interiors_offered)."""
        super().__init__(parent, f"{entrance} leads to")
        offered = interior_choices(overworld.ENTRANCES[entrance].is_hole, interiors)
        dungeons, kinds = QGridLayout(), QGridLayout()
        for choice in offered.dungeons:
            button = self._button(choice.leads_to, None, 0, text=choice.text, faint=choice.leads_to in already_found)
            button.setFixedSize(self.DUNGEON_BUTTON_SIDE, self.DUNGEON_BUTTON_SIDE)
            dungeons.addWidget(button, choice.row, choice.column)
        for choice in offered.kinds:
            kinds.addWidget(self._button(choice.leads_to, None, 0), choice.row, choice.column)
        # Each grid with the heading above it, or None for no heading
        grids: list[tuple[str | None, QGridLayout]] = [(None, dungeons), (None, kinds)]
        for pictured_grid in offered.pictured:
            grid = QGridLayout()
            for choice in pictured_grid.choices:
                picture = self._with_text(assets.interior(choice.leads_to, INTERIOR_PICTURE_SIDE), choice.text)
                button = self._button(choice.leads_to, picture, INTERIOR_PICTURE_SIDE, faint=choice.leads_to in already_found)
                grid.addWidget(button, choice.row, choice.column)
            grids.append((pictured_grid.heading, grid))
        next_row = 0
        for heading, grid in grids:
            if not grid.count():
                continue  # a grid with no buttons is left out
            if next_row:
                self.grid.setRowMinimumHeight(next_row, self.GAP_BETWEEN_GRIDS)
                next_row += 1
            if heading:
                self.grid.addWidget(QLabel(heading), next_row, 0)
                next_row += 1
            grid.setSpacing(2)
            self.grid.addLayout(grid, next_row, 0, Qt.AlignmentFlag.AlignLeft)
            next_row += 1
        # Below the grids, a button that gives CLEAR
        self.grid.addWidget(self._button(CLEAR, None, 0), next_row, 0, Qt.AlignmentFlag.AlignRight)

    def _with_text(self, picture: QPixmap, text: str) -> QPixmap:
        """A square of INTERIOR_PICTURE_SIDE with picture at the top of it, so that the text covers less of it, and
        text across the bottom, on a dark band."""
        square = QRect(0, 0, INTERIOR_PICTURE_SIDE, INTERIOR_PICTURE_SIDE)
        with_text = QPixmap(square.size())
        with_text.fill(Qt.GlobalColor.transparent)
        painter = QPainter(with_text)
        painter.drawPixmap((square.width() - picture.width()) // 2, 0, picture)
        font = painter.font()
        font.setPixelSize(self.TEXT_ON_PICTURE_PIXELS)
        painter.setFont(font)
        placing = Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom | Qt.TextFlag.TextWordWrap
        text_top = painter.boundingRect(square, placing, text).top()
        painter.fillRect(QRect(0, text_top, square.width(), square.height() - text_top), QColor(0, 0, 0, 170))
        painter.setPen(QColor("white"))
        painter.drawText(square, placing, text)
        painter.end()
        return with_text


class BossPicker(Picker):
    ACROSS = 5
    SIDE = 64

    def __init__(self, parent, assets):
        super().__init__(parent, "Boss")
        for place, boss in enumerate(BOSSES):
            self.grid.addWidget(self._button(boss, assets.boss(boss), self.SIDE), place // self.ACROSS, place % self.ACROSS)


class EnemyPicker(Picker):
    ACROSS = 10
    SIDE = 40

    def __init__(self, parent, assets):
        super().__init__(parent, "Enemy")
        for place, kind in enumerate(ENEMY_CHOICES):
            button = self._button(kind, assets.enemy(picker_picture(kind)) if kind in PICKS else None, self.SIDE)
            # A fixed size, so that the buttons that have no picture match the others
            button.setFixedSize(self.SIDE + 8, self.SIDE + 8)
            self.grid.addWidget(button, place // self.ACROSS, place % self.ACROSS)


class EgPicker(QDialog):
    """Pick a supertile to add. Each tab shows one choices.TilePage: its layout grid, with its others grid below."""

    def __init__(self, parent, assets, dungeon, unavailable):
        """dungeon: the tab to show first. unavailable: supertiles whose buttons are disabled."""
        super().__init__(parent)
        self.setWindowTitle("Add supertile")
        self.choice = None
        self.buttons = {}  # tile -> its button
        tabs = QTabWidget()
        layout = QVBoxLayout(self)
        layout.addWidget(tabs)

        for tile_page in tile_pages():
            page = QWidget()
            grid = QGridLayout(page)
            grid.setSpacing(3)
            for tile, place in tile_page.layout.items():
                grid.addWidget(self._button(tile, assets, unavailable), *place)
            below = grid.rowCount()
            grid.setRowMinimumHeight(below, 12)
            for tile, (row, column) in tile_page.others.items():
                grid.addWidget(self._button(tile, assets, unavailable), below + 1 + row, column)
            tabs.addTab(page, tile_page.title)
            if tile_page.dungeon == dungeon:
                tabs.setCurrentWidget(page)

    def _button(self, tile, assets, unavailable):
        button = QToolButton()
        button.setIcon(QIcon(assets.thumbnail(tile, 96)))
        button.setIconSize(QSize(96, 96))
        button.setToolTip(rooms.WHOLE.title(rooms.Node(*tile)))
        button.setEnabled(tile not in unavailable)
        button.clicked.connect(self._pick)
        self.buttons[tile] = button
        return button

    def _pick(self):
        self.choice = next(tile for tile, button in self.buttons.items() if button is self.sender())
        self.accept()
