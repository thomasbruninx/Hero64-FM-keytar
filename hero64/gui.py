"""PyQt6 control panel for playing and editing Hero64 chords."""

import argparse
import sys
from contextlib import ExitStack
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Event

from PyQt6.QtCore import QIODevice, QSaveFile, QSettings, QThread, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QFileDialog, QGridLayout,
    QGroupBox, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QMainWindow,
    QMessageBox, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from . import bridge, receiver
from .chords import PRESETS, ChordPreset, note_name, parse_chord
from .controller import (
    DEFAULT_CHORD_SETTLE_MS, FRET_MASKS, FRET_NAMES,
    GuitarState, Keytar, Mapping, fret_names,
)
from .guitar_picker import GuitarChordPicker
from .guitar_shapes import GuitarShape, matching_shape, suggested_shape
from .presets import NO_SHAPES, PresetLibrary, UserPreset, export_preset, import_preset

MASKS = sorted(range(1, 64), key=lambda mask: (
    mask.bit_count(), tuple(index for index, bit in enumerate(FRET_MASKS) if mask & bit),
))
STYLE = """
QMainWindow, QWidget#panel { background: #17191e; color: #f2f0eb; }
QWidget { color: #f2f0eb; font-size: 13px; }
QLabel#title { font-size: 25px; font-weight: 700; }
QLabel#muted { color: #b8bbc4; }
QLabel#live { color: #ffd58a; font-weight: 600; }
QGroupBox { background: #20232a; border: 1px solid #3b3e47; border-radius: 8px;
            margin-top: 12px; padding: 14px 12px 10px; font-weight: 600; }
QGroupBox::title { subcontrol-origin: margin; left: 13px; padding: 0 5px; }
QPushButton, QComboBox, QSpinBox, QLineEdit {
    background: #292d36; border: 1px solid #505361; border-radius: 5px;
    padding: 5px 9px; min-height: 20px;
}
QPushButton:hover { background: #383d49; }
QPushButton:focus, QComboBox:focus, QSpinBox:focus, QLineEdit:focus { border-color: #ffd58a; }
QPushButton:disabled, QSpinBox:disabled { color: #a0a3ab; border-color: #3b3e47; }
QPushButton#primary { background: #ffd58a; color: #24201a; font-weight: 700; }
QPushButton#primary:hover { background: #ffe4af; }
QPushButton#primary:disabled { background: #292d36; color: #a0a3ab; }
QComboBox::drop-down, QSpinBox::up-button, QSpinBox::down-button { width: 23px; }
QComboBox QAbstractItemView {
    background-color: #20232a; color: #f2f0eb; border: 1px solid #505361;
    selection-background-color: #ffd58a; selection-color: #24201a;
}
QComboBox QAbstractItemView::item { padding: 5px 8px; }
QListWidget#shapeList {
    background: #20232a; border: 1px solid #505361; border-radius: 5px;
    selection-background-color: #57472f; selection-color: #fff3dc;
}
QListWidget#shapeList::item { padding: 6px 9px; }
QTableWidget { background: #20232a; alternate-background-color: #252831;
    border: 1px solid #3b3e47; border-radius: 5px;
    selection-background-color: #57472f; selection-color: #fff3dc; }
QHeaderView::section { background: #292d36; color: #e5e3de; border: 0;
    border-bottom: 1px solid #505361; padding: 7px; font-weight: 600; }
"""


class BridgeWorker(QThread):
    status = pyqtSignal(str)
    failed = pyqtSignal(str)
    frets = pyqtSignal(int)

    def __init__(self, hid, mapping: Mapping, port: str | None, serial: str | None, parent: QWidget):
        super().__init__(parent)
        self.hid = hid
        self.mapping = mapping
        self.port = port
        self.serial = serial
        self.pending: SimpleQueue[Mapping] = SimpleQueue()
        self.stop = Event()
        self.release_requested = Event()

    def run(self) -> None:
        try:
            with ExitStack() as stack:
                midi = bridge.midi_output()
                name = bridge.open_port(midi, self.port)
                stack.callback(midi.close_port)
                keytar = Keytar(lambda message: bridge.send_midi(midi, message), self.mapping)
                self.status.emit(f"MIDI output · {name}")
                last_frets = 0

                def on_state(state: GuitarState | None) -> None:
                    nonlocal last_frets
                    mapping = keytar.mapping
                    try:
                        while True:
                            mapping = self.pending.get_nowait()
                    except Empty:
                        pass
                    keytar.configure(mapping)
                    if state is None:
                        keytar.reset()
                    else:
                        keytar.update(state)
                    if self.release_requested.is_set():
                        self.release_requested.clear()
                        keytar.release_notes()
                    held = state.frets if state else 0
                    if held != last_frets:
                        last_frets = held
                        self.frets.emit(held)

                bridge.stream(self.hid, self.serial, on_state, self.status.emit, self.stop)
        except (OSError, RuntimeError, ValueError) as exc:
            self.failed.emit(str(exc))


class ChordEditor(QGroupBox):
    changed = pyqtSignal()

    def __init__(self, library: PresetLibrary):
        super().__init__("Chord map")
        self.chords = list(library.get(library.selected).chords)
        self.defaults = None
        self.shapes = list(NO_SHAPES)
        self.default_shapes = NO_SHAPES
        self.draft_shape: GuitarShape | None = None
        self.held = 0
        layout = QVBoxLayout(self)
        presets = QHBoxLayout()
        label = QLabel("Preset")
        self.preset = QComboBox()
        self.preset.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.preset.setMinimumContentsLength(19)
        label.setBuddy(self.preset)
        for key, entry in (*PRESETS.items(), *library.users.items()):
            self.preset.addItem(entry.name, key)
        self.preset.setCurrentIndex(self.preset.findData(library.selected))
        presets.addWidget(label)
        presets.addWidget(self.preset)
        presets.addStretch(1)
        self.new_preset = QPushButton("New preset…")
        self.import_button = QPushButton("Import…")
        self.export_button = QPushButton("Export…")
        for action in (self.new_preset, self.import_button, self.export_button):
            presets.addWidget(action)
        layout.addLayout(presets)
        self.table = QTableWidget(len(MASKS), 3)
        self.table.setHorizontalHeaderLabels(("Fret combination", "Chord notes", "Guitar shape"))
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        for row, mask in enumerate(MASKS):
            self.table.setItem(row, 0, QTableWidgetItem(fret_names(mask)))
            self.table.setItem(row, 1, QTableWidgetItem())
            self.table.setItem(row, 2, QTableWidgetItem())
            self._update_row(row)
        layout.addWidget(self.table, 1)

        editor = QHBoxLayout()
        label = QLabel("Notes")
        self.notes = QLineEdit()
        label.setBuddy(self.notes)
        self.notes.setAccessibleName("Notes for selected fret combination")
        self.notes.setPlaceholderText("C4 E4 G4 or 60 64 67")
        self.notes.setToolTip("Use note names or MIDI numbers. Leave blank to mute this combination.")
        self.notes.textEdited.connect(self._restore_saved_shape)
        self.notes.returnPressed.connect(self.save)
        self.shapes_button = QPushButton("Guitar shapes…")
        self.shapes_button.clicked.connect(self.choose_guitar_shape)
        self.save_button = QPushButton("Save chord")
        self.save_button.setObjectName("primary")
        self.save_button.clicked.connect(self.save)
        self.reset_button = QPushButton("Reset chord")
        self.reset_button.clicked.connect(self.reset_chord)
        for widget in (label, self.notes, self.shapes_button, self.save_button, self.reset_button):
            editor.addWidget(widget)
        editor.setStretch(1, 1)
        layout.addLayout(editor)

        footer = QHBoxLayout()
        self.live = QLabel("Held: —")
        self.live.setObjectName("live")
        self.capture = QPushButton("Use held frets")
        self.capture.setEnabled(False)
        self.capture.clicked.connect(self._select_held)
        self.feedback = QLabel()
        self.feedback.setObjectName("muted")
        self.feedback.setWordWrap(True)
        footer.addWidget(self.live)
        footer.addWidget(self.capture)
        footer.addWidget(self.feedback, 1)
        layout.addLayout(footer)
        self.table.selectionModel().currentRowChanged.connect(
            lambda current, previous: self._selected(current.row(), previous.row())
        )
        self.table.setCurrentCell(0, 0)
        self.set_preset(library.get(library.selected))

    def _render_notes(self, row: int) -> str:
        return "  ".join(note_name(note) for note in self.chords[MASKS[row]])

    def _update_row(self, row: int) -> None:
        notes = self._render_notes(row) or "Muted"
        item = self.table.item(row, 1)
        item.setText(notes)
        item.setToolTip(notes)
        self._show_saved_shape(row)

    def _show_shape(self, row: int, shape: GuitarShape | None, detail: str, *, suggested: bool = False) -> None:
        shape_item = self.table.item(row, 2)
        if shape is None:
            shape_item.setText("—")
            shape_item.setToolTip(detail)
        else:
            label = f"{shape.label} (suggested)" if suggested else shape.label
            shape_item.setText(label)
            shape_item.setToolTip(f"{label}\n{detail}")

    def _show_saved_shape(self, row: int) -> None:
        mask = MASKS[row]
        shape = self.shapes[mask]
        if shape is not None:
            self._show_shape(row, shape, "Saved guitar fingering.")
            return
        match = matching_shape(self.chords[mask])
        if match is not None:
            self._show_shape(row, match, "Catalog fingering matching these exact notes.")
            return
        suggestion = suggested_shape(self.chords[mask])
        if suggestion is not None:
            self._show_shape(row, suggestion, "Same chord tones in a different voicing. "
                             "Your saved notes are unchanged.", suggested=True)
        else:
            self._show_shape(row, None, "No catalog fingering contains the same chord tones.")

    def _restore_saved_shape(self, _text: str) -> None:
        row = self.table.currentRow()
        if row >= 0:
            self._show_saved_shape(row)

    def _selected(self, row: int, previous: int = -1) -> None:
        if previous >= 0:
            self._show_saved_shape(previous)
        if row >= 0:
            self.draft_shape = self.shapes[MASKS[row]]
            self.notes.setText(self._render_notes(row))
            self.feedback.setText("" if self.defaults is not None
                                  else "Built-in preset. Choose New preset to edit a copy.")

    def set_preset(self, preset: ChordPreset) -> None:
        self.chords = list(preset.chords)
        user = preset if isinstance(preset, UserPreset) else None
        self.defaults = user.defaults if user is not None else None
        self.shapes = list(user.shapes if user is not None else NO_SHAPES)
        self.default_shapes = user.default_shapes if user is not None else NO_SHAPES
        editable = self.defaults is not None
        self.notes.setReadOnly(not editable)
        for action in (self.shapes_button, self.save_button, self.reset_button, self.export_button):
            action.setEnabled(editable)
        for row in range(len(MASKS)):
            self._update_row(row)
        self._selected(self.table.currentRow())

    def set_held(self, mask: int) -> None:
        self.held = mask
        self.live.setText(f"Held: {fret_names(mask) or '—'}")
        self.capture.setEnabled(bool(mask))

    def _select_held(self) -> None:
        if self.held:
            row = MASKS.index(self.held)
            self.table.setCurrentCell(row, 0)
            self.table.scrollToItem(self.table.item(row, 0))
            self.notes.setFocus()

    def _store(self, row: int, pitches: tuple[int, ...], shape: GuitarShape | None) -> None:
        mask = MASKS[row]
        self.chords[mask] = pitches
        self.shapes[mask] = shape
        self.draft_shape = shape
        self._update_row(row)
        self.notes.setText(self._render_notes(row))
        self.changed.emit()

    def choose_guitar_shape(self) -> None:
        if self.defaults is None:
            return
        try:
            selected = parse_chord(self.notes.text())
        except ValueError:
            selected = ()
        try:
            picker = GuitarChordPicker(self, selected, self.draft_shape)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Guitar shapes unavailable", str(exc))
            return
        if picker.exec():
            self.draft_shape = picker.selected_shape()
            self.notes.setText("  ".join(note_name(note) for note in self.draft_shape.notes))
            self._show_shape(self.table.currentRow(), self.draft_shape, "Unsaved voicing. Save chord to apply it.")
            self.feedback.setText("Voicing loaded. Save chord to apply it.")

    def save(self) -> None:
        if self.defaults is None:
            return
        try:
            pitches = parse_chord(self.notes.text())
        except ValueError as exc:
            self.feedback.setText(str(exc))
            self.notes.setFocus()
            return
        shape = self.draft_shape
        if shape is not None and shape.pitches != pitches:
            shape = None
        self._store(self.table.currentRow(), pitches, shape)
        self.feedback.setText("Chord saved" if pitches else "Combination muted")

    def reset_chord(self) -> None:
        if self.defaults is None:
            return
        row = self.table.currentRow()
        self._store(row, self.defaults[MASKS[row]], self.default_shapes[MASKS[row]])
        self.feedback.setText("Preset chord restored")


class ControlPanel(QMainWindow):
    def __init__(self, settings: QSettings, port: str | None, serial: str | None):
        super().__init__()
        self.settings = settings
        self.serial = serial
        self.worker: BridgeWorker | None = None
        self.failure = None
        self.setWindowTitle("Hero64 FM Keytar")
        self.setMinimumSize(780, 620)
        self.resize(930, 760)
        panel = QWidget(objectName="panel")
        self.setCentralWidget(panel)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(22, 18, 22, 16)
        layout.setSpacing(11)

        top = QHBoxLayout()
        title = QLabel("Hero64 FM Keytar")
        title.setObjectName("title")
        top.addWidget(title, 1)
        top.addWidget(QLabel("MIDI destination"))
        self.ports = QComboBox()
        self.ports.setAccessibleName("MIDI destination")
        top.addWidget(self.ports)
        self.refresh = QPushButton("Refresh")
        self.refresh.clicked.connect(self._refresh_ports)
        top.addWidget(self.refresh)
        self.start = QPushButton("Start MIDI")
        self.start.setObjectName("primary")
        self.start.clicked.connect(self._toggle)
        top.addWidget(self.start)
        layout.addLayout(top)

        play = QGroupBox("Play settings")
        options = QGridLayout(play)
        self.mode = QComboBox()
        self.mode.addItem("Strum", "strum")
        self.mode.addItem("Tap", "tap")
        self.mode.setCurrentIndex(int(settings.value("mode", "strum") == "tap"))
        self.auto_chord = QCheckBox("Auto chord")
        self.auto_chord.setChecked(settings.value("autoChord", False, type=bool))
        self.hold_notes = QCheckBox("Hold notes")
        self.hold_notes.setToolTip("Keep the last note or chord sounding after you release the frets.")
        self.hold_notes.setChecked(settings.value("holdNotes", False, type=bool))
        self.channel = self._spin(1, 16, settings.value("channel", 1, type=int))
        self.velocity = self._spin(1, 127, settings.value("velocity", 100, type=int))
        self.settle = self._spin(0, 250, settings.value("settleMs", DEFAULT_CHORD_SETTLE_MS, type=int))
        self.settle.setSuffix(" ms")
        self.settle.setToolTip("Wait for a complete fret combination before playing a tapped chord.")
        options.addWidget(self.auto_chord, 0, 2)
        options.addWidget(self.hold_notes, 0, 3)
        for column, (caption, widget) in enumerate((
            ("Trigger", self.mode), ("Channel", self.channel), ("Velocity", self.velocity),
            ("Tap chord delay", self.settle),
        )):
            column = (0, 4, 6, 8)[column]
            label = QLabel(caption)
            label.setBuddy(widget)
            options.addWidget(label, 0, column)
            options.addWidget(widget, 0, column + 1)
        options.setColumnStretch(10, 1)
        layout.addWidget(play)

        frets = QGroupBox("Fret notes")
        fret_layout = QHBoxLayout(frets)
        defaults = Mapping().notes
        self.fret_notes = []
        for index, name in enumerate(FRET_NAMES):
            field = self._spin(0, 127, settings.value(f"note/{index}", defaults[index], type=int))
            field.setToolTip("MIDI note number. Used with Auto chord off.")
            label = QLabel(name)
            label.setBuddy(field)
            fret_layout.addWidget(label)
            fret_layout.addWidget(field)
            self.fret_notes.append(field)
        layout.addWidget(frets)

        self.presets = PresetLibrary(settings)
        self.editor = ChordEditor(self.presets)
        layout.addWidget(self.editor, 1)
        self.status = QLabel("MIDI stopped")
        self.status.setObjectName("muted")
        self.status.setWordWrap(True)
        self.release_button = QPushButton("Release notes")
        self.release_button.setToolTip("Release held notes. You can also press Pause on the guitar.")
        self.release_button.setEnabled(False)
        self.release_button.clicked.connect(self._release_notes)
        footer = QHBoxLayout()
        footer.addWidget(self.status, 1)
        footer.addWidget(self.release_button)
        layout.addLayout(footer)
        self._refresh_ports(port if port is not None else settings.value("port", None))
        self.settle.setEnabled(self.auto_chord.isChecked() and self.mode.currentData() == "tap")
        self.mode.currentIndexChanged.connect(self._save_mapping)
        self.auto_chord.toggled.connect(self._save_mapping)
        self.hold_notes.toggled.connect(self._save_mapping)
        self.editor.changed.connect(self._save_chords)
        self.editor.preset.currentIndexChanged.connect(self._switch_preset)
        self.editor.new_preset.clicked.connect(self._new_preset)
        self.editor.import_button.clicked.connect(self._import_preset)
        self.editor.export_button.clicked.connect(self._export_preset)
        for field in (self.channel, self.velocity, self.settle, *self.fret_notes):
            field.valueChanged.connect(self._save_mapping)

    @staticmethod
    def _spin(low: int, high: int, value: int) -> QSpinBox:
        field = QSpinBox()
        field.setRange(low, high)
        field.setValue(value)
        field.setKeyboardTracking(False)
        return field

    def _mapping(self) -> Mapping:
        return Mapping(
            notes=tuple(field.value() for field in self.fret_notes),
            channel=self.channel.value(), velocity=self.velocity.value(),
            mode=self.mode.currentData(), auto_chord=self.auto_chord.isChecked(),
            chords=tuple(self.editor.chords), chord_settle_ms=self.settle.value(),
            hold_notes=self.hold_notes.isChecked(),
        )

    def _save_mapping(self) -> None:
        mapping = self._mapping()
        self.settle.setEnabled(mapping.auto_chord and mapping.mode == "tap")
        self.release_button.setEnabled(mapping.hold_notes and self.worker is not None
                                       and not self.worker.stop.is_set())
        self.settings.setValue("mode", mapping.mode)
        self.settings.setValue("autoChord", mapping.auto_chord)
        self.settings.setValue("holdNotes", mapping.hold_notes)
        self.settings.setValue("channel", mapping.channel)
        self.settings.setValue("velocity", mapping.velocity)
        self.settings.setValue("settleMs", mapping.chord_settle_ms)
        for index, value in enumerate(mapping.notes):
            self.settings.setValue(f"note/{index}", value)
        if self.worker is not None:
            self.worker.pending.put(mapping)

    def _save_chords(self) -> None:
        preset = self.editor.preset.currentData()
        self.presets.edit(preset, tuple(self.editor.chords), tuple(self.editor.shapes))
        self._update_live_chords()

    def _switch_preset(self) -> None:
        preset = self.editor.preset.currentData()
        self.editor.set_preset(self.presets.get(preset))
        self.settings.setValue("chordPreset", preset)
        self._update_live_chords()

    def _add_preset(self, preset: UserPreset) -> None:
        key = self.presets.add(preset)
        self.editor.preset.addItem(self.presets.get(key).name, key)
        self.editor.preset.setCurrentIndex(self.editor.preset.count() - 1)

    def _new_preset(self) -> None:
        selected = self.presets.get(self.editor.preset.currentData())
        name, accepted = QInputDialog.getText(self, "New preset", "Name for a copy of this preset",
                                              text=f"{selected.name} copy")
        if accepted:
            try:
                shapes = selected.shapes if isinstance(selected, UserPreset) else NO_SHAPES
                self._add_preset(UserPreset(name, selected.chords, selected.chords, shapes, shapes))
            except ValueError as exc:
                QMessageBox.warning(self, "Preset not created", str(exc))

    def _import_preset(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import Hero64 preset", "", "Hero64 presets (*.json)")
        if path:
            try:
                self._add_preset(import_preset(Path(path).read_text(encoding="utf-8-sig")))
            except (OSError, ValueError) as exc:
                QMessageBox.warning(self, "Preset not imported", str(exc))

    def _export_preset(self) -> None:
        preset = self.presets.get(self.editor.preset.currentData())
        if not isinstance(preset, UserPreset):
            return
        dialog = QFileDialog(self, "Export Hero64 preset")
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dialog.setNameFilter("Hero64 presets (*.json)")
        dialog.setDefaultSuffix("json")
        safe_name = "".join(char if char.isalnum() or char in " -_" else "_" for char in preset.name)
        dialog.selectFile(f"{safe_name}.json")
        if not dialog.exec():
            return
        file = QSaveFile(dialog.selectedFiles()[0])
        content = export_preset(preset).encode("utf-8")
        if not file.open(QIODevice.OpenModeFlag.WriteOnly):
            QMessageBox.warning(self, "Preset not exported", file.errorString())
        elif file.write(content) != len(content) or not file.commit():
            reason = file.errorString()
            file.cancelWriting()
            QMessageBox.warning(self, "Preset not exported", reason)
        else:
            self.editor.feedback.setText("Preset exported")

    def _update_live_chords(self) -> None:
        if self.worker is not None and self.auto_chord.isChecked():
            self.worker.pending.put(self._mapping())

    def _refresh_ports(self, preferred: str | bool | None = None) -> None:
        if not isinstance(preferred, str):
            preferred = self.ports.currentData()
        self.ports.clear()
        if sys.platform != "win32":
            self.ports.addItem(bridge.PORT_NAME, None)
        try:
            midi = bridge.midi_output()
            for port in midi.get_ports():
                self.ports.addItem(port, port)
        except (OSError, RuntimeError, ValueError) as exc:
            self.status.setText(f"Could not list MIDI destinations: {exc}")
        index = self.ports.findData(preferred)
        if index >= 0:
            self.ports.setCurrentIndex(index)
        self.start.setEnabled(self.ports.count() > 0)
        if self.ports.count() == 0:
            self.status.setText("Create a virtual MIDI cable, then refresh the destination list.")

    def _toggle(self) -> None:
        if self.worker is not None:
            self.start.setEnabled(False)
            self.release_button.setEnabled(False)
            self.status.setText("Stopping MIDI…")
            self.worker.stop.set()
            return

        try:
            hid = receiver.load_hid()
            if sys.platform == "darwin":
                # HIDAPI schedules its shared IOHIDManager on the first caller's
                # run loop. Keep it on the main thread through process exit.
                receiver.devices(hid)
        except (OSError, RuntimeError) as exc:
            self.status.setText(str(exc))
            return

        port = self.ports.currentData()
        if port is None:
            self.settings.remove("port")
        else:
            self.settings.setValue("port", port)
        self.failure = None
        self.status.setText("Starting MIDI…")
        self.ports.setEnabled(False)
        self.refresh.setEnabled(False)
        self.start.setText("Stop MIDI")
        self.worker = BridgeWorker(hid, self._mapping(), port, self.serial, self)
        self.worker.frets.connect(self.editor.set_held)
        self.worker.status.connect(self.status.setText)
        self.worker.failed.connect(self._show_error)
        self.worker.finished.connect(self._stopped)
        self.release_button.setEnabled(self.hold_notes.isChecked())
        self.worker.start()

    def _release_notes(self) -> None:
        if self.worker is not None:
            self.worker.release_requested.set()

    def _show_error(self, message: str) -> None:
        self.failure = message

    def _stopped(self) -> None:
        self.worker.deleteLater()
        self.worker = None
        self.editor.set_held(0)
        self.ports.setEnabled(True)
        self.refresh.setEnabled(True)
        self.start.setText("Start MIDI")
        self.start.setEnabled(True)
        self.release_button.setEnabled(False)
        self.status.setText(self.failure or "MIDI stopped")

    def closeEvent(self, event) -> None:
        if self.worker is not None:
            self.worker.stop.set()
            self.worker.wait()
        self.settings.sync()
        super().closeEvent(event)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Hero64 FM Keytar control panel")
    parser.add_argument("--port", help="preselect an existing MIDI destination by name")
    parser.add_argument("--serial", help="select a receiver by serial number")
    parser.add_argument("--start", action="store_true", help="start MIDI when the panel opens")
    args = parser.parse_args(argv)
    app = QApplication([sys.argv[0]])
    app.setApplicationName(bridge.PORT_NAME)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    window = ControlPanel(QSettings("Hero64", "Keytar"), args.port, args.serial)
    window.show()
    if args.start:
        QTimer.singleShot(0, window.start.click)
    return app.exec()
