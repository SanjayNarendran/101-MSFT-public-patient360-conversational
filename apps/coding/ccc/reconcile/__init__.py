"""Reconcile: compare path A, path B and the final codes per code and per encounter, check every record against the
others, turn each difference into a finding (SPEC 3.5 types), and reprice each claim once with all proposed changes.

    from ccc import reconcile
    res = reconcile.run("9100000005", con)            # every engine on one encounter (engine.py)
    body = reconcile.payload(res)                     # the SPEC 5.2 shape of GET /api/encounter/{csn} (payload.py)
    reconcile.save(res, con, body)                    # finding, reprice, account_drg, evidence_snapshot, engine_result
    reconcile.seed_all(con)                           # every rule the engines cite, with its versions (store.py)
    reconcile.impact.register()                       # impact calculators for the registry and the change watch
"""
from . import impact, store
from .engine import run, shift
from .payload import payload
from .store import seed_all, stored_payload
from .store import store as save

__all__ = ["impact", "payload", "run", "save", "seed_all", "shift", "store", "stored_payload"]
