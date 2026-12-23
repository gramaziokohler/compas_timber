"""The toolpath planner: a window on the beams Grasshopper sent, one at a time, as they lie on the machine.

Pick a beam by its tag, as in the design. It is drawn in the machine's coordinates: x along the beam from the start of
its blank, y across it, z up. "Face up" turns it over: a beam whose joints open on more than one side lies more than once.
The list below holds its joints and their BTLx processings; pick one to look at it closely and see what it removes.

A joint picked shows its toolpaths on the right (dock.py), kept in toolpaths.json for all joints of its kind, or for this
one only. Faces, contours and BTLx cuts are picked in the picture (picking.py): for a new toolpath, or, with a toolpath
open, to change what it mills. Every change is worked out in the background (planning.py, plans.py, milling.py, solids.py)
and drawn at once over the viewer's scene (scene.py, overlay.py): the toolpath open thick, its planes with their axes, moves
through the air dashed. The bar below (player.py) runs the tool along the toolpaths and shows the material left
(simulation.py, stock.py).

Run by the "plan toolpaths" button in Grasshopper (gh/gh_planner.py), with compas_timber's Python::

    python planner.py <folder> [--return-to <process id of Rhino>] [--beam X01]

The planner watches the folder's beams.json: when Grasshopper sends the beams again, it shows the new ones.

"""

import argparse
import math
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

sys.dont_write_bytecode = True  # no __pycache__ folders in the repository
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import beams as sent  # noqa: E402
import numpy as np  # noqa: E402
import OpenGL  # noqa: E402
import plans  # noqa: E402

OpenGL.ERROR_CHECKING = False  # asked after each call, it takes half the time of a picture
sys.setswitchinterval(0.0005)  # so that what is worked out beside the window need not wait for it

import picking  # noqa: E402
import scene  # noqa: E402
from compas.colors import Color  # noqa: E402
from compas.geometry import Box  # noqa: E402
from compas.geometry import Frame  # noqa: E402
from compas.geometry import Point  # noqa: E402
from compas_brep import Brep  # noqa: E402
from dock import PlanDock  # noqa: E402
from exporter import Exporter  # noqa: E402
from look import designer as look  # noqa: E402
from overlay import Item  # noqa: E402
from overlay import Overlay  # noqa: E402
from planning import Planning  # noqa: E402
from planning import fresh_operation  # noqa: E402
from planning import kind_of  # noqa: E402
from planning import side_seen  # noqa: E402
from planning import target_of  # noqa: E402
from planning import with_target  # noqa: E402
from player import FINISHED  # noqa: E402
from player import Player  # noqa: E402
from PySide6.QtCore import QEvent  # noqa: E402
from PySide6.QtCore import QObject  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtGui import QBrush  # noqa: E402
from PySide6.QtGui import QColor  # noqa: E402
from PySide6.QtGui import QKeySequence  # noqa: E402
from PySide6.QtGui import QShortcut  # noqa: E402
from PySide6.QtWidgets import QAbstractItemView  # noqa: E402
from PySide6.QtWidgets import QButtonGroup  # noqa: E402
from PySide6.QtWidgets import QCheckBox  # noqa: E402
from PySide6.QtWidgets import QHeaderView  # noqa: E402
from PySide6.QtWidgets import QLabel  # noqa: E402
from PySide6.QtWidgets import QSizePolicy  # noqa: E402
from PySide6.QtWidgets import QSpinBox  # noqa: E402
from PySide6.QtWidgets import QTableWidget  # noqa: E402
from PySide6.QtWidgets import QTableWidgetItem  # noqa: E402
from PySide6.QtWidgets import QToolBar  # noqa: E402
from PySide6.QtWidgets import QToolButton  # noqa: E402
from PySide6.QtWidgets import QTreeWidget  # noqa: E402
from PySide6.QtWidgets import QTreeWidgetItem  # noqa: E402
from PySide6.QtWidgets import QWidget  # noqa: E402

WAY = (0.55, 1.0, -0.62)  # the opening view, looking from the machine's front, on the left
LEAST_LEFT = LEAST_DEEP = 0.75  # what is further than this from the finished beam is coloured: the material's grid is about 1 mm [mm]
AROUND = 350.0  # how much of the beam a cut is shown on, to each side of its joint [mm]
AXES = (("X", (1, 0, 0), look.MAGENTA), ("Y", (0, 1, 0), look.TEAL), ("Z", (0, 0, 1), look.INK))
MODES = (
    ("Face", "face", "Click a face of the joint; with Shift, all faces that go on smoothly from it"),
    ("Contour", "edge", "Click an edge, with those that go on from it; with Shift on a face, its whole outline"),
    ("BTLx cut", "cut", "Click a face to get the BTLx processing that makes it; click again for the next one that touches it"),
)
COLUMNS = ("Beam", "Length", "Joints", "Lies")


def _table(columns, height):
    table = QTableWidget(0, len(columns))
    table.setHorizontalHeaderLabels(columns)
    table.verticalHeader().hide()
    table.verticalHeader().setDefaultSectionSize(22)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.SingleSelection)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setShowGrid(False)
    table.setMinimumHeight(height)
    table.setMinimumWidth(120)
    return table


class Mouse(QObject):
    """Calls `click(x, y, shift)` for each left click in a widget that is not a drag, and `hover(x, y, shift)` where the mouse
    rests or moves with no button down, `hover(None, None, False)` once it is gone."""

    def __init__(self, widget, click, hover):
        super().__init__(widget)
        self.click, self.hover, self.start, self.at = click, hover, None, None
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(12)
        self.timer.timeout.connect(lambda: self.hover(*self.at))
        widget.setMouseTracking(True)
        widget.installEventFilter(self)

    def eventFilter(self, widget, event):
        kind = event.type()
        if kind == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
            self.start = event.position()
        elif kind == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton and self.start is not None:
            if (event.position() - self.start).manhattanLength() < 5:
                self.click(event.position().x(), event.position().y(), bool(event.modifiers() & Qt.ShiftModifier))
            self.start = None
        elif kind == QEvent.MouseMove and event.buttons() == Qt.NoButton:
            self.at = event.position().x(), event.position().y(), bool(event.modifiers() & Qt.ShiftModifier)
            if not self.timer.isActive():
                self.timer.start()
        elif kind == QEvent.Leave:
            self.timer.stop()
            self.hover(None, None, False)
        return False


class Part(look.Component):
    """A Qt widget as a part of the viewer's dock."""

    def __init__(self, widget):
        super().__init__()
        self.widget = widget


class Shape(object):
    """What beams cut alike share: the beam of COMPAS Timber, its cut geometry as drawn, and what each cut removes; each
    made when it is first looked at."""

    def __init__(self, folder, key, data):
        self.path, self.data = sent.step_of(folder, key), data
        self.beam = sent.timber_beam(data)
        self._drawing, self._removed = None, {}

    @property
    def drawing(self):
        if self._drawing is None:
            self._drawing = look.clay(Brep.from_step(self.path), look.BEAM_TINTS[0])
        return self._drawing

    def removed(self, index, at):
        """What a cut removes on its own from the blank around its joint, in the beam's coordinates, as COMPAS Timber cuts
        it: pieces to draw."""
        if index not in self._removed:
            feature = self.beam.features[index]
            start = self.beam._resolve_blank_extensions()[0]
            low, high = -start, self.beam.blank_length - start
            if at is not None:
                low, high = max(low, at - start - AROUND), min(high, at - start + AROUND)
            box = Box(high - low, self.beam.width, self.beam.height, Frame(Point((low + high) / 2.0, 0, 0), [1, 0, 0], [0, 1, 0]))
            cut = feature.apply(Brep.from_box(box), self.beam)
            color = look.PROCESSING_COLORS[index % len(look.PROCESSING_COLORS)]
            fill = Color(*[c + (1.0 - c) * look.PROCESSING_FILL for c in color.rgb])
            self._removed[index] = [look.clay(piece, fill, linecolor=color) for piece in Brep.from_boolean_difference(Brep.from_box(box), cut)]
        return self._removed[index]


class ToolpathPlanner(object):
    """The state of the planner, its side dock and the beam it draws.

    Parameters
    ----------
    viewer : :class:`compas_viewer.Viewer`
        The viewer to draw in.
    folder : str
        The folder with beams.json.
    return_to : int, optional
        The process id of the Rhino whose Grasshopper window "Back to Grasshopper" brings forward.
    tag : str, optional
        The beam to start with.

    """

    def __init__(self, viewer, folder, return_to=None, tag=None):
        look.register_drawing()
        self.viewer, self.folder, self.return_to = viewer, folder, return_to
        self.data = None  # what Grasshopper sent, see beams.read
        self.shapes = {}  # by key, made when first drawn
        self.state = {"tag": tag, "side": None}
        self.display = {"blank": True, "labels": True, "planes": True, "every": 10, "tool": True, "others": True}
        self.picked = None  # ("joint", index) or ("cut", index) of the beam shown
        self.objects = []
        self.error_color = look.ERROR_COLOR
        self.planning = Planning(folder)
        self.planning.on_unsaved = self._save_soon
        look.QApplication.instance().aboutToQuit.connect(lambda: self.planning.unsaved and self.planning.write((0.1, 0.3, 1.0, 2.0)))
        self.known, self.pending = {}, []  # joints planned, by (tag, side, index), and what is still to be worked out
        self.cuts = {}  # the BTLx cuts of joints, by the same
        self.worker, self.job, self.turn_of_plans = ThreadPoolExecutor(1), None, 0
        self.kind, self.selection = "face", ("face", [])  # what a click picks, and what is picked for a new toolpath
        self.targets, self.tools, self.drawn, self.shown_paths = {}, {}, None, None
        self._build_dock()
        window = viewer.ui.window.widget
        self.overlay = Overlay(viewer.renderer)
        self._build_bar(window)
        self.hint = QLabel(viewer.renderer)
        self.hint.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.hint.setStyleSheet("background: rgba(255, 255, 255, 215); color: #1d1d1b; padding: 4px 7px; font-size: 12px;")
        self.hint.move(10, 10)
        self.hovered, self.legend = "", ""
        self.plan = PlanDock(window, self.planning.tools, self)
        self.player = Player(window, self)
        self.exporter = Exporter(window, self)
        viewer.eventmanager.mouse_events = [event for event in viewer.eventmanager.mouse_events if "elect" not in event.title]  # clicks are ours
        self.mouse = Mouse(viewer.renderer, self.on_click, self.on_hover)
        for keys, action in (
            ("Ctrl+Z", self.on_undo),
            ("Ctrl+Y", self.on_redo),
            ("Ctrl+Shift+Z", self.on_redo),
            ("Esc", self.on_clear),
            ("Space", self.player.toggle),
            ("Delete", self.plan._remove),
        ):
            QShortcut(QKeySequence(keys), window).activated.connect(action)
        self.timer = QTimer()
        self.timer.setInterval(20)
        self.timer.timeout.connect(self._look_after_job)
        self._aim(viewer.renderer.camera, Point(0, 0, 0), 3000.0, WAY)
        self.file = look.WatchedFile(sent.path_of(folder), sent.read, self.on_beams, self.on_beams_failed)
        self.file.load()

    # ----------------------------------------------------------------------
    # side dock
    # ----------------------------------------------------------------------

    def _build_dock(self):
        dock = self.viewer.ui.sidedock
        dock.widget.setWindowTitle("Toolpath Planner")
        dock.widget.setMinimumWidth(320)
        dock.add(look.heading("Beams"))
        self.summary = look.Label(style="padding: 2px 9px 4px 9px; font-size: 11px;")
        dock.add(self.summary)
        self.table = _table(COLUMNS, 170)
        self.table.currentCellChanged.connect(lambda row, *_: self.on_row(row))
        dock.add(Part(self.table))
        self.title = look.heading("Beam")
        dock.add(self.title)
        self.info = look.Label(style="padding: 4px 9px;")
        dock.add(self.info)
        self.side_box = look.ComboBox(self.state, "side", [], title="Face up", action=lambda component, side: self.draw())
        dock.add(self.side_box)
        dock.add(look.heading("Joints and their cuts (BTLx)"))
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(("Joins", "Side", "At"))
        self.tree.headerItem().setToolTip(2, "Where along the beam, from its start [mm]")
        self.tree.setMinimumWidth(120)
        self.tree.setMinimumHeight(210)
        self.tree.setIndentation(14)
        self.tree.header().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tree.header().setStretchLastSection(False)
        self.tree.currentItemChanged.connect(lambda item, _: self.on_pick(item))
        dock.add(Part(self.tree))
        dock.add(look.Button(text="Whole beam", tooltip="Show the whole beam, with nothing picked", action=self.whole_beam))
        dock.add(look.heading("Display"))
        for name, title in (("blank", "Ghost uncut blank"), ("labels", "Name the joining beams")):
            toggle = look.BooleanToggle(self.display, name, title=title, action=lambda component, value: self.draw())
            toggle.stop_watching()
            dock.add(toggle)
        if self.return_to:
            dock.add(look.Button(text="Back to Grasshopper", tooltip="Bring Grasshopper's window forward", action=lambda: look.bring_forward(self.return_to)))

    def _build_bar(self, window):
        """The bar above the picture: what a click picks, and what is shown."""
        bar = QToolBar("Picking", window)
        bar.setMovable(False)
        bar.addWidget(QLabel("  Pick:  "))
        self.mode_buttons = QButtonGroup(bar)
        for text, kind, tip in MODES:
            button = QToolButton()
            button.setText(text)
            button.setToolTip(tip)
            button.setCheckable(True)
            button.setChecked(kind == self.kind)
            button.setFocusPolicy(Qt.NoFocus)
            button.setStyleSheet("QToolButton { padding: 4px 12px; } QToolButton:checked { background: #189494; color: white; font-weight: bold; }")
            button.clicked.connect(lambda _=False, kind=kind: self.on_mode(kind))
            button.kind = kind
            self.mode_buttons.addButton(button)
            bar.addWidget(button)
        self.what_clicks_do = QLabel()
        self.what_clicks_do.setStyleSheet("padding: 0px 12px;")
        bar.addWidget(self.what_clicks_do)
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        bar.addWidget(spacer)
        for name, title, tip in (
            ("others", "Other toolpaths", "Shows the toolpaths that are not open too, pale"),
            ("tool", "Tool", "Shows the tool where the simulation is"),
            ("planes", "Planes, every", "The planes that go to the machine: x (magenta) along the way, y (green) across it, z (blue) up the tool"),
        ):
            box = QCheckBox(title)
            box.setToolTip(tip)
            box.setChecked(self.display[name])
            box.setFocusPolicy(Qt.NoFocus)
            box.setStyleSheet("padding: 0px 6px;")
            box.toggled.connect(lambda value, name=name: self._display(name, value))
            bar.addWidget(box)
        every = QSpinBox()
        every.setRange(1, 100)
        every.setValue(self.display["every"])
        every.setKeyboardTracking(False)
        every.setToolTip("Every how many planes one is drawn: 1 for all")
        every.valueChanged.connect(lambda value: self._display("every", value))
        bar.addWidget(every)
        bar.addWidget(QLabel("    "))
        export = QToolButton()
        export.setText("Export .hop...")
        export.setToolTip("Writes the programs for the machine, one for each way a beam lies")
        export.setFocusPolicy(Qt.NoFocus)
        export.setStyleSheet("QToolButton { padding: 4px 12px; background: #189494; color: white; font-weight: bold; }")
        export.clicked.connect(lambda _=False: self.exporter.open() if self.data is not None else self.status("No beams yet: send them from Grasshopper"))
        bar.addWidget(export)
        bar.addWidget(QLabel("  "))
        window.addToolBar(Qt.TopToolBarArea, bar)
        self.bar = bar

    def _display(self, name, value):
        self.display[name] = value
        if name == "tool":
            self.player._show()
        else:
            self._draw_plan(True)

    # ----------------------------------------------------------------------
    # the beams
    # ----------------------------------------------------------------------

    def on_beams(self, data):
        """Shows the beams Grasshopper sent, the one shown before again if it is still there."""
        again = self.data is not None
        self.data = data
        self.planning.take(data)
        self._forget()
        self.exporter.take()
        self.cuts, self.targets, self.drawn = {}, {}, None
        self.shapes = dict((key, shape) for key, shape in self.shapes.items() if key in data["shapes"])
        lies = dict((tag, sent.positions(beam, data["shapes"][beam["shape"]])) for tag, beam in data["beams"].items())
        turned = sum(len(sides) > 1 for sides in lies.values())
        longest = max(shape["length"] + sum(shape["extension"]) for shape in data["shapes"].values())
        self.summary.text = "<b>{}</b> beams, {} of them different; {} lie more than once; the longest is {:g} mm.<br>Sent on {}{}.".format(
            len(data["beams"]), len(data["shapes"]), turned, round(longest, 1), data["sent"], " from " + data["source"] if data["source"] else ""
        )
        self.lies = lies
        self.table.blockSignals(True)
        self.table.setRowCount(len(data["beams"]))
        for row, (tag, beam) in enumerate(data["beams"].items()):
            shape = data["shapes"][beam["shape"]]
            first = sent.alike(data, tag)[0]
            texts = (tag, "{:g}".format(round(shape["length"] + sum(shape["extension"]), 1)), str(len(beam["joints"])), "{} x".format(len(lies[tag])))
            for column, text in enumerate(texts):
                self.table.setItem(row, column, QTableWidgetItem(text))
                self.table.item(row, column).setToolTip("" if first == tag else "Cut like {}".format(first))
            if shape["length"] + sum(shape["extension"]) > sent.LONGEST:
                self.table.item(row, 1).setForeground(QBrush(QColor(look.ERROR_COLOR)))
                self.table.item(row, 1).setToolTip("Longer than the machine takes ({:g} mm, to be checked)".format(sent.LONGEST))
            if shape["problems"]:
                self.table.item(row, 0).setText(tag + " !")
                self.table.item(row, 0).setToolTip("Not cut as designed: " + "; ".join(shape["problems"]))
        self.table.blockSignals(False)
        tags = list(data["beams"])
        tag = self.state["tag"] if self.state["tag"] in data["beams"] else tags[0]
        self.table.setCurrentCell(-1, -1)
        self.table.setCurrentCell(tags.index(tag), 0)
        if again:
            self.status("Grasshopper sent the beams again at {}".format(time.strftime("%H:%M:%S")))
            self.forward()

    def on_beams_failed(self, message):
        self.summary.text = '<span style="color:{}">{}</span>'.format(look.ERROR_COLOR, message)

    def on_row(self, row):
        if self.data is not None and 0 <= row < len(self.data["beams"]):
            self.select(list(self.data["beams"])[row])

    def select(self, tag):
        """Shows a beam, with its first position's side up."""
        beam = self.data["beams"][tag]
        self.state["tag"] = tag
        self.state["side"] = self.lies[tag][0]
        self.picked = None
        self.selection = (self.kind, [])
        self.plan.current = None
        self.title.text = "Beam {}".format(tag)
        items = []
        names = sent.programs(tag, self.lies[tag])
        for side in sent.SIDES:
            above = sum(side in sides for sides in sent.opens(beam, self.data["shapes"][beam["shape"]]))
            name = names[self.lies[tag].index(side)] if side in self.lies[tag] else None
            text = "RS {}:  {} open upwards".format(side, "{} joint{}".format(above, "" if above == 1 else "s") if above else "nothing")
            items.append((("{}:  ".format(name) if name else "") + text, side))
        self.side_box.set_items(items)
        self._fill_tree(beam)
        self.draw()
        self.whole_view()

    def show_position(self, tag, side):
        """Shows a beam lying one way."""
        if tag != self.state["tag"]:
            self.table.setCurrentCell(list(self.data["beams"]).index(tag), 0)
        if side != self.state["side"]:
            self.state["side"] = side
            self.side_box.sync_from_bound_object(side)
            self.draw()

    def shape(self):
        """The shape of the beam shown."""
        key = self.data["beams"][self.state["tag"]]["shape"]
        if key not in self.shapes:
            self.shapes[key] = Shape(self.folder, key, self.data["shapes"][key])
        return self.shapes[key]

    def _fill_tree(self, beam):
        cuts = self.data["shapes"][beam["shape"]]["cuts"]
        self.tree.blockSignals(True)
        self.tree.clear()
        groups = [("{}: {}, {}".format(joint["with"], joint["role"], joint["type"]), joint, index) for index, joint in enumerate(beam["joints"])]
        if any(cut["joint"] is None for cut in cuts):
            groups.append(("Cuts of the beam's own", None, None))
        for text, joint, index in groups:
            top = QTreeWidgetItem((text, " ".join(str(side) for side in joint["open"]) if joint else "", "{:g}".format(round(joint["at"], 1)) if joint else ""))
            top.setData(0, Qt.UserRole, ("joint", index))
            top.setToolTip(1, "The reference side it is open to")
            self.tree.addTopLevelItem(top)
            for number, cut in enumerate(cuts):
                if cut["joint"] == index:
                    data = cut["processing"]["data"]
                    kind = cut["processing"]["dtype"].split("/")[-1]
                    name = data.get("name")
                    row = QTreeWidgetItem(("{}: {}".format(name, kind) if name and name != kind else kind, str(data["ref_side_index"] + 1), ""))
                    row.setData(0, Qt.UserRole, ("cut", number))
                    row.setToolTip(1, "The reference side the processing is written on")
                    top.addChild(row)
        self.tree.setCurrentItem(None)
        self.tree.blockSignals(False)

    # ----------------------------------------------------------------------
    # picking
    # ----------------------------------------------------------------------

    def on_pick(self, item):
        """Goes to the joint picked in the list; a cut picked there is picked in the picture too."""
        before = self._joint_key()
        self.picked = tuple(item.data(0, Qt.UserRole)) if item is not None else None
        joint = self._picked_joint()
        if joint is not None:
            sides = joint["open"]
            if sides and self.state["side"] not in sides:  # turned so that it can be seen
                self.state["side"] = next((side for side in self.lies[self.state["tag"]] if side in sides), sides[0])
                self.side_box.sync_from_bound_object(self.state["side"])
        moved = self._joint_key() != before
        if moved or self.picked is not None and self.picked[0] == "cut":
            self.plan.current = None
            self.selection = (self.kind, [])
        if self.picked is not None and self.picked[0] == "cut" and joint is not None:
            self.on_mode("cut")
            self.selection = ("cut", [self._cut_in_joint(self.picked[1])])
        self.draw()
        if joint is not None and moved:
            _, across, depth = sent.size(self.shape().beam, self.state["side"])
            self._aim(self.viewer.renderer.camera, Point(joint["at"], across / 2.0, depth / 2.0), 6.0 * max(across, depth))
            self.viewer.renderer.update()

    def _cut_in_joint(self, number):
        """The place of a cut of the beam among those of its joint."""
        cuts = self.shape().data["cuts"]
        return [index for index, cut in enumerate(cuts) if cut["joint"] == cuts[number]["joint"]].index(number)

    def _picked_joint(self):
        if self.picked is None:
            return None
        kind, index = self.picked
        if kind == "cut":
            index = self.shape().data["cuts"][index]["joint"]
        return self.data["beams"][self.state["tag"]]["joints"][index] if index is not None else None

    def whole_beam(self):
        self.tree.setCurrentItem(None)
        self.picked = None
        self.draw()
        self.whole_view()

    def whole_view(self):
        length, across, depth = sent.size(self.shape().beam, self.state["side"])
        shape = self.viewer.renderer.width() / max(self.viewer.renderer.height(), 1)
        self._aim(self.viewer.renderer.camera, Point(0.48 * length, across / 2.0, depth / 2.0), length * max(1.5, 2.2 / max(shape, 0.3)), WAY)
        self.viewer.renderer.update()

    @staticmethod
    def _aim(camera, target, distance, way=None):
        """Has the camera look at a point from a distance, along `way`, or as it looks now."""
        way = np.array(way, dtype=float) if way is not None else np.array(camera.target, dtype=float) - np.array(camera.position, dtype=float)
        # drawn from 10 mm to 100 m away: the viewer's camera form cuts `far` to 10000, too near for a beam of 6 m, and its
        # zoom to what is selected (F) sets the scale
        camera.near, camera.far, camera.scale = 1.0, 10000.0, 10.0
        camera.target = list(target)
        camera.position = list(np.array(list(target)) - way / np.linalg.norm(way) * distance)

    # ----------------------------------------------------------------------
    # toolpath plans
    # ----------------------------------------------------------------------

    def _joint_key(self):
        """The joint picked, as (tag, side up, index); None if there is none."""
        if self.picked is None:
            return None
        kind, index = self.picked
        if kind == "cut":
            index = self.shape().data["cuts"][index]["joint"]
        return (self.state["tag"], self.state["side"], index) if index is not None else None

    def _wanted(self):
        """The joints to be planned for what is shown: the one picked, else all that are open upwards."""
        tag, side = self.state["tag"], self.state["side"]
        key = self._joint_key()
        if self.picked is not None:
            return [key] if key and side in self.data["beams"][tag]["joints"][key[2]]["open"] else []
        return [(tag, side, index) for index in self.planning.open(tag, side)]

    def _forget(self):
        """Plans have changed: what is being worked out is not wanted any more."""
        self.known, self.pending = {}, []
        self.turn_of_plans += 1

    def _ask(self):
        """Has the joints shown planned, one by one, beside the window's own work, then the BTLx cuts of the one picked."""
        self.pending = [("plan", key) for key in self._wanted() if key not in self.known]
        key = self._joint_key()
        if key is not None and self._wanted() and key not in self.cuts:
            self.pending.append(("cuts", key))
        self._next_job()

    def _next_job(self):
        if self.job is None and self.pending:
            what, key = self.pending.pop(0)
            work = {"plan": self.planning.joint, "cuts": self.planning.cuts, "btlx": self.planning.by_btlx}[what]
            self.job = (what, key, self.turn_of_plans, self.worker.submit(work, *key))
            self.timer.start()
        elif self.job is None:
            work = self.exporter.work()
            if work is not None:
                self.job = ("export", None, self.turn_of_plans, self.worker.submit(work))
                self.timer.start()

    def _look_after_job(self):
        if self.job is None or not self.job[3].done():
            return
        what, key, turn, future = self.job
        self.job = None
        self.timer.stop()
        error = future.exception()
        text = "{}: {}".format(type(error).__name__, error) if error is not None else None
        if what == "export":
            self.exporter.on_done(future)
        elif what == "cuts":
            self.cuts[key] = future.result() if error is None else []
            if error is not None:
                self.status("The BTLx cuts cannot be shown: " + text)
            if key == self._joint_key():
                self._draw_plan(True)
        elif what == "btlx":
            if error is not None:
                self.status("No plan from the BTLx processings: " + text)
            elif key == self._joint_key():
                self.on_operations(future.result(), None)
        elif turn == self.turn_of_plans:
            self.known[key] = future.result() if error is None else text
            if key in self._wanted():
                self._show_plan()
                self._draw_plan()
        self._next_job()

    @property
    def busy(self):
        return self.job is not None or bool(self.pending)

    @property
    def exporting(self):
        return self.job is not None and self.job[0] == "export"

    def planned(self):
        """The joint picked, planned; None while it is not (yet)."""
        key = self._joint_key()
        found = self.known.get(key) if key in self._wanted() else None
        return found if not isinstance(found, str) else None

    def _show_plan(self):
        key = self._joint_key()
        if key is None:
            joints = [self.known.get(wanted) for wanted in self._wanted()]
            done = [joint for joint in joints if joint is not None and not isinstance(joint, str)]
            title = "Click a joint in the picture, or in the list on the left"
            minutes = "{:.1f} min of milling in this position".format(sum(joint.minutes for joint in done))
            text = "{} of {} joints planned so far".format(len(done), len(joints)) if len(done) < len(joints) else minutes
            problems = sorted(
                set(
                    "{}: {}".format(joint.joint["with"], note)
                    for joint in done
                    for result in joint.results
                    if result is not None
                    for note in ([result] if isinstance(result, str) else result.notes)
                )
            )
            text += "".join('<br><span style="color:{}">{}</span>'.format(look.ERROR_COLOR, problem) for problem in problems)
            self.plan.say(title, text if joints else "No joint is open upwards with this side up.")
            return
        joint, found = self.data["beams"][key[0]]["joints"][key[2]], self.known.get(key)
        name = "{}: {}".format(joint["id"], kind_of(joint))
        if key[1] not in joint["open"]:
            self.plan.say(name, "Not open upwards with this side up.")
        elif found is None:
            if self.plan.operations:  # stays while a value is changed
                self.plan.result.setText("Being worked out...")
            else:
                self.plan.say(name, "The toolpaths are being worked out...")
        elif isinstance(found, str):
            self.plan.say(name, '<span style="color:{}">{}</span>'.format(look.ERROR_COLOR, found.replace("<", "&lt;")))
        else:
            self.plan.show(found, self.planning.count(kind_of(joint)), lambda side: side_seen(side, found.turn), self._colors(found))
        self._say_picked()

    @staticmethod
    def _colors(planned):
        numbers = [operation["tool"] for operation in planned.operations]
        return dict((number, scene.tool_color(number, numbers)) for number in numbers)

    def on_operations(self, operations, current):
        """Another list of toolpaths, one of them open."""
        self.plan.current = current
        if current is not None:
            self.selection = (self.kind, [])
        self._changed(operations)

    def on_operation(self, number, operation):
        operations = list(self.plan.operations)
        operations[number] = self.plan.operations[number] = operation
        self._changed(operations)

    def _changed(self, operations):
        key = self._joint_key()
        self.planning.set_operations(key[0], self.data["beams"][key[0]]["joints"][key[2]], operations)
        self._again()

    def _again(self):
        """The plans have changed: they are worked out again, what is drawn stays until that is done."""
        self._forget()
        self._show_plan()
        self._ask()

    def _save_soon(self):
        """toolpaths.json is locked for a moment, by a program that syncs the folder for one: it is written again until that works."""
        self.status("The toolpaths are not saved yet: toolpaths.json is locked by another program. Trying again...")
        QTimer.singleShot(700, self._save_again)

    def _save_again(self):
        if self.planning.unsaved:
            self.planning.write()
            if not self.planning.unsaved:
                self.status("The toolpaths are saved")

    def on_undo(self):
        if self.planning.undo():
            self._again()
        else:
            self.status("Nothing to undo")

    def on_redo(self):
        if self.planning.redo():
            self._again()
        else:
            self.status("Nothing to redo")

    def on_recipe(self, name):
        """Replaces the plan: by the BTLx processings, the usual recipe, or nothing."""
        key = self._joint_key()
        self.plan.current = None
        if name == "btlx":
            self.pending.insert(0, ("btlx", key))
            self.plan.result.setText("Being worked out from the BTLx processings...")
            self._next_job()
        elif name == "usual":
            self.planning.forget(key[0], self.data["beams"][key[0]]["joints"][key[2]])
            self._again()
        else:
            self.on_operations([], None)

    def on_own(self, own):
        key = self._joint_key()
        self.planning.set_own(key[0], self.data["beams"][key[0]]["joints"][key[2]], own, self.plan.operations)
        self._forget()
        self._ask()

    def keeps_order(self):
        """Whether the order of the plan shown is to stay as it is."""
        key = self._joint_key()
        return key is None or self.planning.keeps_order(key[0], self.data["beams"][key[0]]["joints"][key[2]])

    def on_keep_order(self):
        key = self._joint_key()
        if key is not None:
            self.planning.keep_order(key[0], self.data["beams"][key[0]]["joints"][key[2]])

    def on_operation_picked(self, _):
        """A toolpath is opened, or closed: a click then changes what it mills, or picks for a new one."""
        planned = self.planned()
        if self.plan.current is not None and planned is not None and self.plan.current < len(planned.operations):
            self.selection = (self.kind, [])
            kind, numbers = target_of(planned.operations[self.plan.current], planned)
            if numbers:
                self.on_mode(kind)
        self._draw_plan()
        self._say_picked()

    # ----------------------------------------------------------------------
    # picking in the picture
    # ----------------------------------------------------------------------

    def on_mode(self, kind):
        """What a click picks from now on."""
        self.kind = kind
        for button in self.mode_buttons.buttons():
            button.setChecked(button.kind == kind)
        if self.selection[0] != kind:
            self.selection = (kind, [])
            self._draw_picked()
        self.overlay.clear("under ")
        self._say_picked()

    def on_clear(self):
        """Nothing picked; with nothing picked, the toolpath open is closed, then the whole beam is shown."""
        if self.plan.current is not None:
            self.plan.close()
        elif self.selection[1]:
            self.selection = (self.kind, [])
            self._draw_picked()
            self._say_picked()
        elif self.picked is not None:
            self.whole_beam()

    def _chosen(self):
        """What is picked: the target of the toolpath open, else what is picked for a new one."""
        planned = self.planned()
        if planned is None:
            return self.selection
        if self.plan.current is not None and self.plan.current < len(planned.operations):
            operation = planned.operations[self.plan.current]
            if operation.get("on") == "cut" and self._joint_key() not in self.cuts and planned.place._cuts is None:
                return "cut", []
            return target_of(operation, planned)
        if self.selection[0] == "cut" and self._joint_key() not in self.cuts:
            return "cut", []
        return self.selection

    def _under(self, x, y, shift):
        """What a click there picks: ("face", "edge" or "cut", their numbers), ("joint", its number), or None."""
        width, height = self.viewer.renderer.width(), self.viewer.renderer.height()
        matrix = self.overlay.matrix
        start, way = picking.ray(matrix, x, y, width, height)
        joints, planned = self.data["beams"][self.state["tag"]]["joints"], self.planned()
        face, far = None, np.inf
        if planned is not None:
            key = self._joint_key()
            if key not in self.targets:
                self.targets[key] = picking.Target(planned.place.faces, planned.place.solid.faces)
            face, far = self.targets[key].hit(start, way)
        if planned is None or face is None:
            spot = picking.on_box(start, way, sent.size(self.shape().beam, self.state["side"]))
            if spot is None or not joints:
                return None
            nearest = min(range(len(joints)), key=lambda index: abs(joints[index]["at"] - spot[0]))
            here = self._joint_key()
            if abs(joints[nearest]["at"] - spot[0]) > 250.0 or here is not None and here[2] == nearest:
                return None
            return "joint", [nearest]
        place = planned.place
        if self.kind == "edge":
            if shift:
                return ("edge", place.around(face)) if face >= 0 else None
            edge = picking.edge_at(matrix, [points for points, _ in place.edges], x, y, width, height, start, far)
            return ("edge", place.smooth_edges(edge)) if edge is not None else None
        if face < 0:
            return None
        if self.kind == "face":
            return "face", next(group for group in place.groups(range(len(place.faces))) if face in group) if shift else [face]
        cuts = self.cuts.get(self._joint_key())
        if cuts is None:
            return None
        touching = sorted([index for index, cut in enumerate(cuts) if face in cut.faces], key=lambda index: len(cuts[index].faces))
        if not touching:
            return None
        kind, numbers = self._chosen()
        if kind == "cut" and numbers and numbers[0] in touching:
            return "cut", [touching[(touching.index(numbers[0]) + 1) % len(touching)]]
        return "cut", touching[:1]

    def on_hover(self, x, y, shift):
        """Lights up what a click would pick, and says what it is."""
        if self.data is None:
            return
        found = self._under(x, y, shift) if x is not None else None
        if found == getattr(self, "lit", None):
            return
        self.lit = found
        self.overlay.clear("under ")
        self.viewer.renderer.setCursor(Qt.PointingHandCursor if found else Qt.ArrowCursor)
        if found is None:
            text = "The BTLx cuts are being worked out..." if self.kind == "cut" and self.planned() is not None and self._joint_key() not in self.cuts and x is not None else ""
        elif found[0] == "joint":
            joint = self.data["beams"][self.state["tag"]]["joints"][found[1][0]]
            text = "Joint {}: {}. Click to plan its toolpaths.".format(joint["id"], kind_of(joint))
        else:
            for name, item in self._marks(found[0], found[1], scene.UNDER_MOUSE.rgb, 0.75):
                self.overlay.set("under " + name, item)
            text = self._describe(*found)
        self._say(hovered=text)

    def on_click(self, x, y, shift):
        """Picks what is clicked, or leaves it out again."""
        found = self._under(x, y, shift) if self.data is not None else None
        if found is None:
            return
        kind, numbers = found
        if kind == "joint":
            self.tree.setCurrentItem(self.tree.topLevelItem(numbers[0]))
            return
        chosen, before = self._chosen()
        if kind == "cut" or chosen != kind:
            left = numbers
        elif set(numbers) <= set(before):
            left = [number for number in before if number not in numbers]
        else:
            left = sorted(set(before) | set(numbers))
        if self.plan.current is not None:
            planned = self.planned()
            self.on_operation(self.plan.current, with_target(self.plan.operations[self.plan.current], planned, kind, left))
            self._draw_picked((kind, left))
        else:
            self.selection = (kind, left)
            self._draw_picked()
        self._say_picked()
        self.lit = None
        self.on_hover(x, y, shift)

    def on_new(self):
        """A new toolpath on what is picked."""
        planned = self.planned()
        if planned is not None and self.selection[1]:
            self.plan.insert(fresh_operation(planned, *self.selection))

    def _describe(self, kind, numbers):
        """What is picked, in words."""
        planned = self.planned()
        if planned is None or not numbers:
            return ""
        place = planned.place
        if kind == "cut":
            cut = self.cuts[self._joint_key()][numbers[0]]
            return "BTLx processing {}, {} face{}".format(cut.title, len(cut.faces), "" if len(cut.faces) == 1 else "s")
        if kind == "edge":
            return "Contour of {} edge{}, {:.0f} mm".format(len(numbers), "" if len(numbers) == 1 else "s", sum(place.edge_keys[number]["length"] for number in numbers))
        faces = [place.faces[number] for number in numbers]
        if len(faces) > 1:
            return "{} faces, {:.1f} cm²".format(len(faces), sum(face.area for face in faces) / 100.0)
        ways = {(0, 1): "the end of the beam", (0, -1): "the start of the beam", (1, 1): "the back", (1, -1): "the front", (2, 1): "the top", (2, -1): "the table"}
        axis = int(np.abs(faces[0].normal).argmax())
        return "{} face, {:.1f} cm², looks to {}".format("Flat" if faces[0].plane else "Curved", faces[0].area / 100.0, ways[axis, int(np.sign(faces[0].normal[axis]))])

    def _say_picked(self):
        """Says in the bar and in the panel what is picked, and what a click does."""
        planned = self.planned()
        name = dict((kind, text.lower()) for text, kind, _ in MODES)[self.kind].replace("btlx", "BTLx")
        if planned is None:
            text = "Click a joint in the picture to plan its toolpaths"
        elif self.plan.current is not None:
            text = "A click on a {} changes what toolpath {} mills".format(name, self.plan.current + 1)
        else:
            text = "Click a {} for a new toolpath".format(name)
        self.what_clicks_do.setText(text)
        words = self._describe(*self._chosen()) if self.plan.current is None else ""
        self.plan.show_picked("<b>{}</b>".format(words) if words else "Open a toolpath above, or pick a face, a contour or a BTLx cut in the picture for a new one.", bool(words))

    def _say(self, hovered=None, legend=None):
        """The words in the corner of the picture."""
        self.hovered = self.hovered if hovered is None else hovered
        self.legend = self.legend if legend is None else legend
        text = "<br>".join(part for part in (self.legend, self.hovered) if part)
        self.hint.setText(text)
        self.hint.setVisible(bool(text))
        self.hint.adjustSize()

    # ----------------------------------------------------------------------
    # the simulation, see player.Player
    # ----------------------------------------------------------------------

    def on_moment(self, tip, axis, path, kind):
        """Puts the tool where it is at a moment."""
        shown = None
        if (
            path is not None
            and self.display["tool"]
            and (self.plan.current is not None or self.player.playing or self.player.mode != FINISHED)
            and (self.player.playing or self.player.time > self.player.range[0] + 1e-6)
        ):
            number = path.tool.number
            if number not in self.tools:
                self.tools[number] = scene.tool(path.tool, scene.paler(look.INK.rgb, 0.45))
            shown = self.tools[number]
            shown.matrix = scene.tool_place(tip, axis)
            self.status("Tool {}   x {:.1f}   y {:.1f}   z {:.1f}   leaning {:.0f}° from upright".format(number, *tip, math.degrees(math.acos(max(-1.0, min(1.0, axis[2]))))))
        self.overlay.set("tool", shown)

    def on_left(self, left, mode):
        """Shows the material left in place of the finished beam; None: the finished beam."""
        self.overlay.clear("left")
        self.left = left
        for name in ("beam", "beam edges"):
            if name in self.overlay.items:
                self.overlay.items[name].visible = left is None or name == "beam edges"
        if left is None:
            self._say(legend="")
        else:
            for name, item in scene.left(left, LEAST_LEFT, LEAST_DEEP).items():
                self.overlay.set(name, item)
            more, deep = left.most
            self._say(
                legend='<b>Material left</b>: <span style="color:#c77f0a">&#9632; up to {:.1f} mm on the finished beam</span>'
                ' &nbsp; <span style="color:#d63b2f">&#9632; {}</span>'.format(
                    more, "cut up to {:.1f} mm deeper than the design".format(deep) if deep > LEAST_DEEP else "nothing cut deeper than the design"
                )
            )
        self.viewer.renderer.update()

    def on_material_failed(self, error):
        self.on_left(None, FINISHED)
        self._say(legend='<span style="color:{}">The material cannot be shown: {}</span>'.format(look.ERROR_COLOR, str(error).replace("<", "&lt;")))

    # ----------------------------------------------------------------------
    # drawing
    # ----------------------------------------------------------------------

    def _marks(self, kind, numbers, color, opacity):
        """What is picked, drawn over the beam: (name, item)."""
        planned = self.planned()
        if planned is None or not numbers:
            return []
        place, found = planned.place, []
        if kind == "edge":
            points = np.concatenate([scene.pairs(place.edges[number][0]) for number in numbers])
            return [("edges", scene.lines(points, look.MAGENTA.rgb if opacity > 0.8 else scene.paler(look.MAGENTA.rgb, 0.35), width=6.0, hidden=0.4, lift=9.0))]
        faces = [place.faces[number] for number in numbers] if kind == "face" else []
        if kind == "cut":
            cut = self.cuts.get(self._joint_key(), place._cuts or [])[numbers[0]]
            faces = [place.faces[number] for number in cut.faces]
            points, normals, triangles = scene.faces(cut.solid.faces)
            found.append(("volume", scene.solid(points, normals, triangles, scene.paler(look.MAGENTA.rgb, 0.35), opacity=0.22)))
            found.append(
                (
                    "volume edges",
                    scene.lines(np.concatenate([scene.pairs(points) for face in cut.solid.faces for _, points in face.edges]), look.MAGENTA.rgb, width=1.6, hidden=0.4, lift=2.0),
                )
            )
        if faces:
            points, normals, triangles = scene.faces(faces)
            found.append(("faces", scene.solid(points, normals, triangles, color, opacity=opacity, lift=3.0)))
            found.append(
                (
                    "face edges",
                    scene.lines(np.concatenate([scene.pairs(points) for face in faces for _, points in face.edges]), scene.PICKED.rgb, width=3.2, hidden=0.25, lift=5.0),
                )
            )
        return found

    def _draw_picked(self, chosen=None):
        """Lights up what is picked."""
        self.overlay.clear("picked ")
        for name, item in self._marks(*(chosen or self._chosen()), scene.PICKED.rgb, 0.82):
            self.overlay.set("picked " + name, item)

    def _draw_plan(self, always=False):
        """Draws the toolpaths of what is shown, and hands them to the simulation. While they are being worked out again, the
        ones before stay."""
        wanted = self._wanted()
        joints = [self.known.get(key) for key in wanted]
        joints = [joint for joint in joints if joint is not None and not isinstance(joint, str)]
        if self.shown_paths is not None and self.shown_paths[0] == wanted and wanted and not joints:
            return
        current = self.plan.current if self.picked is not None else None
        state = (wanted, tuple(id(result) for joint in joints for result in joint.results), current)
        if state != self.shown_paths or always:
            self.shown_paths = state
            self.overlay.clear("path")
            for number, joint in enumerate(joints):
                colors = self._colors(joint)
                for index, (operation, result) in enumerate(zip(joint.operations, joint.results)):
                    if not isinstance(result, plans.Toolpath):
                        continue
                    chosen = index == current
                    if not chosen and current is not None and not self.display["others"]:
                        continue
                    items = scene.toolpath(result, colors[operation["tool"]], chosen)
                    if chosen and self.display["planes"]:
                        items += scene.planes(result, self.display["every"])
                    for part, item in enumerate(items):
                        self.overlay.set("path {} {} {}".format(number, index, part), item)
        self._draw_picked()
        paths = [result for joint in joints for result in joint.paths]
        focus = None
        if current is not None and joints and current < len(joints[0].results) and isinstance(joints[0].results[current], plans.Toolpath):
            focus = joints[0].paths.index(joints[0].results[current])
        self.player.set((tuple(wanted), tuple(id(path) for path in paths)), paths, [joint.place for joint in joints], sent.size(self.shape().beam, self.state["side"]), focus)

    def draw(self):
        """Draws what is shown."""
        started = time.perf_counter()
        self._ask()
        self._show_plan()
        problem = self._draw_beam()
        self._draw_plan()
        shape = self.shape()
        self._report(self.data["beams"][self.state["tag"]], shape, sent.size(shape.beam, self.state["side"]), problem, time.perf_counter() - started)

    def _draw_beam(self):
        """Draws the beam as it lies on the machine, if it is another one now; gives what went wrong, or None."""
        beam, side = self.data["beams"][self.state["tag"]], self.state["side"]
        own_cut = self.picked[1] if self.picked is not None and self.picked[0] == "cut" and self._picked_joint() is None else None
        key = (self.state["tag"], side, self.display["blank"], self.display["labels"], own_cut)
        if key == self.drawn:
            return None
        self.drawn = key
        self.overlay.clear("beam")
        self.overlay.clear("own cut")
        problem, solid, removed = None, None, []
        try:
            shape = self.shape()
            solid = shape.drawing
            removed = shape.removed(own_cut, None) if own_cut is not None else []
        except Exception as error:  # e.g. a STEP file still on its way: the rest is shown
            problem, self.drawn = error, None
        size = sent.size(shape.beam, side)
        turn = sent.lying(shape.beam, side)
        corners = [[x, y, z] for x in (0.0, size[0]) for y in (0.0, size[1]) for z in (0.0, size[2])]
        points, colors, triangles = look.shadow([corners], 1.5 * max(size[1:]), 0.0)
        self.overlay.set("ground", Item(points, colors, triangles, ground=True))
        # the axes start at the machine's origin, the beam's bottom corner
        tags, reach = [], 1.2 * max(size[1:])
        for name, way, color in AXES:
            self.overlay.set("axis " + name, scene.lines([(0, 0, 0), [reach * value for value in way]], color.rgb, width=6.0, lift=8.0))
            tags.append((self._label(name, [1.15 * reach * value for value in way], color, 24), dict(name="label " + name)))
        for number, piece in enumerate(removed):
            piece = self._turned(piece, turn)
            self.overlay.set("own cut {}".format(number), Item(*piece.faces, opacity=0.6))
        if solid is not None:
            lying = self._turned(solid, turn)
            points, colors, triangles = lying.faces
            self.overlay.set("beam", Item(points, colors, triangles))
            self.overlay.set("beam edges", Item(lying.lines[0][np.asarray(lying.lines[2]).ravel()], lying.lines[1][np.asarray(lying.lines[2]).ravel()], width=1.8, lift=1.5))
            self.overlay.items["beam"].visible = self.player.mode == FINISHED or getattr(self, "left", None) is None
        edges = [(a, b) for i, a in enumerate(corners) for b in corners[i + 1 :] if sum(p != q for p, q in zip(a, b)) == 1]
        self.overlay.set("blank", scene.dashed(edges, look.HIDDEN_INK.rgb, width=1.0) if self.display["blank"] else None)
        if self.display["labels"]:
            for joint in beam["joints"]:
                tags.append((self._label(joint["with"], (joint["at"], size[1] / 2.0, size[2] * 1.35), look.NUMBER_COLOR, 24), dict(name="with " + joint["with"])))
        self._show(tags)
        return problem

    @staticmethod
    def _turned(drawing, turn):
        """The drawing moved by a transformation, and shaded for how it then lies."""
        matrix = np.array(turn.matrix, dtype=float)

        def move(points):
            return points.dot(matrix[:3, :3].T) + matrix[:3, 3]

        vertices, _, triangles = drawing.faces
        moved, normals = move(vertices), drawing.normals.dot(matrix[:3, :3].T)
        positions, colors, pairs = drawing.lines
        return look.Drawing(faces=(moved, look.clay_colors(moved, normals, drawing.tint), triangles), lines=(move(positions), colors, pairs))

    @staticmethod
    def _label(text, position, color, height):
        return look.Tag(text, Point(*position), color=color, height=height, font=look.NUMBER_FONT)

    def _show(self, items):
        """Puts the items into the scene in place of those shown, as the joint designer does."""
        scene, running = self.viewer.scene, self.viewer.running
        self.viewer.running = False  # without rebuilding the GPU buffers for each of them
        try:
            for obj in self.objects:
                scene.remove(obj)
            self.objects = [scene.add(item, **kwargs) for item, kwargs in items]
        finally:
            self.viewer.running = running
        if running:
            renderer = self.viewer.renderer
            renderer.rebuild_buffers()
            renderer.makeCurrent()
            for obj in self.objects:
                if isinstance(obj, look.TagObject):
                    obj.init()
            renderer.update()

    def _report(self, beam, shape, size, problem, elapsed):
        tag = self.state["tag"]
        lines = ["On the machine: DX <b>{:g}</b>, DY {:g}, DZ {:g} mm".format(*[round(value, 1) for value in size])]
        others = [name for name in sent.alike(self.data, tag) if name != tag]
        lines.append("Cut like {}".format(", ".join(others)) if others else "The only beam cut like this")
        sides = self.lies[tag]
        programs = ["<b>{}</b> with RS {} up".format(name, side) for name, side in zip(sent.programs(tag, sides), sides)]
        lines.append("{}: {}".format("Program" if len(sides) == 1 else "Programs", ", ".join(programs)))
        if size[0] > sent.LONGEST:
            lines.append('<span style="color:{}">Longer than the machine takes ({:g} mm, to be checked)</span>'.format(look.ERROR_COLOR, sent.LONGEST))
        for text in shape.data["problems"] + ([problem] if problem is not None else []):
            lines.append('<span style="color:{}">{}</span>'.format(look.ERROR_COLOR, str(text).replace("<", "&lt;")))
        self.info.text = "<br>".join(lines)
        self.status("{}, RS {} up  |  drawn in {:.0f} ms".format(tag, self.state["side"], elapsed * 1000))

    def status(self, text):
        label = self.viewer.ui.statusbar.widget.findChild(look.QLabel)
        if label is not None:
            label.setText(text)

    def forward(self):
        """Brings the planner's window to the front."""
        window = self.viewer.ui.window.widget
        window.setWindowState(window.windowState() & ~Qt.WindowMinimized)
        window.raise_()
        window.activateWindow()


def main():
    parser = argparse.ArgumentParser(description="Plan the toolpaths of the beams Grasshopper sent.")
    parser.add_argument("folder", help="the folder with beams.json")
    parser.add_argument("--return-to", type=int, help="the process id of the Rhino whose Grasshopper window 'Back to Grasshopper' brings forward")
    parser.add_argument("--beam", help="the tag of the beam to start with")
    parser.add_argument("--picture", help="for the tests: saves a picture of the window to this file and closes")
    parser.add_argument("--pick", help="for the tests: a joint and a cut of it to pick, e.g. 1 or 1.2")
    parser.add_argument("--operation", type=int, help="for the tests: a toolpath of the joint's plan to open")
    parser.add_argument("--show", help="for the tests: the beam as finished, now, after, all or alone")
    parser.add_argument("--moment", type=float, help="for the tests: how far the simulation is, 0 to 1")
    arguments = parser.parse_args()
    viewer = look.make_viewer()
    viewer.ui.window.title = "Toolpath Planner"
    room = look.QApplication.primaryScreen().availableGeometry()
    viewer.ui.window.widget.resize(min(1840, room.width()), min(1000, room.height() - 40))
    planner = ToolpathPlanner(viewer, arguments.folder, return_to=arguments.return_to, tag=arguments.beam)
    if arguments.picture:  # beside the screen, leaving the window in use in front
        viewer.ui.window.widget.setAttribute(Qt.WA_ShowWithoutActivating)
        QTimer.singleShot(0, lambda: viewer.ui.window.widget.move(-6000, 0))
        QTimer.singleShot(1500, lambda: _picture(planner, arguments))
    viewer.show()


def _picture(planner, arguments):
    if arguments.pick:
        numbers = [int(number) - 1 for number in arguments.pick.split(".")]
        item = planner.tree.topLevelItem(numbers[0])
        planner.tree.setCurrentItem(item.child(numbers[1]) if len(numbers) > 1 else item)

    def save(opened=[]):
        if planner.busy or planner.player.busy:
            QTimer.singleShot(100, save)
            return
        if not opened:
            opened.append(True)
            if arguments.operation:
                planner.plan.open(arguments.operation - 1)
            if arguments.moment is not None:
                first, last = planner.player.range
                planner.player.seek(first + (last - first) * arguments.moment)
            if arguments.show:
                planner.player.set_mode(arguments.show)
            QTimer.singleShot(500, save)
            return
        planner.viewer.ui.window.widget.grab().save(arguments.picture)
        look.QApplication.quit()

    QTimer.singleShot(1200, save)


if __name__ == "__main__":
    main()
