"""Capture four decisions or audit one using only the ledger."""
import argparse
import os

from . import LEDGER, TENANT, demonstrate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", metavar="RECEIPT")
    args = parser.parse_args()
    if args.replay is None:
        demonstrate(os.environ["DEMO_READER"], os.environ["DEMO_WRITER"], LEDGER)
        return
    from orlog.evidence import EvidenceLedger

    saved = EvidenceLedger(LEDGER).replay(TENANT, args.replay)
    print("Claim", saved.claim.scope.entity, saved.claim.citation, saved.claim.value)
    if saved.history is not None:
        for row in saved.history.rows:
            print("Evidence", row.id, row.value)
    print("Replay", saved.decision.status, saved.decision.reason)


if __name__ == "__main__":
    main()
