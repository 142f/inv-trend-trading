"""Reusable helpers for producing canonical condition evidence."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Iterable, Mapping, Protocol

from .explanations import ConditionEvaluation

# Operators are part of the caller's schema, not runtime data: an unknown value
# is a programming error, never "unavailable evidence".  A dedicated type keeps
# evaluate_condition from swallowing it with the numeric-evaluation failures.
SUPPORTED_OPERATORS = (">", ">=", "<", "<=", "==", "!=", "between", "outside")


class UnsupportedOperatorError(ValueError):
    """Raised when a condition carries an operator this module cannot evaluate."""


def evaluate_condition(
    *,
    condition_id: str,
    name: str,
    actual: Any,
    operator: str,
    reference: Any,
    timestamp: str | None = None,
    price: float | None = None,
    impact: str = "informational",
    weight: float = 0.0,
    metadata: Mapping[str, Any] | None = None,
) -> ConditionEvaluation:
    """Evaluate one comparison without throwing on unavailable numeric inputs."""

    try:
        passed = _compare(actual, operator, reference)
        position = _relative_position(actual, operator, reference)
        return ConditionEvaluation(
            condition_id=condition_id,
            name=name,
            actual_value=actual,
            reference_value=reference,
            operator=operator,
            passed=passed,
            relative_position=position,
            impact=impact,
            weight=weight,
            timestamp=timestamp,
            price=price,
            metadata=metadata or {},
        )
    except UnsupportedOperatorError:
        raise
    except (TypeError, ValueError, ArithmeticError) as exc:
        return unavailable_condition(
            condition_id=condition_id,
            name=name,
            actual=actual,
            reference=reference,
            operator=operator,
            timestamp=timestamp,
            price=price,
            impact=impact,
            weight=weight,
            reason=str(exc),
            metadata=metadata,
        )


def boolean_condition(
    *,
    condition_id: str,
    name: str,
    passed: bool | None,
    actual: Any,
    reference: Any,
    operator: str = "custom",
    relative_position: str = "unavailable",
    timestamp: str | None = None,
    price: float | None = None,
    impact: str = "informational",
    weight: float = 0.0,
    reason: str | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> ConditionEvaluation:
    status = "evaluated" if passed is not None else "unavailable"
    return ConditionEvaluation(
        condition_id=condition_id,
        name=name,
        actual_value=actual,
        reference_value=reference,
        operator=operator,
        passed=passed,
        relative_position=relative_position,
        impact=impact,
        weight=weight,
        timestamp=timestamp,
        price=price,
        status=status,
        reason=reason,
        metadata=metadata or {},
    )


def unavailable_condition(
    *,
    condition_id: str,
    name: str,
    actual: Any = None,
    reference: Any = None,
    operator: str = "custom",
    timestamp: str | None = None,
    price: float | None = None,
    impact: str = "informational",
    weight: float = 0.0,
    reason: str = "required input is unavailable",
    metadata: Mapping[str, Any] | None = None,
) -> ConditionEvaluation:
    return ConditionEvaluation(
        condition_id=condition_id,
        name=name,
        actual_value=actual,
        reference_value=reference,
        operator=operator,
        passed=None,
        relative_position="unavailable",
        impact=impact,
        weight=weight,
        timestamp=timestamp,
        price=price,
        status="unavailable",
        reason=reason,
        metadata=metadata or {},
    )


def _finite_number(value: Any) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("value is non-finite")
    return number


def _compare(actual: Any, operator: str, reference: Any) -> bool:
    if operator in {">", ">=", "<", "<=", "==", "!="}:
        left = _finite_number(actual)
        right = _finite_number(reference)
        if operator == ">":
            return left > right
        if operator == ">=":
            return left >= right
        if operator == "<":
            return left < right
        if operator == "<=":
            return left <= right
        if operator == "==":
            return left == right
        return left != right
    if operator in {"between", "outside"}:
        low, high = reference
        value = _finite_number(actual)
        lower, upper = _finite_number(low), _finite_number(high)
        inside = lower <= value <= upper
        return inside if operator == "between" else not inside
    raise UnsupportedOperatorError(
        f"unsupported comparison operator: {operator!r}; "
        f"expected one of {', '.join(SUPPORTED_OPERATORS)}"
    )


def _relative_position(actual: Any, operator: str, reference: Any) -> str:
    if operator in {"between", "outside"}:
        low, high = reference
        value = _finite_number(actual)
        lower, upper = _finite_number(low), _finite_number(high)
        if value < lower:
            return "outside_below"
        if value > upper:
            return "outside_above"
        return "inside"
    left, right = _finite_number(actual), _finite_number(reference)
    if left > right:
        return "above"
    if left < right:
        return "below"
    return "equal"


DECISION_ACTIONS = frozenset({"WAIT", "NEUTRAL", "ENTER_LONG", "ENTER_SHORT"})


@dataclass(frozen=True)
class DecisionRuleHit:
    """One explainable policy hit from a pluggable decision rule.

    ``action`` is optional: a rule that only wants to add evidence leaves it
    unset and the base decision stands.  When it is set, the decision service
    may apply it as an explicit, auditable override.
    """

    rule_id: str
    rationale: str
    confidence: float = 0.0
    action: str | None = None
    evidence: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not str(self.rule_id).strip():
            raise ValueError("decision rule hit requires a non-empty rule_id")
        confidence = float(self.confidence)
        if not 0.0 <= confidence <= 1.0:
            raise ValueError("decision rule confidence must be within [0, 1]")
        object.__setattr__(self, "confidence", confidence)
        object.__setattr__(self, "evidence", MappingProxyType(dict(self.evidence)))
        if self.action is not None:
            action = str(self.action).strip().upper()
            if action not in DECISION_ACTIONS:
                raise ValueError(
                    f"unsupported decision action: {self.action!r}; "
                    f"expected one of {', '.join(sorted(DECISION_ACTIONS))}"
                )
            object.__setattr__(self, "action", action)

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "rule_id": self.rule_id,
            "rationale": self.rationale,
            "confidence": self.confidence,
            "evidence": dict(self.evidence),
        }
        if self.action is not None:
            payload["action"] = self.action
        return payload


class DecisionRule(Protocol):
    """Extension point for new decision rules.

    Implementations live outside the core service and receive only the
    read-only evidence snapshot assembled by the decision stage, so adding a
    rule never requires editing or re-testing the base truth table.
    """

    rule_id: str
    priority: int

    def evaluate(self, snapshot: Mapping[str, Any]) -> DecisionRuleHit | None:
        """Return a hit, or ``None`` when the rule does not apply."""


class DecisionPolicyRegistry:
    """Deterministic registry ordered by priority then rule id.

    The registry is empty by default.  A deployment opts in by constructing
    it with plugins; duplicate ids and malformed hits fail fast before any
    decision is persisted.
    """

    def __init__(self, rules: Iterable[DecisionRule] = ()) -> None:
        self._rules: dict[str, DecisionRule] = {}
        for rule in rules:
            self.register(rule)

    @property
    def rule_ids(self) -> tuple[str, ...]:
        return tuple(rule.rule_id for rule in self._ordered())

    def register(self, rule: DecisionRule) -> None:
        rule_id = str(getattr(rule, "rule_id", "")).strip()
        if not rule_id:
            raise ValueError("decision rule requires a non-empty rule_id")
        if rule_id in self._rules:
            raise ValueError(f"duplicate decision rule: {rule_id}")
        priority = getattr(rule, "priority", 0)
        if not isinstance(priority, int) or isinstance(priority, bool):
            raise ValueError(f"decision rule {rule_id} priority must be an integer")
        self._rules[rule_id] = rule

    def evaluate(self, snapshot: Mapping[str, Any]) -> tuple[DecisionRuleHit, ...]:
        frozen = MappingProxyType(dict(snapshot))
        hits: list[DecisionRuleHit] = []
        for rule in self._ordered():
            hit = rule.evaluate(frozen)
            if hit is None:
                continue
            if hit.rule_id != rule.rule_id:
                raise ValueError(
                    f"decision rule {rule.rule_id} returned hit for {hit.rule_id}"
                )
            hits.append(hit)
        return tuple(hits)

    def first_action(self, snapshot: Mapping[str, Any]) -> DecisionRuleHit | None:
        return next((hit for hit in self.evaluate(snapshot) if hit.action), None)

    def _ordered(self) -> tuple[DecisionRule, ...]:
        return tuple(
            sorted(
                self._rules.values(),
                key=lambda rule: (-int(getattr(rule, "priority", 0)), str(rule.rule_id)),
            )
        )

__all__ = [
    "DECISION_ACTIONS",
    "DecisionPolicyRegistry",
    "DecisionRule",
    "DecisionRuleHit",
    "SUPPORTED_OPERATORS",
    "UnsupportedOperatorError",
    "boolean_condition",
    "evaluate_condition",
    "unavailable_condition",
]
