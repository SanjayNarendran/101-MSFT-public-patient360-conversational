"""The reader's files under data/llm-cache/reader/: the cache of model answers (calls/), the checked output per
encounter (encounters/) and an index. CCC_LLM_CACHE moves the whole data/llm-cache folder (tests use a scratch one)."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

from ccc import paths

from .schema import INSTRUCTIONS, PROMPT_VERSION


def base() -> Path:
    return Path(os.environ.get("CCC_LLM_CACHE") or paths.LLM_CACHE)


def root() -> Path:
    return base() / "reader"


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def key(prompt: str, model: str, *, instructions: str = INSTRUCTIONS, version: str = PROMPT_VERSION,
        kind: str = "reader") -> str:
    """The cache key: the prompt version, the model and a hash of everything the model is given."""
    return sha256(f"{kind}-{version}\n{model}\n{sha256(instructions + chr(10) + prompt)}")


def _write(p: Path, obj: Any) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(p)


def _read(p: Path) -> Any:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# --- model answers ----------------------------------------------------------------------------------------------------
def call_path(k: str, folder: str = "calls") -> Path:
    return root() / folder / f"{k}.json"


def get(k: str, folder: str = "calls") -> dict | None:
    """The cached record {key, model, prompt_version, created_ts, tokens, latency_ms, answer}, or None."""
    rec = _read(call_path(k, folder))
    return rec if isinstance(rec, dict) and "answer" in rec else None


def put(k: str, record: dict, folder: str = "calls") -> None:
    _write(call_path(k, folder), {"key": k, **record})


# --- encounter outputs ------------------------------------------------------------------------------------------------
def encounter_path(csn: str) -> Path:
    return root() / "encounters" / f"{csn}.json"


def write_encounter(out: dict) -> Path:
    p = encounter_path(out["csn"])
    _write(p, out)
    return p


def load_encounter(csn: str) -> dict | None:
    out = _read(encounter_path(str(csn)))
    return out if isinstance(out, dict) else None


def index_path() -> Path:
    return root() / "index.json"


def load_index() -> dict:
    idx = _read(index_path())
    return idx if isinstance(idx, dict) else {"format": "ccc-reader-index/1", "encounters": {}}


def update_index(outputs: list[dict]) -> dict:
    idx = load_index()
    idx.setdefault("encounters", {})
    for out in outputs:
        idx["encounters"][out["csn"]] = {
            "case_id": out.get("case_id"), "source": out.get("source"), "path": out.get("path"),
            "model": out.get("model"), "created_ts": out.get("created_ts"), "file": f"encounters/{out['csn']}.json",
            "documents": out["counts"]["documents"], "spans": out["counts"]["spans"],
            "rejected": out["counts"]["rejected"]}
    idx["encounters"] = dict(sorted(idx["encounters"].items()))
    _write(index_path(), idx)
    return idx
