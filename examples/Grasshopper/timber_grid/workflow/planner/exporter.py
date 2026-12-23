"""The export window: all programs of the beams sent, which of them are up to date, and what to look at in each.

Its `owner` is the planner (planner.py), whose worker thread does the work, one joint or one program at a time (`work`,
`on_done`), after what is shown in the picture: one can go on planning while programs are written. The programs themselves
are made in programs.py.

"""

import os

import programs
from look import designer as look
from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QAbstractItemView
from PySide6.QtWidgets import QCheckBox
from PySide6.QtWidgets import QComboBox
from PySide6.QtWidgets import QDialog
from PySide6.QtWidgets import QFileDialog
from PySide6.QtWidgets import QHBoxLayout
from PySide6.QtWidgets import QHeaderView
from PySide6.QtWidgets import QLabel
from PySide6.QtWidgets import QProgressBar
from PySide6.QtWidgets import QPushButton
from PySide6.QtWidgets import QTableWidget
from PySide6.QtWidgets import QTableWidgetItem
from PySide6.QtWidgets import QTextBrowser
from PySide6.QtWidgets import QVBoxLayout

COLUMNS = ("Program", "Lies", "Toolpaths", "Tools", "Minutes", "State", "Look at")
STATES = {"new": "not written yet", "gone": "file is gone", "old": "out of date", "written": "written", "failed": "not written"}
GOOD, OLD = "#189494", "#b06a00"


class Exporter(object):
    def __init__(self, window, owner):
        self.owner = owner
        try:
            self.index, unread = programs.read(owner.folder), ""
        except ValueError as error:  # only the list of what was written is lost
            self.index, unread = programs.nothing(), "The list of programs written cannot be read, so they all count as new: {}".format(error)
        self.listed, self.failed = [], {}  # all programs of the beams sent, and why some could not be written, by name
        self.queue, self.joints, self.now, self.count, self.away, self.run = [], [], None, 0, [], None
        self.stopping = False
        self.dialog = QDialog(window)
        self.dialog.setWindowTitle("Export .hop programs")
        self.dialog.resize(760, 640)
        layout = QVBoxLayout(self.dialog)
        layout.setSpacing(6)
        settings = self.index["settings"]

        row = self._row(layout)
        row.addWidget(QLabel("Folder:"))
        self.folder = QLabel()
        self.folder.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.folder.setWordWrap(True)
        row.addWidget(self.folder, 1)
        self.choose = self._button(row, "Choose...", "Another folder for the programs", self.on_choose)
        self._button(row, "Open folder", "Shows the programs in Windows Explorer", self.on_open_folder)

        row = self._row(layout)
        row.addWidget(QLabel("Order:"))
        self.order = QComboBox()
        for text, name in programs.ORDERS:
            self.order.addItem(text, name)
        self.order.setCurrentIndex(max(0, self.order.findData(settings["order"])))
        self.order.setToolTip("Tool by tool: a tool mills all it can along the beam before the next one is called. The toolpaths of a joint keep their order either way.")
        self.order.currentIndexChanged.connect(lambda _: self.on_setting("order", self.order.currentData()))
        row.addWidget(self.order)
        self.air = QCheckBox("With an air run of each")
        self.air.setToolTip('A second program, <name>_air.hop in the folder "air": the same moves, with the tool {:g} mm off the beam'.format(programs.CLEAR))
        self.air.setChecked(settings["air"])
        self.air.toggled.connect(lambda value: self.on_setting("air", value))
        row.addWidget(self.air)
        row.addStretch(1)

        row = self._row(layout)
        row.addWidget(QLabel("Tick:"))
        self._button(row, "Not up to date", "What is not written yet, or was written from another plan", lambda: self._tick(lambda name, tag, state: state != "written"))
        self._button(row, "This beam", "The programs of the beam shown", lambda: self._tick(lambda name, tag, state: tag == self.owner.state["tag"]))
        self._button(row, "All", "All programs", lambda: self._tick(lambda *_: True))
        self._button(row, "None", "No program", lambda: self._tick(lambda *_: False))
        row.addStretch(1)

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(22)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.setToolTip("Double-click a program to see it in the picture")
        self.table.currentCellChanged.connect(lambda *_: self._details())
        self.table.itemChanged.connect(lambda *_: self._buttons())
        self.table.cellDoubleClicked.connect(self.on_show)
        layout.addWidget(self.table, 3)
        self.details = QTextBrowser()
        layout.addWidget(self.details, 1)
        self.progress = QProgressBar()
        self.progress.setFormat("%v of %m programs")
        layout.addWidget(self.progress)
        self.said = QLabel(_html(unread))
        self.said.setWordWrap(True)
        layout.addWidget(self.said)
        row = self._row(layout)
        row.addStretch(1)
        self.stop = self._button(row, "Stop", "Leaves the programs that are not written yet", self.on_stop)
        self.export = self._button(row, "Export", "Writes the programs ticked, and reads each file back", self.on_export)
        self.export.setStyleSheet("QPushButton { padding: 5px 16px; background: #189494; color: white; font-weight: bold; } QPushButton:disabled { background: #b9c9c9; }")
        self.export.setMinimumWidth(190)  # its text changes
        self._buttons()

    @staticmethod
    def _row(layout):
        row = QHBoxLayout()
        layout.addLayout(row)
        return row

    @staticmethod
    def _button(row, text, tip, action):
        button = QPushButton(text)
        button.setToolTip(tip)
        button.setAutoDefault(False)
        button.setStyleSheet("QPushButton { padding: 5px 10px; }")
        button.clicked.connect(lambda _=False: action())
        row.addWidget(button)
        return button

    # -- the list

    def take(self):
        """The beams were sent, again perhaps: what is not written yet of the ones before is left."""
        stopped = self.busy
        self.queue, self.joints, self.now, self.failed = [], [], None, {}
        self.listed = programs.listed(self.owner.data)
        if stopped:
            self.said.setText("Grasshopper sent the beams again: the export was stopped.")
        self.refresh(ticks=lambda name, tag, state: state != "written")

    def open(self):
        self.refresh(ticks=None if self.busy else lambda name, tag, state: state != "written")
        self.dialog.show()
        self.dialog.raise_()
        self.dialog.activateWindow()

    def state(self, name, tag, side, joints):
        settings, entry = self.index["settings"], self.owner.data["beams"][tag]
        if name in self.failed:
            return "failed"
        plan = [self.owner.planning.operations(tag, entry["joints"][index]) for index in joints]
        now = programs.stamp(self.owner.planning, tag, side, joints, plan, settings["order"])
        return programs.state(self.index["programs"].get(name), now, programs.paths(programs.output(self.owner.folder, self.index), name, settings["air"]))

    def refresh(self, ticks=None):
        """Fills the list; `ticks(name, tag, state)` tells what is ticked, else it stays."""
        ticked = self.ticked()
        self.folder.setText(programs.output(self.owner.folder, self.index))
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.listed))
        self.states = {}
        for row, (name, tag, side, joints) in enumerate(self.listed):
            state = self.states[name] = self.state(name, tag, side, joints)
            kept = self.index["programs"].get(name) or {}
            texts = [name, "RS {} up".format(side)] + ["{}".format(kept.get(key, "")) for key in ("toolpaths", "tools", "minutes")]
            texts[3] = ", ".join(str(tool) for tool in kept.get("tools", []))
            texts += [STATES[state] + (", " + kept["written"][:16] if state == "written" else ""), str(len(_grouped(kept.get("notes", [])))) if kept.get("notes") else ""]
            for column, text in enumerate(texts):
                item = QTableWidgetItem(text)
                if column == 0:
                    item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
                    item.setCheckState(Qt.Checked if (ticks(name, tag, state) if ticks else name in ticked) else Qt.Unchecked)
                if column == 5 and state != "new":
                    item.setForeground(QBrush(QColor({"written": GOOD, "failed": look.ERROR_COLOR}.get(state, OLD))))
                self.table.setItem(row, column, item)
        self.table.blockSignals(False)
        self._details()
        self._buttons()

    def ticked(self):
        return [self.table.item(row, 0).text() for row in range(self.table.rowCount()) if self.table.item(row, 0).checkState() == Qt.Checked]

    def _tick(self, wanted):
        self.refresh(ticks=wanted)

    def _details(self):
        """What there is to know of the program picked."""
        row = self.table.currentRow()
        if not 0 <= row < len(self.listed):
            self.details.setHtml("Pick a program to read what to look at.")
            return
        name = self.listed[row][0]
        kept, lines = self.index["programs"].get(name), []
        if name in self.failed:
            lines.append('<span style="color:{}">Not written: {}</span>'.format(look.ERROR_COLOR, _html(self.failed[name])))
            if kept:
                lines.append("The file there is still the one of {}, from another plan.".format(kept["written"]))
        elif kept is None:
            lines.append("Not written yet.")
        if kept and name not in self.failed:
            lines.append("Written on {}, read back and compared with its toolpaths.".format(kept["written"]))
            lines += ["- " + _html(text) for text in _grouped(kept["notes"])]
        self.details.setHtml("<b>{}</b><br>{}".format(name, "<br>".join(lines)))

    def _buttons(self):
        count = len(self.ticked())
        self.export.setText("Export {} program{}".format(count, "" if count == 1 else "s"))
        self.export.setEnabled(bool(count) and not self.busy)
        self.stop.setVisible(self.busy)
        self.progress.setVisible(self.busy)
        for widget in (self.choose, self.order, self.air):
            widget.setEnabled(not self.busy)

    # -- what the buttons do

    def on_setting(self, name, value):
        self.index["settings"][name] = value
        try:
            programs.save(self.owner.folder, self.index)
        except OSError:  # it holds all the same, and is saved with the next export
            pass
        self.refresh(ticks=lambda name, tag, state: state != "written")

    def on_choose(self):
        folder = QFileDialog.getExistingDirectory(self.dialog, "Folder for the programs", programs.output(self.owner.folder, self.index))
        if folder:
            self.on_setting("folder", os.path.normpath(folder))

    def on_open_folder(self):
        folder = programs.output(self.owner.folder, self.index)
        if os.path.isdir(folder):
            os.startfile(folder)
        else:
            self.said.setText("The folder is made with the first export.")

    def on_show(self, row, _=0):
        _, tag, side, _ = self.listed[row]
        self.owner.show_position(tag, side)

    def on_export(self):
        wanted = set(self.ticked())
        self.queue = [entry for entry in self.listed if entry[0] in wanted]
        self.count = len(self.queue)
        if not self.queue:
            return
        settings = self.index["settings"]
        self.run = {"folder": programs.output(self.owner.folder, self.index), "order": settings["order"], "air": settings["air"], "written": 0, "failed": []}
        for name in wanted:
            self.failed.pop(name, None)
        try:
            self.away = programs.put_away(self.index, [entry[0] for entry in self.listed])
            programs.save(self.owner.folder, self.index)
        except OSError as error:
            self.queue = []
            self.said.setText('<span style="color:{}">{}</span>'.format(look.ERROR_COLOR, _html(str(error))))
            return
        self.stopping = False
        self.progress.setMaximum(self.count)
        self.progress.setValue(0)
        self._start()
        self._buttons()
        self.owner._next_job()

    def on_stop(self):
        self.queue, self.joints, self.stopping = [], [], True
        self.said.setText("Stopping after what is in work...")
        if not self.owner.exporting:
            self._stopped()

    def _stopped(self):
        self.now = None
        self._finished("Stopped. ")

    # -- the work, asked for by the planner

    @property
    def busy(self):
        return self.now is not None

    def _start(self):
        self.now = self.queue.pop(0) if self.queue else None
        self.joints = list(self.now[3]) if self.now else []
        if self.now:
            self.said.setText("{}...".format(self.now[0]))

    def work(self):
        """What to do next beside the window, a function; None if nothing is left. A joint at a time, so that a change made
        in the picture need not wait long."""
        if self.now is None:
            return None
        name, tag, side, joints = self.now
        if self.joints:
            index = self.joints.pop(0)
            return lambda: self.owner.planning.joint(tag, side, index) and None
        run, record = self.run, self.index["programs"].get(name)

        def finish():
            program = programs.make(self.owner.planning, name, tag, side, joints, run["order"])
            return programs.record(program, programs.write(program, run["folder"], run["air"], record))

        return finish

    def on_done(self, future):
        """A piece of work is done."""
        error = future.exception()
        record = future.result() if error is None else None
        if self.now is None:  # the beams were sent again meanwhile
            self.refresh()
            return
        if error is None and record is None:  # a joint
            if self.stopping:
                self._stopped()
            return
        name = self.now[0]
        if error is None:
            self.index["programs"][name] = record
            self.run["written"] += 1
        else:
            self.failed[name] = str(error) if isinstance(error, ValueError) else "{}: {}".format(type(error).__name__, error)
            self.run["failed"].append(name)
        self.progress.setValue(self.count - len(self.queue))
        self._start()
        if self.now is None:
            self._finished("Stopped. " if self.stopping else "")
        else:
            self.refresh()

    def _finished(self, start=""):
        try:
            self.owner.planning.save()  # the plans the programs were made from, the ones nobody changed too
            programs.save(self.owner.folder, self.index)
        except OSError as error:
            start += "The list of programs could not be saved: {}. ".format(error)
        run = self.run
        text = "{}{} program{} written{}.".format(start, run["written"], "" if run["written"] == 1 else "s", ", each with an air run" if run["air"] and run["written"] else "")
        if run["failed"]:
            text += ' <span style="color:{}">Not written: {}.</span>'.format(look.ERROR_COLOR, ", ".join(run["failed"]))
        if self.away:
            text += ' No longer in the design, so moved to the folder "{}": {}.'.format(programs.EARLIER, ", ".join(self.away))
        self.said.setText(text)
        self.refresh(ticks=lambda name, tag, state: state != "written")


def _html(text):
    return text.replace("&", "&amp;").replace("<", "&lt;")


def _grouped(notes):
    """The notes, those that say the same of several toolpaths put together."""
    found = {}
    for note in notes:
        who, says, what = note.partition(": ")
        if says and ", tool " in who:
            title, tool = who.rsplit(", tool ", 1)
            found.setdefault((tool, what), []).append(title)
        else:
            found[(None, note)] = []
    return ["{} (tool {}: {})".format(what, tool, ", ".join(titles)) if tool else what for (tool, what), titles in found.items()]
