"""校验层 —— 对应设计文档第8节。

分两级:
1. 结构校验(强制):checksum + 按 schema_ref 检查 payload 字段/类型
2. 语义校验(可插拔):由外部注册的校验函数完成,返回 (是否通过, 原因)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from .message import Message

SemanticValidator = Callable[[Message], tuple[bool, str]]


@dataclass
class SchemaSpec:
    required_fields: dict[str, type]


@dataclass
class ValidationReport:
    passed: bool
    reason: str = ""


class ValidationLayer:
    def __init__(self) -> None:
        self._schemas: dict[str, SchemaSpec] = {}
        self._semantic_validators: dict[str, SemanticValidator] = {}

    def register_schema(self, schema_ref: str, required_fields: dict[str, type]) -> None:
        self._schemas[schema_ref] = SchemaSpec(required_fields)

    def register_semantic_validator(self, topic_prefix: str, fn: SemanticValidator) -> None:
        self._semantic_validators[topic_prefix] = fn

    def validate_structural(self, message: Message) -> ValidationReport:
        if not message.verify_checksum():
            return ValidationReport(False, "checksum不匹配,消息可能已损坏或被篡改")

        if message.schema_ref is None:
            return ValidationReport(True)

        spec = self._schemas.get(message.schema_ref)
        if spec is None:
            return ValidationReport(False, f"未知的 schema_ref: {message.schema_ref}")

        for field_name, field_type in spec.required_fields.items():
            if field_name not in message.payload:
                return ValidationReport(False, f"缺少必填字段: {field_name}")
            if not isinstance(message.payload[field_name], field_type):
                return ValidationReport(
                    False,
                    f"字段 {field_name} 类型错误,期望 {field_type.__name__}",
                )
        return ValidationReport(True)

    def validate_semantics(self, message: Message) -> ValidationReport:
        for prefix, fn in self._semantic_validators.items():
            if message.topic.startswith(prefix):
                ok, reason = fn(message)
                return ValidationReport(ok, reason)
        return ValidationReport(True)  # 没有注册语义校验器则默认放行
