# Shared left-tunnel routing for the Arena 2773 folding sentry.
# The production Arena adapter uses this before handing the final goal back
# to the normal route follower.  It is deliberately independent of baseline.
from __future__ import annotations

import math
from typing import Any

# Last flag: keep the robot folded while driving this leg.
ROUTE = [
    (8.90, 11.35, False),
    (9.32, 11.70, False),
    (9.32, 12.10, True),
    (9.32, 12.50, True),
    (9.32, 12.90, True),
    (9.32, 13.45, True),
    (9.32, 13.75, True),
    (10.60, 13.65, False),
    (12.65, 13.00, False),
    (12.65, 12.45, False),
]
# Reverse trip: highland -> left tunnel -> red-side floor.  The folded flags
# are reversed with the coordinates, so folding happens at the highland mouth
# and unfolding happens on the red-side approach.
INBOUND_ROUTE = list(reversed(ROUTE))


class TunnelPrelude:
    """Drive through the left road tunnel in both directions.

    The first version only handled the first entry and kept ``done`` set for
    the rest of the match, so every later return/entry fell back to the long
    outer route.  This class now tracks direction and re-arms after each
    crossing.
    """

    def __init__(self) -> None:
        self.index = 0
        self.active = False
        self.done = False
        self.mode: str | None = None  # "out" or "back"
        self.was_alive = True

    def reset(self) -> None:
        self.index = 0
        self.active = False
        self.done = False
        self.mode = None
        self.was_alive = True

    @staticmethod
    def _red_side(x: float, y: float) -> bool:
        # The red floor includes the base/supply area north of y=11.4 and the
        # road strip up to x~9.5.  The old y>11.4 => highland rule classified
        # the supply run as highland, so a return never re-entered the tunnel
        # and instead drove into the road humps.
        return x <= 9.5 or (x < 10.8 and y > 12.9)

    @staticmethod
    def _high_side(x: float, y: float) -> bool:
        return not TunnelPrelude._red_side(x, y)

    @staticmethod
    def _central_highland(x: float, y: float) -> bool:
        # Central highland is not the red-side tunnel approach.  Treating it
        # as red side made a revived sentry drive back towards (8.9, 11.35)
        # and press against the own-outpost geometry for the rest of the match.
        # Keep the own-outpost buff (11.46, 11.33) and the staging strip
        # north of y=10.8 out of this exclusion; otherwise a revived sentry
        # that has already reached the buff cannot hand control to the
        # return tunnel and oscillates in place against the deck geometry.
        return 9.0 < x < 18.0 and 3.0 < y < 10.8

    @staticmethod
    def _goal_is_high(goal: tuple[float, float]) -> bool:
        gx, gy = goal
        # Only east/north goals are high-side.  The red base/spawn is west of
        # x=9.5 and also has low y, so a plain ``gy < 10.8`` misclassified the
        # weak-base return goal as highland and sent the sentry into the outbound
        # tunnel instead of healing at base.
        return gx > 10.8 or (gx > 9.5 and gy < 10.8)

    def _route(self) -> list[tuple[float, float, bool]]:
        return INBOUND_ROUTE if self.mode == "back" else ROUTE

    @staticmethod
    def _nearest_index(route: list[tuple[float, float, bool]], x: float, y: float) -> int:
        return min(range(len(route)), key=lambda i: math.hypot(route[i][0] - x, route[i][1] - y))

    @staticmethod
    def _back_start_index(route: list[tuple[float, float, bool]], x: float, y: float) -> int:
        """Return entry index for the homeward crossing.

        From the own-outpost buff staging point the nearest inbound waypoint
        is (12.65, 12.45), east of the staging point; using it makes the
        sentry drive east first and only then turn west into the tunnel.
        On the north deck prefer a waypoint west of the current position.
        """
        if y > 10.8 and x > 10.6:
            # 只看折叠段之前的西侧航点；否则欧氏距离会选中洞另一侧的
            # (9.32, 11.70)，哨兵会直接顶着洞壁往西南推，永远不折叠。
            limit = next((i for i, wp in enumerate(route) if wp[2]), len(route))
            west = [i for i in range(limit) if route[i][0] < x - 0.3]
            if west:
                return min(west, key=lambda i: math.hypot(route[i][0] - x, route[i][1] - y))
        return TunnelPrelude._nearest_index(route, x, y)

    def _start_for(self, sentry: dict[str, Any],
                   goal: tuple[float, float]) -> str | None:
        x, y = float(sentry["x"]), float(sentry["y"])
        if self._central_highland(x, y):
            return None
        high_goal = self._goal_is_high(goal)
        if self._red_side(x, y) and high_goal:
            return "out"
        if self._high_side(x, y) and not high_goal:
            return "back"
        return None

    def step(self, sentry: dict[str, Any], goal: tuple[float, float] | None,
             task_state: int) -> dict[str, Any] | None:
        alive = bool(sentry.get("alive"))
        if not alive:
            self.was_alive = False
            return None
        if not self.was_alive:
            self.reset()
            self.was_alive = True
        if goal is None:
            return None

        # A task change can reverse the desired crossing mid-route.  Drop the
        # current leg rather than continuing the wrong way through a tunnel.
        if self.active:
            x, y = float(sentry["x"]), float(sentry["y"])
            if self.mode == "out" and self.index == 0 and self._central_highland(x, y):
                self.reset()
            elif self.mode == "out" and not self._goal_is_high(goal):
                self.reset()
            elif self.mode == "back" and self._goal_is_high(goal):
                self.reset()

        # Re-arm after a completed crossing.  The old code stayed ``done``
        # forever, which is why only the first highland entry used the tunnel.
        if self.done:
            # Re-arm on a goal-side change even if the robot drifted away from
            # the nominal endpoint.  Requiring the exact side here was what
            # left the old route active after one completed crossing.
            if self.mode == "out" and not self._goal_is_high(goal):
                self.reset()
            elif self.mode == "back" and self._goal_is_high(goal):
                self.reset()
            else:
                return None

        if not self.active:
            self.mode = self._start_for(sentry, goal)
            if self.mode is None:
                return None
            self.active = True
            if self.mode == "back":
                # Re-arming from a position already north of the mouth must not
                # force the first leg (12.65, 12.45); the baseline driver can
                # loop north and then cross the road bumps.  Start at the
                # nearest inbound waypoint instead.
                self.index = self._back_start_index(self._route(), float(sentry["x"]),
                                                    float(sentry["y"]))

        route = self._route()
        if self.index >= len(route):
            self.done = True
            self.active = False
            return None
        x, y, folded = route[self.index]
        distance = math.hypot(x - sentry["x"], y - sentry["y"])
        if distance <= 0.30:
            self.index += 1
            self.done = self.index >= len(route)
            return {"move": [0.0, 0.0], "brake": True, "transform": folded}
        if folded and float(sentry.get("transform_progress", 0.0) or 0.0) < 0.99:
            return {"move": [0.0, 0.0], "brake": True, "transform": True}
        return {
            "move": [(x - sentry["x"]) / distance, (y - sentry["y"]) / distance],
            "brake": True,
            "transform": folded,
        }
