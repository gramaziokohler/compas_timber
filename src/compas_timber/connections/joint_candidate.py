"""Joint candidates are provided by :mod:`compas_joining`.

A candidate carries a :class:`~compas_joining.connections.TopologyInfo`, which records the role of each element
(main/cross for beams, edge/face for plates) and, for plates, the joined outline segment
(``candidate.info_for(plate).edge_index``). This replaces the former ``PlateJointCandidate``.
"""

from compas_joining.connections import JointCandidate

__all__ = ["JointCandidate"]
