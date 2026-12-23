"""Grasshopper: has Rhino's Python take COMPAS Timber from the repository this example is in, whose joints it needs,
instead of the released one installed in Rhino. The official components' own package, timber_design, stays the installed
one. `compas_brep`, which COMPAS Timber needs, is copied from the repository's Python environment into
workflow/packages where Rhino's Python does not have it. Nothing is installed into Rhino."""

import glob
import importlib.util
import os
import shutil
import sys

import gh_launch

SOURCE = os.path.join(gh_launch.COMPAS_TIMBER, "src")
PACKAGES = os.path.join(gh_launch.WORKFLOW, "packages")
OURS = ("compas_timber", "compas_brep")
AGAIN = OURS + ("timber_design",)  # it keeps the classes of the compas_timber it was imported with


def _within(module, folder):
    path = os.path.normcase(os.path.abspath(getattr(module, "__file__", None) or ""))
    return path.startswith(os.path.normcase(os.path.abspath(folder)) + os.sep)


def prepare():
    """Puts the folders first on Python's path, and forgets another COMPAS Timber already loaded in this Rhino (by the
    official components in another definition, which then go on with this one once they are recomputed)."""
    if not os.path.isdir(os.path.join(SOURCE, "compas_timber")):
        raise ImportError("COMPAS Timber is not at {}: keep this example in compas_timber's repository.".format(gh_launch.COMPAS_TIMBER))
    if not any(os.path.isdir(os.path.join(path, "compas")) for path in sys.path if path):
        sys.path.extend(_installed())
    folders = {"compas_timber": SOURCE, "compas_brep": _compas_brep()}
    first = [SOURCE] + ([PACKAGES] if folders["compas_brep"] == PACKAGES else [])
    if sys.path[: len(first)] != first:
        sys.path[:] = first + [path for path in sys.path if path not in first]
    if any(name in sys.modules and not _within(sys.modules[name], folders[name]) for name in OURS):
        for name in [name for name in sys.modules if name.split(".")[0] in AGAIN]:
            del sys.modules[name]
    if importlib.util.find_spec("timber_design") is None:
        raise ImportError("Rhino's Python has no timber_design: install COMPAS Timber's Grasshopper components first, see the README of this example.")
    _register_breps()


def _installed():
    """Rhino's own site-packages with COMPAS, should this Python not have them on its path."""
    folders = glob.glob(os.path.expanduser(os.path.join("~", ".rhinocode", "py39-rh8", "site-envs", "default-*")))
    return [folder for folder in folders if os.path.isdir(os.path.join(folder, "compas"))]


def _compas_brep():
    """The folder `compas_brep` is in: Rhino's own, else `PACKAGES`, with a copy of the repository environment's (Python
    files only; delete the folder to have it copied again, after an update)."""
    for folder in sys.path:
        if folder and folder != PACKAGES and os.path.isdir(os.path.join(folder, "compas_brep")):
            return folder
    copy = os.path.join(PACKAGES, "compas_brep")
    if not os.path.isdir(copy):
        python = gh_launch.python()
        if python is None:
            raise ImportError(gh_launch.MISSING)
        places = [os.path.join(os.path.dirname(python), *place) for place in (("..", "Lib", "site-packages"), ("Lib", "site-packages"))]
        found = [place for place in places if os.path.isdir(os.path.join(place, "compas_brep"))]
        if not found:
            raise ImportError('The Python environment {} has no compas_brep: run pip install -e ".[viz]" in it.'.format(python))
        shutil.copytree(os.path.join(found[0], "compas_brep"), copy + ".copying", ignore=shutil.ignore_patterns("__pycache__"))
        os.rename(copy + ".copying", copy)
    return PACKAGES


def _register_breps():
    """Has COMPAS find its plugins now, rather than in the threads which cut the beams; again, if it looked for them
    before `compas_brep` was on the path, or found another one."""
    from compas.plugins import plugin_manager

    found = [implementation.plugin for implementations in plugin_manager.registry.values() for implementation in implementations]
    if not any(module.__name__.startswith("compas_brep.") and sys.modules.get(module.__name__) is module for module in found):
        plugin_manager._registry.clear()
        plugin_manager._discovery_done = False
        plugin_manager.load_plugins()
