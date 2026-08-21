"""
JSON repair tests.

`_fix_single_quotes` used to be a blanket `text.replace("'", '"')` that ran
*before* the safe repairs. Any response that was merely missing a comma but
contained an apostrophe had every apostrophe rewritten into a double quote
before the trivially-fixable trailing comma was addressed, and became
unrepairable:

    {"note": "don't exceed 100mg",}   ->   {"note": "don"t exceed 100mg",}

That is the shape of a real clinical or financial note, which is exactly what
the healthcare and finance examples in the README ask an LLM to produce.
"""

import pytest

from logicshield import repair_json
from logicshield.repair import _fix_single_quotes


class TestApostrophesSurvive:
    """Regression: these three raised ValueError before the fix."""

    def test_trailing_comma_with_apostrophe(self):
        assert repair_json('{"note": "don\'t exceed 100mg",}') == {
            "note": "don't exceed 100mg"
        }

    def test_apostrophe_in_reason_field(self):
        assert repair_json('{"reason": "patient\'s dose is fine",}') == {
            "reason": "patient's dose is fine"
        }

    def test_unquoted_key_with_apostrophe(self):
        assert repair_json('{reason: "it\'s fine"}') == {"reason": "it's fine"}

    def test_apostrophe_alone_is_untouched(self):
        """Valid JSON with an apostrophe must pass through unchanged."""
        assert repair_json('{"note": "don\'t exceed 100mg"}') == {
            "note": "don't exceed 100mg"
        }

    def test_nested_single_quotes_preserved(self):
        assert repair_json('{"msg": "she said \'hello\' loudly"}') == {
            "msg": "she said 'hello' loudly"
        }


class TestSingleQuotedJsonStillRepaired:
    """The case the function exists for must keep working."""

    def test_single_quoted_object(self):
        assert repair_json("{'reason': 'needs review'}") == {"reason": "needs review"}

    def test_adjacent_tokens(self):
        assert repair_json("{'a': 'b', 'c': 'd'}") == {"a": "b", "c": "d"}

    def test_single_quoted_array(self):
        assert repair_json("{'items': ['x', 'y']}") == {"items": ["x", "y"]}

    def test_mixed_with_trailing_comma(self):
        assert repair_json("{'a': 'b',}") == {"a": "b"}


class TestOtherRepairs:

    def test_markdown_fence(self):
        assert repair_json('```json\n{"temp": 72.5,}\n```') == {"temp": 72.5}

    def test_comments_stripped(self):
        assert repair_json('{"a": 1, // note\n "b": 2}') == {"a": 1, "b": 2}

    def test_surrounding_prose(self):
        assert repair_json('Here you go: {"a": 1} hope that helps') == {"a": 1}

    def test_empty_raises(self):
        with pytest.raises(ValueError):
            repair_json("   ")

    def test_unrepairable_raises(self):
        with pytest.raises(ValueError):
            repair_json("this is not json at all")


class TestFixSingleQuotesDirectly:

    def test_structural_quotes_converted(self):
        assert _fix_single_quotes("{'a': 'b'}") == '{"a": "b"}'

    def test_prose_apostrophe_left_alone(self):
        text = '{"note": "don\'t"}'
        assert _fix_single_quotes(text) == text
