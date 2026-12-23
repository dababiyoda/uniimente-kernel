"""What the founder sees: GREG's one name, and read-only cognitive result cards from the canonical receipt ledger."""

# Directive section 3, ONE GREG: one persistent founder-facing identity. The console, Mission Control, the phone page,
# the CLI and the morning report all present themselves by this name; greg/asks.py withholds an ask that introduces
# itself to the founder by another. It names the interface; it grants nothing and signs nothing.
FOUNDER_FACING_NAME = "GREG"

def cognitive_summaries(journal):
    keys=("problem_id", "method", "selection_rationale", "output", "uncertainty", "proof_class", "receipt_id", "reason_code", "outcome_state", "latency", "money_cost", "missing_information")
    result=[]
    for record in journal.ledger.by_type("receipt"):
        answer=record.payload.get("result",{}).get("output")
        if isinstance(answer,dict) and answer.get("schema_version", "").startswith("greg-cognition/"):
            card={k:answer.get(k) for k in keys}
            card['selection_rationale']=answer.get('method_selection_reason')
            card['proof_class']=answer.get('proof_type')
            result.append(card)
    return result[-10:][::-1]
