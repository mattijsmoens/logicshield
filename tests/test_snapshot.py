"""Policy, proposal and rule isolation on ordinary nested JSON data."""
import pytest

from logicshield import (
    ImmutableState, LogicShield, Rule, compute_signature, compute_state_hash,
)


def test_nested_state_and_views_are_independent():
    source = {"options": {"labels": ["morning"]}}
    state = ImmutableState(source)
    source["options"]["labels"].append("evening")
    for value in (state["options"], state.get("options"), next(iter(state.values())),
                  next(iter(state.items()))[1], state.to_dict()["options"]):
        value["labels"].clear()
    assert state.to_dict() == {"options": {"labels": ["morning"]}}
    assert state.hash == compute_state_hash(state.to_dict())
    with pytest.raises(TypeError):
        del state._data


def test_a_mutating_rule_cannot_rewrite_another_rules_inputs():
    proposal = {"item": {"count": 2}}
    state = {"limits": [1]}

    def edit(p, s):
        p["item"]["count"] = 0
        s["limits"].append(100)
        return True

    shield = LogicShield([
        Rule("edit", edit),
        Rule("limit", lambda p, s: p["item"]["count"] <= max(s["limits"])),
    ], policy_version="inventory-4")
    result = shield.validate(proposal, state)
    assert not result.valid and result.failed_rules[0].name == "limit"
    assert proposal["item"]["count"] == 2 and state["limits"] == [1]
    proposal["item"]["count"] = 99
    state["limits"].clear()
    assert result.proposal["item"]["count"] == 2
    assert result.state_hash == compute_state_hash({"limits": [1]})
    assert result.signature == compute_signature(result.state_hash, result.proposal)
    assert result.policy_version == "inventory-4"
    assert result.matches_record()


@pytest.mark.parametrize("field", ["verdict", "rule", "time", "version", "proposal", "errors"])
def test_decision_record_detects_later_edits(field):
    result = LogicShield([Rule.required("count")]).validate({"count": 2}, {})
    assert result.matches_record()
    if field == "verdict":
        result.valid = False
    elif field == "rule":
        result.rule_results[0].passed = False
    elif field == "time":
        result.checked_at = "changed"
    elif field == "version":
        result.policy_version = "changed"
    elif field == "proposal":
        result.proposal["count"] = 1
    else:
        result.errors.append("changed")
    assert not result.matches_record()


def test_rule_configuration_snapshots_and_strict_values():
    allowed = [1]
    rule = Rule.one_of("count", allowed)
    shield = LogicShield([rule])
    rule.name = "changed"
    allowed.append(2)
    shield.rules[0].name = "changed again"
    assert not shield.validate({"count": 2}, {}).valid
    assert not shield.validate({"count": True}, {}).valid
    result = shield.validate({"count": 1}, {})
    assert result.valid and result.rule_results[0].name == "oneof_count"


def test_missing_values_are_not_equal_and_truthy_text_is_not_approval():
    same = LogicShield([Rule.equals("quantity", "expected")])
    assert not same.validate({}, {}).valid
    assert not same.validate({"quantity": [False]}, {"expected": [0]}).valid
    assert not same.validate({"quantity": float("inf")}, {}).valid
    assert not LogicShield([Rule.type_check("quantity", int)]).validate({"quantity": True}, {}).valid
    assert not LogicShield([Rule("check", lambda p, s: "false")]).validate({}, {}).valid
    assert not LogicShield([Rule.required("quantity")]).validate([], {}).valid
    with pytest.raises(ValueError):
        LogicShield([])
