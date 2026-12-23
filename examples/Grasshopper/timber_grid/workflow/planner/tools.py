"""The milling tools, by their ID, from the .too file which HOPS, the machine's software, exports: put yours in the exchange
folder. The recipes (plans.py) go by the IDs in example.too: 403, 390, 301 and 502."""

import configparser
import glob
import math
import os

HERE = os.path.dirname(os.path.abspath(__file__))
EXAMPLE = os.path.join(HERE, "example.too")

DOVETAIL_ANGLE, DOVETAIL_HEIGHT = 15.0, 31.0  # of the flank; the height is its MaxDepth. Not in the .too: to be checked


class Tool(object):
    """A milling tool: its size, speed and feed, and whether its end is a ball."""

    def __init__(self, number, name, comment, diameter, length, usable, speed, feed, widest=None):
        self.number, self.name, self.comment = number, name, comment
        self.diameter, self.length, self.usable = diameter, length, usable
        self.speed, self.feed = speed, feed
        self.widest = max(widest or 0.0, diameter)  # the diameter further up, of a cutter that opens [mm]

    @property
    def radius(self):
        return self.diameter / 2.0

    @property
    def ball(self):
        text = (self.name + " " + self.comment).lower().replace(" ", "")
        return "ballnose" in text or "halfsphere" in text

    @property
    def dovetail(self):
        return "dovetail" in (self.name + " " + self.comment).lower()

    @property
    def vee(self):
        """The whole angle of a V cutter [degrees]; None for the others."""
        if self.widest - self.diameter < 5.0:
            return None
        return 2.0 * math.degrees(math.atan2((self.widest - self.diameter) / 2.0, self.usable))

    @property
    def profile(self):
        """The cutting part as (height above the tip, radius), upwards."""
        if self.dovetail:
            return [
                (0.0, self.radius),
                (DOVETAIL_HEIGHT, self.radius - DOVETAIL_HEIGHT * math.tan(math.radians(DOVETAIL_ANGLE))),
                (max(self.usable, DOVETAIL_HEIGHT + 1.0), self.radius - DOVETAIL_HEIGHT * math.tan(math.radians(DOVETAIL_ANGLE))),
            ]
        return [(0.0, self.radius), (max(self.usable, self.radius), self.widest / 2.0)]

    @property
    def kind(self):
        return (
            "Ball nose"
            if self.ball
            else "Dovetail"
            if self.dovetail
            else "V"
            if self.vee
            else "Drill"
            if "drill" in self.name.lower()
            else "Saw or disc"
            if self.diameter > 90.0
            else "Flat"
        )

    def __str__(self):
        return "{} {}, {:g} mm".format(self.number, self.name, round(self.diameter, 1))


def find(folder):
    """The newest .too file in the exchange folder, else the example beside this file."""
    files = glob.glob(os.path.join(folder, "*.too"))
    return max(files, key=os.path.getmtime) if files else EXAMPLE


def read(path):
    """The tools by ID. Of several with one ID, the first spindle tool."""
    with open(path, "rb") as stream:
        raw = stream.read()
    text = raw.decode("utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else raw.decode("cp1252", errors="replace")
    file = configparser.ConfigParser(interpolation=None, strict=False)
    file.optionxform = str
    file.read_string(text)
    if not file.has_section("ToolsCount"):
        raise ValueError("{} is not a file of tools (.too)".format(os.path.basename(path)))
    found = {}
    for index in range(file.getint("ToolsCount", "Tools")):
        section = "ToolData{}".format(index)
        if not (file.has_section(section) and file.has_section(section + "CuttingEdge0")):
            continue
        tool, edge = file[section], file[section + "CuttingEdge0"]
        number = edge.getint("ID", -1)
        if number <= 0:
            continue
        entry = Tool(
            number,
            tool.get("Name", ""),
            tool.get("Comment", ""),
            2.0 * edge.getfloat("Radius"),
            edge.getfloat("Length"),
            edge.getfloat("UseableLength"),
            edge.getfloat("RotSpeed"),
            edge.getfloat("Feedrate"),
            2.0 * edge.getfloat("CollRadius", 0.0),
        )
        spindle = tool.get("ToolType", "0") == "0"
        if number not in found or (spindle and not found[number][0]):
            found[number] = (spindle, entry)
    return dict((number, found[number][1]) for number in sorted(found))
