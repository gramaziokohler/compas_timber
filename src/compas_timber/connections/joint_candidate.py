"""Joint candidates are provided by :mod:`compas_joining`.

A candidate carries a :class:`~compas_joining.connections.TopologyInfo`, which records the role of each element
(main/cross for beams, edge/face for plates) and, for plates, the joined outline segment
(``candidate.info_for(plate).edge_index``).

:class:`PlateJointCandidate` keeps the former plate candidate interface (``plate_a``/``plate_b``,
``a_segment_index``/``b_segment_index``) on top of that topology info. Topology finding creates it for pairs of
:class:`~compas_timber.elements.Plate`.
"""

from compas.geometry import Point
from compas_joining.connections import JointCandidate
from compas_joining.connections import PlateTopologyInfo
from compas_joining.connections import TopologyInfo


class PlateJointCandidate(JointCandidate):
    """A joint candidate between two plates.

    Parameters
    ----------
    plate_a : :class:`~compas_timber.elements.Plate`, optional
        First plate to be joined.
    plate_b : :class:`~compas_timber.elements.Plate`, optional
        Second plate to be joined.
    topology_info : :class:`~compas_joining.connections.TopologyInfo`, optional
        How the plates meet. If not given, one is made from the other arguments.
    topology : int, optional
        One of the :class:`~compas_timber.connections.JointTopology` constants. Ignored when `topology_info` is given.
    location : :class:`~compas.geometry.Point`, optional
        The location of the connection. Ignored when `topology_info` is given.
    distance : float, optional
        The distance between the plates. Defaults to 0.0. Ignored when `topology_info` is given.
    a_segment_index : int, optional
        Index of the outline segment of `plate_a` at the connection. ``None`` if `plate_a` joins with its face.
        Ignored when `topology_info` is given.
    b_segment_index : int, optional
        Index of the outline segment of `plate_b` at the connection. ``None`` if `plate_b` joins with its face.
        Ignored when `topology_info` is given.
    **kwargs : dict, optional
        Passed to :class:`~compas_joining.connections.JointCandidate`.

    """

    def __init__(self, plate_a=None, plate_b=None, topology_info=None, topology=None, location=None, distance=None, a_segment_index=None, b_segment_index=None, **kwargs):
        if topology_info is None:
            infos = {}
            if a_segment_index is not None or b_segment_index is not None:
                for plate, index in ((plate_a, a_segment_index), (plate_b, b_segment_index)):
                    if plate is not None:
                        infos[str(plate.guid)] = PlateTopologyInfo(role="edge" if index is not None else "face", edge_index=index)
            # plate joint rules expect a distance, so it defaults to 0.0 rather than None
            topology_info = TopologyInfo(topology=topology, distance=distance if distance is not None else 0.0, location=location, element_topo_info=infos)
        super(PlateJointCandidate, self).__init__(element_a=plate_a, element_b=plate_b, topology_info=topology_info, **kwargs)

    def __repr__(self):
        return "PlateJointCandidate(plate_a={}, plate_b={}, topology={})".format(self.plate_a, self.plate_b, self.topology)

    @property
    def plate_a(self):
        return self.element_a

    @property
    def plate_b(self):
        return self.element_b

    @property
    def a_segment_index(self):
        """Index of the outline segment of `plate_a` at the connection, or ``None``."""
        return self._edge_index(0)

    @property
    def b_segment_index(self):
        """Index of the outline segment of `plate_b` at the connection, or ``None``."""
        return self._edge_index(1)

    def _edge_index(self, position):
        # looked up by guid, so this also works on a deserialized candidate before its elements are restored
        if len(self.element_guids) <= position:
            return None
        info = self.topology_info.element_topo_info.get(self.element_guids[position])
        return getattr(info, "edge_index", None)

    @property
    def location(self):
        """The location of the connection; the origin if not set (matches :attr:`PlateJoint.location`)."""
        if self.topology_info.location is None:
            return Point(0, 0, 0)
        return self.topology_info.location

    @location.setter
    def location(self, value):
        JointCandidate.location.fset(self, value)


__all__ = ["JointCandidate", "PlateJointCandidate"]
