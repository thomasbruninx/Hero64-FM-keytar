"""PyQt6 guitar voicing chooser and fret diagram."""

from PyQt6.QtCore import QLineF, QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import (
    QComboBox, QDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton,
    QVBoxLayout, QWidget,
)

from .chords import note_name
from .guitar_shapes import GuitarShape, chord_catalog, matching_shape, suggested_shape

ROOT_LABELS = {
    "C#": "C♯ / D♭", "Eb": "E♭ / D♯", "F#": "F♯ / G♭", "Ab": "A♭ / G♯", "Bb": "B♭ / A♯",
}


class FretDiagram(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setMinimumSize(205, 190)
        self.shape: GuitarShape | None = None

    def set_shape(self, shape: GuitarShape) -> None:
        self.shape = shape
        self.setAccessibleName(f"Guitar fret diagram, low to high: {shape.tab}")
        self.update()

    def paintEvent(self, _event) -> None:
        shape = self.shape
        if shape is None:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        step = 24
        x0 = (self.width() - 5 * step) / 2
        y0 = (self.height() - 4 * step) / 2
        left, right, bottom = x0, x0 + 5 * step, y0 + 4 * step
        text = QColor("#f2f0eb")
        grid = QColor("#787d89")
        accent = QColor("#ffd58a")

        painter.setPen(QPen(grid, 1))
        for string in range(6):
            x = x0 + step * string
            painter.drawLine(QLineF(x, y0, x, bottom))
        for fret in range(5):
            y = y0 + step * fret
            painter.drawLine(QLineF(left, y, right, y))

        painter.setPen(QPen(text, 4 if shape.base_fret == 1 else 1))
        painter.drawLine(QLineF(left, y0, right, y0))
        painter.setPen(text)
        if shape.base_fret > 1:
            painter.drawText(QRectF(left - 44, y0, 35, step), Qt.AlignmentFlag.AlignCenter,
                             f"{shape.base_fret}fr")

        for barre in shape.barres:
            strings = [index for index, fret in enumerate(shape.frets) if fret == barre]
            if len(strings) >= 2:
                y = y0 + step * (barre - shape.base_fret + .5)
                painter.setPen(QPen(accent, 12, cap=Qt.PenCapStyle.RoundCap))
                painter.drawLine(QLineF(x0 + step * strings[0], y, x0 + step * strings[-1], y))

        for index, (string, fret, finger) in enumerate(zip("EADGBe", shape.frets, shape.fingers)):
            x = x0 + step * index
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(text)
            painter.drawText(QRectF(x - 10, bottom + 7, 20, 19), Qt.AlignmentFlag.AlignCenter, string)
            if fret < 0:
                painter.drawText(QRectF(x - 10, y0 - 25, 20, 20), Qt.AlignmentFlag.AlignCenter, "×")
            elif fret == 0:
                painter.drawEllipse(QPointF(x, y0 - 15), 4, 4)
            else:
                y = y0 + step * (fret - shape.base_fret + .5)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(accent)
                painter.drawEllipse(QPointF(x, y), 9, 9)
                if finger:
                    painter.setPen(QColor("#24201a"))
                    painter.drawText(QRectF(x - 9, y - 9, 18, 18), Qt.AlignmentFlag.AlignCenter,
                                     str(finger))
        painter.end()


class GuitarChordPicker(QDialog):
    def __init__(self, parent: QWidget, selected_notes: tuple[int, ...] = (),
                 selected_shape: GuitarShape | None = None):
        super().__init__(parent)
        self.setObjectName("panel")
        self.setWindowTitle("Guitar chord shapes")
        self.resize(665, 415)
        self.catalog = chord_catalog()
        self.shapes: tuple[GuitarShape, ...] = ()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)
        filters = QHBoxLayout()
        self.root = QComboBox()
        for root in self.catalog:
            self.root.addItem(ROOT_LABELS.get(root, root), root)
        root_label = QLabel("Root")
        root_label.setBuddy(self.root)
        self.quality = QComboBox()
        chord_label = QLabel("Chord type")
        chord_label.setBuddy(self.quality)
        tuning = QLabel("Standard tuning · E A D G B E")
        tuning.setObjectName("muted")
        for widget in (root_label, self.root, chord_label, self.quality):
            filters.addWidget(widget)
        filters.addStretch(1)
        filters.addWidget(tuning)
        layout.addLayout(filters)

        middle = QHBoxLayout()
        self.positions = QListWidget()
        self.positions.setObjectName("shapeList")
        self.positions.setAccessibleName("Guitar chord voicings, frets from low E to high E")
        self.positions.setUniformItemSizes(True)
        self.positions.currentRowChanged.connect(self._show_shape)
        self.positions.itemDoubleClicked.connect(lambda _item: self.accept())
        middle.addWidget(self.positions, 1)

        preview = QVBoxLayout()
        self.diagram = FretDiagram()
        preview.addWidget(self.diagram, 1)
        self.notes = QLabel()
        self.notes.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.notes.setWordWrap(True)
        preview.addWidget(self.notes)
        middle.addLayout(preview, 1)
        layout.addLayout(middle, 1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        use = QPushButton("Use voicing")
        use.setObjectName("primary")
        use.setDefault(True)
        use.clicked.connect(self.accept)
        buttons.addWidget(cancel)
        buttons.addWidget(use)
        layout.addLayout(buttons)

        self.root.currentIndexChanged.connect(self._load_qualities)
        self.quality.currentIndexChanged.connect(self._load_positions)
        self._load_qualities()
        if selected_shape is not None and selected_shape.pitches == selected_notes:
            self._select_shape(selected_shape)
        else:
            match = matching_shape(selected_notes) or suggested_shape(selected_notes)
            if match is not None:
                self._select_shape(match)

    def _load_qualities(self) -> None:
        old_quality = self.quality.currentData()
        self.quality.blockSignals(True)
        self.quality.clear()
        for suffix in self.catalog[self.root.currentData()]:
            self.quality.addItem({"major": "Major", "minor": "Minor"}.get(suffix, suffix), suffix)
        previous = self.quality.findData(old_quality)
        self.quality.setCurrentIndex(max(0, previous))
        self.quality.blockSignals(False)
        self._load_positions()

    def _load_positions(self) -> None:
        self.shapes = self.catalog[self.root.currentData()][self.quality.currentData()]
        self.positions.clear()
        for shape in self.shapes:
            low = "Open" if 0 in shape.frets else f"Fret {shape.base_fret}"
            self.positions.addItem(QListWidgetItem(f"{low}   ·   {shape.tab}"))
        self.positions.setCurrentRow(0)

    def _show_shape(self, row: int) -> None:
        if row >= 0:
            shape = self.shapes[row]
            self.diagram.set_shape(shape)
            self.notes.setText("Notes · " + "   ".join(note_name(note) for note in shape.notes))

    def _select_shape(self, shape: GuitarShape) -> None:
        self.root.setCurrentIndex(self.root.findData(shape.root))
        self.quality.setCurrentIndex(self.quality.findData(shape.quality))
        self.positions.setCurrentRow(self.shapes.index(shape))

    def selected_shape(self) -> GuitarShape:
        return self.shapes[self.positions.currentRow()]
