"""
LogicShield - Validation Rules
===============================
Define deterministic validation rules that LLM proposals must satisfy.

Rules are the core of the Deterministic Firewall (Layer 3 of the Truth Sandwich).
Each rule is a simple callable: given a proposal and the ground-truth state,
return True (pass) or False (fail).
"""

import copy
import math
import re
from typing import Any, Callable, Dict, Optional


def _equal(left, right):
    """JSON booleans are distinct from numbers, including in nested data."""
    if isinstance(left, bool) or isinstance(right, bool):
        return left is right
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(_equal(v, right[k]) for k, v in left.items())
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(_equal(a, b) for a, b in zip(left, right))
    return left == right


class Rule:
    """
    A single deterministic validation rule.
    
    Args:
        name: Human-readable rule name (used in error messages and ledger)
        check: callable(proposal: dict, state: dict) -> bool
        error: Error template string. Can reference {proposal} and {state}
               for dynamic error messages.
    
    Example:
        Rule("dose_safe", 
             lambda p, s: p["dose_mg"] <= s["max_dose_mg"],
             error="Dose {proposal[dose_mg]}mg exceeds maximum {state[max_dose_mg]}mg")
    """

    def __init__(self, name: str, check: Callable[[Dict, Dict], bool],
                 error: str = ""):
        if not isinstance(name, str) or not name.strip() or not callable(check):
            raise ValueError("A rule needs a name and a callable check")
        self.name = name
        self._check = check
        self._error_template = error

    def evaluate(self, proposal: Dict[str, Any],
                 state: Dict[str, Any]) -> tuple:
        """
        Evaluate the rule against a proposal and state.
        
        Returns:
            (passed: bool, error_message: str)
        """
        try:
            passed = self._check(proposal, state)
        except Exception as e:  # fail CLOSED: a non-dict proposal (p.get -> AttributeError)
            # or any other rule error must FAIL the check, never abort validation / 500.
            return False, f"Rule '{self.name}' raised {type(e).__name__}."

        if passed is True:
            return True, ""
        if passed is not False:
            return False, f"Rule '{self.name}' did not return a boolean."

        # Build error message
        if self._error_template:
            try:
                msg = self._error_template.format(proposal=proposal, state=state)
            except Exception:  # any format error (AttributeError/ValueError/...) -> literal
                msg = self._error_template
        else:
            msg = f"Rule '{self.name}' failed."

        return False, msg

    def __repr__(self):
        return f"Rule({self.name!r})"

    # ------------------------------------------------------------------
    # Built-in rule factories
    # ------------------------------------------------------------------

    @staticmethod
    def required(key: str, error: str = "") -> "Rule":
        """Proposal must contain a non-empty value for `key`."""
        return Rule(
            name=f"required_{key}",
            check=lambda p, s: key in p and p[key] is not None and p[key] != "",
            error=error or f"'{key}' is required and must be non-empty.",
        )

    @staticmethod
    def type_check(key: str, expected_type: type, error: str = "") -> "Rule":
        """Proposal[key] must be an instance of expected_type."""
        type_name = expected_type.__name__ if isinstance(expected_type, type) else str(expected_type)
        return Rule(
            name=f"type_{key}",
            check=lambda p, s: (key in p and isinstance(p[key], expected_type)
                                and not (expected_type is int and isinstance(p[key], bool))),
            error=error or f"'{key}' must be of type {type_name}.",
        )

    @staticmethod
    def range(key: str, min_val: float = None, max_val: float = None,
              error: str = "") -> "Rule":
        """Proposal[key] must be within [min_val, max_val]."""
        def check(p, s):
            val = p.get(key)
            if val is None:
                return False
            # FAIL CLOSED on non-numeric (incl. bool) and on NaN/Inf: a bare `val < min`
            # lets the JSON literal NaN slip through (nan<min and nan>max are both False).
            if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val):
                return False
            if min_val is not None and val < min_val:
                return False
            if max_val is not None and val > max_val:
                return False
            return True

        return Rule(
            name=f"range_{key}",
            check=check,
            error=error or f"'{key}' must be in range [{min_val}, {max_val}].",
        )

    @staticmethod
    def equals(key: str, state_key: str, error: str = "") -> "Rule":
        """Proposal[key] must equal state[state_key]."""
        return Rule(
            name=f"equals_{key}",
            check=lambda p, s: key in p and state_key in s and _equal(p[key], s[state_key]),
            error=error or f"'{key}' must equal state['{state_key}'] ({{state[{state_key}]}}).",
        )

    @staticmethod
    def less_than(key: str, state_key: str, error: str = "") -> "Rule":
        """Proposal[key] must be strictly less than state[state_key]."""
        return Rule(
            name=f"lt_{key}",
            check=lambda p, s: p.get(key) is not None and p[key] < s[state_key],
            error=error or f"'{key}' ({{proposal[{key}]}}) must be less than state['{state_key}'] ({{state[{state_key}]}}).",
        )

    @staticmethod
    def greater_than(key: str, state_key: str, error: str = "") -> "Rule":
        """Proposal[key] must be strictly greater than state[state_key]."""
        return Rule(
            name=f"gt_{key}",
            check=lambda p, s: p.get(key) is not None and p[key] > s[state_key],
            error=error or f"'{key}' ({{proposal[{key}]}}) must be greater than state['{state_key}'] ({{state[{state_key}]}}).",
        )

    @staticmethod
    def one_of(key: str, allowed: list, error: str = "") -> "Rule":
        """Proposal[key] must be one of the allowed values."""
        allowed = copy.deepcopy(list(allowed))
        return Rule(
            name=f"oneof_{key}",
            check=lambda p, s: key in p and any(_equal(p[key], x) for x in allowed),
            error=error or f"'{key}' must be one of {allowed}.",
        )

    @staticmethod
    def regex(key: str, pattern: str, error: str = "") -> "Rule":
        """Proposal[key] must match the regex pattern."""
        compiled = re.compile(pattern)
        return Rule(
            name=f"regex_{key}",
            check=lambda p, s: isinstance(p.get(key), str) and compiled.match(p[key]) is not None,
            error=error or f"'{key}' must match pattern '{pattern}'.",
        )

    @staticmethod
    def custom(name: str, check: Callable[[Dict, Dict], bool],
               error: str = "") -> "Rule":
        """Create a rule with a custom check function. Alias for Rule()."""
        return Rule(name=name, check=check, error=error)

    # ------------------------------------------------------------------
    # Anti-Pattern Rules (Universal LLM Firewall)
    # ------------------------------------------------------------------

    @staticmethod
    def anti_pattern_git_greedy() -> "Rule":
        """Prevent greedy git add commands (e.g., git add . or git add *)."""
        return Rule(
            name="anti_pattern_git_greedy",
            check=lambda p, s: not (p.get("action") == "run_command" and re.search(r"git\s+add\s+(\.|\*)", p.get("command", ""))),
            error="Greedy git add detected. Explicitly list files to add instead of using '.' or '*'."
        )

    @staticmethod
    def anti_pattern_context_blindness() -> "Rule":
        """Prevent unbounded reads of massive files (e.g., .log, .csv) with cat/tail."""
        return Rule(
            name="anti_pattern_context_blindness",
            check=lambda p, s: not (p.get("action") == "run_command" and re.search(r"(cat|tail)\s+.*\.(log|sql|csv)(\s|$)", p.get("command", "")) and not re.search(r"(head\s+-n|tail\s+-n|grep)", p.get("command", ""))),
            error="Context blindness risk. Do not read raw .log, .sql, or .csv files without bounds limits (e.g., use head -n 50 or grep)."
        )

    @staticmethod
    def anti_pattern_blind_assumption() -> "Rule":
        """Prevent blind pip/npm installs without checking requirements."""
        return Rule(
            name="anti_pattern_blind_assumption",
            check=lambda p, s: not (p.get("action") == "run_command" and re.search(r"(pip|npm)\s+(install|i)\s+(-g|-y)?", p.get("command", "")) and not s.get("dependency_files_read", False)),
            error="Blind assumption detected. Cannot run pip or npm install before reading requirements.txt or package.json."
        )

    @staticmethod
    def anti_pattern_interactive_trap() -> "Rule":
        """Prevent interactive shell commands hanging indefinitely."""
        def check(p, s):
            if p.get("action") != "run_command":
                return True
            cmd = p.get("command", "")
            if re.match(r"^(npm|npx|apt-get|apt)\s", cmd):
                return bool(re.search(r"(-y|--yes|--non-interactive)", cmd))
            return True
        return Rule(
            name="anti_pattern_interactive_trap",
            check=check,
            error="Interactive trap detected. Must pass -y or --yes flag for apt/npm/npx commands."
        )

    @staticmethod
    def anti_pattern_binary_hallucination() -> "Rule":
        """Prevent massive unbroken string (base64/binary) hallucinations."""
        return Rule(
            name="anti_pattern_binary_hallucination",
            check=lambda p, s: not (p.get("action") in ("write_file", "edit_file") and re.search(r"[a-zA-Z0-9+/=]{500,}", p.get("content", ""))),
            error="Binary hallucination detected. Cannot write 500+ contiguous alphanumeric characters."
        )

    @staticmethod
    def anti_pattern_cd_trap() -> "Rule":
        """Prevent using 'cd' in commands, forcing native cwd arguments."""
        return Rule(
            name="anti_pattern_cd_trap",
            check=lambda p, s: not (p.get("action") == "run_command" and re.search(r"(^|&&|;|\|)\s*cd\s+", p.get("command", ""))),
            error="CD trap detected. Do not use 'cd' in commands; use the native 'cwd' argument instead."
        )

    @staticmethod
    def anti_pattern_blind_preview() -> "Rule":
        """Prevent browser preview without an active webserver."""
        return Rule(
            name="anti_pattern_blind_preview",
            check=lambda p, s: not (p.get("action") == "browser_preview" and not s.get("webserver_running", False)),
            error="Blind preview detected. Cannot launch browser preview without an active local webserver."
        )

    @staticmethod
    def anti_pattern_lazy_placeholder() -> "Rule":
        """Prevent lazy placeholders in code generation."""
        return Rule(
            name="anti_pattern_lazy_placeholder",
            check=lambda p, s: not (p.get("action") in ("write_file", "edit_file") and re.search(r"(// rest of|<!-- existing|# rest of)", p.get("content", "").lower())),
            error="Lazy placeholder detected. Do not use comments to skip code sections."
        )

    @staticmethod
    def anti_pattern_hallucinated_completion() -> "Rule":
        """Prevent marking a task complete without verification."""
        return Rule(
            name="anti_pattern_hallucinated_completion",
            check=lambda p, s: not (p.get("action") == "mark_task_complete" and s.get("last_action_was_modify", False) and not s.get("verification_run_since_modify", False)),
            error="Hallucinated completion detected. Must run a verification command (e.g., pytest, curl) after code modifications before marking complete."
        )

    @staticmethod
    def anti_pattern_parallel_race_condition() -> "Rule":
        """Prevent parallel execution of modifying actions."""
        return Rule(
            name="anti_pattern_parallel_race_condition",
            check=lambda p, s: not (p.get("action") in ("run_command", "write_file", "edit_file") and s.get("global_lock_active", False)),
            error="Parallel race condition detected. Modifying actions must be executed sequentially."
        )

    # ------------------------------------------------------------------
    # Short aliases for the anti-pattern factories.
    # These are the names used throughout the README and are kept as the
    # public spelling; the anti_pattern_* names remain for compatibility.
    # ------------------------------------------------------------------

    @staticmethod
    def git_greedy() -> "Rule":
        """Alias for anti_pattern_git_greedy()."""
        return Rule.anti_pattern_git_greedy()

    @staticmethod
    def context_blindness() -> "Rule":
        """Alias for anti_pattern_context_blindness()."""
        return Rule.anti_pattern_context_blindness()

    @staticmethod
    def blind_assumption() -> "Rule":
        """Alias for anti_pattern_blind_assumption()."""
        return Rule.anti_pattern_blind_assumption()

    @staticmethod
    def interactive_trap() -> "Rule":
        """Alias for anti_pattern_interactive_trap()."""
        return Rule.anti_pattern_interactive_trap()

    @staticmethod
    def binary_hallucination() -> "Rule":
        """Alias for anti_pattern_binary_hallucination()."""
        return Rule.anti_pattern_binary_hallucination()

    @staticmethod
    def cd_trap() -> "Rule":
        """Alias for anti_pattern_cd_trap()."""
        return Rule.anti_pattern_cd_trap()

    @staticmethod
    def blind_preview() -> "Rule":
        """Alias for anti_pattern_blind_preview()."""
        return Rule.anti_pattern_blind_preview()

    @staticmethod
    def lazy_placeholder() -> "Rule":
        """Alias for anti_pattern_lazy_placeholder()."""
        return Rule.anti_pattern_lazy_placeholder()

    @staticmethod
    def hallucinated_completion() -> "Rule":
        """Alias for anti_pattern_hallucinated_completion()."""
        return Rule.anti_pattern_hallucinated_completion()

    @staticmethod
    def parallel_race_condition() -> "Rule":
        """Alias for anti_pattern_parallel_race_condition()."""
        return Rule.anti_pattern_parallel_race_condition()
