"""Grasshopper: starts the joint explorer and the toolpath planner, windows of their own which run in compas_timber's
Python environment, not in Rhino's.

They start without Rhino's Python settings (PYTHONHOME, PYTHONPATH, its folders on PATH), which Rhino sets for itself and
its child processes inherit: with them, the other Python would load Rhino's library and stop."""

import json
import os
import subprocess

WORKFLOW = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COMPAS_TIMBER = os.path.abspath(os.path.join(WORKFLOW, "..", "..", "..", ".."))  # the repository this example is in
ENVIRONMENTS = (".venv", "venv")  # its Python environment: a folder in the repository, or the full path of another one
MISSING = "No Python environment in {}: make one there, as the README of this example says, or add yours to ENVIRONMENTS in gh_launch.py.".format(COMPAS_TIMBER)
NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW: a console program started without a console window
STILL_ACTIVE = 259


def python():
    """The python.exe of compas_timber's environment; None if there is none."""
    for name in ENVIRONMENTS:
        for path in (os.path.join(COMPAS_TIMBER, name, "Scripts", "python.exe"), os.path.join(COMPAS_TIMBER, name, "python.exe")):
            if os.path.isfile(path):
                return path
    return None


def alive(pid):
    """Whether the process `pid` still runs (Windows)."""
    import ctypes

    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return False
    code = ctypes.c_ulong()
    found = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
    kernel32.CloseHandle(handle)
    return bool(found) and code.value == STILL_ACTIVE


def environment():
    """The environment for the other Python: this one, without Rhino's Python settings."""
    variables = dict((name, value) for name, value in os.environ.items() if not name.upper().startswith("PYTHON"))
    for name in [name for name in variables if name.upper() == "PATH"]:
        variables[name] = os.pathsep.join(folder for folder in variables[name].split(os.pathsep) if ".rhinocode" not in folder.lower())
    return variables


def spawn(arguments, cwd, log):
    """Starts a program without a console window, its output to the file `log`; returns its process id."""
    with open(log, "w") as stream:
        process = subprocess.Popen(arguments, cwd=cwd, env=environment(), stdout=stream, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    return process.pid


def read_pid(path):
    """What was written about a program to its pid file, if it still runs."""
    try:
        with open(path, encoding="utf-8") as stream:
            data = json.load(stream)
    except (OSError, ValueError):
        return None
    return data if data.get("pid") and alive(data["pid"]) else None


def write_pid(path, data):
    with open(path, "w", encoding="utf-8") as stream:
        json.dump(data, stream)


def tail(path, count):
    """The last lines of a program's log."""
    try:
        with open(path, encoding="utf-8", errors="replace") as stream:
            lines = [line.rstrip() for line in stream if line.strip()]
    except OSError:
        return []
    return lines[-count:]
