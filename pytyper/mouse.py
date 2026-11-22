import math
import random
import time

import interception

from . import config

try:
    from pyclick.humancurve import HumanCurve
except ImportError:  # pragma: no cover - pyclick is a declared dependency
    HumanCurve = None

try:
    from interception.constants import MouseFlag
    from interception.inputs import _g_context as _mouse_context
    from interception.strokes import MouseStroke
except Exception:  # pragma: no cover - different interception release
    _mouse_context = None
    MouseFlag = MouseStroke = None

# Never move the cursor in fewer, bigger hops than this.
MIN_STEP_DELAY = 0.005
_screen = {"width": 0, "height": 0}


def _screen_size():
    if not _screen["width"]:
        import ctypes

        user32 = ctypes.windll.user32
        _screen["width"] = int(user32.GetSystemMetrics(0)) or 1920
        _screen["height"] = int(user32.GetSystemMetrics(1)) or 1080
    return _screen["width"], _screen["height"]


def _clamp(point):
    """Keep a position inside the physical screen so the cursor never jumps."""
    width, height = _screen_size()
    x = min(max(0, int(round(float(point[0])))), width - 1)
    y = min(max(0, int(round(float(point[1])))), height - 1)
    return x, y


def _to_absolute(value, extent):
    """Map a pixel coordinate to the 16-bit absolute space Windows uses.

    The midpoint keeps the round trip pixel exact instead of landing 1 px
    short like a plain scale does.
    """
    scaled = int(round((value + 0.5) * 0xFFFF / extent))
    return max(0, min(0xFFFF, scaled))


def _place(point):
    """Put the cursor on one absolute, non-coalesced position of the path.

    Absolute strokes are not affected by pointer acceleration, and
    MOUSE_MOVE_NOCOALESCE stops Windows from merging the samples, which is
    what made long moves look like a teleport.
    """
    x, y = _clamp(point)
    width, height = _screen_size()
    if _mouse_context is None:  # pragma: no cover - fallback path
        interception.move_to(x, y)
        return
    flags = int(MouseFlag.MOUSE_MOVE_ABSOLUTE | MouseFlag.MOUSE_MOVE_NOCOALESCE)
    stroke = MouseStroke(flags, 0, 0, _to_absolute(x, width), _to_absolute(y, height))
    _mouse_context.send(_mouse_context.mouse, stroke)


def _densify(start, points, max_step):
    """Interpolate the path so no two samples are farther apart than max_step."""
    out = []
    previous = start
    for point in points:
        step = math.hypot(point[0] - previous[0], point[1] - previous[1])
        if step > max_step:
            parts = int(math.ceil(step / max_step))
            for index in range(1, parts):
                ratio = index / parts
                out.append((previous[0] + (point[0] - previous[0]) * ratio,
                            previous[1] + (point[1] - previous[1]) * ratio))
        out.append(point)
        previous = point
    return out


def _pace(points, start, duration):
    """Spread `duration` over the path: slow at both ends, quicker in between."""
    lengths = []
    previous = start
    for point in points:
        lengths.append(math.hypot(point[0] - previous[0], point[1] - previous[1]))
        previous = point
    total = sum(lengths)
    if total <= 0:
        return [MIN_STEP_DELAY for _ in points]

    weights = []
    travelled = 0.0
    for length in lengths:
        middle = (travelled + length / 2.0) / total
        speed = min(1.0, 0.35 + 2.0 * middle, 0.35 + 2.0 * (1.0 - middle))
        weights.append(max(length / total, 1e-6) / speed)
        travelled += length

    scale = duration / sum(weights) if sum(weights) else 0.0
    return [max(MIN_STEP_DELAY, weight * scale) for weight in weights]


class MouseController:
    def __init__(self):
        self.mouse = None

    def begin(self):
        self.mouse = True

    def _path(self, start, target):
        """Compute a pyclick path from `start` to `target`."""
        cfg = config.cfg
        dx = target[0] - start[0]
        dy = target[1] - start[1]
        distance = math.hypot(dx, dy)
        max_step = max(2.0, float(getattr(cfg, "MOUSE_MAX_STEP_PX", 6)))
        wanted = min(max(6, int(cfg.MOUSE_CURVE_POINTS)),
                     max(6, int(math.ceil(distance / max_step)) + 1))

        if HumanCurve is None:  # pragma: no cover - pyclick is required
            raw = [(start[0] + dx * i / (wanted - 1), start[1] + dy * i / (wanted - 1))
                   for i in range(1, wanted)]
        else:
            curve = HumanCurve(
                start,
                target,
                offsetBoundaryX=max(6, min(60, int(abs(dx) / 2))),
                offsetBoundaryY=max(6, min(60, int(abs(dy) / 2))),
                knotsCount=max(1, int(cfg.MOUSE_CURVE_KNOTS)),
                distortionMean=1,
                distortionStdev=0.5,
                distortionFrequency=0.5,
                targetPoints=wanted,
            )
            raw = [(float(px), float(py)) for px, py in curve.points][1:]

        if not raw:
            return [target]
        raw[-1] = (float(target[0]), float(target[1]))
        return _densify(start, raw, max_step)

    def move_offset(self, dx: int, dy: int):
        """Glide the cursor along a pyclick path to the requested offset."""
        start = tuple(int(value) for value in interception.mouse_position())
        target = _clamp((start[0] + int(dx), start[1] + int(dy)))
        if target == start:
            return
        points = self._path(start, target)
        distance = math.hypot(target[0] - start[0], target[1] - start[1])
        base = max(0.12, config.cfg.MOUSE_MOVE_DURATION_MS / 1000.0)
        duration = base * min(1.3, 0.35 + distance / 500.0)
        deadline = time.perf_counter()
        for point, delay in zip(points, _pace(points, start, duration)):
            _place(point)
            deadline += delay
            remaining = deadline - time.perf_counter()
            if remaining > 0:
                time.sleep(remaining)

    def move_random(self, radius: int):
        self.move_offset(random.randint(-radius, radius), random.randint(-radius, radius))

    def thinking_scroll(self):
        """Occasionally scroll the wheel while the typer is 'thinking'."""
        cfg = config.cfg
        if random.randrange(100) >= cfg.THINK_SCROLL_PROBABILITY_PERCENT:
            return
        ticks = random.choice((-2, -1, 1, 2))
        direction = "up" if ticks > 0 else "down"
        for _ in range(abs(ticks)):
            interception.scroll(direction)
        time.sleep(random.uniform(0.03, 0.12))

    def maybe_action(self):
        from . import controller
        if controller.is_stopped():
            return
        cfg = config.cfg
        if random.randrange(100) >= cfg.MOUSE_PROBABILITY_PERCENT:
            return
        r = random.randrange(100)
        clicks_allowed = not bool(getattr(cfg, "VERIFY_TYPED_LINES", True))
        if r < 35:
            self.move_random(60)
        elif r < 60 and clicks_allowed:
            # Small drag with the left button (CLI sessions only: a click would
            # move the caret away from the text being verified and typed).
            interception.mouse_down("left")
            self.move_random(12)
            interception.mouse_up("left")
        elif r < 85:
            ticks = random.randint(-3, 3)
            for _ in range(abs(ticks)):
                interception.scroll("up" if ticks > 0 else "down")
            time.sleep(0.06)
            self.move_random(40)
        else:
            self.move_random(120)
            time.sleep(random.uniform(0.2, 0.6))