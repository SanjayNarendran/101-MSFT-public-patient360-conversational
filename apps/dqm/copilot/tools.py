"""Read-only DuckDB analytical tools and inline figure tool for the DQM Copilot assistant."""
from __future__ import annotations

import re
from pathlib import Path

import duckdb

DQM_DIR = Path(__file__).resolve().parents[1]
DB_PATH = DQM_DIR / "data" / "dqm.duckdb"
MAX_ROWS = 80

FORBIDDEN_SQL = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|REPLACE|TRUNCATE|ATTACH|DETACH|COPY|EXPORT|IMPORT|PRAGMA|CALL)\b",
    re.IGNORECASE,
)


def _conn():
    return duckdb.connect(str(DB_PATH), read_only=True, config={"enable_external_access": False})


def run_sql(sql: str) -> dict:
    q = (sql or "").strip().rstrip(";")
    if not q:
        return {"ok": False, "error": "Provide a SELECT or WITH query."}
    if not re.match(r"^(SELECT|WITH)\b", q, re.IGNORECASE) or FORBIDDEN_SQL.search(q):
        return {"ok": False, "error": "Only read-only SELECT / WITH queries are permitted."}
    try:
        with _conn() as con:
            statements = con.extract_statements(q)
            if len(statements) != 1 or statements[0].type != duckdb.StatementType.SELECT:
                return {"ok": False, "error": "Provide a single read-only query."}
            cur = con.execute(q)
            cols = [d[0] for d in cur.description]
            rows = cur.fetchmany(MAX_ROWS + 1)
        truncated = len(rows) > MAX_ROWS
        rows = rows[:MAX_ROWS]
        records = [dict(zip(cols, r)) for r in rows]
        return {"ok": True, "columns": cols, "row_count": len(records), "truncated": truncated, "rows": records}
    except Exception as e:
        return {"ok": False, "error": f"SQL error: {e}"}


def get_measure_detail(measure_id: str, year: int = 2025, campus: str = "ALL") -> dict:
    con = _conn()
    try:
        m = con.execute("SELECT * FROM dqm_measures WHERE upper(measure_id) = upper(?)", [measure_id]).fetchone()
        if not m:
            ids = [r[0] for r in con.execute("SELECT measure_id FROM dqm_measures ORDER BY measure_id").fetchall()]
            return {"ok": False, "error": f"Unknown measure_id '{measure_id}'. Valid IDs: {', '.join(ids)}"}
        mcols = [d[0] for d in con.execute("SELECT * FROM dqm_measures LIMIT 0").description]
        meta = dict(zip(mcols, m))
        mid = meta["measure_id"]

        if campus and campus != "ALL":
            trend = con.execute("""
                SELECT year, denom, numer_tier1, numer_tier2, numer_tier3, rate_tier1, rate_tier2, rate_tier3
                FROM dqm_measure_summary WHERE measure_id = ? AND campus = ? ORDER BY year
            """, [mid, campus]).fetchall()
        else:
            trend = con.execute("""
                SELECT year, SUM(denom)::INT, SUM(numer_tier1)::INT, SUM(numer_tier2)::INT, SUM(numer_tier3)::INT,
                       ROUND(100.0 * SUM(numer_tier1)/NULLIF(SUM(denom),0), 1),
                       ROUND(100.0 * SUM(numer_tier2)/NULLIF(SUM(denom),0), 1),
                       ROUND(100.0 * SUM(numer_tier3)/NULLIF(SUM(denom),0), 1)
                FROM dqm_measure_summary WHERE measure_id = ? GROUP BY year ORDER BY year
            """, [mid]).fetchall()

        campuses = con.execute("""
            SELECT campus, denom, rate_tier1, rate_tier2, rate_tier3
            FROM dqm_measure_summary WHERE measure_id = ? AND year = ? ORDER BY rate_tier3 DESC
        """, [mid, year]).fetchall()

        equity = con.execute("""
            SELECT equity_group, SUM(denom)::INT AS denom, SUM(numer)::INT AS numer,
                   ROUND(100.0 * SUM(numer)/NULLIF(SUM(denom),0), 1) AS rate
            FROM dqm_equity_summary
            WHERE measure_id = ? AND year = ? AND (? = 'ALL' OR campus = ?)
            GROUP BY 1 HAVING SUM(denom) >= 5 ORDER BY rate DESC
        """, [mid, year, campus or "ALL", campus or "ALL"]).fetchall()

        return {
            "ok": True,
            "measure": meta,
            "year": year,
            "campus": campus or "ALL",
            "trend": [
                {"year": r[0], "denom": r[1], "claims_n": r[2], "ehr_n": r[3], "dqm_n": r[4],
                 "claims_rate": r[5], "ehr_rate": r[6], "dqm_rate": r[7]}
                for r in trend
            ],
            "by_campus": [
                {"campus": r[0], "denom": r[1], "claims_rate": r[2], "ehr_rate": r[3], "dqm_rate": r[4]}
                for r in campuses
            ],
            "by_equity": [
                {"group": r[0], "denom": r[1], "numer": r[2], "rate": r[3]}
                for r in equity
            ],
        }
    finally:
        con.close()


def get_open_care_gaps(
    measure_id: str | None = None,
    campus: str | None = None,
    equity_group: str | None = None,
    nlp_only: bool = False,
    limit: int = 20,
) -> dict:
    con = _conn()
    try:
        where = ["pm.year = 2026", "pm.in_denom = 1",
                 "((m.direction = 'higher' AND pm.met_tier3 = 0) OR (m.direction = 'lower' AND pm.met_tier3 = 1))"]
        params: list = []
        if measure_id and measure_id != "ALL":
            where.append("upper(pm.measure_id) = upper(?)")
            params.append(measure_id)
        if campus and campus != "ALL":
            where.append("upper(pm.campus) LIKE upper(?)")
            params.append(f"%{campus}%")
        if equity_group and equity_group != "ALL":
            where.append("upper(pm.equity_group) LIKE upper(?)")
            params.append(f"%{equity_group}%")
        if nlp_only:
            where.append("pm.nlp_candidate = 1")
        lim = max(1, min(int(limit or 20), 50))
        wsql = " AND ".join(where)

        total = con.execute(
            f"SELECT COUNT(*), COUNT(DISTINCT pm.pat_id), SUM(pm.nlp_candidate) FROM dqm_patient_measure pm JOIN dqm_measures m ON pm.measure_id = m.measure_id WHERE {wsql}",
            params,
        ).fetchone()
        rows = con.execute(
            f"""SELECT pm.mrn, pm.pat_name, pm.age, pm.sex, pm.equity_group, pm.campus, pm.pcp_name,
                       pm.measure_id, m.short_name, pm.open_gap_reason, pm.evidence_detail, pm.last_event_date, pm.nlp_candidate
                FROM dqm_patient_measure pm
                JOIN dqm_measures m ON pm.measure_id = m.measure_id
                WHERE {wsql}
                ORDER BY pm.nlp_candidate DESC, pm.pat_name, pm.measure_id
                LIMIT {lim}""",
            params,
        ).fetchall()
        cols = ["mrn", "name", "age", "sex", "equity_group", "campus", "pcp", "measure_id", "short_name", "reason", "evidence", "last_date", "nlp_candidate"]
        return {
            "ok": True,
            "total_open_gaps": int(total[0] or 0),
            "unique_patients": int(total[1] or 0),
            "nlp_candidates": int(total[2] or 0),
            "sample": [dict(zip(cols, r)) for r in rows],
        }
    finally:
        con.close()


def get_patient_profile(query: str) -> dict:
    q = (query or "").strip()
    if not q:
        return {"ok": False, "error": "Provide a patient MRN or name."}
    con = _conn()
    try:
        pat = con.execute(
            "SELECT PAT_ID, PAT_MRN_ID, PAT_NAME, BIRTH_DATE, sex, race, ethnicity, campus, pcp_name, CITY FROM dim_patient WHERE CAST(PAT_MRN_ID AS VARCHAR) = ? OR LOWER(PAT_NAME) LIKE LOWER(?) LIMIT 1",
            [q, f"%{q}%"],
        ).fetchone()
        if not pat:
            return {"ok": False, "error": f"No synthetic patient matched '{q}'."}
        pid = pat[0]
        measures = con.execute("""
            SELECT pm.year, pm.measure_id, m.name, m.direction, pm.met_tier1, pm.met_tier2, pm.met_tier3,
                   pm.closed_by, pm.evidence_detail, pm.open_gap_reason, pm.nlp_candidate
            FROM dqm_patient_measure pm
            JOIN dqm_measures m ON pm.measure_id = m.measure_id
            WHERE pm.pat_id = ? AND pm.year IN (2025, 2026) AND pm.in_denom = 1
            ORDER BY pm.year DESC, pm.measure_id
        """, [pid]).fetchall()
        docs = con.execute("""
            SELECT year, DocumentType, IsScanned, FactType, Text, Value, Unit, doc_date
            FROM pat_doc_facts WHERE PAT_ID = ? ORDER BY doc_date DESC LIMIT 15
        """, [pid]).fetchall()
        return {
            "ok": True,
            "patient": {
                "mrn": str(pat[1]), "name": pat[2], "birth_date": str(pat[3]), "sex": pat[4],
                "race": pat[5], "ethnicity": pat[6], "campus": pat[7], "pcp": pat[8], "city": pat[9],
            },
            "measures": [
                {"year": r[0], "measure_id": r[1], "name": r[2], "direction": r[3],
                 "claims_hit": bool(r[4]), "ehr_hit": bool(r[5]), "dqm_hit": bool(r[6]),
                 "closed_by": r[7], "evidence": r[8], "gap_reason": r[9], "nlp_candidate": bool(r[10])}
                for r in measures
            ],
            "document_facts": [
                {"year": r[0], "doc_type": r[1], "scanned": bool(r[2]), "fact_type": r[3],
                 "text": r[4], "value": r[5], "unit": r[6], "date": str(r[7])}
                for r in docs
            ],
        }
    finally:
        con.close()


TOOL_SPECS = [
    {
        "name": "query_dqm_sql",
        "kind": "data",
        "description": (
            "Run a read-only DuckDB SELECT query against the isolated DQM database. "
            "Available tables: dqm_measures (measure_id, hedis, short_name, name, domain, setting, direction, p50, p75, p90, source_mode, is_mandatory_2026, equity_priority), "
            "dqm_measure_summary (measure_id, year, campus, initial_pop, exclusions, denom, numer_tier1, numer_tier2, numer_tier3, rate_tier1, rate_tier2, rate_tier3), "
            "dqm_equity_summary (measure_id, year, campus, equity_group, denom, numer, rate), "
            "dqm_patient_measure (measure_id, year, campus, pat_id, mrn, pat_name, age, age_band, sex, equity_group, pcp_name, in_denom, met_tier1, met_tier2, met_tier3, closed_by, evidence_detail, last_event_date, open_gap_reason, nlp_candidate), "
            "dqm_readiness (category, check_name, domain, passed, total, pct, threshold, status), dim_patient, pat_doc_facts, pat_hsp."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "sql": {"type": "string", "description": "Read-only DuckDB SELECT or WITH query."},
                "purpose": {"type": "string", "description": "Short label explaining what this query checks."},
            },
            "required": ["sql"],
        },
    },
    {
        "name": "get_measure_detail",
        "kind": "data",
        "description": "Get complete multi-year trend (2019–2026), Claims vs EHR vs Full dQM lift, campus breakdown, and race/ethnicity equity breakdown for one CMS/HEDIS measure (e.g. CMS165, CMS122, CMS130, CMS125, CMS347, CMS138, CMS2, HEDIS-KED, CMS506, CMS871, PC-07, HEDIS-MRP).",
        "parameters": {
            "type": "object",
            "properties": {
                "measure_id": {"type": "string"},
                "year": {"type": "integer", "default": 2025},
                "campus": {"type": "string", "default": "ALL"},
            },
            "required": ["measure_id"],
        },
    },
    {
        "name": "get_open_care_gaps",
        "kind": "data",
        "description": "List 2026 YTD open care gaps and priority synthetic patients, optionally filtered by measure_id, campus, equity_group, or nlp_only=true.",
        "parameters": {
            "type": "object",
            "properties": {
                "measure_id": {"type": "string"},
                "campus": {"type": "string"},
                "equity_group": {"type": "string"},
                "nlp_only": {"type": "boolean", "default": False},
                "limit": {"type": "integer", "default": 15},
            },
        },
    },
    {
        "name": "get_patient_profile",
        "kind": "data",
        "description": "Inspect one synthetic patient's complete 2025–2026 digital quality evaluations and unstructured clinical document facts by MRN or patient name.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Patient MRN or full/partial name."},
            },
            "required": ["query"],
        },
    },
    {
        "name": "draw_figure",
        "kind": "display",
        "description": (
            "Draw an inline Rayfin-styled D3 chart or clean table inside the answer. Call this whenever numbers compare campuses, years, multi-source tiers, or equity groups. "
            "Kinds: 'bar' (horizontal bar chart comparing categories against optional ref_line), 'line' (multi-year trend 2019-2026 with optional from_field baseline and ref_line), "
            "'dumbbell' (from_field -> to_field comparison such as Claims vs Full dQM), or 'table' (compact ranked table)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["bar", "line", "dumbbell", "table"]},
                "title": {"type": "string"},
                "subtitle": {"type": "string"},
                "rows": {
                    "type": "array",
                    "description": "Array of row objects with short keys.",
                    "items": {"type": "object"},
                },
                "label_field": {"type": "string", "description": "Category or year field name in rows."},
                "value_field": {"type": "string", "description": "Primary numeric value field (for bar/line)."},
                "from_field": {"type": "string", "description": "Start numeric value field (for dumbbell or line baseline)."},
                "to_field": {"type": "string", "description": "End numeric value field (for dumbbell)."},
                "ref_line": {"type": "number", "description": "Optional CMS 75th-percentile benchmark line."},
                "ref_label": {"type": "string", "description": "Label for ref_line, e.g. 'CMS p75 (72%)'."},
                "direction": {"type": "string", "enum": ["higher", "lower"], "default": "higher"},
                "unit": {"type": "string", "default": "%"},
            },
            "required": ["kind", "title", "rows"],
        },
    },
]

TOOL_BY_NAME = {t["name"]: t for t in TOOL_SPECS}


def execute_data_tool(name: str, args: dict) -> dict:
    if name == "query_dqm_sql":
        return run_sql(args.get("sql", ""))
    if name == "get_measure_detail":
        return get_measure_detail(args.get("measure_id", ""), int(args.get("year") or 2025), args.get("campus") or "ALL")
    if name == "get_open_care_gaps":
        return get_open_care_gaps(
            args.get("measure_id"), args.get("campus"), args.get("equity_group"),
            bool(args.get("nlp_only")), int(args.get("limit") or 15),
        )
    if name == "get_patient_profile":
        return get_patient_profile(args.get("query", ""))
    return {"ok": False, "error": f"Unknown tool: {name}"}
