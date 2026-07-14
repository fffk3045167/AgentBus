import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agentbus import AgentBus, AgentState, Message


class TestPublishSubscribe(unittest.TestCase):
    def setUp(self) -> None:
        self.bus = AgentBus()
        self.received: list[Message] = []
        self.bus.connect("listener", ["task.*"], self.received.append)

    def test_delivers_to_matching_subscriber(self) -> None:
        msg = Message(topic="task.foo", payload={}, sender="dev")
        result = self.bus.publish(msg)
        self.assertTrue(result.accepted)
        self.assertIn("listener", result.delivered_to)
        self.assertEqual(len(self.received), 1)

    def test_does_not_deliver_to_non_matching_topic(self) -> None:
        msg = Message(topic="other.foo", payload={}, sender="dev")
        self.bus.publish(msg)
        self.assertEqual(len(self.received), 0)

    def test_structural_validation_rejects_missing_field(self) -> None:
        self.bus.validation.register_schema("t.v1", {"required": str})
        msg = Message(topic="task.foo", payload={}, sender="dev", schema_ref="t.v1")
        result = self.bus.publish(msg)
        self.assertFalse(result.accepted)
        self.assertIn("required", result.reason)

    def test_tampered_checksum_is_rejected(self) -> None:
        msg = Message(topic="task.foo", payload={"a": 1}, sender="dev")
        object.__setattr__(msg, "checksum", "tampered")
        result = self.bus.publish(msg)
        self.assertFalse(result.accepted)


class TestArbitration(unittest.TestCase):
    def setUp(self) -> None:
        self.bus = AgentBus()

    def test_higher_priority_preempts_holder(self) -> None:
        t1 = self.bus.request_resource("low", "gpu", priority=5)
        t2 = self.bus.request_resource("high", "gpu", priority=1)
        self.assertTrue(t1.granted)
        self.assertTrue(t2.granted)  # 高优先级抢占成功

    def test_lower_priority_waits(self) -> None:
        self.bus.request_resource("holder", "gpu", priority=3)
        waiting = self.bus.request_resource("waiter", "gpu", priority=8)
        self.assertFalse(waiting.granted)

    def test_release_hands_to_next_in_queue(self) -> None:
        self.bus.request_resource("a", "gpu", priority=5)
        self.bus.request_resource("b", "gpu", priority=2)  # 抢占 a,a 转入等待队列
        released = self.bus.release_resource("gpu")
        self.assertEqual(released.agent_id, "a")


class TestHealthStateMachine(unittest.TestCase):
    def setUp(self) -> None:
        self.bus = AgentBus()
        self.bus.connect("listener", ["task.*"], lambda m: None)

    def _publish_n(self, n: int, semantic_ok: bool) -> None:
        self.bus.validation.register_semantic_validator(
            "task", lambda m: (semantic_ok, "" if semantic_ok else "低质量")
        )
        for i in range(n):
            self.bus.publish(Message(topic="task.x", payload={"i": i}, sender="flaky"))

    def test_degrades_to_passive_then_off(self) -> None:
        self._publish_n(3, semantic_ok=False)
        self.assertEqual(self.bus.health.get_state("flaky"), AgentState.PASSIVE)
        self._publish_n(3, semantic_ok=False)
        self.assertEqual(self.bus.health.get_state("flaky"), AgentState.OFF)

    def test_recovers_progressively(self) -> None:
        self._publish_n(6, semantic_ok=False)  # -> Off
        self.assertEqual(self.bus.health.get_state("flaky"), AgentState.OFF)
        self._publish_n(3, semantic_ok=True)  # Off -> Passive
        self.assertEqual(self.bus.health.get_state("flaky"), AgentState.PASSIVE)
        self._publish_n(3, semantic_ok=True)  # Passive -> Active
        self.assertEqual(self.bus.health.get_state("flaky"), AgentState.ACTIVE)

    def test_off_agent_messages_not_delivered_to_business_subscriber(self) -> None:
        received = []
        self.bus.connect("biz_listener", ["task.*"], received.append)
        self._publish_n(6, semantic_ok=False)  # -> Off
        received.clear()
        self.bus.validation.register_semantic_validator("task", lambda m: (True, ""))
        self.bus.publish(Message(topic="task.x", payload={}, sender="flaky"))
        self.assertEqual(len(received), 0)


if __name__ == "__main__":
    unittest.main()
