"""AgentBus 最小原型演示脚本。

运行: python examples/demo.py

演示三件事:
  1. 发布订阅 + 结构校验
  2. 资源仲裁与抢占(高优先级插队)
  3. 健康状态机:一个 Agent 持续产出低质量结果 -> 自动降级 -> 消息被打上"需复核"标记
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agentbus import AgentBus, Message  # noqa: E402


def section(title: str) -> None:
    print(f"\n{'=' * 60}\n{title}\n{'=' * 60}")


def main() -> None:
    bus = AgentBus()

    # 注册一个 schema,供结构校验使用
    bus.validation.register_schema(
        "codereview.request.v1",
        required_fields={"file": str, "diff": str},
    )

    received_log = []

    def make_handler(name: str):
        def handler(msg: Message) -> None:
            received_log.append(f"{name} 收到来自 {msg.sender} 的消息: {msg.topic}")
        return handler

    bus.connect("agent_reviewer", ["task.codereview.*"], make_handler("agent_reviewer"))
    bus.connect("agent_monitor", ["system.review.*"], make_handler("agent_monitor"))

    section("1. 正常发布订阅 + 结构校验")

    good_msg = Message(
        topic="task.codereview.request",
        payload={"file": "main.py", "diff": "+ print('hello')"},
        sender="agent_dev",
        priority=2,
        schema_ref="codereview.request.v1",
    )
    result = bus.publish(good_msg)
    print(f"发布结果: accepted={result.accepted}, 投递给={result.delivered_to}")

    bad_msg = Message(
        topic="task.codereview.request",
        payload={"file": "main.py"},  # 缺少必填字段 diff
        sender="agent_dev",
        priority=2,
        schema_ref="codereview.request.v1",
    )
    result = bus.publish(bad_msg)
    print(f"发布结果(缺字段): accepted={result.accepted}, reason={result.reason}")

    section("2. 资源仲裁与抢占")

    t1 = bus.request_resource("agent_a", resource_id="shared_api_quota", priority=5)
    print(f"agent_a 申请资源: granted={t1.granted}")

    t2 = bus.request_resource("agent_b", resource_id="shared_api_quota", priority=1)  # 数值更小=优先级更高
    print(f"agent_b(高优先级) 申请同一资源: granted={t2.granted}  <- 应发生抢占")

    t3 = bus.request_resource("agent_c", resource_id="shared_api_quota", priority=8)
    print(f"agent_c(低优先级) 申请同一资源: granted={t3.granted}  <- 应进入等待队列")

    released = bus.release_resource("shared_api_quota")
    print(f"agent_b 释放资源后,下一个持有者: {released.agent_id if released else None}")

    section("3. 健康状态机:持续产出低质量结果触发降级")

    bus.connect("agent_flaky", ["task.report.*"], make_handler("agent_flaky_listener"))

    # 前 6 次持续产出低质量结果 -> 依次触发 Active -> Passive -> Off
    bus.validation.register_semantic_validator(
        "task.report", lambda m: (False, "模拟:输出被下游判定为低质量")
    )
    for i in range(6):
        msg = Message(
            topic="task.report.status", payload={"seq": i}, sender="agent_flaky", priority=3
        )
        bus.publish(msg)
        print(f"第{i+1}次上报(持续失败)后, agent_flaky 状态 = {bus.health.get_state('agent_flaky').value}")

    print("\n--- agent_flaky 修复了自己的问题,后续开始持续产出合格结果 ---\n")

    # 修复语义校验器,模拟 Agent 自我修复后开始产出合格结果
    bus.validation.register_semantic_validator("task.report", lambda m: (True, ""))
    for i in range(6, 12):
        msg = Message(
            topic="task.report.status", payload={"seq": i}, sender="agent_flaky", priority=3
        )
        bus.publish(msg)
        print(f"第{i+1}次上报(持续成功)后, agent_flaky 状态 = {bus.health.get_state('agent_flaky').value}")

    section("4. 总线抓包记录(完整日志)")
    bus.print_log()


if __name__ == "__main__":
    main()
