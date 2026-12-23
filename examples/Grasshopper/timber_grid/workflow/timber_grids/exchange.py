"""The files the Grasshopper definition and the joint explorer exchange, in one folder, each with one writer::

    families.json  Grasshopper   the joint families: the joint types to choose from, beam sizes, joints
    designs.json   explorer      the design of each family, and what differs in single joints

Every file is JSON with a ``"schema"`` naming its kind and version; their contents are described in the joint explorer
(examples/model/0014_joint_explorer.py). A file is replaced in one go, so that a program watching it never reads half of
it, and only when its text changes, so that it is not woken for nothing.

"""

import io
import json
import os
import time

SCHEMAS = {
    "families": "joint_families/1",
    "designs": "joint_designs/1",
}
FILE_NAMES = {kind: kind + ".json" for kind in SCHEMAS}


class ExchangeError(Exception):
    """A file of the exchange folder that cannot be read: not JSON, or of another kind or version."""


def path_of(folder, kind):
    """The path of the file of a kind ("families" or "designs") in the exchange folder."""
    return os.path.join(folder, FILE_NAMES[kind])


def text_of(kind, data, compact=False):
    """The text of a file of a kind holding the data, with the schema first."""
    payload = {"schema": SCHEMAS[kind]}
    payload.update((key, value) for key, value in data.items() if key != "schema")
    if compact:
        return json.dumps(payload, separators=(",", ":"))
    return json.dumps(payload, indent=1)


def write_text(path, text):
    """Writes the text to the file unless it holds it already, replacing it in one go. True if it wrote."""
    try:
        with io.open(path, "r", encoding="utf-8") as stream:
            if stream.read() == text:
                return False
    except (IOError, OSError):
        pass
    folder = os.path.dirname(os.path.abspath(path))
    if not os.path.isdir(folder):
        os.makedirs(folder)
    temporary = path + ".writing"
    with io.open(temporary, "w", encoding="utf-8") as stream:
        stream.write(text)
    replace(temporary, path)
    return True


def replace(source, target, tries=50, wait=0.1):
    """Moves `source` onto `target`, trying again for a few seconds while Windows refuses because another program
    (Grasshopper, the explorer) is reading `target` just then."""
    for attempt in range(tries):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == tries - 1:
                raise
            time.sleep(wait)


def write(folder, kind, data, compact=False):
    """Writes the data as the file of a kind in the exchange folder, if it changed. True if it wrote."""
    return write_text(path_of(folder, kind), text_of(kind, data, compact))


def read(folder, kind, default=None):
    """The data of the file of a kind in the exchange folder, or `default` if there is no such file.

    Raises
    ------
    ExchangeError
        If the file is not JSON, or holds another kind or version.

    """
    path = path_of(folder, kind)
    try:
        with io.open(path, "r", encoding="utf-8") as stream:
            text = stream.read()
    except (IOError, OSError):
        return default
    try:
        data = json.loads(text)
    except ValueError as error:
        raise ExchangeError("{} is not JSON: {}".format(path, error))
    schema = data.get("schema") if isinstance(data, dict) else None
    if schema != SCHEMAS[kind]:
        raise ExchangeError("{} holds {}, not {}.".format(path, schema or "no schema", SCHEMAS[kind]))
    return data


def stamp(folder, kind):
    """When the file of a kind last changed and its size, to tell whether it changed since; None if there is none."""
    try:
        status = os.stat(path_of(folder, kind))
    except OSError:
        return None
    return "{}:{}".format(status.st_mtime_ns, status.st_size)


def joint_parameters(designs, family, joint_id):
    """The parameters of a joint from designs.json's data: those of its family, then its own overrides."""
    parameters = {}
    if designs:
        parameters.update(designs.get("families", {}).get(family, {}))
        parameters.update(designs.get("joints", {}).get(joint_id, {}))
    parameters.pop("section_name", None)
    parameters.pop("joint", None)  # the family's joint type
    return parameters
