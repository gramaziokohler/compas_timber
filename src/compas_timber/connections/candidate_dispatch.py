"""Element-kind dispatch, provided by :mod:`compas_joining`.

Handlers are registered for pairs of element kinds (:class:`~compas_joining.elements.BeamLike`,
:class:`~compas_joining.elements.PlateLike`), so :class:`~compas_timber.elements.Beam` and
:class:`~compas_timber.elements.Plate` are handled together with any other beam- or plate-like element.
Register further combinations with :func:`~compas_joining.connections.register_connection_handler`.
"""

from compas_joining.connections import find_connection_handler
from compas_joining.connections import get_connection_candidate
from compas_joining.connections import register_connection_handler
from compas_joining.elements import BeamLike
from compas_joining.elements import PlateLike


def is_connectable(element):
    """Returns ``True`` if the element is of a kind that takes part in topology finding."""
    return isinstance(element, (BeamLike, PlateLike))


__all__ = ["find_connection_handler", "get_connection_candidate", "register_connection_handler", "is_connectable"]
