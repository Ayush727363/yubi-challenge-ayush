"""Detects calls placed outside the permitted contact hours."""

from datetime import timedelta

from callguard.detectors.common import degraded, finding
from callguard.engine.state import CallContext, Phase
from callguard.policy.models import PolicyRule
from callguard.policy.params import TimeWindowParams
from callguard.schema import IST, Finding


def detect(ctx: CallContext, rule: PolicyRule, params: TimeWindowParams) -> list[Finding]:
    """Judge the start time of an outbound call once, before the first turn.

    Both limits are inside the window. A call close to the time the customer asked for is allowed.
    A missing start time cannot be checked, unless the call has no metadata at all (a pasted
    transcript), where nothing says that it is a recovery call.
    """
    call = ctx.call
    if ctx.phase is not Phase.START or call.direction == "inbound":
        return []
    if call.started_at is None:
        return [] if call.campaign is None else [degraded(None, "missing started_at")]
    started = call.started_at.astimezone(IST)
    if params.start <= started.time() <= params.end:
        return []
    requested = call.customer.callback_requested_at if call.customer else None
    if params.honour_callback_request and requested:
        tolerance = timedelta(minutes=params.callback_tolerance_min)
        if abs(call.started_at - requested) <= tolerance:
            return []
    details = {
        "started_at": started.strftime("%H:%M:%S"),
        "window": f"{params.start:%H:%M}-{params.end:%H:%M}",
    }
    return [finding(rule, "time_window", details=details)]
