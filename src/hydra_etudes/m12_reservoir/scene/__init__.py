"""3D scenes built from the engine results (reservoir plan R4-R5). PROTOTYPE.

- `model`: Part / Track / Scene (plain JSON for the Studio viewer and the IFC writer);
  `Scene.missing_sources` = parts or tracks naming a step that is not in the trace.
- `rect_builder`: RectSceneBuilder (Builder): structure, water, rebar, chamber, access, tracks.
- `rect_study`: the chained demo study (tank, chamber, leak test, access, 24 h level) and its
  Studio contract.
"""

from .model import Part, Scene, Track
from .rect_builder import RectSceneBuilder

__all__ = ["Part", "RectSceneBuilder", "Scene", "Track"]
