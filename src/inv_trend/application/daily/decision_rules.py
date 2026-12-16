"""Explicit judgement rules layered on top of the base trend decision.

The base truth table in trend_decision.py answers one question: *is a signal
executable?*  It does that from grade, direction, same-direction Turtle trigger
and the eligibility gate.  It never answers the second question a trader
actually needs: *given the evidence in hand, should this be executed, reduced,
or deferred?*

This module adds that second layer as deterministic, testable judgement rules.
Each rule states its own condition, threshold and branch, reads only the
read-only evidence snapshot assembled by the decision stage (never a price
frame, never an indicator re-computation), and returns one explainable hit:

* judgement_verdict         - one of the VERDICT_* codes below;
* judgement_recommendation  - the human-readable advice for that verdict;
* condition / actual / threshold - why the rule fired.

A hit may also carry an action override (WAIT) when the rule is constructed
with enforce=True.  Enforcement is off by default: judgement is advisory, and a
deployment opts in explicitly instead of silently inheriting a new execution
rule from a code change.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping

from inv_trend.core.rules import DecisionPolicyRegistry, DecisionRuleHit

VERDICT_EXECUTE = "EXECUTE"
VERDICT_HALF_SIZE = "HALF_SIZE"
VERDICT_WAIT_CONFIRMATION = "WAIT_FOR_CONFIRMATION"
VERDICT_WAIT_EVIDENCE = "WAIT_FOR_EVIDENCE"
VERDICT_STAND_ASIDE = "STAND_ASIDE"

#: Severity order used to collapse several hits into one reported judgement.
VERDICT_SEVERITY = {
    VERDICT_WAIT_EVIDENCE: 5,
    VERDICT_WAIT_CONFIRMATION: 4,
    VERDICT_STAND_ASIDE: 3,
    VERDICT_HALF_SIZE: 2,
    VERDICT_EXECUTE: 1,
}

_EXECUTABLE_STATES = {
    "long": ("ENTER_LONG", "ENTRY_CANDIDATE_LONG"),
    "short": ("ENTER_SHORT", "ENTRY_CANDIDATE_SHORT"),
}

_DIRECTIONAL_CHECKS = ("sma_alignment", "ema_trend", "macd_summary", "trend_quality")


@dataclass(frozen=True)
class JudgementThresholds:
    """Judgement cut-offs, kept separate from indicator/scoring config.

    Scoring thresholds already live in DailyChecksConfig and are applied by the
    screening stage.  The values here only decide *how much evidence is enough
    to act on*, so a report-score tweak can never move them by accident.
    """

    #: Composite evidence strength (0-100, not a probability) needed to act.
    min_evidence_strength: float = 55.0
    #: Strength treated as a clean, fully aligned confluence.
    strong_evidence_strength: float = 75.0
    #: Minimum rating score for an executable decision.
    min_rating_score: float = 6.0
    #: Minimum number of same-direction indicator families.
    min_aligned_families: int = 3
    #: Relative volume below which a breakout stays unconfirmed.
    min_relative_volume: float = 1.5
    #: ATR percentile at/above which position size is judged oversized.
    atr_high_percentile: float = 0.90

    def __post_init__(self) -> None:
        if not 0.0 <= self.min_evidence_strength <= self.strong_evidence_strength <= 100.0:
            raise ValueError(
                "judgement thresholds need 0 <= min_evidence_strength <= "
                "strong_evidence_strength <= 100"
            )
        if self.min_rating_score < 0.0:
            raise ValueError("min_rating_score must be >= 0")
        if not 1 <= self.min_aligned_families <= 4:
            raise ValueError("min_aligned_families must be within [1, 4]")
        if self.min_relative_volume <= 0.0:
            raise ValueError("min_relative_volume must be > 0")
        if not 0.0 < self.atr_high_percentile < 1.0:
            raise ValueError("atr_high_percentile must be within (0, 1)")


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number


def _checks(snapshot: Mapping[str, Any]) -> Mapping[str, Any]:
    return _mapping(snapshot.get("strategy_checks"))


def _executable_direction(snapshot: Mapping[str, Any]) -> str:
    """Return long/short when the base decision is a trade candidate."""

    state = str(snapshot.get("execution_state") or "")
    decision = str(snapshot.get("decision") or "")
    for direction, states in _EXECUTABLE_STATES.items():
        if state in states or decision == direction.upper():
            return direction
    return ""


def _hit(
    *,
    rule_id: str,
    verdict: str,
    rationale: str,
    recommendation: str,
    confidence: float,
    condition: str,
    actual: Any,
    threshold: Any,
    extra: Mapping[str, Any] | None = None,
    action: str | None = None,
) -> DecisionRuleHit:
    evidence: dict[str, Any] = {
        "judgement_verdict": verdict,
        "judgement_recommendation": recommendation,
        "condition": condition,
        "actual": actual,
        "threshold": threshold,
    }
    evidence.update(dict(extra or {}))
    return DecisionRuleHit(
        rule_id=rule_id,
        rationale=rationale,
        confidence=confidence,
        action=action,
        evidence=evidence,
    )


@dataclass(frozen=True)
class EvidenceGapRule:
    """Branch: an executable decision whose own evidence is below the bar."""

    thresholds: JudgementThresholds
    enforce: bool = False
    rule_id: str = "judgement.evidence_gap"
    priority: int = 90

    def evaluate(self, snapshot: Mapping[str, Any]) -> DecisionRuleHit | None:
        if not _executable_direction(snapshot):
            return None
        confidence_evidence = _mapping(snapshot.get("confidence"))
        rating = _mapping(snapshot.get("rating"))
        strength = _number(confidence_evidence.get("evidence_strength"))
        score = _number(confidence_evidence.get("rating_score"))
        if score is None:
            score = _number(rating.get("score"))
        families = rating.get("aligned_families") or ()
        family_count = len(families) if isinstance(families, (list, tuple)) else 0
        gaps: list[str] = []
        if (
            strength is not None
            and strength > 0.0
            and strength < self.thresholds.min_evidence_strength
        ):
            gaps.append(
                f"证据强度 {strength:.2f} < 阈值 {self.thresholds.min_evidence_strength:.2f}"
            )
        if score is not None and score < self.thresholds.min_rating_score:
            gaps.append(f"评级评分 {score:g} < 阈值 {self.thresholds.min_rating_score:g}")
        if family_count and family_count < self.thresholds.min_aligned_families:
            gaps.append(f"同向指标族 {family_count} < 阈值 {self.thresholds.min_aligned_families}")
        if not gaps:
            return None
        if strength is not None and strength > 0.0:
            gap_ratio = (self.thresholds.min_evidence_strength - strength) / max(
                self.thresholds.min_evidence_strength, 1e-9
            )
            confidence = round(min(1.0, max(0.0, gap_ratio)), 4)
        else:
            confidence = 0.5
        return _hit(
            rule_id=self.rule_id,
            verdict=VERDICT_WAIT_EVIDENCE,
            rationale="证据不足：" + "；".join(gaps) + "，判断为等待更强证据确认。",
            recommendation="维持观望，待证据强度、评级评分与同向指标族同时回到门槛之上再评估入场。",
            confidence=confidence,
            condition="证据强度 / 评级评分 / 同向族数 是否达到可执行门槛",
            actual={
                "evidence_strength": strength,
                "rating_score": score,
                "aligned_family_count": family_count,
            },
            threshold={
                "min_evidence_strength": self.thresholds.min_evidence_strength,
                "min_rating_score": self.thresholds.min_rating_score,
                "min_aligned_families": self.thresholds.min_aligned_families,
            },
            extra={"gaps": gaps},
            action="WAIT" if self.enforce else None,
        )


@dataclass(frozen=True)
class VolatilitySizingRule:
    """Branch: evidence is executable but volatility is at an extreme."""

    thresholds: JudgementThresholds
    rule_id: str = "judgement.volatility_sizing"
    priority: int = 80

    def evaluate(self, snapshot: Mapping[str, Any]) -> DecisionRuleHit | None:
        if not _executable_direction(snapshot):
            return None
        volatility = _mapping(_checks(snapshot).get("volatility"))
        state = str(volatility.get("state") or "")
        percentile = _number(volatility.get("percentile"))
        high = state == "high" or (
            percentile is not None and percentile >= self.thresholds.atr_high_percentile
        )
        if not high:
            return None
        shown = "n/a" if percentile is None else f"{percentile:.2f}"
        return _hit(
            rule_id=self.rule_id,
            verdict=VERDICT_HALF_SIZE,
            rationale=(
                f"ATR 分位 {shown} 处于高位（阈值 {self.thresholds.atr_high_percentile:.2f}），"
                "判断波动过热，不宜满仓。"
            ),
            recommendation="方向成立但波动过热：按计划仓位的 50% 执行，并把止损放宽到 2×ATR。",
            confidence=0.6,
            condition="ATR 分位是否处于高位（state=high 或 percentile >= 阈值）",
            actual={"state": state or None, "percentile": percentile},
            threshold={"atr_high_percentile": self.thresholds.atr_high_percentile},
        )


@dataclass(frozen=True)
class VolumeConfirmationRule:
    """Branch: a breakout carried by unconfirmed volume."""

    thresholds: JudgementThresholds
    enforce: bool = False
    rule_id: str = "judgement.volume_confirmation"
    priority: int = 70

    def evaluate(self, snapshot: Mapping[str, Any]) -> DecisionRuleHit | None:
        if not _executable_direction(snapshot):
            return None
        volume = _mapping(_checks(snapshot).get("volume"))
        if volume.get("status") != "ready" or bool(volume.get("confirmed")):
            return None
        ratio = _number(volume.get("relative_volume"))
        if ratio is None or ratio >= self.thresholds.min_relative_volume:
            return None
        return _hit(
            rule_id=self.rule_id,
            verdict=VERDICT_WAIT_CONFIRMATION,
            rationale=(
                f"突破日相对量能 {ratio:.2f} < 阈值 "
                f"{self.thresholds.min_relative_volume:.2f}，判断突破尚未获得量能确认。"
            ),
            recommendation="等待量能确认后再入场；若已持仓则不动，避免在缩量突破上加仓。",
            confidence=round(
                min(1.0, max(0.0, 1.0 - ratio / self.thresholds.min_relative_volume)), 4
            ),
            condition="突破日相对量能是否达到确认阈值",
            actual={"relative_volume": ratio},
            threshold={"min_relative_volume": self.thresholds.min_relative_volume},
            action="WAIT" if self.enforce else None,
        )


@dataclass(frozen=True)
class ConfluenceRule:
    """Branch: full multi-family confluence with strong evidence."""

    thresholds: JudgementThresholds
    rule_id: str = "judgement.confluence"
    priority: int = 60

    def evaluate(self, snapshot: Mapping[str, Any]) -> DecisionRuleHit | None:
        direction = _executable_direction(snapshot)
        if not direction:
            return None
        # A confluence claim is only credible when the evidence-gap branch has
        # nothing to object to, so the two verdicts can never contradict.
        rating = _mapping(snapshot.get("rating"))
        score = _number(_mapping(snapshot.get("confidence")).get("rating_score"))
        if score is None:
            score = _number(rating.get("score"))
        families = rating.get("aligned_families") or ()
        family_count = len(families) if isinstance(families, (list, tuple)) else 0
        if score is not None and score < self.thresholds.min_rating_score:
            return None
        if family_count and family_count < self.thresholds.min_aligned_families:
            return None
        checks = _checks(snapshot)
        missing = [
            name
            for name in _DIRECTIONAL_CHECKS
            if _mapping(checks.get(name)).get("direction") != direction
        ]
        adx_confirmed = bool(_mapping(checks.get("trend_quality")).get("confirmed"))
        volume_confirmed = bool(_mapping(checks.get("volume")).get("confirmed"))
        strength = _number(_mapping(snapshot.get("confidence")).get("evidence_strength"))
        if missing or not adx_confirmed or not volume_confirmed:
            return None
        if strength is None or strength <= 0.0:
            # Strength is not projected on replay/research evidence paths; the
            # structural conditions above remain a valid confluence judgement.
            return _hit(
                rule_id=self.rule_id,
                verdict=VERDICT_EXECUTE,
                rationale=(
                    "SMA/EMA/MACD/ADX 四族同向、ADX 与量能均确认（证据强度未投影，"
                    "按结构性条件判定共振成立）。"
                ),
                recommendation="四族共振且量能确认：按计划仓位执行，止损放在 2×ATR 之外。",
                confidence=0.5,
                condition="四族同向 且 ADX 确认 且 量能确认（证据强度不可用时）",
                actual={"evidence_strength": None, "aligned_families": list(_DIRECTIONAL_CHECKS)},
                threshold={"strong_evidence_strength": self.thresholds.strong_evidence_strength},
            )
        if strength < self.thresholds.strong_evidence_strength:
            return None
        return _hit(
            rule_id=self.rule_id,
            verdict=VERDICT_EXECUTE,
            rationale=(
                f"SMA/EMA/MACD/ADX 四族同向、ADX 与量能均确认、证据强度 {strength:.2f} "
                f">= 阈值 {self.thresholds.strong_evidence_strength:.2f}，判断共振成立。"
            ),
            recommendation="四族共振且量能确认：按计划仓位执行，止损放在 2×ATR 之外。",
            confidence=round(min(1.0, max(0.0, strength / 100.0)), 4),
            condition="四族同向 且 ADX 确认 且 量能确认 且 证据强度达到强共振阈值",
            actual={"evidence_strength": strength, "aligned_families": list(_DIRECTIONAL_CHECKS)},
            threshold={"strong_evidence_strength": self.thresholds.strong_evidence_strength},
        )


@dataclass(frozen=True)
class StandAsideRule:
    """Branch: no executable same-direction trend today."""

    thresholds: JudgementThresholds
    rule_id: str = "judgement.stand_aside"
    priority: int = 10

    def evaluate(self, snapshot: Mapping[str, Any]) -> DecisionRuleHit | None:
        if _executable_direction(snapshot):
            return None
        reason = str(snapshot.get("reason_code") or "")
        return _hit(
            rule_id=self.rule_id,
            verdict=VERDICT_STAND_ASIDE,
            rationale=(
                f"当前没有可执行的同向趋势（reason_code={reason or 'unspecified'}），判断为观望。"
            ),
            recommendation="保持观望，继续跟踪评级方向与海龟触发；无需执行任何入场动作。",
            confidence=0.5,
            condition="是否存在可执行的同向趋势",
            actual={"decision": snapshot.get("decision"), "reason_code": reason or None},
            threshold={"execution_grade": snapshot.get("grade")},
        )


def build_judgement_policy(
    thresholds: JudgementThresholds | None = None,
    *,
    enforce: bool = False,
) -> DecisionPolicyRegistry:
    """Build the default judgement registry.

    enforce=False (the default) keeps every rule advisory: the base decision
    stands and only the verdict/recommendation is added.  Set it to True to let
    WAIT_FOR_EVIDENCE / WAIT_FOR_CONFIRMATION downgrade an executable decision
    to WAIT through the audited override path.
    """

    resolved = thresholds or JudgementThresholds()
    return DecisionPolicyRegistry(
        (
            EvidenceGapRule(resolved, enforce),
            VolatilitySizingRule(resolved),
            VolumeConfirmationRule(resolved, enforce),
            ConfluenceRule(resolved),
            StandAsideRule(resolved),
        )
    )


def summarize_judgement(hits: Iterable[Any]) -> dict[str, Any] | None:
    """Collapse judgement hits into one reported verdict and recommendation.

    Only hits produced by this module contribute; a third-party policy rule that
    merely adds evidence leaves the summary untouched.
    """

    judged = [
        hit
        for hit in hits
        if str(_mapping(getattr(hit, "evidence", None)).get("judgement_verdict") or "")
    ]
    if not judged:
        return None
    best = judged[0]
    for hit in judged[1:]:
        severity = VERDICT_SEVERITY.get(str(_mapping(hit.evidence).get("judgement_verdict")), 0)
        best_severity = VERDICT_SEVERITY.get(
            str(_mapping(best.evidence).get("judgement_verdict")), 0
        )
        if severity > best_severity:
            best = hit
    evidence = _mapping(best.evidence)
    return {
        "verdict": str(evidence.get("judgement_verdict")),
        "recommendation": str(evidence.get("judgement_recommendation") or ""),
        "decided_by": best.rule_id,
        "confidence": best.confidence,
        "rationale": best.rationale,
        "rules": [hit.rule_id for hit in judged],
        "details": [
            {
                "rule_id": hit.rule_id,
                "verdict": str(_mapping(hit.evidence).get("judgement_verdict")),
                "condition": _mapping(hit.evidence).get("condition"),
                "actual": _mapping(hit.evidence).get("actual"),
                "threshold": _mapping(hit.evidence).get("threshold"),
            }
            for hit in judged
        ],
    }


__all__ = [
    "ConfluenceRule",
    "EvidenceGapRule",
    "JudgementThresholds",
    "StandAsideRule",
    "VERDICT_EXECUTE",
    "VERDICT_HALF_SIZE",
    "VERDICT_SEVERITY",
    "VERDICT_STAND_ASIDE",
    "VERDICT_WAIT_CONFIRMATION",
    "VERDICT_WAIT_EVIDENCE",
    "VolatilitySizingRule",
    "VolumeConfirmationRule",
    "build_judgement_policy",
    "summarize_judgement",
]
