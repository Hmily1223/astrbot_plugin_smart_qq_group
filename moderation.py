from __future__ import annotations

import json
import re
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Rule:
    id: int
    kind: str
    pattern: str


def validate_rule(kind: str, pattern: str) -> None:
    if kind not in {"keyword", "regex"}:
        raise ValueError("规则类型必须是 keyword 或 regex")
    if not pattern or len(pattern) > 256:
        raise ValueError("规则内容长度必须为 1-256 个字符")
    if kind == "regex":
        try:
            re.compile(pattern)
        except re.error as exc:
            raise ValueError(f"无效正则表达式：{exc}") from exc


def find_match(text: str, rules: list[Rule]) -> Rule | None:
    bounded = text[:4000]
    folded = bounded.casefold()
    for rule in rules:
        try:
            if rule.kind == "keyword" and rule.pattern.casefold() in folded:
                return rule
            if rule.kind == "regex" and re.search(rule.pattern, bounded, re.IGNORECASE):
                return rule
        except re.error:
            continue
    return None


def parse_semantic_result(value: str) -> tuple[bool, str, float]:
    text = str(value or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("模型审核没有返回 JSON 对象")
    try:
        data = json.loads(text[start : end + 1])
    except json.JSONDecodeError as exc:
        raise ValueError("模型审核返回了无效 JSON") from exc
    violation = data.get("violation") is True
    reason = str(data.get("reason") or "语义审核命中")[:200]
    try:
        confidence = float(data.get("confidence", 0.0))
    except (TypeError, ValueError):
        confidence = 0.0
    return violation, reason, max(0.0, min(confidence, 1.0))
