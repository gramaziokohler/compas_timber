"""Structural analysis of timber models, provided by :mod:`compas_joining.structural`.

Structural data is no longer stored on the model graph: it lives in a
:class:`~compas_joining.structural.StructuralModel` that composes the model, available as
:attr:`~compas_timber.model.TimberModel.structural`.
"""

from compas_joining.structural import *  # noqa: F401,F403
from compas_joining.structural import __all__  # noqa: F401
from compas_joining.structural.analysis import _get_open_points  # noqa: F401
from compas_joining.structural.analysis import _get_plate_center_outline  # noqa: F401
