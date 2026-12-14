from __future__ import annotations

import math
import typing

from compas_timber.utils import StrEnum

from .btlx import OrientationType
from .btlx import ProcessingGroup
from .jack_cut import JackRafterCut

if typing.TYPE_CHECKING:
    from compas_timber.elements import Beam


class TaperPositionType(StrEnum):
    """Enum for the ends of the part which a :class:`Taper` narrows. Its members are strings, e.g. ``"both"``.

    Attributes
    ----------
    START : literal("start")
        The start of the part.
    END : literal("end")
        The end of the part.
    BOTH : literal("both")
        Both ends of the part.
    """

    START = "start"
    END = "end"
    BOTH = "both"


class Taper(ProcessingGroup):
    """Represents a taper at the ends of a beam: towards each tapered end the section narrows on all four long sides.

    Over a length from an end of the blank each of the four long sides slopes inwards, down to a depth at that end,
    so the section there is ``(width - 2 * depth) x (height - 2 * depth)``.

    A taper is a :class:`ProcessingGroup` named "Taper" of four :class:`JackRafterCut`\\ s per tapered end, one on each
    long reference side. Make it with :meth:`from_beam`, which computes the cuts from the length, depth and position
    and the beam, as other processings compute their parameters in their alternative constructors. Like them, it
    stores only the result, its cuts. The length, depth and position are added as user attributes, for information:
    they have no meaning for the cuts in BTLx.

    A taper is a beam only feature, defined on the beam and never by a joint: ``is_joinery`` is always False, so it is
    kept by :meth:`~compas_timber.model.TimberModel.process_joinery` and serialized with the beam.

    Parameters
    ----------
    subprocessings : list(:class:`JackRafterCut`), optional
        The cuts of the taper. Use :meth:`from_beam` to compute them.

    Examples
    --------
    >>> from compas.geometry import Frame
    >>> from compas_timber.elements import Beam
    >>> from compas_timber.fabrication import Taper
    >>> from compas_timber.fabrication import TaperPositionType
    >>> beam = Beam(Frame.worldXY(), length=6000.0, width=400.0, height=400.0)
    >>> taper = Taper.from_beam(beam, length=2000.0, depth=60.0, position=TaperPositionType.BOTH)
    >>> beam.add_feature(taper)
    >>> len(taper.subprocessings), taper.subprocessings[0].start_x, taper.subprocessings[4].start_x
    (8, 2000.0, 4000.0)
    >>> taper.user_attributes
    [('Length', 2000.0), ('Depth', 60.0), ('Position', 'both')]

    """

    GROUP_NAME = "Taper"

    def __init__(self, subprocessings: list[JackRafterCut] | None = None, **kwargs) -> None:
        super(Taper, self).__init__(subprocessings=subprocessings, **kwargs)
        self._is_joinery = False  # a beam feature, never made by a joint

    ########################################################################
    # Alternative constructors
    ########################################################################

    @classmethod
    def from_beam(cls, beam: Beam, length: float, depth: float, position: TaperPositionType | str = TaperPositionType.BOTH, **kwargs) -> Taper:
        """Makes a taper of the given beam, from the ends of its blank as it is now.

        Parameters
        ----------
        beam : :class:`~compas_timber.elements.Beam`
            The beam to taper.
        length : float
            The length of the taper, measured from the end of the blank. 0.0 < length.
        depth : float
            The depth of the taper at the end of the blank, on each of the four long sides. 0.0 < depth.
        position : :class:`TaperPositionType`, optional
            Which ends of the beam are tapered: TaperPositionType.START, TaperPositionType.END or TaperPositionType.BOTH.
            Default is TaperPositionType.BOTH.

        Raises
        ------
        ValueError
            If the length or the depth is not greater than 0.0, if the position is not a :class:`TaperPositionType`,
            if the element is not a beam, if the taper is longer than the blank (than half of it for both ends), or if
            it leaves nothing of the section at the end.

        Returns
        -------
        :class:`Taper`
            The taper, with its cuts, those of the start first, and its length, depth and position as user attributes.

        Notes
        -----
        The cuts are made from the blank as it is now, and like any processing they are measured from the start of the
        blank. If the blank is extended afterwards (e.g. by a joint in
        :meth:`~compas_timber.model.TimberModel.process_joinery`), the cuts at the start follow it, but those at the
        end do not: the end taper gets longer and deeper by the extension. Make the taper after the blank is final.

        """
        if length <= 0.0:
            raise ValueError("Length must be greater than 0.0. Got: {}".format(length))
        if depth <= 0.0:
            raise ValueError("Depth must be greater than 0.0. Got: {}".format(depth))
        try:
            position = TaperPositionType(position)  # a member, or its value, e.g. "both"
        except ValueError:
            raise ValueError("Position must be one of {}. Got: {}".format([member.value for member in TaperPositionType], position))
        if not beam.is_beam:
            raise ValueError("Taper is a beam only feature. Got: {}".format(type(beam).__name__))

        blank_length = beam.blank_length
        ends = 2 if position == TaperPositionType.BOTH else 1
        if ends * length > blank_length:
            raise ValueError("The taper of length {} does not fit {} time(s) on the blank of length {}.".format(length, ends, blank_length))
        if 2.0 * depth >= min(beam.width, beam.height):
            raise ValueError("The taper of depth {} leaves nothing of the section {} x {}.".format(depth, beam.width, beam.height))

        cuts = []
        if position in (TaperPositionType.START, TaperPositionType.BOTH):
            cuts += cls._cuts(OrientationType.START, length, length, depth)
        if position in (TaperPositionType.END, TaperPositionType.BOTH):
            cuts += cls._cuts(OrientationType.END, blank_length - length, length, depth)

        taper = cls(subprocessings=cuts, **kwargs)
        # information only: the cuts are the taper
        taper.add_user_attributes([("Length", float(length)), ("Depth", float(depth)), ("Position", position.value)])
        return taper

    ########################################################################
    # Methods
    ########################################################################

    @staticmethod
    def _cuts(orientation: str, start_x: float, length: float, depth: float) -> list[JackRafterCut]:
        # each cut meets its reference side where the taper starts and slopes inwards to the depth at the end of the blank:
        # its inclination is 180 less the slope of the tapered side
        inclination = 180.0 - math.degrees(math.atan2(depth, length))
        return [JackRafterCut(orientation=orientation, start_x=start_x, angle=90.0, inclination=inclination, ref_side_index=index) for index in range(4)]
