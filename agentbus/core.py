"""AgentBus Core —— 最小可运行原型(单进程内存版)。

对应设计文档第3、4节的整体架构:
    Topic Router + Arbitration Engine + Validation Layer + Health Registry
Core 本身不含任何业务逻辑,只负责消息的路由、治理与可观测性。
"""

from __future__ import annotations

import fnmatch
from dataclasses import dataclass
from typing import Callable

from .arbitration import ArbitrationEngine, ArbitrationTicket
from .health import AgentState, HealthRegistry
from .message import Message
from .validation import ValidationLayer

Handler = Callable[[Message], None]


@dataclass
class PublishResult:
    accepted: bool
    reason: str = ""
    delivered_to: list[str] | None = None


class AgentBus:
    def __init__(self) -> None:
        self._subscriptions: dict[str, list[str]] = {}   # agent_id -> topic patterns
        self._handlers: dict[str, Handler] = {}           # agent_id -> callback
        self.validation = ValidationLayer()
        self.health = HealthRegistry()
        self.arbitration = ArbitrationEngine()
        self.log: list[str] = []  # 简化版"总线抓包记录",对应设计文档4.5节

    # ---------- 节点接入 ----------

    def connect(self, agent_id: str, subscriptions: list[str], handler: Handler) -> None:
        self._subscriptions[agent_id] = subscriptions
        self._handlers[agent_id] = handler
        self._record(f"[接入] {agent_id} 订阅: {subscriptions}")

    def disconnect(self, agent_id: str) -> None:
        self._subscriptions.pop(agent_id, None)
        self._handlers.pop(agent_id, None)
        self._record(f"[断开] {agent_id}")

    # ---------- 消息发布 ----------

    def publish(self, message: Message) -> PublishResult:
        sender_state = self.health.get_state(message.sender)

        # 1. 结构校验(强制,类比 CRC)—— 即使是 Off 状态也要做,
        #    因为下面的语义校验反馈是它唯一的恢复渠道
        structural = self.validation.validate_structural(message)
        if not structural.passed:
            self.health.report_outcome(message.sender, ok=False)
            self._record(f"[结构校验失败] {message.sender}: {structural.reason}")
            return PublishResult(False, structural.reason)

        # 2. 信任度加权:降级中的 Agent 消息优先级被打折(数值调大 = 更靠后)
        weight = self.health.get_trust_weight(message.sender)
        effective_priority = message.priority * min(weight, 1000)  # inf 防御性截断

        # 3. Off 状态:不投递给正常业务订阅者(资源隔离),
        #    但仍然走一遍语义校验并上报结果——这是它恢复的唯一途径(体检探针)
        if sender_state == AgentState.OFF:
            semantic = self.validation.validate_semantics(message)
            self.health.report_outcome(message.sender, ok=semantic.passed)
            self._record(
                f"[隔离中-仅探针] {message.sender} 消息不投递,"
                f"探针校验结果={semantic.passed},当前状态={self.health.get_state(message.sender).value}"
            )
            return PublishResult(False, "sender处于Off状态,消息未投递,仅计入健康探针")

        # 4. 降级 Agent 的消息标记为"需要复核",不直接分发给下游,
        #    而是先广播给校验类 Agent(订阅了 'system.review.*' 的节点)
        needs_review = self.health.requires_review(message.sender)
        target_topic = "system.review.request" if needs_review else message.topic

        delivered = self._route(target_topic, message, effective_priority)

        # 4. 语义校验结果(如果有校验 Agent 参与,会通过 report_outcome 回写)
        semantic = self.validation.validate_semantics(message)
        if not semantic.passed:
            self.health.report_outcome(message.sender, ok=False)
            self._record(f"[语义校验未通过] {message.sender}: {semantic.reason}")
        else:
            self.health.report_outcome(message.sender, ok=True)

        self._record(
            f"[投递] topic={target_topic} sender={message.sender} "
            f"priority={message.priority}->{effective_priority:.2f} "
            f"需复核={needs_review} 接收方={delivered}"
        )
        return PublishResult(True, delivered_to=delivered)

    def _route(self, topic: str, message: Message, effective_priority: float) -> list[str]:
        delivered: list[str] = []
        for agent_id, patterns in self._subscriptions.items():
            if agent_id == message.sender:
                continue
            if any(fnmatch.fnmatch(topic, p) for p in patterns):
                self._handlers[agent_id](message)
                delivered.append(agent_id)
        return delivered

    # ---------- 资源仲裁(转发给 ArbitrationEngine) ----------

    def request_resource(self, agent_id: str, resource_id: str, priority: float) -> ArbitrationTicket:
        weight = self.health.get_trust_weight(agent_id)
        ticket = self.arbitration.request_resource(agent_id, resource_id, priority * weight)
        for notice in self.arbitration.pop_preemption_notices():
            self._record(notice)
        return ticket

    def release_resource(self, resource_id: str) -> ArbitrationTicket | None:
        return self.arbitration.release_resource(resource_id)

    # ---------- 可观测性 ----------

    def _record(self, line: str) -> None:
        self.log.append(line)

    def print_log(self) -> None:
        for line in self.log:
            print(line)
