# JSONL client for the C++ Arena decision bridge.
from __future__ import annotations

import json
import subprocess
import threading
from collections import deque
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[3]


class BridgeError(RuntimeError):
    pass


class BridgeClient:
    def __init__(
        self,
        binary: Path | None = None,
        config: Path | None = None,
        cwd: Path | None = None,
        stderr_log: Path | None = None,
        match_duration: float | None = None,
    ) -> None:
        self.binary = Path(binary) if binary else REPO / "arena/build/sentry_arena_bridge"
        self.config = Path(config) if config else REPO / "config/profiles_arena_utility.yaml"
        self.cwd = Path(cwd) if cwd else REPO
        self.stderr = deque(maxlen=200)
        self.stderr_log = Path(stderr_log) if stderr_log else None
        self._stderr_file = None
        if self.stderr_log is not None:
            self.stderr_log.parent.mkdir(parents=True, exist_ok=True)
            self._stderr_file = self.stderr_log.open("w", encoding="utf-8")
        command = [str(self.binary), "--config", str(self.config)]
        if match_duration is not None:
            command += ["--match-duration", str(match_duration)]
        self.process = subprocess.Popen(
            command,
            cwd=str(self.cwd),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        assert self.process.stdin and self.process.stdout and self.process.stderr
        self._reader = threading.Thread(target=self._drain_stderr, daemon=True)
        self._reader.start()
        ready = self.process.stdout.readline()
        if not ready:
            raise BridgeError("bridge exited before ready: " + self.tail_stderr())
        message = json.loads(ready)
        if not message.get("ready"):
            raise BridgeError(f"bridge did not become ready: {message}")

    def _drain_stderr(self) -> None:
        assert self.process.stderr
        for line in self.process.stderr:
            text = line.rstrip()
            self.stderr.append(text)
            if self._stderr_file is not None:
                self._stderr_file.write(text + "\n")
                self._stderr_file.flush()

    def tail_stderr(self, lines: int = 10) -> str:
        return " | ".join(list(self.stderr)[-lines:])

    def step(self, observation: dict[str, Any], nav: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = {
            "op": "step",
            "obs": observation,
            "nav": nav or {"reached": False, "failed": False},
        }
        assert self.process.stdin and self.process.stdout
        try:
            self.process.stdin.write(json.dumps(payload, separators=(",", ":")) + "\n")
            self.process.stdin.flush()
        except BrokenPipeError as exc:
            raise BridgeError("bridge stdin closed: " + self.tail_stderr()) from exc
        line = self.process.stdout.readline()
        if not line:
            raise BridgeError("bridge exited: " + self.tail_stderr())
        response = json.loads(line)
        if "error" in response:
            raise BridgeError(response["error"])
        return response

    def reset(self) -> None:
        assert self.process.stdin and self.process.stdout
        self.process.stdin.write(json.dumps({"op": "reset"}) + "\n")
        self.process.stdin.flush()
        self.process.stdout.readline()

    def close(self) -> None:
        if self.process.poll() is None:
            try:
                assert self.process.stdin and self.process.stdout
                self.process.stdin.write(json.dumps({"op": "close"}) + "\n")
                self.process.stdin.flush()
                self.process.stdout.readline()
            except (BrokenPipeError, OSError):
                pass
        try:
            self.process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=3)
        if self._stderr_file is not None:
            self._stderr_file.close()
            self._stderr_file = None

    def __enter__(self) -> "BridgeClient":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
