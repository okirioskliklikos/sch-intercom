from dataclasses import dataclass

W, H = 1920, 1080


@dataclass
class Frame:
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
