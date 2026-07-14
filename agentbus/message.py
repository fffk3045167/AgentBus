"""消息帧格式定义 —— 对应设计文档第5节。"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from dataclasses import dataclass, field
from typing import Any


@dataclass
class TraceContext:
    causation_id: str | None = None
    correlation_id: str | None = None


@dataclass
class Message:
    topic: str
    payload: dict[str, Any]
    sender: str
    priority: float = 5.0          # 数值越小优先级越高,类比CAN报文ID
    schema_ref: str | None = None
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    timestamp: float = field(default_factory=time.time)
    trace: TraceContext = field(default_factory=TraceContext)
    checksum: str = field(default="", init=False)

    def __post_init__(self) -> None:
        # 类比 CAN 帧的 CRC 场:对 payload 计算校验和,防止传输中被篡改/损坏
        raw = json.dumps(self.payload, sort_keys=True).encode("utf-8")
        object.__setattr__(self, "checksum", hashlib.sha256(raw).hexdigest())

    def verify_checksum(self) -> bool:
        raw = json.dumps(self.payload, sort_keys=True).encode("utf-8")
        return self.checksum == hashlib.sha256(raw).hexdigest()

    def __lt__(self, other: "Message") -> bool:
        # 供 heapq 按优先级排序使用;优先级相同则按时间先到先得
        if self.priority != other.priority:
            return self.priority < other.priority
        return self.timestamp < other.timestamp
