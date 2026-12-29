"""
LogicShield - Verification Ledger
==================================
Reproducible, unkeyed fingerprints for JSON decision inputs.
They do not authenticate a caller, a rule implementation or a time.
"""

import hashlib
import json
from typing import Any, Dict


def compute_state_hash(state: Dict[str, Any]) -> str:
    """Compute SHA-256 hash of the state."""
    serialized = json.dumps(state, sort_keys=True, default=str, allow_nan=False)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def compute_signature(state_hash: str, proposal: Dict[str, Any]) -> str:
    """
    Compute verification signature: SHA-256(state_hash + proposal_json).
    
    Compatibility fingerprint of inputs only. Anyone can recompute it.
    """
    proposal_json = json.dumps(proposal, sort_keys=True, default=str, allow_nan=False)
    combined = f"{state_hash}:{proposal_json}"
    return hashlib.sha256(combined.encode("utf-8")).hexdigest()
