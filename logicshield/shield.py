"""
LogicShield - The Truth Sandwich
=================================
Deterministic validation firewall for LLM outputs.

Validates AI-generated proposals against ground-truth state using
deterministic rules. Callers must enforce the returned verdict.

Zero dependencies. Pure Python. Works with any LLM, any domain.

Copyright (c) 2026 Mattijs Moens. All rights reserved.
Licensed under the Business Source License 1.1.
"""

import copy
import logging
from typing import Any, Dict, List

from .rules import Rule
from .result import RuleResult, ValidationResult
from .ledger import compute_state_hash

logger = logging.getLogger(__name__)


# ===================================================================
# FROZEN NAMESPACE (Immutability Enforcement)
# ===================================================================
class FrozenNamespace(type):
    """
    Metaclass that prevents modification of class attributes.
    Guards public attributes against ordinary reassignment.
    """
    def __setattr__(cls, key, value):
        if key.startswith("_"):
            super().__setattr__(key, value)
            return
        raise TypeError(
            f"LOGICSHIELD VIOLATION: Cannot modify frozen attribute '{key}'"
        )

    def __delattr__(cls, key):
        raise TypeError(
            f"LOGICSHIELD VIOLATION: Cannot delete frozen attribute '{key}'"
        )


# ===================================================================
# IMMUTABLE STATE WRAPPER
# ===================================================================
class ImmutableState:
    """
    Independent snapshot of a nested state dictionary.

    Public accessors return copies so changes to a nested list or dict
    cannot rewrite the snapshot. Use plain data and trusted rule code.
    """

    def __init__(self, state: Dict[str, Any]):
        import types
        snapshot = copy.deepcopy(dict(state))
        object.__setattr__(self, "_data", types.MappingProxyType(snapshot))
        object.__setattr__(self, "_hash", compute_state_hash(snapshot))

    def __getitem__(self, key):
        return copy.deepcopy(self._data[key])

    def __contains__(self, key):
        return key in self._data

    def get(self, key, default=None):
        return self[key] if key in self._data else default

    def keys(self):
        return self._data.keys()

    def values(self):
        return self.to_dict().values()

    def items(self):
        return self.to_dict().items()

    def __setattr__(self, key, value):
        raise TypeError("ImmutableState cannot be modified.")

    def __setitem__(self, key, value):
        raise TypeError("ImmutableState cannot be modified.")

    def __delattr__(self, key):
        raise TypeError("ImmutableState cannot be modified.")

    def __delitem__(self, key):
        raise TypeError("ImmutableState cannot be modified.")

    def to_dict(self) -> dict:
        """Return a copy of the state data as a dict."""
        return copy.deepcopy(dict(self._data))

    @property
    def hash(self) -> str:
        return self._hash

    def __repr__(self):
        return f"ImmutableState({self._data})"


# ===================================================================
# THE LOGIC SHIELD
# ===================================================================
class LogicShield(metaclass=FrozenNamespace):
    """
    Deterministic validation firewall for LLM outputs.
    
    Takes a proposal (from any source) and validates it against
    ground-truth state using deterministic rules. Returns a clear
    pass/fail verdict with detailed error messages.
    
    Usage:
        shield = LogicShield(rules=[
            Rule("dose_safe", lambda p, s: p["dose_mg"] <= s["max_dose_mg"],
                 error="Dose exceeds maximum"),
            Rule.required("reason"),
        ])
        
        result = shield.validate(
            proposal={"dose_mg": 50, "reason": "Standard dose"},
            state={"max_dose_mg": 100},
        )
        
        result.valid    # True
        result.errors   # []
    """

    def __init__(self, rules: List[Rule], *, policy_version: str = "unversioned"):
        """
        Args:
            rules: List of Rule objects defining the Deterministic Firewall.
        """
        self._rules = tuple(copy.copy(rule) for rule in rules)
        if not self._rules or not all(isinstance(rule, Rule) for rule in self._rules):
            raise ValueError("Supply at least one Rule")
        if not isinstance(policy_version, str) or not policy_version.strip():
            raise ValueError("policy_version must be a non-empty label")
        self._policy_version = policy_version

    def validate(self, proposal: Dict[str, Any],
                 state: Dict[str, Any]) -> ValidationResult:
        """
        Validate a proposal against all rules using the ground-truth state.
        
        This is the Deterministic Firewall. Given a proposal (from any
        LLM, user input, API, etc.) and the ground-truth state, every
        rule is evaluated. The proposal passes only if ALL rules pass.
        
        Args:
            proposal: The AI-generated proposal (dict)
            state: The ground-truth state (dict)
            
        Returns:
            ValidationResult with .valid, .errors, .rule_results,
            .feedback_vector, .state_hash, .signature
        """
        if not isinstance(proposal, dict) or not isinstance(state, (dict, ImmutableState)):
            return ValidationResult(valid=False, proposal={}, policy_version=self._policy_version,
                                    errors=["Expected a proposal and state in dictionary form."])
        try:
            frozen = state if isinstance(state, ImmutableState) else ImmutableState(state)
            anchored = copy.deepcopy(proposal)
            # Check that the input can be captured in the decision record.
            compute_state_hash(anchored)
        except (ValueError, TypeError, RecursionError, OverflowError):
            return ValidationResult(valid=False, proposal={}, policy_version=self._policy_version,
                                    errors=["The input could not be recorded."])
        rule_results = []
        errors = []

        for rule in self._rules:
            # A custom check can mutate its own arguments. Neither the next
            # check nor the returned evidence may observe that mutation.
            passed, error = rule.evaluate(copy.deepcopy(anchored), frozen.to_dict())
            rule_results.append(RuleResult(
                name=rule.name,
                passed=passed,
                error=error,
            ))
            if not passed:
                errors.append(error)

        return ValidationResult(
            valid=len(errors) == 0,
            proposal=anchored,
            policy_version=self._policy_version,
            rule_results=rule_results,
            errors=errors,
            state_hash=frozen.hash,
        )

    @property
    def rules(self) -> List[Rule]:
        """Return the list of rules (read-only copy)."""
        return [copy.copy(rule) for rule in self._rules]

    def __repr__(self):
        return f"LogicShield(rules={len(self._rules)})"
