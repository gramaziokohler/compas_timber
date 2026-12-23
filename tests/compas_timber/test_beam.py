import copy

import pytest
from compas.data import json_dumps
from compas.data import json_loads
from compas.geometry import Brep
from compas.geometry import Frame
from compas.geometry import Line
from compas.geometry import Plane
from compas.geometry import Point
from compas.geometry import Transformation
from compas.geometry import Translation
from compas.geometry import Vector
from compas.geometry import close
from compas.tolerance import TOL

from compas_timber.elements import Beam
from compas_timber.model import TimberModel
from compas_timber.fabrication import JackRafterCut


@pytest.fixture
def beam():
    frame = Frame(Point(1, 2, 3), Vector(1, 0, 0), Vector(0, 1, 0))
    return Beam(frame=frame, length=1000.0, width=100.0, height=60.0)


def create_empty():
    _ = Beam()


def test_beam_constructor():
    frame = Frame.worldXY()
    length = 1000.0
    width = 100.0
    height = 60.0

    beam = Beam(frame=frame, length=1000.0, width=100.0, height=60.0)

    assert beam.frame == frame  # TODO: this is not necessarily true if beam is in a model with parent
    assert beam.length == length
    assert beam.width == width
    assert beam.height == height
    assert beam._blank_extensions == {}
    assert beam.transformation == Transformation.from_frame(frame)


def test_beam_constructor_with_hierarchy():
    parent_frame = Frame([100, 100, 100], [0, 1, 0], [1, 1, 1])
    child_frame = Frame.worldXY()

    parent_beam = Beam(frame=parent_frame, length=1000, width=100, height=100)
    child_beam = Beam(frame=child_frame, length=1000, width=100, height=100)

    model = TimberModel()
    model.add_element(parent_beam)
    model.add_element(child_beam, parent_beam)

    assert parent_beam.transformation == Transformation.from_frame(parent_frame)
    assert child_beam.transformation == Transformation.from_frame(child_frame)

    assert parent_beam.frame == parent_frame
    assert child_beam.frame != child_frame  # The frame of the child element is no longer the constructor frame but the frame in global space
    assert child_beam.frame == parent_frame


def test_create_from_endpoints():
    P1 = Point(0, 0, 0)
    P2 = Point(1, 0, 0)
    B = Beam.from_endpoints(P1, P2, width=0.1, height=0.2)
    assert close(B.length, 1.0)  # the resulting beam length should be 1.0
    assert B.frame is not None
    assert B.transformation is not None


def test_create_from_centerline():
    P1 = Point(0, 0, 0)
    P2 = Point(1, 0, 0)
    line = Line(P1, P2)
    B = Beam.from_centerline(line, width=0.1, height=0.2)
    assert close(B.length, 1.0)  # the resulting beam length should be 1.0
    assert B.frame is not None
    assert B.transformation is not None


def test_create_from_box():
    from compas.geometry import Box

    box = Box(xsize=2.0, ysize=0.1, zsize=0.2)
    B = Beam.from_box(box)
    assert close(B.length, 2.0)
    assert close(B.width, 0.1)
    assert close(B.height, 0.2)
    assert B.frame is not None
    assert B.transformation is not None


def test_create_from_box_frame_origin():
    """The beam frame origin should be at the center of the start face, not the box center."""
    from compas.geometry import Box

    box = Box(xsize=2.0, ysize=0.1, zsize=0.2, frame=Frame.worldXY())
    B = Beam.from_box(box)
    # box center is at (0,0,0); beam frame origin should be at (-1, 0, 0)
    assert close(B.frame.point.x, -1.0)
    assert close(B.frame.point.y, 0.0)
    assert close(B.frame.point.z, 0.0)


def test_create_from_box_zero_length_raises():
    from compas.geometry import Box

    with pytest.raises(ValueError):
        Beam.from_box(Box(xsize=0.0, ysize=0.1, zsize=0.2))


def test_create_from_box_zero_width_raises():
    from compas.geometry import Box

    with pytest.raises(ValueError):
        Beam.from_box(Box(xsize=2.0, ysize=0.0, zsize=0.2))


def test_create_from_box_zero_height_raises():
    from compas.geometry import Box

    with pytest.raises(ValueError):
        Beam.from_box(Box(xsize=2.0, ysize=0.1, zsize=0.0))


def test__eq__():
    F1 = Frame(Point(0, 0, 0), Vector(1, 0, 0), Vector(0, 1, 0))
    F2 = Frame(Point(0, 0, 0), Vector(1, 0, 0), Vector(0, 1, 0))

    # checking if beams from identical input values are identical
    B1 = Beam(F1, length=1.0, width=0.1, height=0.17)
    B2 = Beam(F2, length=1.0, width=0.1, height=0.17)
    assert B1 is not B2

    # checking for numerical imprecision artefacts
    # algebraically it equals 0.17, but numerically 0.16999999999999993,  https://docs.oracle.com/cd/E19957-01/806-3568/ncg_goldberg.html
    h = 10.1 - 9.93
    B2 = Beam(F2, length=1.0, width=0.1, height=h)

    # checking if beams from equivalent imput values are identical
    B1 = Beam(F1, length=1.0, width=0.1, height=0.2)
    B2 = Beam.from_endpoints(Point(0, 0, 0), Point(1, 0, 0), z_vector=Vector(0, 0, 1), width=0.1, height=0.2)


def test_deepcopy(beam):
    B1 = beam
    B2 = copy.deepcopy(B1)

    assert B2 is not B1
    assert B2.frame is not B1.frame
    assert B2.width is B1.width


def test_serialization_beam_with_attributes(beam):
    beam.attributes["custom_attr"] = "test_value"
    beam.attributes["numeric_attr"] = 42

    deserialized = json_loads(json_dumps(beam))

    assert isinstance(deserialized, Beam)
    assert deserialized.attributes["custom_attr"] == "test_value"
    assert deserialized.attributes["numeric_attr"] == 42


def test_serialization_beam_with_attributes_sent_as_kwargs(beam):
    beam = Beam(Frame.worldXY(), length=1000.0, width=100.0, height=60.0, custom_attr="test_value", numeric_attr=42)

    deserialized = json_loads(json_dumps(beam))

    assert isinstance(deserialized, Beam)
    assert deserialized.attributes["custom_attr"] == "test_value"
    assert deserialized.attributes["numeric_attr"] == 42


def test_serialization_beam_with_joinery_processings(beam):
    cut = JackRafterCut()

    beam.add_feature(cut)

    deserialized = json_loads(json_dumps(beam))

    assert isinstance(deserialized, Beam)
    assert len(deserialized.features) == 0


def test_serialization_beam_with_nonjoinery_processings(beam):
    cut = JackRafterCut(is_joinery=False)

    beam.add_feature(cut)

    deserialized = json_loads(json_dumps(beam))

    assert isinstance(deserialized, Beam)
    assert len(deserialized.features) == 1
    assert deserialized.features[0].is_joinery is False


def test_serialization_beam_keeps_nonjoinery_processings_over_two_round_trips(beam):
    beam.add_feature(JackRafterCut(is_joinery=False))

    deserialized = json_loads(json_dumps(json_loads(json_dumps(beam))))

    assert len(deserialized.features) == 1


def test_serialization_of_nested_beam_preserves_modeltransformation():
    """`TimberElement.__data__` stores the *local* frame (`Frame.from_transformation(self.transformation)`), not
    `self.frame` (`Frame.from_transformation(self.modeltransformation)`, the world-composed frame with the whole
    ancestor chain baked in). For a beam nested under another element in the model tree, storing the world frame
    would double-apply the ancestor's transformation once the beam is reattached to its parent on deserialization.
    """
    model = TimberModel()
    parent = Beam(Frame(Point(5, 5, 5), Vector(1, 0, 0), Vector(0, 1, 0)), length=2, width=0.1, height=0.1)
    model.add_element(parent)
    child = Beam(Frame(Point(1, 0, 0), Vector(1, 0, 0), Vector(0, 1, 0)), length=1, width=0.05, height=0.05)
    model.add_element(child, parent=parent)

    expected_frame = child.frame  # world-composed: parent's frame combined with child's local placement

    model_copy = json_loads(json_dumps(model))
    parent_copy = next(e for e in model_copy.elements() if TOL.is_allclose(e.frame.point, parent.frame.point))
    child_copy = next(e for e in parent_copy.children)

    assert TOL.is_allclose(child_copy.frame.point, expected_frame.point)
    assert TOL.is_allclose(child_copy.frame.xaxis, expected_frame.xaxis)
    assert TOL.is_allclose(child_copy.frame.yaxis, expected_frame.yaxis)


# ==========================================================================
# Blank Extension & Transformation Tests
# ==========================================================================


def test_beam_length_consistency_after_add_blank_extension(beam):
    """Test that length remains consistent after adding blank extensions."""
    length_before = beam.length
    blank_length_before = beam.blank_length
    beam.add_blank_extension(0.1, 0.2, joint_key=1)

    assert length_before == blank_length_before  # those should be the same without extensions
    assert beam.length == length_before  # this should not change after adding extensions
    assert beam.blank_length != blank_length_before  # this should change after adding extensions


def test_add_blank_extension_with_joint_key(beam):
    """Test adding extension with joint_key."""
    beam.add_blank_extension(0.1, 0.2, joint_key=1)

    assert beam._blank_extensions[1] == (0.1, 0.2)
    start, end = beam._resolve_blank_extensions()
    assert start == 0.1
    assert end == 0.2


def test_add_extension_with_joint_key_none(beam):
    """Test adding extension with joint_key=None."""
    beam.add_blank_extension(0.1, 0.2)

    assert beam._blank_extensions[None] == (0.1, 0.2)


def test_add_multiple_extensions_different_joint_keys(beam):
    """Test adding multiple extensions with different joint_keys."""
    beam.add_blank_extension(0.1, 0.2, joint_key=1)
    beam.add_blank_extension(0.15, 0.05, joint_key=2)

    assert beam._blank_extensions[1] == (0.1, 0.2)
    assert beam._blank_extensions[2] == (0.15, 0.05)
    start, end = beam._resolve_blank_extensions()
    assert start == 0.15  # max of 0.1 and 0.15
    assert end == 0.2  # max of 0.2 and 0.05


def test_remove_specific_extension_by_joint_key(beam):
    """Test removing specific extension by joint_key."""
    beam.add_blank_extension(0.1, 0.2, joint_key=1)
    beam.add_blank_extension(0.15, 0.05, joint_key=2)

    beam.remove_blank_extension(joint_key=1)

    assert 1 not in beam._blank_extensions
    assert beam._blank_extensions[2] == (0.15, 0.05)


def test_remove_all_extensions(beam):
    """Test removing all extensions with joint_key=None."""
    beam.add_blank_extension(0.1, 0.2, joint_key=1)
    beam.add_blank_extension(0.15, 0.05, joint_key=2)

    beam.remove_blank_extension()

    assert beam._blank_extensions == {}


def test_resolve_blank_extensions_no_extensions(beam):
    """Test _resolve_blank_extensions with no extensions."""
    start, end = beam._resolve_blank_extensions()

    assert start == 0.0
    assert end == 0.0


def test_start_blank_extension_updates_blank(beam):
    """Test that adding start extension properly updates the blank geometry."""
    blank_before = beam.blank.copy()
    extension_amount = 50.0

    beam.add_blank_extension(extension_amount, 0.0, joint_key=1)
    blank_after = beam.blank.copy()

    # The blank length should increase by the extension amount
    expected_new_length = beam.length + extension_amount
    assert TOL.is_close(blank_after.xsize, expected_new_length)

    # Width and height should remain unchanged
    assert TOL.is_close(blank_after.ysize, blank_before.ysize)
    assert TOL.is_close(blank_after.zsize, blank_before.zsize)

    # The blank should shift to accommodate the start extension
    # Start extension moves the blank backward along the beam's x-axis
    expected_shift = extension_amount * 0.5  # Half the extension since blank is centered
    shift_vector = beam.frame.xaxis * expected_shift
    expected_center = blank_before.frame.point - shift_vector

    assert TOL.is_zero(blank_after.frame.point.distance_to_point(expected_center))

    # Verify blank_length property is updated correctly
    assert TOL.is_close(beam.blank_length, expected_new_length)


def test_transformation_when_removing_extensions(beam):
    """Test transformation updates automatically when extensions change."""
    # Get initial transformation
    transformation_before = beam.transformation

    # Add extension
    beam.add_blank_extension(0.1, 0.0, joint_key=1)
    transformation_with_extension = beam.transformation

    # Remove extension
    beam.remove_blank_extension(joint_key=1)
    transformation_without_extension = beam.transformation

    # Should be back to original
    assert transformation_without_extension == transformation_before
    assert transformation_with_extension == transformation_without_extension


def test_extension_to_plane(beam):
    """Test extension to a plane."""
    ref_frame_before_extension = beam.ref_frame.copy()

    plane = Plane(Point(0, 0, 0), Vector(-1.000, 0.000, 0.000))
    start, end = beam.extension_to_plane(plane)
    beam.add_blank_extension(start, end, joint_key=0)
    extension_start, extension_end = beam._blank_extensions.get(0)

    assert extension_start == beam.frame.xaxis.dot(Vector.from_start_end(plane.point, beam.frame.point))
    assert extension_end == 0.0
    assert beam.blank_length == beam.length + extension_start + extension_end
    assert ref_frame_before_extension.point != beam.ref_frame.point  # ref_frame should change after extension


def test_extension_to_frame(beam):
    """Test extension to a frame."""
    ref_frame_before_extension = beam.ref_frame.copy()

    plane = Frame.from_plane(Plane(Point(0, 0, 0), Vector(-1.000, 0.000, 0.000)))
    start, end = beam.extension_to_plane(plane)
    beam.add_blank_extension(start, end, joint_key=0)
    extension_start, extension_end = beam._blank_extensions.get(0)

    assert extension_start == beam.frame.xaxis.dot(Vector.from_start_end(plane.point, beam.frame.point))
    assert extension_end == 0.0
    assert beam.blank_length == beam.length + extension_start + extension_end
    assert ref_frame_before_extension.point != beam.ref_frame.point  # ref_frame should change after extension


def test_frame_from_transformation_sync():
    """Test that setting transformation updates the frame accordingly."""
    beam = Beam(frame=Frame.worldXY(), length=1000.0, width=100.0, height=60.0)

    # Create a transformation and set it
    new_transformation = Transformation.from_frame(Frame(Point(100, 200, 300), Vector(0, 1, 0), Vector(0, 0, 1)))
    beam.transformation = new_transformation

    # Frame should be updated to match the transformation
    expected_frame = Frame.from_transformation(new_transformation)
    assert beam.frame == expected_frame


def test_frame_after_transform(beam):
    """Test that frame updates correctly after setting transformation."""
    initial_frame = beam.frame.copy()
    initial_transformation = beam.transformation.copy()

    # Set a new transformation
    new_transformation = Translation.from_vector(Vector(10, 20, 30))
    beam.transform(new_transformation)

    expected_frame = initial_frame.transformed(new_transformation)
    expected_transformation = initial_transformation * new_transformation

    assert beam.frame == expected_frame
    assert beam.transformation == expected_transformation


def test_frame_unchanged_by_blank_extensions(beam):
    """Test that beam.frame is NOT affected by blank extensions (core beam definition preserved)."""
    original_frame = beam.frame.copy()
    original_transformation = beam.transformation.copy()

    # Add blank extensions (simulating joining operations)
    beam.add_blank_extension(50.0, 30.0, joint_key=1)
    beam.add_blank_extension(25.0, 15.0, joint_key=2)

    start, _ = beam._resolve_blank_extensions()

    # Transformation changes due to extensions
    assert beam.transformation == original_transformation

    # Frame should remain completely unchanged
    assert beam.frame == original_frame


# ==========================================================================
# Geometry Computation Tests
# ==========================================================================


def test_reset_computed_when_adding_features(mocker):
    mocker.patch("compas_timber.elements.Beam.compute_elementgeometry", return_value=mocker.Mock())
    b = Beam(Frame.worldXY(), length=1.0, width=0.1, height=0.2)

    b.geometry

    assert b._geometry is not None
    b.add_features(mocker.Mock())

    assert b._geometry is None


def test_compute_geometry_without_features(beam, mocker):
    """Test geometry hasn't applied features."""
    # Mock the geometry creation but not the feature application
    mocker.patch("compas_timber.elements.beam.Brep.from_box", return_value=mocker.Mock(spec=Brep))

    mock_feature = JackRafterCut(is_joinery=False)
    mock_feature.apply = mocker.Mock(wraps=mock_feature.apply)

    beam.add_feature(mock_feature)

    beam.compute_elementgeometry(include_features=False)

    # Check that apply was not called for this feature
    mock_feature.apply.assert_not_called()


def test_geometry_with_features(beam, mocker):
    """Test geometry applies features when requested."""
    # Mock the geometry creation but not the feature application
    mocker.patch("compas_timber.elements.beam.Brep.from_box", return_value=mocker.Mock(spec=Brep))
    merge = mocker.patch("compas_timber.elements.beam.brep_with_merged_faces")

    mock_feature = JackRafterCut(is_joinery=False)
    mock_feature.apply = mocker.Mock(wraps=mock_feature.apply)

    beam.add_feature(mock_feature)

    beam.compute_elementgeometry(include_features=True)

    # Check that apply was called for this feature
    mock_feature.apply.assert_called()
    # and the faces of the cut geometry merged once
    merge.assert_called_once()


def test_add_feature_with_list_does_not_nest(beam):
    """A list passed to the singular add_feature is normalised, not stored as a nested list (#823)."""
    cut = JackRafterCut(is_joinery=False)

    beam.add_feature([cut])

    assert beam.features == [cut]


def test_add_feature_clears_cached_attributes(beam):
    # Force computation of cached attributes by accessing them
    _ = beam.blank
    _ = beam.ref_frame

    # Verify the attributes are cached (not None)
    assert beam._blank is not None
    assert beam._ref_frame is not None

    beam.add_feature(JackRafterCut(is_joinery=False))

    # Verify the cached attributes have been reset to None
    assert beam._blank is None
    assert beam._ref_frame is None
    assert beam._geometry is None


def test_add_blank_extension_clears_cached_attributes(beam):
    # Force computation of cached attributes by accessing them
    _ = beam.blank
    _ = beam.ref_frame

    # Verify the attributes are cached (not None)
    assert beam._blank is not None
    assert beam._ref_frame is not None

    beam.add_blank_extension(10.0, 20.0)

    # Verify the cached attributes have been reset to None
    assert beam._blank is None
    assert beam._ref_frame is None
    assert beam._geometry is None


def test_transform_invalidates_cached_timber_attributes(beam):
    """Test that calling transform() correctly invalidates cached timber-specific attributes."""
    # Force computation of cached timber attributes by accessing them
    original_blank = beam.blank
    original_ref_frame = beam.ref_frame

    # Verify attributes are cached (not None)
    assert beam._blank is not None
    assert beam._ref_frame is not None

    # Apply a transformation
    translation = Translation.from_vector(Vector(100, 200, 300))
    beam.transform(translation)

    # Verify cached attributes have been reset to None
    assert beam._blank is None
    assert beam._ref_frame is None

    # Verify that accessing the properties after transformation returns new values
    new_blank = beam.blank
    new_ref_frame = beam.ref_frame

    # The geometries should be different (transformed)
    assert new_blank.frame != original_blank.frame
    assert new_ref_frame.point != original_ref_frame.point
    assert not TOL.is_close(new_blank.frame.point.distance_to_point(original_blank.frame.point), 0.0)


def test_add_extend_start_feature():
    start = Point(0.0, 0.0, 0.0)
    end = Point(1.0, 0.0, 0.0)
    beam = Beam.from_endpoints(start, end, 0.06, 0.12)
    beam.add_blank_extension(start=0.10, end=0.0)

    assert close(beam.blank.xsize, 1.1)


def test_add_extend_end_feature():
    start = Point(0.0, 0.0, 0.0)
    end = Point(1.0, 0.0, 0.0)
    beam = Beam.from_endpoints(start, end, 0.06, 0.12)

    beam.add_blank_extension(start=0.0, end=0.10)

    assert close(beam.blank.xsize, 1.1)
    # TODO: assert was extended at end and not at start


def test_extend_both_start_end():
    start = Point(0.0, 0.0, 0.0)
    end = Point(1.0, 0.0, 0.0)
    beam = Beam.from_endpoints(start, end, 0.06, 0.12)

    beam.add_blank_extension(start=0.10, end=0.10)

    assert close(beam.blank.xsize, 1.2)


def test_accumulate_extension():
    start = Point(0.0, 0.0, 0.0)
    end = Point(1.0, 0.0, 0.0)
    beam = Beam.from_endpoints(start, end, 0.06, 0.12)
    beam.add_blank_extension(start=0.0, end=0.10)
    beam.add_blank_extension(start=0.0, end=0.20)

    # max extension is used
    assert close(beam.blank.xsize, 1.20)


def test_remove_parametric_extension():
    start = Point(0.0, 0.0, 0.0)
    end = Point(1.0, 0.0, 0.0)
    beam = Beam.from_endpoints(start, end, 0.06, 0.12)
    beam.add_blank_extension(start=0.0, end=0.10)

    assert close(beam.blank.xsize, 1.10)
