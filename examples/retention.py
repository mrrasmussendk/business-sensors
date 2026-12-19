"""A small sensor program. Ticket events supply context without waking the model."""
from business_sensors import Finding, Unavailable, sensor


@sensor("retention", "usage.changed", version="1", daily_calls=10)
def retention(event, ctx):
    drop = event.data.get("drop_percent")
    if type(drop) is not int or not 0 <= drop <= 100:
        raise Unavailable("invalid usage decline")
    if drop < 40:
        return
    tickets = ctx.history("ticket.opened", days=30, limit=5)
    if not tickets:
        raise Unavailable("no recent support evidence")
    notes = [t.data.get("text") for t in tickets]
    if not all(isinstance(n,str) and n.strip() for n in notes):
        raise Unavailable("invalid ticket text")
    if ctx.memory.get("last") == [t.id for t in tickets]:
        return
    answer = ctx.investigate(
        'Assess retention risk from the support notes. Return {"risk":"none|high|critical|uncertain"}. '
        'A planned absence is none. An explicit cancellation request is critical.',
        {"notes":notes})
    risk = answer.get("risk")
    if risk not in ("none","high","critical"):
        raise Unavailable("uncertain assessment")
    if risk == "none":
        ctx.memory["last"] = [t.id for t in tickets]
        return
    ctx.memory.pop("last",None)
    return Finding("churn", 3 if risk=="critical" else 2,
                   f"Review retention risk. Usage down {drop}%. Latest ticket {tickets[0].id}.")


@sensor("adoption", "usage.changed")
def adoption(event, ctx):
    """A second independent subscriber that needs no model."""
    if event.data.get("drop_percent") == 100:
        return Finding("inactive", 1, "Usage stopped entirely.")
