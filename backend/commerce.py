"""Alexa in-skill purchase directives and non-authoritative response handling.

Tokens identify the action, not the user or an authorization grant. Always
recheck Amazon's customer entitlement before enabling paid features.
"""

import re


_TOKENS = {"Buy": "waste-settings-buy-v1", "Cancel": "waste-settings-cancel-v1"}
_RESULTS = {"ACCEPTED", "PENDING_PURCHASE", "DECLINED", "ALREADY_PURCHASED", "ERROR"}
_CONTINUE = "You can continue in your settings."


def _product_id(value):
    if not isinstance(value, str) or re.fullmatch(r"amzn1\.adg\.product\.[A-Za-z0-9-]+", value) is None:
        raise ValueError("in-skill product is not configured")
    return value


def directive(action: str, product_id: str) -> dict:
    """Build a request for an explicitly selected action and configured product."""
    if action not in _TOKENS:
        raise ValueError("unsupported commerce action")
    return {
        "type": "Connections.SendRequest",
        "name": action,
        "payload": {"InSkillProduct": {"productId": _product_id(product_id)}},
        "token": _TOKENS[action],
    }


def valid_response(request: dict, product_id: str) -> bool:
    """Check callback shape and correlation; this does not prove entitlement."""
    try:
        configured = _product_id(product_id)
        if not isinstance(request, dict) or request.get("type") != "Connections.Response":
            return False
        action = request.get("name")
        if action not in _TOKENS or request.get("token") != _TOKENS[action]:
            return False
        status, payload = request.get("status"), request.get("payload")
        if not isinstance(status, dict) or status.get("code") != "200" or not isinstance(payload, dict):
            return False
        if payload.get("productId") != configured or payload.get("purchaseResult") not in _RESULTS:
            return False
    except (TypeError, ValueError):
        return False
    return True


def response_outcome(request: dict, product_id: str) -> str:
    """Return safe continuation text; the callback never proves entitlement."""
    # Alexa has already described the purchase result. For pending or error,
    # Amazon asks skills to resume without repeating those states.
    return _CONTINUE
