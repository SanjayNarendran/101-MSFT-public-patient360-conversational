"""Evidence: one record per encounter (structured data, notes, transcripts), drawn as lanes and snapshotted.

    from ccc import evidence
    ev = evidence.load("9100000001")          # the bundle from the SPEC 3.3-3.4 tables (see bundle.py for its keys)
    ev = evidence.from_rows({...})            # the same from rows a caller holds (challenge cases)
    evidence.lanes(ev, spans, signals)        # SPEC 5.2 lanes
    evidence.snapshot(ev, con)                # data/generated/snapshots/<csn>/<sha256>.json + evidence_snapshot row
"""
from .bundle import (PROVIDER_NOTE_KINDS, age_at, assemble, case_extras, canonical, day, fingerprint, from_rows, iso,
                     load, read_transcript, ts)
from .snapshot import read as read_snapshot
from .snapshot import snapshot, snapshot_path, write_file
from .timeline import LAB_LABELS, VITAL_LABELS, labor, lanes, med_group

__all__ = ["PROVIDER_NOTE_KINDS", "LAB_LABELS", "VITAL_LABELS", "age_at", "assemble", "canonical", "case_extras", "day",
           "fingerprint", "from_rows", "iso", "labor", "lanes", "load", "med_group", "read_snapshot",
           "read_transcript", "snapshot", "snapshot_path", "ts", "write_file"]
