import random
import time

import interception

from . import config

try:
    from pyclick.humancurve import HumanCurve
except ImportError:  # pragma: no cover - pyclick is a declared dependency
    HumanCurve = None


class MouseController:
    def __init__(self):
        self.mouse = None

    def begin(self):
        self.mouse = True

    def _human_points(self, dx: int, dy: int):
        cfg = config.cfg
        start = interception.mouse_position()
        target = (start[0] + dx, start[1] + dy)
        points = max(4, int(cfg.MOUSE_CURVE_POINTS))

        if HumanCurve is None:
            return [(start[0] + dx * i / (points - 1),
                     start[1] + dy * i / (points - 1)) for i in range(points)]

        curve = HumanCurve(
            start,
            target,
            offsetBoundaryX=max(6, min(60, abs(dx))),
            offsetBoundaryY=max(6, min(60, abs(dy))),
            knotsCount=cfg.MOUSE_CURVE_KNOTS,
            distortionMean=1,
            distortionStdev=0.5,
            distortionFrequency=0.5,
            targetPoints=points,
        )
        return curve.points

    def move_offset(self, dx: int, dy: int):
        """Move the cursor along a pyclick curve, injected through Interception."""
        points = self._human_points(dx, dy)
        if len(points) < 2:
            return
        delay = config.cfg.MOUSE_MOVE_DURATION_MS / 1000.0 / (len(points) - 1)
        for raw_x, raw_y in points[1:]:
            interception.move_to(int(round(float(raw_x))), int(round(float(raw_y))))
            time.sleep(delay)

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
