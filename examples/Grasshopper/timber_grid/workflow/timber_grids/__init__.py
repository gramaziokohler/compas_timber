"""Timber grids: from a voxel model to the centerlines of a timber grid, and what goes to and from the joint explorer.

The standard library only, so that it can be tried without Rhino.

``voxels``
    A multi-resolution voxel model: its cells, nodes and edges.
``typologies``
    Rules which turn the edges of a voxel model into timber members.
``beams``
    The beams' frames and tags.
``families``
    Groups the joints into families which share a design in the joint explorer.
``exchange``
    The files the Grasshopper definition and the joint explorer exchange.
``motion``
    Where each beam is at a moment of the assembly.

"""
