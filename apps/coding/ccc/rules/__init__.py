"""The rules registry with two clocks (SPEC 3.1). Everything is importable from here:

    from ccc import rules

    # versions of code sets and rules
    rules.add_version(version_id, family, label, valid_from, valid_to, published_on, recorded_at, ...)
    rules.supersede(version_id, by_version_id, at)
    rules.mark_approved(version_id, on, by, system_id) / rules.mark_deployed(...)   per health system profile
    rules.select_version(family, service_date, as_of=None, mode='reproduce'|'reprice', version_id=None,
                         system_id='contoso-health')
    rules.versions(family)                       every version with both clocks

    # rules and their versions
    rules.add_rule(rule_id, kind, module, title, owner, citation)
    rules.add_rule_version(rule_id, version, version_id, body, status, precedence, change_note, approved_by, tests)
    rules.rules_for(module, on_date, as_of=None, mode='reproduce')   the version of each rule in force
    rules.list_rules(module, kind) / rules.history(rule_id) / rules.diff(rule_id, a, b)
    rules.register_impact(family, fn) / rules.impact(rule_id, version) / rules.impact(version_id=...)

    # compliant queries (E2's drafter calls this before a query goes out)
    rules.validate_query(query) -> [violations]

    # seeds (build/build_reference.py runs this)
    rules.seed()

How the clocks select a version is described in ccc/rules/registry.py.
"""
from __future__ import annotations

from ccc.rules.query import RULE_ID as QUERY_RULE_ID
from ccc.rules.query import TEMPLATE_2026 as QUERY_TEMPLATE_2026
from ccc.rules.query import template as query_template
from ccc.rules.query import validate_query
from ccc.rules.registry import (KINDS, MODES, MODULES, STATUSES, add_rule, add_rule_test, add_rule_version,
                                add_version, as_of_ts, diff, get_rule, get_rule_version, get_version, history, impact,
                                impact_calculators, list_rules, mark_approved, mark_deployed, register_impact,
                                rules_for, select_version, set_rule_status, supersede, to_date, to_ts, versions)
from ccc.rules.seeds import seed

__all__ = [
    "KINDS", "MODES", "MODULES", "STATUSES", "QUERY_RULE_ID", "QUERY_TEMPLATE_2026",
    "add_rule", "add_rule_test", "add_rule_version", "add_version", "as_of_ts", "diff", "get_rule", "get_rule_version",
    "get_version", "history", "impact", "impact_calculators", "list_rules", "mark_approved", "mark_deployed",
    "query_template", "register_impact", "rules_for", "seed", "select_version", "set_rule_status", "supersede",
    "to_date", "to_ts", "validate_query", "versions",
]
