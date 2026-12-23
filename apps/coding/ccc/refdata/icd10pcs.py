"""Parsers for the ICD-10-PCS order file and order addenda (same fixed-width layout as ICD-10-CM)."""

from __future__ import annotations

from pathlib import Path

from .common import text, zip_member
from .icd10cm import parse_order, parse_order_addenda


def release_files(folder: Path) -> dict[str, Path]:
    kinds = {}
    for p in folder.glob("*.zip"):
        n = p.name.lower()
        if "order-file" in n:
            kinds["order"] = p
        elif "addendum" in n:
            kinds["addenda"] = p
    return kinds


def read_order(zip_path: Path) -> list[dict]:
    return parse_order(text(zip_member(zip_path, r"icd10pcs_order_\d{4}\.txt$")))


def read_order_addenda(zip_path: Path) -> list[dict]:
    try:
        return parse_order_addenda(text(zip_member(zip_path, r"order_addenda_\d{4}\.txt$")), has_flag=False)
    except FileNotFoundError:
        return []
