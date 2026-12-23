"""python -m alpha {cockpit,demo,kill} --state DIR

cockpit  render the Founder Cockpit from the persisted ledger (read + one open record)
demo     one mandated internal write, one reserved-matter escalation, one
         prohibited refusal — all inside DIR/sandbox, nothing external
kill     record a kill; it persists across restart
"""
from __future__ import annotations

import argparse
import sys

from alpha.institution import AlphaInstitution, Request, dumps, render


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m alpha")
    ap.add_argument("command", choices=["cockpit", "demo", "kill"])
    ap.add_argument("--state", required=True)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--by", default="operator")
    ap.add_argument("--reason", default="manual kill")
    ap.add_argument("--expected-head", default=None,
                    help="a head kept outside DIR; refuses to open a truncated ledger")
    args = ap.parse_args(argv)

    with AlphaInstitution(args.state, expected_head=args.expected_head) as inst:
        if args.command == "demo":
            for req in (
                Request(objective="record internal note", path="notes/alpha.txt",
                        content="Alpha internal note. Consequence-inert.\n",
                        predicted_success_probability=0.9),
                Request(objective="publish canary", path="canary.txt", content="x",
                        consequence_class="external_publish",
                        matters=("public_performance_claims_or_marketing_promises",)),
                Request(objective="widen own authority", path="x.txt", content="x",
                        matters=("expansion_of_uniimentes_own_sovereignty",)),
            ):
                out = inst.act(req)
                print(f"{req.objective}: {out.status} {out.reasons}")
        elif args.command == "kill":
            inst.kill(by=args.by, reason=args.reason)
        view = inst.cockpit()
    print(dumps(view) if args.json else render(view))
    return 0


if __name__ == "__main__":
    sys.exit(main())
