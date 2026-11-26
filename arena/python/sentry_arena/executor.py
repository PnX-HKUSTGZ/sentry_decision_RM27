# Arena action executor for the red sentry.
# Navigation uses sdk.navigate; aiming uses sdk.aim_at/aim_pitch/intercept/can_fire.
from __future__ import annotations

import math
from typing import Any


class Executor:
    def __init__(self, sdk: Any, speed: float = 1.0, arrive_radius: float = 0.15,
                 stuck_window_s: float = 1.5, stuck_distance_m: float = 0.12) -> None:
        self.sdk = sdk
        self.speed = speed
        self.arrive_radius = arrive_radius
        self.stuck_window_s = stuck_window_s
        self.stuck_distance_m = stuck_distance_m
        self.last_goal: tuple[float, float] | None = None
        self.last_posture = "move"
        self.last_posture_time = -1e9
        self.last_local_target = 0
        self.last_remote_count = 0
        self.trail: list[tuple[float, float, float]] = []
        self.reached_reported = False
        self.stuck_until = -1.0
        self.escape: tuple[float, float] = (0.0, 0.0)
        self.escape_heading = 0.0
        self.escape_sign = 1.0

    def _goal(self, decision: dict[str, Any]) -> tuple[float, float] | None:
        goal = decision.get("nav_goal")
        if not isinstance(goal, dict):
            return None
        return float(goal["x"]), float(goal["y"])

    def _navigation(self, sentry: dict[str, Any], obs: dict[str, Any], decision: dict[str, Any],
                    now: float) -> tuple[dict[str, Any], bool, bool]:
        goal = self._goal(decision)
        if goal is None:
            self.last_goal = None
            self.trail.clear()
            self.reached_reported = False
            self.stuck_until = -1.0
            return {}, False, False

        if self.last_goal != goal:
            self.last_goal = goal
            self.trail.clear()
            self.reached_reported = False
            self.stuck_until = -1.0

        distance = math.hypot(goal[0] - sentry["x"], goal[1] - sentry["y"])
        if distance <= self.arrive_radius:
            self.trail.clear()
            self.stuck_until = -1.0
            if not self.reached_reported:
                self.reached_reported = True
                return {}, True, False
            return {}, False, False

        if now < self.stuck_until:
            return ({"move": [self.escape[0] * self.speed, self.escape[1] * self.speed],
                     "heading": self.escape_heading}, False, True)

        direction = self.sdk.navigate(sentry, goal, obs["arena"])
        vx, vy = direction
        if math.hypot(vx, vy) < 1e-6:
            return {"move": [0.0, 0.0]}, False, False

        heading = getattr(direction, "heading", None)
        action = {
            "move": [vx * self.speed, vy * self.speed],
            "heading": heading if heading is not None else math.atan2(vy, vx),
        }

        self.trail.append((now, sentry["x"], sentry["y"]))
        while self.trail and now - self.trail[0][0] > self.stuck_window_s:
            self.trail.pop(0)
        if len(self.trail) >= 5 and now - self.trail[0][0] >= 1.0 and not self.reached_reported:
            moved = math.hypot(self.trail[-1][1] - self.trail[0][1],
                               self.trail[-1][2] - self.trail[0][2])
            if moved < self.stuck_distance_m:
                angle = math.atan2(vy, vx) + math.pi + self.escape_sign * 0.8
                self.escape_sign *= -1.0
                self.escape = (math.cos(angle), math.sin(angle))
                self.escape_heading = angle
                self.stuck_until = now + 0.7
                self.trail.clear()
                return ({"move": [self.escape[0] * self.speed, self.escape[1] * self.speed],
                         "heading": self.escape_heading}, False, True)
        return action, False, False

    def _target(self, sentry: dict[str, Any], obs: dict[str, Any], decision: dict[str, Any]) -> dict[str, Any] | None:
        if decision.get("task_state") == 3:
            enemy = "blue" if obs["team"] == "red" else "red"
            outpost = obs["outposts"][enemy]
            if outpost["hp"] > 0 and outpost.get("armor_open"):
                return dict(outpost, kind="outpost")
        nearest = self.sdk.nearest_enemy(sentry, obs)
        if nearest is not None and self.sdk.distance(sentry, nearest) <= 15.0:
            return dict(nearest)
        return None

    def _aim_and_fire(self, sentry: dict[str, Any], obs: dict[str, Any],
                      decision: dict[str, Any]) -> dict[str, Any]:
        if not sentry.get("alive"):
            return {}
        target = self._target(sentry, obs, decision)
        if target is None:
            return {}
        try:
            lead = self.sdk.intercept(sentry, target) if target.get("vx") is not None or target.get("vy") is not None else target
            aim = self.sdk.aim_at(sentry, lead)
            pitch = self.sdk.aim_pitch(sentry, lead)
            reachable = self.sdk.ballistic_reachable(sentry, lead)
        except Exception:
            return {}
        action: dict[str, Any] = {"aim": aim, "pitch": pitch}
        if reachable and self.sdk.can_fire(sentry):
            action["fire"] = True
        return action

    def _posture(self, sentry: dict[str, Any], decision: dict[str, Any], now: float) -> dict[str, Any]:
        if not sentry.get("alive"):
            return {}
        wanted = decision.get("posture")
        if wanted not in ("attack", "defense", "move"):
            return {}
        if wanted == self.last_posture:
            return {}
        if now - self.last_posture_time < 5.0:
            return {}
        self.last_posture = wanted
        self.last_posture_time = now
        return {"posture": wanted}

    def _actions(self, decision: dict[str, Any]) -> dict[str, Any]:
        merged: dict[str, Any] = {}
        for item in decision.get("actions") or []:
            kind = int(item.get("kind", 0))
            target = int(item.get("value", 0))
            if kind == 1:
                amount = target - self.last_local_target
                self.last_local_target = target
                if amount >= 10:
                    merged["buy_ammo"] = {"amount": amount, "remote": False}
            elif kind == 4:
                if target > self.last_remote_count:
                    self.last_remote_count = target
                    merged["buy_ammo"] = {"amount": 100, "remote": True}
            elif kind == 2:
                # Arena has no free-revive confirmation; natural respawn is automatic.
                pass
            elif kind == 3:
                merged["revive"] = True
            elif kind == 5:
                merged["remote_heal"] = True
        return merged

    def act(self, obs: dict[str, Any], decision: dict[str, Any]) -> tuple[dict[str, Any], dict[str, bool]]:
        sentry = next(robot for robot in obs["robots"] if robot["slot"] == 7)
        now = float(obs["time"])
        action: dict[str, Any] = {}

        nav_action, reached, failed = self._navigation(sentry, obs, decision, now)
        action.update(nav_action)
        action.update(self._aim_and_fire(sentry, obs, decision))
        action.update(self._posture(sentry, decision, now))
        action.update(self._actions(decision))

        if "move" not in action:
            action["move"] = [0.0, 0.0]
        return action, {"reached": reached, "failed": failed}
