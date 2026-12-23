"""Actions (owner E2): findings become queries, coding changes, claim holds, replacement claims and voids, appeals,
charge corrections, quality fixes, birth certificate corrections and problem list items; each runs through approval and
a simulated connector, with a receipt.

    from ccc.actions import engine, drafters, policy, states
    engine.act("c3-a01", "approve")                       # approve, withdraw, submit, retry, reverse
    engine.tick()                                           # veto windows, owed answers, holds; the server runs it every second
    engine.set_mode("auto") / engine.mode_info()            # Approval or Auto for the whole system
    engine.list_actions({"state": ["drafted"]}) / engine.get_action("c3-a01")
    engine.for_encounter("9100000001")                      # the `actions` list of GET /api/encounter/{csn}
    engine.action_ids_by_finding("9100000001")              # finding_id -> action ids

Modules: states (the state machine), policy (tiers, auto groups, veto windows), context (what a drafter knows about an
encounter), indicators and queries (compliant CDI queries), drafters (every action kind), formats (837, 999, 277CA,
DFT, FHIR Condition, QRDA, NCDAVE task), connectors (the simulated target systems), lifecycle (transitions in memory),
store (DuckDB), engine (sessions, verbs, the scheduler, reading), llm (optional text through the GitHub Copilot SDK),
findings (open findings to draft from). Tables: schema.sql here. Build: build/build_actions.py.
"""
