"""The findings actions are drafted from: open rows of the finding table (E1 for the reference cases, P0 for the
population), in the SPEC 5.2 shape.

- JSON columns come back parsed, and any column a writer added beyond the SPEC's is kept; the keys of the `detail`
  column (rule, change, due, field, query, modifiers, lines, ...) are merged onto the finding where the row has none.
- Only real rows: nothing is added from a case's expected.json, which is what the tests compare against. A reference
  case the engines haven't written findings for gets no actions, and the build says so.
"""
from __future__ import annotations

import json
import logging

from ccc import db

log = logging.getLogger("ccc.actions")

OPEN = ("open", "in_progress")
JSON_FIELDS = ("evidence", "rule_versions", "paths", "quality", "action_ids", "detail", "scenario")


def _empty(v) -> bool:
    return v is None or v == "" or v == [] or v == {}


def _parse(r: dict) -> dict:
    for k in JSON_FIELDS:
        if isinstance(r.get(k), str):
            try:
                r[k] = json.loads(r[k])
            except ValueError:
                pass
    # The engines keep the SPEC 5.2 extras (rule, change, due, field, claim_id, charge_id, query, ...) in `detail`.
    detail = r.get("detail")
    if isinstance(detail, dict):
        for k, v in detail.items():
            if _empty(r.get(k)):
                r[k] = v
    return r


def load_open(con, csns: list[str] | None = None) -> dict[str, list[dict]]:
    """Open findings by encounter (all encounters, or the given ones)."""
    if "finding" not in db.tables(con):
        return {}
    sql = "SELECT * FROM finding WHERE coalesce(status, 'open') IN ('open', 'in_progress')"
    params: list = []
    if csns is not None:
        sql += " AND CAST(csn AS VARCHAR) IN (SELECT unnest(?))"
        params.append(sorted(csns) or [""])
    out: dict[str, list[dict]] = {}
    for r in db.rows(sql + " ORDER BY csn, finding_id", params, con=con):
        out.setdefault(str(r["csn"]), []).append(_parse(r))
    return out


def load_by_ids(con, finding_ids: list[str]) -> dict[str, dict]:
    """These findings as they are now, whatever their status (an action's findings may be in progress or resolved)."""
    if "finding" not in db.tables(con) or not finding_ids:
        return {}
    out: dict[str, dict] = {}
    ids = sorted(set(finding_ids))
    for i in range(0, len(ids), 5000):
        for r in db.rows("SELECT * FROM finding WHERE finding_id IN (SELECT unnest(?))", [ids[i:i + 5000]], con=con):
            out[r["finding_id"]] = _parse(r)
    return out


def reset_statuses(con, finding_ids: list[str]) -> int:
    """Put findings the actions moved (in_progress, resolved) back to open, before the actions are rebuilt."""
    if "finding" not in db.tables(con) or not finding_ids:
        return 0
    n = db.scalar("SELECT count(*) FROM finding WHERE finding_id IN (SELECT unnest(?)) AND status IN "
                  "('in_progress', 'resolved')", [finding_ids], con=con) or 0
    con.execute("UPDATE finding SET status = 'open' WHERE finding_id IN (SELECT unnest(?)) AND status IN "
                "('in_progress', 'resolved')", [finding_ids])
    return int(n)
