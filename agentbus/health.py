"""Agent 信任度状态机 —— 对应设计文档第7节。

状态机: Active -> Passive -> Off,达到条件可反向恢复。
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class AgentState(str, Enum):
    ACTIVE = "active"
    PASSIVE = "passive"
    OFF = "off"


@dataclass
class AgentHealth:
    state: AgentState = AgentState.ACTIVE
    # 用"连续成功/失败计数"而不是滑动窗口错误率——
    # 避免样本数很少时,一次偶发失败就把错误率拉到100%导致误判(见 demo 踩过的坑)。
    consecutive_failures: int = 0
    consecutive_successes: int = 0

    def record(self, ok: bool) -> None:
        if ok:
            self.consecutive_successes += 1
            self.consecutive_failures = 0
        else:
            self.consecutive_failures += 1
            self.consecutive_successes = 0


class HealthRegistry:
    """维护所有 Agent 的信任度状态,决定其消息的优先级权重与是否需要复核。"""

    # 阈值可配置,这里给出保守的默认值
    TO_PASSIVE_AFTER = 3   # 连续失败 3 次 -> 降级
    TO_OFF_AFTER = 6       # 连续失败 6 次 -> 隔离
    RECOVER_AFTER = 3      # 连续成功 3 次 -> 恢复一级

    def __init__(self) -> None:
        self._agents: dict[str, AgentHealth] = {}

    def _get(self, agent_id: str) -> AgentHealth:
        return self._agents.setdefault(agent_id, AgentHealth())

    def report_outcome(self, agent_id: str, ok: bool) -> AgentState:
        """上报一次执行结果(通过校验/被下游认可 = True,否则 = False)。

        Off 状态的 Agent 依然可以上报(例如通过"体检探针"消息),
        这样才有机会被观察到恢复迹象,而不是永久卡死。
        """
        health = self._get(agent_id)
        health.record(ok)
        health.state = self._transition(health.state, health)
        return health.state

    def _transition(self, current: AgentState, health: AgentHealth) -> AgentState:
        if current == AgentState.ACTIVE:
            if health.consecutive_failures >= self.TO_PASSIVE_AFTER:
                return AgentState.PASSIVE
            return AgentState.ACTIVE

        if current == AgentState.PASSIVE:
            if health.consecutive_failures >= self.TO_OFF_AFTER:
                return AgentState.OFF
            if health.consecutive_successes >= self.RECOVER_AFTER:
                return AgentState.ACTIVE
            return AgentState.PASSIVE

        if current == AgentState.OFF:
            # 渐进式恢复:先回到 Passive,而不是一步回到 Active
            if health.consecutive_successes >= self.RECOVER_AFTER:
                return AgentState.PASSIVE
            return AgentState.OFF

        return current

    def get_state(self, agent_id: str) -> AgentState:
        return self._get(agent_id).state

    def get_trust_weight(self, agent_id: str) -> float:
        """返回优先级调整系数:数值越大代表其消息优先级会被相应地"调低"
        (因为消息最终优先级 = 基础优先级 * 系数,系数>1意味着数值增大即更靠后)。
        """
        state = self.get_state(agent_id)
        return {
            AgentState.ACTIVE: 1.0,
            AgentState.PASSIVE: 1.5,
            AgentState.OFF: float("inf"),  # Off 状态的消息实际上不会被投递,见 core.py
        }[state]

    def requires_review(self, agent_id: str) -> bool:
        return self.get_state(agent_id) != AgentState.ACTIVE
