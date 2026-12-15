from __future__ import annotations

from typing import List

from compas.data import Data
from compas_joining.fasteners import Fastener
from compas_joining.fasteners import FastenerPart


class FastenerSystem(Data):
    """The design-time recipe for a fastener: what a fastener designer authors and reuses across joints.

    A system is joint-agnostic: it declares the kind(s) of :class:`~compas_timber.fasteners.FastenerAnchor` it
    consumes (:attr:`ACCEPTS`) and knows how to build a fastener's parts from a set of anchors of that kind. It is
    plain data - not a :class:`~compas_model.elements.Element` - so it carries no guid and is never itself added to a
    model; it can be authored once and bound to as many joints as needed.

    :meth:`bind` is a pure factory: given a set of anchors, it returns a brand-new, fully-built
    :class:`~compas_timber.fasteners.Fastener` ready to be passed to
    :meth:`~compas_timber.model.TimberModel.add_fastener`. It never mutates the system itself, so the same system
    instance can be bound to multiple joints independently, and mutating it afterwards cannot retroactively affect a
    fastener it already produced.

    Attributes
    ----------
    ACCEPTS : list[:class:`~compas_timber.fasteners.AnchorKind`]
        The kinds of anchor this system binds to. Set by subclasses.
    """

    ACCEPTS: List = []

    def _validate_anchors(self, anchors: list) -> list:
        """Check that every anchor is of a kind this system accepts, returning them as a list.

        Parameters
        ----------
        anchors : list of :class:`~compas_timber.fasteners.FastenerAnchor`
            The anchors to validate.

        Returns
        -------
        list of :class:`~compas_timber.fasteners.FastenerAnchor`

        Raises
        ------
        ValueError
            If any of the anchors are not of a kind this system accepts.
        """
        anchors = list(anchors)
        wrong = [anchor for anchor in anchors if anchor.kind not in self.ACCEPTS]
        if wrong:
            raise ValueError("{} accepts {} anchors, got {}.".format(type(self).__name__, self.ACCEPTS, [anchor.kind for anchor in wrong]))
        return anchors

    def bind(self, anchors: list) -> "Fastener":
        """Build a fastener from this system's recipe, placed at the given anchors.

        Parameters
        ----------
        anchors : list of :class:`~compas_timber.fasteners.FastenerAnchor`
            The anchors to place the fastener's parts at. Every anchor must be of a kind this system accepts.

        Returns
        -------
        :class:`~compas_timber.fasteners.Fastener`
            A new fastener, its parts staged and positioned, ready to be added to a model.
        """
        raise NotImplementedError


__all__ = ["Fastener", "FastenerPart", "FastenerSystem"]
