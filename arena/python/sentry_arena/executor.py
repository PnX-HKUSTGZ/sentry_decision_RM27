# Arena action executor for the red sentry.
# Navigation uses sdk.navigate; aiming uses sdk.aim_at/aim_pitch/intercept/can_fire.
from __future__ import annotations

import math
from typing import Any


class Executor:
    def __init__(self, sdk: Any, speed: float = 1.0, arrive_radius: float = 0.15,
                 drive_fn: Any = None) -> None:
        self.sdk = sdk
        self.speed = speed
        self.arrive_radius = arrive_radius
        self.drive_fn = drive_fn
        self.stuck_memory: dict[str, Any] = {}
        self.last_goal: tuple[float, float] | None = None
        self.last_posture = "move"
        self.last_posture_time = -1e9
        self.last_local_target = 0
        self.last_remote_count = 0
        self.reached_reported = False
        self.zero_until = -1.0
        self.zero_sign = 1.0
        self.zero_escape = (0.0, 0.0)
        self.zero_heading = 0.0

    def _goal(self, decision: dict[str, Any]) -> tuple[float, float] | None:
        goal = decision.get("nav_goal")
        if not isinstance(goal, dict):
            return None
        return float(goal["x"]), float(goal["y"])

    def _weak_base_goal(self, sentry: dict[str, Any], obs: dict[str, Any],
                        goal: tuple[float, float], decision: dict[str, Any]) -> tuple[float, float] | None:
        # Arena: weak robots do not heal at the supply zone.  After a respawn,
        # first reach the own base zone to clear weak, then continue to supply.
        if decision.get("task_state") != 5 or not sentry.get("weak"):
            return None
        team = obs["team"]
        base = obs["bases"][team]
        if math.hypot(goal[0] - base["x"], goal[1] - base["y"]) > 7.0:
            return None
        zone = obs["zones"].get(f"{team}_base", {})
        if sentry["id"] in zone.get("occupants", []):
            return None
        return float(base["x"]), float(base["y"])

    def _navigation(self, sentry: dict[str, Any], obs: dict[str, Any], decision: dict[str, Any],
                    now: float) -> tuple[dict[str, Any], bool, bool]:
        goal = self._goal(decision)
        if goal is None:
            self.last_goal = None
            self.reached_reported = False
            return {}, False, False

        weak_goal = self._weak_base_goal(sentry, obs, goal, decision)
        moving_goal = weak_goal or goal
        if self.last_goal != moving_goal:
            self.last_goal = moving_goal
            self.reached_reported = False

        distance = math.hypot(moving_goal[0] - sentry["x"], moving_goal[1] - sentry["y"])
        if weak_goal is None and distance <= self.arrive_radius:
            if not self.reached_reported:
                self.reached_reported = True
                return {}, True, False
            return {}, False, False

        if self.drive_fn is not None:
            fields = self.drive_fn(sentry, moving_goal, obs, self.stuck_memory,
                                   tolerance=self.arrive_radius)
            move = fields.get("move", (0.0, 0.0))
            action: dict[str, Any] = {"move": [move[0] * self.speed, move[1] * self.speed]}
            for key in ("heading", "power"):
                if key in fields:
                    action[key] = fields[key]
            if "power" in action:
                action["power"] = min(float(action["power"]), float(sentry.get("power_limit", 45)))
            memory = self.stuck_memory.get(str(sentry["slot"]), {})
            if math.hypot(move[0], move[1]) < 0.01 and distance > self.arrive_radius:
                if now < self.zero_until:
                    return ({"move": [self.zero_escape[0] * self.speed,
                                       self.zero_escape[1] * self.speed],
                             "heading": self.zero_heading, "power": min(200.0, float(sentry.get("power_limit", 45)))}, False, True)
                # A robot pinned against a wall often gets no route at all.
                # Drive toward the field centre for a moment instead of backing
                # further into the wall.
                angle = math.atan2(7.5 - sentry["y"], 14.0 - sentry["x"]) + self.zero_sign * 0.4
                self.zero_sign *= -1.0
                self.zero_escape = (math.cos(angle), math.sin(angle))
                self.zero_heading = angle
                self.zero_until = now + 0.8
                return ({"move": [self.zero_escape[0] * self.speed,
                                   self.zero_escape[1] * self.speed],
                         "heading": self.zero_heading, "power": min(200.0, float(sentry.get("power_limit", 45)))}, False, True)
            failed = weak_goal is None and now < memory.get("until", -1)
            return action, False, failed

        # Fallback for runs without a baseline teammate module.
        direction = self.sdk.navigate(sentry, moving_goal, obs["arena"])
        vx, vy = direction
        if math.hypot(vx, vy) < 1e-6:
            return {"move": [0.0, 0.0]}, False, False
        heading = getattr(direction, "heading", None)
        return ({"move": [vx * self.speed, vy * self.speed],
                 "heading": heading if heading is not None else math.atan2(vy, vx)},
                False, False)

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
                pass
            elif kind == 3:
                merged["revive"] = True
            elif kind == 5:
                merged["remote_heal"] = True
        return merged

    def act(self, obs: dict[str, Any], decision: dict[str, Any],
            baseline_action: dict[str, Any] | None = None) -> tuple[dict[str, Any], dict[str, bool]]:
        sentry = next(robot for robot in obs["robots"] if robot["slot"] == 7)
        now = float(obs["time"])
        nav_action, reached, failed = self._navigation(sentry, obs, decision, now)

        if baseline_action is not None:
            # The baseline supplies combat aim/fire/posture; the decision layer
            # only overrides the navigation goal when it has one.
            action = dict(baseline_action)
            if "move" in nav_action:
                action["move"] = nav_action["move"]
                if "heading" in nav_action:
                    action["heading"] = nav_action["heading"]
                else:
                    action.pop("heading", None)
                if "power" in nav_action:
                    action["power"] = nav_action["power"]
            action.update(self._actions(decision))
            return action, {"reached": reached, "failed": failed}

        action: dict[str, Any] = {}
        action.update(nav_action)
        action.update(self._aim_and_fire(sentry, obs, decision))
        action.update(self._posture(sentry, decision, now))
        action.update(self._actions(decision))

        if "move" not in action:
            action["move"] = [0.0, 0.0]
        return action, {"reached": reached, "failed": failed}
