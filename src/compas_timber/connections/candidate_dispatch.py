"""Element-kind dispatch, provided by :mod:`compas_joining`.

Handlers are registered for pairs of element kinds (:class:`~compas_joining.elements.BeamLike`,
:class:`~compas_joining.elements.PlateLike`), so :class:`~compas_timber.elements.Beam` and
:class:`~compas_timber.elements.Plate` are handled together with any other beam- or plate-like element.
Register further combinations with :func:`~compas_joining.connections.register_connection_handler`.

Pairs of :class:`~compas_timber.elements.Plate` get their own handler, which returns a :class:`PlateJointCandidate`.
"""

from compas_joining.connections import find_connection_handler as _find_connection_handler
from compas_joining.connections import get_connection_candidate
from compas_joining.connections import register_connection_handler
from compas_joining.connections.dispatch import beam_connection_candidate as _beam_connection_candidate  # noqa: F401
from compas_joining.connections.dispatch import plate_connection_candidate as _plate_like_connection_candidate
from compas_joining.elements import BeamLike
from compas_joining.elements import PlateLike

from compas_timber.elements import Plate

from .joint_candidate import PlateJointCandidate


@register_connection_handler(Plate, Plate)
def _plate_connection_candidate(plate_a, plate_b, max_distance):
    """Builds a :class:`PlateJointCandidate` for two adjacent plates, edge plate first."""
    candidate = _plate_like_connection_candidate(plate_a, plate_b, max_distance)
    if candidate is None:
        return None
    return PlateJointCandidate(candidate.element_a, candidate.element_b, topology_info=candidate.topology_info)


def find_connection_handler(element_a, element_b):
    """Returns the handler registered for the kinds of the given elements, or ``None`` if their combination is unsupported.

    The handler expects the elements in the order of its registration; use
    :func:`compas_joining.connections.find_connection_handler` to also get whether they must be swapped.
    """
    handler, _ = _find_connection_handler(element_a, element_b)
    return handler


def is_connectable(element):
    """Returns ``True`` if the element is of a kind that takes part in topology finding."""
    return isinstance(element, (BeamLike, PlateLike))


__all__ = ["find_connection_handler", "get_connection_candidate", "register_connection_handler", "is_connectable"]
