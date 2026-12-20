"""Advisory recurring-incident screen for one service with stable baselines."""
import re
from calendar import monthrange
from dataclasses import dataclass
from datetime import datetime, timezone

from business_sensors.core import Finding, Unavailable, sensor

EU = frozenset("AT BE BG HR CY CZ DE DK EE ES FI FR GR HU IE IT LT LU LV MT NL PL PT RO SE SI SK".split())
BASE = ("clients", "counterparts", "daily_transactions", "daily_value_cents")
FLAGS = ("critical_service", "supports_cif", "relevant_party", "reputation",
         "adverse_data_impact", "access_9_5_b", "likely_over_100k", "major")


@dataclass(frozen=True)
class Review(Finding):
    details: dict


def cutoff(now, months):
    date = datetime.fromtimestamp(now, timezone.utc)
    year, month = divmod(date.year * 12 + date.month - 1 - months, 12)
    day = min(date.day, monthrange(year, month + 1)[1])
    return int(date.replace(year=year, month=month + 1, day=day).timestamp())


def require(condition, reason):
    if not condition:
        raise Unavailable(reason)


def number(value):
    return type(value) is int and value >= 0


HEX_BASE = 16
BITMAP_DIGITS = 2_500_000


def distinct_clients(data):
    """Use one stable tenant-local ordinal dictionary across a whole review."""
    if all("client_bitmap" not in d for d in data):
        return len({item for d in data for item in d["clients"]})
    union = 0
    namespace = data[0].get("client_index")
    require(isinstance(namespace, str) and namespace.strip(), "Missing client index")
    for d in data:
        require(d.get("client_index") == namespace and "clients" not in d, "Mixed client indexes")
        bits = d.get("client_bitmap")
        require(isinstance(bits, str) and len(bits) <= BITMAP_DIGITS
                and re.fullmatch("[0-9a-fA-F]+", bits), "Invalid client bitmap")
        union |= int(bits, HEX_BASE)
    return union.bit_count()


def validate(row):
    d = row.data
    require(all(type(d.get(k)) is bool for k in FLAGS), "Missing incident assessment flags")
    require(isinstance(d.get("note"), str) and 0 < len(d["note"].strip())
            and len(d["note"]) <= 2000, "Invalid cause evidence")
    fields = ("counterparts", "states") if "client_bitmap" in d else ("clients", "counterparts", "states")
    for k in fields:
        require(isinstance(d.get(k), list) and all(isinstance(s, str) and s.strip()
                for s in d[k]), f"Invalid {k}")
    require(set(d["states"]) <= EU, "Expected affected EU member states")
    require(isinstance(d.get("transactions"), dict) and all(
        k.strip() and number(v) for k, v in d["transactions"].items()), "Invalid transactions")
    require(all(number(d.get(k)) for k in ("duration", "downtime", "cost_cents"))
            and d["downtime"] <= d["duration"], "Invalid time or cost")


def evaluate(rows, base, t):
    """Pure Article 8(1) screen. No model output enters the impact arithmetic."""
    data = [r.data for r in rows]

    def count(key):
        return len({item for d in data for item in d[key]})

    def flag(key):
        return any(d[key] for d in data)

    transactions = {}
    for d in data:
        for key, amount in d["transactions"].items():
            require(transactions.setdefault(key, amount) == amount, "Conflicting transaction values")
    clients, counterparts = distinct_clients(data), count("counterparts")
    require(clients <= base["clients"] and counterparts <= base["counterparts"],
            "Inconsistent service population")
    totals = dict(clients=clients, counterparts=counterparts, transactions=len(transactions),
                  value_cents=sum(transactions.values()), states=count("states"),
                  duration=sum(d["duration"] for d in data),
                  downtime=sum(d["downtime"] for d in data if d["supports_cif"]),
                  cost_cents=sum(d["cost_cents"] for d in data))
    pct = t["transactions_percent_gt"]
    checks = {
        "9(1)": (100 * clients > base["clients"] * t["clients_percent_gt"]
                 or clients > t["clients_gt"]
                 or 100 * counterparts > base["counterparts"] * t["counterparts_percent_gt"]
                 or 100 * len(transactions) > base["daily_transactions"] * pct
                 or 100 * totals["value_cents"] > base["daily_value_cents"] * pct
                 or flag("relevant_party")),
        "9(2)": flag("reputation"),
        "9(3)": (totals["duration"] > t["duration_seconds_gt"]
                 or totals["downtime"] > t["downtime_seconds_gt"]),
        "9(4)": totals["states"] >= t["member_states_gte"],
        "9(5)(a)": flag("adverse_data_impact"),
        "9(6)": totals["cost_cents"] > t["cost_eur_cents_gt"] or flag("likely_over_100k"),
    }
    access = flag("access_9_5_b")
    critical = flag("critical_service")
    major = critical and (access or sum(checks.values()) >= t["categories"])
    return dict(major=major, critical_service=critical, access_9_5_b=access,
                categories=checks, totals=totals)


def partition(reply, incidents):
    groups = reply.get("groups")
    require(set(reply) == {"groups"} and isinstance(groups, list), "Uncertain cause analysis")
    remaining = set(incidents)
    for group in groups:
        require(isinstance(group, dict) and set(group) == {"ids", "cause"}, "Invalid cause group")
        ids, cause = group["ids"], group["cause"]
        require(isinstance(cause, str) and cause.strip() and len(cause) <= 500
                and isinstance(ids, list) and ids, "Missing cause or incident IDs")
        for key in ids:
            require(isinstance(key, str) and key in remaining, "Invented or repeated incident ID")
            remaining.remove(key)
    require(not remaining, "Incomplete incident grouping")
    return groups


def compile_sensor(doc):
    source, judge, t, out = (doc[k] for k in ("input", "judge", "thresholds", "output"))
    if source["review"] == source["incident"]:
        raise ValueError("Incident and review topics must differ")

    @sensor(doc["name"], source["review"], version=doc["version"], cooldown=0,
            daily_calls=judge["daily_calls"])
    def observe(event, ctx):
        base = event.data
        require(type(base.get("in_scope")) is bool, "Determine Article 8(2) applicability")
        if not base["in_scope"]:
            return
        require(base.get("complete") is True, "Incomplete incident history")
        require(all(number(base.get(k)) and base[k] > 0 for k in BASE), "Invalid baselines")
        start = cutoff(ctx.now, t["calendar_months"])
        limit = source["max_incidents"]
        rows = [r for r in ctx.history(source["incident"], days=186, limit=limit+1)
                if r.occurred >= start]
        require(len(rows) <= limit, "Review window exceeds pack limit")
        candidates = {}
        for row in rows:
            if row.data.get("major") is True:
                continue
            validate(row)
            require(row.occurred + row.data["duration"] <= ctx.now, "Unfinished incident")
            require(not evaluate([row], base, t)["major"], "Reassess individual classification")
            candidates[row.id] = row
        if len(candidates) < t["occurrences"]:
            return
        evidence = {"incidents": [{"id": r.id, "note": r.data["note"]}
                                  for r in candidates.values()]}
        groups = partition(ctx.investigate(judge["question"], evidence), candidates)
        hits = []
        for group in groups:
            if len(group["ids"]) < t["occurrences"]:
                continue
            related = sorted((candidates[k] for k in group["ids"]), key=lambda r: r.occurred)
            require(all(a.occurred + a.data["duration"] <= b.occurred
                        for a, b in zip(related, related[1:])), "Overlapping incidents need review")
            result = evaluate(related, base, t)
            if result["major"]:
                hits.append(dict(ids=group["ids"], proposed_cause=group["cause"],
                                 **{k: v for k, v in result.items() if k != "major"}))
        if hits:
            return Review(**out, details=dict(action="review_required", rule="EU 2024/1772 Art 8(2)",
                          start=start, end=ctx.now, baselines={k: base[k] for k in BASE}, groups=hits))
    return observe
