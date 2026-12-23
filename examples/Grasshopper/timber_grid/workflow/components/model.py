"""Creates the timber model: COMPAS Timber's own Model component, with two changes, marked "changed": the beams are cut several
at a time, those cut alike once; and the cuts of earlier joints are not kept when only the joint rules change."""

# ruff: noqa: E402, F401, F821
import os
import sys

# the code of this example: the "workflow" folder beside the .gh file
HERE = ghenv.Component.OnPingDocument().FilePath  # given by Grasshopper
WORKFLOW = os.path.join(os.path.dirname(HERE or ""), "workflow")
if not os.path.isdir(WORKFLOW):
    raise ImportError("Open the .gh file from its folder in compas_timber's repository, with the folder workflow beside it.")
for path in (WORKFLOW, os.path.join(WORKFLOW, "gh")):
    if path not in sys.path:
        sys.path.insert(0, path)
sys.dont_write_bytecode = True  # no __pycache__ folders in the repository
import ct_setup

ct_setup.prepare()  # COMPAS Timber from this repository, with the rotational joints
from concurrent.futures import ThreadPoolExecutor

# --- from here on COMPAS Timber's own component, CT_Model of timber_design 0.3.1, changed where marked so ---
import Grasshopper
import Rhino
import scriptcontext
import System
from compas.scene import Scene
from compas.tolerance import TOL
from compas.tolerance import Tolerance
from timber_design.ghpython import error
from timber_design.ghpython import warning
from timber_design.workflow import DebugInfomation
from timber_design.workflow import JointRuleSolver

from compas_timber.elements import Beam
from compas_timber.elements import Plate
from compas_timber.errors import FeatureApplicationError
from compas_timber.model import TimberModel

# workaround for https://github.com/gramaziokohler/compas_timber/issues/280
TOL.absolute = 1e-6


class ModelComponent(Grasshopper.Kernel.GH_ScriptInstance):
    @property
    def component(self):
        return ghenv.Component  # type: ignore

    def RunScript(
        self,
        Elements: System.Collections.Generic.List[object],
        JointRules: System.Collections.Generic.List[object],
        Features: System.Collections.Generic.List[object],
        MaxDistance: float,
        CreateGeometry: bool,
    ):
        Elements = Elements or []
        JointRules = JointRules or []
        Features = Features or []

        # CPython GH doesn't auto-unwrap custom Python objects from GH_Goo wrappers
        JointRules = [getattr(j, "Value", j) for j in JointRules]
        Features = [getattr(f, "Value", f) for f in Features]

        if not Elements:
            warning(self.component, "Input parameter Elements failed to collect data")
        if not JointRules:
            warning(self.component, "Input parameter JointRules failed to collect data")
        if not Elements:
            return
        if MaxDistance is None:
            MaxDistance = TOL.ABSOLUTE

        tol = self.get_tol()
        Model = TimberModel(tolerance=tol)
        debug_info = DebugInfomation()

        self.add_elements_to_model(Model, Elements)
        if hasattr(Model, "connect_adjacent_panels"):
            Model.connect_adjacent_panels(max_distance=MaxDistance)

        JointRules = [j for j in JointRules if j is not None]
        if JointRules:
            solver = JointRuleSolver(JointRules, max_distance=MaxDistance)
            joint_errors, _ = solver.apply_rules_to_model(Model)
            for je in joint_errors:
                debug_info.add_joint_error(je)

        bje = Model.process_joinery()
        if bje:
            debug_info.add_joint_error(bje)

        if Features:
            feature_errors = self.handle_features(Features)
            debug_info.add_feature_error(feature_errors)

        Geometry, errors = self.handle_geometry(Model, CreateGeometry)
        for geo_error in errors:
            debug_info.add_feature_error(geo_error)

        if debug_info.has_errors:
            warning(self.component, "Error found during joint creation. See DebugInfo output for details.")

        return Model, Geometry, debug_info

    def get_tol(self):
        units = Rhino.RhinoDoc.ActiveDoc.GetUnitSystemName(True, True, True, True)
        if units == "m":
            return Tolerance(unit="M", absolute=1e-6, relative=1e-6)
        elif units == "mm":
            return Tolerance(unit="MM", absolute=1e-3, relative=1e-3)
        else:
            error(self.component, f"Unsupported unit: {units}")
            return

    def add_elements_to_model(self, model, elements):
        elements = [e for e in elements if e is not None]
        for element in elements:
            # changed: not those of joints, which stayed on the beams when only the joint rules changed: cut twice, or into the old joint
            saved_features = [f for f in getattr(element, "_features", []) if not getattr(f, "is_joinery", False)]
            element.reset()
            if saved_features and hasattr(element, "_features"):
                element._features.extend(saved_features)
            model.add_element(element)

    def handle_features(self, features):
        feature_errors = []
        features = [f for f in features if f is not None]
        for f_def in features:
            if not f_def.elements:
                warning(self.component, "Features defined in model must have elements defined. Features without elements will be ignored")
                continue
            for element in f_def.elements:
                try:
                    element.add_features(f_def.feature_from_element(element))
                except FeatureApplicationError as ex:
                    feature_errors.append(ex)
        return feature_errors

    def handle_geometry(self, Model, CreateGeometry):
        scene = Scene()
        errors = []
        if CreateGeometry:
            self.cut_beams(Model)  # changed
        for element in Model.elements():
            if CreateGeometry:
                if isinstance(element, Plate):
                    # TimberElement._geometry is not cleared by reset_computed, so element.geometry
                    # returns stale pre-joint geometry for Plates. Force fresh computation so
                    # extension planes set by add_extensions() are reflected in the output.
                    # TODO: this is probably a bug that needs to be fixed in compas_timber, but for now we can work around it here.
                    geo = element.compute_modelgeometry()
                else:
                    geo = element.geometry
                scene.add(geo)
                if getattr(element, "debug_info", False):
                    errors.append(element.debug_info)
            else:
                if isinstance(element, Beam):
                    scene.add(element.blank)
                elif isinstance(element, Plate):
                    scene.add(element.blank)
                else:
                    scene.add(element.geometry)
        return scene.draw(), errors

    # ---- changed for this example: the beams' geometry, made as `element.geometry` makes it, but by several threads and each shape once ----

    THREADS = 8

    def cut_beams(self, model):
        """Cuts the model's beams: `THREADS` at a time, beams cut alike once, and those cut alike in the last solution
        not again."""
        alike = {}
        for beam in model.beams:
            alike.setdefault(self.shape_key(beam), []).append(beam)
        kept_as = "timber_grids:cut:{}".format(self.component.InstanceGuid)
        kept = scriptcontext.sticky.get(kept_as) or {}
        new = sorted((key for key in alike if key not in kept), key=lambda key: -len(alike[key][0].features))
        with ThreadPoolExecutor(self.THREADS) as threads:
            cut = dict(zip(new, threads.map(lambda key: self.cut_beam(alike[key][0]), new)))
        cut.update((key, kept[key]) for key in alike if key in kept)
        for key, beams in alike.items():
            geometry, problems = cut[key]
            for beam in beams:
                beam._elementgeometry = geometry  # in the beam's own coordinates: `beam.geometry` moves it into place
                beam.debug_info = list(problems)
        scriptcontext.sticky[kept_as] = cut
        self.component.Message = "{} beams, {} shapes, {} cut".format(sum(len(beams) for beams in alike.values()), len(alike), len(new))

    @staticmethod
    def cut_beam(beam):
        beam.debug_info = []
        return beam.compute_elementgeometry(), list(beam.debug_info)

    @staticmethod
    def shape_key(beam):
        """What a beam's geometry is made from, to 0.0001: its blank and its features, whatever their order."""

        def flat(value):
            if isinstance(value, float):
                return round(value, 4) + 0.0
            if isinstance(value, (list, tuple)):
                return tuple(flat(item) for item in value)
            if isinstance(value, dict):
                return tuple((name, flat(item)) for name, item in sorted(value.items()) if name not in ("guid", "name"))
            if hasattr(value, "__data__"):
                return type(value).__name__, flat(value.__data__)
            return value if isinstance(value, (int, str, bool, type(None))) else repr(value)

        blank = [beam.length, beam.width, beam.height] + list(beam._resolve_blank_extensions())
        return flat(blank), tuple(sorted((flat(feature) for feature in beam.features), key=repr))
