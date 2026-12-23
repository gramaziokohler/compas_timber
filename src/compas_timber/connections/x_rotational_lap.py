import math

from compas.geometry import Line
from compas.geometry import Plane
from compas.geometry import Point
from compas.geometry import Polyline
from compas.geometry import Transformation
from compas.geometry import Vector
from compas.geometry import intersection_line_line
from compas_brep.curves import NurbsCurve
from compas_brep.surfaces import NurbsSurface
from scipy.interpolate import make_interp_spline

from compas_timber.errors import BeamJoiningError
from compas_timber.fabrication import DualContour
from compas_timber.fabrication import FreeContour
from compas_timber.fabrication import FreeSurface
from compas_timber.fabrication import NurbsContour
from compas_timber.fabrication import Pocket
from compas_timber.geometry import polyhedron_from_box_planes

from .joint import Joint
from .lap_joint import LapJoint
from .solver import JointTopology

RECTANGLE = [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]]  # the section of a plain lap


class XRotationalLapJoint(Joint):
    """Represents a rotational cross lap: the male beam is swung into a pocket of the female beam by turning it about an
    axis along itself, and the female beam keeps a hook which holds it there.

    The beams cross at right angles. The rotation axis runs along the male beam, at the level of the female beam's lap
    face (the face the pocket opens out of, towards the male beam), `rotation_radius` from the male beam's centerline
    along the female beam. The joint is the section, a polygon, laid onto the floor of the pocket and swept about the
    axis until it is out of the female beam: the female beam loses what the sweep passes through, the male beam keeps
    only that of what lies inside the female beam. Turning the male beam back about the axis takes it out again.

    The floor is a plane along the male beam, tilted by `angle` across it. It starts at the male beam's side facing the
    axis and reaches to where a circle about the axis, through the male beam's far edge at the lap face, meets it, so
    that the male beam's far side swings exactly along the pocket's outer wall. Its middle lies `cut_plane_bias` of the
    way from the lap face down to the male beam's bottom. Its near end, the closest to the axis, rises along an arc about
    the axis towards the lap face: the female beam keeps the hook above it.

    The section fills the floor: its X runs along the floor, from its far end to its near end, the side of the axis; its Y
    runs across the female beam's width, along the male beam. Each line across it along X must cross it once. A
    rectangle, the default, makes a plain lap whose walls are cylinders about the axis; with any other polygon the walls
    follow its edges, and are hyperboloids about the axis where an edge runs at an angle to it.

    The section keeps the angles it is drawn with: it is scaled evenly, its Y to the female beam's width, and the two sides
    of its outline, the far and the near one, keep their shape. Only the distance between them changes, as the floor is as
    long as the layout makes it. An edge drawn at an angle to Y gives a wall which leans as much against the rotation axis,
    so that a section drawn after a dovetail cutter's flank can be milled with that cutter, its spindle along the male
    beam. Without `keep_angles`, the section is stretched instead, its bounding box mapped onto the floor's length and the
    female beam's width, which changes its angles.

    With a `taper_angle`, the walls are no longer arcs about the axis, but arcs about centres moved along the lap face, that of
    the outer walls towards the male beam, that of the walls around the hook away from it. They still meet the lap face
    where the walls of a joint without taper do, and square to it, but turn off the arcs about the axis as they go down,
    by `taper_angle` where they meet the floor: the tongue narrows towards the floor, which gets shorter at both ends. Swinging
    in, the tongue then has play all the way and seats only at the end of the turn, while the hook still keeps it from
    being lifted straight out.

    With `extended`, the section is split across the width into three segments: the middle one keeps the floor, as
    above, while in the outer ones, at the female beam's sides, the walls run along their arcs from the lap face down
    through the female beam's bottom. The female beam is cut through there, but for the middle segment, which holds it
    together, and the male beam keeps a band reaching through its full height, losing what lies below the floor in the
    middle segment only. A section of three or more stretches (see below) is split at its own corners, its first and
    last stretch being the outer segments; any other, or any section given `segments`, by their proportions.

    The section is fitted into the crossing of the beams so that nothing of either beam is cut outside it: carried on down
    from the floor's near end, the wall around the hook would bulge past the male beam's side, so the near side of the
    whole section, all three segments alike, is moved towards its far side, whose outer wall meets the lap face at the
    male beam's far edge, or without `keep_angles` the section scaled along the floor, until the walls around the hook of
    the outer segments run just inside the crossing's bottom corner by the axis. The walls of the middle segment carry on those of the outer ones, without
    steps but the section's own, and those around the hook, carried on down until they leave the male beam, remove what
    lies beyond the floor's near end. The male beam must reach the female beam's bottom, and the walls, tapered or not,
    must reach a little below it before they turn back up under the centres of their arcs, which the default
    `rotation_radius` of an extended lap sees to.

    The faces of the joint are numbered: 1 is the floor, 2 the wall around the hook, close to the axis, and 3 the outer
    wall, far from it. The corners of the section divide it into stretches across the width, lettered A, B, ... in the
    direction of the male beam's Y. A wall is made in one piece per stretch, named after it (Face 2A, 2B, ...); with a
    single stretch, there are no letters. The processings carry these names, which BTLx writes as their ``Name``:

    The female beam: per stretch a :class:`~compas_timber.fabrication.FreeContour` milled from its side face closer to
    the stretch, which removes the swept stretch of the section (Faces 1A, 2A, 3A): with exact arcs where the stretch
    does not change along the width, and as a dual contour where it does, whose straight pieces run along the
    hyperboloids, those of the outer wall tangent to them, so that the pocket is nowhere smaller than the sweep. In the
    outer segments of an extended lap, the contour runs from below the female beam's bottom up, and has no floor
    (Faces 2A, 3A).

    The male beam: the floor (Face 1) as a :class:`~compas_timber.fabrication.Pocket` from its bottom, the face resting
    in the female beam, across the middle segment only when extended; the walls as
    :class:`~compas_timber.fabrication.FreeSurface` processings, those around the hook (Face 2A, ...) from its top, the
    outer ones (Face 3A, ...) from its bottom, exact where a stretch does not change along the width and fitted through
    exact arcs where it does, and in an extended lap carried on down through the male beam, the walls of stretches split
    by the segments being one, named after the first and last (Face 2A-C); and, where the section does not reach the
    ends of the floor, what lies beyond them through the male beam as FreeContours (Face 2 clearance, not of an extended
    lap, and Face 3 clearance).

    The male beam must lie within the height of the female beam: flush with its lap face or below it, and not below its
    bottom, so that the hook can be milled from the male beam's top and nothing of it is caught under the female beam.

    This joint type is compatible with beams in X topology.

    Please use `XRotationalLapJoint.create()` to properly create an instance of this class and associate it with a model.

    Parameters
    ----------
    male_beam : :class:`~compas_timber.elements.Beam`
        The beam which is turned into the joint.
    female_beam : :class:`~compas_timber.elements.Beam`
        The beam with the pocket and the hook.
    rotation_radius : float, optional
        The distance of the rotation axis from the male beam's centerline, along the female beam. Must be more than half
        the male beam's width. Default is the male beam's width, or with `extended` more if the walls of the outer
        segments need it to reach through the female beam, or the sides of a section with `keep_angles` to leave a tongue
        between them.
    angle : float, optional
        The tilt of the floor across the male beam, in degrees: positive sinks the floor away from the axis. Default is
        15.0.
    cut_plane_bias : float, optional
        Where the middle of the floor lies, from the female beam's lap face (0) down to the male beam's bottom (1).
        Default is 0.5.
    flip_lap_side : bool, optional
        If True, the pocket opens out of the female beam's other face, away from the male beam's centerline.
    flip_axis : bool, optional
        If True, the rotation axis lies on the other side of the male beam: towards the female beam's start instead of
        its end.
    section : list of :class:`~compas.geometry.Point` or :class:`~compas.geometry.Polyline`, optional
        The section of the joint, a closed polygon of which X and Y are used, see above. Default is a rectangle.
    taper_angle : float, optional
        How far each wall turns off its arc about the rotation axis where the tongue seats, at the floor, in degrees, see
        above: the rotational counterpart of the `cone_angle` of a :class:`TDovetailJoint`. Default is 0.0: the walls are
        arcs about the axis, along which the tongue slides all the way in.
    extended : bool, optional
        If True, the walls of the outer segments of the section carry on down through the female beam, see above.
        Default is False.
    segments : list of float, optional
        With `extended`, the proportions of the segments across the width, along the section's Y: the outer one at Y 0,
        the middle one and the outer one at Y 1, e.g. [1, 2, 1]. Default is None: the section's own stretches, if it has
        three or more, or else [1, 1, 1].
    keep_angles : bool, optional
        If True, the default, the section keeps the angles it is drawn with, only the distance between its far and its near
        side being fitted to the floor, see above. If False, it is stretched to the floor's length and the female beam's
        width.

    Attributes
    ----------
    male_beam : :class:`~compas_timber.elements.Beam`
        The beam which is turned into the joint.
    female_beam : :class:`~compas_timber.elements.Beam`
        The beam with the pocket and the hook.
    female_lap_side_index : int
        The index of the female beam's side the pocket opens out of.
    rotation_axis : :class:`~compas.geometry.Line`
        The rotation axis, across the female beam's width. Turning the male beam about it by a positive angle, by the
        right-hand rule, swings it out of the joint.
    release_angle : float
        How far the male beam turns about the axis, in degrees, from where it sits in the joint until it is free of the
        female beam.

    """

    SUPPORTED_TOPOLOGY = JointTopology.TOPO_X
    MARGIN = 0.1  # how far cuts reach past the beams, as a fraction of their smallest dimension
    # how far the walls and clearances of the male beam reach past the female beam's sides and into each other, as a
    # fraction of its width: the geometry kernel cuts volumes that overlap, but not always ones that meet at a face
    OVERLAP = 1e-5
    # how far the clearances reach into the tongue, as a fraction of the male beam's width. Where the outer wall meets
    # the lap face it stands upright: the far clearance must cross it at an angle the geometry kernel can tell from
    # touching it. 0.1 mm into a 100 mm beam crosses a wall of radius 135 at 2 degrees, and leaves the tongue a relief
    # as wide along its edge on the lap face, some 5 mm high
    CLEARANCE_INSET = 1e-3
    TESSELLATION_COUNT = 64  # straight pieces per arc, for the geometry of exact contours
    ARC_STEP = 5.0  # degrees per straight piece of the arcs of a dual contour
    SURFACE_SECTIONS = 9  # exact arcs a wall is fitted through, across a stretch whose section changes along the width

    @property
    def __data__(self):
        data = super(XRotationalLapJoint, self).__data__
        data["rotation_radius"] = self.rotation_radius
        data["angle"] = self.angle
        data["cut_plane_bias"] = self.cut_plane_bias
        data["flip_lap_side"] = self.flip_lap_side
        data["flip_axis"] = self.flip_axis
        data["section"] = self.section
        data["taper_angle"] = self.taper_angle
        data["extended"] = self.extended
        data["segments"] = self.segments
        data["keep_angles"] = self.keep_angles
        return data

    # fmt: off
    def __init__(
        self,
        male_beam=None,
        female_beam=None,
        rotation_radius=None,
        angle=15.0,
        cut_plane_bias=0.5,
        flip_lap_side=False,
        flip_axis=False,
        section=None,
        taper_angle=0.0,
        extended=False,
        segments=None,
        keep_angles=True,
        **kwargs
    ):
        super(XRotationalLapJoint, self).__init__(elements=(male_beam, female_beam), **kwargs)
        self.rotation_radius = rotation_radius
        self.angle = angle
        self.cut_plane_bias = cut_plane_bias
        self.flip_lap_side = flip_lap_side
        self.flip_axis = flip_axis
        self.section = section
        self.taper_angle = taper_angle
        self.extended = extended
        self.segments = segments
        self.keep_angles = keep_angles

        if self.male_beam and self.female_beam:
            self._set_unset_attributes()
    # fmt: on

    @property
    def male_beam(self):
        return self.element_a

    @property
    def female_beam(self):
        return self.element_b

    @property
    def section(self):
        return self._section

    @section.setter
    def section(self, value):
        if value is None:
            self._section = None
            return
        points = list(value.points) if hasattr(value, "points") else list(value)
        coordinates = [[float(point[0]), float(point[1])] for point in points]
        if len(coordinates) > 1 and math.hypot(coordinates[0][0] - coordinates[-1][0], coordinates[0][1] - coordinates[-1][1]) < 1e-9:
            coordinates = coordinates[:-1]
        _stretches(coordinates)  # raises ValueError for a section the joint cannot be made with
        self._section = coordinates

    @property
    def segments(self):
        return self._segments

    @segments.setter
    def segments(self, value):
        if value is None:
            self._segments = None
            return
        shares = [float(share) for share in value]
        if len(shares) != 3 or min(shares) <= 0.0:
            raise ValueError(
                "segments must be three proportions, each more than 0, of the outer segment at Y 0, the middle one and the outer one at Y 1. Got {}.".format(list(value))
            )
        self._segments = shares

    def _set_unset_attributes(self):
        """Sets the parameters which were not given to defaults derived from the beams."""
        assert self.male_beam and self.female_beam
        if self.rotation_radius is None:
            try:
                lap_side = self.female_lap_side_index
                bottom = self._side_facing(self.male_beam, -self.female_beam.ref_sides[lap_side].normal)
                male_width, male_height = self.male_beam.get_dimensions_relative_to_side(bottom)
                self.rotation_radius = male_width
                if self.extended:
                    female_width, female_height = self.female_beam.get_dimensions_relative_to_side(lap_side)
                    margin = self.MARGIN * min(male_width, male_height, female_width, female_height)
                    self.rotation_radius = _extended_radius(male_width, female_height, margin)
                    if self.keep_angles and self.section:
                        self._widen_radius(male_width, female_width)
            except BeamJoiningError:  # an incompatible layout is reported by process_joinery(), the default only needs to exist
                self.rotation_radius = self.male_beam.width

    @property
    def female_lap_side_index(self):
        """The index of the female beam's side the pocket opens out of: the one facing the male beam's centerline, or
        the other one with `flip_lap_side`."""
        return LapJoint._get_beam_ref_side_index(self.female_beam, self.male_beam, self.flip_lap_side)

    @property
    def rotation_axis(self):
        layout = self._layout()
        half = layout["female_width"] / 2.0
        return Line(_to_model(layout, (layout["radius"], 0.0), -half), _to_model(layout, (layout["radius"], 0.0), half))

    @property
    def release_angle(self):
        return math.degrees(self._layout()["release"])

    ########################################################################
    # Joint
    ########################################################################

    @classmethod
    def check_elements_compatibility(cls, elements, raise_error=False):
        """Checks that the beams cross at right angles, with faces parallel to the plane of both.

        Parameters
        ----------
        elements : list(:class:`~compas_timber.elements.Beam`)
            The male beam and the female beam.
        raise_error : bool, optional
            If True, raises a :class:`~compas_timber.errors.BeamJoiningError` instead of returning False.

        Returns
        -------
        bool
            True if the beams are compatible.

        """
        male_beam, female_beam = elements
        male_direction = male_beam.centerline.direction.unitized()
        female_direction = female_beam.centerline.direction.unitized()
        compatible = abs(male_direction.dot(female_direction)) < 1e-3
        if compatible:
            normal = male_direction.cross(female_direction).unitized()
            for beam in (male_beam, female_beam):
                if not any(abs(abs(beam.ref_sides[i].normal.dot(normal)) - 1.0) < 1e-3 for i in range(4)):
                    compatible = False
        if not compatible and raise_error:
            raise BeamJoiningError(
                elements,
                cls,
                debug_info="The beams must cross at right angles, with faces parallel to the plane of both: the male beam turns about an axis along itself, "
                "square to the female beam.",
            )
        return compatible

    def add_features(self):
        """Adds the pocket to the female beam and the tongue to the male beam.

        This method is called during `TimberModel.process_joinery()`, not when the joint is created.

        Raises
        ------
        BeamJoiningError
            If the joint cannot be built with its parameters.

        """
        assert self.male_beam and self.female_beam
        self.check_elements_compatibility(self.elements, raise_error=True)
        layout = self._layout()
        stretches, through = layout["stretches"], layout["through"]
        letters = [_letter(index) for index in range(len(stretches))] if len(stretches) > 1 else [""]
        # an outer wall about a centre moved towards the male beam must start from the floor on the far side of it
        furthest = _floor_point(layout, max(max(stretch[2], stretch[3]) for stretch in stretches))
        if furthest[0] >= layout["far_center"][0] - 1e-6 * layout["male_width"]:
            self._fail(
                "With a taper_angle of {} degrees, the outer wall would fold back under its centre where the section's far end comes closest to the rotation axis: "
                "make taper_angle smaller, or keep the section's far end further from the axis.".format(self.taper_angle)
            )

        female_features = [self._female_feature(layout, stretch, letter, flag) for stretch, letter, flag in zip(stretches, letters, through)]
        male_features = self._male_features(layout, stretches, letters, through)

        self.female_beam.add_features(female_features)
        self.male_beam.add_features(male_features)
        self.features = female_features + male_features

    ########################################################################
    # Layout
    ########################################################################

    def _fail(self, reason):
        raise BeamJoiningError(self.elements, self, debug_info=reason)

    def _split_section(self, section=None):
        """The stretches of the section, or of the `section` given, see `_stretches`, and whether each reaches through the
        female beam.

        Without `extended`, the stretches of the section (of a rectangle, the default, one), none of which does. With it,
        split into segments: at the section's own corners where it has three or more stretches and no `segments` are
        given, its first and last stretch reaching through, or else by the proportions of `segments`.

        """
        stretches = _stretches(section or self.section or RECTANGLE)
        if not self.extended:
            return stretches, [False] * len(stretches)
        if self.segments is None and len(stretches) >= 3:
            low, high = stretches[0][1], stretches[-1][0]
        else:
            first, middle, last = self.segments or [1.0, 1.0, 1.0]
            total = first + middle + last
            low, high = first / total, (first + middle) / total
            stretches = _split(stretches, (low, high))
        return stretches, [stretch[1] <= low + 1e-9 or stretch[0] >= high - 1e-9 for stretch in stretches]

    def _fitted_with_its_angles(self, near, far, near_center, far_center, female_width, corner=None):
        """The stretches of the section with `keep_angles`, on the floor from `far` to `near`, see `_layout`.

        The walls are arcs about `far_center` and `near_center`: one leans against the rotation axis by the angle at which
        its radius changes along the width. So the depths of the section's sides, measured from its bounding box and
        scaled as the width is, are taken off the radius of the outermost outer wall, or added to that of the innermost
        wall around the hook, and the corners of the section moved along the floor to the walls of these radii.

        The innermost wall around the hook starts at the floor's near end; that of the outer segments of an extended lap
        no closer to the axis than through the `corner` given.

        """
        section = self.section or RECTANGLE
        xs, ys = [point[0] for point in section], [point[1] for point in section]
        depth = (max(xs) - min(xs)) * female_width / (max(ys) - min(ys))  # of the whole section along its X, at the beam's size
        stretches, through = self._split_section()
        outer = _distance(far, far_center)
        hook = _distance(near, near_center)
        if corner:
            nearest = max(max(stretch[4], stretch[5]) for stretch, flag in zip(stretches, through) if flag)
            hook = max(hook, _distance(corner, near_center) - (1.0 - nearest) * depth)

        def on_far_side(s):
            return 0.0 if s < 1e-9 else _along(far, near, far_center, outer - s * depth)

        def on_near_side(s):
            return _along(far, near, near_center, hook + (1.0 - s) * depth)

        for stretch in stretches:
            for t, far_s, near_s in ((stretch[0], stretch[2], stretch[4]), (stretch[1], stretch[3], stretch[5])):
                start, end = on_far_side(far_s), on_near_side(near_s)
                if end is None or end - start < 1e-3:
                    self._fail(
                        "With keep_angles, no tongue is left at Y {:.2f} of the section: its two sides are {:.1f} and {:.1f} deep there, which only leaves room for "
                        "{:.1f} between the outer wall and the wall around the hook. Draw the sides less deep, make rotation_radius larger, or turn keep_angles off.".format(
                            t, far_s * depth, (1.0 - near_s) * depth, _distance(far, near_center) - hook
                        )
                    )
        # the corners only: between them the sides are straight on the floor, as those of any section
        far_side = [(on_far_side(s), t) for s, t in _side(stretches, 2)]
        near_side = [(on_near_side(s), t) for s, t in _side(stretches, 4)]
        nearest = max(s for s, _ in near_side)
        stretches, _ = self._split_section(far_side + near_side[::-1])
        return [stretch[:2] + [s * nearest for s in stretch[2:]] for stretch in stretches]

    def _widen_radius(self, male_width, female_width):
        """Makes the rotation radius as much larger as the sides of the section need to leave a tongue between them a
        quarter of the male beam wide, or half as wide as they leave at most, between straight walls, if that is less."""
        least = self.rotation_radius
        ys = [point[1] for point in self.section]
        xs = [point[0] for point in self.section]
        scale = female_width / (max(ys) - min(ys))
        stretches, _ = self._split_section()
        depth = (max(xs) - min(xs)) * scale
        most = male_width - depth * max(1.0 - (stretch[4 + i] - stretch[2 + i]) for stretch in stretches for i in (0, 1))
        wanted = min(male_width / 4.0, most / 2.0)
        if wanted <= 0.0:
            return  # no radius leaves one, which `_fitted_with_its_angles` reports

        def leaves_it(radius):
            self.rotation_radius = radius
            try:
                layout = self._layout()
            except BeamJoiningError:
                return False
            length = _distance(layout["near"], layout["far"])
            return min(stretch[4 + i] - stretch[2 + i] for stretch in layout["stretches"] for i in (0, 1)) * length >= wanted

        low, high = least, least
        while not leaves_it(high):
            low, high = high, 1.5 * high
            if high > 50.0 * least:  # something else is wrong, to be reported for the radius it would have without
                self.rotation_radius = least
                return
        while high - low > 1e-3 * least:
            middle = (low + high) / 2.0
            low, high = (low, middle) if leaves_it(middle) else (middle, high)
        self.rotation_radius = high

    def _section_stretches(self):
        """The stretches of the section, split into segments and fitted into the crossing of the beams with `extended`,
        see `_split_section` and `_layout`."""
        return self._layout()["stretches"]

    def _side_facing(self, beam, direction):
        for index in range(4):
            if beam.ref_sides[index].normal.dot(direction) > 1.0 - 1e-3:
                return index
        self._fail("No face of the {} beam is parallel to the female beam's lap face.".format("male" if beam is self.male_beam else "female"))

    def _layout(self):
        """The layout of the joint.

        A point of the joint is given by (X, Z) in a section square to the rotation axis, and by v along it: X along the
        female beam, from the male beam's centerline towards the axis, Z square to the female beam's lap face, up out of
        it, and v across the female beam, from its centerline. Returns a dict with:
        `origin`, where the male beam's centerline crosses the female beam's, moved onto the lap face, and `x`, `y`, `z`,
        the directions of X, v and Z in model coordinates;
        `male_width` along the female beam, `male_height`, `female_width` and `female_height`;
        `male_top` and `male_bottom`, the Z of the male beam's faces, and their indices `male_top_side` and
        `male_bottom_side`; `female_low_side` and `female_high_side`, the indices of the female beam's faces at the
        lowest and highest v;
        `radius`, the X of the rotation axis, which lies at Z 0;
        `near` and `far`, the (X, Z) of the floor's ends, close to and far from the axis;
        `near_center` and `far_center`, the (X, Z) of the centres of the arcs of the walls around the hook and of the
        outer walls: the axis, unless they taper;
        `release`, the angle the male beam turns about the axis until it is free, and `sweep`, the angle by which the
        walls' ends on the floor, of every stretch of the section, are turned about the centres of their walls to bring
        all of them a little above the lap face, both in radians;
        `margin`, how far cuts reach past the beams;
        `bottom`, with `extended`, the Z down to which the walls of the outer segments run, a margin below the female
        beam, or None;
        `stretches`, those of `_split_section`, scaled as a whole to fit into the crossing of the beams with `extended`,
        or keeping their angles with `keep_angles`, and `through`, whether each reaches through the female beam.

        """
        male, female = self.male_beam, self.female_beam
        lap_side = self.female_lap_side_index
        z = Vector(*female.ref_sides[lap_side].normal).unitized()
        x = Vector(*female.centerline.direction)
        x = (x - z * x.dot(z)).unitized()
        if self.flip_axis:
            x = -x
        y = z.cross(x)

        male_bottom_side = self._side_facing(male, -z)
        male_top_side = self._side_facing(male, z)
        female_low_side = self._side_facing(female, -y)
        female_high_side = self._side_facing(female, y)
        male_width, male_height = male.get_dimensions_relative_to_side(male_bottom_side)
        female_width, female_height = female.get_dimensions_relative_to_side(lap_side)

        on_female, _ = intersection_line_line(female.centerline, male.centerline)
        origin = Point(*on_female)
        origin = origin + z * Vector.from_start_end(origin, female.ref_sides[lap_side].point).dot(z)
        male_top = Vector.from_start_end(origin, male.ref_sides[male_top_side].point).dot(z)
        male_bottom = Vector.from_start_end(origin, male.ref_sides[male_bottom_side].point).dot(z)

        eps = 1e-6 * max(female_width, female_height)
        if male_bottom > -eps:
            self._fail("The beams do not overlap: the male beam lies above the female beam's lap face. Flip the lap side or move the beams into each other.")
        if male_top > eps:
            self._fail(
                "The male beam rises {:.1f} above the female beam's lap face. It must be flush with it, or lower, for the space around the hook to be "
                "milled from the male beam's top: lower the male beam or flip the lap side.".format(male_top)
            )
        if male_bottom < -female_height - eps:
            self._fail("The male beam reaches {:.1f} below the female beam, which it could not swing around: raise it.".format(-female_height - male_bottom))

        radius = self.rotation_radius
        to_axis = radius - male_width / 2.0  # from the male beam's side facing the axis
        if to_axis <= eps:
            self._fail("The rotation axis must lie outside the male beam: make rotation_radius more than half the male beam's width ({:.1f}).".format(male_width / 2.0))
        if not 0.0 < self.cut_plane_bias <= 1.0:
            self._fail("cut_plane_bias must be more than 0 and at most 1, got {}.".format(self.cut_plane_bias))

        # the floor runs from `near`, at the male beam's side facing the axis, `drop` below the lap face, down at `angle`
        # away from the axis, `length` to where the circle about the axis through the male beam's far edge at the lap
        # face meets it; its middle lies `middle` below the lap face
        tilt = math.radians(self.angle)
        cos_tilt, sin_tilt = math.cos(tilt), math.sin(tilt)
        middle = self.cut_plane_bias * -male_bottom
        outer_radius = radius + male_width / 2.0
        qa = cos_tilt**2 + sin_tilt**2 / 4.0
        qb = 2.0 * to_axis * cos_tilt + middle * sin_tilt
        qc = to_axis**2 + middle**2 - outer_radius**2
        discriminant = qb**2 - 4.0 * qa * qc
        length = (-qb + math.sqrt(discriminant)) / (2.0 * qa) if discriminant >= 0.0 else -1.0
        if length <= eps:
            self._fail("The floor cannot reach the male beam's far side with this angle and cut_plane_bias.")
        drop = middle - length * sin_tilt / 2.0
        if drop <= eps:
            self._fail(
                "The floor rises to the female beam's lap face before it reaches the male beam's side facing the rotation axis: make the angle smaller or cut_plane_bias larger."
            )
        if max(drop, drop + length * sin_tilt) >= female_height - eps:
            self._fail("The floor reaches through the female beam's bottom: make the angle or cut_plane_bias smaller.")
        if to_axis * cos_tilt + drop * sin_tilt <= eps:
            self._fail("The floor tilts so steeply towards the rotation axis that it comes closer to it than where it starts, and could not swing out: make the angle larger.")

        axis = (radius, 0.0)
        near = (male_width / 2.0, -drop)
        far = (male_width / 2.0 - length * cos_tilt, -drop - length * sin_tilt)
        near_center = far_center = axis
        if self.taper_angle < 0.0:
            self._fail("taper_angle must be 0 or more, got {}: walls widening towards the floor would not let the tongue swing out.".format(self.taper_angle))
        if self.taper_angle > 0.0:
            # each wall through where the wall without taper meets the lap face
            walls = [(start, other, (radius - math.hypot(start[0] - radius, start[1]), 0.0)) for start, other in ((near, far), (far, near))]
            tapered = [_tapered_end(start, other, top, axis, math.radians(self.taper_angle)) for start, other, top in walls]
            if None in tapered:
                hook, outer = (math.degrees(_tapered_end(start, other, top, axis, math.pi, largest=True)) for start, other, top in walls)
                where = "the wall around the hook would stand upright at the floor" if hook <= outer else "the outer wall would lie flat at the floor"
                self._fail(
                    "The walls cannot turn {} degrees off the arcs about the rotation axis: with this layout, at most {:.1f}, where {}. Make taper_angle smaller.".format(
                        self.taper_angle, min(hook, outer), where
                    )
                )
            (near, near_center), (far, far_center) = tapered
            if near[0] - far[0] <= eps:
                self._fail("A taper_angle of {} degrees leaves no floor between the walls: make it smaller.".format(self.taper_angle))

        margin = self.MARGIN * min(male_width, male_height, female_width, female_height)
        # either end of the floor may come out last, about the axis
        release = max(_turn_out(near, axis), _turn_out(far, axis))
        # each wall is swept about its centre until all of it lies a margin above the lap face. With taper, a wall that
        # starts inside the floor may need more of a turn than those at the floor's ends, as the outer wall of the stem
        # of an I does, so the ends of every stretch's walls count
        stretches, through = self._split_section()
        bottom = corner = None
        if any(through):
            # the outer segments are cut through the female beam, which the male beam must fill: beyond the crossing
            # of the beams, which it would no longer reach, there would be nothing to cut but the female beam
            if male_bottom > -female_height + eps:
                self._fail(
                    "With extended, the outer segments are cut through the female beam, which the male beam must fill, but it stops {:.1f} above the female "
                    "beam's bottom: make the male beam as high as the female beam and flush with it.".format(male_bottom + female_height)
                )
            # fitted into the crossing, keeping its shape: the whole section scaled along the floor from its far end,
            # whose outer wall meets the lap face at the male beam's far edge, until the walls around the hook of the
            # outer segments, carried on down, run inside the crossing's bottom corner by the axis, by `CLEARANCE_INSET`,
            # crossing the male beam's edge there rather than running along it
            corner = (male_width / 2.0 * (1.0 - 2.0 * self.CLEARANCE_INSET), -female_height)
            fit = _along(far, near, near_center, _distance(corner, near_center))
            if fit is None:
                self._fail(
                    "With extended, the section has no room between the outer wall and the wall around the hook through the bottom corner of the "
                    "beams' crossing by the rotation axis: make rotation_radius larger."
                )
            nearest = max(max(stretch[4], stretch[5]) for stretch, flag in zip(stretches, through) if flag)
            scale = min(1.0, fit / nearest)
            stretches = [stretch[:2] + [s * scale for s in stretch[2:]] for stretch in stretches]
        if self.keep_angles:
            stretches = self._fitted_with_its_angles(near, far, near_center, far_center, female_width, corner)

        def floor_point(s):
            return far[0] + (near[0] - far[0]) * s, far[1] + (near[1] - far[1]) * s

        walls = [(s, far_center) for stretch in stretches for s in stretch[2:4]] + [(s, near_center) for stretch in stretches for s in stretch[4:6]]
        walls = [(floor_point(s), center) for s, center in walls]
        sweep = max(_turn_out(point, center) + math.asin(min(1.0, margin / _distance(point, center))) for point, center in walls)

        if any(through):
            # the walls of the outer segments run along their arcs from the lap face down to a margin below the female
            # beam, which they must reach before they turn back up, under the centres of their arcs
            bottom = -(female_height + margin)
            outer = [stretch for stretch, flag in zip(stretches, through) if flag]
            # (a taper moves the centre of the outer walls towards them, shortening their reach, and that of the walls
            # around the hook away, lengthening it)
            walls = (
                ("outer wall", far_center, (2, 3), ", or taper_angle smaller" if self.taper_angle > 0.0 else ""),
                ("wall around the hook", near_center, (4, 5), ", or taper_angle larger"),
            )
            for wall, center, ends, taper_hint in walls:
                reach = min(_distance(floor_point(stretch[end]), center) for stretch in outer for end in ends)
                if reach < -bottom:
                    larger = _extended_radius(male_width, female_height, margin)
                    hint = "make rotation_radius larger" + (", e.g. {:.1f}".format(larger) if larger > radius + eps else "") + taper_hint
                    self._fail(
                        "With extended, the walls of the outer segments carry on along their arcs to a margin below the female beam, {:.1f} below the lap face, "
                        "but the {} turns back up {:.1f} below it, under the centre of its arc: {}.".format(-bottom, wall, reach, hint)
                    )
            # turned out about the axis, the male beam comes out last at its bottom corner by the axis, on the wall around
            # the hook
            for stretch in outer:
                for s in stretch[4:6]:
                    reach = _distance(floor_point(s), near_center)
                    corner = (min(male_width / 2.0, near_center[0] - math.sqrt(reach**2 - male_bottom**2)), male_bottom)
                    release = max(release, _turn_out(corner, axis))
        return {
            "origin": origin,
            "x": x,
            "y": y,
            "z": z,
            "male_width": male_width,
            "male_height": male_height,
            "female_width": female_width,
            "female_height": female_height,
            "male_top": male_top,
            "male_bottom": male_bottom,
            "male_top_side": male_top_side,
            "male_bottom_side": male_bottom_side,
            "female_low_side": female_low_side,
            "female_high_side": female_high_side,
            "radius": radius,
            "near": near,
            "far": far,
            "near_center": near_center,
            "far_center": far_center,
            "release": release,
            "sweep": sweep,
            "margin": margin,
            "bottom": bottom,
            "stretches": stretches,
            "through": through,
        }

    ########################################################################
    # The female beam
    ########################################################################

    def _female_feature(self, layout, stretch, letter, through=False):
        """A FreeContour removing a stretch of the section swept about the axis, milled from the female beam's side
        face closer to it: from the floor up, or `through` the female beam, in an outer segment of an extended lap."""
        t0, t1, far0, far1, near0, near1 = stretch
        v0, v1 = _v(layout, t0), _v(layout, t1)
        ends = [(v0, far0, near0), (v1, far1, near1)]
        if v0 + v1 <= 0.0:
            ref_side_index = layout["female_low_side"]
        else:
            ref_side_index = layout["female_high_side"]
            ends.reverse()
        name = ("Faces 2{0}, 3{0}" if through else "Faces 1{0}, 2{0}, 3{0}").format(letter)
        ref_side = self.female_beam.ref_sides[ref_side_index]
        to_local = Transformation.from_frame(ref_side).inverse()

        if abs(far0 - far1) < 1e-9 and abs(near0 - near1) < 1e-9:
            v, far, near = ends[0]
            curves = self._swept_profile_curves(layout, _floor_point(layout, far), _floor_point(layout, near), v, self._turns_down(layout, ends[:1]) if through else None)
            polyline = NurbsContour(curves, depth=0.0, tessellation_count=self.TESSELLATION_COUNT).to_polyline()
            contour = NurbsContour([curve.transformed(to_local) for curve in curves], depth=abs(v1 - v0), inclination=[0.0], tessellation_count=self.TESSELLATION_COUNT)
        else:
            # a stretch whose section changes along the width: matching pieces of the arcs at both ends, turned by the
            # same angle about the same centre, lie on a straight line of the hyperboloid they sweep
            steps = max(2, int(math.ceil(math.degrees(layout["sweep"]) / self.ARC_STEP)))
            height = None
            if layout["near_center"] != layout["far_center"]:
                # turned about different centres, the floor's ends no longer lie on a line with those at the stretch's
                # other end, and the face between the lines across would twist: across at one height at both ends
                tops = [
                    _rotated(_floor_point(layout, s), center, -layout["sweep"])
                    for _, far, near in ends
                    for s, center in ((far, layout["far_center"]), (near, layout["near_center"]))
                ]
                height = max(top[1] for top in tops) + 0.1 * layout["margin"]
            down = None
            if through:
                # both ends turned down alike, so that matching points still lie on the straight lines of the walls, and
                # across below the lowest of them
                far_center, near_center = layout["far_center"], layout["near_center"]
                far_turn, near_turn = self._turns_down(layout, ends)
                lows = [
                    [_rotated(_floor_point(layout, s), center, turn) for s, center, turn in ((far, far_center, far_turn), (near, near_center, near_turn))] for _, far, near in ends
                ]
                low = min(point[1] for points in lows for point in points) - 0.1 * layout["margin"]
                if any(far_low[0] >= near_low[0] for far_low, near_low in lows):
                    low = None  # the walls stop just short of each other: straight down from there they would cross
                down = (far_turn, near_turn, low)
            principal, associated = [self._swept_profile_polyline(layout, end, steps, height, down) for end in ends]
            polyline = principal
            contour = DualContour(principal.transformed(to_local), associated.transformed(to_local), rounded=True)
        tool_position = FreeContour.parse_tool_position(polyline, ref_side, True)
        return FreeContour(contour, counter_sink=True, tool_position=tool_position, ref_side_index=ref_side_index, name=name)

    def _turns_down(self, layout, ends):
        """The turns about their centres with which the far and the near wall of an outer segment, of an extended lap,
        carry on below the floor to the layout's `bottom`, the same at both `ends` of the segment.

        Tapered, the two walls lean towards each other. Where they would meet they stop just short of it: past it, the
        outline between them would cross itself. That must not be before both are out of the female beam.

        """
        centers = layout["far_center"], layout["near_center"]
        points = [[_floor_point(layout, end[1 + index]) for end in ends] for index in (0, 1)]
        turns, needed = [[max(_turn_down(point, center, z) for point in wall) for wall, center in zip(points, centers)] for z in (layout["bottom"], -layout["female_height"])]
        gap = 0.01 * layout["margin"]
        for far, near in zip(*points):
            x = _meeting_x(far, centers[0], near, centers[1])
            if x is None:
                continue
            for index, (point, stop) in enumerate(((far, x - gap), (near, x + gap))):
                limit = _turn_to_x(point, centers[index], stop)
                if limit is not None:
                    turns[index] = min(turns[index], limit)
        if any(turn < least for turn, least in zip(turns, needed)):
            self._fail(
                "With extended, the walls of the outer segments, which taper_angle leans towards each other, meet inside the female beam: "
                "make taper_angle smaller, or rotation_radius larger."
            )
        return turns

    def _swept_profile_curves(self, layout, far, near, v, turns=None):
        """The outline of the floor from `far` to `near` swept out of the female beam: the floor, the arc of its near end
        about the centre of the walls around the hook, a line across above the lap face (the floor turned by the sweep,
        without taper), and the arc of its far end about the centre of the outer walls back down, all exact. With
        `turns`, those of the far and near arcs from `_turns_down`, the arcs carry on below the floor, through the female
        beam, and a line across there takes the place of the floor."""
        near_center, far_center = layout["near_center"], layout["far_center"]
        sweep = layout["sweep"]
        near_up, far_up = _rotated(near, near_center, -sweep), _rotated(far, far_center, -sweep)
        if turns is None:
            return [
                Line(_to_model(layout, far, v), _to_model(layout, near, v)),
                _arc(layout, near_center, near, -sweep, v),
                Line(_to_model(layout, near_up, v), _to_model(layout, far_up, v)),
                _arc(layout, far_center, far_up, sweep, v),
            ]
        far_turn, near_turn = turns
        far_low, near_low = _rotated(far, far_center, far_turn), _rotated(near, near_center, near_turn)
        return [
            Line(_to_model(layout, far_low, v), _to_model(layout, near_low, v)),
            _arc(layout, near_center, near_low, -(near_turn + sweep), v),
            Line(_to_model(layout, near_up, v), _to_model(layout, far_up, v)),
            _arc(layout, far_center, far_up, sweep + far_turn, v),
        ]

    def _swept_profile_polyline(self, layout, end, steps, height=None, down=None):
        """The same outline as `_swept_profile_curves`, its arcs in `steps` straight pieces each, never short of the
        outline: the pieces of the near arc are chords, lying towards its centre, those of the far arc tangents, lying
        away from its centre. With a `height`, the line across above the lap face goes up to it from the end of the near
        arc, and back down to the end of the far arc.

        With `down`, the turns of the far and near arcs below the floor and a Z below both: the arcs carry on down, in
        pieces of at most `ARC_STEP` alike, and the outline crosses below the female beam at that Z, from straight under
        the end of the far arc to straight under that of the near arc, instead of along the floor. Without the Z, it
        crosses straight from one end to the other.

        """
        v, far, near = end
        far, near = _floor_point(layout, far), _floor_point(layout, near)
        near_center, far_center = layout["near_center"], layout["far_center"]
        step = layout["sweep"] / steps
        reach = 1.0 / math.cos(step / 2.0)
        if down is None:
            points = [far, near]
        else:
            far_turn, near_turn, low = down
            count = max(1, int(math.ceil(math.degrees(near_turn) / self.ARC_STEP)))
            points = [_rotated(near, near_center, near_turn * index / count) for index in range(count, -1, -1)]
        points += [_rotated(near, near_center, -step * index) for index in range(1, steps + 1)]
        far_up = _rotated(far, far_center, -step * steps)
        if height is not None:
            points += [(points[-1][0], height), (far_up[0], height)]
        points.append(far_up)
        for index in range(steps - 1, -1, -1):
            corner = _rotated(far, far_center, -step * (index + 0.5))
            points.append((far_center[0] + (corner[0] - far_center[0]) * reach, far_center[1] + (corner[1] - far_center[1]) * reach))
        points.append(far)
        if down is not None:
            count = max(1, int(math.ceil(math.degrees(far_turn) / self.ARC_STEP)))
            part = far_turn / count
            outward = 1.0 / math.cos(part / 2.0)
            for index in range(count):
                corner = _rotated(far, far_center, part * (index + 0.5))
                points.append((far_center[0] + (corner[0] - far_center[0]) * outward, far_center[1] + (corner[1] - far_center[1]) * outward))
            far_low = _rotated(far, far_center, far_turn)
            points += [far_low] + ([(far_low[0], low), (points[0][0], low)] if low is not None else []) + [points[0]]
        return Polyline([_to_model(layout, point, v) for point in points])

    ########################################################################
    # The male beam
    ########################################################################

    def _male_features(self, layout, stretches, letters, through):
        features = []
        inner = [stretch for stretch, flag in zip(stretches, through) if not flag]  # those which keep the floor
        floor = self._floor_pocket(layout, inner)
        if floor:
            features.append(floor)
        extended = any(through)
        # the clearances before the walls: cut after them, what lies beyond the floor's ends would be left enclosed by
        # the floor and the walls, a piece of its own, and the geometry keeps only one piece
        # where the section, or a taper, stops the floor short of the male beam's side facing the axis
        # (in an extended lap, the walls around the hook, carried on down, take its place: beside them it would leave
        # steps of its own, almost in the plane of those of the section)
        short = layout["near"][0] < layout["male_width"] / 2.0 * (1.0 - 1e-9)
        if not extended and (short or any(min(stretch[4], stretch[5]) < 1.0 - 1e-9 for stretch in inner)):
            features.append(self._near_clearance(layout, inner))
        cleared = any(max(stretch[2], stretch[3]) > 1e-9 for stretch in stretches)
        if cleared:
            features.append(self._far_clearance(layout, stretches))
        walls = _runs(stretches, letters) if extended else list(zip(stretches, letters))
        for index, (stretch, letter) in enumerate(walls):
            before = walls[index - 1][0] if extended and index > 0 else None
            after = walls[index + 1][0] if extended and index + 1 < len(walls) else None
            stretch = _reaching(stretch, *[0.0 if _steps_out(stretch, other, end) else self.OVERLAP for other, end in ((before, 0), (after, 1))])
            features.append(self._wall_feature(layout, stretch, True, "Face 2" + letter, extended))
        for stretch, letter in walls:
            stretch = _reaching(stretch, self.OVERLAP, self.OVERLAP)
            features.append(self._wall_feature(layout, stretch, False, "Face 3" + letter, extended, extended and cleared))
        return features

    def _floor_pocket(self, layout, stretches):
        """A Pocket removing everything below the floor, across the `stretches` which keep it (the female beam's width,
        unless the lap is extended), from the male beam's bottom."""
        near, far = layout["near"], layout["far"]
        half_width = layout["male_width"] / 2.0 + layout["margin"]
        slope = (near[1] - far[1]) / (near[0] - far[0])
        heights = [near[1] + (side * half_width - near[0]) * slope for side in (-1.0, 1.0)]
        lowest, highest = min(heights), max(heights)
        if highest <= layout["male_bottom"]:  # the male beam does not reach down to the floor
            return None
        x, y, z = layout["x"], layout["y"], layout["z"]
        start, end = _v(layout, stretches[0][0]), _v(layout, stretches[-1][1])
        floor_normal = x * -(near[1] - far[1]) + z * (near[0] - far[0])
        volume = polyhedron_from_box_planes(
            Plane(_to_model(layout, near, 0.0), floor_normal),
            Plane(_to_model(layout, (0.0, min(lowest, layout["male_bottom"]) - layout["margin"]), 0.0), z),
            Plane(_to_model(layout, (-half_width, 0.0), 0.0), x),
            Plane(_to_model(layout, (half_width, 0.0), 0.0), x),
            Plane(_to_model(layout, (0.0, 0.0), start), y),
            Plane(_to_model(layout, (0.0, 0.0), end), y),
        )
        pocket = Pocket.from_volume_and_element(volume, self.male_beam, ref_side_index=layout["male_bottom_side"])
        pocket.name = "Face 1"
        return pocket

    def _wall_feature(self, layout, stretch, near_wall, name, through=False, cleared=False):
        """A FreeSurface along the arc of the near (Face 2) or far (Face 3) end of a stretch of the floor, from the floor,
        or `through` the male beam in an extended lap, up to the lap face, or to where the far clearance has `cleared` it:
        the wall around the hook milled from the male beam's top, or the outer wall from its bottom."""
        t0, t1 = stretch[0], stretch[1]
        s0, s1 = (stretch[4], stretch[5]) if near_wall else (stretch[2], stretch[3])
        prismatic = abs(s0 - s1) < 1e-9
        count = 2 if prismatic else self.SURFACE_SECTIONS
        params = [step / (count - 1.0) for step in range(count)]
        center = layout["near_center"] if near_wall else layout["far_center"]
        sections = [self._wall_arc(layout, s0 + (s1 - s0) * param, _v(layout, t0 + (t1 - t0) * param), center, through, near_wall, cleared) for param in params]
        if prismatic:
            points = [[section[i][0] for section in sections] for i in range(3)]
            weights = [[section[i][1] for section in sections] for i in range(3)]
            surface = NurbsSurface.from_parameters(points, weights, [0.0, 1.0], [0.0, 1.0], [3, 3], [2, 2], 2, 1)
        else:
            # the sections are exact; between them, the homogeneous control points are interpolated with a cubic
            homogeneous = [[[point[0] * weight, point[1] * weight, point[2] * weight, weight] for point, weight in section] for section in sections]
            spline = make_interp_spline(params, homogeneous, k=3)
            coefficients = spline.c
            points = [[Point(*(coefficient[i][:3] / coefficient[i][3])) for coefficient in coefficients] for i in range(3)]
            weights = [[float(coefficient[i][3]) for coefficient in coefficients] for i in range(3)]
            knots_v, multiplicities_v = _compressed(list(spline.t))
            surface = NurbsSurface.from_parameters(points, weights, [0.0, 1.0], knots_v, [3, 3], multiplicities_v, 2, 3)
        ref_side_index = layout["male_top_side"] if near_wall else layout["male_bottom_side"]
        return FreeSurface.from_surface_and_element(surface, self.male_beam, ref_side_index, name=name)

    def _wall_arc(self, layout, s, v, center, through=False, near_wall=False, cleared=False):
        """The exact arc about `center`, on the lap face, from the floor's point at `s` up to the lap face, as the control
        points and weights of a rational quadratic, at `v`.

        The arc starts `margin` below the floor, so that the floor and the wall cross instead of meeting at an edge, which
        the boolean operations of the geometry kernel do not always survive. Below the floor, the arc only runs through
        what is removed anyway: under the floor, or beyond the floor's near end.

        `through` the male beam, in an extended lap, the arc carries on down to a margin below the male beam's bottom;
        that of the wall around the hook (`near_wall`) to a margin past the male beam's side facing the axis. It removes
        what lies above it: ending sooner, below the male beam's bottom already, it would leave a fin along that side.

        Where the far clearance has `cleared` it, the arc of an outer wall ends inside of the clearance, halfway to its
        edge. What lies below an arc up to the lap face, where it stands upright, ends there in an edge without an angle,
        on the male beam's top: the geometry kernel misses such a cut at times, without an error.

        """
        floor_point = _floor_point(layout, s)
        radius = math.hypot(floor_point[0] - center[0], floor_point[1] - center[1])
        floor_angle = math.atan2(floor_point[1] - center[1], floor_point[0] - center[0])
        # short of straight below the centre, where the arc would turn back and no longer be a height field
        lowest = -math.pi / 2.0 - floor_angle
        if through and near_wall:
            across = _turn_to_x(floor_point, center, layout["male_width"] / 2.0 + layout["margin"])
            below = lowest if across is None else min(across, lowest)
        elif through:
            below = min(_turn_down(floor_point, center, layout["male_bottom"] - layout["margin"]), lowest)
        else:
            below = min(layout["margin"] / radius, 0.5 * lowest)
        start = _rotated(floor_point, center, below)
        turn = math.pi + floor_angle + below  # up to the lap face, at the angle of pi
        if cleared:
            turn -= math.acos(1.0 - 0.5 * self.CLEARANCE_INSET * layout["male_width"] / radius)
        middle = _rotated(start, center, -turn / 2.0)
        reach = 1.0 / math.cos(turn / 2.0)
        shoulder = (center[0] + (middle[0] - center[0]) * reach, center[1] + (middle[1] - center[1]) * reach)
        return [
            (_to_model(layout, start, v), 1.0),
            (_to_model(layout, shoulder, v), math.cos(turn / 2.0)),
            (_to_model(layout, _rotated(start, center, -turn), v), 1.0),
        ]

    def _near_clearance(self, layout, stretches):
        """A FreeContour through the male beam removing what lies beyond the floor's near end, where the section does not
        reach it. Its edge lies `CLEARANCE_INSET` towards the far end, where the floor and the wall around the hook cross
        it. It reaches past the female beam's sides twice as far as the walls, whose ends would otherwise meet its own at
        a face."""
        stretches = _reaching_past_sides(stretches, 2.0 * self.OVERLAP)
        edge = layout["male_width"] / 2.0 + layout["margin"]
        inside = self.CLEARANCE_INSET * layout["male_width"]
        points = [(edge, _v(layout, stretches[0][0]))]
        for t0, t1, _, _, near0, near1 in stretches:
            points += [(_floor_point(layout, near0)[0] - inside, _v(layout, t0)), (_floor_point(layout, near1)[0] - inside, _v(layout, t1))]
        points.append((edge, _v(layout, stretches[-1][1])))
        points = [point for index, point in enumerate(points) if index == 0 or math.hypot(point[0] - points[index - 1][0], point[1] - points[index - 1][1]) > 1e-9]
        model_points = [self._on_male_top(layout, point) for point in points]
        polyline = Polyline(model_points + [model_points[0]])
        return FreeContour.from_polyline_and_element(polyline, self.male_beam, interior=True, ref_side_index=layout["male_top_side"], name="Face 2 clearance")

    def _far_clearance(self, layout, stretches):
        """A FreeContour through the male beam removing what lies beyond where the outer walls meet the lap face, where
        the section does not reach the floor's far end. That edge is a hyperbola where a stretch changes along the
        width, written exactly as a rational quadratic. The edge lies `CLEARANCE_INSET` towards the axis, across the outer
        walls, which would otherwise meet it at a face."""
        # twice as far as the walls, whose ends would otherwise meet its own at a face
        stretches = _reaching_past_sides(stretches, 2.0 * self.OVERLAP)
        half_length = layout["female_width"] * (0.5 + 2.0 * self.OVERLAP)
        edge = -layout["male_width"] / 2.0 - layout["margin"]
        inside = self.CLEARANCE_INSET * layout["male_width"]
        corners = [(edge, -half_length)]
        curves = []
        for t0, t1, far0, far1, _, _ in stretches:
            v0, v1 = _v(layout, t0), _v(layout, t1)
            start, end = (self._outer_top(layout, far0) + inside, v0), (self._outer_top(layout, far1) + inside, v1)
            corners.append(start)
            curves.extend(self._chain(layout, corners))
            corners = [end]
            if abs(far0 - far1) < 1e-9:
                curves.append(Line(self._on_male_top(layout, start), self._on_male_top(layout, end)))
            else:
                curves.append(self._outer_top_curve(layout, (t0, far0), (t1, far1), inside))
        corners += [(edge, half_length), (edge, -half_length)]
        curves.extend(self._chain(layout, corners))
        return FreeContour.from_nurbs_curves_and_element(
            curves, self.male_beam, interior=True, ref_side_index=layout["male_top_side"], tessellation_count=self.TESSELLATION_COUNT, name="Face 3 clearance"
        )

    def _chain(self, layout, points):
        """Lines through (X, v) points on the male beam's top, without those which would have no length."""
        lines = []
        for start, end in zip(points[:-1], points[1:]):
            if math.hypot(end[0] - start[0], end[1] - start[1]) > 1e-9:
                lines.append(Line(self._on_male_top(layout, start), self._on_male_top(layout, end)))
        return lines

    def _on_male_top(self, layout, point):
        return _to_model(layout, (point[0], layout["male_top"]), point[1])

    @staticmethod
    def _outer_top(layout, s):
        """The X where the outer wall through the floor's point at `s` meets the lap face."""
        point = _floor_point(layout, s)
        center = layout["far_center"][0]
        return center - math.hypot(point[0] - center, point[1])

    def _outer_top_curve(self, layout, start, end, shift=0.0):
        """The edge where the outer wall of a stretch changing along the width meets the lap face, (X, v) with
        (radius - X)^2 = Q(v), Q being the squared distance of the floor's far end from the centre, a quadratic of v: a
        hyperbola, as a rational quadratic through its ends, with the tangents there, and its shoulder; moved by `shift`
        along X. Distances are measured from the centre of the outer walls, the axis unless they taper."""
        (t0, s0), (t1, s1) = start, end
        v0, v1 = _v(layout, t0), _v(layout, t1)
        radius = layout["far_center"][0]
        a = _floor_point(layout, s0)
        a = (a[0] - radius, a[1])  # from the axis
        b = _floor_point(layout, s1)
        b = ((b[0] - radius - a[0]) / (v1 - v0), (b[1] - a[1]) / (v1 - v0))  # per unit of v

        def distance(v):
            return math.hypot(a[0] + b[0] * (v - v0), a[1] + b[1] * (v - v0))

        def slope(v):
            # dX/dv
            offset = (a[0] + b[0] * (v - v0), a[1] + b[1] * (v - v0))
            return -(offset[0] * b[0] + offset[1] * b[1]) / distance(v)

        p0, p2 = (radius - distance(v0), v0), (radius - distance(v1), v1)
        d0, d2 = slope(v0), slope(v1)
        if abs(d0 - d2) < 1e-9:
            return Line(self._on_male_top(layout, (p0[0] + shift, p0[1])), self._on_male_top(layout, (p2[0] + shift, p2[1])))
        along = (p2[0] - p0[0] - (v1 - v0) * d2) / (d0 - d2)
        p1 = (p0[0] + along * d0, v0 + along)
        # the shoulder: where the line from the middle of the chord to p1 meets the curve
        middle = ((p0[0] + p2[0]) / 2.0, (v0 + v1) / 2.0)
        dx, dv = p1[0] - middle[0], p1[1] - middle[1]
        c = (a[0] + b[0] * (middle[1] - v0), a[1] + b[1] * (middle[1] - v0))
        rest = radius - middle[0]
        qa = dx**2 - (b[0] ** 2 + b[1] ** 2) * dv**2
        qb = -2.0 * rest * dx - 2.0 * (c[0] * b[0] + c[1] * b[1]) * dv
        qc = rest**2 - (c[0] ** 2 + c[1] ** 2)
        if abs(qa) < 1e-12:
            roots = [-qc / qb]
        else:
            root = math.sqrt(max(qb**2 - 4.0 * qa * qc, 0.0))
            roots = [(-qb - root) / (2.0 * qa), (-qb + root) / (2.0 * qa)]
        share = min(roots, key=lambda value: abs(value - 0.5))
        weight = share / (1.0 - share)
        points = [self._on_male_top(layout, (point[0] + shift, point[1])) for point in (p0, p1, p2)]
        return NurbsCurve.from_parameters(points, [1.0, weight, 1.0], [0.0, 1.0], [3, 3], 2)


########################################################################
# Geometry of the section, in a section square to the rotation axis
########################################################################
# A point is (X, Z): X along the female beam from the male beam's centerline towards the axis, Z up out of the female
# beam's lap face. The axis lies at (radius, 0). Angles about it are measured from +X towards +Z: the floor lies at angles
# between -pi and -pi/2, and the section swings out of the female beam with decreasing angles, towards -pi.


def _to_model(layout, point, v):
    return layout["origin"] + layout["x"] * point[0] + layout["y"] * v + layout["z"] * point[1]


def _v(layout, t):
    """The v of a Y of the normalized section."""
    return (t - 0.5) * layout["female_width"]


def _runs(stretches, letters):
    """The stretches, those which carry on along the same lines as the one before joined into one, with the letters of
    the first and last.

    The section of an extended lap keeps its shape, so that the walls of a segment carry on those of the one next to it
    wherever they split a stretch of the section. Built apart, reaching past their ends, the walls of the two would lie
    almost, not quite, on one another, which the boolean operations of the geometry kernel do not survive. Carried on
    down through the male beam where the stretch keeps the floor, a wall only runs through what the floor's Pocket
    removes anyway.

    """
    runs = []
    for stretch, letter in zip(stretches, letters):
        if runs:
            last, first_letter, _ = runs[-1]
            if _carries_on(last, stretch):
                runs[-1] = ([last[0], stretch[1], last[2], stretch[3], last[4], stretch[5]], first_letter, letter)
                continue
        runs.append((list(stretch), letter, letter))
    return [(stretch, first if first == last else "{}-{}".format(first, last)) for stretch, first, last in runs]


def _carries_on(before, after):
    """Whether the stretch `after` carries on the floor's ends of `before` along the same lines."""
    for start, end in ((2, 3), (4, 5)):
        if abs(before[end] - after[start]) > 1e-9:
            return False
        slope_before = (before[end] - before[start]) / (before[1] - before[0])
        slope_after = (after[end] - after[start]) / (after[1] - after[0])
        if abs(slope_before - slope_after) > 1e-9:
            return False
    return True


def _reaching(stretch, before, after):
    """The stretch, reaching `before` and `after` past its ends, in fractions of the female beam's width, the ends of its
    floor carried on along the same lines."""
    t0, t1, far0, far1, near0, near1 = stretch
    start, end = -before / (t1 - t0), 1.0 + after / (t1 - t0)
    return [t0 - before, t1 + after, far0 + (far1 - far0) * start, far0 + (far1 - far0) * end, near0 + (near1 - near0) * start, near0 + (near1 - near0) * end]


def _reaching_past_sides(stretches, overlap):
    """The stretches, the first and last reaching `overlap` past the female beam's sides."""
    stretches = list(stretches)
    stretches[0] = _reaching(stretches[0], overlap, 0.0)
    stretches[-1] = _reaching(stretches[-1], 0.0, overlap)
    return stretches


def _steps_out(stretch, other, end):
    """Whether the wall around the hook steps out from that of `stretch` to that of the `other` stretch, next to it at its
    `end`, 0 or 1, if there is one. The step is made by the floor and this wall together, which must both end in its plane:
    reaching into the other stretch, the wall would leave a step of its own in it, as deep as it reaches."""
    return other is not None and other[5 - end] - stretch[4 + end] > 1e-9


def _split(stretches, levels):
    """The stretches, split at those of the Ys `levels`, in increasing order, which fall inside them: the ends of the floor
    of the pieces run on along the same lines."""
    pieces = []
    for stretch in stretches:
        for level in levels:
            t0, t1 = stretch[0], stretch[1]
            if t0 + 1e-9 < level < t1 - 1e-9:
                share = (level - t0) / (t1 - t0)
                far, near = stretch[2] + (stretch[3] - stretch[2]) * share, stretch[4] + (stretch[5] - stretch[4]) * share
                pieces.append([t0, level, stretch[2], far, stretch[4], near])
                stretch = [level, t1, far, stretch[3], near, stretch[5]]
        pieces.append(stretch)
    return pieces


def _floor_point(layout, s):
    """The (X, Z) of an X of the normalized section, on the floor: 0 at its far end, 1 at its near end."""
    near, far = layout["near"], layout["far"]
    return far[0] + (near[0] - far[0]) * s, far[1] + (near[1] - far[1]) * s


def _distance(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _turn_out(point, center):
    """The turn about `center`, on the lap face, which brings `point`, below it and on the side away from the axis, up to
    the lap face."""
    return math.atan2(-point[1], center[0] - point[0])


def _extended_radius(width, height, margin):
    """The rotation radius, at least the male beam's `width`, with which the walls of the outer segments of an extended
    lap, without taper, reach `margin` below the female beam, `height` high, before they turn back up under the axis: the
    outer wall through the male beam's far edge at the lap face, and the wall around the hook through its bottom corner
    by the axis."""
    depth = height + margin
    return max(width, width / 2.0 + math.sqrt(depth**2 - height**2), depth - width / 2.0)


def _along(start, end, center, distance):
    """The parameter, from 0 at `start` to 1 at `end`, of the point between them `distance` from `center`, starting
    further from it and ending closer: 1 if `end` is no closer, None if `start` is not further."""
    direction = (end[0] - start[0], end[1] - start[1])
    offset = (start[0] - center[0], start[1] - center[1])
    if _distance(end, center) >= distance:
        return 1.0
    if _distance(start, center) <= distance:
        return None
    a = direction[0] ** 2 + direction[1] ** 2
    b = 2.0 * (offset[0] * direction[0] + offset[1] * direction[1])
    c = offset[0] ** 2 + offset[1] ** 2 - distance**2
    return (-b - math.sqrt(b**2 - 4.0 * a * c)) / (2.0 * a)


def _turn_down(point, center, depth):
    """The turn about `center`, on the lap face, which brings `point`, below it and on the side away from the axis, down
    along its arc to the Z `depth`: at most to straight below the centre, should the arc not reach as deep."""
    target = -math.pi + math.asin(min(1.0, -depth / _distance(point, center)))
    return target - math.atan2(point[1] - center[1], point[0] - center[0])


def _meeting_x(point, center, other_point, other_center):
    """The X where the circles through two points about their centres, both on the lap face, cross, or None."""
    across = other_center[0] - center[0]
    if abs(across) < 1e-9:
        return None
    radius, other_radius = _distance(point, center), _distance(other_point, other_center)
    along = (radius**2 - other_radius**2 + across**2) / (2.0 * across)
    return center[0] + along if abs(along) < radius else None


def _turn_to_x(point, center, x):
    """The turn about `center`, on the lap face, which brings `point` down along its arc to the X `x`, or None if the arc
    turns back up under the centre before."""
    cosine = (x - center[0]) / _distance(point, center)
    if cosine >= 0.0:
        return None
    return -math.acos(max(-1.0, cosine)) - math.atan2(point[1] - center[1], point[0] - center[0])


def _tapered_end(start, other, top, axis, taper, largest=False):
    """The end of the floor and the centre of the wall through it for a taper: the wall is the arc through `top`, on the
    lap face, about a centre on the lap face, which meets the floor `taper` (in radians) off the arc about `axis`.

    Parameters
    ----------
    start : tuple(float, float)
        The end of the floor without taper, where the arc about the axis through `top` meets it.
    other : tuple(float, float)
        The floor's other end: the tapered end lies between `start` and it.
    top : tuple(float, float)
        Where the wall meets the lap face.
    axis : tuple(float, float)
        The rotation axis.
    taper : float
        The angle between the wall and the arc about the axis, where they meet the floor.
    largest : bool, optional
        If True, returns the largest taper the wall can have instead.

    Returns
    -------
    tuple(tuple(float, float), tuple(float, float)) or None
        The end of the floor and the centre of the wall's arc, or None if no such arc reaches the floor before it would
        pass under its centre, or stand upright at the floor.

    """

    def point(u):
        return start[0] + (other[0] - start[0]) * u, start[1] + (other[1] - start[1]) * u

    def center(u):
        # on the lap face, as far from `top` as from the floor's point
        x, z = point(u)
        if (x - top[0]) * (start[0] - top[0]) < 1e-12:  # where the wall would stand upright, and beyond
            return None
        middle = (x * x + z * z - top[0] ** 2) / (2.0 * (x - top[0]))
        return (middle, 0.0) if middle > x else None  # the floor's point away from the axis, short of the arc's bottom

    def turn(u):
        c = center(u)
        if c is None:
            return None
        p = point(u)
        return abs(math.atan2(p[1] - c[1], p[0] - c[0]) - math.atan2(p[1] - axis[1], p[0] - axis[0]))

    low, high = 0.0, 1.0
    for _ in range(100):
        middle = (low + high) / 2.0
        value = turn(middle)
        if value is not None and value < taper:
            low = middle
        else:
            high = middle
    value = turn(low)
    if largest:
        return value or 0.0
    if value is None or abs(value - taper) > 1e-9:
        return None
    return point(low), center(low)


def _rotated(point, center, angle):
    dx, dz = point[0] - center[0], point[1] - center[1]
    cosine, sine = math.cos(angle), math.sin(angle)
    return center[0] + cosine * dx - sine * dz, center[1] + sine * dx + cosine * dz


def _arc(layout, center, start, sweep, v):
    """An exact arc about `center` from `start`, turning by `sweep`, at `v`: a rational quadratic NURBS with one span
    per quarter turn at most."""
    spans = max(1, int(math.ceil(abs(sweep) / (math.pi / 2.0) - 1e-9)))
    step = sweep / spans
    points, weights = [_to_model(layout, start, v)], [1.0]
    for span in range(spans):
        middle = _rotated(start, center, step * (span + 0.5))
        reach = 1.0 / math.cos(step / 2.0)
        shoulder = (center[0] + (middle[0] - center[0]) * reach, center[1] + (middle[1] - center[1]) * reach)
        points += [_to_model(layout, shoulder, v), _to_model(layout, _rotated(start, center, step * (span + 1)), v)]
        weights += [math.cos(step / 2.0), 1.0]
    knots = [float(span) for span in range(spans + 1)]
    multiplicities = [3] + [2] * (spans - 1) + [3]
    return NurbsCurve.from_parameters(points, weights, knots, multiplicities, 2)


def _compressed(knotvector):
    knots, multiplicities = [], []
    for knot in knotvector:
        if knots and abs(knot - knots[-1]) < 1e-12:
            multiplicities[-1] += 1
        else:
            knots.append(float(knot))
            multiplicities.append(1)
    return knots, multiplicities


def _letter(index):
    letters = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        letters = chr(ord("A") + rest) + letters
    return letters


def _stretches(points):
    """Divides a section into stretches across its width, between the levels of its corners.

    Parameters
    ----------
    points : list of [float, float]
        The corners of the section, X along the floor and Y across the width.

    Returns
    -------
    list of [float, float, float, float, float, float]
        Per stretch, with the section normalized to its bounding box: its Ys `t0` and `t1`, the X of its far end at
        both, and the X of its near end at both. Neighbouring stretches whose ends both run on straight are merged.

    Raises
    ------
    ValueError
        If the section is not a polygon, if a line across it along X crosses it more than once, or if it narrows to a point
        at either end of its Y, where the male beam's tongue joins the rest of the male beam.

    """
    if len(points) < 3:
        raise ValueError("The section must be a polygon of at least 3 corners, got {}.".format(len(points)))
    xs, ys = [point[0] for point in points], [point[1] for point in points]
    if max(xs) - min(xs) < 1e-9 or max(ys) - min(ys) < 1e-9:
        raise ValueError("The section has no area.")
    normalized = [((x - min(xs)) / (max(xs) - min(xs)), (y - min(ys)) / (max(ys) - min(ys))) for x, y in zip(xs, ys)]
    edges = list(zip(normalized, normalized[1:] + normalized[:1]))

    levels = []
    for t in sorted(point[1] for point in normalized):
        if not levels or t - levels[-1] > 1e-9:
            levels.append(t)

    def s_at(edge, t):
        (s_a, t_a), (s_b, t_b) = edge
        return s_a + (s_b - s_a) * (t - t_a) / (t_b - t_a)

    stretches = []
    for t0, t1 in zip(levels[:-1], levels[1:]):
        t_middle = (t0 + t1) / 2.0
        crossing = [edge for edge in edges if (edge[0][1] - t_middle) * (edge[1][1] - t_middle) < 0.0]
        if len(crossing) != 2:
            raise ValueError(
                "Every line across the section along its X must cross it once: between Y {:.3f} and {:.3f} of its bounding box, it is crossed {} times.".format(
                    t0, t1, len(crossing) // 2
                )
            )
        far_edge, near_edge = sorted(crossing, key=lambda edge: s_at(edge, t_middle))
        stretch = [t0, t1, s_at(far_edge, t0), s_at(far_edge, t1), s_at(near_edge, t0), s_at(near_edge, t1)]
        if stretches and _continues(stretches[-1], stretch):
            stretches[-1] = stretches[-1][:1] + [t1] + stretches[-1][2:3] + [stretch[3]] + stretches[-1][4:5] + [stretch[5]]
        else:
            stretches.append(stretch)
    # at the female beam's sides, the tongue joins the rest of the male beam: a section narrowing to a point there would
    # cut it off
    for end, far, near in (("0", stretches[0][2], stretches[0][4]), ("1", stretches[-1][3], stretches[-1][5])):
        if near - far < 1e-6:
            raise ValueError(
                "The section narrows to a point at Y = {} of its bounding box. There, at the female beam's side, the male beam's tongue joins the rest of "
                "the male beam, which would come off: give the section some width along X at both ends of its Y.".format(end)
            )
    return stretches


def _side(stretches, index):
    """The corners of a side of a section, as (X, Y), from its `stretches`: of the far side (`index` 2) or the near one (4),
    without those where it runs on straight, and only the other side has a corner."""
    corners = []
    for stretch in stretches:
        for s, t in ((stretch[index], stretch[0]), (stretch[index + 1], stretch[1])):
            if corners and abs(corners[-1][0] - s) < 1e-9 and abs(corners[-1][1] - t) < 1e-9:
                continue
            if len(corners) > 1:
                (s_a, t_a), (s_b, t_b) = corners[-2:]
                if abs((s_b - s_a) * (t - t_a) - (s - s_a) * (t_b - t_a)) < 1e-9:
                    corners.pop()
            corners.append((s, t))
    return corners


def _continues(previous, stretch):
    """Whether both ends of `stretch` run on straight from those of `previous`."""
    for index in (2, 4):
        if abs(previous[index + 1] - stretch[index]) > 1e-9:
            return False
        slope_previous = (previous[index + 1] - previous[index]) / (previous[1] - previous[0])
        slope = (stretch[index + 1] - stretch[index]) / (stretch[1] - stretch[0])
        if abs(slope_previous - slope) > 1e-9:
            return False
    return True
