# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

### Breaking

* Fasteners moved from `compas_timber.elements` to the new `compas_timber.fasteners` module and were redesigned. Removed `compas_timber.elements.Fastener`, `FastenerTimberInterface`, `BallNodeFastener` and `PlateFastener`; use a `FastenerSystem` (`PlateFastenerSystem`, `ScrewFastenerSystem`, `DowelFastenerSystem`, `BallNodeFastenerSystem`) bound to a joint's `fastener_anchors` instead.
* `TButtJoint` no longer takes a `fastener` argument. Create the joint, then bind a `FastenerSystem` to `joint.fastener_anchors` and add the result with `TimberModel.add_fastener()`.
* `BallNodeJoint` is now constructed from `*elements` and an optional `BallNodeFastenerParameters`; `BallNodeJoint.create()` builds and adds its ball-node fastener.
* JSON and protobuf data containing fasteners saved with 3.0.0 is not compatible and must be recreated.

### Added
* Added a minimal example of each new BTLx processing to `examples/fabrication` and the page BTLx Processings to the docs.
* Added the remaining processings of BTLx 2.3 to `compas_timber.fabrication`: `RidgeValleyCut`, `SawCut`, `TriangleCut`, `Chamfer`, `Planing`, `Sphere`, `Marking`, `HipValleyRafterNotch`, `LogHouseHalfLap`, `LogHouseJoint`, `LogHouseFront`, `House`, `HouseMortise`, `JapaneseTenon`, `JapaneseMortise`, `ScarfJoint`, `Dovetail`, `TyroleanDovetail`, `ProfileFront`, `ProfileCambered`, `RoundArch`, `ProfileHead`, `SawContour`, `MillContour`, `NailContour`, `CrampContour`, `ScrewContour`, `PenContour`, `GlueArea`, `PlaningArea`, `PlasterArea`, `InsulationArea`, `LockoutArea`, `FreeSurface`, `PatternContour`, `ProcessingGroup`, `Connector` and `Variant`.
* Added `ParametricProcessing`, a base class which derives validated properties, `__init__`, `__data__`, `scale()` and `apply()` of a processing from its `ATTRIBUTE_MAP`.
* Added `default`, `limits`, `choices`, `scales` and `multiple` to `AttributeSpec`.
* Added `brep_edge_indices_along` to `compas_timber.geometry`.
* Added `brep_with_merged_faces` to `compas_timber.geometry`. The geometry of a `Beam` now has the pieces of a face which several cuts leave in one plane merged into one.
* Added `brep_difference`, `brep_from_extruded_face` and `rounded_brep_from_outlines` to `compas_timber.geometry`, and the `rounded` argument of `DualContour`. In Rhino, curved walls are now cut as curved faces instead of many flat ones, a boolean which fails at one tolerance is tried at others, and the volume of a cut element is only computed where a cut leaves several pieces: cutting `XRotationalLapJoint` takes seconds instead of minutes.
* Added reading and writing of nested processings, repeated elements and types with their own `from_xml` to `BTLxReader` and `BTLxWriter`.
* `BTLxWriter` now numbers each part's processings so that `ProcessID` is unique within the part and never 0. Previously duplicates were emitted and rejected by consumers.
* `BTLxWriter` now declares BTLx version 2.3.0 instead of 2.0.0, and takes a `version` argument to declare another. `xsi:schemaLocation` is derived from it, so the two can no longer disagree.
* Added `NurbsContour`, a contour of NURBS curves and/or straight lines. It is handed to a `FreeContour` and serializes to the same `<Contour>` element, with `<NURBS>` children.
* Added `FreeContour.from_nurbs_curves_and_element()`, which builds a `FreeContour` from a `NurbsCurve`, or a connected sequence of curves and lines, lying on one of an element's reference sides.
* Added `knotvector_to_btlx()`, `knotvector_from_btlx()` and `nurbs_curve_from_btlx()`, converting between the standard (`count + degree + 1`) knot vector and the reduced (`count + degree - 1`) form BTLx uses.
* `BTLxReader` now deserializes `<Contour>` elements containing `<NURBS>` segments into a `NurbsContour`.
* Added `NurbsContour.to_contour()` and the `tessellate` argument of `BTLxWriter`, which writes every NURBS contour in the model as straight `Line` segments for consumers that do not support them, such as Lignocam's BtlViewer. The model is left alone, and writing NURBS stays the default.
* Added `split_nurbs_curve()`, Boehm knot insertion in homogeneous coordinates so that rational curves survive. `NurbsContour` uses it on closed curves, which BTLx cannot express as one segment.

* `brep_edge_indices_not_parallel_to_plane()` and `brep_from_box_with_rounded_corners()` in `compas_timber.geometry`.
* Added `examples/model/0014_joint_explorer.py`, an interactive COMPAS viewer app to pick a beam joint type and change its parameters with sliders.
* Added `TRotationalTenonMortiseJoint`: a hooked tenon in the main beam's cross section, swung into a mortise in the cross beam's face by turning the main beam about `rotation_axis`, which runs along it. The joint goes together from the cross beam's top or bottom face, like a dovetail. On top of the parameters of `TTenonMortiseJoint` it takes `rotation_radius`, `axis_offset` (which, with `start_y`, places the axis in the main beam's cross section), `taper_angle` (degrees, 0 by default: the rotational counterpart of the `cone_angle` of `TDovetailJoint`, shared with `XRotationalLapJoint`), by which both flanks turn off the arcs about the axis where they meet the tip, widening the tenon towards its start (`start_width` gives how wide; a `taper_angle` too large for the layout is reported with the largest which fits), `end_mill` (`EndMillType.FLAT` or `DOVETAIL`), `tool_angle` and `tool_diameter`, which reports a mortise narrower than the end mill or tip corners tighter than it. The mortise is milled into the cross beam's face and the tenon out of the main beam's end, as `FreeContour` processings whose arcs are exact NURBS curves. A main beam at an angle still turns about an axis along it: its end stays flush with the cross beam's face, the tenon reaching out of it along the main beam, milled out of the main beam's end with a `DualContour` down to the slanted shoulder, and the mortise is the tenon's shape: a `DualContour` from the cross beam's face down to the tenon's square end, its walls following the main beam, tilted to the face as with a conical tool. `release_angle` gives the turn which brings the tenon out of the cross beam, `return_angle` the one at which it would come round to it again.
* Added a guide to `TRotationalTenonMortiseJoint` to the documentation: getting it, its parameters and errors, fabrication and the joint explorer.
* Added `flip_axis` to `TRotationalTenonMortiseJoint`, which puts the rotation axis on the other side of the main beam: a beam with this tenon at both ends can only be turned in with it at one of them.
* Added `examples/Grasshopper/rotational_joints.py`, a script with all parameters of `XRotationalLapJoint` and `TRotationalTenonMortiseJoint` for a Python component of Grasshopper, and a guide to using the two joints in other workflows.
* Added `examples/Grasshopper/timber_grid`, a complete workflow in Grasshopper: beams from centerlines, joints designed in the joint explorer, the model and its BTLx, an assembly simulation and a planner of CNC toolpaths.
* Added `brep_difference_largest`, `scale_to_millimetres` and `scaled_brep` to `compas_timber.geometry`.
* Added `XRotationalLapJoint`: a cross lap swung together by turning the male beam about an axis along it, `rotation_radius` from its centerline at the female beam's lap face, which leaves the female beam a hook holding the male beam down. The floor is tilted by `angle`, its middle `cut_plane_bias` of the way down the male beam, and is shaped by `section`, any polygon which every line across it along the floor crosses once and which has some width at both ends, where the tongue joins the rest of the male beam (a rectangle by default); `flip_lap_side` and `flip_axis` choose the female beam's face and the side of the axis. The faces are numbered 1 (floor), 2 (wall around the hook) and 3 (outer wall), and lettered A, B, ... where the corners of the section split a wall in stretches. The female beam gets a `FreeContour` per stretch (exact arcs, or a `DualContour` along the hyperboloids where the stretch changes along the width, its outer wall tangent to them); the male beam a `Pocket` for the floor, `FreeContour` clearances where the section does not reach the ends of the floor (in an extended lap only at the far end: its walls around the hook carry on until they leave the beam), reaching 1/1000 of the male beam's width into the tongue, and `FreeSurface` walls (Face 2 from its top, Face 3 from its bottom). With a `taper_angle` (degrees, 0 by default, as for `TRotationalTenonMortiseJoint`), the walls are arcs about centres moved along the lap face instead of the axis, turning `taper_angle` off the arcs about the axis where they meet the floor: they meet the lap face where they would without it, the floor gets shorter at both ends, and the tongue has play all through the swing and seats only at its end, while the hook still holds it down. `release_angle` gives the turn which frees the male beam: from whichever end of the floor comes out last. The beams must cross at right angles, the male beam within the female beam's height. With `extended`, the section is split across the width into three segments: the middle one keeps the floor, while in the outer ones the walls run along their arcs (about the axis, or the centres of a taper) from the lap face down through the female beam's bottom, so that the female beam is held together by the middle segment only and the male beam keeps a band through its full height there. A section of three or more stretches is split at its own corners, its first and last stretch being the outer segments, any other by `segments`, the proportions of the outer, middle and outer segment along the section's Y (1 : 1 : 1 by default). The section is fitted into the crossing of the beams so that neither beam is cut outside it: the near side of all three segments alike is moved towards its far side, whose outer wall meets the lap face at the male beam's far edge (or, without `keep_angles`, the section is scaled along the floor), until the wall around the hook, carried on down in the outer segments, runs just inside the crossing's bottom corner by the axis, so that the walls of the middle segment carry on those of the outer ones without steps. The male beam must therefore reach the female beam's bottom. Those female `FreeContour` processings run from below the female beam and have no floor (Faces 2A, 3A), the male `Pocket` reaches across the middle segment only, and the male `FreeSurface` walls of the outer segments run down through the male beam, those of stretches the segments split being one (Face 2A-C). An extended lap's `rotation_radius` defaults to the male beam's width, or more where the walls of the outer segments need it to reach through the female beam, or the sides of a section with `keep_angles` to leave a tongue between them; a radius too small for that is reported, with one that fits, and whether a smaller or larger `taper_angle` would help.
* Added `keep_angles` to `XRotationalLapJoint`, on by default: the `section` is no longer stretched to the floor, which changes its angles, but scaled evenly to the female beam's width, only the distance between its far and its near side being fitted. The slanting walls then lean against the rotation axis as the section's edges do against its Y, so that a section drawn after a dovetail cutter can be milled with it. The joint explorer has a tick box for it, shows the section as it lies on the floor, to scale, and lists the angles of its slanting walls, as drawn and as cut.
* Added `XRotationalLapJointData` to the protobuf messages of the joints, and `rounded` to that of `DualContour`: models with an `XRotationalLapJoint` can be written as protobuf.
* Added `XRotationalLapJoint` to the joint explorer (`examples/model/0014_joint_explorer.py`), with a choice of sections, a Taper angle slider (as for `TRotationalTenonMortiseJoint`, whose Profile choice and Start width slider it replaces there), swinging the male beam out about the rotation axis. The explorer now lists the name of a feature beside its type, and takes the name of the joint to start with as an argument. With `--sections <file>` it also offers the sections in a JSON file, watching it and showing a section as soon as it changes, with an outline of the section picked; `examples/Grasshopper/rotational_lap_sections.py` writes the closed polylines drawn on a Rhino layer to such a file, called from a Python 3 Script component as `rotational_lap_sections.update(ghenv.Component, run=run)`. A "Show BTLx processings" tick box draws what each processing removes from the uncut blank on its own, in a colour per processing that the list of features names, with the beams as outlines. For the rotational lap, an "Extended" tick box and a choice of segments (auto, 1 : 1 : 1, 1 : 2 : 1, ...), the outline of the section hatching its outer segments. With `--designs <folder>`, the explorer designs the joint families of a structure: it watches `families.json` in the folder (each family's joint type, beam settings, the parameters the structure sets, and its joints), and a Family and a Joint dropdown set the joint type and the beams, locked, and save the parameters given to `designs.json` there, as the family's design or as how a single joint differs from it.
* `BTLxProcessing.name` can now be set: it labels the processing, is written as its `Name` in BTLx, where the processing's type was always written before, and is kept in its data. The element's tag is still the type.
* Added `compas_timber.fasteners` with `FastenerSystem` (a staged, model-independent fastener definition), `Fastener` (the resolved model element) and `FastenerPart` (its parts, applying their own fabrication features).
* Added `FastenerAnchor`, `FastenerAnchors` and `AnchorKind`, which a joint publishes through its `fastener_anchors` property to say where a fastener may attach. `TButtJoint` and `BallNodeJoint` publish anchors.
* Added fastener types `RectangularPlate` / `PlateHole` with `PlateFastenerSystem`, `Screw` with `ScrewFastenerSystem`, `Dowel` with `DowelFastenerSystem`, `BallNodeCore` / `BallNodeRod` / `BallNodePlate` with `BallNodeFastenerSystem` and `BallNodeFastenerParameters`, and `GeometryPart` for arbitrary geometry.
* Added `TimberModel.add_fastener(fastener, elements)`, which adds the fastener and its parts to the model tree and references the fastener on the graph edges between the fastened elements, and `TimberModel.process_fasteners()`, which applies the fasteners' features and returns `FastenerApplicationError`s.
* Added protobuf messages for the new fastener types, including the `FastenerSystem` subclasses.
* Added `StructuralSurface` and `StructuralSurfaceLine` to `compas_timber.structural`: the analytical mid-surface of a plate, and a line on such a surface (e.g. where two plates are connected). Both implement `__data__` and reference their parent plate and surface by guid instead of embedding them; `TimberModel` restores the object references when it is deserialized.
* Added `PlateSurfaceGenerator`, `PlateConnectionGenerator`, `SimplePlateSurfaceGenerator`, `SimplePlateConnectionGenerator` and `PlateStructuralElementSolver` to `compas_timber.structural`, which create structural surfaces for plates and connection lines for their joints. `SimplePlateSurfaceGenerator` stretches a plate's mid-surface at the joined edge (from the joint's segment index) onto the other plate's mid-plane, and running the solver again replaces the surfaces and lines it stored before.
* Added `TimberModel.add_plate_structural_surfaces()`, `TimberModel.get_plate_structural_surfaces()`, `TimberModel.remove_plate_structural_surfaces()`, `TimberModel.add_structural_surface_lines()` and `TimberModel.remove_structural_surface_lines()`.
* Added plate structural surfaces to `StructuralGraph.from_model()`, with `StructuralGraph.surfaces`, `StructuralGraph.surface_boundary_edges`, `StructuralGraph.surface_connection_edges` and `StructuralGraph.surface_lines()`.
* Added `effective_centerline()` to `compas_timber.structural`, which returns a beam's centerline extended by its blank extensions, up to `max_structural_extension` (300 mm by default), for structural use only.
* Added the `StructuralSurfaceData` and `StructuralSurfaceLineData` protobuf messages.

### Changed
* Changed `BTLxReader` to discover every processing with a `PROCESSING_NAME`, instead of only those without subclasses.
* Fixed `Tenon` and `Mortise` shapes being compared by identity, which failed for values read from a BTLx file.
* Fixed `DovetailMortise.scale()` raising a `TypeError`.
* Fixed `BTLxWriter` dropping the subprocessings of a processing in a model in meters.
* Fixed `BTLxPart.shape_strings` raising `ValueError` on a face of the part's geometry without area, such as a sliver a boolean operation leaves between faces lying on one another: it skips faces with fewer than three corners before reading their frame, as it already left them out of the shape, and faces whose corners, but for fewer than three, coincide, which have no frame.
* `FreeContour.get_ref_face_index()` now tests every contour point against each reference side, instead of fitting a plane to three of the points, which raised `ZeroDivisionError` when they were near collinear. It is stricter: all points must now lie on the side, not just the first.
* `NurbsContour.to_brep` keeps the NURBS segments exact: the contour bounds a planar face extruded by the depth, instead of a solid of its tessellated polyline with a flat face per straight piece. Inclined walls, curves crossing themselves and backends without faces from curves still fall back on the tessellation.

* Fixed `Tenon` leaving out the tenon, so the main beam of a `TTenonMortiseJoint` or `LTenonMortiseJoint` was cut flush: the tenon volume was trimmed with the beam's model-space `ref_sides` after it was moved to beam-local coordinates.
* Fixed `Tenon`, `Mortise`, `DovetailTenon` and `DovetailMortise` not applying any shape other than `square`, including the default `round`: they passed edge objects to `Brep.fillet`, which takes edge indices, and the feature was dropped into `debug_info`. Edges are now selected by direction instead of their position in `Brep.edges`, and a `round` shape whose radius is half the tenon width is built from cylinders, which a fillet cannot produce. A `shape_radius` larger than half the smaller side of the cross-section is reduced to it.
* `FreeSurface` volumes fall back to `FreeSurface.TESSELLATION_COUNT` planar pieces per curved direction of the surface where the Brep backend cannot extrude a NURBS face, as the Rhino backend of `compas_brep`, instead of raising `ValueError`.
* `BTLxReader` leaves the `name` of a processing unset where its `Name` is its type, which the `BTLxWriter` writes for a processing without a name of its own.
* `Contour.to_brep()` (and so the geometry of a `FreeContour` or `NurbsContour`) raises `ValueError` where the inclined walls of a closed contour meet before its depth, instead of making a straight prism.
* Fixed `TBirdsmouthJoint` with a `mill_depth` raising `TypeError` in `process_joinery()` by passing `is_pocket` to `Lap.from_plane_and_beam()`, which no longer takes it.
* Fixed `StepJoint` with a `heel` or `double` step shape producing a list instead of a `Brep`, which made `Beam.geometry` raise `AttributeError`.
* Raised the minimum `compas_brep` version to 0.4.1, the first version whose `Brep.fillet` picks edges by their index in `Brep.edges`.
* Fixed `Contour.to_brep()` (and so `FreeContour` and `NurbsContour` geometry) with inclined walls failing on curves: the walls of the short segments a curve is tessellated into were moved along their nearly parallel neighbours. Each corner is now where the walls of the two segments meeting there cross, and a segment too short for walls leaning into a convex corner shrinks to a point. Polygons give the same result as before.
* `brep_from_outlines()` accepts outlines which repeat a point: the side face there is a triangle.
* `brep_from_outlines()` accepts outlines whose planes are not parallel, as long as each is planar and they are not square to each other, and `DualContour.to_brep()` moves its contours apart along the lines between them, so that a `DualContour` whose associated contour lies on a tilted plane makes a solid with planar sides.
* Fixed `FreeContour.from_top_bottom_and_elements()` ignoring a `ref_side_index` of 0 and looking for the reference side itself.
* `brep_from_outlines()` moves an outline lying a little off its plane, as one read from a BTLx file, whose coordinates are rounded, onto it, and makes a side face whose corners then do not quite lie in one plane of two triangles, so that a `DualContour` on a tilted plane read from a BTLx file gets its geometry.
* Fixed `DualContour.scale()` (and so `scaled()`, which the `BTLxWriter` uses for a model in metres) leaving its contours unscaled, and multiplying `depth_bounded` by the factor.
* Fixed `DovetailMortise` failing to round a mortise limited at its top and open at its bottom: it read `length_limited_top`, which only `DovetailTenon` has, instead of its `limitation_top`.
* Changed `PlateHole` to a `FastenerPart`. Holes are now child parts of their `RectangularPlate` in the model tree, and each hole applies its own `Drilling`. `RectangularPlate.holes` is a read-only view over those children, and holes are no longer part of `RectangularPlate.__data__` or `RectangularPlateData`; `PlateHoleData` is now an `ElementData` element. A hole has no geometry of its own (`geometry` is `None`), and the cylinder cut out of the plate is `PlateHole.cutting_geometry`.
* Changed `Fastener.add_part()` and `FastenerPart.add_part()` to add the part to the model tree right away when the fastener or part is already in a model.
* Fixed `RectangularPlate` silently dropping hole drillings that failed. A hole now only drills the elements its drill line crosses, and any other drilling error is reported by `TimberModel.process_fasteners()` as a `FastenerApplicationError`, which now also wraps `FeatureApplicationError`.
* Fixed `RectangularPlate` keeping stale cached geometry after a hole was added.
* Fixed `ScrewFastenerSystem` losing its `Screw` objects (turned into plain dicts) when serialized or copied.
* Removed a dead frame assignment in `TButtJoint.fastener_anchors`.
* `SimpleBeamSegmentGenerator` now splits beams at the closest points between the centerlines of each joint interaction and at the points in the beam's `support_points` attribute, along the beam's `effective_centerline()`. Interactions with elements that have no centerline, such as fasteners, are skipped.
* `SimpleJointConnectorGenerator` now connects the beams' `effective_centerline()`s, and takes `max_candidate_connector_distance` (10 mm by default) and `use_candidate_connectors` to limit or skip connectors derived from joint candidates.
* Fixed `BTLxProcessing.__data__` and the protobuf processing messages not saving `is_joinery`: a user's own feature was read back as joinery and lost on the next save.
* Fixed `brep_difference` ending the Python process where OpenCascade fails and returns a null shape: it tries again with a very slightly smaller cutter, also where nothing was removed although the cutter left its outline, and else raises `BrepError`.
* Fixed `Beam` geometry with `FreeContour` or `FreeSurface` processings in a model in meters, whose cuts are too fine for the tolerance of OpenCascade there: such a beam is cut in millimeters and scaled back.
* Fixed `FreeContour` keeping the first piece of a beam it cuts in two instead of the largest, and reporting a failed cut as a `FeatureApplicationError`.
* Fixed `brep_from_outlines` returning a solid turned inside out for some outlines, which removed all but the cut when subtracted.

### Removed


## [3.0.2] 2026-11-18

### Added

### Changed

* Fixed `ValueError` from zero-length vectors with COMPAS 2.16 in `is_polyline_clockwise`, `combine_parallel_segments` and perpendicular `Drilling`.

### Removed


## [3.0.1] 2026-11-17

### Added

### Changed

* Fixed `get_brep_loop_vertex_indices()` ignoring edge direction, which twisted plates and panels made with `from_brep()`.

### Removed


## [3.0.0] 2026-11-10

### Breaking

* `Plate`, `Panel` and `Layer` take a `frame` argument next to `plate_geometry` (defaults to world XY). `PlateGeometry` now holds only local outlines; its `frame` attribute and argument are removed.
* Replaced `PlateGeometry.from_global_outlines()` with `compas_timber.elements.global_outlines_to_local()`, and `PlateGeometry.from_frame_and_dims()` with `PlateGeometry.from_dims()`.
* `Plate`, `Panel` and `Layer` raise `ValueError` when scaled, sheared or mirrored.
* A nested `Panel`'s `transformation` is relative to its parent again, like every other element. Use `TimberModel.add_element(..., keep_world_placement=True)` to nest a panel built in world coordinates.
* `LMiterJoint.miter_plane` takes a `CutPlaneSpec`. Removed `MiterPlaneSpec`, `LMiterJoint.miter_plane_args()`, and `decompose_plane_to_ref_side()`, `plane_from_ref_side_angles_offset()` and `decompose_plane_to_ref_side_angles()` from `compas_timber.connections.utilities`; use `CutPlaneSpec.from_plane(beam, plane)`.
* `JointCandidate` and `PlateJointCandidate` no longer subclass `Joint` / `PlateJoint`, and no longer have the joint members they inherited (e.g. `PlateJointCandidate.plates`, `a_planes`, `b_planes`). Check `isinstance(obj, JointCandidate)` instead.
* `JointCandidate`'s constructor is now `(element_a, element_b, topology, location, distance, ...)`; pass `distance` by keyword.
* `TimberModel.process_joinery()` arguments are keyword-only.
* `CutPlaneSpec` is constructed from a `local_frame` instead of `(ref_side_index, angle, offset)`; build one with `from_plane()`, `from_butt_plane()` or `from_back_plane()`.
* Removed `reset_computed_properties()` and `clear_model_dependent_cache()`; use `clear_element_cache()` and `clear_model_cache()` from `compas_timber.base`. Also removed the `reset_timber_attrs` decorator.
* Removed the deprecated `compas_timber.elements.features` module, with `BrepSubtraction`, `CutFeature`, `DrillFeature` and `MillVolume`.
* `compas_timber.model` no longer re-exports `JointTopology`, `PlateJoint`, `PanelJoint`, `PlateJointCandidate` and `PlateConnectionSolver`; import them from `compas_timber.connections`.
* Custom joints must record every feature they add in `self.features`: `process_joinery()` now clears each joint's features and extensions before recomputing them.
* `FeatureApplicationError` raised by `BTLxProcessing.apply()` carries geometry in model coordinates instead of element-local ones.
* JSON data saved with 2.2.0 containing plates, panels, layers or a `CutPlaneSpec` is not compatible and must be recreated.
* The `compas_timber_pb` plugin is now part of compas_timber as `compas_timber.proto`. Uninstall the plugin; data serialized with it can't be loaded.

### Added

* Protobuf serialization for all compas_timber types, up to a whole `TimberModel`, via `compas_pb.pb_dump_bts()` / `pb_load_bts()`. Each release also publishes the `.proto` schema and generated bindings for C++, C#, Java, Objective-C, PHP, Ruby and TypeScript.
* Panel layers: `Layer`, `LayerDefinition` and `LayerStructure` in `compas_timber.elements`. Assign one with `Panel.layer_structure` and add its layers to the model with `Panel.merge_layer_structure(model)`, then use `Panel.layers`, `exterior_layer`, `core_layer`, `interior_layer`, `get_leaf_layers()` and `TimberModel.layers`.
* `CompositeJoint`, a joint made of several pairwise joints, for connecting three or more elements.
* `TimberModel.get_joint()`, `TimberModel.get_joint_candidate()`, `TimberModel.unpromoted_joint_candidates`, and a `joints_to_process` parameter on `TimberModel.process_joinery()`.
* `keep_world_placement` parameter on `TimberModel.add_element()`.
* `Joint.reset_location()`, `Joint.clear_features()` and `Joint.clear_extensions()`.
* `BirdsMouth` processing in `compas_timber.fabrication`.
* `get_connection_candidate()` in `compas_timber.connections`.
* `brep_from_outlines()`, `brep_difference_first()`, `brep_union_first()` and `brep_intersection_first()` in `compas_timber.geometry`.
* `debug_info` attribute on elements.
* `Text.grooves_for_element()`.

### Changed

* `Text.apply()` engraves the text into the element, and letters are now evenly spaced.
* `process_joinery()` can be called repeatedly without accumulating features or extensions.
* Removing a joint or an element, or replacing a joint with `add_joint()`, removes the features and extensions that joint added, and nothing else.
* `connect_adjacent_beams()`, `connect_adjacent_plates()` and `connect_adjacent_panels()` replace the joint candidates between the given elements and no longer remove existing joints.
* Joint cutting planes and an explicitly set `Joint.location` follow the elements when they move.
* Panel edge extensions also apply to the panel's layers.
* `TimberElement.add_feature()` accepts a list of features.
* BTLx files record the compas_timber version in `ProgramVersion`.
* Requires `compas_brep >= 0.4.2` and `compas_pb >= 1.2.0`.
* Fixed nested elements, and plates, panels and layers, being misplaced after deserialization.
* Fixed child elements not following their parent when it is transformed.
* Fixed `TimberModel.transform()` failing on models with a `Panel`.
* Fixed custom `LMiterJoint` miter planes shifting when the beam's start is extended.
* Fixed plates whose outline normal points in −Z getting a wrong frame, and plate geometry with inconsistently oriented faces.
* Fixed `Text.create_text_curves_for_element()` raising `FileNotFoundError` in installed packages.
* Fixed `SimpleScarf` failing with `compas_brep`, and its wrong BTLx `StartX` at the beam end.
* Fixed `Pocket`, `Lap` and `BTLxPart.shape_strings` failing with `compas_brep`, and `Pocket.from_volume_and_element()` / `Lap.from_volume_and_beam()` modifying the input volume. `Pocket.apply()` now raises a clear error when the pocket lies outside the element.
* Fixed `LFrenchRidgeLapJoint` assigning a wrong `RefPosition` at 90°.
* Fixed `PlateMiterJoint` failing on parallel plates.
* Fixed some joints raising `TypeError` instead of `BeamJoiningError`.
* Fixed `Beam.remove_blank_extension()` raising `KeyError` for a joint that never extended the beam.
* Fixed `Opening` geometry outside Rhino, and more robust `Contour` / `DualContour` solids.
* Fixed `Layer.attributes` and the `shape` of `Tenon` / `Mortise` being lost on serialization.
* Loading a jointed model no longer emits a `DeprecationWarning`.
* `process_joinery()` reports any error raised by a joint as a `BeamJoiningError` instead of aborting and leaving other joints without features.
* Fixed `TTenonMortiseJoint`, `LTenonMortiseJoint`, `TOliGinaJoint` and `TDovetailJoint` failing in some orientations with "Angle must be between -180.0 and 180.0".
* Fixed `LMiterJoint(cutoff=True)` always failing.
* Fixed `TLapJoint`, `XLapJoint`, `LLapJoint` and `LFrenchRidgeLapJoint` on coplanar beams cutting through the full beam height when processed again after the beams moved.
* Fixed `Lap` exporting a wrong `Inclination` for some beam orientations.
* Fixed `TimberModel.copy()` failing once any element's geometry was computed.
* Fixed BTLx export of `TDovetailJoint` failing in models designed in meters.

### Removed


## [2.2.0] 2026-07-02

### Added

* Added `CutPlaneSpec` — beam-relative cutting plane for butt/back cuts `(ref_side_index, angle, offset)`. Build with `from_butt_plane()` / `from_back_plane()`, resolve with `.to_plane(beam)`.
* Added `MiterPlaneSpec` — beam-relative cutting plane for miter cuts `(ref_side_index, angle_x, angle_y, offset)`. Build with `from_plane(beam_a, beam_b, plane)`, resolve with `.to_plane(beam)`.
* Added `butt_plane_spec` parameter to `ButtJoint`, `LButtJoint`, and `TButtJoint`; `back_plane_spec` to `LButtJoint`; `miter_plane` to `LMiterJoint` — all accept the new spec types above.
* Added `orientation` parameter to `PlateGeometry.from_global_outlines`, `Panel.from_outlines`, `Panel.from_outline_thickness`, `Panel.from_face_thickness`, `Panel.from_brep`, `Plate.from_outlines`, `Plate.from_outline_thickness`, `Plate.from_face_thickness`, and `Plate.from_brep`. When provided, the vector is projected onto the element's plane and used to control the direction of the local coordinate frame, overriding the frame determined automatically from the input outlines.* Added `SimpleScarf` BTLx processing class to `compas_timber.fabrication` for generating simple scarf joint machining operations, including optional drill holes (0, 1, or 2).
* Added `ISimpleScarf` joint class to `compas_timber.connections` for joining two parallel beams (Topology I) with a simple scarf joint.
* Added unit tests for `ISimpleScarf`, `SimpleScarf`, `LButtJoint`, `LMiterJoint`, `TButtJoint`, `Panel`, and `Plate`.

### Changed
* Fixed a bug that prevented `FrenchRidgeLapJoint` from adding extensions to beams.
* Fixed `Lap.from_shapes_and_element` calling a non-existent method; it now correctly defers to `LapProxy.from_volume_and_beam`.
* Fixed `XNotchJoint.add_features` referencing non-existent `main_beam` / `cross_beam` attributes instead of `notch_beam` / `solid_beam`.
* Fixed `Lap.from_volume_and_beam` reusing the same plane for two roles (e.g. `start_plane` and `front_plane`) when a plane had the minimum dot product on two axes, causing it to fail for non-axis-aligned volumes.

* `PlateGeometry.from_global_outlines` now uses a robust backwards search to find a non-colinear third point when building the initial local frame, fixing a failure on outlines where the second-to-last point is colinear with the first edge.
* Fixed a bug in `PlateGeometry.from_global_outlines` where the frame-flip check was applied after computing `transform_to_world_xy`, producing an incorrect transform for outlines whose natural frame normal pointed in the −Z direction.
* Replaced `compas.geometry.Brep` with drop-in `compas_brep.Brep`.

### Removed

* **Breaking:** `ButtJoint` / `LButtJoint` / `TButtJoint` constructor params `butt_plane` / `back_plane` renamed to `butt_plane_spec` / `back_plane_spec` and now require a `CutPlaneSpec` instead of a raw `Plane`. Serialized models with the old keys will not deserialize correctly.
* **Breaking:** `LMiterJoint` flat params `miter_plane_ref_side_index` / `miter_plane_angle_x` / `miter_plane_angle_y` / `miter_plane_offset` replaced by a single `miter_plane: MiterPlaneSpec`. Use `miter_plane_args()` or `MiterPlaneSpec.from_plane()` to build one. Old serialized models will not deserialize correctly.
* **Breaking:** `LButtJoint.modify_cross` now defaults to `True` (was `False`).

## [2.1.2] 2026-06-16

### Added

### Changed
* Added `**kwargs` passthrough to all `Beam` constructors.
* Fixed `TButtJoint` erroneously cutting cross beam even though `modify_cross` is set to `False`.

### Removed

## [2.1.1] 2026-06-16

### Added
* Added `angle_and_dot_product_main_beam_and_cross_beam` function in `compas_timber.connections.utilities`.
* Added `oriented_polyhedron` and `polyhedron_from_box_planes` functions in `compas_timber.geometry`.
* Added `allow_undercut` flag in `Pocket.from_volume_and_element`
* Added `back_plane` property to `LButtJoint`, stored as `back_plane_ref_side_index`/`back_plane_angle`/`back_plane_offset`.
* Added `ButtJoint.butt_plane_args()`, `LButtJoint.back_plane_args()`, and `LMiterJoint.miter_plane_args()` static methods that convert a world-coordinate `Plane` to the corresponding ref_side kwargs, for use with the constructor or `create()`.
* Added `force_pocket` and `conical_tool` flags to `TButtJoint`
* Added `force_pocket` and `conical_tool` flags to `LButtJoint`
* Added `clear_model_dependent_cache()` to all element classes (`TimberElement`, `Beam`, `Plate`, `Panel`, `Fastener`). Clears only the cached attributes that depend on the element's position in the model hierarchy (world-space geometry, bounding boxes, blank, ref_frame) while preserving model-independent caches such as `_elementgeometry`, features, and blank extensions.
* Added `TimberModel.remove_element_subtree(element)` — removes all children and their descendants from the model while keeping *element* itself. Joints are cleaned up consistently.
* Added `TimberModel.extract_model_from_parent(parent)` — moves *parent*'s entire child subtree (hierarchy and joints preserved) into a new standalone `TimberModel` and returns it.
* Added `TimberModel.merge_model(model, parent=None)` — moves all elements and joints from *model* into this model, optionally re-rooting them under *parent*.
* Added `clear_model_dependent_cache()` method to `TimberElement`, `Plate`, `Panel`, `Fastener`.

* Added `plane_from_ref_side_angle_offset`, `decompose_plane_to_ref_side`, `plane_from_ref_side_angles_offset` and `decompose_plane_to_ref_side_angles` functions in `compas_timber.connections.utilities`.
* Added `Opening` panel feature class to `compas_timber.panel_features` for representing door and window cutouts in panels. Includes `Opening.from_outline_panel()` classmethod to create an opening from a single outline and a panel.
* Added `OpeningType` constants class to `compas_timber.panel_features` with `DOOR` and `WINDOW` string constants.
* Added `recognize_doors` and `horizontal_openings` parameters to `Panel.from_outlines()`. When `recognize_doors=True`, L-shaped door notches in the wall outline are automatically extracted and added as `Opening` features with `OpeningType.DOOR`.
* Added `extract_door_openings(outline_a, outline_b)` module-level function in `compas_timber.elements.panel` that detects door cutouts from paired wall outlines by identifying interior segments and geometric constraints.

### Changed
* **Breaking:** `PlateGeometry.__init__` no longer accepts an `openings` parameter. The `openings` attribute has been removed from `PlateGeometry` entirely. Openings are now managed as features on the element, not as data on the geometry object.
* **Breaking:** `Plate.__init__` no longer accepts an `openings` parameter. Pass openings via `Plate.from_outlines(openings=[...])`, which now adds each opening as a `FreeContour` feature, or add `FreeContour` features directly.
* **Breaking:** `Panel.__init__` no longer accepts an `openings` parameter. Pass openings via `Panel.from_outlines(openings=[...])`, which now creates `Opening` panel features instead of storing raw polylines on the geometry.
* Refactored `ButtJoint` to calculate the main beam's trimming plane via the `butt_plane` attribute, and the cross beam's refinement plane (when `modify_cross` is True) via an overridable `_back_cutting_plane()` hook.
* **Breaking:** `ButtJoint.butt_plane`, `LButtJoint.back_plane` and `LMiterJoint.miter_plane` are no longer stored as a frozen `Plane`. They are now stored as a `ref_side_index` plus rotation angle(s) and an offset relative to a beam's reference side, so they stay correct after `model.transform()` without special-casing. To supply a world-coordinate cutting plane, use the new `butt_plane_args()` / `back_plane_args()` / `miter_plane_args()` static methods to obtain the corresponding kwargs, then pass them to the constructor or `create()`.
* `PlateGeometry.get_args_from_outlines()` no longer accepts or returns an `openings` key.
* `Panel.from_outlines()` signature extended with `recognize_doors=False` and `horizontal_openings=False` keyword arguments.
* `polyline_from_brep_loop()` now raises `ValueError` when the loop produces more than one polyline, rather than silently returning the first.

### Removed

* Removed unused `TimberModel.topologies` property and the internal `_topologies` list.

* Removed `openings` attribute from `PlateGeometry` — serialization of `PlateGeometry` no longer includes opening data.
* Removed opening-feature caching (`_opening_features`) from `Plate` — all features are now stored uniformly in `_features`.


## [2.1.1-rc1] 2026-04-01

### Added

* Added `ILapJoint` class for continuous parallel beam lap joint connections.
* Added test coverage for `ILapJoint`.

### Changed

### Removed


## [2.1.1-rc0] 2026-03-25

### Added
* Added new multi-face brep support via the `Plate.from_brep()` class method, which automatically creates plates from multi-face breps by detecting parallel faces.
* Added `Plate.from_face_thickness()` class method for creating plates from single-face breps (replacing the previous single-face `Plate.from_brep()` behavior).
* Added `Panel.from_brep()` class method to create panels from multi-face breps, parallel to `Plate.from_brep()`.
* Added `Panel.from_face_thickness()` class method to create panels from single-face breps with an explicit thickness, parallel to `Plate.from_face_thickness()`.
* Added `get_plate_geometry_outlines_from_brep` to `compas_timber.utils` — a shared utility used by both `Plate.from_brep()` and `Panel.from_brep()` to extract the two main outlines and openings from a multi-face brep using mesh-based face identification.
* Added new `compas_timber.btlx` package with `BTLxReader` class for reading BTLx XML files into a `TimberModel`.
* Added `BTLxParsingError` to `compas_timber.errors` — a non-fatal exception with `part_id` and `processing_type` fields, collected during BTLx parsing without aborting the process.
* Added `BTLxProcessing.HEADER_ATTRIBUTE_MAP` class attribute mapping BTLx XML header attributes (e.g. `ReferencePlaneID`, `ProcessID`, `CounterSink`) to Python parameter names with type converters, used by the reader.
* Added `name` and `process` parameters and read-only properties to `BTLxProcessing` to capture BTLx metadata attributes that are not serialized back.
* Added `FreeContourParams` class and overridden `FreeContour.params` property as a special case: unlike all other processings, `FreeContour` requires custom serialization logic to handle its polymorphic `Contour` / `DualContour` child element.
* Added `get_leaf_subclasses` utility function back to `compas_timber.utils`.
* Added `AttributeSpec` dataclass in `compas_timber.fabrication.btlx` to declare `ATTRIBUTE_MAP` entries with a `python_name` and a `type` for deserialization.
* Added `StructuralGraph` to represent a `TimberModel` for structural analysis.

### Changed

* Changed minimum required `compas` version to `2.15.1` due to bugfix.
* Fixed `Plate.geometry` is `None`.
* Fixed `FreeContour` BTLx file creation failing with assertion `processident != 0`; `process_id` now defaults to `1` instead of the base class default of `0`.
* Fixed circular import between `compas_timber.connections.analyzers` and `compas_timber.model` by moving `analyzers` module to `compas_timber.analyzers`.
* `Joint.location` now auto-computes from element centerlines when not explicitly set, and raises `ValueError` if accessed before elements are available (e.g. during deserialization).
* `BTLxGenericPart` annotation attribute now uses `str(self.name)` only, dropping the appended GUID fragment.
* `BTLxPart.attr` now includes a `Designation` field (`"Beam"` or `"Plate"`) based on element type.
* `ATTRIBUTE_MAP` entries in `BTLxProcessing` subclasses now use `AttributeSpec` dataclass instances, carrying both the Python attribute name and the deserialisation type.
* `FreeContour.ATTRIBUTE_MAP` now has two entries (`Contour` and `DualContour`) both mapping to `contour_param_object`, allowing the reader to handle both XML child element types.
* `MachiningLimits.from_dict()` now accepts string values `"yes"` / `"no"` in addition to booleans, allowing the method to be used directly by `BTLxReader` when deserializing machining limit values from BTLx XML.

### Removed


## [2.1.1-dev0] 2026-03-17

### Added

### Changed

### Removed


## [2.1.0-dev0] 2026-03-16

### Added

* Added `InteractionType` enum to `compas_timber.structural` for controlling which interaction types (`AUTO`, `JOINTS`, `CANDIDATES`) are used when creating structural segments.
* Added `get_joints_for_element()` method to `TimberModel` to retrieve only joints for a given element.
* Added `get_candidates_for_element()` method to `TimberModel` to retrieve only joint candidates for a given element.
* Added `ATTRIBUTE_MAP` class attribute to all `BTLxProcessing` classes to define attribute-to-BTLx parameter mappings directly on processing classes.
* Added `__init_subclass__` validation to `BTLxProcessing` to catch invalid `ATTRIBUTE_MAP` entries at class definition time.
* Added `contour_param_object` property to `FreeContour` processing class with validation for `Contour` and `DualContour` types.
* Added `LTenonMortiseJoint` and `TTenonMortiseJoint` classes that inherit from `MortiseTenonJoint` to avoid using `SUPPORTED_TOPOLOGY` as a list.
* Added `MortiseTenonJoint` base class to centralize shared mortise/tenon joint logic.
* Added `Beam.from_box()` alternative constructor to create a beam from a `compas.geometry.Box`, handling the frame offset between the box center and the beam's centerline start point.
* Added new module `geometry` with `KDTree` wrapper around `scipy.spatial.KDTree` for spatial queries in timber models.
* Added `get_clusters_from_joint_candidates` function to `compas_timber.connections`.

### Changed
* Breaking change: the previous single-face `Plate.from_brep()` constructor behavior has been replaced, and `Plate.from_brep()` is now used exclusively to construct plates from multi-face breps. Existing code that called `Plate.from_brep()` with a single-face brep should be updated to call `Plate.from_face_thickness()` for plates, or `Panel.from_face_thickness()` for panels, instead.
* `Plate.from_brep()` now delegates all brep parsing logic to `get_plate_geometry_outlines_from_brep`, which uses `mesh_from_brep_simple` to convert the brep into a `Mesh` datastructure. Face identification and vertex correspondence are resolved through mesh topology instead of directly iterating the brep API.
* Rewrote `polyline_from_brep_loop` to use `join_polyline_segments` internally; curved edges are no longer sampled (curved breps must be pre-tessellated before use).
* Improved `join_polyline_segments` to silently discard degenerate (zero-length) segments at entry.

* Fixed multi-beam joints get de-serialized multiple times.
* Changed `BeamStructuralElementSolver` to accept an `InteractionType` via the `interaction_type` parameter.
* Changed `TimberModel.create_beam_structural_segments()` to accept an optional `BeamStructuralElementSolver` allowing users to configure the solver externally.
* Added interfaces `BeamSegmentGenerator` and `JointConnectorGenerator` for more extensible structural analysis segment generation.
* Renamed attribute `segment` to `line` in `StructuralSegment` for better clarity.
* `TStepJoint.step_shape` now accepts `StepShapeType` string constants instead of integers.
* `TenonMortiseJoint.tenon_shape` now accepts `TenonShapeType` string constants instead of integers.
* `TStepJoint` unset attributes are now resolved at instantiation time when beams are provided, rather than deferred to `add_features()`.
* `TStepJoint` unset attributes are now also resolved inside `restore_beams_from_keys()`, ensuring joint state is fully consistent immediately after deserialization.
* `TenonMortiseJoint` unset attributes are now resolved at instantiation time and inside `restore_beams_from_keys()`, ensuring consistent state before and after deserialization.
* `TenonMortiseJoint.__init__` now accepts `main_beam=None` and `cross_beam=None` as defaults, consistent with other joint classes and required for correct deserialization via `__from_data__`.
* `TDovetailJoint.dovetail_shape` now accepts `TenonShapeType` string constants instead of integers.
* `TDovetailJoint` unset attributes are now resolved inside `_set_unset_attributes()`, with dimensional defaults proportional to the main beam's cross-section.
* `DovetailTenon.apply()` now trims the dovetail volume against the beam's reference sides when the volume exceeds the beam geometry, failing silently when trimming is not possible.
* Changed `compas_timber.fabrication.BTLxProcessingParams` to a single concrete universal class that accepts any `BTLxProcessing` instance and uses its `ATTRIBUTE_MAP` for serialization.
* Changed `BTLxProcessing` to be an abstract base class (ABC) with `PROCESSING_NAME` and `ATTRIBUTE_MAP` as abstract properties.
* Renamed `OliGinaJoint` to `TOliGinaJoint` for consistency wrt to the supported topology.
* Refactored `TTenonMortiseJoint`, `LTenonMortiseJoint`, and `TOliGinaJoint` to inherit shared mortise/tenon behavior and reuse common feature/extension logic.
* New `NBeamKDTreeAnalyzer` instances for the same `TimberModel` share a KDTree for efficient spatial queries.
* Fixed `FreeContour` BTLx file creation failing with assertion `processident != 0`; `process_id` now defaults to `1` instead of the base class default of `0`.
* Fixed circular import between `compas_timber.connections.analyzers` and `compas_timber.model` by moving `analyzers` module to `compas_timber.analyzers`.
* Renamed `compas_timber.connections.analyzers.py` to `compas_timber.connections.cluster.py`.

### Removed

* Removed `tapered_heel` attribute and parameter from `TStepJoint`; use `step_shape=StepShapeType.TAPERED_HEEL` instead.
* Removed `tenon_shape` property from `TenonMortiseJoint`; use `shape` with `TenonShapeType` string constants directly.
* Removed the `shape` property from `TDovetailJoint`; `dovetail_shape` now stores the `TenonShapeType` value directly.
* Removed deprecated `Features` skipping mechanism from `compas_timber.fabrication.BTLxWriter`, streamlining processing handling and error reporting for cleaner BTLx output generation.
* Removed all `BTLxProcessingParams` subclasses as `ATTRIBUTE_MAP` is now defined directly on `BTLxProcessing` classes.
* Removed all `params` properties in all `BTLxProcessing` subclasses since it's now universal in the parent `BTLxProcessing` class and dynamically uses each processing's `ATTRIBUTE_MAP`.
* Removed `NBeamKDTreeAnalyzer` from `compas_timber.connections`.
* Removed `TripletAnalyzer` from `compas_timber.connections`.
* Removed `QuadAnalyzer` from `compas_timber.connections`.
* Removed `CompositeAnalyzer` from `compas_timber.connections`.
* Removed `MaxNCompositeAnalyzer` from `compas_timber.connections`.

## [2.0.0-dev0] 2026-02-19

### Added
* Added `get_element()` method to `compas_timber.model.TimberModel` for optional element access by GUID.
* Added `__getitem__` support to `TimberModel` to allow strict element access via `model[guid]`. 
* Added `add_elements()` method to `compas_timber.model.TimberModel`, following its removal from the base `Model`.
* Added `geometry` property in `compas_timber.elements.TimberElement` following its removal from the base `Element` that returns the result of `compute_modelgeometry()`.
* Added `compute_elementgeometry` method in `TimberElement` that returns the element geometry in local coordinates.
* Added `reset_computed_properties()` method to `TimberElement` to provide interface for invalidating `@reset_computed` decorated properties.
* Added `transform()` method override to `TimberModel` to properly invalidate element caches when model transformation is applied, fixing inconsistent element transformation behavior.
* Added `__from_data__` class method override in `TimberElement` to handle frame/transformation conversion during deserialization.
* Added standalone element support through minimal overrides in `compute_modeltransformation()` and `compute_modelgeometry()` methods in `TimberElement`.
* Added new `compas_timber.planning.Stock` base class for representing raw material stock pieces with polymorphic element handling.
* Added new `compas_timber.planning.BeamStock` class for 1D beam stock pieces with length-based nesting and dimensional compatibility checking.
* Added new `compas_timber.planning.PlateStock` class for 2D plate stock pieces with area-based nesting and dimensional compatibility checking.
* Added new `compas_timber.planning.BeamNester` class for automated beam nesting with first-fit and best-fit decreasing algorithms.
* Added new `compas_timber.planning.NestingResult` class as a serializable wrapper for nesting results with analysis properties and enhanced dimensional reporting.
* Added new `compas_timber.fabrication.BTLxGenericPart` as a new base class for BTLx part representations, upstreaming shared functionality from `BTLxPart` and `BTLxRawpart`.
* Added new `compas_timber.fabrication.BTLxRawpart`, inheriting from `BTLxGenericPart`, to support raw part handling and nesting operations within the BTLx framework.
* Added `reset_timber_attrs` decorator to invalidate cached `TimberElement` attributes.
* Added `PlateJoint.add_extensions()` which does the initial extension of plate outline edges. 
* Added `PlateGeometry` class.
* Fixed `TimberElement.transform` doesn't reflect in drawn geometry due to caching.
* Added new `DrillingProxy` and `DoubleCutProxy` classes.
* Added `planar_surface_point_at` to `compas_timber.utils`.
* Added `Panel` class as a renaming of `Slab`.
* Added `**kwargs` argument to `LongitudinalCut` and `LongitudinalCutProxy` constructors to allow passing additional parameters, particularly `is_joinery=False` to keep the processing during serialization.
* Added `PanelJoint` abstract base class for panel joints.
* Added `PanelLButtJoint` class.
* Added `PanelTButtJoint` class.
* Added `PanelMiterJoint` class.
* Added `TimberModel.connect_adjacent_panels()` method to find and create joint candidates between panels.
* Added `PanelFeatureType` class for classifying panel feature types.
* Added `panel_features` directory and `PanelFeature` abstract base class.
* Added `Panel.remove_features()` method to remove `PanelFeature` objects from a panel.
* Added `Panel.interfaces` property to filter features for `PanelConnectionInterface` instances.
* Added `NestedElementData` class to `compas_timber.planning` for explicit typing of nested element information.
* Added new `summary` property in `compas_timber.planning.NestingResult` that returns a human-readable string summarizing the nesting operation.
* Added `move_polyline_segment_to_line` to compas_timber.utils.
* Added `join_polyline_segments` to compas_timber.utils.
* Added `polyline_from_brep_loop` to compas_timber.utils.
* Added `polylines_from_brep_face` to compas_timber.utils.
* Added `get_polyline_normal_vector` to compas_timber.utils.
* Added `combine_parallel_segments` to compas_timber.utils.
* Added alternative constructor `MachiningLimits.from_dict()`. 
* Added `compas_timber.structural.BeamStructuralElementSolver` class to generate structural analysis segments from beams and joints.
* Added `add_beam_structural_segments`, `get_beam_structural_segments`, and `remove_beam_structural_segments` to `TimberModel` to manage structural analysis segments for beams.
* Added `add_structural_connector_segments`, `get_structural_connector_segments`, and `remove_structural_connector_segments` to `TimberModel` to manage structural analysis segments for joints.
* Added `create_beam_structural_segments` to `TimberModel` to generate structural segments for all beams and joints.
* Added `ref_side_miter`, `miter_plane`, and `clean` arguments to `LMiterJoint.__init__`.
* Added `ref_side_miter` miter plane to `LMiterJoint` that finds the miter plane from the intersections of the beams' ref_sides.
* Added user-defined `miter_plane` argument to `LMiterJoint` to allow users to define an arbitrary cut plane.
* Added a `clean` option which trims eact beam of an `LMiterJoint` with the back sides of the other beam. 
* Added Shape String implementation to `Plate` for representation in `BTLxPart`.
* Added `elements` argument to `Joint.__init__`.
* Added `element_guids` property to `Joint` which are used for deserializing joints. 

### Changed
* Deprecated `element_by_guid()` in `TimberModel`; use `get_element()` for optional access or `model[guid]` for strict access.
* Updated `compas_model` version pinning from `0.4.4` to `0.9.1` to align with the latest development.
* Changed `compas_timber.connections.Joint` to inherit from `Data` instead of the deprecated `Interaction`.
* Replaced `face.frame_at()` with `surface.frame_at()` on NURBS surfaces in `Lap.from_volume_and_element` to avoid `NotImplementedError` in `OCC`.
* Changed `TimberModel.element_by_guid()` to use `self._elements[guid]` instead of `self._guid_element[guid]` for element lookup.
* Replaced all `GroupNode` references with the new `Group` element class from `compas_model`.
* Changed `joints` and `joint_candidates` properties in `TimberModel` to use direct edge-based lookup instead of interactions.
* Updated default edge attributes in the model graph to include `joints` and `candidates`.
* Updated `graph_node` property to `graphnode` following the changes in the parent `compas_model.elements.Element` class.
* Upstreamed `ref_frame` property from `compas_timber.elements.Beam` to `compas_timber.elements.TimberElement`.
* Upstreamed `ref_sides` property from `compas_timber.elements.Beam` and `compas_timber.elements.Plate` to `compas_timber.elements.TimberElement`.
* Upstreamed `ref_edges` property from `compas_timber.elements.Beam` and `compas_timber.elements.Plate` to `compas_timber.elements.TimberElement`.
* Upstreamed `front_side`, `back_side`, `opp_side` methods from `compas_timber.elements.Beam` to `compas_timber.elements.TimberElement`.
* Upstreamed `side_as_surface` method from `compas_timber.elements.Beam` to `compas_timber.elements.TimberElement`.
* Upstreamed `get_dimensions_relative_to_side` method from `compas_timber.elements.Beam` to `compas_timber.elements.TimberElement`.
* Refactored `TimberElement.__init__()` to accept `frame` parameter and convert to `transformation` for parent `Element` class, bridging frame-based user interface with transformation-based inheritance.
* Changed the way the `ref_frame` is computed from the `Blank`'s geometry in `TimberElement`.
* Changed the way the `blank` is computed in `compas_timber.elements.Beam` applying the `modeltransformation` to a locally generated geometry.
* Changed the `apply()` method in `DoubleCut`, `DovetailMortise`, `DovetailTenon`, `Drilling`, `FrenchRidgeLap`, `JackRafterCut`, `Lap`, `LongitudinalCut`, `Mortise`, `Pocket`, `StepJointNotch`, `StepJoint`, `Tenon` by transforming the computed feature geometry in the element's local space to allow the element geometry computation to happen in local coordinates.
* Fixed bug in `LongitudinalCut` that occured when the cutting plane intersected a ref_side but the normals pointed away from each other, resulting in the cut parameter being out of range. 
* Changed `JointRuleSolver.apply_rules_to_model()` to consider `JointCandidate`s pairwise if larger clusters fail to create joints. 
* Improved performance of `TimberModel.process_joinery()` by caching some attributes of `TimberElement`. 
* Changed `Fastener`, `Slab`, `Wall` to inherit from `compas_model.Element` instead of `TimberElement`. `TimberElement` now represents BTLx parts exclusively.
* Changed core definition of `Plate` to be same as `Beam`, (frame, length, width, height) with `outline_a` and `outline_b` optional arguments.
* Changed `Plate` to inherit from `TimberElement` and `PlateGeometry`.
* Fixed the `ShowTopologyTypes` GH Component.
* Changed `Slot.apply()` to visualize the slot geometry. 
* Changed `BTLxProcessing` `*Proxy` classes to define geometry locally to the element to enable transform operations on elements with features defined with Proxies.
* Refactored `ButtJoint.__init__()` to accept `force_pocket: bool` and `conical_tool: bool` parameters.
* Fixed minor bug in `Pocket.apply()` that caused to the tilt angle to be assigned wrong. 
* Changed default values for `Pocket.__init__()` to match BTLx standard values. 
* Replaced calls to `PlanarSurface.point_at()` with calls to the new `planar_surface_point_at` to fix processing visualization issue since `compas==2.15.0`. 
* Changed `Slab` to inherit from `PlateGeometry` and `compas_model.Element`.
* Changed `Slab.from_boundary` to `Slab.from_outline_thickness`, inherited from `PlateGeometry`.
* Renamed `Slab` to `Panel` everywhere in code and docs. 
* Changed `LongitudinalCut` to properly generate `tool_position` parameter.
* Changed `JackRafterCut` to compute `orientation` based on the beam centerline and plane normal instead of ref_frame.point and plane normal for when the plane does not fully cross the beam.
* Changed `JackRafterCut` to allow negative `start_x` values in case the cutting plane does not fully cross the beam.
* Changed `Panel.__data__` to enable proper serialization.
* Changed some `PlateJoint` properties and methods to private.
* Changed `FreeContour` to compute geometry in local element coordinates.
* Changed how `FreeContour` computes the `ref_side_index` when not provided.
* Changed `FreeContour` constructors to work with new local geometry computation.
* Fixed models with `XLapJoint` fail to serialize.
* Fixed circular import cause by typing import in `slot.py`.
* Fixed a bug in `FreeContour.from_top_bottom_and_element` where `DualContour` is expecting a `Polyline` instead of a list of `Points`.
* Refactored `BTLxGenericPart` to accept an optional name, now used for the `Annotation` and `ElementNumber` attributes in the `BTLxPart` and `BTLxRawpart` outputs.
* Changed `element_data` dictionary in `compas_timber.planning.Stock` to now map each element GUID to a `NestedElementData` object containing its frame, a human-readable key, and length.
* Changed the constructor of `compas_timber.planning.NestingResult` to optionally accept a `Tolerance` object, allowing each result to specify its own units and precision for reporting and summaries.
* Changed `main_beam` to `beam_a` and `cross_beam` to `beam_b` in `LapJoint`, `LLapJoint`, `FrenchRidgeLapJoint`, and `XLapJoint`.
* Changed `Panel` and `Plate` to no longer inherit from 'PlateGeometry`.
* Implemented `compute_modeltransformation()` and `compute_modelgeometry()` in `Panel` and `Plate` to handle local geometry computation.
* Implemented alternate constructors `from_brep`,`from_outlines` and `from_outline_thickness` in `Panel` and `Plate`.
* Changed `MachiningLimits` to accept machining limits parameters in the constructors.
* Changed `Lap`, `Pocket` and `Slot` to accepte a `MachiningLimits` instance instead of a dictionary. 
* Moved `attributes` dictionary to `TimberElement` which carries arbitrary attributes set in it or given as `kwargs` accross serialization.
* Added `attributes` dictionary contet to serialization of `Panel`.
* Updated the `class_diagrams.rst` to reflect the changes in the class structure and inheritance.
* Removed all GH components as was migrated to the `timber_design` project.
* Removed package `compas_timber.design` as it was migrated to the `timber_design` project.
* Removed package `compas_timber.ghpython` as it was migrated to the `timber_design` project.
* Moved `timber.py` module out of the `elements` package and renamed to `base.py`. This is to avoid circular dependencies between the `element` and `fabrication` packages.
* Fixed `Panel.elementgeometry` to return the geometry in local coordinates.
* Fixed `Plate.elementgeometry` to return the geometry in local coordinates.
* Changed `PlateGeometry` geometry creation to use `Brep.from_polygons` instead of `Brep.from_loft` to ensure every face is correctly generated.
* Implemented `get_elements_from_keys` in `Joint`.
* Made all element references(`beam_a`, `beam_b`, `main_beam`, `cross_beam`, etc.) in concrete joint implementations references to specific elements in the `Joint.elements` tuple. 
* Moved the `small_beam_butts` parameter to the `create()` alternate constructor of `LButtJoint`.
* Moved the `cut_plane_bias` parameter to the `LapJoint` parent class.

### Removed
* Removed the `add_element()` method from `compas_timber.model.TimberModel`, as the inherited method from `Model` now covers this functionality.
* Removed `interactions` property from `TimberModel` in favor of direct edge-based joint lookup.
* Removed `blank_frame` property from `compas_timber.elements.Beam` since the ref_frame could serve it's purpose.
* Removed `faces` property from `compas_timber.elements.Beam` since it wasn't used anywhere.
* Removed `has_features` property from `compas_timber.elements.Beam` since it wasn't used anywhere.
* Removed `key` property from `compas_timber.elements.Beam` and `compas_timber.elements.Plate` since it is not used anymore.
* Removed all Rhino7 components!
* Removed method `add_group_element` from `TimberModel`.
* Removed `PlateToPlateInterface` since plates should be given `BTLxProcessing` features.
* Removed `Wall`, `WallJoint`, `WallToWallInterface`, `InterfaceRole`, `InterfaceLocation`, `Opening`, `OpeningType`,
  `TimberModel.connect_adjacent_walls`, `TimberModel._clear_wall_joints` and related
  GH components and component functionality.
* Removed `Slab` class and renamed to `Panel`.
* Removed unused `main_outlines` and `cross_outlines` properties from `PlateButtJoint`.
* Removed unused module `compas_timber.solvers`.
* Removed `restore_beams_from_keys` in all `Joint` subclasses.
* Removed `restore_plates_from_keys` in `PlateJoint`.
* Removed all *guid properties, eg `main_beam_guid`, `cross_beam_guid`, `beam_a_guid`, etc. from concrete joint classes.
* Removed `LButtJoint.update_beam_roles` as the `small_beam_butts` parameter is used in an alternate `create` constructor now.

## [1.0.1] 2025-10-16

### Added
* Added `TimberElement.add_feature` to override the `Element` method.
* Added new GH helper `get_createable_joints` to get all createable Joint classes.

### Changed

* Fixed a bug in `TLapJoint` and `XLapJoint` where the `cut_plane_bias` parameter was not passed to the `_create_negative_volumes()` method after its signature was changed.
* Replaced `JackRafterCut` and `Lap` with their Proxy counterparts in `LLapJoint` and `TLapJoint`.
* Changed `BTLxPart` transformation GUID to use the `TimberElement`'s GUID instead of generating a random UUID in `compas_timber.fabrication.BTLxPart`.
* Updated the `write()` and `model_to_xml()` methods of the `BTLxWriter` class to optionally accept a `NestingResult` object, enabling inclusion of beam nesting information in the BTLx output.
* Fixed a bug in `TStepJoint` where beam dimensions were calculated incorrectly for certain reference side orientations. 
* Renamed `TOliGinaJoint` to `OliginaJoint` for consistency wrt to the supported topology.
* Replaced `get_leaf_subclasses(Joint)` with `get_createable_joints()` in the relevant GH components.
* Added inflation of the negative volume in `LapProxy` to fix boolean difference artifact.

### Removed

## [1.0.0] 2025-09-01

### Added

* Added attribute `tolerance` to `TimberModel`.
* Added `scaled` method to `compas_timber.fabrication.BTLxProcessing` to scale the BTLx parameters.
* Added `scaled` method to `compas_timber.fabrication.BTLxPart` to scale the BTLx parameters.
* Added `scale` method to `compas_timber.fabrication.JackRafterCut`.
* Added `scale` method to `compas_timber.fabrication.Drilling`.
* Added `scale` method to `compas_timber.fabrication.DoubleCut`.
* Added `scale` method to `compas_timber.fabrication.Lap`.
* Added `scale` method to `compas_timber.fabrication.FrenchRidgeLap`.
* Added `scale` method to `compas_timber.fabrication.Tenon`.
* Added `scale` method to `compas_timber.fabrication.Mortise`.
* Added `scale` method to `compas_timber.fabrication.StepJoint`.
* Added `scale` method to `compas_timber.fabrication.StepJointNotch`.
* Added `scale` method to `compas_timber.fabrication.DovetailTenon`.
* Added `scale` method to `compas_timber.fabrication.DovetailMortise`.
* Added `scale` method to `compas_timber.fabrication.Slot`.
* Added `scale` method to `compas_timber.fabrication.Pocket`.
* Added `scale` method to `compas_timber.fabrication.Text`.
* Added `is_joinery` flag to `BTLxProcessing` to indicate if the processing is a result of joinery operation.
* Added new `compas_timber.fabrication.LongitudinalCut`.
* Added tasks `update-gh-header` to update the version in the header of the GH components.
* Added new `compas_timber.connections.XNotchJoint`.
* Added a proxy class for `Pocket` BTLx processing for performance optimization. 
* Added `topology` to class `Joint`.
* Added `location` to class `Joint`.
* Added `NBeamKDTreeAnalyzer` to `compas_timber.connections`.
* Added `TripletAnalyzer` to `compas_timber.connections`.
* Added `QuadAnalyzer` to `compas_timber.connections`.
* Added `CompositeAnalyzer` to `compas_timber.connections`.
* Added method `connect_adjacent_beams` to `TimberModel`.
* Added `PlateJoint`.
* Added `PlateButtJoint`.
* Added `PlateMiterJoint`.
* Added `PlateConnectionSolver`.
* Added generic `ButtJoint` class from which `TButtJoint` and `LButtJoint` inherit.
* Added new `BTLxProcessingError` to `compas_timber.errors`.
* Added `errors` property to `BTLxWriter` class which can be used after call to `write()` to check for errors.
* Added `CategoryPlateJointRule`, `DirectPlateJointRule`, `EdgeEdgeTopologyPlateJointRule`, and `EdgeFaceTopologyPlateJointRule` Plate joint rule GH components.
* Added `joints_contribution_guide` in docs.
* Added `PlateJointCandidate` to `generic_joint.py`.
* Added `Joint.promote_cluster` and `Joint.promote_joint_candidate` constructors to `Joint`.
* Added `PlateJoint.promote_joint_candidate` as override.
* Added `joints_contribution_guide` in docs.
* Added `JointRuleSolver` class.
* Added `JointTopology.TOPO_Y` for Beam Connections.
* Added `JointTopology.TOPO_K` for Beam Connections.
* Added `JointTopology.TOPO_EDGE_EDGE` for Plate Connections.
* Added `JointTopology.TOPO_EDGE_FACE` for Plate Connections.
* Added `Cluster.topology`.
* Added `PlateSolverResult` and `BeamSolverResult` to package results from `PlateConnectionSolver.find_topology()` and `ConnectionSolver.find_topology()`.
* Added `joint_candidates` property to `TimberModel`.
* Added `add_joint_candidate` method to `TimberModel`.
* Added `remove_joint_candidate` method to `TimberModel`.

### Changed

* BTLx Write now considers the `TimberModel.tolerance` attribute and scales parts and processings it when units are set to meters.
* Added missing `__data__` to `compas_timber.fabrication.Drilling`.
* Added missing `__data__` to `compas_timber.fabrication.Slot`.
* Fixed `TypeError` when deepcopying beams with `debug_info` on them.
* Processings which are not the result of joinery are now serialized with `TimberElement`.
* Fixed visualization bug in `Plate` due to loft resulting in flipped volume.
* Fixed a few bugs in the `WallPopulator` workflow including GH component updates.
* Renamed `NullJoint` to `JointCandidate`.
* Fixed bug in show_ref_faces GH component.
* `BTLxProcessing.ref_side_index` defaults to `0` if not set, instead of the invalid `None`.
* Updated `BTLx_contribution_guide` in docs.
* Fixed several GH Components for Rhino8 compatibility.
* Fixed `graph_node` is `None` after deserializing a `TimberModel`.
* Fixed a bug in `BeamsFromMesh` GH Component.
* Fixed attribute error when creating a `TButtJoint`.
* Changed default value for `modify_cross` to `True` for `LButtJoint`.
* Minor fixes to GH Components.
* Fixed `elements` and geometry creation for `BallNodeJoint`.
* Changed `PlateConnectionSolver.find_topology()` to solve for `TOPO_EDGE_EDGE` or `TOPO_EDGE_FACE`.
* Changed `PlateConnectionSolver.find_topology()` to return a `PlateSolverResult` instance.
* Reworked `ConnectionSolver.find_topology()` for readability and to implement `TOPO_I`.
* Changed `ConnectionSolver.find_topology()` to return a `BeamSolverResult` instance.
* Removed `topology`, `a_segment_index` and `b_segment_index` from `PlateJoint` subclass `__init__()` methods. These can now be passed as kwargs.
* `Platejoint`s can now be isntantiated with just 2 Plates as arguments. If no topology or segment index data is in kwargs, the joint will solve for those. 
* Fixed ironpython compatibility issues.
* `NBeamKDTreeAnalyzer` now uses `model.joint_candidates` instead of filtering `model.joints`.
* Fixed element interaction gets removed even if there are still attributes on it.
* Changed `elements` argument in `promote_joint_candidate` to `reordered_elements` for clarity.
* Fixed `TStepJoint` deserialization error where `__init__()` was accessing beam properties before beams were restored from GUIDs.
* Removed the `cut_plane_bias` parameter from the `LapJoint.__init__()` method, as it is not required by all subclasses.
* Added the `cut_plane_bias` parameter to the constructors of `TLapJoint`, `LLapJoint`, and `XLapJoint`.
* Updated the `__data__` methods of `TLapJoint`, `LLapJoint`, and `XLapJoint` to serialize the `cut_plane_bias` value.
* Updated the `__data__` method of `LFrenchRidgeLapJoint` to serialize the `drillhole_diam` value.
* Changed the `_create_negative_volumes()` method in `LapJoint` to accept `cut_plane_bias` as an argument.
* Renamed `set_default_values()` to `_update_default_values()` and moved method call from `__init__()` to `add_features()` in `TenonMortiseJoint` to avoid inconsistencies during deserialization.
* Set minimum `compas_timber` version in CPython GH components to `1.0.0`.
* Reworked `ConnectionSolver.find_topology()` for readability and to implement `TOPO_I`.
* Changed `JointRule.joints_from_beams_and_rules()` to `JointRule.apply_rules_to_model` which now adds `Joint`s to the
  `TimberModel` directly.
* Changed `WallPopulator.create_joint_definitions()` to `WallPopulator.create_joints()`, which now returns `DirectRule` instances.
* Changed `tolerance` argument to `max_distance` in `NBeamKDTreeAnalyzer` for clarity and consisten naming. 
* Changed `Joint.check_elements_compatibility()` to a class method to check Joint-type specific requirements before instantiation. 

### Removed

* Removed Grasshopper after-install plugin. Components should be installed via Rhino's Plugin Manager.
* Removed `get_face_most_towards_beam` from `Joint` as not used anywhere.
* Removed `get_face_most_ortho_to_beam` from `Joint` as not used anywhere.
* Removed `angle_vectors_projected` from `compas_timber.utils` since this has been upstreamed to core.
* Removed `comply()` from JointRule and its child classes.
* Removed `JointDefinition`. 
* Removed `FeatureDefinition`. 
* Removed redundant checks in `TopologyRule` GH components.

## [0.16.2] 2025-05-07

### Added

### Changed

* Fixed max recursion depth error when copying `TimberModel`/`Beam` with proxy processings.

### Removed



## [0.16.1] 2025-04-30

### Added

### Changed

### Removed


## [0.16.0] 2025-04-30

### Added

* Added new `compas_timber.fabrication.Pocket`.
* Added `front_side`, `back_side`, `opp_side` methods to the `Beam` class for retrieving specific sides relative to a reference side.
* Added processing `Text` to `compas_timber.fabrication`.
* Added `TextParams` to `compas_timber.fabrication`.
* Added new Grasshopper components for Rhino8/cpython. 
* Added new methods to handle adaptive GH_component parameters using cpython.

### Changed

* Fixed `AttributeError` when deserializing a model with Lap joints.
* Fixed a bug in `compas_timber.fabrication.Lap` where `ref_side_index` failed for `0` by checking for `None` instead.
* Fixed a bug in `compas_timber.fabrication.Lap` to handle the case when the vectors used to calculate the `inclination` angle are perpendicular.

### Removed


## [0.15.3] 2025-03-25

### Added

* Added `DualContour` BTLx Contour type for ruled surface Swarf contours.

### Changed

* Removed `main_ref_side_index` property from `TBirdsmouthJoint` since it's now defined in the `DoubleCut` BTLxProcessing.
* Added `mill_depth` argument in `TBirdsmouthJoint` for creating pockets on the cross_beam if asked.
* Refactored the `check_element_compatibility` method in `YButtJoint` so that it checks for coplanarity and dimensioning of the cross elements.
* Enhanced `DoubleCut.from_planes_and_beam` to verify that provided planes are not parallel and raise a `ValueError` if they are.
* Adjusted `process_joinery` method to catch `ValueError` exceptions during `BTLxProcessing` generation and wrap them in `BeamJoiningError` objects.
* Refactored and renamed `are_beams_coplanar` function to `are_beams_aligned_with_cross_vector`.
* Refactored `_create_negative_volumes()` in `LapJoint` so that it generates box-like volumes. 
* Refactored `XLapJoint`, `LLapJoint`, `TLapJoint` so that they use the `_create_negative_volumes()` method to get the negative volumes and use the alt constructor `Lap.from_volume_and_beam()`.
* Fixed an error occuring in `BTLxPart.shape_strings` by ensuring the polyline is always closed.
* Implemented `Inclination` in the `FreeContour` BTLx Processing.
* Changed `Plate` element to be defined by top and bottom contours instead of one contour and thickness. 

### Removed

* Removed `check_elements_compatibility` method from the parent `LapJoint` since non co-planar lap joints can be achieved.
* Removed the `is_pocket` argument in `Lap.from_plane_and_beam()` since this class method will now only serve for pockets in Butt joints.
* Removed `opposing_side_index` and `OPPOSING_SIDE_MAP` from `Beam` class since they have now been replaced by `front_side`, `back_side`, `opp_side` methods.
* Removed the deprecated `main_beam_opposing_side_index` property from `LButtJoint` and `TButtJoint` as it is no longer in use.

## [0.15.2] 2025-03-05

### Added

### Changed

* Fixed `ValueError` occurring when connecting just a slab to the GH model component.

### Removed


## [0.15.1] 2025-03-04

### Added

### Changed

* Fixed "No intersection found between walls" error when walls connect in unsupported topology.
* Implemented slab perimeter offset workaround.

### Removed


## [0.15.0] 2025-03-04

### Added

* Added `BTLx_From_Params` GH component which contains the definiton for class `DeferredBTLxProcessing` to allow directly defining BTLx parameters and passing them to the model.
* Added `Shape` to BTLx output, showing finished element geometry in BTLx Viewer instead of just blank.
* Added `as_plane()` to `WallToWallInterface`.
* Added optional argument `max_distance` to `WallPopulator.create_joint_definitions()`.

### Changed

* Added `max_distance` to `TimberModel.connect_adjacent_walls()`.
* Fixed plate doesn't get properly extended to the end of an L detail.
* Fixed detail edge beams don't get LButt.
* Fixed walls might not be considered connecting depending on the surface's orientation.

### Removed


## [0.14.2] 2025-02-17

### Added

### Changed

* Adjusted `LMiterJoint` so that it now applies an extra cut to elements when the `cutoff` flag is enabled.

### Removed


## [0.14.1] 2025-02-17

### Added

* Added missing arguments in configuration set component.
* Added `FlipDirection` flag to flip stud direction of a slab.

### Changed

* Fixed rotating stud direction in slab causes breaks plates and connections.
* Restructured some Gh Toolboxes & added Icons for Walls & Slabs

### Removed


## [0.14.0] 2025-02-17

### Added

* Added `distance_segment_segment` to `compas_timber.utils`
* Added `BTLxFromGeometryDefinition` class to replace the depricated `FeatureDefinition`. This allows deferred calculation of BTLx processings.
* Added `from_shapes_and_element` class method to `Drilling`, `JackRafterCut`, and `DoubleCut` as a wrapper for their geometry based constructors for use with `BTLxFromGeometryDefinition`.
* Added `YButtJoint` which joins the ends of three joints where the `cross_beams` get a miter cut and the `main_beam` gets a double cut.
* Added `JackRafterCutProxy` to allow for deferred calculation of the `JackRafterCut` geometry thus improving visualization performance.
* Added class "WallPopulator" to `compas_timber.design`.
* Added class "WallPopulatorConfigurationSet" to `compas_timber.design`.
* Added class "WallSelector" to `compas_timber.design`.
* Added class "AnyWallSelector" to `compas_timber.design`.
* Added class "LConnectionDetailA" to `compas_timber.design`.
* Added class "LConnectionDetailB" to `compas_timber.design`.
* Added class "TConnectionDetailA" to `compas_timber.design`.
* Added `from_brep` to `compas_timber.elements.Wall.
* Added `from_polyline` to `compas_timber.elements.Wall.
* Added `WallJoint` to `compas_timber.connections`.
* Added error handling when BTLx processing from geometry fails in GH.
* Added new `Slab` class to `compas_timber.elements`.
* Added `Slab` GH component.
* Added `FreeContour` BTLx processing and applied it to the `Plate` type so that plates can be machined.

### Changed

* Updated Grasshopper Toolbox and Icons
* Fixed `ValueErrorException` in `as_dict()` method of `BTLxProcessingParams` class by ensuring precision specifiers are used with floats.
* Removed model argument from `BTLxWriter` in the GH component and updated it to always return the BTLx string.
* Fixed a bug in `compas_timber.Fabrication.StepJointNotch` related to the `orientation` and `strut_inclination` parameters.
* Fixed the error message when beam endpoints coincide, e.g. when a closed polyline is used as input. 
* Changed `index` input of `ShowFeatureErrors` and `ShowJoiningErrors` do have default value of 0.
* Fixed spelling of `BeamJoinningError` to `BeamJoiningError`.
* Changed `process_joinery()` method to handle `BeamJoiningError` exceptions and return them. Also updated `Model` GH component.
* Updated `add_joint_error()` method in `DebugInformation` class to handle lists.
* Changed `compas_timber.fabrication.Lap` so that the volume is generated fully from the relevant BTLx params.
* Refactored `compas_timber.connections.LapJoint` to comply with the new system.
* Changed `THalfLapJoint`, `LHalfLapJoint`, `XHalfLapJoint` from `compas_timber.connections` so that they use the `Lap` BTLx processing.
* Renamed all `X/T/LHalfLapJoint` classes to `X/T/LLapJoint`.
* Enhanced lap behavior for optimal beam orientation in `LapJoint` class.
* Fixed `restore_beams_from_keys` in `LMiterJoint` to use the correct variable names.
* Reworked `DoubleCut` to more reliably produce the feature and geometry with the `from_planes_and_element` class method.
* Renamed `intersection_box_line()` to `intersection_beam_line_param()`, which now take a beam input and outputs the intersecting ref_face_index.
* Added `max_distance` argument to `JointRule` subclasses and GH components so that max_distance can be set for each joint rule individually.
* Changed referenced to `beam` in `Drilling` to `element`. 
* Changed `Drill Hole` and `Trim Feature` GH components to generate the relevant `BTLxProcessing` type rather than the deprecated `FeatureDefinition` type.
* Changed `Show_beam_faces` gh component to `Show_ref_sides`, which now takes an `int` index and shows the corresponding face including origin corner.
* Bug fixes after adding `max_distance` to joint defs.
* Using new `JackRafterCutProxy` in LMiterJoint, LButtJoint and TButtJoint.
* Changed input type from `Element` to `Beam` in components that currently only support beams.
* Fixed drilling GH component not taking diameter as a string.
* Reworked `Wall` class to be defined with a standard polyline, frame and thickness.
* Changed labels in `Show_ref_sides` GH component to be 1-based to match the spec.

### Removed


## [0.13.0] 2025-01-13

### Added

* Added API documentation for `design` and `error` packages.
* Added `guess_joint_topology_2beams` and `set_default_joints` functions to `design.__init__.py`.
* Added `list_input_valid`, `item_input_valid`, `get_leaf_subclasses`, `rename_gh_input` functions to `ghpython.__init__.py`.
* Added `Instruction`, `Model3d`, `Text3d`, `LinearDimension`, `BuildingPlanParser` classes to `planning.__init__.py`.
* Added `subprocessings` property to `BTLxProcessing` to allow nesting of processings.

### Changed

* Fixed comma incompatible with py27 in `Slot` module.
* Updated the API documentation for `connections`, `elements`, `fabrication`, `ghpython`, `planning` packages.
* Refactored all btlx `process` references to `processing`, including base classes, properties, variables, and docstrings.
* Refactored `BTLx` to `BTLxWriter` in the `compas_timber.Fabrication` package.

### Removed

* Removed `BeamJoiningError` from `connections.__init__.py`.
* Removed duplicate entries from the `__all__` list in the `elements.__init__.py` module.
* Removed package `compas_timber._fabrication`.
* Removed `btlx_processes` anf `joint_factories` from `compas_timber.fabrication` package.
* Removed `.btlx` files from `.gitignore`.


## [0.12.0] 2025-01-07

### Added

* Added new base class for timber elements `TimberElement`.
* Added property `is_beam` to `Beam` class.
* Added property `is_plate` to `Plate` class.
* Added property `is_wall` to `Wall` class.
* Added `side_as_surface` to `compas_timber.elements.Beam`.
* Added `opposing_side_index` to `compas_timber.elements.Beam`.
* Added `Plate` element.
* Added attribute `plates` to `TimberModel`.
* Added new temporary package `_fabrication`.
* Added new `compas_timber._fabrication.JackRafterCut`.
* Added new `compas_timber._fabrication.JackRafterCutParams`.
* Added new `compas_timber._fabrication.Drilling`.
* Added new `compas_timber._fabrication.DrillingParams`.
* Added new `compas_timber._fabrication.StepJoint`.
* Added new `compas_timber._fabrication.StepJointNotch`.
* Added new `compas_timber._fabrication.DovetailTenon`.
* Added new `compas_timber._fabrication.DovetailMortise`.
* Added new `compas_timber.connections.TStepJoint`.
* Added new `compas_timber.connections.TDovetailJoint`.
* Added new `utilities` module in `connections` package.
* Added new `compas_timber._fabrication.DoubleCut`.
* Added new `compas_timber.connections.TBirdsmouthJoint`.
* Added new method `add_group_element` to `TimberModel`.
* Added new method `has_group` to `TimberModel`.
* Added new method `get_elements_in_group` to `TimberModel`.
* Added attribute `is_group_element` to `TimberElement`.
* Added `JointRule.joints_from_beams_and_rules()` static method 
* Added `Element.reset()` method.
* Added new `fasteners.py` module with new `Fastener` element type.
* Added new `compas_timber._fabrication.Lap`.
* Added `Joint_Rule_From_List` GH Component that takes lists of beams to create joints.
* Added `MIN_ELEMENT_COUNT` and `MAX_ELEMENT_COUNT` class attributes to `Joint`.
* Added `element_count_complies` class method to `Joint`.
* Added `compas_timber.fasteners.FastenerTimberInterface`.
* Added `compas_timber.connections.BallNodeJoint`.
* Added `compas_timber.elements.BallNodeFastener`.
* Added `transform()` method to `Feature` types.
* Added `FastenerInterfaceComponent` GH component.
* Added `ShowElementsByType` GH Component.
* Added `fasteners` property to `TimberModel`.
* Added `BTLx_Feature` GH component.
* Added `CT_Beams_From_Mesh` GH component.
* Added new `compas_timber._fabrication.FrenchRidgeLap`.
* Added new `compas_timber.connections.LFrenchRidgeLapJoint`.
* Added new `compas_timber._fabrication.Tenon` and `compas_timber._fabrication.Mortise`.
* Added new `compas_timber.connections.TTenonMortiseJoint`.
* Added `create` override to `BallNodeJoint`.
* Added `PlateFastener` class.
* Added `errors` directory and `__init__.py` module.
* Added new `compas_timber._fabrication.Slot`.
* Added new `compas_timber._fabrication.SlotParams`.

 

### Changed

* Changed incorrect import of `compas.geometry.intersection_line_plane()` to `compas_timber.utils.intersection_line_plane()`
* Renamed `intersection_line_plane` to `intersection_line_plane_param`.
* Renamed `intersection_line_line_3D` to `intersection_line_line_param`.
* Adjusted functions in `compas_timber._fabrication.DovetailMortise` and `compas_timber.connections.TDovetailJoint`.
* Added `conda-forge` channel to installation instructions.
* Fixed `**kwargs` inheritance in `__init__` for joint modules: `LMiterJoint`, `TStepJoint`, `TDovetailJoint`, `TBirdsmouthJoint`.
* Fixed GUID assignment logic from `**kwargs` to ensure correct fallback behavior for joint modules: `LMiterJoint`, `TStepJoint`, `TDovetailJoint`, `TBirdsmouthJoint`.
* Changed `model.element_by_guid()` instead of direct `elementsdict[]` access for beam retrieval in joint modules: `LMiterJoint`, `TStepJoint`, `TDovetailJoint`, `TBirdsmouthJoint`.
* Reworked the model generation pipeline.
* Reworked `comply` methods for `JointRule`s. 
* Fixed error with angle and inclination calculation in `compas_timber._fabrication.JackRafterCut` 
* Changed `compas_timber.connections.TButtJoint` and `compas_timber.connections.LButtJoint` by using the new implemented BTLx Processes to define the Joints
* Changed `DirectJointRule` to allow for more than 2 elements per joint.
* Changed `beam` objects get added to `Joint.elements` in `Joint.create()`.
* Fixed bug in vizualization of tenon/mortise in `compas_timber._fabrication.StepJoint`and `compas_timber._fabrication.StepJointNotch`.
* Changed `model.process_joinery()`so that it calls `joint.check_elements_compatibility()` before adding extensions and features.
* Fixed incorrect data keys for `beam_guid` in the `__data__` property for joint modules: `LMiterJoint`, `TStepJoint`, `TDovetailJoint`, `TBirdsmouthJoint`, `LFrenchRidgeLapJoint`.
* Fixed `JointRuleFromList` GH component.
* Changed `TButtJoint` to take an optional `PlateFastener`.
* Moved `FeatureApplicationError`, `BeamJoiningError`, and `FastenerApplicationError` to `errors.__init__.py`.
* Fixed a bug that occured when parallel beams are joined in the BallNodeJoint.
* Fixed `L_TopoJointRule`, `T_TopoJointRule` and `X_TopoJointRule` for cases where `Joint.SUPPORTED_TOPOLOGY` is a single value or a list.
* Fixed bug in `JointRule.joints_from_beams_and_rules()` that caused failures when topology was not recognized.
* Implemented `max_distance` parameter in `JointRule.joints_from_beams_and_rules()` and `JointRule.comply` methods.
* Bux fixes from extra comma argument and `max_distance` not implemented in `DirectRule.comply`.

### Removed

* Removed module `compas_timber.utils.compas_extra`.
* Removed a bunch of spaghetti from `CT_model` GH component.
* Removed module `compas_timber.fabrication.joint_factories.t_butt_factory`.
* Removed module `compas_timber.fabrication.joint_factories.l_butt_factory`.
* Removed module `compas_timber.connections.butt_joint`.
* Removed module `compas_timber.connections.french_ridge_lap`.
* Removed module `compas_timber.fabrication.joint_factories.french_ridge_factory`.
* Removed module `compas_timber.fabrication.btlx_processes.btlx_french_ridge_lap`.

## [0.11.0] 2024-09-17

### Added

* Added bake component for `Plate` elements.
* Added default paramteters for `Surface Model` in the GH Component

### Changed

* Fixed wrong image file paths in the Documentation.
* Changed `TimberModel.beams` to return generator of `Beam` elements.
* Changed `TimberModel.walls` to return generator of `Wall` elements.
* Changed `TimberModel.plates` to return generator of `Plate` elements.
* Changed `TimberModel.joints` to return generator of `Joint` elements.
* Fixed polyline analysis for generating `SurfaceModel`
* Fixed errors in debug info components.

### Removed


## [0.10.1] 2024-09-11

### Added

### Changed

* Implemented a workaround for https://github.com/gramaziokohler/compas_timber/issues/280.

### Removed


## [0.10.0] 2024-09-11

### Added

* Added `SurfaceModelJointOverride` GH Component.
* Added `Plate` element.
* Added attribute `plates` to `TimberModel`.
* Added `SurfaceModelJointOverride` GH Component
* Added `ShowSurfaceModelBeamType` GH Component
* Re-introduced attribute `key` in `Beam`.
* Added attribute `key` to `Plate`.
* Added generation of `plate` elements to the `SurfaceModel`

### Changed

* Updated documentation for Grasshopper components.
* Fixed missing input parameter in `SurfaceModelOptions` GH Component.
* Fixed error with tolerances for `SurfaceModel`s modeled in meters.
* Renamed `beam` to `element` in different locations to make it more generic.
* Fixed `AttributeError` in `SurfaceModel`.
* Updated example scripts.
* Calling `process_joinery` in `SurfaceModel`.
* Changed how `BeamDefinition` and `Plate` types are handled in `SurfaceModel`
* Changed the `get_interior_segment_indices` function to work when there are multiple openings.
* Renamed `ShowSurfaceModelBeamType` to `ShowBeamsByCategory`.
* Changed `SurfaceModel` component input handling to give warnings instead of errors.

### Removed

* Removed `add_beam` from `TimberModel`, use `add_element` instead.
* Removed `add_plate` from `TimberModel`, use `add_element` instead.
* Removed `add_wall` from `TimberModel`, use `add_element` instead.

## [0.9.1] 2024-07-05

### Added

* Added `ref_frame` attribute to `Beam`.
* Added `ref_sides` attribute to `Beam`.
* Added `ref_edges` attribute to `Beam`.

### Changed

* Fixed error in BakeWithBoxMap component.
* Added `add_extensions` to `Joint` interface.
* Added `process_joinery` to `TimberModel`.
* Features are not automatically added when creating a joint using `Joint.create()`.
* Features are not automatically added when de-serializing.

### Removed


## [0.9.0] 2024-06-14

### Added

* Added `birdsmouth` parameter to `butt_joint` which applies a `btlx_double_cut` process to the part. 
* Added `BTLxDoubleCut` BTLx Processing class.
* Added BTLx support for `TButtJoint` and `LButtJoint`
* Added `BTLxLap` process class.

### Changed

* Moved module `workflow` from package `ghpython` to new package `design`.
* Moved `compas_timber.ghpython.CategoryRule` to `compas_timber.design`.
* Moved `compas_timber.ghpython.DirectRule` to `compas_timber.design`.
* Moved `compas_timber.ghpython.JointRule` to `compas_timber.design`.
* Moved `compas_timber.ghpython.TopologyRule` to `compas_timber.design`.
* Moved `compas_timber.ghpython.JointDefinition` to `compas_timber.design`.
* Moved `compas_timber.ghpython.FeatureDefinition` to `compas_timber.design`.
* Moved `compas_timber.ghpython.DebugInfomation` to `compas_timber.design`.

### Removed


## [0.8.1] 2024-06-13

### Added

### Changed

* Fixed import errors in GH components.
* Updated GH example file.

### Removed


## [0.8.0] 2024-06-12

### Added

* Added attribute `geometry` to `Beam`.
* Added `center_of_mass` property to Assembly class.
* Added `volume` property to Assembly class.
* Added new element type `Wall`.

### Changed

* Reduced some boilerplate code in `Joint` subclasses.
* Added argument `beams` to `Joint.__init__()` which expects tuple containing beams from implementing class instance.
* Renamed `TimberAssembly` to `TimberModel`.
* Renamed `compas_timber.assembly` to `compas_timber.model`.
* Renamed `compas_timber.parts` to `compas_timber.elements`.
* Based `Beam` on new `compas_model.elements.Element`.
* Based `TimberModel` on new `compas_model.model.Model`.
* Based `Joint` on new `compas_model.interactions.Interaction`.
* Removed support for Python `3.8`.

### Removed

* Removed `joint_type` attributes from all `Joint` classes.
* Removed argument `cutoff` from `LMiterJoint` as it was not used anywhere.
* Removed argument `gap` from `TButtJoint` as it was not used anywhere.
* Removed argument `gap` from `FrenchRidgeLap` as it was not used anywhere.
* Removed class `JointOptions` as not used anymore.
* Removed module `compas_timber.consumers`.
* Removed unused method `TButtJoint.get_cutting_plane()`.

## [0.7.0] 2024-02-15

### Added

* Added `debug_geometries` attribute to `BeamJoiningError`.
* (Re)added `BooleanSubtraction` feature.
* Added flag `modify_cross` to `L-Butt` joint.
* Added flag `reject_i` to `L-Butt` joint.
* Added new `NullJoint`.
* Added `mill_depth` argument to butt joints, with geometric representation of milled recess in cross beam.
* Added `ButtJoint` class with methods common to `LButtJoint` and `TButtJoint`
* Added new `L_TopologyJointRule`, `T_TopologyJointRule`, `X_TopologyJointRule` GH components
* Added GH component param support functions in `compas_timber.ghpython.ghcomponent_helpers.py`
* Added `topos` attribute to `CategoryRule` to filter when joints get applied
* Added new `SurfaceAssembly` class
* Added GH component `SurfaceAssembly` which directly generates a `TimberAssembly` with standard wall framing from a planar surface. 
* Added GH component `SurfaceAssemblyOptions`
* Added GH component `CustomBeamDimensions` for `SurfaceAssembly`

### Changed

* `BeamFromCurve` GH component accepts now referenced Rhino curves, referenced Rhino object IDs and internalized lines.
* `BeamFromCurve` GH component accepts now referenced Rhino curves, referenced Rhino object IDs and internalized lines.
* Fixed `FeatureError` when L-Butt applies the cutting plane.
* Fixed T-Butt doesn't get extended to cross beam's plane.
* `SimpleSequenceGenerator` updated to work with `compas.datastructures.assembly` and generates building plan acording to type.
* Changed GH Categories for joint rules.
* Made `beam_side_incident` a `staticmethod` of `Joint` and reworked it.
* Extended `DecomposeBeam` component to optionally show beam frame and faces.
* Changed `CategoryJointRule` and `DirectJointRule` to a dynamic interface where joint type is selected with right click menu
* Changed `Assembly` GH component to apply category joints if the detected topology is in `CategoryRule.topos`
* Changed `TopologyJoints` GH component to `DefaultJoints` Component, which applies default joints based on topology. 

### Removed

* Removed component `ShowBeamFrame`.
* Changed GH Categories for joint rules
* `BrepGeometryConsumer` continues to apply features even after the first error.
* `DrillHole` component calculates length from input line.
* `DrillHole` has default diameter proportional to beam cross-section.
* Removed input `Length` from `DrillHole` component.
* Fixed broken `TrimmingFeature` component.
* Removed all `JointOption` components. these are accessed in context menu of joint rules.

## [0.6.1] 2024-02-02

### Added

### Changed

### Removed


## [0.6.0] 2024-02-02

### Added

### Changed

* Updated COMPAS dependency to `2.0.0`!

### Removed


## [0.5.1] 2024-01-31

### Added

* Added missing documentation for module `ghpython.workflow.py`.
* Added missing documentation for package `connections`.
* `compas_timber.__version__` now returns current version.

### Changed

### Removed


## [0.5.0] 2024-01-31

### Added

* Added class `DebugInformation` to `workflow.py`.
* Added new component `ShowFeatureErrors`.
* Added new component `ShowJoiningErrors`.
* Added `FeatureApplicator` classes which report errors during feature application.
* Added `L-HalfLapJoint`.
* Added `T-HalfLapJoint`.
* Added `ShowTopologyTypes` GH Component.

### Changed

* Feature application now fails more gracefully (un-processed geometry is returned).
* Attempting to join beams which are already joined raises `BeamJoiningError` instead of `AssemblyError`
* `Joint.add_features` which fails to calculate anything raises `BeamJoiningError`.
* Changed COMPAS dependency to `compas==2.0.0beta.4`.
* Assembly component shows blanks when `CeateGeometry` flag is set to `False`. 

### Removed

* Removed `JointDef` GH components.
* Removed `AutomaticJoint` GH Component. Joint rules are now input directly into `TimberAssembly`.

## [0.4.0] 2024-01-24

### Added

* Added `fabrication` package 
* Added `BTLx` as a wrapper for `TimberAssembly` to generate .btlx files for machining timber beams
* Added `BTLxPart` as wrapper for `Beam`
* Added `joint_factories` folder and factories for existing joints except `X-HalfLap`
* Added `btlx_processes` folder and processes `JackCut` and `FrenchRidgeHalfLap`
* Added `BTLx` Grasshopper component
* Added `FrenchRidgeHalfLap` joint
* Added `DrillHole` Feature.
* Added `DrillHoleFeature` Grasshopper component.
* added `JointOptions` GH Components for all current joint types. This allows joint parameter definition in GH
* added `DirectJointRules` GH Component 
* added `TopologyJointRules` GH Component 
* added `BTLx` as a wrapper for `TimberAssembly` to generate .btlx files for machining timber beams
* added `BTLxPart` as wrapper for `Beam`
* added `joint_factories` folder and factories for existing joints except `X-HalfLap`
* added `btlx_processes` folder and processes `JackCut` and `FrenchRidgeHalfLap`
* added `BTLx` Grasshopper component
* added `FrenchRidgeHalfLap` joint


### Changed

* Changed `Beam` definition to include `blank_frame` and `blank_length` attributes 
* Replaced `Artist` with the new `Scene`.
* Changed type hint for argument `Centerline` of GH component `BeamFromCurve` to `Guid`.
* Curve ID of beam curves are now always stored in `Beam.attributes["rhino_guid"]`.
* Fixed `FindBeamByGuid` component.
* Bumped required COMPAS version to `2.0.0beta.2`.
* Changed docs theme to the new `sphinx_compas2_theme`.
* Re-worked component `BakeBoxMap` to advanced mode.
* Removed call to `rs.Redraw()` in `BakeBoxMap` which was causing GH document to lock (cannot drag).

### Removed


## [0.3.2] 2023-11-17

### Added

* Added now released COMPAS `2.0.0a1` to requirements.

### Changed

* Explicitly added attribute `key` to (de)serialization of `Beam`.

### Removed


## [0.3.1] 2023-09-18

### Added

### Changed

### Removed


## [0.3.0] 2023-09-18

### Added

* Added new joint type: Half-lap joint.

### Changed

* Beam transformed geometry with features is available using property `geometry`.
* Adapted the `Data` interface of `Beam` and `Assembly` according to the changes in COMPAS core.
* Beam geometry is created on demand.
* Adapted the `Data` interface of `Joint` and its implementations according to the changes in COMPAS core.
* Explicitly choosing `Grasshopper` context for the `Artist` in `ShowAssembly` component.

### Removed

* Removed method `Beam.get_geometry`.

## [0.2.16] 2023-05-16

### Added

### Changed

### Removed


## [0.2.15] 2023-05-15

### Added

### Changed

### Removed


## [0.2.14] 2023-05-15

### Added

### Changed

### Removed


## [0.2.13] 2023-05-15

### Added

### Changed

### Removed


## [0.2.12] 2023-05-15

### Added

### Changed

### Removed


## [0.2.11] 2023-05-15

### Added

### Changed

### Removed


## [0.2.10] 2023-05-14

### Added

### Changed

### Removed


## [0.2.9] 2023-05-12

### Added

### Changed

### Removed


## [0.2.8] 2023-05-12

### Added

### Changed

### Removed


## [0.2.7] 2023-05-12

### Added

### Changed

### Removed


## [0.2.6] 2023-05-12

### Added

### Changed

### Removed


## [0.2.5] 2023-05-12

### Added

### Changed

### Removed


## [0.2.4] 2023-05-12

### Added

### Changed

### Removed


## [0.2.3] 2023-05-12

### Added

### Changed

### Removed


## [0.2.2] 2023-05-12

### Added

### Changed

### Removed


## [0.2.1] 2023-05-12

### Added

### Changed

### Removed


## [0.2.0] 2023-05-11

### Added

* Integrated RTree search for neighboring beams using Rhino and CPython plugins.

### Changed

### Removed
