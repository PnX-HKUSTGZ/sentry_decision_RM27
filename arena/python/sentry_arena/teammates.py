# Run an Arena team strategy for the four non-sentry slots.
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any


class TeammatePolicy:
    def __init__(self, sdk_module: Any, strategy_path: Path) -> None:
        # Arena strategies do "from sdk import ..."; the bundled app keeps sdk
        # inside rmuc_arena, so expose the same module under both names.
        sys.modules.setdefault("sdk", sdk_module)
        spec = importlib.util.spec_from_file_location("arena_teammate_policy", strategy_path)
        if spec is None or spec.loader is None:
            raise RuntimeError(f"cannot load teammate strategy: {strategy_path}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        if not hasattr(module, "act"):
            raise RuntimeError(f"teammate strategy has no act(): {strategy_path}")
        self.module = module
        self.state: Any = None

    def act(self, observation: dict[str, Any]) -> dict[str, Any]:
        actions, self.state = self.module.act(observation, self.state)
        return {str(slot): action for slot, action in (actions or {}).items()}

    def teammates_act(self, observation: dict[str, Any]) -> dict[str, Any]:
        return {slot: action for slot, action in self.act(observation).items() if slot != "7"}
