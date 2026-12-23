/* RCMXlsx: writes real .xlsx workbooks in the browser with no library (Office Open XML in an uncompressed zip).

   RCMXlsx.download("Aged trial balance.xlsx", [{
     name: "ATB",                                   // sheet name (31 characters at most)
     title: ["Aged trial balance", "As of 15 Jul 2026"], // optional lines above the table
     columns: [{ key: "payer", label: "Payer", type: "text", width: 28 },
               { key: "bal", label: "Balance", type: "usd" }],   // text | int | number | num1 | num3 | usd | usd2 | pct | date
     rows: [{ payer: "Aetna", bal: 123456.78 }],    // objects keyed by column, or arrays in column order
     notes: ["Synthetic data"],                     // optional lines under the table
     filter: true, freeze: true,                    // header filter buttons and frozen header (both default true)
   }]);
   RCMXlsx.downloadCsv("rows.csv", columns, rows) writes a UTF-8 CSV that Excel opens with the right characters. */
(function () {
  const enc = new TextEncoder();
  const CRC = (() => {
    const t = new Uint32Array(256);
    for (let n = 0; n < 256; n++) {
      let c = n;
      for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
      t[n] = c >>> 0;
    }
    return t;
  })();
  function crc32(bytes) {
    let c = 0xffffffff;
    for (let i = 0; i < bytes.length; i++) c = CRC[(c ^ bytes[i]) & 0xff] ^ (c >>> 8);
    return (c ^ 0xffffffff) >>> 0;
  }

  // zip with every file stored (no compression), which every spreadsheet program reads
  function zip(files) {
    const parts = [], central = [];
    let offset = 0;
    const now = new Date();
    const dosTime = (now.getHours() << 11) | (now.getMinutes() << 5) | (now.getSeconds() >> 1);
    const dosDate = ((now.getFullYear() - 1980) << 9) | ((now.getMonth() + 1) << 5) | now.getDate();
    for (const f of files) {
      const name = enc.encode(f.name), data = typeof f.data === "string" ? enc.encode(f.data) : f.data, crc = crc32(data);
      const local = new DataView(new ArrayBuffer(30));
      local.setUint32(0, 0x04034b50, true); local.setUint16(4, 20, true); local.setUint16(6, 0x0800, true); local.setUint16(8, 0, true);
      local.setUint16(10, dosTime, true); local.setUint16(12, dosDate, true); local.setUint32(14, crc, true);
      local.setUint32(18, data.length, true); local.setUint32(22, data.length, true); local.setUint16(26, name.length, true); local.setUint16(28, 0, true);
      parts.push(new Uint8Array(local.buffer), name, data);
      const cen = new DataView(new ArrayBuffer(46));
      cen.setUint32(0, 0x02014b50, true); cen.setUint16(4, 20, true); cen.setUint16(6, 20, true); cen.setUint16(8, 0x0800, true); cen.setUint16(10, 0, true);
      cen.setUint16(12, dosTime, true); cen.setUint16(14, dosDate, true); cen.setUint32(16, crc, true); cen.setUint32(20, data.length, true);
      cen.setUint32(24, data.length, true); cen.setUint16(28, name.length, true); cen.setUint32(42, offset, true);
      central.push(new Uint8Array(cen.buffer), name);
      offset += 30 + name.length + data.length;
    }
    const cenSize = central.reduce((s, p) => s + p.length, 0);
    const end = new DataView(new ArrayBuffer(22));
    end.setUint32(0, 0x06054b50, true); end.setUint16(8, files.length, true); end.setUint16(10, files.length, true);
    end.setUint32(12, cenSize, true); end.setUint32(16, offset, true);
    return new Blob([...parts, ...central, new Uint8Array(end.buffer)], { type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" });
  }

  const xml = (s) => String(s == null ? "" : s).replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/g, "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  const colName = (i) => { let s = ""; i += 1; while (i > 0) { const m = (i - 1) % 26; s = String.fromCharCode(65 + m) + s; i = Math.floor((i - 1) / 26); } return s; };
  // style ids in styles.xml below
  const ST = { text: 0, header: 1, usd: 2, usd2: 3, pct: 4, int: 5, date: 6, title: 7, number: 8, note: 9, total: 10, totalUsd: 11, totalInt: 12, totalPct: 13,
    num1: 14, num3: 15, totalNumber: 16, totalNum1: 17, totalNum3: 18, totalUsd2: 19 };
  const STYLES = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<numFmts count="7"><numFmt numFmtId="164" formatCode="&quot;$&quot;#,##0"/><numFmt numFmtId="165" formatCode="&quot;$&quot;#,##0.00"/><numFmt numFmtId="166" formatCode="0.0%"/><numFmt numFmtId="167" formatCode="yyyy-mm-dd"/><numFmt numFmtId="168" formatCode="#,##0.00"/><numFmt numFmtId="169" formatCode="#,##0.0"/><numFmt numFmtId="170" formatCode="0.000"/></numFmts>
<fonts count="4"><font><sz val="11"/><name val="Aptos"/></font><font><b/><sz val="11"/><name val="Aptos"/></font><font><b/><sz val="14"/><name val="Aptos"/></font><font><i/><sz val="10"/><color rgb="FF6B6862"/><name val="Aptos"/></font></fonts>
<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FFF3F1EA"/></patternFill></fill></fills>
<borders count="3"><border/><border><bottom style="thin"><color rgb="FF1D1C1A"/></bottom></border><border><top style="thin"><color rgb="FF1D1C1A"/></top></border></borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="20">
<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
<xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1"/>
<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
<xf numFmtId="165" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
<xf numFmtId="166" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
<xf numFmtId="3" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
<xf numFmtId="167" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
<xf numFmtId="0" fontId="2" fillId="0" borderId="0" xfId="0" applyFont="1"/>
<xf numFmtId="168" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
<xf numFmtId="0" fontId="3" fillId="0" borderId="0" xfId="0" applyFont="1"/>
<xf numFmtId="0" fontId="1" fillId="0" borderId="2" xfId="0" applyFont="1" applyBorder="1"/>
<xf numFmtId="164" fontId="1" fillId="0" borderId="2" xfId="0" applyNumberFormat="1" applyFont="1" applyBorder="1"/>
<xf numFmtId="3" fontId="1" fillId="0" borderId="2" xfId="0" applyNumberFormat="1" applyFont="1" applyBorder="1"/>
<xf numFmtId="166" fontId="1" fillId="0" borderId="2" xfId="0" applyNumberFormat="1" applyFont="1" applyBorder="1"/>
<xf numFmtId="169" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
<xf numFmtId="170" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
<xf numFmtId="168" fontId="1" fillId="0" borderId="2" xfId="0" applyNumberFormat="1" applyFont="1" applyBorder="1"/>
<xf numFmtId="169" fontId="1" fillId="0" borderId="2" xfId="0" applyNumberFormat="1" applyFont="1" applyBorder="1"/>
<xf numFmtId="170" fontId="1" fillId="0" borderId="2" xfId="0" applyNumberFormat="1" applyFont="1" applyBorder="1"/>
<xf numFmtId="165" fontId="1" fillId="0" borderId="2" xfId="0" applyNumberFormat="1" applyFont="1" applyBorder="1"/>
</cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>`;

  function excelDate(v) {
    const d = v instanceof Date ? v : new Date(String(v).length === 10 ? `${v}T00:00:00Z` : v);
    if (isNaN(d)) return null;
    return (Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate()) - Date.UTC(1899, 11, 30)) / 86400000;
  }
  function cell(ref, v, type, total) {
    if (v == null || v === "" || (typeof v === "number" && !isFinite(v))) return "";
    if (type === "date") {
      const n = excelDate(v);
      return n == null ? `<c r="${ref}" t="inlineStr"><is><t>${xml(v)}</t></is></c>` : `<c r="${ref}" s="${ST.date}"><v>${n}</v></c>`;
    }
    if (["usd", "usd2", "pct", "int", "number", "num1", "num3"].includes(type) && typeof v === "number") {
      const s = total ? ({ usd: ST.totalUsd, usd2: ST.totalUsd2, int: ST.totalInt, number: ST.totalNumber, num1: ST.totalNum1, num3: ST.totalNum3, pct: ST.totalPct })[type] : ST[type];
      return `<c r="${ref}" s="${s}"><v>${v}</v></c>`;
    }
    return `<c r="${ref}" t="inlineStr"${total ? ` s="${ST.total}"` : ""}><is><t xml:space="preserve">${xml(v)}</t></is></c>`;
  }
  // rows counted by the header filter: everything except total rows at the end, so sorting leaves the totals in place
  function dataRowCount(sh) {
    const rows = sh.rows || [];
    let n = rows.length;
    while (n > 0 && rows[n - 1] && rows[n - 1].__total) n -= 1;
    return n;
  }
  function sheetXml(sh) {
    const cols = sh.columns || [];
    const rows = [];
    let r = 0;
    (sh.title || []).forEach((t, i) => { r += 1; rows.push(`<row r="${r}"><c r="A${r}" t="inlineStr" s="${i === 0 ? ST.title : ST.note}"><is><t xml:space="preserve">${xml(t)}</t></is></c></row>`); });
    if ((sh.title || []).length) { r += 1; rows.push(`<row r="${r}"/>`); }
    r += 1;
    const head = r;
    rows.push(`<row r="${r}">${cols.map((c, i) => `<c r="${colName(i)}${r}" t="inlineStr" s="${ST.header}"><is><t xml:space="preserve">${xml(c.label || c.key)}</t></is></c>`).join("")}</row>`);
    (sh.rows || []).forEach((row) => {
      r += 1;
      const total = !!(row && row.__total);
      rows.push(`<row r="${r}">${cols.map((c, i) => cell(`${colName(i)}${r}`, Array.isArray(row) ? row[i] : row[c.key], c.type || "text", total)).join("")}</row>`);
    });
    if ((sh.notes || []).length) { r += 1; rows.push(`<row r="${r}"/>`); }
    (sh.notes || []).forEach((t) => { r += 1; rows.push(`<row r="${r}"><c r="A${r}" t="inlineStr" s="${ST.note}"><is><t xml:space="preserve">${xml(t)}</t></is></c></row>`); });
    const widths = cols.map((c, i) => {
      if (c.width) return c.width;
      const sample = (sh.rows || []).slice(0, 200).map((row) => String((Array.isArray(row) ? row[i] : row[c.key]) ?? "").length);
      const w = Math.max(String(c.label || c.key).length + 2, ...sample.map((n) => n + 2), 8);
      return Math.min(w, c.type === "text" || !c.type ? 60 : 18);
    });
    const freeze = sh.freeze !== false ? `<sheetViews><sheetView workbookViewId="0"><pane ySplit="${head}" topLeftCell="A${head + 1}" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>` : "";
    const fEnd = head + dataRowCount(sh);
    const filter = sh.filter !== false && cols.length && fEnd > head ? `<autoFilter ref="A${head}:${colName(cols.length - 1)}${fEnd}"/>` : "";
    return `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">${freeze}<cols>${widths.map((w, i) => `<col min="${i + 1}" max="${i + 1}" width="${w}" customWidth="1"/>`).join("")}</cols><sheetData>${rows.join("")}</sheetData>${filter}</worksheet>`;
  }
  function safeName(n, used) {
    let s = String(n || "Sheet").replace(/[\[\]:*?/\\]/g, " ").trim().slice(0, 31) || "Sheet";
    let k = 2;
    while (used.has(s.toLowerCase())) { const suf = ` (${k++})`; s = s.slice(0, 31 - suf.length) + suf; }
    used.add(s.toLowerCase());
    return s;
  }
  function blob(sheets) {
    const used = new Set();
    const names = sheets.map((s) => safeName(s.name, used));
    const files = [
      { name: "[Content_Types].xml", data: `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>${names.map((_, i) => `<Override PartName="/xl/worksheets/sheet${i + 1}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>`).join("")}<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/></Types>` },
      { name: "_rels/.rels", data: `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/></Relationships>` },
      { name: "docProps/core.xml", data: `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"><dc:title>${xml(sheets[0] && (sheets[0].title || [])[0] || names[0])}</dc:title><dc:creator>Revenue Cycle on Microsoft Fabric</dc:creator><dcterms:created xsi:type="dcterms:W3CDTF">${new Date().toISOString().slice(0, 19)}Z</dcterms:created></cp:coreProperties>` },
      { name: "xl/workbook.xml", data: `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>${names.map((n, i) => `<sheet name="${xml(n)}" sheetId="${i + 1}" r:id="rId${i + 1}"/>`).join("")}</sheets>${sheets.some((s) => s.filter !== false) ? `<definedNames>${sheets.map((s, i) => {
        if (s.filter === false || !(s.columns || []).length || !(s.rows || []).length) return "";
        const head = (s.title || []).length ? (s.title.length + 2) : 1;
        return `<definedName name="_xlnm._FilterDatabase" localSheetId="${i}" hidden="1">'${xml(names[i]).replace(/'/g, "''")}'!$A$${head}:$${colName(s.columns.length - 1)}$${head + dataRowCount(s)}</definedName>`;
      }).join("")}</definedNames>` : ""}</workbook>` },
      { name: "xl/_rels/workbook.xml.rels", data: `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">${names.map((_, i) => `<Relationship Id="rId${i + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet${i + 1}.xml"/>`).join("")}<Relationship Id="rId${names.length + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>` },
      { name: "xl/styles.xml", data: STYLES },
      ...sheets.map((s, i) => ({ name: `xl/worksheets/sheet${i + 1}.xml`, data: sheetXml(s) })),
    ];
    return zip(files);
  }
  function save(b, filename) {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(b);
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1500);
  }
  function csv(columns, rows) {
    const q = (v) => { const s = v == null ? "" : String(v); return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s; };
    const lines = [columns.map((c) => q(c.label || c.key)).join(",")];
    rows.forEach((row) => lines.push(columns.map((c, i) => q(Array.isArray(row) ? row[i] : row[c.key])).join(",")));
    return "\ufeff" + lines.join("\r\n");
  }
  window.RCMXlsx = {
    blob,
    download(filename, sheets) { save(blob(sheets), filename.endsWith(".xlsx") ? filename : `${filename}.xlsx`); },
    csv,
    downloadCsv(filename, columns, rows) { save(new Blob([csv(columns, rows)], { type: "text/csv;charset=utf-8" }), filename.endsWith(".csv") ? filename : `${filename}.csv`); },
  };
})();
