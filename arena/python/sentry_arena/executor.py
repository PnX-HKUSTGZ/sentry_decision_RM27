# Arena action executor for the red sentry.
# Navigation uses sdk.navigate; aiming uses sdk.aim_at/aim_pitch/intercept/can_fire.
from __future__ import annotations

import copy
import math
from typing import Any

from .tunnel import TunnelPrelude


class Executor:
    def __init__(self, sdk: Any, speed: float = 1.0, arrive_radius: float = 0.15,
                 drive_fn: Any = None, start_delay: float = 0.0) -> None:
        self.sdk = sdk
        self.speed = speed
        self.start_delay = max(0.0, float(start_delay))
        self.arrive_radius = arrive_radius
        self.drive_fn = drive_fn
        self.stuck_memory: dict[str, Any] = {}
        self.last_goal: tuple[float, float] | None = None
        self.last_posture = "move"
        self.last_posture_enhanced = False
        self.last_posture_time = -1e9
        self.aim_aligned = False
        self.aim_aligned_at = -1e9
        self.last_local_target = 0
        self.reached_reported = False
        self.zero_until = -1.0
        self.zero_sign = 1.0
        self.zero_escape = (0.0, 0.0)
        self.zero_heading = 0.0
        self.tunnel = TunnelPrelude()
        self.outpost_rotation: dict[str, tuple[float, float]] = {}
        # The engine's 17 mm projectile and the gimbal slew both add latency
        # beyond the raw centre-to-centre flight time.  A small over-lead is
        # intentional: the previous 1.0x lead still landed behind the plate
        # at the opposite standing point.
        self.outpost_lead_scale = 1.35
        self.outpost_lead_latency_s = 0.06
        # 小陀螺: the chassis can hold its ground and spin the armour while
        # the gimbal keeps the world-space aim.  The physics settles near
        # 6.5 rad/s at this request (yaw torque/inertia limited), versus
        # ~5.45 rad/s when asking for 6.0.
        self.spin_yaw_rate = 10.0
        self.highland_exit_stage: tuple[float, float] | None = None
        self.highland_exit_ready = False
        self.supply_exit_pending = False
        self.supply_exit_stage: tuple[float, float] | None = None
        self.progress_anchor: tuple[float, float, float] | None = None
        self.drive_escape_until = -1.0
        self.drive_escape_sign = 1.0
        self.drive_escape_move = (0.0, 0.0)
        # 公路减速带（起伏路段）自复位：卡在凹槽里时先向路沿侧推一下，
        # 再沿槽轴全功率爬坡。见 _bump_recovery。
        self.bump_anchor: tuple[float, float, float] | None = None
        self.bump_until = -1.0
        self.bump_mode: str | None = None

    def _goal(self, decision: dict[str, Any]) -> tuple[float, float] | None:
        goal = decision.get("nav_goal")
        if not isinstance(goal, dict):
            return None
        return float(goal["x"]), float(goal["y"])

    def _highland_exit_goal(self, sentry: dict[str, Any], obs: dict[str, Any],
                           goal: tuple[float, float] | None) -> tuple[float, float] | None:
        """On the central deck, stage at the own outpost buff before returning.

        A revived sentry can land south of the central rune with a home-base
        Heal goal.  The generic baseline router then oscillates against the
        rune instead of reaching the left highland mouth.  Move to the own
        outpost buff first; once there the tunnel adapter takes over.
        """
        if goal is None or not sentry.get("alive"):
            self.highland_exit_stage = None
            self.highland_exit_ready = False
            return goal
        team = obs["team"]
        base = obs["bases"][team]
        outpost = obs.get("outposts", {}).get(team, {})
        home_target = (math.hypot(goal[0] - base["x"], goal[1] - base["y"]) <= 7.5
                       or (outpost and math.hypot(goal[0] - float(outpost.get("x", 0.0)),
                                                 goal[1] - float(outpost.get("y", 0.0))) <= 3.0))
        if not home_target:
            self.highland_exit_stage = None
            self.highland_exit_ready = False
            return goal
        x, y = float(sentry["x"]), float(sentry["y"])
        local_x = x if team == "red" else 28.0 - x
        local_y = y if team == "red" else 15.0 - y
        stage = (11.461, 11.334) if team == "red" else (28.0 - 11.461, 15.0 - 11.334)
        # Once the staging point is reached, keep returning the real goal so
        # the tunnel adapter can take over without re-triggering this detour
        # while it drives north through y=9.7..11.
        if self.highland_exit_ready:
            if local_x < 10.8 and local_y > 10.8:
                self.highland_exit_ready = False
            elif local_y < 9.5 and math.hypot(stage[0] - x, stage[1] - y) > 1.0:
                # Knocked back south after clearing the buff: stage again
                # instead of driving straight into the central rune.
                self.highland_exit_ready = False
            else:
                return goal
        if self.highland_exit_stage is not None:
            if math.hypot(stage[0] - x, stage[1] - y) <= 0.45:
                self.highland_exit_stage = None
                self.highland_exit_ready = True
                return goal
            return self.highland_exit_stage
        # The central highland south of the rune is the failed-return region.
        if not (10.8 < local_x < 18.0 and 4.0 < local_y < 10.8):
            return goal
        if math.hypot(stage[0] - x, stage[1] - y) <= 0.45:
            self.highland_exit_ready = True
            return goal
        self.highland_exit_stage = stage
        return stage

    def _supply_exit_goal(self, sentry: dict[str, Any], obs: dict[str, Any],
                          goal: tuple[float, float] | None) -> tuple[float, float] | None:
        """Leave the base supply through the southern gap.

        The direct line from the supply to the field clips the red kerb at
        (3.5, 11.1); the baseline drive then alternates against the kerb
        corner with no net displacement.  Stage just south of the supply,
        which clears the kerb, before releasing the real goal.
        """
        if goal is None or not sentry.get("alive"):
            self.supply_exit_pending = False
            self.supply_exit_stage = None
            return goal
        team = obs["team"]
        # 原始 Arena 观测的 zones 是 {red_supply: {occupants: [...]}}；
        # 只有交给桥的 compact 观测才是 {own_supply: bool}。
        supply_zone = (obs.get("zones") or {}).get(f"{team}_supply") or {}
        robot_id = sentry.get("id", f"{team}-7")
        if robot_id in (supply_zone.get("occupants") or []):
            self.supply_exit_pending = True
        if not self.supply_exit_pending:
            return goal
        base = obs["bases"][team]
        x, y = float(sentry["x"]), float(sentry["y"])
        stage = (2.55, 10.15) if team == "red" else (28.0 - 2.55, 15.0 - 10.15)
        cleared = (y < 10.35) if team == "red" else (y > 15.0 - 10.35)
        if cleared:
            self.supply_exit_pending = False
            self.supply_exit_stage = None
            return goal
        # 还在往补给区走（目标是补给点）时不要绕行；但保留 pending，
        # 等目标切到场地后在出库那一拍就开始 staging。
        if math.hypot(goal[0] - base["x"], goal[1] - base["y"]) <= 8.0:
            return goal
        self.supply_exit_stage = stage
        return stage

    def _bump_recovery(self, sentry: dict[str, Any], obs: dict[str, Any],
                       goal: tuple[float, float] | None, now: float) -> dict[str, Any] | None:
        """Last-resort net for a chassis wedged on the road bumps (起伏路段).

        Measured on deterministic replays: in a hump trough at an angle a
        full-speed drive at the goal moves the chassis 4 mm in 3 s (one
        wheel carries no load), and the generic perpendicular escape only
        shuttles it along the trough -- in ``control-s3`` for 170 s until
        it died there.  A short shove toward the kerb re-seats the wheels;
        some wedged states then climb out under a full-power push toward
        home, but not all of them do, so the real fix is that the router
        below never enters the pocket.  The humps are ridges along y, so
        the climb always happens along x and the shove along y.
        """
        if goal is None or not sentry.get("alive"):
            self.bump_anchor = None
            self.bump_until = -1.0
            self.bump_mode = None
            return None
        arena = obs.get("arena") or {}
        team = obs.get("team", "red")
        rect = None
        for terrain in arena.get("terrain") or []:
            if terrain.get("kind") != "bumps":
                continue
            if terrain.get("id") != f"{team}_road_bumps":
                continue
            rect = (float(terrain["x"]), float(terrain["y"]),
                    float(terrain["x"]) + float(terrain["w"]),
                    float(terrain["y"]) + float(terrain["h"]))
        if rect is None:
            return None
        x0, y0, x1, y1 = rect
        x, y = float(sentry["x"]), float(sentry["y"])
        if not (x0 - 0.1 <= x <= x1 + 0.1 and y0 - 0.1 <= y <= y1 + 0.1):
            self.bump_anchor = None
            self.bump_until = -1.0
            self.bump_mode = None
            return None
        # A goal that itself stands on the humps is a legitimate crossing.
        if x0 <= goal[0] <= x1 and y0 <= goal[1] <= y1:
            return None
        # Progress is measured toward the goal, not as displacement: the
        # perpendicular escape shuttles the chassis 1.3 m along the trough
        # and would otherwise look like progress forever.
        gap = math.hypot(goal[0] - x, goal[1] - y)
        if self.bump_anchor is None:
            self.bump_anchor = (gap, now)
            return None
        best, at = self.bump_anchor
        if gap < best - 0.25:
            # Closing in: the router is coping, so stay out of its way.
            self.bump_anchor = (gap, now)
            self.bump_until = -1.0
            self.bump_mode = None
            return None
        if now - at < 2.5:
            return None
        # The wedge only opens toward the own base: that is the way the
        # chassis slid onto the hump, and the measured escape climbs out
        # there.  Pushing back out the other way stalls (4 mm in 3 s).
        base = (obs.get("bases") or {}).get(team) or {}
        push_dir = -1.0 if float(base.get("x", 0.0)) < x else 1.0
        # The kerb side, not the nearer rect edge: near the field wall the
        # nearer edge is the wall itself, and shoving into it does nothing.
        shove_dir = 1.0 if y < 7.5 else -1.0
        if self.bump_mode is None or now >= self.bump_until:
            self.bump_mode = "push" if self.bump_mode == "shove" else "shove"
            self.bump_until = now + (0.6 if self.bump_mode == "shove" else 2.4)
        power = min(200.0, float(sentry.get("power_limit", 45) or 45))
        if self.bump_mode == "shove":
            return {"move": [0.0, 0.9 * shove_dir], "power": power}
        return {"move": [0.9 * push_dir, 0.0], "power": power}

    def _escape_clear(self, obs: dict[str, Any], x: float, y: float, dx: float, dy: float,
                      distance: float = 1.1) -> bool:
        """Return whether a short escape leg stays clear of arena obstacles."""
        arena = obs.get("arena") or {}
        obstacles = arena.get("obstacles") or []
        width = float(arena.get("width", 28.0))
        height = float(arena.get("height", 15.0))
        radius = 0.36
        overlapping = set()
        for index, obstacle in enumerate(obstacles):
            ox, oy = float(obstacle.get("x", 0.0)), float(obstacle.get("y", 0.0))
            ow, oh = float(obstacle.get("w", 0.0)), float(obstacle.get("h", 0.0))
            if (ox - radius <= x <= ox + ow + radius
                    and oy - radius <= y <= oy + oh + radius):
                overlapping.add(index)
        for step in range(1, 9):
            t = distance * step / 8.0
            px, py = x + dx * t, y + dy * t
            if not (radius <= px <= width - radius and radius <= py <= height - radius):
                return False
            for index, obstacle in enumerate(obstacles):
                if index in overlapping:
                    continue
                ox, oy = float(obstacle.get("x", 0.0)), float(obstacle.get("y", 0.0))
                ow, oh = float(obstacle.get("w", 0.0)), float(obstacle.get("h", 0.0))
                if (ox - radius <= px <= ox + ow + radius
                        and oy - radius <= py <= oy + oh + radius):
                    return False
        return True

    def _pinned_escape(self, sentry: dict[str, Any], obs: dict[str, Any], now: float,
                       goal: tuple[float, float]) -> dict[str, Any] | None:
        """Drive a perpendicular escape when the router makes no progress."""
        if self.progress_anchor is None:
            self.progress_anchor = (sentry["x"], sentry["y"], now)
            return None
        ax, ay, at = self.progress_anchor
        if math.hypot(sentry["x"] - ax, sentry["y"] - ay) > 0.35:
            self.progress_anchor = (sentry["x"], sentry["y"], now)
            self.drive_escape_until = -1.0
            return None
        if now - at <= 3.0:
            return None
        if now >= self.drive_escape_until:
            base = math.atan2(goal[1] - sentry["y"], goal[0] - sentry["x"])
            choices = [base + self.drive_escape_sign * math.pi / 2,
                       base - self.drive_escape_sign * math.pi / 2]
            chosen = choices[0]
            if obs.get("arena"):
                clear = [angle for angle in choices
                         if self._escape_clear(obs, sentry["x"], sentry["y"],
                                               math.cos(angle), math.sin(angle))]
                if len(clear) == 1:
                    chosen = clear[0]
                elif clear:
                    self.drive_escape_sign *= -1.0
                else:
                    self.drive_escape_sign *= -1.0
            else:
                self.drive_escape_sign *= -1.0
            self.drive_escape_move = (math.cos(chosen), math.sin(chosen))
            self.drive_escape_until = now + 1.2
        return {"move": [self.drive_escape_move[0] * self.speed,
                         self.drive_escape_move[1] * self.speed],
                "heading": math.atan2(self.drive_escape_move[1], self.drive_escape_move[0]),
                "power": min(200.0, float(sentry.get("power_limit", 45)))}

    def _navigation(self, sentry: dict[str, Any], obs: dict[str, Any], decision: dict[str, Any],
                    now: float) -> tuple[dict[str, Any], bool, bool]:
        # Dead ticks usually have no nav_goal, so TunnelPrelude.step() never
        # sees was_alive=False.  Reset it here explicitly; otherwise a stale
        # completed outbound crossing can leave the revived sentry on the
        # normal drive path and it oscillates around the central deck.
        if not sentry.get("alive"):
            self.tunnel.reset()
            self.highland_exit_stage = None
            self.highland_exit_ready = False
            self.supply_exit_pending = False
            self.supply_exit_stage = None
            self.progress_anchor = None
            self.drive_escape_until = -1.0
            self.bump_anchor = None
            self.bump_until = -1.0
            self.bump_mode = None
        # The real ROS layer cancels Nav2 on nav_action=cancel.  The Arena
        # adapter must mirror that even if a stale nav_goal is still present
        # in the decision payload; otherwise baseline movement or an old goal
        # would keep driving after the strategy has cancelled it.
        if decision.get("nav_action") == "cancel":
            self.last_goal = None
            self.reached_reported = False
            return {"move": [0.0, 0.0], "brake": True}, False, False

        goal = self._goal(decision)
        if goal is None:
            self.last_goal = None
            self.reached_reported = False
            return {}, False, False

        # 公路减速带会把车体卡在凹槽里：先自复位，再交给路由。
        bump = self._bump_recovery(sentry, obs, goal, now)
        if bump is not None:
            return bump, False, False

        moving_goal = self._highland_exit_goal(sentry, obs, goal)
        if self.highland_exit_stage is None:
            moving_goal = self._supply_exit_goal(sentry, obs, moving_goal)
        if self.last_goal != moving_goal:
            self.last_goal = moving_goal
            self.reached_reported = False

        # The baseline router tends to arc around the central rune and can
        # drive away from the western staging point.  This short leg is clear
        # ground, so drive it directly; the tunnel adapter handles the rest.
        if self.highland_exit_stage is not None and moving_goal == self.highland_exit_stage:
            dx = moving_goal[0] - sentry["x"]
            dy = moving_goal[1] - sentry["y"]
            gap = math.hypot(dx, dy)
            if gap <= max(0.20, self.arrive_radius):
                return {"move": [0.0, 0.0], "brake": True}, False, False
            # The direct line from the central deck to the staging point can
            # cross the rune/wall.  Use the arena waypoint graph when it is
            # available instead of pressing straight into the obstacle.
            arena = obs.get("arena")
            # 已经在 rune 北侧时，到 staging 的直线是空的；再走 arena 路径图
            # 会先绕到 (10.1, 13.5) 再折回来，形成一次明显回摆。
            if arena and float(sentry["y"]) <= 10.5:
                move = self.sdk.navigate(sentry, moving_goal, arena)
                action: dict[str, Any] = {"move": [move[0] * self.speed,
                                                   move[1] * self.speed]}
                heading = getattr(move, "heading", None)
                if heading is not None:
                    action["heading"] = heading
                return action, False, False
            return ({"move": [dx / gap, dy / gap], "brake": True}, False, False)

        # 从补给区南侧缺口绕出：直线出库会蹭到 red_kerb_2 的拐角。
        if self.supply_exit_stage is not None and moving_goal == self.supply_exit_stage:
            dx = moving_goal[0] - sentry["x"]
            dy = moving_goal[1] - sentry["y"]
            gap = math.hypot(dx, dy)
            if gap <= max(0.25, self.arrive_radius):
                return {"move": [0.0, 0.0], "brake": True}, False, False
            return ({"move": [dx / gap, dy / gap], "brake": True}, False, False)

        # 驱动器在路沿/墙角上可能“速度非零、位移为零”，自身不会脱离：
        # 3 s 内位移不足 0.35 m 且离目标还远时，向目标两侧交替偏转，
        # 直到真正走开。否则哨兵会在补给区边沿卡住数百秒。
        if self.drive_fn is not None and math.hypot(
                moving_goal[0] - sentry["x"], moving_goal[1] - sentry["y"]) > 1.0:
            escape = self._pinned_escape(sentry, obs, now, moving_goal)
            if escape is not None:
                return escape, False, False

        tunnel_action = self.tunnel.step(
            sentry, moving_goal, int(decision.get("task_state", 0))
        )
        if tunnel_action is not None:
            # The tunnel prelude normally emits a direct vector.  From the
            # base/supply area that vector points through the supply boundary
            # and the sentry pins there after buying ammo.  Use the teammate
            # router for the first approach leg, then let the tunnel take over
            # near the mouth.
            route = self.tunnel._route()
            if self.tunnel.active and self.tunnel.index == 0 and route:
                wx, wy, _ = route[0]
                if math.hypot(wx - sentry["x"], wy - sentry["y"]) > 0.9:
                    arena = obs.get("arena")
                    if arena:
                        move = self.sdk.navigate(sentry, (wx, wy), arena)
                        action: dict[str, Any] = {"move": [move[0] * self.speed,
                                                           move[1] * self.speed]}
                        heading = getattr(move, "heading", None)
                        if heading is not None:
                            action["heading"] = heading
                        return action, False, False
                    if self.drive_fn is not None:
                        fields = self.drive_fn(sentry, (wx, wy), obs, self.stuck_memory,
                                               tolerance=0.20)
                        move = fields.get("move", (0.0, 0.0))
                        action = {"move": [move[0] * self.speed, move[1] * self.speed]}
                        for key in ("heading", "power"):
                            if key in fields:
                                action[key] = fields[key]
                        return action, False, False
            return tunnel_action, False, False

        distance = math.hypot(moving_goal[0] - sentry["x"], moving_goal[1] - sentry["y"])
        if distance <= self.arrive_radius:
            if not self.reached_reported:
                self.reached_reported = True
                return {}, True, False
            return {}, False, False

        # 2027 场地里，基线 drive 会把哨兵带进公路起伏带的死胡同并从上面卡住；
        # 直接用场地自带的 waypoint 图 + _square_to_bumps（会先转正车头再爬）。
        use_arena_router = bool(obs.get("arena"))
        if self.drive_fn is not None and not use_arena_router:
            fields = self.drive_fn(sentry, moving_goal, obs, self.stuck_memory,
                                   tolerance=self.arrive_radius)
            move = fields.get("move", (0.0, 0.0))
            action: dict[str, Any] = {"move": [move[0] * self.speed, move[1] * self.speed]}
            for key in ("heading", "power"):
                if key in fields:
                    action[key] = fields[key]
            if "power" in action:
                action["power"] = min(float(action["power"]), float(sentry.get("power_limit", 45)))
        elif use_arena_router:
            move = self.sdk.navigate(sentry, moving_goal, obs["arena"])
            action = {"move": [move[0] * self.speed, move[1] * self.speed]}
            heading = getattr(move, "heading", None)
            if heading is not None:
                action["heading"] = heading
            memory = self.stuck_memory.get(str(sentry["slot"]), {})
            if math.hypot(move[0], move[1]) < 0.01 and distance > self.arrive_radius:
                if now < self.zero_until:
                    return ({"move": [self.zero_escape[0] * self.speed,
                                       self.zero_escape[1] * self.speed],
                             "heading": self.zero_heading, "power": min(200.0, float(sentry.get("power_limit", 45)))}, False, True)
                # A robot pinned against a wall often gets no route at all.
                # Escape toward the current goal, with a small alternating
                # offset to slide along the obstacle.  The old field-centre
                # target drove a resurrected sentry east, away from the red
                # base, and it never reached the heal zone.
                angle = math.atan2(moving_goal[1] - sentry["y"],
                                   moving_goal[0] - sentry["x"]) + self.zero_sign * 0.5
                self.zero_sign *= -1.0
                self.zero_escape = (math.cos(angle), math.sin(angle))
                self.zero_heading = angle
                self.zero_until = now + 0.8
                return ({"move": [self.zero_escape[0] * self.speed,
                                   self.zero_escape[1] * self.speed],
                         "heading": self.zero_heading, "power": min(200.0, float(sentry.get("power_limit", 45)))}, False, True)
            # The baseline's stuck memory can fire while the sentry is still
            # moving the last metre into the supply zone.  Do not abort a
            # recovery task that close to its goal; the unstick branch above
            # still gets a chance to drive it in.  A Heal task is never
            # aborted by this transient flag, otherwise it can oscillate
            # Heal/None at low HP instead of driving home.
            recovery = int(decision.get("task_state", 0)) == 5
            failed = (not recovery and now < memory.get("until", -1)
                      and distance > 1.5)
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
            # Outpost 的 own/enemy 目标由核心 metrics 透传；旧协议没有该字段时
            # 仍按「进攻敌方前哨」处理。
            metrics = ((decision.get("task") or {}).get("metrics") or {})
            own_side = metrics.get("outpost_side") == 0.0
            if own_side:
                target_team = obs["team"]
            else:
                target_team = "blue" if obs["team"] == "red" else "red"
            outpost = obs["outposts"][target_team]
            if outpost["hp"] > 0 and outpost.get("armor_open"):
                return dict(outpost, kind="outpost")
        nearest = self.sdk.nearest_enemy(sentry, obs)
        if nearest is not None and self.sdk.distance(sentry, nearest) <= 15.0:
            return dict(nearest)
        return None

    def _lead_outpost(self, sentry: dict[str, Any], obs: dict[str, Any],
                      target: dict[str, Any]) -> dict[str, Any]:
        """Lead the rotating outpost plates by their angular velocity.

        A 17 mm round takes ~0.2 s to cover 5 m; the outpost turns at up to
        ~2.5 rad/s, so the plate moves about one plate-width during flight.
        Aiming at the current plate is therefore a near-guaranteed miss at
        the opposite standing point.
        """
        if target.get("kind") != "outpost" or target.get("rotation_stopped"):
            return target
        try:
            now = float(obs.get("time", 0.0))
            rotation = float(target.get("rotation", 0.0))
            key = str(target.get("owner") or target.get("id") or "outpost")
            previous = self.outpost_rotation.get(key)
            self.outpost_rotation[key] = (now, rotation)
            if previous is None or now <= previous[0]:
                return target
            omega = ((rotation - previous[1] + math.pi) % (2.0 * math.pi) - math.pi) / (now - previous[0])
            if abs(omega) < 0.05:
                return target
            distance = math.hypot(float(target["x"]) - sentry["x"], float(target["y"]) - sentry["y"])
            speed = float(self.sdk.muzzle_speed(sentry) or 24.6)
            flight_time = distance / speed * self.outpost_lead_scale + self.outpost_lead_latency_s
            angle = omega * flight_time
            lead = copy.deepcopy(target)
            cx, cy = float(lead["x"]), float(lead["y"])
            ca, sa = math.cos(angle), math.sin(angle)
            for plate in lead.get("armor_plates") or []:
                px, py, pz = plate["center"]
                dx, dy = px - cx, py - cy
                plate["center"] = [cx + dx * ca - dy * sa, cy + dx * sa + dy * ca, pz]
            return lead
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            return target

    def _aim_and_fire(self, sentry: dict[str, Any], obs: dict[str, Any],
                      decision: dict[str, Any]) -> dict[str, Any]:
        self.aim_aligned = False
        if not sentry.get("alive"):
            return {}
        target = self._target(sentry, obs, decision)
        if target is None:
            return {}
        target = self._lead_outpost(sentry, obs, target)
        try:
            lead = self.sdk.intercept(sentry, target) if target.get("vx") is not None or target.get("vy") is not None else target
            aim = self.sdk.aim_at(sentry, lead)
            pitch = self.sdk.aim_pitch(sentry, lead)
            reachable = self.sdk.ballistic_reachable(sentry, lead)
        except Exception:
            return {}
        # Mirror the baseline sentry's heat reserve: do not spend the last
        # two 17 mm rounds, otherwise the barrel overheats and the sentry
        # stops firing just as it reaches the structure.
        heat = float(sentry.get("heat", 0.0) or 0.0)
        max_heat = float(sentry.get("max_heat", 0.0) or 0.0)
        # Do not fire while the gimbal is still slewing.  At 4-5 m the
        # angular error translates into a miss, while at 2 m it still hits;
        # this is the same alignment gate the baseline sentry uses.
        gap = self.sdk.distance(sentry, target)
        cone = max(0.004, min(0.05, 0.055 / max(0.5, gap)))
        actual_aim = float(sentry.get("aim", 0.0) or 0.0)
        actual_pitch = float(sentry.get("pitch", 0.0) or 0.0)
        aim_error = abs((aim - actual_aim + math.pi) % (2.0 * math.pi) - math.pi)
        aligned = aim_error < cone and abs(pitch - actual_pitch) < cone
        self.aim_aligned = aligned
        if aligned:
            self.aim_aligned_at = float(obs.get("time", 0.0))
        action: dict[str, Any] = {"aim": aim, "pitch": pitch, "fire": False}
        if reachable and aligned and self.sdk.can_fire(sentry) and heat + 20.0 <= max_heat:
            action["fire"] = True
        return action

    def _posture(self, sentry: dict[str, Any], decision: dict[str, Any], now: float) -> dict[str, Any]:
        if not sentry.get("alive"):
            return {}
        wanted = decision.get("posture")
        if wanted not in ("attack", "defense", "move"):
            return {}
        enhanced = bool(decision.get("posture_enhanced"))
        task = (decision.get("task") or {}).get("id")
        # 复活保护期受伤为 0：防御只会白扣功率与冷却，直接按进攻/移动处理。
        invulnerable = bool(sentry.get("invulnerable"))
        if invulnerable:
            wanted = "attack" if task in ("Outpost", "Scan") else "move"
            enhanced = False
        # 强化进攻只在枪口已经对准时开；Scan 未瞄准时回退默认防御。
        # 最近 3 s 内对准过就保持进攻，避免换目标时 5 s 方波。
        aligned_recent = self.aim_aligned or (now - self.aim_aligned_at < 3.0)
        if not invulnerable and wanted == "attack" and not aligned_recent:
            enhanced = False
            if task == "Scan":
                wanted = "defense"
        actual = sentry.get("posture")
        actual_enhanced = bool(sentry.get("posture_enhanced"))
        if wanted == actual and enhanced == actual_enhanced:
            return {}
        if now - self.last_posture_time < 5.0:
            return {}
        self.last_posture = wanted
        self.last_posture_enhanced = enhanced
        self.last_posture_time = now
        return {"posture": wanted, "posture_enhanced": enhanced}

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
                # The current strategy has no remote ammunition exchange.
                # Do not synthesize one here: a remote buy costs 150 team
                # coins and arrives 6 s later, which is a strategic decision.
                continue
            elif kind == 2:
                pass
            elif kind == 3:
                merged["revive"] = True
            elif kind == 5:
                # Remote heal is likewise a strategic economy decision and is
                # not part of the current strategy layer.
                continue
        return merged

    def _fire_allowed(self, decision: dict[str, Any]) -> bool:
        """Only Outpost and Scan may spend ammunition.

        Navigation/Heal tasks still need the gimbal for vision and defence,
        but the baseline fire flag must not empty the magazine while the
        sentry is moving or recovering.
        """
        task = (decision.get("task") or {}).get("id")
        if task:
            return str(task) in ("Outpost", "Scan")
        return int(decision.get("task_state", -1)) in (2, 3)

    def _spin(self, sentry: dict[str, Any], action: dict[str, Any]) -> None:
        """Spin the hull while moving or holding, except on tunnel legs.

        The engine drives a mecanum chassis from the world-space ``move``
        vector, so a hull yaw does not change the travel direction.  Tunnel
        legs keep their normal heading because the folded chassis must stay
        aligned with the passage.  ``yaw_rate`` takes priority over ``heading``
        in the engine, and the world-space gimbal aim is preserved.
        """
        if not sentry.get("alive") or action.get("transform") is True:
            return
        action.pop("heading", None)
        action["yaw_rate"] = self.spin_yaw_rate

    def act(self, obs: dict[str, Any], decision: dict[str, Any],
            baseline_action: dict[str, Any] | None = None) -> tuple[dict[str, Any], dict[str, bool]]:
        sentry = next(robot for robot in obs["robots"] if robot["slot"] == 7)
        now = float(obs["time"])
        if sentry.get("alive") and now < self.start_delay:
            # The 2027 red spawn packs slots 3/4/7 together.  Hold the sentry
            # briefly so the baseline infantry clears the lane first.
            nav_action, reached, failed = {"move": [0.0, 0.0], "brake": True}, False, False
        else:
            nav_action, reached, failed = self._navigation(sentry, obs, decision, now)

        if baseline_action is not None:
            # The baseline is only a combat provider for the Arena sentry.
            # Never allow its own buy_ammo / revive / remote_heal or movement
            # to leak into our strategy: those decisions belong to the C++
            # strategy layer.  In particular baseline's remote ammo purchase
            # was showing up as an unexplained +100 rounds on the highland.
            action = {
                key: baseline_action[key]
                for key in ("aim", "pitch", "fire")
                if key in baseline_action
            }
            if "move" in nav_action:
                action["move"] = nav_action["move"]
                if "heading" in nav_action:
                    action["heading"] = nav_action["heading"]
                else:
                    action.pop("heading", None)
                if "power" in nav_action:
                    action["power"] = nav_action["power"]
                if "transform" in nav_action:
                    action["transform"] = nav_action["transform"]
                if "brake" in nav_action:
                    action["brake"] = nav_action["brake"]
            else:
                # No nav_goal means the core's NavGoalTracker cancels the
                # goal.  The real ROS action layer therefore stops Nav2;
                # baseline movement must not leak into an Arena action.
                action["move"] = [0.0, 0.0]
                action["brake"] = True
                action.pop("heading", None)
            # The baseline sentry weapon only targets enemies.  For an
            # Outpost task the decision layer must aim/fire at the structure
            # explicitly; otherwise the sentry drives to the outpost and
            # never shoots it.
            if decision.get("task_state") == 3:
                action.update(self._aim_and_fire(sentry, obs, decision))
            else:
                # Scan/Navigate 的瞄准由 baseline 提供；用它给出的 aim/pitch 判断
                # 枪口是否已经跟上，供 Scan -> attack 的姿态门控使用。
                aim = action.get("aim")
                pitch = action.get("pitch")
                if aim is not None and pitch is not None:
                    aim_error = abs((float(aim) - float(sentry.get("aim", 0.0)) + math.pi)
                                    % (2.0 * math.pi) - math.pi)
                    pitch_error = abs(float(pitch) - float(sentry.get("pitch", 0.0)))
                    self.aim_aligned = aim_error < 0.02 and pitch_error < 0.02
                    if self.aim_aligned:
                        self.aim_aligned_at = now
                else:
                    self.aim_aligned = False
            # Posture is a strategy decision too.  Do not let the baseline's
            # own stance override decision.posture.
            action.update(self._posture(sentry, decision, now))
            action.update(self._actions(decision))
            if not self._fire_allowed(decision):
                action["fire"] = False
            self._spin(sentry, action)
            return action, {"reached": reached, "failed": failed}

        action: dict[str, Any] = {}
        action.update(nav_action)
        action.update(self._aim_and_fire(sentry, obs, decision))
        action.update(self._posture(sentry, decision, now))
        action.update(self._actions(decision))
        if not self._fire_allowed(decision):
            action["fire"] = False

        if "move" not in action:
            action["move"] = [0.0, 0.0]
        self._spin(sentry, action)
        return action, {"reached": reached, "failed": failed}
