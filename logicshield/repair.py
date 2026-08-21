"""
LogicShield - JSON Structure Repair Module
==========================================
Deterministic repair of malformed JSON from LLM responses.

LLMs frequently produce syntactically broken JSON (trailing commas,
unquoted keys, markdown fences, single quotes). This module repairs
common failures without altering semantic meaning.
"""

import json
import re
import logging

logger = logging.getLogger(__name__)


def repair_json(raw: str) -> dict:
    """
    Attempt to parse and repair malformed JSON from an LLM response.
    
    Repair steps (applied in order, least destructive first):
        1. Strip markdown code fences
        2. Extract JSON object from surrounding text
        3. Try standard json.loads
        4. Fix trailing commas
        5. Fix unquoted keys
        6. Strip comments
        7. Fix single quotes -> double quotes (last resort)

    Ordering matters. Single-quote conversion used to run first, which meant a
    response that was merely missing a comma but contained an apostrophe -
    `{"note": "don't exceed 100mg",}` - had every apostrophe rewritten into a
    double quote before the trivially-fixable trailing comma was ever
    addressed, and became unrepairable. The safe, targeted repairs now run
    first and quote conversion is only reached if they were not enough.

    Args:
        raw: Raw string response from an LLM

    Returns:
        Parsed dict

    Raises:
        ValueError: If JSON cannot be repaired
    """
    if not raw or not raw.strip():
        raise ValueError("Empty response from LLM.")

    text = raw.strip()

    # Step 1: Strip markdown code fences
    text = _strip_code_fences(text)

    # Step 2: Extract JSON object from surrounding text
    text = _extract_json_object(text)

    # Steps 3-7: try after each repair, cheapest and safest first.
    repaired = text
    for transform in (None,
                      _fix_trailing_commas,
                      _fix_unquoted_keys,
                      _strip_comments,
                      _fix_single_quotes):
        if transform is not None:
            repaired = transform(repaired)
        try:
            return json.loads(repaired)
        except json.JSONDecodeError as e:
            last_error = e

    # Final attempt: quote conversion may itself have introduced a trailing
    # comma or unquoted key situation worth re-running.
    repaired = _fix_trailing_commas(_fix_unquoted_keys(repaired))
    try:
        return json.loads(repaired)
    except json.JSONDecodeError as e:
        raise ValueError(
            f"Could not parse or repair JSON from LLM response. "
            f"Error: {e}. Raw response (first 200 chars): {raw[:200]}"
        )


def _strip_code_fences(text: str) -> str:
    """Remove ```json ... ``` or ``` ... ``` wrappers."""
    # Match ```json\n...\n``` or ```\n...\n```
    m = re.search(r"```(?:json)?\s*\n?(.*?)\n?\s*```", text, re.DOTALL)
    if m:
        return m.group(1).strip()
    return text


def _extract_json_object(text: str) -> str:
    """Extract the first JSON object {...} from surrounding text."""
    # Find first { and last }
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        return text[start:end + 1]
    return text


# A single-quoted run that sits in JSON *structural* position: preceded by
# one of { [ , : and followed by one of : , } ]. Apostrophes inside prose
# ("don't") are not in structural position and are therefore left alone.
_SQ_STRUCTURAL = re.compile(
    r"(?P<pre>[{\[,:]\s*)'(?P<val>[^'\"]*)'(?P<post>\s*[:,}\]])"
)


def _fix_single_quotes(text: str) -> str:
    """Convert single-quoted JSON tokens to double-quoted ones.

    This used to be a blanket `text.replace("'", '"')`, which corrupted any
    apostrophe in ordinary prose: `"patient's dose"` became `"patient"s dose"`,
    turning a repairable response into an unparseable one. Conversion is now
    restricted to quotes in JSON structural position.

    Runs to a fixed point because adjacent tokens (`{'a': 'b'}`) share the
    delimiters that bound each match.
    """
    previous = None
    current = text
    # Bounded so a pathological input cannot spin here.
    for _ in range(20):
        if current == previous:
            break
        previous = current
        current = _SQ_STRUCTURAL.sub(
            lambda m: f'{m.group("pre")}"{m.group("val")}"{m.group("post")}',
            current,
        )
    return current


def _fix_trailing_commas(text: str) -> str:
    """Remove trailing commas before } or ]."""
    return re.sub(r",\s*([}\]])", r"\1", text)


def _fix_unquoted_keys(text: str) -> str:
    """Quote unquoted keys: {key: value} -> {"key": value}."""
    return re.sub(r"(?<=[{,])\s*(\w+)\s*:", r' "\1":', text)


def _strip_comments(text: str) -> str:
    """Remove // inline comments and # comments."""
    lines = text.split("\n")
    cleaned = []
    for line in lines:
        # Remove // comments (but not inside strings -- best effort)
        line = re.sub(r'//.*$', '', line)
        line = re.sub(r'#.*$', '', line)
        cleaned.append(line)
    return "\n".join(cleaned)
