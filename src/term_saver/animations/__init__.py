"""Registry of terminal animations."""

from __future__ import annotations

from .base import BLACK, WHITE, Animation, Grid, hsv, lerp_color, rgb, scale_color
from .donut import DonutAnimation
from .fire import FireAnimation
from .fireworks import FireworksAnimation
from .life import LifeAnimation
from .matrix import MatrixAnimation
from .pipes import PipesAnimation
from .plasma import PlasmaAnimation
from .ripple import RippleAnimation
from .snake import SnakeAnimation
from .sort import SortAnimation
from .sort_race import SortRaceAnimation
from .starfield import StarfieldAnimation

# Order is also the order used by --list-animations.
_ANIMATIONS: tuple[type[Animation], ...] = (
    SnakeAnimation,
    PipesAnimation,
    SortAnimation,
    SortRaceAnimation,
    RippleAnimation,
    DonutAnimation,
    PlasmaAnimation,
    FireAnimation,
    LifeAnimation,
    StarfieldAnimation,
    MatrixAnimation,
    FireworksAnimation,
)

REGISTRY: dict[str, type[Animation]] = {cls.name: cls for cls in _ANIMATIONS}


def available_names() -> list[str]:
    return list(REGISTRY)


def create(name: str) -> Animation:
    return REGISTRY[name]()


def describe(name: str) -> str:
    return REGISTRY[name].description


def resolve_pool(animations: list[str] | tuple[str, ...] | None = None,
                 exclude: list[str] | tuple[str, ...] | None = None) -> list[str]:
    """Return the ordered list of animation names allowed for random rotation."""
    excluded = set(exclude or ())
    if animations:
        names: list[str] = []
        for name in animations:
            if name in REGISTRY and name not in excluded and name not in names:
                names.append(name)
        return names
    return [name for name in REGISTRY if name not in excluded]


__all__ = [
    "Animation",
    "Grid",
    "BLACK",
    "WHITE",
    "rgb",
    "hsv",
    "lerp_color",
    "scale_color",
    "REGISTRY",
    "available_names",
    "create",
    "describe",
    "resolve_pool",
]
