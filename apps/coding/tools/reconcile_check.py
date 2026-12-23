"""Every headline total reconciles exactly to the receipts beneath it (SPEC 5.1). Checks a running server:

    .venv/bin/python apps/coding/tools/reconcile_check.py                       the default endpoints on :8774
    .venv/bin/python apps/coding/tools/reconcile_check.py --base http://127.0.0.1:8774 /api/headline?module=births

The contract, for every endpoint that returns a headline total:
- The object that carries the total also carries `receipts`: a list of {id, amount} or {id, count} (or both), one
  receipt per item that makes up the total, with ids unique in the list. Receipts may carry anything else (labels,
  csn, finding ids); only id, amount and count are checked.
- Totals sit next to the receipts under these names, or inside a `total` object ({"total": {...}, "receipts": [...]}):
    amount   (or dollars, or total when the receipts carry amounts) = the sum of the receipts' amounts, to the cent
    count    = the sum of the receipts' counts, or, when the receipts carry only amounts, the number of receipts
  Every receipt contributes to the total it sits under: when there is a money total, every receipt carries an
  amount; when the count is summed, every receipt carries a count. A nonzero total with no receipts fails.
- `value`, the number the page shows, equals the total in the block's unit (`format` or `unit`: dollars or amount for
  money, count or number for counts; with neither, the one total there is). A rate (format percent, rate, ratio or
  share) equals numerator / denominator (times 100 for percent, to 0.05) when the block carries them.
- Any object anywhere in the payload (a river link, a module card, a headline KPI) can be such a block, and every
  block is checked. An endpoint marked required must contain at least one block.
- Each finding's dollars are counted once: an encounter repriced with all its changes is one receipt, never the sum of
  its findings' separate effects.

check_payload(payload) is importable, so route tests can assert the contract without a running server.
Exit 1 when a total doesn't match or a required endpoint fails; endpoints that aren't built yet (404, or 503 while the
database is missing) are reported and skipped.
"""
from __future__ import annotations

import argparse
import math
import sys
from typing import Any

import httpx

BASE = "http://127.0.0.1:8774"
MODULES = ["inpatient", "denials", "quality", "status", "emergency", "profee", "outpatient", "hcc", "births",
           "crossrecord"]
# (path, required): required endpoints must carry receipts once they answer.
DEFAULT_ENDPOINTS: list[tuple[str, bool]] = (
    [("/api/headline", True)]
    + [(f"/api/headline?module={m}", True) for m in MODULES]
    + [(f"/api/river?measure={m}", True) for m in ("count", "dollars", "quality")]
    + [(f"/api/module/{m}", False) for m in MODULES]
    + [("/api/accuracy", False), ("/api/briefing", False), ("/api/encounters", False), ("/api/findings", False),
       ("/api/actions", False), ("/api/rules/impact?version_id=CMS-1849-CN", False)]
)
AMOUNT_KEYS = ("amount", "dollars")


def _num(x: Any) -> float | None:
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return None
    return float(x) if math.isfinite(x) else None


def _cents(x: float) -> int:
    return round(x * 100)


MONEY_FORMATS = {"dollars", "amount", "money", "usd"}
COUNT_FORMATS = {"count", "number", "integer"}
RATE_FORMATS = {"percent", "pct", "rate", "ratio", "share"}


def check_block(block: dict, where: str = "$") -> list[str]:
    """Problems with one object that carries receipts."""
    errors: list[str] = []
    receipts = block.get("receipts")
    if not isinstance(receipts, list):
        return [f"{where}: receipts must be a list"]
    totals = block.get("total") if isinstance(block.get("total"), dict) else block
    ids: list = []
    amounts: list[float | None] = []
    counts: list[float | None] = []
    for i, r in enumerate(receipts):
        if not isinstance(r, dict) or "id" not in r:
            errors.append(f"{where}.receipts[{i}]: needs an id")
            amounts.append(None)
            counts.append(None)
            continue
        ids.append(r["id"])
        a, c = _num(r.get("amount")), _num(r.get("count"))
        if a is None and c is None:
            errors.append(f"{where}.receipts[{i}] ({r['id']}): needs a numeric amount or count")
        amounts.append(a)
        counts.append(c)
    dupes = sorted({str(x) for x in ids if ids.count(x) > 1})
    if dupes:
        errors.append(f"{where}: receipt ids repeat: {', '.join(dupes[:5])}")

    unit = str(block.get("format") or block.get("unit") or totals.get("format") or totals.get("unit") or "").lower()
    with_amount = [a for a in amounts if a is not None]
    with_count = [c for c in counts if c is not None]
    plain_total = _num(totals.get("total"))
    money = next((_num(totals.get(k)) for k in AMOUNT_KEYS if _num(totals.get(k)) is not None), None)
    count = _num(totals.get("count"))
    if plain_total is not None:
        as_money = unit in MONEY_FORMATS or (unit not in COUNT_FORMATS and with_amount and not with_count)
        if as_money and money is None:
            money = plain_total
        elif not as_money and count is None:
            count = plain_total
        elif plain_total not in (money, count):
            errors.append(f"{where}: total {plain_total:,.2f} matches neither amount nor count")

    if money is not None:
        missing = [str(receipts[i].get("id")) for i, a in enumerate(amounts) if a is None and isinstance(receipts[i], dict)]
        if missing:
            errors.append(f"{where}: {len(missing)} receipt(s) without an amount under a money total: {', '.join(missing[:5])}")
        if _cents(money) != _cents(sum(with_amount)):
            what = f"sum of {len(with_amount)} receipts {sum(with_amount):,.2f}" if receipts else "no receipts"
            errors.append(f"{where}: amount {money:,.2f} != {what}")
    elif with_amount and not with_count:
        errors.append(f"{where}: receipts carry amounts but there is no amount, dollars or total beside them")

    if count is not None:
        if with_count:
            if len(with_count) != len(receipts):
                missing = [str(r.get("id")) for r, c in zip(receipts, counts) if c is None and isinstance(r, dict)]
                errors.append(f"{where}: {len(missing)} receipt(s) without a count under a summed count: {', '.join(missing[:5])}")
            expected, what = sum(with_count), f"sum of {len(with_count)} receipt counts"
        else:
            expected, what = float(len(receipts)), "number of receipts"
        if count != expected:
            errors.append(f"{where}: count {count:g} != {what} {expected:g}")
    elif with_count:
        errors.append(f"{where}: receipts carry counts but there is no count or total beside them")

    value = _num(block.get("value"))
    if value is not None:
        errors += _check_value(where, value, unit, money, count, block)
    return errors


def _check_value(where: str, value: float, unit: str, money: float | None, count: float | None, block: dict) -> list[str]:
    """The displayed value against the block's total (or, for a rate, its numerator and denominator)."""
    if unit in RATE_FORMATS:
        num, den = _num(block.get("numerator")), _num(block.get("denominator"))
        if num is None or den is None or den == 0:
            return []
        expected = num / den * (100 if unit in ("percent", "pct") else 1)
        tolerance = 0.05 if unit in ("percent", "pct") else 0.0005
        return [] if abs(value - expected) <= tolerance else [
            f"{where}: value {value:g} != {num:g} / {den:g} = {expected:.4g}"]
    if unit in MONEY_FORMATS:
        targets = [money]
    elif unit in COUNT_FORMATS:
        targets = [count]
    else:
        targets = [t for t in (money, count) if t is not None]
    targets = [t for t in targets if t is not None]
    if not targets:
        return [f"{where}: value {value:g} is shown with no total beside it"]
    if any((_cents(value) == _cents(t)) if unit in MONEY_FORMATS or t is money else value == t for t in targets):
        return []
    shown = " or ".join(f"{t:,.2f}" for t in targets)
    return [f"{where}: displayed value {value:,.2f} != total {shown}"]


def blocks(payload: Any, where: str = "$") -> list[tuple[str, dict]]:
    """Every object in the payload that carries receipts, with its JSON path."""
    found: list[tuple[str, dict]] = []
    if isinstance(payload, dict):
        if "receipts" in payload:
            found.append((where, payload))
        for k, v in payload.items():
            if k != "receipts":
                found += blocks(v, f"{where}.{k}")
    elif isinstance(payload, list):
        for i, v in enumerate(payload):
            found += blocks(v, f"{where}[{i}]")
    return found


def check_payload(payload: Any, required: bool = False) -> list[str]:
    """Every contract problem in a JSON payload; [] when all its totals reconcile."""
    found = blocks(payload)
    if required and not found:
        return ["$: no receipts anywhere in the response (headline totals need them)"]
    return [e for where, b in found for e in check_block(b, where)]


def run(client: httpx.Client, endpoints: list[tuple[str, bool]]) -> tuple[int, int, int]:
    """Checks each endpoint with `client` (an httpx.Client or Starlette TestClient). Returns (passed, failed, skipped)."""
    passed = failed = skipped = 0
    for path, required in endpoints:
        try:
            r = client.get(path)
        except httpx.HTTPError as e:
            print(f"FAIL {path}: {e}")
            failed += 1
            continue
        if r.status_code in (404, 503):
            reason = "not built yet" if r.status_code == 404 else "database not available"
            print(f"skip {path}: {r.status_code} ({reason})")
            skipped += 1
            continue
        if r.status_code != 200:
            print(f"FAIL {path}: HTTP {r.status_code}")
            failed += 1
            continue
        payload = r.json()
        errors = check_payload(payload, required)
        if errors:
            failed += 1
            print(f"FAIL {path}")
            for e in errors:
                print(f"     {e}")
        else:
            passed += 1
            print(f"ok   {path} ({len(blocks(payload))} blocks)")
    return passed, failed, skipped


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Check that headline totals equal the sum of their receipts.")
    ap.add_argument("--base", default=BASE, help=f"server URL (default {BASE})")
    ap.add_argument("endpoints", nargs="*", help="paths to check (default: the headline, river and module endpoints)")
    args = ap.parse_args(argv)
    endpoints = [(p, True) for p in args.endpoints] if args.endpoints else DEFAULT_ENDPOINTS
    try:
        with httpx.Client(base_url=args.base, timeout=30) as client:
            passed, failed, skipped = run(client, endpoints)
    except httpx.ConnectError:
        print(f"Can't reach {args.base}. Start the server: .venv/bin/python apps/coding/server/server.py")
        return 1
    print(f"reconcile check: {passed} ok, {failed} failed, {skipped} skipped")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
