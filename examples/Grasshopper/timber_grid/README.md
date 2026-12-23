# Timber grid: from a grid to milled joints

A complete workflow in Rhino 8 and Grasshopper with the rotational joints of COMPAS Timber: beams from centerlines, joints
designed in the [Joint Explorer](../../model/0014_joint_explorer.py), a model with its cut beams, BTLx, an assembly
simulation, and CNC toolpaths for a five-axis machine. It follows COMPAS Timber's own components; what it adds stands
between them and can be left out.

![The workflow: steps, data and files](workflow.png)

## What you need

* Windows and Rhino 8. The two windows, the joint designer and the toolpath planner, are started the Windows way.
* COMPAS Timber's components in Rhino, see [Timber Design](https://github.com/gramaziokohler/timber_design). The
  example was made with version 0.3.1.
* This repository, cloned, on the branch with the rotational joints, with a Python environment `.venv` in it for the two
  windows:

  ```bash
  git clone https://github.com/gramaziokohler/compas_timber.git
  cd compas_timber
  git checkout rotational-joints
  python -m venv .venv
  .venv\Scripts\activate
  pip install -e ".[viz]"
  ```

  An environment somewhere else: add its folder to `ENVIRONMENTS` in [gh_launch.py](workflow/gh/gh_launch.py).

The components take COMPAS Timber from this repository, not the version installed in Rhino, and install nothing there. In
the same Rhino, other definitions with COMPAS Timber's components then use this one too, until you restart Rhino.

## Step by step

Open `timber_grid.3dm`, then `timber_grid.gh`, from this folder. The first solution takes some seconds.

1. **Voxel boxes.** The cubes on the layer "voxels" stand in for a design. Move, add or delete them; the rest follows.
2. **Voxel grid** makes a centerline per beam: columns (C), X beams, Y beams, and lock beams (L) across the Y beams. For a
   design of your own, give your centerlines and categories to the next step instead.
3. **Beam from Curve** is COMPAS Timber's component.
4. **Joints** names the beams (C01, X01, ...) and finds how they meet. Until you design them, the joints come as the
   library makes them by default. See [The joint designer](#the-joint-designer).
5. **Model** is COMPAS Timber's component, made faster: several beams at a time, beams cut alike once.
6. **Write BTLx** is COMPAS Timber's component. Set `write` to True; the file goes to the folder `exchange`.
7. **Assembly simulation.** Move `progress` from 0 to 1: each beam goes in the way its joints let it, swinging about the
   axis of a rotational joint, sliding into a conventional lap. Hide the Model's preview meanwhile.
8. **Toolpath planner.** See [The toolpath planner](#the-toolpath-planner).

Which beam of a crossing is male is up to the panels `CatA` and `CatB` before the joint rules: X into C, Y into X, L into Y.
All joints in which one beam is male have to share one rotation axis, or it cannot swing in.

## The joint designer

This is the Joint Explorer, opened on the joints of your structure instead of a single one:

1. Press **define joints**. A window opens with a "Family" dropdown: the joints grouped by how their beams meet, X, T or
   L. The beams' sizes come from Grasshopper and are locked.
2. Pick a joint type under "Type": a rotational joint or a conventional lap. Then change its parameters.
3. For a joint that should differ from its family, pick it in the "Joint" dropdown before you change anything.
4. Press **Send to Grasshopper**. The joints there change, and Rhino comes to the front. Until then, what you change is a
   draft which Grasshopper does not see.

**Profiles drawn in Rhino.** Draw closed polylines on a layer, name them, and let
[rotational_lap_sections.py](../rotational_lap_sections.py) write them to `exchange/sections.json` (its `path`). They
appear in the designer's "Section" dropdown, and an open designer follows your changes. The file's first lines tell how
to call it from a component.

The explorer also works on its own, without this workflow: see the
[guide](../../../docs/guides/t_rotational_tenon_mortise.md#joint-explorer).

## The toolpath planner

Once the design is final, press **plan toolpaths**. A window opens with all beams, lying as on the machine; a beam lies
twice where its joints open to two sides.

* Click a beam's tag, then one of its joints. Each joint starts with a plan: roughing, then finishing.
* Click faces, contours or BTLx cuts to say what a tool goes over, and choose the tool, the strategy and its settings. A
  plan holds for all joints alike, unless you give one joint its own.
* Play it: the tool takes off the wood. Amber is still to be milled, red was cut too deep.
* **Export .hop** writes a program per position, reads it back and compares it with the toolpaths, and adds an air run,
  30 mm off the beam.

The programs are for a machine run by HOPS and need [easyhops](https://github.com/anjakunic/easyhops), its branch
`feature/vector-milling`, cloned beside `compas_timber` or installed in `.venv`. The rest of the planner works without.

The tools in [example.too](workflow/planner/example.too) are an example. Export your machine's own list from HOPS and put
the `.too` file in the folder `exchange`. The starting plans look for the tools 403 (flat), 390 (ball nose), 301 (V) and 502
(dovetail); with other numbers, change them in the planner, or the recipes in [plans.py](workflow/planner/plans.py).

> **Check every program** in HOPS and in an air run before you mill. The planner knows the beam and the tool, not your
> machine, its clamps or its table.

## Files exchanged

In the folder `exchange`, made when it is first needed and not kept in git. Each file has one writer.

| File | Written by | Read by | What it holds |
| --- | --- | --- | --- |
| `families.json` | Joints | joint designer | the joints found, by topology, and their beams' sizes |
| `designs.json` | joint designer | Joints | the joint types and parameters you sent |
| `sections.json` | rotational_lap_sections.py | joint designer | your profiles, if you draw any |
| `timber_grid.btlx` | Write BTLx | machines that read BTLx | all beams with their processings |
| `beams.json`, `beams/*.stp` | Toolpath planner | the planner's window | all beams with their joints and cuts, and their Breps |
| `toolpaths.json` | the planner's window | itself | the plans you changed |
| `hop/*.hop`, `programs.json` | the planner's window | HOPS; itself | the programs, and which are out of date |

## The code

| Folder | What is in it |
| --- | --- |
| `workflow/components` | the scripts inside the Grasshopper components, which keep a copy of their own |
| `workflow/gh` | what those scripts call, in Rhino's Python |
| `workflow/timber_grids` | the grid, families and motions, in plain Python without Rhino |
| `workflow/planner` | the toolpath planner, in the `.venv` Python |

Changes in `gh` and `timber_grids` count at the next recompute, without restarting Rhino. `beam.py`, `btlx.py`, `model.py` and
the two rule components are those of [Timber Design](https://github.com/gramaziokohler/timber_design) (MIT License) with the
changes marked in them.

## If something does not work

* **"Open the .gh file from its folder"**: the definition was saved or copied elsewhere. It needs `workflow` beside it.
* **"No Python environment"**: make `.venv` as above.
* **A window does not open**: the last lines of `exchange/designer.log` or `exchange/planner.log` tell why.
* **A beam is not cut as designed**: the Model's `DebugInfo` output names the beam and the cut.
