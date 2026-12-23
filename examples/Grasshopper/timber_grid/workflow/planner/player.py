"""The simulation bar below the picture: toolpaths run in time, the tool moves along them, and the material goes away."""

import time
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import Qt
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QComboBox
from PySide6.QtWidgets import QDockWidget
from PySide6.QtWidgets import QHBoxLayout
from PySide6.QtWidgets import QLabel
from PySide6.QtWidgets import QPushButton
from PySide6.QtWidgets import QSlider
from PySide6.QtWidgets import QWidget
from simulation import Material
from simulation import Timeline

STEPS = 10000  # of the slider
SPEEDS = (1, 5, 20, 60)
DOING = ("milling", "leading", "in the air", "in the air")
FINISHED, NOW, AFTER, ALL, ALONE = "finished", "now", "after", "all", "alone"
SHOWN = (
    ("Finished beam", FINISHED),
    ("Material left now", NOW),
    ("Left after this toolpath", AFTER),
    ("Left after all toolpaths", ALL),
    ("Left by this one alone", ALONE),
)


def clock(seconds):
    return "{}:{:02d}".format(int(seconds) // 60, int(seconds) % 60)


class Player(object):
    """The bar and what it runs. `owner` draws: `on_moment(tip, axis, path, kind)` puts the tool, None for all takes it away;
    `on_left(left, mode)` shows the material left, None the finished beam."""

    def __init__(self, window, owner):
        self.owner = owner
        self.timeline, self.focus, self.time = None, None, 0.0
        self.key = self.setup = None
        self.material, self.job, self.asked, self.shown = None, None, None, None
        self.worker = ThreadPoolExecutor(1)
        self.filling = False
        self.dock = QDockWidget(window)
        self.dock.setTitleBarWidget(QWidget())
        self.dock.setFeatures(QDockWidget.NoDockWidgetFeatures)
        body = QWidget()
        row = QHBoxLayout(body)
        row.setContentsMargins(8, 3, 8, 3)
        row.setSpacing(6)
        self.play_button = QPushButton("Play")
        self.play_button.setFixedWidth(58)
        self.play_button.setToolTip("Runs the tool along the toolpath (space bar)")
        self.play_button.clicked.connect(self.toggle)
        self.start_button = QPushButton("|<")
        self.end_button = QPushButton(">|")
        for button, tip, action in ((self.start_button, "To the start", lambda: self.seek(self.range[0])), (self.end_button, "To the end", lambda: self.seek(self.range[1]))):
            button.setFixedWidth(30)
            button.setToolTip(tip)
            button.clicked.connect(lambda _=False, action=action: action())
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, STEPS)
        self.slider.setToolTip("Drag to put the tool anywhere on the toolpath")
        self.slider.valueChanged.connect(self._slid)
        self.about = QLabel()
        self.about.setMinimumWidth(165)
        self.speed = QComboBox()
        for speed in SPEEDS:
            self.speed.addItem("{} x".format(speed), speed)
        self.speed.setCurrentIndex(1)
        self.speed.setToolTip("How many times faster than on the machine")
        self.scope = QComboBox()
        self.scope.addItem("This toolpath", False)
        self.scope.addItem("All toolpaths", True)
        self.scope.setToolTip("What runs: the toolpath picked, or all toolpaths shown, one after the other")
        self.scope.currentIndexChanged.connect(lambda _: None if self.filling else self._rescope())
        self.view = QComboBox()
        for text, value in SHOWN:
            self.view.addItem(text, value)
        self.view.setToolTip("Amber: material is left on the finished beam. Red: cut deeper than the design.")
        self.view.currentIndexChanged.connect(lambda _: None if self.filling else self._view_picked())
        for box in (self.speed, self.scope, self.view):
            box.setFocusPolicy(Qt.NoFocus)
        for widget in (self.start_button, self.play_button, self.end_button):
            widget.setFocusPolicy(Qt.NoFocus)
            row.addWidget(widget)
        row.addWidget(self.slider, 1)
        row.addWidget(self.about)
        row.addWidget(self.speed)
        row.addWidget(self.scope)
        row.addWidget(self.view)
        self.dock.setWidget(body)
        window.addDockWidget(Qt.BottomDockWidgetArea, self.dock)
        self.timer = QTimer()
        self.timer.setInterval(40)
        self.timer.timeout.connect(self._tick)
        self.look_after = QTimer()
        self.look_after.setInterval(30)
        self.look_after.timeout.connect(self._look_after)
        self.last = None

    # ----------------------------------------------------------------------
    # what is run
    # ----------------------------------------------------------------------

    def set(self, key, paths, places, blank, focus=None):
        """The toolpaths shown, in their order, with the places of their joints; `focus` is the number of the one picked.
        The same `key` stands for the same toolpaths: what was milled of them is kept."""
        if key != self.key:
            self.key = key
            self.setup = (tuple(blank), list(places)) if paths else None
            self.timeline = Timeline(paths, blank) if paths else None
            self.material = self.shown = self.asked = None
            self.focus = focus
            if self.timeline is not None:
                self.time = min(max(self.time, self.range[0]), self.range[1])
        elif focus != self.focus:
            self.focus = focus
            if self.timeline is not None:
                self.time = self.range[0]
        else:
            return
        if self.timeline is None:
            self.pause()
        self._show()

    @property
    def range(self):
        """From when to when what is run goes."""
        if self.focus is None or self.scope.currentData():
            return 0.0, self.timeline.total
        return self.timeline.start_of(self.focus), self.timeline.start_of(self.focus + 1)

    @property
    def mode(self):
        return self.view.currentData()

    def set_mode(self, mode):
        self.view.setCurrentIndex(self.view.findData(mode))

    def _rescope(self):
        if self.timeline is not None:
            self.time = min(max(self.time, self.range[0]), self.range[1])
            self._show()

    def _view_picked(self):
        if self.timeline is None:
            return
        if self.mode in (AFTER, ALL, ALONE):
            self.pause()
        self._ask()

    # ----------------------------------------------------------------------
    # time
    # ----------------------------------------------------------------------

    @property
    def playing(self):
        return self.timer.isActive()

    def toggle(self):
        self.pause() if self.playing else self.play()

    def play(self):
        if self.timeline is None:
            return
        if self.time >= self.range[1] - 1e-6:
            self.time = self.range[0]
        if self.mode != NOW:
            self.set_mode(NOW)
        self.last = time.perf_counter()
        self.timer.start()
        self.play_button.setText("Pause")

    def pause(self):
        self.timer.stop()
        self.play_button.setText("Play")

    def _tick(self):
        now = time.perf_counter()
        self.time += (now - self.last) * self.speed.currentData()
        self.last = now
        if self.time >= self.range[1]:
            self.time = self.range[1]
            self.pause()
        self._show()

    def seek(self, moment):
        if self.timeline is not None:
            self.time = min(max(moment, self.range[0]), self.range[1])
            self._show()

    def _slid(self, value):
        if not self.filling and self.timeline is not None:
            first, last = self.range
            self.time = first + (last - first) * value / STEPS
            self._show()

    def _show(self):
        self.filling = True
        try:
            for widget in (self.slider, self.play_button, self.start_button, self.end_button, self.speed, self.view, self.scope):
                widget.setEnabled(self.timeline is not None)
            if self.timeline is None:
                self.slider.setValue(0)
                self.about.setText("No toolpath to simulate")
                self.owner.on_moment(None, None, None, None)
                self.owner.on_left(None, FINISHED)
                return
            first, last = self.range
            self.slider.setValue(int(round(STEPS * (self.time - first) / max(last - first, 1e-9))))
            tip, axis, number, kind = self.timeline.at(self.time)
            path = self.timeline.paths[number]
            self.about.setText("{} / {}   {}, {}".format(clock(self.time - first), clock(last - first), path.tool.number, DOING[kind]))
        finally:
            self.filling = False
        self.owner.on_moment(tip, axis, path, kind)
        self._ask()

    # ----------------------------------------------------------------------
    # material, worked out beside the window's own work
    # ----------------------------------------------------------------------

    def _wanted(self):
        """What material is to be shown: (the toolpaths, mode, moment or toolpath)."""
        mode = self.mode
        if mode == NOW:
            return self.key, mode, self.time
        if mode == ALL:
            return self.key, mode, None
        return self.key, mode, self.focus

    def _ask(self):
        if self.timeline is None:
            return
        if self.mode == FINISHED or self.mode in (AFTER, ALONE) and self.focus is None:
            self.shown = None
            self.owner.on_left(None, FINISHED)
            return
        self.asked = self._wanted()
        if self.job is None and self.asked != self.shown:
            self._start()

    def _start(self):
        key, mode, value = self.asked
        timeline, setup = self.timeline, self.setup

        def work():
            if self.material is None or self.material.timeline is not timeline:
                self.material = Material(setup[0], timeline, setup[1])
            material = self.material
            if mode == ALONE:
                return material.alone(value)
            material.to({NOW: value, ALL: timeline.total}[mode] if mode in (NOW, ALL) else timeline.start_of(value + 1))
            return material.surface()

        self.job = (self.asked, self.worker.submit(work))
        self.look_after.start()

    def _look_after(self):
        if self.job is None or not self.job[1].done():
            return
        asked, future = self.job
        self.job = None
        self.look_after.stop()
        if asked[0] == self.key and self.mode == asked[1]:
            if future.exception() is not None:
                self.owner.on_material_failed(future.exception())
                self.shown = asked
            else:
                self.shown = asked
                self.owner.on_left(future.result(), asked[1])
        if self.timeline is not None and self.mode != FINISHED and self.asked != self.shown:
            self._ask()

    @property
    def busy(self):
        return self.job is not None
