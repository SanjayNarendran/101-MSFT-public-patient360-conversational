"""A claim as documents: a readable form (UB-04 for an 837I, CMS-1500 for an 837P) and the X12 837 text.

Both are built from the claim the claims API keeps (ccc.actions.claims): its parties, dates, diagnoses with POA,
procedures and service lines. Everything is simulated: the identifiers (NPIs, tax ids, member ids, interchange control
numbers) are generated to look right and say so, and the form carries a Simulated label. The HTML is self-contained (no
external assets) in Patient 360's fonts and light colours, so a panel can show it as it is.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import html as _html
from typing import Any

# Patient 360's type and light palette (apps/patient360/src/atlas.css).
FONT = "'Fira Sans', system-ui, -apple-system, 'Segoe UI', sans-serif"
FONT_DISPLAY = "'Fira Sans Condensed', 'Fira Sans', system-ui, sans-serif"
FONT_MONO = "'Fira Mono', ui-monospace, Menlo, monospace"
BG, LINE, LINE_STRONG, INK, INK_2, INK_3, ACCENT = ("#faf9f5", "#dedacd", "#c9c4b4", "#141413", "#57564f", "#85837a",
                                                    "#b0450a")
FREQUENCY = {"1": "Original", "7": "Replacement of a prior claim", "8": "Void of a prior claim"}
FILING = {"medicare": "MB", "medicare_advantage": "16", "medicaid": "MC", "medicaid_managed": "MC",
          "commercial": "CI", "self_pay": "ZZ"}


def _digits(seed: str, n: int) -> str:
    return str(int(hashlib.sha1(seed.encode()).hexdigest(), 16))[:n].rjust(n, "0")


def npi(seed: str) -> str:
    """A 10-digit NPI that passes the NPI check digit (Luhn over 80840 + the first nine digits), made up from a seed."""
    body = "1" + _digits(f"npi|{seed}", 8)
    total = 24  # the 80840 prefix's contribution
    for i, ch in enumerate(reversed(body)):
        d = int(ch)
        if i % 2 == 0:
            d *= 2
            d = d - 9 if d > 9 else d
        total += d
    return body + str((10 - total % 10) % 10)


def tax_id(seed: str) -> str:
    d = _digits(f"ein|{seed}", 9)
    return f"{d[:2]}-{d[2:]}"


def _ymd(x: Any) -> str:
    if not x:
        return ""
    s = str(x)[:10]
    return s.replace("-", "")


def _mdy(x: Any) -> str:
    if not x:
        return ""
    s = str(x)[:10]
    try:
        return dt.date.fromisoformat(s).strftime("%m/%d/%Y")
    except ValueError:
        return s


def _money(x: Any) -> str:
    return f"{float(x or 0):,.2f}"


def _e(x: Any) -> str:
    return _html.escape("" if x is None else str(x))


def _raw(code: str | None) -> str:
    return (code or "").replace(".", "")


# --- X12 837 ------------------------------------------------------------------------------------------------------------
INCOMPLETE = "Incomplete: no itemized charges"


def service_lines(claim: dict) -> list[dict]:
    return [ln for ln in claim.get("lines") or [] if ln.get("kind") == "service" and ln.get("change") != "removed"]


def complete(claim: dict) -> bool:
    """An 837 needs at least one service line (loop 2400): a facility claim without its itemized charges isn't one."""
    return bool(service_lines(claim))


def expected_payment(claim: dict) -> Any:
    """What the engines price the claim at (payment.expected)."""
    pay = claim.get("payment") or {}
    return pay["expected"] if "expected" in pay else None


def _units(ln: dict) -> tuple[str, Any]:
    """(unit qualifier, quantity): anesthesia in minutes (MJ), everything else in units (UN)."""
    return ("MJ", ln["minutes"]) if ln.get("minutes") else ("UN", ln.get("units") or 1)


def _hi(qual_first: str, qual_rest: str, lines: list[dict], value) -> list[str]:
    """HI segments of up to 12 codes each, the first code with qual_first and the others with qual_rest."""
    parts = [f"{qual_first if i == 0 else qual_rest}:{value(ln)}" for i, ln in enumerate(lines)]
    return ["HI*" + "*".join(parts[i:i + 12]) for i in range(0, len(parts), 12)]


def x12(claim: dict, when: dt.datetime | None = None) -> str:
    """The claim as X12 837 text (005010X223A2 for an 837I, 005010X222A1 for an 837P), one segment per line. A facility
    claim without itemized charges has no 837 yet: the text says so instead."""
    if not complete(claim):
        return (f"{INCOMPLETE}. An 837 needs at least one service line (loop 2400), so claim {claim.get('claim_id')} "
                f"isn't built until its charge lines are on the account.\n")
    when = when or dt.datetime.now().replace(microsecond=0)
    kind = claim.get("kind") or "837P"
    inst = kind == "837I"
    impl = "005010X223A2" if inst else "005010X222A1"
    p = claim.get("parties") or {}
    pat, billing, payer = p.get("patient") or {}, p.get("billing") or {}, p.get("payer") or {}
    home = pat.get("address") or {}
    ctl = _digits(f"isa|{claim.get('claim_id')}|{claim.get('version')}|{when.isoformat()}", 9)
    gs = str(int(ctl) % 100000)
    seg: list[str] = [
        f"ISA*00*          *00*          *ZZ*{'CCCSIM':<15}*ZZ*{'CLEARINGHOUSE':<15}*{when:%y%m%d}*{when:%H%M}*^*00501*"
        f"{ctl}*0*T*:",
        f"GS*HC*CCCSIM*CLEARINGHOUSE*{when:%Y%m%d}*{when:%H%M}*{gs}*X*{impl}",
        f"ST*837*0001*{impl}",
        f"BHT*0019*00*{claim.get('claim_id')}*{when:%Y%m%d}*{when:%H%M}*CH",
        f"NM1*41*2*{(billing.get('name') or 'BILLING PROVIDER').upper()}*****46*CCCSIM",
        "PER*IC*BILLING OFFICE*TE*7045550100",
        "NM1*40*2*CLEARINGHOUSE (SIMULATED)*****46*CLEARINGHOUSE",
        "HL*1**20*1",
        f"NM1*85*2*{(billing.get('name') or 'BILLING PROVIDER').upper()}*****XX*{billing.get('npi')}",
        f"N3*{(billing.get('street') or '100 MAIN ST').upper()}",
        f"N4*{(billing.get('city') or 'CHARLOTTE').upper()}*{billing.get('state') or 'NC'}*{billing.get('zip') or '28204'}",
        f"REF*EI*{(billing.get('tax_id') or '').replace('-', '')}",
        "HL*2*1*22*0",
        f"SBR*P*18*******{FILING.get(payer.get('kind') or '', 'CI')}",
        f"NM1*IL*1*{(pat.get('last') or '').upper()}*{(pat.get('first') or '').upper()}****MI*{pat.get('member_id')}",
        f"N3*{(home.get('street') or '').upper()}",
        f"N4*{(home.get('city') or '').upper()}*{home.get('state') or 'NC'}*{home.get('zip') or ''}",
        f"DMG*D8*{_ymd(pat.get('birth_date'))}*{(pat.get('sex') or 'U')[:1]}",
        f"NM1*PR*2*{(payer.get('name') or 'PAYER').upper()}*****PI*{(payer.get('id') or 'PAYER').upper()}",
    ]
    freq = claim.get("frequency") or "1"
    pos = claim.get("place_of_service") or "11"
    if inst:
        tob = claim.get("type_of_bill") or "0111"
        seg.append(f"CLM*{claim.get('claim_id')}*{_money(claim.get('billed')).replace(',', '')}***{tob[1:3]}:A:{freq}"
                   f"**A*Y*Y")
        seg.append(f"DTP*434*RD8*{_ymd(claim.get('statement_from'))}-{_ymd(claim.get('statement_to'))}")
        adm = claim.get("admission") or {}
        if adm.get("date"):
            seg.append(f"DTP*435*DT*{_ymd(adm.get('date'))}{adm.get('hour') or '0000'}")
        seg.append(f"CL1*{adm.get('type') or '1'}*{adm.get('source') or '1'}*{adm.get('status') or '01'}")
    else:
        seg.append(f"CLM*{claim.get('claim_id')}*{_money(claim.get('billed')).replace(',', '')}***{pos}:B:{freq}"
                   f"*Y*A*Y*Y")
    if freq in ("7", "8"):
        seg.append(f"REF*F8*{claim.get('original_payer_claim_number') or ''}")
    dx = [ln for ln in claim.get("lines") or [] if ln.get("kind") == "dx" and ln.get("change") != "removed"]
    px = [ln for ln in claim.get("lines") or [] if ln.get("kind") == "px" and ln.get("change") != "removed"]
    if inst:
        # 837I: the principal (ABK), the admitting diagnosis on an inpatient claim (ABJ), the other diagnoses (ABF),
        # the principal procedure (BBR) and the other procedures (BBQ), each in segments of their own.
        def code_poa(ln: dict) -> str:
            return _raw(ln.get("code")) + (f":::::::{ln['poa']}" if ln.get("poa") else "")
        inpatient = str(claim.get("type_of_bill") or "0111")[:3] in ("011", "012")
        if dx:
            seg += _hi("ABK", "ABK", dx[:1], code_poa)
            if inpatient:
                adm_dx = claim.get("admitting_dx") or _raw(dx[0].get("code"))
                seg.append(f"HI*ABJ:{adm_dx}")
            seg += _hi("ABF", "ABF", dx[1:25], code_poa)
        if px:
            seg += _hi("BBR", "BBR", px[:1], lambda ln: f"{_raw(ln.get('code'))}:D8:{_ymd(ln.get('dos'))}")
            seg += _hi("BBQ", "BBQ", px[1:25], lambda ln: f"{_raw(ln.get('code'))}:D8:{_ymd(ln.get('dos'))}")
    elif dx:
        seg += _hi("ABK", "ABF", dx[:12], lambda ln: _raw(ln.get("code")))
    prov = p.get("attending" if inst else "rendering") or {}
    if prov.get("npi"):
        seg.append(f"NM1*{'71' if inst else '82'}*1*{(prov.get('last') or '').upper()}*{(prov.get('first') or '').upper()}"
                   f"****XX*{prov['npi']}")
    op = p.get("operating") if inst else None
    if op and op.get("npi"):
        seg.append(f"NM1*72*1*{(op.get('last') or '').upper()}*{(op.get('first') or '').upper()}****XX*{op['npi']}")
    for i, ln in enumerate(service_lines(claim), 1):
        mods = ":".join(ln.get("modifiers") or [])
        code = f"HC:{ln.get('code')}" + (f":{mods}" if mods else "") if ln.get("code") else ""
        unit, qty = _units(ln)
        seg.append(f"LX*{i}")
        if inst:
            seg.append(f"SV2*{ln.get('revenue_code') or '0001'}*{code}*{_money(ln.get('charge')).replace(',', '')}*"
                       f"{unit}*{qty}")
        else:
            ptr = ":".join(str(x) for x in (ln.get("pointers") or [1])[:4])
            line_pos = ln.get("place_of_service") if ln.get("place_of_service") not in (None, "", pos) else ""
            seg.append(f"SV1*{code}*{_money(ln.get('charge')).replace(',', '')}*{unit}*{qty}*{line_pos}**{ptr}")
        if ln.get("dos"):
            seg.append(f"DTP*472*D8*{_ymd(ln.get('dos'))}")
    n_st = len(seg) - 2  # ST through SE
    seg.append(f"SE*{n_st + 1}*0001")
    seg += [f"GE*1*{gs}", f"IEA*1*{ctl}"]
    return "\n".join(s + "~" for s in seg)


# --- the readable form --------------------------------------------------------------------------------------------------
CSS = f"""
*{{box-sizing:border-box}}
body{{margin:0;background:{BG};color:{INK};font:13px/1.45 {FONT};-webkit-font-smoothing:antialiased}}
.form{{max-width:980px;margin:0 auto;padding:20px 22px 28px}}
.top{{display:flex;justify-content:space-between;align-items:baseline;gap:16px;border-bottom:1px solid {LINE_STRONG};
padding-bottom:10px;margin-bottom:14px}}
h1{{font:600 19px/1.2 {FONT_DISPLAY};margin:0}}
.sub{{color:{INK_2};margin-top:3px}}
.sim{{font:600 11px/1 {FONT};letter-spacing:.04em;text-transform:uppercase;color:{ACCENT};border:1px solid {ACCENT};
border-radius:3px;padding:4px 7px;white-space:nowrap}}
.grid{{display:grid;grid-template-columns:repeat(6,1fr);border-top:1px solid {LINE};border-left:1px solid {LINE}}}
.box{{border-right:1px solid {LINE};border-bottom:1px solid {LINE};padding:5px 7px 6px;min-height:44px}}
.box .fl{{display:block;font:500 10.5px/1.3 {FONT};color:{INK_3};text-transform:uppercase;letter-spacing:.03em}}
.box .v{{display:block;margin-top:2px}}
.w2{{grid-column:span 2}}.w3{{grid-column:span 3}}.w4{{grid-column:span 4}}.w6{{grid-column:span 6}}
h2{{font:600 14px/1.3 {FONT_DISPLAY};margin:18px 0 6px}}
table{{width:100%;border-collapse:collapse}}
th{{text-align:left;font:500 10.5px/1.3 {FONT};color:{INK_3};text-transform:uppercase;letter-spacing:.03em;
border-bottom:1px solid {LINE_STRONG};padding:5px 6px}}
td{{border-bottom:1px solid {LINE};padding:5px 6px;vertical-align:top}}
td.n,th.n{{text-align:right;font-variant-numeric:tabular-nums}}
.code{{font-family:{FONT_MONO};font-size:12px}}
.muted{{color:{INK_2}}}
.chg{{font:500 11px/1 {FONT};color:{ACCENT};white-space:nowrap}}
tr.removed td{{color:{INK_3};text-decoration:line-through}}
tr.removed td.note{{text-decoration:none}}
.foot{{margin-top:16px;color:{INK_2};font-size:12px;border-top:1px solid {LINE};padding-top:8px}}
.incomplete{{margin:0 0 14px;padding:8px 10px;border:1px solid {ACCENT};border-radius:3px;color:{INK}}}
.incomplete strong{{color:{ACCENT}}}
"""


def _box(fl: str, label: str, value: Any, cls: str = "") -> str:
    return (f'<div class="box {cls}"><span class="fl">{_e(fl)} {_e(label)}</span>'
            f'<span class="v">{_e(value) if value not in (None, "") else "&nbsp;"}</span></div>')


def _change(ln: dict) -> str:
    word = {"added": "Added", "removed": "Removed", "changed": "Changed"}.get(ln.get("change") or "")
    if not word:
        return ""
    note = f" · {_e(ln.get('note'))}" if ln.get("note") and ln.get("note") != word else ""
    return f'<span class="chg">{word}</span>{note}'


def _rows(lines: list[dict], cols: list[tuple[str, str, Any]]) -> str:
    out = []
    for ln in lines:
        cls = ' class="removed"' if ln.get("change") == "removed" else ""
        cells = []
        for _h, kind, get in cols:
            v = get(ln)
            klass = {"n": ' class="n"', "code": ' class="code"', "note": ' class="note"'}.get(kind, "")
            cells.append(f"<td{klass}>{v}</td>")
        out.append(f"<tr{cls}>{''.join(cells)}</tr>")
    num = ' class="n"'
    head = "".join(f"<th{num if k == 'n' else ''}>{_e(h)}</th>" for h, k, _ in cols)
    return f"<table><thead><tr>{head}</tr></thead><tbody>{''.join(out)}</tbody></table>"


def html(claim: dict) -> str:
    """The claim as a readable form: UB-04 boxes for an 837I, CMS-1500 boxes for an 837P, labelled Simulated."""
    inst = claim.get("kind") == "837I"
    p = claim.get("parties") or {}
    pat, billing, payer = p.get("patient") or {}, p.get("billing") or {}, p.get("payer") or {}
    prov = p.get("attending" if inst else "rendering") or {}
    freq = claim.get("frequency") or "1"
    lines = claim.get("lines") or []
    dx = [ln for ln in lines if ln.get("kind") == "dx"]
    px = [ln for ln in lines if ln.get("kind") == "px"]
    sv = [ln for ln in lines if ln.get("kind") == "service"]
    home = pat.get("address") or {}
    address = ", ".join(x for x in (home.get("street"), home.get("city"),
                                    " ".join(x for x in (home.get("state"), home.get("zip")) if x)) if x)
    op = p.get("operating") if inst else None
    form = "UB-04" if inst else "CMS-1500"
    status = claim.get("status_label") or claim.get("status") or ""
    title = f"{form} claim {claim.get('claim_id')}" + (f", version {claim['version']}" if claim.get("version", 1) > 1
                                                       else "")
    ver = ({"7": "Replaces", "8": "Voids"}[freq] + f" claim {claim.get('original_claim_id')} (payer claim "
           f"{claim.get('original_payer_claim_number') or 'number missing'})" if freq in ("7", "8") else
           FREQUENCY.get(freq, freq) + " claim")
    top = (f'<div class="top"><div><h1>{_e(title)}</h1><div class="sub">{_e(ver)} · {_e(status)}</div></div>'
           f'<span class="sim">Simulated</span></div>')
    if not complete(claim):
        top += (f'<div class="incomplete"><strong>{INCOMPLETE}.</strong> A facility claim needs its charge lines '
                f'(revenue codes, units and charges) before it can go out, so this one can\'t be submitted yet.</div>')
    inpatient = inst and str(claim.get("type_of_bill") or "0111")[:3] in ("011", "012")
    first = "Principal" if inpatient or not inst else "First-listed"

    def dx_place(ln: dict) -> str:
        n = int(ln.get("seq") or 1)
        place = first if n == 1 else chr(64 + min(n - 1, 26))
        return _e(f"Was {place.lower() if n == 1 else place}" if ln.get("change") == "removed" else place)
    if inst:
        adm = claim.get("admission") or {}
        grid = "".join([
            _box("1", "Billing provider", billing.get("name"), "w2"),
            _box("56", "Billing provider NPI", billing.get("npi")),
            _box("3a", "Patient control no.", claim.get("har")),
            _box("3b", "Medical record no.", pat.get("mrn")),
            _box("4", "Type of bill", claim.get("type_of_bill")),
            _box("5", "Federal tax no.", billing.get("tax_id")),
            _box("6", "Statement covers", f"{_mdy(claim.get('statement_from'))} to {_mdy(claim.get('statement_to'))}",
                 "w2"),
            _box("8", "Patient name", pat.get("name"), "w2"),
            _box("9", "Patient address", address, "w2"),
            _box("10", "Birth date", _mdy(pat.get("birth_date"))),
            _box("11", "Sex", pat.get("sex")),
            _box("12", "Admission date", _mdy(adm.get("date"))),
            _box("14", "Admission type", adm.get("type")),
            _box("15", "Point of origin", adm.get("source")),
            _box("17", "Discharge status", adm.get("status")),
            _box("50", "Payer", payer.get("name"), "w2"),
            _box("60", "Insured's unique id", pat.get("member_id"), "w2"),
            _box("64", "Document control no.", claim.get("original_payer_claim_number") if freq in ("7", "8") else ""),
            _box("66", "Diagnosis version", "0 (ICD-10)"),
            _box("76", "Attending", f"{prov.get('name') or ''}, NPI {prov.get('npi') or ''}", "w2"),
            _box("77", "Operating", f"{op.get('name') or ''}, NPI {op.get('npi') or ''}" if op else "", "w2"),
            _box("47", "Total charges", _money(claim.get("billed"))),
            _box("", "Expected payment", _money(expected_payment(claim))),
        ])
        body = [f'<div class="grid">{grid}</div>', "<h2>Service lines (FL 42 to 47)</h2>"]
        if not sv:
            body.append(f'<p class="muted">{INCOMPLETE}.</p>')
        else:
            body += [_rows(sv, [
                ("Line", "n", lambda ln: _e(ln.get("seq"))), ("Rev. code", "code", lambda ln: _e(ln.get("revenue_code"))),
                ("HCPCS", "code", lambda ln: _e(" ".join([ln.get("code") or "", *(ln.get("modifiers") or [])]))),
                ("Description", "", lambda ln: _e(ln.get("label"))), ("Service date", "", lambda ln: _e(_mdy(ln.get("dos")))),
                ("Units", "n", lambda ln: _e(ln.get("units"))), ("Charges", "n", lambda ln: _e(_money(ln.get("charge")))),
                ("", "note", _change)])]
        cols = [("", "", dx_place), ("Code", "code", lambda ln: _e(ln.get("code"))),
                ("Description", "", lambda ln: _e(ln.get("label")))]
        if inpatient:
            cols.append(("POA", "", lambda ln: _e(ln.get("poa") or "")))
        body += [f"<h2>Diagnoses (FL 67{', with present on admission' if inpatient else ''})</h2>",
                 _rows(dx, cols + [("", "note", _change)])]
        if px:
            body += ["<h2>Procedures (FL 74, ICD-10-PCS)</h2>", _rows(px, [
                ("", "", lambda ln: "Principal" if ln.get("seq") == 1 else "Other"),
                ("Code", "code", lambda ln: _e(ln.get("code"))), ("Description", "", lambda ln: _e(ln.get("label"))),
                ("Date", "", lambda ln: _e(_mdy(ln.get("dos")))), ("", "note", _change)])]
    else:
        grid = "".join([
            _box("1", "Insurance", payer.get("name"), "w2"),
            _box("1a", "Insured's id", pat.get("member_id"), "w2"),
            _box("22", "Resubmission", f"{freq} · original ref. {claim.get('original_payer_claim_number') or ''}"
                 if freq in ("7", "8") else "", "w2"),
            _box("2", "Patient name", pat.get("name"), "w2"),
            _box("3", "Birth date and sex", f"{_mdy(pat.get('birth_date'))} {pat.get('sex') or ''}"),
            _box("5", "Patient address", address, "w3"),
            _box("", "Hospital account", claim.get("har") or "None: billed by the physician group"),
            _box("21", "ICD indicator", "0 (ICD-10)"),
            _box("26", "Patient account no.", pat.get("mrn")),
            _box("25", "Federal tax id", billing.get("tax_id"), "w2"),
            _box("24J", "Rendering provider", f"{prov.get('name') or ''}, NPI {prov.get('npi') or ''}", "w2"),
            _box("33", "Billing provider", billing.get("name"), "w2"),
            _box("33a", "Billing provider NPI", billing.get("npi")),
            _box("28", "Total charge", _money(claim.get("billed"))),
            _box("", "Expected payment", _money(expected_payment(claim))),
        ])
        body = [f'<div class="grid">{grid}</div>', "<h2>Diagnoses (box 21, A to L)</h2>", _rows(dx, [
            ("", "", lambda ln: _e(("Was " if ln.get("change") == "removed" else "") + chr(64 + int(ln.get("seq") or 1)))),
            ("Code", "code", lambda ln: _e(ln.get("code"))),
            ("Description", "", lambda ln: _e(ln.get("label"))), ("", "note", _change)]),
            "<h2>Service lines (box 24)</h2>", _rows(sv, [
                ("Line", "n", lambda ln: _e(ln.get("seq"))), ("Date", "", lambda ln: _e(_mdy(ln.get("dos")))),
                ("Place", "", lambda ln: _e(ln.get("place_of_service") or claim.get("place_of_service"))),
                ("CPT or HCPCS", "code", lambda ln: _e(ln.get("code"))),
                ("Modifiers", "code", lambda ln: _e(" ".join(ln.get("modifiers") or []))),
                ("Pointer", "", lambda ln: _e("".join(chr(64 + int(x)) for x in (ln.get("pointers") or [])[:4]))),
                ("Charges", "n", lambda ln: _e(_money(ln.get("charge")))),
                ("Days or units", "n", lambda ln: _e(f"{ln['minutes']} min" if ln.get("minutes") else ln.get("units"))),
                ("", "note", _change)])]
    foot = (f'<div class="foot">Simulated claim built by the coding command center from the encounter\'s record; '
            f'identifiers such as NPIs, tax ids and member ids are made up for the demonstration. Claim frequency '
            f'{_e(freq)} ({_e(FREQUENCY.get(freq, freq))}).</div>')
    return ("<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\"><title>" + _e(title) + "</title><style>" +
            CSS + "</style></head><body><div class=\"form\">" + top + "".join(body) + foot + "</div></body></html>")
