"""Rule engine package for SuiAgent.

This module provides a flexible rule engine for validating data against
configurable rules. Rules can be defined in YAML files and support various
evaluation types including comparisons, date ranges, thresholds, regex
matching, and LLM-based judgments.

Example:
    from suiagent.rules import RuleEngine, RuleSet, RuleDefinition

    # Create engine
    engine = RuleEngine()

    # Load rules from directory
    await engine.load_rules("/path/to/rules")

    # Evaluate data
    result = await engine.evaluate("expense_rules", {
        "amount": 1500,
        "category": "travel",
    })

    if not result.passed:
        for failure in result.get_failed_rules():
            print(f"{failure.rule_name}: {failure.message}")
"""

from suiagent.rules.base import (
    CompositeCondition,
    LogicalOperator,
    Operator,
    RuleCondition,
    RuleDefinition,
    RuleEvaluator,
    RuleResult,
    RuleSet,
    RuleSetResult,
    RuleType,
    Severity,
    resolve_all_templates,
    resolve_template,
)
from suiagent.rules.engine import RuleEngine
from suiagent.rules.evaluator import (
    CompareEvaluator,
    ContainsAllEvaluator,
    CrossValidateEvaluator,
    DateDiffEvaluator,
    DateRangeEvaluator,
    EvaluatorRegistry,
    LLMJudgeEvaluator,
    RegexMatchEvaluator,
    ThresholdEvaluator,
)
from suiagent.rules.loader import (
    HotReloadingRuleLoader,
    RuleLoader,
    RuleValidator,
    RuleWatcher,
)

__all__ = [
    # Base classes
    "CompositeCondition",
    "LogicalOperator",
    "Operator",
    "RuleCondition",
    "RuleDefinition",
    "RuleEvaluator",
    "RuleResult",
    "RuleSet",
    "RuleSetResult",
    "RuleType",
    "Severity",
    # Template resolution
    "resolve_all_templates",
    "resolve_template",
    # Engine
    "RuleEngine",
    # Evaluators
    "CompareEvaluator",
    "ContainsAllEvaluator",
    "CrossValidateEvaluator",
    "DateDiffEvaluator",
    "DateRangeEvaluator",
    "EvaluatorRegistry",
    "LLMJudgeEvaluator",
    "RegexMatchEvaluator",
    "ThresholdEvaluator",
    # Loaders
    "HotReloadingRuleLoader",
    "RuleLoader",
    "RuleValidator",
    "RuleWatcher",
]
