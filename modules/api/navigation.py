"""The navigation registry (plan 3D): every area with its state, hidden, preview (dev build only) or live.

A stub in 3.1-B: no area is live yet. 3.1-D fills it, and the owner's re-audit switches an area to live (merge
point 3). session.capabilities returns live_areas() so a page hides buttons into areas that are not live.
"""
from types import MappingProxyType

STATES = ("hidden", "preview", "live")
AREAS = MappingProxyType({})


def live_areas():
    return sorted(area for area, state in AREAS.items() if state == "live")
