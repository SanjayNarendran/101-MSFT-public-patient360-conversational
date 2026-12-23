"""Explore cubes for the Explore and Reports tabs, and the DuckDB views that list the accounts behind any cell.

One view per subject area (x_ar, x_denials, x_revenue, x_claims, x_ledger, x_work, x_patient) has a label column for
every dimension and the detail columns a person needs to work an account. The cubes in assets/explore.js are GROUP BYs
of those same views, so a pivot total, the rows the server lists for it (copilot/explore_api.py) and the dashboard's
KPIs all come from one definition. Dimensions that follow from another (financial class from payer, owner from denial
category, fiscal year from month) are shipped as maps instead of extra rows. Cube cells are exact decimal sums written
in a fixed order, so the same data always gives the same explore.js. EXTRA lists columns the server returns only when a
request asks for them.
"""
from __future__ import annotations

import json
import re

import pandas as pd

AGING = ["0–30", "31–60", "61–90", "91–120", "121–180", "181–365", "Over 365"]
DUE = ["Overdue", "Due in 0–7 days", "Due in 8–21 days", "Due in 22–60 days", "Due later"]
AGE = ["0–30 days", "31–60 days", "61–90 days", "Over 90 days"]
BAL_BAND = ["Under $100", "$100–$499", "$500–$1,999", "$2,000–$4,999", "$5,000 and over"]


def _case(expr: str, edges: list[int], labels: list[str]) -> str:
    parts = [f"WHEN {expr} <= {e} THEN '{lab}'" for e, lab in zip(edges, labels)]
    return f"CASE {' '.join(parts)} ELSE '{labels[-1]}' END"


def _fy(col: str) -> str:
    return f"'FY' || CAST(year({col}) + CASE WHEN month({col}) >= 10 THEN 1 ELSE 0 END AS VARCHAR)"


VIEWS = {
    "x_ar": f"""
        SELECT a.account_id, a.patient_name, a.mrn, f.facility_name AS hospital, p.short_name AS payer, p.fin_class AS fin_class,
               a.patient_class, coalesce(a.service_line, 'Other') AS service_line, a.status,
               coalesce(a.hold_reason, CASE WHEN a.status = 'Unbilled (DNFB)' THEN 'Charge review' ELSE 'Not on hold' END) AS hold_reason,
               {_case('a.days_since_service', [30, 60, 90, 120, 180, 365], AGING)} AS aging,
               CASE WHEN a.balance < 0 THEN 'Credit' WHEN a.insurance_balance > 0 THEN 'Insurance' ELSE 'Patient' END AS owed_by,
               a.balance, a.insurance_balance, a.patient_balance, a.days_since_service,
               CAST(a.disch_dt AS DATE) AS service_date, CAST(a.final_bill_dt AS DATE) AS billed_date,
               coalesce(a.drg, a.proc_code) AS code, coalesce(a.drg_name, a.proc_desc) AS service, a.gross_charges, a.expected_allowed,
               a.denial_category, a.chart_linked
        FROM account a JOIN facility f USING (facility_code) JOIN payer p USING (payer_id)
        WHERE a.status <> 'Closed'""",
    "x_denials": f"""
        SELECT d.denial_id, d.account_id, a.patient_name, a.mrn, strftime(d.denial_dt, '%Y-%m') AS month, {_fy('d.denial_dt')} AS fiscal_year,
               f.facility_name AS hospital, p.short_name AS payer, p.fin_class AS fin_class, a.patient_class,
               coalesce(a.service_line, 'Other') AS service_line, d.category, coalesce(c.label, d.carc) || ' ' || coalesce(c.description, '') AS reason,
               d.owner, CASE WHEN d.preventable THEN 'Preventable' ELSE 'Clinical or payer decision' END AS preventable,
               CASE WHEN d.status = 'Resolved' THEN d.outcome ELSE d.status END AS status,
               CASE WHEN d.status = 'Open' THEN 'Open, not yet worked' WHEN d.status <> 'Resolved' THEN 'Worked, awaiting the payer'
                    WHEN d.outcome IN ('Corrected claim paid', 'Overturned on appeal', 'Overturned at second-level appeal', 'Duplicate; original claim paid') THEN 'Recovered'
                    WHEN d.outcome = 'Transferred to patient' THEN 'Moved to the patient'
                    WHEN d.outcome = 'Upheld, rebilled as observation' THEN 'Rebilled as observation' ELSE 'Written off' END AS status_group,
               d.denied_amt AS denied, coalesce(d.recovered_amt, 0) AS recovered, coalesce(d.writeoff_amt, 0) AS written_off,
               coalesce(d.to_patient_amt, 0) AS to_patient, CASE WHEN d.status = 'Resolved' THEN 0 ELSE d.denied_amt END AS open_amt,
               CASE WHEN d.status = 'Resolved' THEN 0 ELSE 1 END AS open_n,
               CAST(d.denial_dt AS DATE) AS denial_date, CAST(d.appeal_deadline AS DATE) AS appeal_deadline, d.rarc, d.action,
               coalesce(a.drg, a.proc_code) AS code, coalesce(a.drg_name, a.proc_desc) AS service, a.chart_linked
        FROM denial d JOIN account a USING (account_id) JOIN facility f ON f.facility_code = a.facility_code
             JOIN payer p ON p.payer_id = a.payer_id LEFT JOIN carc_code c ON c.carc = d.carc
        WHERE d.denial_dt >= DATE '2024-07-01'""",
    "x_revenue": f"""
        SELECT a.account_id, a.patient_name, a.mrn, strftime(a.disch_dt, '%Y-%m') AS month, {_fy('a.disch_dt')} AS fiscal_year,
               f.facility_name AS hospital, p.short_name AS payer, p.fin_class AS fin_class, a.patient_class,
               coalesce(a.service_line, 'Other') AS service_line,
               1 AS accounts, a.gross_charges, a.expected_allowed AS expected_payment, a.gross_charges - a.expected_allowed AS contractual,
               a.patient_resp, CASE WHEN a.patient_class = 'Inpatient' AND coalesce(a.drg, '') <> '795' THEN 1 ELSE 0 END AS ip_cases,
               CASE WHEN a.patient_class = 'Inpatient' AND coalesce(a.drg, '') <> '795' THEN a.drg_weight ELSE 0 END AS drg_weight_sum,
               CASE WHEN a.patient_class = 'Inpatient' THEN a.los ELSE 0 END AS los_days,
               CAST(a.disch_dt AS DATE) AS service_date, coalesce(a.drg, a.proc_code) AS code, coalesce(a.drg_name, a.proc_desc) AS service,
               a.attending_name, a.status, a.balance, a.chart_linked
        FROM account a JOIN facility f USING (facility_code) JOIN payer p USING (payer_id)
        WHERE a.disch_dt >= TIMESTAMP '2024-07-01' AND NOT a.charge_missing""",
    "x_service": f"""
        SELECT a.account_id, a.patient_name, a.mrn, {_fy('a.disch_dt')} || ' Q' || CAST(((month(a.disch_dt) + 2) % 12) // 3 + 1 AS VARCHAR) AS quarter,
               {_fy('a.disch_dt')} AS fiscal_year,
               f.facility_name AS hospital, p.fin_class AS fin_class, a.patient_class, coalesce(a.service_line, 'Other') AS service_line,
               1 AS accounts, a.gross_charges, a.expected_allowed AS expected_payment, a.gross_charges - a.expected_allowed AS contractual,
               CASE WHEN a.patient_class = 'Inpatient' AND coalesce(a.drg, '') <> '795' THEN 1 ELSE 0 END AS ip_cases,
               CASE WHEN a.patient_class = 'Inpatient' AND coalesce(a.drg, '') <> '795' THEN a.drg_weight ELSE 0 END AS drg_weight_sum,
               CASE WHEN a.patient_class = 'Inpatient' THEN a.los ELSE 0 END AS los_days,
               CAST(a.disch_dt AS DATE) AS service_date, coalesce(a.drg, a.proc_code) AS code, coalesce(a.drg_name, a.proc_desc) AS service,
               a.attending_name, p.short_name AS payer, a.status, a.balance, a.chart_linked
        FROM account a JOIN facility f USING (facility_code) JOIN payer p USING (payer_id)
        WHERE a.disch_dt >= TIMESTAMP '2024-07-01' AND NOT a.charge_missing""",
    "x_claims": f"""
        SELECT c.claim_id, c.account_id, a.patient_name, a.mrn, strftime(c.submit_dt, '%Y-%m') AS month, {_fy('c.submit_dt')} AS fiscal_year,
               f.facility_name AS hospital, p.short_name AS payer, p.fin_class AS fin_class, a.patient_class, c.form,
               CASE WHEN c.first_pass_clean THEN 'Clean on first pass' WHEN c.rejected THEN 'Rejected by the clearinghouse'
                    WHEN c.denied THEN 'Denied by the payer' WHEN c.edit_hold THEN 'Held for a claim edit' ELSE 'Other' END AS outcome,
               1 AS claims, c.billed_amt, c.expected_amt, CASE WHEN c.first_pass_clean THEN 1 ELSE 0 END AS clean,
               CASE WHEN c.denied THEN 1 ELSE 0 END AS denied_n, CASE WHEN c.rejected THEN 1 ELSE 0 END AS rejected_n,
               CASE WHEN c.edit_hold THEN 1 ELSE 0 END AS edited_n, CAST(c.submit_dt AS DATE) AS submit_date,
               CAST(c.adjud_dt AS DATE) AS adjudicated_date, c.edit_type, c.carc, c.denial_category, c.status, a.chart_linked
        FROM claim c JOIN account a USING (account_id) JOIN facility f ON f.facility_code = a.facility_code
             JOIN payer p ON p.payer_id = c.payer_id
        WHERE c.claim_kind = 'Original' AND c.submit_dt >= TIMESTAMP '2024-07-01' AND c.submit_dt <= TIMESTAMP '2026-07-15 23:59:59'""",
    "x_ledger": f"""
        SELECT strftime(l.date, '%Y-%m') AS month, {_fy('l.date')} AS fiscal_year, CAST(l.date AS DATE) AS posting_date,
               f.facility_name AS hospital, p.short_name AS payer, l.fin_class, l.flow,
               CASE l.kind WHEN 'cash' THEN 'Cash' WHEN 'adjustment' THEN 'Adjustment' WHEN 'charge' THEN 'Charges' ELSE 'Revenue' END AS kind,
               l.amount
        FROM ledger_day l JOIN facility f USING (facility_code) JOIN payer p USING (payer_id)
        WHERE l.date >= TIMESTAMP '2024-07-01'""",
    "x_work": f"""
        SELECT w.item_id, w.account_id, w.patient_name, w.mrn, w.team, q.wq_name AS queue, f.facility_name AS hospital, w.payer,
               CASE WHEN w.days_left < 0 THEN 'Overdue' WHEN w.days_left <= 7 THEN 'Due in 0–7 days' WHEN w.days_left <= 21 THEN 'Due in 8–21 days'
                    WHEN w.days_left <= 60 THEN 'Due in 22–60 days' ELSE 'Due later' END AS due,
               {_case('w.age_days', [30, 60, 90], AGE)} AS age,
               1 AS items, w.amount, w.expected_value, w.priority, w.reason, w.next_step, CAST(w.deadline AS DATE) AS deadline, w.days_left,
               CAST(w.service_date AS DATE) AS service_date, w.service, w.service_desc, w.wq_id, w.chart_linked,
               w.probability, w.patient_class, w.age_days, w.facility_code, CAST(w.denial_id AS BIGINT) AS denial_id
        FROM work_item w JOIN work_queue q USING (wq_id) LEFT JOIN facility f USING (facility_code)""",
    "x_patient": """
        SELECT a.account_id, a.patient_name, a.mrn, f.facility_name AS hospital, p.fin_class AS fin_class, coalesce(a.plan_type, 'None') AS plan_type,
               coalesce(a.segment, 'Not scored') AS segment,
               CASE WHEN a.patient_balance < 100 THEN 'Under $100' WHEN a.patient_balance < 500 THEN '$100–$499'
                    WHEN a.patient_balance < 2000 THEN '$500–$1,999' WHEN a.patient_balance < 5000 THEN '$2,000–$4,999' ELSE '$5,000 and over' END AS balance_band,
               CASE WHEN a.payment_plan THEN 'Payment plan' ELSE 'No plan' END AS payment_plan,
               CASE WHEN a.portal_active THEN 'Portal active' ELSE 'No portal' END AS portal,
               1 AS accounts, a.patient_balance, a.patient_balance * coalesce(a.pay_probability, 0.3) AS expected,
               a.pay_probability, a.status, CAST(a.disch_dt AS DATE) AS service_date, a.adi_decile, a.chart_linked
        FROM account a JOIN facility f USING (facility_code) JOIN payer p USING (payer_id)
        WHERE a.patient_balance > 0 AND a.status <> 'Closed'""",
}

# id, label, dims (id, label, order), derived (id, label, from), measures (id, label, sql, fmt), ratios, detail columns
CUBES = [
    {"id": "ar", "view": "x_ar", "label": "Accounts receivable", "grain": "Open accounts on the as-of day, by days since service",
     "dims": [("hospital", "Hospital", "fixed"), ("payer", "Payer", "value"), ("patient_class", "Patient class", "value"),
              ("status", "Where the account sits", "value"), ("aging", "Days since service", AGING),
              ("hold_reason", "DNFB hold reason", ["Within bill hold", "Coding not complete", "CDI query open", "Claim edit hold", "Charge review", "Not on hold"])],
     "derived": [("fin_class", "Financial class", "payer")],
     "measures": [("accounts", "Accounts", "count(*)", "int", None), ("balance", "Balance", "sum(balance)", "usd", None),
                  ("insurance_balance", "Insurance balance", "sum(insurance_balance)", "usd", None),
                  ("patient_balance", "Patient balance", "sum(patient_balance)", "usd", None)],
     "ratios": [],
     "detail": [("account_id", "Account", "id"), ("patient_name", "Patient", "text"), ("hospital", "Hospital", "text"), ("payer", "Payer", "text"),
                ("patient_class", "Class", "text"), ("service", "Service", "text"), ("status", "Where it sits", "text"), ("hold_reason", "Hold reason", "text"),
                ("service_date", "Service date", "date"), ("billed_date", "Billed", "date"), ("days_since_service", "Days", "int"), ("balance", "Balance", "usd2"),
                ("insurance_balance", "Insurance", "usd2"), ("patient_balance", "Patient", "usd2"), ("denial_category", "Denial", "text")],
     "sort": "balance"},
    {"id": "denials", "view": "x_denials", "label": "Denials", "grain": "Denials received since 1 Jul 2024, by the month the payer denied",
     "dims": [("month", "Month denied", "chron"), ("hospital", "Hospital", "fixed"), ("payer", "Payer", "value"), ("patient_class", "Patient class", "value"),
              ("reason", "Reason code (CARC)", "value")],
     "derived": [("fiscal_year", "Fiscal year", "month"), ("fin_class", "Financial class", "payer"), ("category", "Denial category", "reason"),
                 ("owner", "Owning team", "reason"), ("preventable", "Preventable", "reason")],
     "measures": [("denials", "Denials", "count(*)", "int", None), ("denied", "Denied", "sum(denied)", "usd", None),
                  ("recovered", "Recovered", "sum(recovered)", "usd", None), ("written_off", "Written off", "sum(written_off)", "usd", None),
                  ("to_patient", "Moved to patient", "sum(to_patient)", "usd", None), ("open_amt", "Still open", "sum(open_amt)", "usd", "open_n"),
                  ("open_n", "Open denials", "sum(open_n)", "int", "open_n")],
     "ratios": [("recovery_rate", "Recovered share of denied dollars", "recovered", "denied", "pct"),
                ("writeoff_rate", "Written-off share of denied dollars", "written_off", "denied", "pct")],
     "detail": [("denial_id", "Denial", "id"), ("account_id", "Account", "id"), ("patient_name", "Patient", "text"), ("hospital", "Hospital", "text"),
                ("payer", "Payer", "text"), ("service", "Service", "text"), ("category", "Category", "text"), ("reason", "Reason", "text"),
                ("rarc", "Remark", "text"), ("denial_date", "Denied", "date"), ("appeal_deadline", "Appeal by", "date"), ("status", "Status", "text"),
                ("denied", "Denied", "usd2"), ("recovered", "Recovered", "usd2"), ("written_off", "Written off", "usd2")],
     "sort": "denied"},
    {"id": "revenue", "view": "x_revenue", "label": "Charges and revenue by payer", "grain": "Accounts by discharge or visit month since 1 Jul 2024",
     "dims": [("month", "Month of service", "chron"), ("hospital", "Hospital", "fixed"), ("payer", "Payer", "value"), ("patient_class", "Patient class", "value")],
     "derived": [("fiscal_year", "Fiscal year", "month"), ("fin_class", "Financial class", "payer")],
     "measures": [("accounts", "Accounts", "sum(accounts)", "int", None), ("gross_charges", "Gross charges", "sum(gross_charges)", "usd", None),
                  ("expected_payment", "Net revenue (expected payment)", "sum(expected_payment)", "usd", None),
                  ("contractual", "Contractual allowance", "sum(contractual)", "usd", None), ("patient_resp", "Patient responsibility", "sum(patient_resp)", "usd", None),
                  ("ip_cases", "Inpatient cases", "sum(ip_cases)", "int", "ip_cases"), ("drg_weight_sum", "Sum of DRG weights", "sum(drg_weight_sum)", "number", "ip_cases"),
                  ("los_days", "Inpatient days", "sum(los_days)", "int", "ip_cases")],
     "ratios": [("net_to_gross", "Net revenue as a share of charges", "expected_payment", "gross_charges", "pct"),
                ("cmi", "Case mix index", "drg_weight_sum", "ip_cases", "num3"), ("alos", "Average length of stay", "los_days", "ip_cases", "num1")],
     "detail": [("account_id", "Account", "id"), ("patient_name", "Patient", "text"), ("hospital", "Hospital", "text"), ("payer", "Payer", "text"),
                ("patient_class", "Class", "text"), ("code", "DRG or code", "text"), ("service", "Service", "text"), ("attending_name", "Attending", "text"),
                ("service_date", "Service date", "date"), ("gross_charges", "Charges", "usd2"), ("expected_payment", "Expected payment", "usd2"),
                ("patient_resp", "Patient share", "usd2"), ("status", "Status today", "text"), ("balance", "Balance", "usd2")],
     "sort": "gross_charges"},
    {"id": "service", "view": "x_service", "label": "Charges and revenue by service line", "grain": "Accounts by fiscal quarter of discharge or visit since 1 Jul 2024",
     "dims": [("quarter", "Fiscal quarter", "chron"), ("hospital", "Hospital", "fixed"), ("fin_class", "Financial class", "value"),
              ("patient_class", "Patient class", "value"), ("service_line", "Service line", "value")],
     "derived": [("fiscal_year", "Fiscal year", "quarter")],
     "measures": [("accounts", "Accounts", "sum(accounts)", "int", None), ("gross_charges", "Gross charges", "sum(gross_charges)", "usd", None),
                  ("expected_payment", "Net revenue (expected payment)", "sum(expected_payment)", "usd", None),
                  ("contractual", "Contractual allowance", "sum(contractual)", "usd", None), ("ip_cases", "Inpatient cases", "sum(ip_cases)", "int", "ip_cases"),
                  ("drg_weight_sum", "Sum of DRG weights", "sum(drg_weight_sum)", "number", "ip_cases"), ("los_days", "Inpatient days", "sum(los_days)", "int", "ip_cases")],
     "ratios": [("net_to_gross", "Net revenue as a share of charges", "expected_payment", "gross_charges", "pct"),
                ("cmi", "Case mix index", "drg_weight_sum", "ip_cases", "num3"), ("alos", "Average length of stay", "los_days", "ip_cases", "num1")],
     "detail": [("account_id", "Account", "id"), ("patient_name", "Patient", "text"), ("hospital", "Hospital", "text"), ("payer", "Payer", "text"),
                ("patient_class", "Class", "text"), ("service_line", "Service line", "text"), ("code", "DRG or code", "text"), ("service", "Service", "text"),
                ("attending_name", "Attending", "text"), ("service_date", "Service date", "date"), ("gross_charges", "Charges", "usd2"),
                ("expected_payment", "Expected payment", "usd2"), ("status", "Status today", "text")],
     "sort": "gross_charges"},
    {"id": "claims", "view": "x_claims", "label": "Claims", "grain": "Original claims submitted since 1 Jul 2024, by submission month",
     "dims": [("month", "Month submitted", "chron"), ("hospital", "Hospital", "fixed"), ("payer", "Payer", "value"), ("patient_class", "Patient class", "value")],
     "derived": [("fiscal_year", "Fiscal year", "month"), ("fin_class", "Financial class", "payer"), ("form", "Claim form", "patient_class")],
     "measures": [("claims", "Claims", "sum(claims)", "int", None), ("billed_amt", "Billed", "sum(billed_amt)", "usd", None),
                  ("expected_amt", "Expected", "sum(expected_amt)", "usd", None), ("clean", "Clean on first pass", "sum(clean)", "int", "clean"),
                  ("denied_n", "Denied", "sum(denied_n)", "int", "denied_n"), ("rejected_n", "Rejected", "sum(rejected_n)", "int", "rejected_n"),
                  ("edited_n", "Held for edits", "sum(edited_n)", "int", "edited_n")],
     "ratios": [("clean_rate", "Clean claim rate", "clean", "claims", "pct"), ("denial_rate", "Initial denial rate", "denied_n", "claims", "pct"),
                ("rejection_rate", "Rejection rate", "rejected_n", "claims", "pct")],
     "detail": [("claim_id", "Claim", "id"), ("account_id", "Account", "id"), ("patient_name", "Patient", "text"), ("hospital", "Hospital", "text"),
                ("payer", "Payer", "text"), ("form", "Form", "text"), ("outcome", "First pass", "text"), ("edit_type", "Edit", "text"),
                ("denial_category", "Denial", "text"), ("submit_date", "Submitted", "date"), ("adjudicated_date", "Decided", "date"),
                ("billed_amt", "Billed", "usd2"), ("expected_amt", "Expected", "usd2"), ("status", "Status", "text")],
     "sort": "billed_amt"},
    {"id": "ledger", "view": "x_ledger", "label": "Transactions", "grain": "Charges, payments and adjustments posted since 1 Jul 2024, by posting month",
     "dims": [("month", "Month posted", "chron"), ("hospital", "Hospital", "fixed"), ("payer", "Payer", "value"), ("flow", "Transaction type", "value")],
     "derived": [("fiscal_year", "Fiscal year", "month"), ("fin_class", "Financial class", "payer"), ("kind", "Kind", "flow")],
     "measures": [("amount", "Amount", "sum(amount)", "usd", None)],
     "ratios": [],
     "detail": [("posting_date", "Posted", "date"), ("hospital", "Hospital", "text"), ("payer", "Payer", "text"), ("fin_class", "Financial class", "text"),
                ("flow", "Transaction type", "text"), ("kind", "Kind", "text"), ("amount", "Amount", "usd2")],
     "sort": "posting_date"},
    {"id": "work", "view": "x_work", "label": "Work items", "grain": "Open work queue items on the as-of day",
     "dims": [("queue", "Work queue", "value"), ("hospital", "Hospital", "fixed"), ("payer", "Payer", "value"), ("due", "Deadline", DUE), ("age", "Age", AGE)],
     "derived": [("team", "Team", "queue")],
     "measures": [("items", "Items", "sum(items)", "int", None), ("amount", "Dollars at stake", "sum(amount)", "usd", None),
                  ("expected_value", "Expected value", "sum(expected_value)", "usd", None)],
     "ratios": [],
     "detail": [("item_id", "Item", "id"), ("account_id", "Account", "id"), ("patient_name", "Patient", "text"), ("queue", "Queue", "text"),
                ("hospital", "Hospital", "text"), ("payer", "Payer", "text"), ("service_desc", "Service", "text"), ("reason", "Reason", "text"),
                ("next_step", "Next step", "text"), ("deadline", "Deadline", "date"), ("days_left", "Days left", "int"), ("amount", "At stake", "usd2"),
                ("expected_value", "Expected value", "usd2")],
     "sort": "priority"},
    {"id": "patient", "view": "x_patient", "label": "Patient balances", "grain": "Accounts with a patient balance on the as-of day",
     "dims": [("hospital", "Hospital", "fixed"), ("fin_class", "Financial class", "value"), ("plan_type", "Plan type", "value"),
              ("segment", "Likelihood segment", "value"), ("balance_band", "Balance", BAL_BAND), ("payment_plan", "Payment plan", "value"),
              ("portal", "Patient portal", "value")],
     "derived": [],
     "measures": [("accounts", "Accounts", "sum(accounts)", "int", None), ("patient_balance", "Patient balance", "sum(patient_balance)", "usd", None),
                  ("expected", "Expected to collect", "sum(expected)", "usd", None)],
     "ratios": [("collect_rate", "Expected share collected", "expected", "patient_balance", "pct")],
     "detail": [("account_id", "Account", "id"), ("patient_name", "Patient", "text"), ("hospital", "Hospital", "text"), ("fin_class", "Financial class", "text"),
                ("plan_type", "Plan", "text"), ("segment", "Segment", "text"), ("pay_probability", "Chance of paying", "pct"),
                ("service_date", "Service date", "date"), ("status", "Status", "text"), ("patient_balance", "Balance", "usd2")],
     "sort": "patient_balance"},
]

# Detail columns the server lists only when a request sends "extra": true, so the shipped Explore keeps its columns. With
# them, a row of the work cube carries every field of a work item in data.js (work.items).
EXTRA = {
    "work": [("probability", "Chance it pays off", "pct"), ("patient_class", "Class", "text"), ("age_days", "Days since service", "int"),
             ("facility_code", "Hospital code", "text"), ("wq_id", "Queue id", "text"), ("denial_id", "Denial", "id"),
             ("service", "DRG or code", "text"), ("team", "Team", "text"), ("service_date", "Service date", "date"),
             ("priority", "Priority", "number"), ("chart_linked", "Epic patient", "bool")],
}

# Starting points that match the pivots and reports revenue cycle analysts build by hand (Explore's saved views)
PRESETS = [
    {"id": "atb", "label": "Aged trial balance", "cube": "ar", "rows": ["fin_class", "payer"], "cols": "aging", "measure": "balance",
     "who": "Finance and the business office, at month-end"},
    {"id": "ar-status", "label": "Receivables by where they sit", "cube": "ar", "rows": ["status", "hospital"], "cols": "aging", "measure": "balance",
     "who": "VP revenue cycle"},
    {"id": "denials-payer-reason", "label": "Denials by payer and reason code", "cube": "denials", "rows": ["payer", "reason"], "cols": "fiscal_year",
     "measure": "denied", "who": "Denials management, managed care"},
    {"id": "denials-owner", "label": "Preventable denials by owning team", "cube": "denials", "rows": ["owner", "category"], "cols": "preventable",
     "measure": "denied", "filters": {"fiscal_year": ["FY2026"]}, "who": "Revenue cycle leadership"},
    {"id": "denials-trend", "label": "Denials by category and month", "cube": "denials", "rows": ["category"], "cols": "month", "measure": "denials",
     "filters": {"fiscal_year": ["FY2026"]}, "who": "Denials prevention committee"},
    {"id": "gross-to-net", "label": "Gross to net by hospital", "cube": "revenue", "rows": ["hospital", "patient_class"], "cols": "fiscal_year",
     "measure": "net_to_gross", "who": "Finance"},
    {"id": "payer-mix", "label": "Payer mix by hospital", "cube": "revenue", "rows": ["fin_class", "payer"], "cols": "hospital", "measure": "expected_payment",
     "filters": {"fiscal_year": ["FY2026"]}, "who": "CFO, managed care"},
    {"id": "cmi", "label": "Case mix index by service line and hospital", "cube": "service", "rows": ["service_line"], "cols": "hospital", "measure": "cmi",
     "filters": {"fiscal_year": ["FY2026"], "patient_class": ["Inpatient"]}, "who": "HIM and CDI"},
    {"id": "clean-claims", "label": "Clean claim rate by payer", "cube": "claims", "rows": ["payer"], "cols": "fiscal_year", "measure": "clean_rate",
     "who": "Billing"},
    {"id": "cash-month", "label": "Cash by payer and month", "cube": "ledger", "rows": ["fin_class", "payer"], "cols": "month", "measure": "amount",
     "filters": {"kind": ["Cash"], "fiscal_year": ["FY2026"]}, "who": "Finance, cash posting"},
    {"id": "writeoffs", "label": "Write-offs by type and hospital", "cube": "ledger", "rows": ["flow", "hospital"], "cols": "fiscal_year", "measure": "amount",
     "filters": {"kind": ["Adjustment"]}, "who": "Finance, at month-end"},
    {"id": "work-aging", "label": "Work queue aging by team", "cube": "work", "rows": ["team", "queue"], "cols": "due", "measure": "items",
     "who": "Business office managers"},
    {"id": "patient-segments", "label": "Patient balances by segment", "cube": "patient", "rows": ["segment", "fin_class"], "cols": "balance_band",
     "measure": "patient_balance", "who": "Patient financial services"},
]


def create_views(con) -> None:
    for name, sql in VIEWS.items():
        con.execute(f"CREATE OR REPLACE VIEW {name} AS {sql}")


def _order(values: list, spec, totals: dict | None) -> list:
    if isinstance(spec, list):
        return [v for v in spec if v in values] + sorted(v for v in values if v not in spec)
    if spec == "chron":
        return sorted(values)
    if spec == "fixed" and totals is not None:
        return sorted(values, key=lambda v: -totals.get(v, 0))
    if spec == "value" and totals is not None:
        return sorted(values, key=lambda v: (v in ("Other", "None", "Not scored"), -totals.get(v, 0)))
    return sorted(values)


def _exact(sql: str) -> str:
    """sum(x) as an exact decimal sum. A double sum depends on the order DuckDB's threads add the rows in, so a cell that
    lands near half a unit rounds one way in one build and the other way in the next."""
    return re.sub(r"\bsum\((\w+)\)", r"sum(CAST(\1 AS DECIMAL(38, 10)))", sql)


def build(con) -> dict:
    """Cube payloads for assets/explore.js, built from the views."""
    out = []
    for c in CUBES:
        dim_ids = [d[0] for d in c["dims"]]
        meas = ", ".join(f"{_exact(sql)} AS {mid}" for mid, _, sql, _, _ in c["measures"])
        df = con.execute(f"SELECT {', '.join(dim_ids)}, {meas} FROM {c['view']} GROUP BY ALL ORDER BY {', '.join(dim_ids)}").df()
        first = c["measures"][1][0] if len(c["measures"]) > 1 else c["measures"][0][0]
        dims = []
        for did, label, spec in c["dims"]:
            df[did] = df[did].fillna("Other").astype(str)
            totals = df.groupby(did)[first].sum().abs().to_dict()
            values = _order(list(totals), spec, totals)
            dims.append({"id": did, "label": label, "values": values})
            df[did] = df[did].map({v: i for i, v in enumerate(values)})
        derived = []
        for did, label, base in c["derived"]:
            pairs = con.execute(f"SELECT DISTINCT {base}, {did} FROM {c['view']}").df()
            pairs[base] = pairs[base].fillna("Other").astype(str)
            bvals = next(d for d in dims if d["id"] == base)["values"]
            if pairs[base].duplicated().any():
                raise ValueError(f"{c['id']}: {did} is not determined by {base}")
            m = dict(zip(pairs[base], pairs[did].fillna("Other").astype(str)))
            dvals = _order(sorted(set(m.values())), "chron" if did == "fiscal_year" else "alpha", None)
            derived.append({"id": did, "label": label, "from": base, "values": dvals, "map": [dvals.index(m.get(v, "Other")) if m.get(v, "Other") in dvals else 0 for v in bvals]})
        rows = []
        mcols = [m[0] for m in c["measures"]]
        for rec in df[dim_ids + mcols].itertuples(index=False):
            r = [int(x) for x in rec[:len(dim_ids)]]
            for (mid, _, _, fmt, _), v in zip(c["measures"], rec[len(dim_ids):]):
                v = 0.0 if pd.isna(v) else float(v)
                r.append(int(round(v)) if fmt in ("usd", "int") else round(v, 3))
            rows.append(r)
        out.append({"id": c["id"], "label": c["label"], "grain": c["grain"], "dims": dims, "derived": derived,
                    "measures": [{"id": m[0], "label": m[1], "fmt": m[3], **({"flag": m[4]} if m[4] else {})} for m in c["measures"]],
                    "ratios": [{"id": r[0], "label": r[1], "num": r[2], "den": r[3], "fmt": r[4]} for r in c["ratios"]],
                    "detail": [{"id": d[0], "label": d[1], "type": d[2]} for d in c["detail"]], "sort": c["sort"], "rows": rows})
    return {"cubes": out, "presets": PRESETS}


def write_meta(con) -> None:
    """explore_meta tells the server which columns of each view it may filter on, which columns to list and which extra
    columns to list on request."""
    recs = []
    for c in CUBES:
        for i, d in enumerate(c["dims"]):
            recs.append((c["id"], c["view"], "dim", d[0], d[1], "text", i, None))
        for i, d in enumerate(c["derived"]):
            recs.append((c["id"], c["view"], "dim", d[0], d[1], "text", 100 + i, None))
        for i, d in enumerate(c["detail"]):
            recs.append((c["id"], c["view"], "detail", d[0], d[1], d[2], i, None))
        for i, d in enumerate(EXTRA.get(c["id"], [])):
            recs.append((c["id"], c["view"], "extra", d[0], d[1], d[2], i, None))
        for i, m in enumerate(c["measures"]):
            recs.append((c["id"], c["view"], "measure", m[0], m[1], m[3], i, m[2]))
            if m[4]:
                recs.append((c["id"], c["view"], "flag", m[4], m[0], "int", i, None))
        for i, r in enumerate(c["ratios"]):
            num = next(m[2] for m in c["measures"] if m[0] == r[2])
            den = next(m[2] for m in c["measures"] if m[0] == r[3])
            recs.append((c["id"], c["view"], "ratio", r[0], r[1], r[4], i, f"({num}) / nullif({den}, 0)"))
        recs.append((c["id"], c["view"], "sort", c["sort"], c["sort"], "text", 0, None))
        recs.append((c["id"], c["view"], "cube", c["id"], c["label"], "text", 0, c["grain"]))
    df = pd.DataFrame(recs, columns=["cube", "view", "kind", "col", "label", "type", "ord", "expr"])
    con.register("_meta", df)
    con.execute("CREATE OR REPLACE TABLE explore_meta AS SELECT * FROM _meta")
    con.unregister("_meta")


def js(payload: dict) -> str:
    return "window.RCM_EXPLORE = " + json.dumps(payload, separators=(",", ":"), ensure_ascii=False) + ";\n"
