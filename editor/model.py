from dataclasses import dataclass, field
from uuid import uuid4

W, H = 1920, 1080


@dataclass
class Frame:
    uid: str = field(default_factory=lambda: uuid4().hex)
    name: str = ""
    group: str = ""
    frozen: bool = False
    hidden: bool = False
    previous: tuple = ()
    source: object = None
    crop: tuple = ()
    flip_x: bool = False
    flip_y: bool = False
    back: bool = False
    locked: bool = True
    mode: int = 0
    light: int = 0
    contrast: int = 0
    saturation: int = 100
    x: float = 160
    y: float = 220
    width: float = 1300
    height: float = 210
    angle: float = 0
    opacity: int = 100
    radius: int = 0
    border: int = 0
    stroke: str = "#1d5a99"
    fill: str = "#00000000"
    style: int = 0
    vertical: int = 0
    wrap: bool = True
    fit: int = 0
    left: int = 16
    top: int = 10
    right: int = 16
    bottom: int = 10
    html: str = ""
    spacing: tuple = ()


def snap(start, size, targets, tolerance):
    delta, guide = min(
        (
            (target - point, target)
            for target in targets
            for point in (start, start + size / 2, start + size)
        ),
        key=lambda p: abs(p[0]),
    )
    return (start + delta, guide) if abs(delta) <= tolerance else (start, None)


@dataclass
class Page:
    frames: list[Frame] = field(default_factory=list)
    name: str = ""
    color: str = "#ffffff"
    uid: str = field(default_factory=lambda: uuid4().hex)


def fresh_ids(frames):
    groups = {}
    for f in frames:
        f.uid = uuid4().hex
        if f.group:
            f.group = groups.setdefault(f.group, uuid4().hex)
