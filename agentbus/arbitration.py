"""优先级仲裁引擎 —— 对应设计文档第6节。

处理"多个 Agent 竞争同一资源"的场景:
- 资源空闲时,谁申请谁直接获得
- 资源被占用时,新申请方与持有方比较优先级:
    - 若新申请方优先级更高 -> 持有方被"抢占"通知退让,新申请方获得资源
    - 否则新申请方进入等待队列,按优先级排序
- 防饥饿:等待队列中的请求每等待一轮,优先级数值略微降低(老化提升)
"""

from __future__ import annotations

import heapq
import itertools
from dataclasses import dataclass, field


@dataclass(order=True)
class _WaitingRequest:
    sort_key: float
    seq: int
    agent_id: str = field(compare=False)
    priority: float = field(compare=False)
    ticket_id: int = field(compare=False)


@dataclass
class ArbitrationTicket:
    ticket_id: int
    agent_id: str
    resource_id: str
    granted: bool


class ArbitrationEngine:
    AGING_STEP = 0.5  # 每轮老化,优先级数值降低多少(数值越小优先级越高)

    def __init__(self) -> None:
        self._holders: dict[str, tuple[str, float, int]] = {}  # resource_id -> (agent_id, priority, ticket_id)
        self._waiting: dict[str, list[_WaitingRequest]] = {}
        self._ticket_seq = itertools.count(1)
        self._preempted: list[str] = []  # 记录被抢占通知,供上层轮询/回调

    def request_resource(self, agent_id: str, resource_id: str, priority: float) -> ArbitrationTicket:
        ticket_id = next(self._ticket_seq)

        holder = self._holders.get(resource_id)
        if holder is None:
            self._holders[resource_id] = (agent_id, priority, ticket_id)
            return ArbitrationTicket(ticket_id, agent_id, resource_id, granted=True)

        holder_agent, holder_priority, holder_ticket = holder
        if priority < holder_priority:
            # 新请求优先级更高 -> 抢占
            self._preempted.append(
                f"[仲裁] {holder_agent}(优先级{holder_priority}) 被 {agent_id}(优先级{priority}) 抢占,资源: {resource_id}"
            )
            self._holders[resource_id] = (agent_id, priority, ticket_id)
            # 原持有方转入等待队列重新排队
            self._enqueue(resource_id, holder_agent, holder_priority, holder_ticket)
            return ArbitrationTicket(ticket_id, agent_id, resource_id, granted=True)

        # 优先级不够,进入等待队列
        self._enqueue(resource_id, agent_id, priority, ticket_id)
        return ArbitrationTicket(ticket_id, agent_id, resource_id, granted=False)

    def _enqueue(self, resource_id: str, agent_id: str, priority: float, ticket_id: int) -> None:
        queue = self._waiting.setdefault(resource_id, [])
        seq = next(self._ticket_seq)
        heapq.heappush(queue, _WaitingRequest(priority, seq, agent_id, priority, ticket_id))

    def release_resource(self, resource_id: str) -> ArbitrationTicket | None:
        """持有方释放资源,自动把资源交给等待队列中优先级最高者。"""
        self._holders.pop(resource_id, None)
        queue = self._waiting.get(resource_id)
        if not queue:
            return None

        next_req = heapq.heappop(queue)
        self._holders[resource_id] = (next_req.agent_id, next_req.priority, next_req.ticket_id)
        return ArbitrationTicket(next_req.ticket_id, next_req.agent_id, resource_id, granted=True)

    def age_waiting_requests(self) -> None:
        """防饥饿:每轮调用一次,让等待中的请求优先级适度提升(数值降低)。"""
        for resource_id, queue in self._waiting.items():
            aged = [
                _WaitingRequest(
                    max(0.0, req.sort_key - self.AGING_STEP),
                    req.seq,
                    req.agent_id,
                    req.priority,
                    req.ticket_id,
                )
                for req in queue
            ]
            heapq.heapify(aged)
            self._waiting[resource_id] = aged

    def pop_preemption_notices(self) -> list[str]:
        notices, self._preempted = self._preempted, []
        return notices
