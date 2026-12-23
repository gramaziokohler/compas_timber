"""The toolpath plan of a joint, beside the picture: its toolpaths, and all settings of the one that is open."""

import milling
import plans
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtGui import QIcon
from PySide6.QtGui import QPixmap
from PySide6.QtGui import QStandardItem
from PySide6.QtGui import QStandardItemModel
from PySide6.QtWidgets import QAbstractItemView
from PySide6.QtWidgets import QCheckBox
from PySide6.QtWidgets import QComboBox
from PySide6.QtWidgets import QDockWidget
from PySide6.QtWidgets import QDoubleSpinBox
from PySide6.QtWidgets import QFormLayout
from PySide6.QtWidgets import QFrame
from PySide6.QtWidgets import QHBoxLayout
from PySide6.QtWidgets import QHeaderView
from PySide6.QtWidgets import QLabel
from PySide6.QtWidgets import QMenu
from PySide6.QtWidgets import QPushButton
from PySide6.QtWidgets import QScrollArea
from PySide6.QtWidgets import QTableView
from PySide6.QtWidgets import QTableWidget
from PySide6.QtWidgets import QTableWidgetItem
from PySide6.QtWidgets import QToolButton
from PySide6.QtWidgets import QVBoxLayout
from PySide6.QtWidgets import QWidget

ON_FACES = (("The faces picked", "faces"), ("Everything above the face, level", "level"), ("Everything above the face's plane", "plane"))
ON_CUT = (("All it takes out, layer by layer", "volume"), ("The faces it leaves", "faces"))
BESIDE = (("Beside the part", "free"), ("On the other side", "other"), ("With its middle on the contour", "on"))
SIDES = (("Top", "top"), ("Front", "front"), ("Back", "back"), ("Start of the beam", "start"), ("End of the beam", "end"))
AXES = (("Straight from that side", "side"), ("Square to the face", "face"), ("Along the walls", "walls"))
STEP_WAYS = (("Towards the tool's side", "side"), ("Square to the face", "face"))
LEADS = (
    ("Straight, along the tool", "straight"),
    ("Spiral", "spiral"),
    ("Ramp, along the toolpath", "ramp"),
    ("Line, straight on", "line"),
    ("From the side", "side"),
    ("Arc", "arc"),
)
LEADS_OUT = tuple((text.replace("From the side", "To the side"), value) for text, value in LEADS)
STRATEGIES = {
    milling.SPIRAL: "Spiral",
    milling.PARALLEL_X: "Parallel, along the beam (X)",
    milling.PARALLEL_Y: "Parallel, across the beam (Y)",
    milling.CONTOUR: "Contour",
    milling.TWEEN: "Tween contour",
}


# ----------------------------------------------------------------------------------------------------------------------
# which settings there are, and when they mean something
# ----------------------------------------------------------------------------------------------------------------------


def _always(operation, tool):
    return True


def _rows(operation, tool):
    return operation["strategy"] != milling.CONTOUR and operation["on"] != "middle"


def _contour(operation, tool):
    return operation["strategy"] == milling.CONTOUR


def _above(operation, tool):
    return operation["on"] in ("level", "plane", "middle", "contour") or operation["on"] == "cut" and operation["part"] == "volume"


def _section(operation, tool):
    return operation["on"] in ("level", "plane", "middle")


def _ball(operation, tool):
    return tool is not None and tool.ball and plans._on_faces(operation)


def _layers(operation, tool):
    return bool(operation["steps"] and operation["steps"] > 1 or operation["step_depth"])


def _spiral(operation, tool):
    return operation["strategy"] == milling.SPIRAL


def _lead(which, *kinds):
    return lambda operation, tool: operation[which] in kinds


# a number: key, label, what it does, shown when, lowest, highest, step, decimals, unit, and, if it is also given in tool
# diameters or as a share of one, that unit
NUMBERS = {
    "Tool": (
        ("feed", "Feed", "How fast the tool goes while it mills; auto: the tool's own", _always, 0.0, 20000.0, 100.0, 0, " mm/min", None),
        ("speed", "Speed", "How fast the tool turns; auto: the tool's own", _always, 0.0, 30000.0, 500.0, 0, " 1/min", None),
    ),
    "Machining": (
        ("stepover", "Stepover", "How far apart the rows are; auto: a third of the diameter", _rows, 0.0, 200.0, 0.5, 2, " mm", "%"),
        ("tolerance", "Tolerance", "How much deeper into the walls the tool goes, so that the joint fits; below 0 it leaves as much", _always, -50.0, 50.0, 0.1, 2, " mm", None),
        ("steps", "Stepdowns", "How many layers, one above the other; auto: from the stepdown depth", _always, 0.0, 50.0, 1.0, 0, "", None),
        ("step_depth", "Stepdown depth", "How deep each layer goes; auto: from their number, or all at once", _always, 0.0, 200.0, 1.0, 2, " mm", None),
        (
            "tolerance_top",
            "Tolerance at the top",
            "In the uppermost layer, changing evenly down to the tolerance in the lowest: slightly V-shaped walls",
            _layers,
            -50.1,
            50.0,
            0.1,
            2,
            " mm",
            None,
        ),
        ("above", "Leave above it", "How much is left above what is picked; below 0 it goes deeper", _above, -200.0, 200.0, 0.5, 2, " mm", None),
    ),
    "Extension": (
        ("extend", "At the start", "How much longer each row is, out of the beam, at its start: a wall stops it", _always, 0.0, 500.0, 5.0, 1, " mm", "x"),
        ("extend_end", "At the end", "The same at its end", _always, -1.0, 500.0, 5.0, 1, " mm", "x"),
    ),
    "Lead in": (
        ("entry_length", "Length", "How long the way in is; of a spiral, how high", _lead("entry", "spiral", "ramp", "line", "side"), 0.0, 300.0, 1.0, 1, " mm", None),
        ("entry_radius", "Radius", "", _lead("entry", "spiral", "arc"), 0.1, 300.0, 1.0, 1, " mm", None),
        ("entry_pitch", "Down", "How far down a spiral goes in a turn, or a ramp from its start to its end", _lead("entry", "spiral", "ramp"), 0.1, 200.0, 0.5, 1, " mm", None),
        (
            "entry_feed",
            "Feed in and out",
            "How fast the tool goes on the way in and out; auto: as while it mills",
            _lead("entry", "spiral", "ramp", "line", "side", "arc"),
            0.0,
            20000.0,
            100.0,
            0,
            " mm/min",
            None,
        ),
    ),
    "Lead out": (
        ("exit_length", "Length", "How long the way out is; of a spiral, how high", _lead("exit", "spiral", "ramp", "line", "side"), 0.0, 300.0, 1.0, 1, " mm", None),
        ("exit_radius", "Radius", "", _lead("exit", "spiral", "arc"), 0.1, 300.0, 1.0, 1, " mm", None),
        ("exit_pitch", "Up", "How far up a spiral goes in a turn, or a ramp from its start to its end", _lead("exit", "spiral", "ramp"), 0.1, 200.0, 0.5, 1, " mm", None),
    ),
    "Retract": (
        ("retract", "Retract distance", "How far off the beam the tool starts and ends", _always, 0.0, 500.0, 1.0, 1, " mm", None),
        ("travel", "Retract speed", "How fast it goes to and from there", _always, 100.0, 60000.0, 500.0, 0, " mm/min", None),
    ),
    "Direction": (
        ("lean", "Lean from the wall", "How far the tool leans away from the wall it follows: the angle of the V tool", _contour, -80.0, 80.0, 1.0, 1, "°", None),
        ("deeper", "Further along the tool", "How much deeper the tool goes along its own direction, to overlap with the other side", _always, -200.0, 200.0, 1.0, 2, " mm", None),
    ),
    "Finish": (
        ("round", "Round the edges", "The radius of the edges at the rows' ends, as round as the corners of the beam this one goes into", _ball, 0.0, 50.0, 1.0, 1, " mm", None),
        ("shank", "Clear shank", "The length of the shank above the ball that is kept clear of the part too", _ball, 0.0, 200.0, 5.0, 1, " mm", None),
        ("spacing", "Between planes", "How far apart the planes along a row are; auto: a fifth of the diameter", _always, 0.0, 100.0, 0.5, 2, " mm", None),
    ),
}
CHECKS = {
    "Machining": (
        ("flip_order", "The other end first", "The last row first; a spiral then starts outside", _rows),
        ("flip_way", "The other way round", "Turns the direction of milling over: climb or conventional", _always),
        ("apart", "Each wall on its own", "For a cutter wider than the slot: it goes along each wall as if the others were not there", _contour),
        ("through", "Leave closed pockets", "Mills only what is open straight across the beam", _section),
        ("stay_down", "Stay down between rows", "Goes from row to row without lifting the tool, where nothing is in the way", _rows),
    ),
    "Lead in": (("entry_other", "From the other side", "Or, of a spiral, turning the other way round", _lead("entry", "spiral", "side", "arc")),),
    "Lead out": (("exit_other", "To the other side", "Or, of a spiral, turning the other way round", _lead("exit", "spiral", "side", "arc")),),
    "Finish": (("ball", "Keep the tool clear of the part", "Moves the tool just as far as it needs to only touch the part, where it would cut into it", _always),),
}
AUTO = {
    "stepover": "auto",
    "steps": "auto",
    "step_depth": "auto",
    "spacing": "auto",
    "feed": "auto",
    "speed": "auto",
    "entry_feed": "as milling",
    "extend_end": "as at the start",
    "tolerance_top": "the same",
}
OF_THE_TOOL = ("feed", "speed", "stepover", "spacing")  # chosen for one tool: not kept for another


def where_text(operation):
    """What an operation mills, from where, in a few words."""
    count, edges = len(operation["faces"]), len(operation["edges"])
    on = operation["on"]
    if on == "cut":
        cut = operation["cut"] or {}
        text = cut.get("name") or cut.get("type") or "no cut"
    elif on == "contour":
        text = "contour ({} edge{})".format(edges, "" if edges == 1 else "s")
    else:
        text = {"faces": "{} face{}".format(count, "" if count == 1 else "s"), "level": "down to a face", "plane": "a face's plane", "middle": "the middle"}[on]
    side = dict((value, words.lower().split(" of")[0]) for words, value in SIDES)
    from_text = side[operation["side"]]
    opposite = plans.OPPOSITE[operation["side"]]
    if operation["both"] and opposite:
        from_text += " + " + side[opposite]
    return "{}, {}".format(text, from_text)


class Section(QWidget):
    """A part of the panel that folds up under its title, with a form in it."""

    def __init__(self, title, is_open=True):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        self.button = QToolButton()
        self.button.setText(title)
        self.button.setCheckable(True)
        self.button.setChecked(is_open)
        self.button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.button.setStyleSheet("QToolButton { border: none; font-weight: bold; padding: 3px 0px; }")
        self.button.setArrowType(Qt.DownArrow if is_open else Qt.RightArrow)
        self.button.toggled.connect(self._fold)
        layout.addWidget(self.button)
        self.body = QWidget()
        self.form = QFormLayout(self.body)
        self.form.setContentsMargins(10, 0, 0, 2)
        self.form.setVerticalSpacing(4)
        self.body.setVisible(is_open)
        layout.addWidget(self.body)

    def _fold(self, is_open):
        self.button.setArrowType(Qt.DownArrow if is_open else Qt.RightArrow)
        self.body.setVisible(is_open)


class Number(QWidget):
    """A number, and the same beside it in tool diameters ("x") or as a share of one ("%")."""

    def __init__(self, key, tip, low, high, step, decimals, unit, relative, changed):
        super().__init__()
        self.key, self.relative, self.changed, self.diameter, self.filling = key, relative, changed, 1.0, False
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.box = self._box(low, high, step, decimals, unit, tip)
        self.box.valueChanged.connect(self._own)
        row.addWidget(self.box, 3)
        self.other = None
        if relative:
            self.other = self._box(0.0, 1000.0, 5.0 if relative == "%" else 0.1, 0 if relative == "%" else 2, " % Ø" if relative == "%" else " x Ø", "The same in tool diameters")
            self.other.valueChanged.connect(self._share)
            row.addWidget(self.other, 2)

    @staticmethod
    def _box(low, high, step, decimals, unit, tip):
        box = QDoubleSpinBox()
        box.setRange(low, high)
        box.setSingleStep(step)
        box.setDecimals(decimals)
        box.setSuffix(unit)
        box.setKeyboardTracking(False)
        box.setMinimumWidth(70)
        box.setToolTip(tip)
        box.setFocusPolicy(Qt.StrongFocus)  # not changed by scrolling past
        box.wheelEvent = lambda event: event.ignore()
        return box

    @property
    def _factor(self):
        return self.diameter / (100.0 if self.relative == "%" else 1.0)

    def show_value(self, value, diameter, auto=None):
        """Shows a value; None as `auto`, at the box's lowest."""
        self.filling = True
        try:
            self.diameter = diameter or 1.0
            if auto:
                self.box.setSpecialValueText(auto[0])
            self.box.setValue(self.box.minimum() if value is None else value)
            if self.other is not None:
                self.other.setValue(max(0.0, (auto[1] if value is None and auto else value) or 0.0) / self._factor)
        finally:
            self.filling = False

    def _own(self, value):
        if not self.filling:
            self.changed(self.key, None if self.key in AUTO and value <= self.box.minimum() + 1e-9 else value)

    def _share(self, value):
        if not self.filling:
            self.changed(self.key, round(value * self._factor, 3))


class PlanDock(object):
    """The panel. `owner` is the planner: it is told of every change through `on_operation(number, operation)`,
    `on_operations(operations, current)`, `on_operation_picked(number)`, `on_new()`, `on_clear()`, `on_own(own)`,
    `on_recipe(name)`, `on_keep_order()`, `on_undo()` and `on_redo()`, and asked `keeps_order()`."""

    def __init__(self, window, tools, owner):
        self.tools, self.owner = tools, owner
        self.operations, self.results, self.current, self.filling = [], [], None, False
        self.dock = QDockWidget("Toolpaths", window)
        self.dock.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable)
        body = QWidget()
        self.layout = QVBoxLayout(body)
        self.layout.setContentsMargins(8, 6, 8, 8)
        self.layout.setSpacing(4)
        self.title = self._text(self.layout, "", "font-weight: bold; font-size: 13px;")
        self.about = self._text(self.layout, "", "font-size: 11px;")
        self.own = QCheckBox("A plan of its own for this joint")
        self.own.setToolTip("Changes then hold for this joint of this beam only, not for all joints of its kind")
        self.own.toggled.connect(lambda value: None if self.filling else self.owner.on_own(value))
        self.layout.addWidget(self.own)
        self._build_table()
        self._build_suggestion()
        self._build_buttons()
        self.picked = QWidget()  # what is picked in the picture, for a new toolpath
        row = QHBoxLayout(self.picked)
        row.setContentsMargins(0, 2, 0, 2)
        self.picked_text = QLabel()
        self.picked_text.setWordWrap(True)
        row.addWidget(self.picked_text, 1)
        self.new_button = self._button("New toolpath on it", "Adds a toolpath that mills what is picked, and opens its settings", self.owner.on_new)
        row.addWidget(self.new_button)
        row.addWidget(self._button("Clear", "Picks nothing (Esc)", self.owner.on_clear))
        self.layout.addWidget(self.picked)
        self.result = self._text(self.layout, "", "padding: 2px 0px;")
        self._build_settings()
        self.layout.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(body)
        scroll.setMinimumWidth(372)
        self.dock.setWidget(scroll)
        window.addDockWidget(Qt.RightDockWidgetArea, self.dock)
        window.resizeDocks([self.dock], [372], Qt.Horizontal)
        self.show(None)

    @staticmethod
    def _text(layout, text, style):
        label = QLabel(text)
        label.setWordWrap(True)
        label.setTextFormat(Qt.RichText)
        label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        label.setStyleSheet(style)
        layout.addWidget(label)
        return label

    @staticmethod
    def _button(text, tip, action):
        button = QPushButton(text)
        button.setToolTip(tip)
        button.setMinimumWidth(24)
        button.setStyleSheet("QPushButton { padding: 4px 5px; }")
        button.setFocusPolicy(Qt.NoFocus)
        button.clicked.connect(lambda _=False: action())
        return button

    def _build_table(self):
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(("Tool", "Machining", "Mills", "Min"))
        self.table.verticalHeader().setDefaultSectionSize(22)
        self.table.verticalHeader().setFixedWidth(22)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.currentCellChanged.connect(lambda row, *_: self._pick(row))
        self.table.itemChanged.connect(self._switch)
        self.layout.addWidget(self.table)

    def _build_suggestion(self):
        """Suggests the roughing first where a dovetail cutter comes before it; the order stays as it is set."""
        self.better = None
        self.suggestion = QFrame()
        self.suggestion.setObjectName("suggestion")
        self.suggestion.setStyleSheet("#suggestion { background: rgba(224, 168, 58, 45); border: 1px solid #e0a83a; border-radius: 4px; }")
        column = QVBoxLayout(self.suggestion)
        column.setContentsMargins(8, 6, 8, 6)
        column.setSpacing(4)
        self.suggestion_text = QLabel()
        self.suggestion_text.setWordWrap(True)
        column.addWidget(self.suggestion_text)
        row = QHBoxLayout()
        self.better_button = self._button(
            "Roughing first", "Puts the roughing at the top of the list, also on the cuts that the dovetail cutter finishes (Undo brings your plan back)", self._take_better
        )
        self.keep_button = self._button("Keep my order", "Leaves the list as it is, and does not ask again for this order: the .hop files follow it", self._keep_order)
        for button in (self.better_button, self.keep_button):
            button.setStyleSheet("QPushButton { padding: 4px 10px; border: 1px solid #e0a83a; }")
        row.addWidget(self.better_button)
        row.addWidget(self.keep_button)
        row.addStretch(1)
        column.addLayout(row)
        self.layout.addWidget(self.suggestion)

    def _build_buttons(self):
        self.buttons = QWidget()
        row = QHBoxLayout(self.buttons)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        for text, tip, action in (
            ("New", "Closes the toolpath that is open: then pick faces, a contour or a BTLx cut in the picture for a new one", self.close),
            ("Copy", "Adds a copy of this toolpath", self._copy),
            ("\u25b2", "Earlier", lambda: self._move(-1)),
            ("\u25bc", "Later", lambda: self._move(1)),
            ("Delete", "Takes this toolpath out", self._remove),
            ("\u21b6", "Undo: takes the last change back (Ctrl+Z)", self.owner.on_undo),
            ("\u21b7", "Redo: makes it again (Ctrl+Y)", self.owner.on_redo),
        ):
            row.addWidget(self._button(text, tip, action))
        recipes = QPushButton("Plan")
        recipes.setToolTip("Replaces all toolpaths of this plan (Undo brings them back)")
        recipes.setFocusPolicy(Qt.NoFocus)
        recipes.setStyleSheet("QPushButton { padding: 4px 8px; }")
        menu = QMenu(recipes)
        for text, name in (("Follow the BTLx processings", "btlx"), ("The recipe for its kind", "usual"), ("Empty", "empty")):
            menu.addAction(text).triggered.connect(lambda _=False, name=name: self.owner.on_recipe(name))
        recipes.setMenu(menu)
        self.recipes = recipes
        row.addWidget(recipes)
        self.layout.addWidget(self.buttons)

    # ----------------------------------------------------------------------
    # the settings
    # ----------------------------------------------------------------------

    def _build_settings(self):
        self.settings = QWidget()
        layout = QVBoxLayout(self.settings)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)
        self.fields, self.homes = {}, {}
        sections = {}
        for name, title, is_open in (
            ("Target", "What it mills", True),
            ("Tool", "Tool", True),
            ("Machining", "Machining", True),
            ("Extension", "Longer, out of the beam", True),
            ("Lead in", "Lead in", True),
            ("Lead out", "Lead out", True),
            ("Direction", "Direction of the tool", False),
            ("Finish", "Planes and clearance", False),
            ("Retract", "Retract", False),
        ):
            sections[name] = Section(title, is_open)
            layout.addWidget(sections[name])
        self.sections = sections
        target = sections["Target"]
        self.target = QLabel()
        self.target.setWordWrap(True)
        target.form.addRow(self.target)
        self._combo(target, "on", "Mills", ON_FACES, "The faces themselves, or all the wood above them")
        self._combo(target, "part", "Mills", ON_CUT, "What the BTLx processing takes out of the beam, or the faces of the joint that it leaves")
        self._combo(target, "beside", "The tool goes", BESIDE, "On which side of the contour")
        self._combo(target, "side", "Reached from", SIDES, "The side of the beam, as it lies here, the tool comes from")
        self._check(target, "both", "and from the opposite side, mirrored", "")
        tool = sections["Tool"]
        self._tool_field(tool)
        self.tool_about = QLabel()
        self.tool_about.setWordWrap(True)
        self.tool_about.setStyleSheet("font-size: 11px;")
        tool.form.addRow(self.tool_about)
        self._combo(sections["Machining"], "strategy", "Type", [(STRATEGIES[name], name) for name in milling.STRATEGIES], "How the tool goes over what it mills")
        self._combo(sections["Lead in"], "entry", "Type", LEADS, "How the tool gets from above the beam into the toolpath")
        self._combo(sections["Lead out"], "exit", "Type", LEADS_OUT, "How it gets out again")
        self._combo(sections["Direction"], "axis", "The tool stands", AXES, "Straight, or tilted with the face or the walls")
        for name, section in sections.items():
            for key, label, tip, _, low, high, step, decimals, unit, relative in NUMBERS.get(name, ()):
                field = Number(key, tip, low, high, step, decimals, unit, relative, self._change)
                self._add_field(section, key, label, field)
                if key == "step_depth":
                    self._combo(section, "step_way", "Layers go", STEP_WAYS, "Which way the layers lie above each other")
            for key, label, tip, _ in CHECKS.get(name, ()):
                self._check(section, key, label, tip)
        self.layout.addWidget(self.settings)

    def _add_field(self, section, key, label, field):
        self.fields[key], self.homes[key] = field, section
        section.form.addRow(label, field) if label is not None else section.form.addRow("", field)

    def _combo(self, section, key, label, items, tip):
        box = QComboBox()
        for text, value in items:
            box.addItem(text, value)
        self._tame(box, tip)
        box.currentIndexChanged.connect(lambda index, key=key, box=box: self._change(key, box.itemData(index)))
        self._add_field(section, key, label, box)

    @staticmethod
    def _tame(box, tip):
        box.setToolTip(tip)
        box.setFocusPolicy(Qt.StrongFocus)
        box.wheelEvent = lambda event: event.ignore()
        box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        box.setMinimumContentsLength(6)
        box.setMinimumWidth(80)

    def _check(self, section, key, label, tip):
        box = QCheckBox(label)
        box.setToolTip(tip)
        box.setMinimumWidth(60)  # a long text must not make the panel wider
        box.toggled.connect(lambda value, key=key: self._change(key, value))
        self._add_field(section, key, None, box)

    def _tool_field(self, section):
        """The machine's tools, in a list with their sizes."""
        box = QComboBox()
        model = QStandardItemModel(len(self.tools), 5)
        model.setHorizontalHeaderLabels(("No.", "Kind", "Ø", "Cuts", "Name"))
        for row, tool in enumerate(self.tools.values()):
            texts = (
                "{}  {} Ø {:g}".format(tool.number, tool.kind, round(tool.diameter, 2)),
                tool.kind,
                "{:g}".format(round(tool.diameter, 2)),
                "{:g}".format(tool.usable),
                " ".join(filter(None, (tool.name, tool.comment))),
            )
            for column, text in enumerate(texts):
                item = QStandardItem(text)
                item.setData(tool.number, Qt.UserRole)
                model.setItem(row, column, item)
        view = QTableView()
        view.setModel(model)
        view.verticalHeader().hide()
        view.setShowGrid(False)
        view.setSelectionBehavior(QAbstractItemView.SelectRows)
        view.setSelectionMode(QAbstractItemView.SingleSelection)
        view.verticalHeader().setDefaultSectionSize(21)
        box.setModel(model)
        box.setView(view)
        view.resizeColumnsToContents()
        view.horizontalHeader().setStretchLastSection(True)
        view.setMinimumWidth(620)
        box.setMaxVisibleItems(25)
        self._tame(box, "The tools of the machine, from its tool file")
        box.currentIndexChanged.connect(lambda index, box=box: self._change("tool", box.itemData(index)))
        self._add_field(section, "tool", "Tool", box)

    # ----------------------------------------------------------------------
    # shown
    # ----------------------------------------------------------------------

    def show(self, planned, count=0, side_of=lambda side: side, colors=None):
        """Shows the plan of a joint (planning.Joint); None: there is none to show. `side_of` tells the side of this beam
        a side of the plan is, `colors` the colour of each tool."""
        self.side_of = side_of
        self.filling = True
        try:
            for widget in (self.own, self.table, self.buttons, self.settings, self.result, self.picked):
                widget.setVisible(planned is not None)
            if planned is None:
                self.operations, self.results, self.current = [], [], None
                self._suggest(None)
                return
            self.operations = [plans.complete(operation) for operation in planned.operations]
            self.own.setChecked(planned.own)
            joint = planned.joint
            self.title.setText("{}: {}, {}".format(joint["id"], joint["type"], joint["role"]))
            self.about.setText("This plan holds for this joint of {} only.".format(planned.tag) if planned.own else "This plan holds for all {} cuts of this kind.".format(count))
            self.results = planned.results
            self.table.setRowCount(len(self.operations))
            for row, (operation, result) in enumerate(zip(self.operations, self.results)):
                seen = dict(operation, side=side_of(operation["side"]))
                minutes = "" if result is None else "!" if isinstance(result, str) else "{:.1f}{}".format(result.minutes, " !" if result.notes else "")
                for column, text in enumerate((str(operation["tool"]), operation["strategy"], where_text(seen), minutes)):
                    item = QTableWidgetItem(text)
                    if column == 0:
                        item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
                        item.setCheckState(Qt.Checked if operation["active"] else Qt.Unchecked)
                        item.setToolTip("Switched on or off")
                        if colors:
                            chip = QPixmap(10, 10)
                            chip.fill(QColor(*[int(255 * value) for value in colors[operation["tool"]]]))
                            item.setIcon(QIcon(chip))
                    if column == 3:
                        notes = [result] if isinstance(result, str) else result.notes if result is not None else []
                        item.setToolTip("\n".join(notes))
                        if notes:
                            item.setForeground(QColor(self.owner.error_color))
                    self.table.setItem(row, column, item)
            self.table.setFixedHeight(min(max(len(self.operations), 3), 9) * 22 + 34)
            self._suggest(None if self.owner.keeps_order() else plans.roughing_first(self.operations, self.tools))
            if self.current is not None:
                self.current = min(self.current, len(self.operations) - 1) if self.operations else None
            if self.table.currentRow() != (-1 if self.current is None else self.current):
                self.table.setCurrentCell(-1 if self.current is None else self.current, 0)
        finally:
            self.filling = False
        self._fill()

    def _suggest(self, better):
        self.better = better
        self.suggestion.setVisible(better is not None)
        if better is not None:
            cutter = next(operation["tool"] for operation in self.operations if operation["active"] and operation["tool"] in self.tools and self.tools[operation["tool"]].dovetail)
            more = len(better) - len(self.operations)
            self.suggestion_text.setText(
                "The {} cuts into wood that no other tool has cleared. Let the {} clear it first{}?".format(
                    cutter, better[0]["tool"], ", with {} more toolpath{}".format(more, "" if more == 1 else "s") if more else ""
                )
            )

    def say(self, title, text=""):
        """Shows a text in place of a plan."""
        self.show(None)
        self.title.setText(title)
        self.about.setText(text)

    def show_picked(self, text, ready):
        """What is picked in the picture for a new toolpath."""
        self.picked.setVisible(bool(self.table.isVisibleTo(self.table.parentWidget())) and self.current is None)
        self.picked_text.setText(text)
        self.new_button.setEnabled(ready)

    def _fill(self):
        """Puts the values of the toolpath that is open into the fields."""
        operation = self.operations[self.current] if self.current is not None else None
        self.settings.setVisible(operation is not None)
        if operation is None:
            self.result.setText("")
            return
        self.filling = True
        try:
            tool = self.tools.get(operation["tool"])
            on = operation["on"]
            shown = {
                "on": on in ("faces", "level", "plane"),
                "part": on == "cut",
                "beside": on == "contour",
                "both": plans.OPPOSITE[operation["side"]] is not None,
                "step_way": _layers(operation, tool) and on not in ("level", "plane", "middle") and not (on == "cut" and operation["part"] == "volume"),
            }
            for key in ("tool", "strategy", "on", "part", "beside", "side", "axis", "entry", "exit", "step_way"):
                value = self.side_of(operation[key]) if key == "side" else operation[key]
                index = next((row for row in range(self.fields[key].count()) if self.fields[key].itemData(row) == value), -1)
                self.fields[key].setCurrentIndex(index)
            self.fields["both"].setChecked(operation["both"])
            for name, rows in NUMBERS.items():
                for key, _, _, when, *_ in rows:
                    shown[key] = when(operation, tool)
                    self.fields[key].show_value(operation[key], tool.diameter if tool else 1.0, self._auto(key, operation, tool) if key in AUTO else None)
            for name, rows in CHECKS.items():
                for key, _, _, when in rows:
                    shown[key] = when(operation, tool)
                    self.fields[key].setChecked(operation[key])
            for key, is_shown in shown.items():
                self.homes[key].form.setRowVisible(self.fields[key], is_shown)
            self.target.setText(self._target_text(operation))
            self.tool_about.setText(self._tool_text(tool, operation))
        finally:
            self.filling = False
        self.result.setText(self._report(self.results[self.current]))

    @staticmethod
    def _target_text(operation):
        on = operation["on"]
        if on == "middle":
            return "The upright plane in the middle of the beam. Click a face, a contour or a BTLx cut in the picture to mill that instead."
        name = {
            "contour": "{} edge{} picked".format(len(operation["edges"]), "" if len(operation["edges"]) == 1 else "s"),
            "cut": "BTLx cut: {}".format((operation["cut"] or {}).get("name") or (operation["cut"] or {}).get("type") or "none"),
        }
        text = name.get(on) or "{} face{} picked".format(len(operation["faces"]), "" if len(operation["faces"]) == 1 else "s")
        return "<b>{}</b>. Click in the picture to change it.".format(text)

    @staticmethod
    def _tool_text(tool, operation):
        if tool is None:
            return "This tool is not in the tool file."
        shape = {"V": "opens to {:g} mm over {:g} mm ({:.0f}°)".format(round(tool.widest, 1), tool.usable, tool.vee or 0.0)}.get(
            tool.kind, "cuts {:g} mm deep".format(tool.usable)
        )
        return "{}: Ø {:g} mm, {}, {:g} mm to the holder; {:g} mm/min at {:g} turns.".format(
            " ".join(filter(None, (tool.name, tool.comment))), round(tool.diameter, 2), shape, tool.length, operation["feed"] or tool.feed, operation["speed"] or tool.speed
        )

    @staticmethod
    def _auto(key, operation, tool):
        """(what a field without a value shows, the value that stands for)."""
        text = AUTO[key]
        if key == "extend_end":
            return text, operation["extend"]
        if tool is None or key not in OF_THE_TOOL:
            return text, None
        value = {"stepover": tool.diameter / 3.0, "spacing": tool.diameter / 5.0, "feed": tool.feed, "speed": tool.speed}[key]
        return "{} ({:g})".format(text, round(value, 2)), value

    def _report(self, result):
        color = self.owner.error_color
        if result is None:
            return "Switched off."
        if isinstance(result, str):
            return '<span style="color:{}">Not possible: {}.</span>'.format(color, result)
        low, high = result.tilts
        lean = "{:.0f}".format(high) if high - low < 0.5 else "{:.0f} to {:.0f}".format(low, high)
        lines = [
            "{} pass{}, {} planes, {:.1f} min; the tool leans {}° from upright.".format(
                len(result.passes), "" if len(result.passes) == 1 else "es", sum(len(run.points) for run in result.passes), result.minutes, lean
            )
        ]
        lines += ['<span style="color:{}">{}</span>'.format(color, note[:1].upper() + note[1:] + ".") for note in dict.fromkeys(result.notes)]
        return "<br>".join(lines)

    # ----------------------------------------------------------------------
    # changed
    # ----------------------------------------------------------------------

    def _pick(self, row):
        if self.filling:
            return
        self.current = row if 0 <= row < len(self.operations) else None
        self._fill()
        self.owner.on_operation_picked(self.current)

    def open(self, number):
        """Opens a toolpath's settings."""
        if self.table.currentRow() != number:
            self.table.setCurrentCell(number, 0)

    def close(self):
        """Closes the toolpath that is open: what is picked next is for a new one."""
        self.table.setCurrentCell(-1, -1)
        self.table.clearSelection()

    def _switch(self, item):
        if not self.filling and item.column() == 0:
            number, active = item.row(), item.checkState() == Qt.Checked
            self.owner.on_operation(number, dict(self.operations[number], active=active))

    def _change(self, key, value):
        if self.filling or self.current is None:
            return
        if key == "side":
            value = self.side_of(value)  # turning over twice is no turn
        if key == "steps" and value is not None:
            value = int(value)
        operation = dict(self.operations[self.current], **{key: value})
        if key == "tool":
            for name in OF_THE_TOOL:
                operation[name] = None
        self.owner.on_operation(self.current, operation)

    def _copy(self):
        if self.current is not None:
            self.insert(dict(self.operations[self.current]))

    def insert(self, operation):
        """Adds a toolpath after the one that is open, or at the end, and opens it."""
        at = len(self.operations) if self.current is None else self.current + 1
        self.owner.on_operations(self.operations[:at] + [operation] + self.operations[at:], at)

    def _take_better(self):
        if self.better is not None:
            now = None if self.current is None else self.operations[self.current]
            self.owner.on_operations(self.better, next((index for index, operation in enumerate(self.better) if operation is now), None))

    def _keep_order(self):
        self._suggest(None)
        self.owner.on_keep_order()

    def _move(self, by):
        if self.current is None or not 0 <= self.current + by < len(self.operations):
            return
        operations = list(self.operations)
        operations[self.current], operations[self.current + by] = operations[self.current + by], operations[self.current]
        self.owner.on_operations(operations, self.current + by)

    def _remove(self):
        if self.current is not None:
            left = self.operations[: self.current] + self.operations[self.current + 1 :]
            self.owner.on_operations(left, min(self.current, len(left) - 1) if left else None)
