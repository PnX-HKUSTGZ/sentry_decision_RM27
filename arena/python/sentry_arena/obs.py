# Arena-1 observation -> compact decision observation (v1).
# Only fields the C++ decision bridge needs are kept.
from __future__ import annotations

from typing import Any

SCHEMA_VERSION = 1
SENTRY_SLOT = 7


class ObservationError(ValueError):
    pass


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ObservationError(message)


def _robot(obs: dict[str, Any], slot: int) -> dict[str, Any]:
    for robot in obs.get("robots", []):
        if robot.get("slot") == slot:
            return robot
    raise ObservationError(f"missing own robot slot {slot}")


def _occupies(obs: dict[str, Any], zone_id: str, robot_id: str) -> bool:
    zone = obs.get("zones", {}).get(zone_id)
    if not isinstance(zone, dict):
        return False
    return robot_id in zone.get("occupants", [])


def _control(positions: dict[str, Any], position_id: str, team: str) -> str:
    position = positions.get(position_id, {})
    if position.get("controller") != team:
        return "not_owned"
    return "own_full" if position.get("control") == "full" else "own_temporary"


def _events(obs: dict[str, Any], robot_id: str) -> list[dict[str, Any]]:
    rows = []
    for event in obs.get("referee", {}).get("events", []):
        if event.get("robot") != robot_id:
            continue
        row = {
            "id": str(event.get("id", "")),
            "type": event.get("type"),
            "amount": int(event.get("amount", 0) or 0),
            "remote": bool(event.get("remote", False)),
        }
        if event.get("reason"):
            row["reason"] = event["reason"]
        rows.append(row)
    return rows


def extract(obs: dict[str, Any], team: str = "red") -> dict[str, Any]:
    # Return the compact v1 observation for the sentry of team.
    _require(obs.get("season") == "2027", "Arena observation is not season 2027")
    _require(obs.get("team") == team, "observation team mismatch")
    _require(str(SENTRY_SLOT) in [str(x) for x in obs.get("controlled_ids", [])],
             "sentry slot 7 is not controlled")

    sentry = _robot(obs, SENTRY_SLOT)
    enemy_team = "blue" if team == "red" else "red"
    positions = obs.get("positions", {})
    own_outpost = f"{team}_outpost"
    enemy_outpost = f"{enemy_team}_outpost"
    outposts = obs.get("outposts", {})
    bases = obs.get("bases", {})
    economy = obs.get("teams", {}).get(team, {})
    robot_id = sentry.get("id", f"{team}-{SENTRY_SLOT}")

    return {
        "v": SCHEMA_VERSION,
        "time": float(obs.get("time", 0.0)),
        "remaining": float(obs.get("remaining", 0.0)),
        "status": obs.get("referee", {}).get("status", "unknown"),
        "team": team,
        "self": {
            "id": robot_id,
            "x": float(sentry.get("x", 0.0)),
            "y": float(sentry.get("y", 0.0)),
            "vx": float(sentry.get("vx", 0.0)),
            "vy": float(sentry.get("vy", 0.0)),
            "hp": int(round(float(sentry.get("hp", 0.0)))),
            "ammo": int(sentry.get("ammo", 0) or 0),
            "alive": bool(sentry.get("alive", False)),
            "invulnerable": bool(sentry.get("invulnerable", False)),
            "heat": float(sentry.get("heat", 0.0)),
            "max_heat": float(sentry.get("max_heat", 0.0)),
            "respawn_required": float(sentry.get("respawn_required", 0.0) or 0.0),
            "respawn_progress": float(sentry.get("respawn_progress", 0.0) or 0.0),
        },
        "economy": {
            "coins": int(round(float(economy.get("resources", 0.0)))),
            "purchased_17": int(economy.get("purchased_17", 0) or 0),
            "purchased_42": int(economy.get("purchased_42", 0) or 0),
        },
        "structures": {
            "own_base_hp": int(round(float(bases.get(team, {}).get("hp", 0.0)))),
            "enemy_base_hp": int(round(float(bases.get(enemy_team, {}).get("hp", 0.0)))),
            "own_outpost_hp": int(round(float(outposts.get(team, {}).get("hp", 0.0)))),
            "enemy_outpost_hp": int(round(float(outposts.get(enemy_team, {}).get("hp", 0.0)))),
        },
        "our_outpost_control": _control(positions, own_outpost, team),
        "enemy_outpost_control": _control(positions, enemy_outpost, team),
        "zones": {
            "own_supply": _occupies(obs, f"{team}_supply", robot_id),
            "own_base": _occupies(obs, f"{team}_base", robot_id),
            "own_outpost": _occupies(obs, own_outpost, robot_id),
            "enemy_outpost": _occupies(obs, enemy_outpost, robot_id),
        },
        "events": _events(obs, robot_id),
    }
