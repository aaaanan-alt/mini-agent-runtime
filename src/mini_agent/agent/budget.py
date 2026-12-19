import json
from dataclasses import dataclass


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def estimate(messages, tools):
    """按 UTF-8 字节保守估算，另留协议开销，不作为账单。"""
    return len(encode([messages, tools]).encode()) + 8 * len(messages) + 12


@dataclass(frozen=True)
class Budget:
    total: int = 16000
    output: int = 2000
    recent: int = 6
    trigger_ratio: float = 0.8
    target_ratio: float = 0.6

    @property
    def available(self):
        return self.total - self.output

    @property
    def trigger(self):
        return int(self.available * self.trigger_ratio)

    @property
    def target(self):
        return int(self.available * self.target_ratio)
