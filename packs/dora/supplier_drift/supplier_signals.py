"""Operational evidence for D39. Keep only the latest observation per metric."""
from business_sensors.core import DAY, Unavailable

COUNTS = ("departments", "applications", "spend_cents")
FLAGS = ("customer_facing", "fallback_available")


def natural(n):
    return type(n) is int and n >= 0


def normalize(event, policy):
    data = event.data
    workflow = data.get("workflow")
    if not isinstance(workflow, str) or not workflow.strip() or len(workflow) > 80:
        raise Unavailable("Expected a workflow ID")
    if event.type == policy["usage"]:
        metric = "users"
        before, after = data.get("previous_users"), data.get("current_users")
        delta = data.get("net_new")
        if not (natural(before) and natural(after) and type(delta) is int and after-before == delta):
            raise Unavailable("Inconsistent user counts")
        trigger = after >= policy["min_users"] and delta >= policy["user_increase"]
    else:
        metric = data.get("metric")
        before, after = data.get("before"), data.get("after")
        if metric in COUNTS and natural(before) and natural(after):
            trigger = after - before >= policy[metric + "_increase"]
        elif metric in FLAGS and type(before) is bool and type(after) is bool:
            trigger = before != after and after == (metric == "customer_facing")
        else:
            raise Unavailable("Unknown metric or invalid supplier observation")
    return workflow, metric, before, after, trigger


def remember(event, ctx, policy, limit):
    """Retain below-threshold context too. A newer recovery supersedes a loss."""
    workflow, metric, before, after, trigger = normalize(event, policy)
    cutoff = ctx.now - policy["days"] * DAY
    if event.occurred < cutoff:
        raise Unavailable("Signal outside the evidence window")
    history = ctx.memory.setdefault("signals", {})
    for key in list(history):
        values = history[key]
        history[key] = {k: v for k, v in values.items() if v["occurred"] >= cutoff}
        if not history[key]:
            del history[key]
    if workflow not in history and len(history) >= limit:
        raise Unavailable("Too many workflows in the evidence window")
    context = history.setdefault(workflow, {})
    prior = context.get(metric)
    if prior and event.occurred <= prior["occurred"]:
        if event.occurred == prior["occurred"] and (before, after) != (prior["before"], prior["after"]):
            raise Unavailable("Conflicting observation for the same metric and instant")
        return
    context[metric] = dict(event=event.id, occurred=event.occurred, before=before, after=after)
    if trigger:
        return workflow, metric, context
