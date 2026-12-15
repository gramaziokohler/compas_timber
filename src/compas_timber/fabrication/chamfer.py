from __future__ import annotations

import math
import typing

from compas.geometry import Polyhedron
from compas_brep import Brep

from compas_timber.errors import FeatureApplicationError
from compas_timber.geometry import brep_difference_first

from .btlx import AttributeSpec
from .btlx import BTLxProcessing
from .btlx import ChamferExitType

if typing.TYPE_CHECKING:
    from compas.geometry import Frame

    from compas_timber.elements import Beam


class Chamfer(BTLxProcessing):
    """Represents a Chamfer feature to be made along the longitudinal edges of a beam.

    A chamfer cuts a 45 degree bevel along any of the four longitudinal edges of the part.
    Unlike most processings, the edges are named in the part's own coordinate system: a Chamfer extends ``ProcessingBaseType``
    in the BTLx schema and has no reference side. Its ``ref_side_index`` is always None and it is written to BTLx without
    a ``ReferencePlaneID``.

    Parameters
    ----------
    start_x : float
        The start of the chamfer along the part's x-axis, measured from the start of the blank. -100000.0 < start_x < 100000.0.
    start_limited : bool
        Whether the chamfer is limited at the start. If False, the chamfer runs out through the start face of the part.
    end_limited : bool
        Whether the chamfer is limited at the end. If True, the chamfer ends at ``start_x + length``.
        If False, it runs out through the end face of the part.
    length : float
        The length of the chamfer along the part's x-axis. 0.0 < length < 100000.0.
    depth : float
        The leg of the chamfer, i.e. the width removed from each of the two faces meeting at a chamfered edge. 0.0 < depth < 100.0.
    chamfer_edge_12 : bool, optional
        Chamfer the edge between RS1 and RS2 (``beam.ref_edges[0]``). Default is True.
    chamfer_edge_23 : bool, optional
        Chamfer the edge between RS2 and RS3 (``beam.ref_edges[1]``). Default is True.
    chamfer_edge_34 : bool, optional
        Chamfer the edge between RS3 and RS4 (``beam.ref_edges[2]``). Default is True.
    chamfer_edge_41 : bool, optional
        Chamfer the edge between RS4 and RS1 (``beam.ref_edges[3]``). Default is True.
    chamfer_exit : :class:`~compas_timber.fabrication.ChamferExitType`, optional
        The shape of the chamfer's exit at a limited end. Default is 'orthogonal'.

    Notes
    -----
    The edge flags keep the one-based BTLx names, while ``beam.ref_sides`` and ``beam.ref_edges`` are indexed from zero.
    ``chamfer_edge_ij`` is the edge between RSi and RSj, i.e. between ``beam.ref_sides[i - 1]`` and ``beam.ref_sides[j - 1]``,
    and it is ``beam.ref_edges[i - 1]`` (named ``"RE_i"``):

    * ``chamfer_edge_12``: ``ref_sides[0]`` (RS1) and ``ref_sides[1]`` (RS2), ``ref_edges[0]`` (RE_1)
    * ``chamfer_edge_23``: ``ref_sides[1]`` (RS2) and ``ref_sides[2]`` (RS3), ``ref_edges[1]`` (RE_2)
    * ``chamfer_edge_34``: ``ref_sides[2]`` (RS3) and ``ref_sides[3]`` (RS4), ``ref_edges[2]`` (RE_3)
    * ``chamfer_edge_41``: ``ref_sides[3]`` (RS4) and ``ref_sides[0]`` (RS1), ``ref_edges[3]`` (RE_4)

    ``REF_EDGE_INDEX`` holds this mapping, and ``chamfered_ref_edge_indices`` applies it.

    """

    PROCESSING_NAME = "Chamfer"  # type: ignore
    ATTRIBUTE_MAP = {
        "StartX": AttributeSpec("start_x", float),
        "StartLimited": AttributeSpec("start_limited", bool),
        "EndLimited": AttributeSpec("end_limited", bool),
        "Length": AttributeSpec("length", float),
        "Depth": AttributeSpec("depth", float),
        "ChamferEdge12": AttributeSpec("chamfer_edge_12", bool),
        "ChamferEdge23": AttributeSpec("chamfer_edge_23", bool),
        "ChamferEdge34": AttributeSpec("chamfer_edge_34", bool),
        "ChamferEdge41": AttributeSpec("chamfer_edge_41", bool),
        "ChamferExit": AttributeSpec("chamfer_exit", str),
    }

    # one-based BTLx edge name -> zero-based index into beam.ref_edges (and of the first of the two ref_sides it joins)
    REF_EDGE_INDEX = {
        "chamfer_edge_12": 0,
        "chamfer_edge_23": 1,
        "chamfer_edge_34": 2,
        "chamfer_edge_41": 3,
    }

    # number of segments approximating each round exit
    ROUND_EXIT_SEGMENTS = 16

    @property
    def __data__(self) -> dict:
        data = super(Chamfer, self).__data__
        data["start_x"] = self.start_x
        data["start_limited"] = self.start_limited
        data["end_limited"] = self.end_limited
        data["length"] = self.length
        data["depth"] = self.depth
        data["chamfer_edge_12"] = self.chamfer_edge_12
        data["chamfer_edge_23"] = self.chamfer_edge_23
        data["chamfer_edge_34"] = self.chamfer_edge_34
        data["chamfer_edge_41"] = self.chamfer_edge_41
        data["chamfer_exit"] = self.chamfer_exit
        return data

    # fmt: off
    def __init__(
        self,
        start_x: float = 0.0,
        start_limited: bool = False,
        end_limited: bool = False,
        length: float = 0.0,
        depth: float = 1.0,
        chamfer_edge_12: bool = True,
        chamfer_edge_23: bool = True,
        chamfer_edge_34: bool = True,
        chamfer_edge_41: bool = True,
        chamfer_exit: str = ChamferExitType.ORTHOGONAL,
        **kwargs
    ) -> None:
        super(Chamfer, self).__init__(**kwargs)
        self._start_x = None
        self._start_limited = None
        self._end_limited = None
        self._length = None
        self._depth = None
        self._chamfer_edge_12 = None
        self._chamfer_edge_23 = None
        self._chamfer_edge_34 = None
        self._chamfer_edge_41 = None
        self._chamfer_exit = None

        self.start_x = start_x
        self.start_limited = start_limited
        self.end_limited = end_limited
        self.length = length
        self.depth = depth
        self.chamfer_edge_12 = chamfer_edge_12
        self.chamfer_edge_23 = chamfer_edge_23
        self.chamfer_edge_34 = chamfer_edge_34
        self.chamfer_edge_41 = chamfer_edge_41
        self.chamfer_exit = chamfer_exit

    ########################################################################
    # Properties
    ########################################################################

    @property
    def ref_side_index(self) -> None:
        return None

    @ref_side_index.setter
    def ref_side_index(self, value: None) -> None:
        if value is not None:
            raise ValueError("Chamfer has no reference side, ref_side_index must be None.")

    @property
    def start_x(self) -> float:
        return self._start_x

    @start_x.setter
    def start_x(self, start_x: float) -> None:
        if start_x > 100000.0 or start_x < -100000.0:
            raise ValueError("start_x must be between -100000.0 and 100000.0.")
        self._start_x = start_x

    @property
    def start_limited(self) -> bool:
        return self._start_limited

    @start_limited.setter
    def start_limited(self, start_limited: bool) -> None:
        if not isinstance(start_limited, bool):
            raise ValueError("start_limited must be a boolean value.")
        self._start_limited = start_limited

    @property
    def end_limited(self) -> bool:
        return self._end_limited

    @end_limited.setter
    def end_limited(self, end_limited: bool) -> None:
        if not isinstance(end_limited, bool):
            raise ValueError("end_limited must be a boolean value.")
        self._end_limited = end_limited

    @property
    def length(self) -> float:
        return self._length

    @length.setter
    def length(self, length: float) -> None:
        if length > 100000.0 or length < 0.0:
            raise ValueError("length must be between 0.0 and 100000.0.")
        self._length = length

    @property
    def depth(self) -> float:
        return self._depth

    @depth.setter
    def depth(self, depth: float) -> None:
        if depth > 100.0 or depth < 0.0:
            raise ValueError("depth must be between 0.0 and 100.0.")
        self._depth = depth

    @property
    def chamfer_edge_12(self) -> bool:
        return self._chamfer_edge_12

    @chamfer_edge_12.setter
    def chamfer_edge_12(self, chamfer_edge_12: bool) -> None:
        if not isinstance(chamfer_edge_12, bool):
            raise ValueError("chamfer_edge_12 must be a boolean value.")
        self._chamfer_edge_12 = chamfer_edge_12

    @property
    def chamfer_edge_23(self) -> bool:
        return self._chamfer_edge_23

    @chamfer_edge_23.setter
    def chamfer_edge_23(self, chamfer_edge_23: bool) -> None:
        if not isinstance(chamfer_edge_23, bool):
            raise ValueError("chamfer_edge_23 must be a boolean value.")
        self._chamfer_edge_23 = chamfer_edge_23

    @property
    def chamfer_edge_34(self) -> bool:
        return self._chamfer_edge_34

    @chamfer_edge_34.setter
    def chamfer_edge_34(self, chamfer_edge_34: bool) -> None:
        if not isinstance(chamfer_edge_34, bool):
            raise ValueError("chamfer_edge_34 must be a boolean value.")
        self._chamfer_edge_34 = chamfer_edge_34

    @property
    def chamfer_edge_41(self) -> bool:
        return self._chamfer_edge_41

    @chamfer_edge_41.setter
    def chamfer_edge_41(self, chamfer_edge_41: bool) -> None:
        if not isinstance(chamfer_edge_41, bool):
            raise ValueError("chamfer_edge_41 must be a boolean value.")
        self._chamfer_edge_41 = chamfer_edge_41

    @property
    def chamfer_exit(self) -> str:
        return self._chamfer_exit

    @chamfer_exit.setter
    def chamfer_exit(self, chamfer_exit: str) -> None:
        if chamfer_exit not in (ChamferExitType.ORTHOGONAL, ChamferExitType.ANGULAR, ChamferExitType.ROUND):
            raise ValueError("chamfer_exit must be one of 'orthogonal', 'angular' or 'round'.")
        self._chamfer_exit = chamfer_exit

    @property
    def chamfered_ref_edge_indices(self) -> list[int]:
        """The zero-based ``beam.ref_edges`` indices of the chamfered edges, see ``REF_EDGE_INDEX``."""
        return [index for name, index in self.REF_EDGE_INDEX.items() if getattr(self, name)]

    ########################################################################
    # Methods
    ########################################################################

    def apply(self, geometry: Brep, beam: Beam) -> Brep:
        """Apply the feature to the beam geometry.

        Parameters
        ----------
        geometry : :class:`~compas.geometry.Brep`
            The beam geometry to be chamfered.
        beam : :class:`compas_timber.elements.Beam`
            The beam that is chamfered by this instance.

        Raises
        ------
        :class:`~compas_timber.errors.FeatureApplicationError`
            If the chamfer volumes could not be created or subtracted from the beam geometry.

        Returns
        -------
        :class:`~compas.geometry.Brep`
            The resulting geometry after processing.

        """
        try:
            volumes = self.volumes_from_params_and_beam(beam)
        except Exception as e:
            raise FeatureApplicationError(None, geometry.transformed(beam.modeltransformation), "Failed to generate the chamfer volumes from parameters: {}".format(e))

        for volume in volumes:
            volume.transform(beam.transformation_to_local())
            try:
                geometry = brep_difference_first(geometry, volume)
            except IndexError:
                raise FeatureApplicationError(
                    volume.transformed(beam.modeltransformation),
                    geometry.transformed(beam.modeltransformation),
                    "The boolean difference between the chamfer volume and the beam geometry failed.",
                )
        return geometry

    def volumes_from_params_and_beam(self, beam: Beam) -> list[Brep]:
        """Calculates one negative volume per chamfered edge from the machining parameters in this instance and the given beam.

        Each volume is a loft of triangular sections whose long side lies on the 45 degree chamfer plane.
        At a limited end the chamfer depth runs out according to ``chamfer_exit``:

        * ``orthogonal``: the full depth up to the end, closed by a face perpendicular to the x-axis.
        * ``angular``: the depth decreases linearly to zero over a distance of ``depth`` (a 45 degree run-out).
        * ``round``: the depth decreases to zero along a quarter circle of radius ``depth``, centered on the edge line
          (approximated by ``ROUND_EXIT_SEGMENTS`` segments).

        The run-outs lie within ``start_x`` and ``start_x + length``.

        Parameters
        ----------
        beam : :class:`compas_timber.elements.Beam`
            The beam that is chamfered by this instance.

        Returns
        -------
        list(:class:`~compas.geometry.Brep`)
            The negative volumes in model space, one per chamfered edge, in the order of ``chamfered_ref_edge_indices``.

        """
        assert self.start_x is not None
        assert self.length is not None
        assert self.depth is not None

        # outward margin so that the volumes overshoot the faces they cut through
        margin = 0.1 * min(beam.width, beam.height)
        stations = self._depth_stations(beam.blank_length, margin)

        # ref_edges[i] runs through the origin of ref_sides[i] along its x-axis, so the frame of ref_sides[i] locates the edge:
        # its y-axis runs along ref_sides[i] and its inverted normal along ref_sides[i + 1], both away from the edge.
        ref_sides = beam.ref_sides
        return [self._edge_volume(ref_sides[index], stations, margin) for index in self.chamfered_ref_edge_indices]

    def _depth_stations(self, blank_length: float, margin: float) -> list[tuple[float, float]]:
        """Returns the (x, depth) pairs along the part's x-axis that describe the chamfer profile."""
        depth = self.depth
        x_start = self.start_x if self.start_limited else -margin
        x_end = self.start_x + self.length if self.end_limited else blank_length + margin
        if x_end <= x_start:
            raise ValueError("The chamfer has no length within the part.")

        # the run-out of each limited end, limited to half the chamfer length when the chamfer is short
        runout = depth if self.chamfer_exit != ChamferExitType.ORTHOGONAL else 0.0
        limited_ends = int(self.start_limited) + int(self.end_limited)
        if limited_ends and runout * limited_ends > x_end - x_start:
            runout = (x_end - x_start) / limited_ends

        def runout_profile() -> list[tuple[float, float]]:
            # (distance from the limited end, depth) from the end to the full depth
            if runout == 0.0:
                return [(0.0, depth)]
            if self.chamfer_exit == ChamferExitType.ANGULAR:
                return [(0.0, 0.0), (runout, runout)]
            profile = []
            for i in range(self.ROUND_EXIT_SEGMENTS + 1):
                s = runout * i / self.ROUND_EXIT_SEGMENTS
                profile.append((s, math.sqrt(max(depth**2 - (depth - s) ** 2, 0.0))))
            return profile

        stations = []
        if self.start_limited:
            stations.extend((x_start + s, t) for s, t in runout_profile())
        else:
            stations.append((x_start, depth))
        if self.end_limited:
            end_profile = [(x_end - s, t) for s, t in reversed(runout_profile())]
            if stations and end_profile and math.isclose(stations[-1][0], end_profile[0][0]):
                end_profile = end_profile[1:]
            stations.extend(end_profile)
        else:
            stations.append((x_end, depth))
        return stations

    @staticmethod
    def _edge_volume(ref_side: Frame, stations: list[tuple[float, float]], margin: float) -> Brep:
        """Lofts the triangular chamfer sections at the given stations into a closed Brep.

        In the section, ``u`` runs along the face of ``ref_side`` and ``v`` along the adjacent face, both into the material.
        The section at chamfer depth ``t`` is the triangle (-m, -m), (t + m, -m), (-m, t + m): its long side lies on the
        chamfer plane u + v = t, and it overshoots both faces by the margin m.
        """
        u = ref_side.yaxis
        v = -ref_side.normal
        x = ref_side.xaxis
        origin = ref_side.point

        vertices = []
        for station_x, t in stations:
            base = origin + x * station_x
            vertices.append(base - u * margin - v * margin)
            vertices.append(base + u * (t + margin) - v * margin)
            vertices.append(base - u * margin + v * (t + margin))

        count = len(stations)
        faces = [[0, 1, 2], [3 * (count - 1) + 2, 3 * (count - 1) + 1, 3 * (count - 1)]]
        for i in range(count - 1):
            a, b = 3 * i, 3 * (i + 1)
            for j in range(3):
                k = (j + 1) % 3
                faces.append([a + j, b + j, b + k, a + k])

        volume = Brep.from_mesh(Polyhedron(vertices, faces).to_mesh())
        if volume.volume < 0:
            volume.flip()
        return volume

    def scale(self, factor: float) -> None:
        """Scale the parameters of this processing by a given factor.

        Note
        ----
        Only distances are scaled, angles remain unchanged.

        Parameters
        ----------
        factor : float
            The scaling factor. A value of 1.0 means no scaling, while a value of 2.0 means doubling the size.

        """
        self.start_x *= factor
        self.length *= factor
        self.depth *= factor
