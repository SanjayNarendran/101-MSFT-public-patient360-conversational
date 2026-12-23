"""CMS's MS-DRG grouper and Medicare Code Editor (Java reference implementation) behind one Python call.

`group(claims, version)` sends claims as JSON lines to one long-lived JVM running GrouperCli and caches results.
The JVM, the CMS jars and the compiled classes all live under data/reference/drg (built by build/ref_drg.py).
"""

from __future__ import annotations

import atexit
import gzip
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import threading
from pathlib import Path

from . import fetch, sources

JAVA_HOME = Path(os.environ.get("CCC_JAVA_HOME") or os.environ.get("JAVA_HOME") or "/opt/homebrew/opt/openjdk@17")
JAVA = JAVA_HOME / "bin" / "java"
JAVAC = JAVA_HOME / "bin" / "javac"

DRG_REF = fetch.REF / "drg"
JAVA_DIR = DRG_REF / "java"
CLASSES = JAVA_DIR / "classes"
DERIVED = DRG_REF / "derived"
SRC = Path(__file__).resolve().parent / "java"
CACHE_DB = fetch.APP / "data" / "generated" / "grouper_cache.sqlite"

# The v44 package carries the v43, v43.1 and v44 component classes (msdrg-core holds v400 to v440).
PACKAGE = "v44"
SUPPORTED = {"v43": 430, "v43.1": 431, "v44": 440}
# v44.1 takes effect on 1 April 2027; CMS hasn't posted its software yet, so claims ask for v44 until then.


def normalize_version(version: str | int | None) -> str:
    v = str(version or "v44").strip().lower()
    if not v.startswith("v"):
        v = "v" + v
    v = {"v430": "v43", "v431": "v43.1", "v440": "v44", "v43.0": "v43", "v44.0": "v44", "v441": "v44.1"}.get(v, v)
    return v


def version_for_discharge(discharge_date) -> str:
    """The MS-DRG grouper version CMS assigns to a discharge date."""
    d = str(discharge_date)[:10]
    if d >= "2027-04-01":
        return "v44.1"
    if d >= "2026-10-01":
        return "v44"
    if d >= "2026-04-01":
        return "v43.1"
    if d >= "2025-10-01":
        return "v43"
    raise ValueError(f"no MS-DRG version in this app for discharge date {d}")


def _package_dir() -> Path:
    return JAVA_DIR / PACKAGE


def classpath() -> str:
    pkg = _package_dir()
    jars = sorted(p for p in pkg.rglob("*.jar") if not p.name.endswith("-sources.jar"))
    deps = DRG_REF / "deps"
    extra = [deps / "gfc-base-api-3.4.9.jar", deps / "protobuf-java-3.25.5.jar",
             deps / "slf4j-api-1.7.36.jar", deps / "slf4j-nop-1.7.36.jar"]
    return os.pathsep.join([str(CLASSES)] + [str(j) for j in jars] + [str(e) for e in extra])


def unpack_package(offline: bool = False) -> Path:
    """Unzip CMS's Java package (zip of zips) under data/reference/drg/java/<version>."""
    rel, url = sources.JAVA[PACKAGE]
    z = fetch.fetch(url, rel, version=PACKAGE, offline=offline)
    out = _package_dir()
    fetch.unzip(z, out)
    import zipfile
    for inner in list(out.rglob("*.zip")):
        dest = inner.with_suffix("")
        if not dest.exists():
            with zipfile.ZipFile(inner) as zf:
                zf.extractall(dest)
    return out


def build_gfc(offline: bool = False) -> Path:
    """Compile Solventum's open-source Grouper Foundation Classes (gfc-base-api) from its tagged source."""
    deps = DRG_REF / "deps"
    jar = deps / "gfc-base-api-3.4.9.jar"
    rel, url = sources.JAVA_DEPS["gfc-base-api"]
    src_zip = fetch.fetch(url, rel, version="3.4.9", offline=offline)
    for name in ("protobuf-java", "slf4j-api", "slf4j-nop"):
        r, u = sources.JAVA_DEPS[name]
        fetch.fetch(u, r, version=name, offline=offline, expect_zip=True)
    if jar.exists():
        return jar
    work = deps / "gfc-src"
    fetch.unzip(src_zip, work)
    srcs = sorted(str(p) for p in work.rglob("src/main/java/**/*.java"))
    classes = deps / "gfc-classes"
    if classes.exists():
        shutil.rmtree(classes)
    classes.mkdir(parents=True)
    subprocess.run([str(JAVAC), "--release", "8", "-nowarn", "-d", str(classes), *srcs], check=True,
                   capture_output=True)
    subprocess.run([str(JAVA_HOME / "bin" / "jar"), "cf", str(jar), "-C", str(classes), "."], check=True)
    return jar


def compile_cli(force: bool = False) -> Path:
    marker = CLASSES / "GrouperCli.class"
    sources_ = sorted(SRC.glob("*.java"))
    newest = max(p.stat().st_mtime for p in sources_)
    if marker.exists() and not force and marker.stat().st_mtime >= newest:
        return marker
    CLASSES.mkdir(parents=True, exist_ok=True)
    cp = classpath()
    r = subprocess.run([str(JAVAC), "-nowarn", "-cp", cp, "-d", str(CLASSES), *map(str, sources_)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("javac failed:\n" + r.stderr[-4000:])
    return marker


def setup(offline: bool = False) -> dict:
    """Unpack CMS's jars, build the open-source dependency and compile the CLI. Returns what it found."""
    if not JAVA.exists():
        return {"java": False, "reason": f"no Java at {JAVA}"}
    unpack_package(offline=offline)
    build_gfc(offline=offline)
    compile_cli()
    return {"java": True, "classpath": classpath()}


def available() -> bool:
    return JAVA.exists() and (CLASSES / "GrouperCli.class").exists() and _package_dir().exists()


def export_data(version: str, offline: bool = False) -> Path:
    """Dump one version's formulas and code attributes from CMS's grouper data for the Python grouper."""
    v = normalize_version(version)
    out = DERIVED / f"msdrg_{v}.json.gz"
    if out.exists():
        return out
    DERIVED.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    r = subprocess.run([str(JAVA), "-cp", classpath(), "GrouperExport", str(SUPPORTED[v]), str(tmp)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("GrouperExport failed:\n" + r.stderr[-4000:])
    os.replace(tmp, out)
    return out


class _Jvm:
    """One GrouperCli process, fed one JSON line at a time."""

    def __init__(self):
        self.proc: subprocess.Popen | None = None
        self.lock = threading.Lock()

    def start(self):
        if self.proc and self.proc.poll() is None:
            return
        if not available():
            raise RuntimeError("CMS grouper isn't built; run build/ref_drg.py")
        self.proc = subprocess.Popen([str(JAVA), "-Xss4m", "-cp", classpath(), "GrouperCli"],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, text=True, bufsize=1)

    def run(self, lines: list[str]) -> list[dict]:
        with self.lock:
            self.start()
            assert self.proc and self.proc.stdin and self.proc.stdout
            proc = self.proc
            errors: list[BaseException] = []

            # A writer thread feeds stdin while this thread reads stdout, so neither pipe can fill up and block.
            def feed():
                try:
                    for line in lines:
                        proc.stdin.write(line + "\n")
                    proc.stdin.flush()
                except BaseException as e:  # pragma: no cover - surfaced below
                    errors.append(e)

            writer = threading.Thread(target=feed, daemon=True)
            writer.start()
            out = []
            for _ in lines:
                resp = proc.stdout.readline()
                if not resp:
                    raise RuntimeError(f"grouper JVM exited {errors or ''}")
                out.append(json.loads(resp))
            writer.join()
            return out

    def close(self):
        if self.proc and self.proc.poll() is None:
            self.proc.stdin.close()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None


_JVM = _Jvm()
atexit.register(_JVM.close)
_MEM: dict[str, dict] = {}


def _cache_conn():
    CACHE_DB.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(CACHE_DB, timeout=30)
    con.execute("CREATE TABLE IF NOT EXISTS result (key TEXT PRIMARY KEY, value TEXT)")
    return con


def claim_payload(claim: dict, version: str) -> dict:
    """The fields the grouper reads, normalized: codes without dots, POA upper case."""
    def dx(x):
        if isinstance(x, dict):
            return {"code": str(x.get("code", "")).replace(".", "").upper(), "poa": (x.get("poa") or "")}
        return {"code": str(x).replace(".", "").upper(), "poa": ""}

    pdx = claim.get("pdx")
    p = dx(pdx) if pdx is not None else {"code": "", "poa": ""}
    if claim.get("pdx_poa") is not None:
        p["poa"] = claim["pdx_poa"]
    out = {
        "version": normalize_version(version),
        "age": int(claim.get("age") or 0),
        "sex": str(claim.get("sex") or "U")[:1].upper(),
        "discharge_status": int(claim.get("discharge_status") or 1),
        "discharge_date": str(claim.get("discharge_date") or "")[:10],
        "los": int(claim.get("los") or 1),
        "admit_dx": dx(claim.get("admit_dx") or p["code"])["code"],
        "pdx": p,
        "sdx": [dx(s) for s in claim.get("sdx") or []],
        "px": [str(c.get("code") if isinstance(c, dict) else c).replace(".", "").upper()
               for c in claim.get("px") or []],
    }
    for k in ("age_days_admit", "age_days_discharge"):
        if claim.get(k) is not None:
            out[k] = int(claim[k])
    return out


def _key(payload: dict) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def group(claims: list[dict] | dict, version: str | None = None, *, use_cache: bool = True) -> list[dict] | dict:
    """Group claims with CMS's own grouper and code editor.

    Each claim: age, sex (F/M/U), discharge_status (UB-04 patient status, e.g. 1, 20), discharge_date, los,
    admit_dx, pdx {code, poa}, sdx [{code, poa}], px [codes]. `version` (v43, v43.1, v44) defaults to the
    version for each claim's discharge date. Returns DRG, MDC, MCC/CC flags per code, HAC flags and MCE edits.
    """
    single = isinstance(claims, dict)
    items = [claims] if single else list(claims)
    payloads, asked = [], []
    for c in items:
        v = normalize_version(version or c.get("version") or version_for_discharge(c.get("discharge_date")))
        asked.append(v)
        payloads.append(claim_payload(c, "v44" if v == "v44.1" else v))
    keys = [_key(p) for p in payloads]
    results: list[dict | None] = [None] * len(items)
    cached = [False] * len(items)
    missing = []
    con = _cache_conn() if use_cache else None
    for i, k in enumerate(keys):
        if use_cache and k in _MEM:
            results[i], cached[i] = _MEM[k], True
            continue
        if con is not None:
            row = con.execute("SELECT value FROM result WHERE key = ?", (k,)).fetchone()
            if row:
                results[i] = _MEM[k] = json.loads(row[0])
                cached[i] = True
                continue
        missing.append(i)
    if missing:
        outs = _JVM.run([json.dumps(dict(payloads[i], id=str(i))) for i in missing])
        for i, o in zip(missing, outs):
            o.pop("id", None)
            if "error" in o:
                raise RuntimeError(f"grouper error for claim {i}: {o['error']}")
            results[i] = o
            if use_cache:
                _MEM[keys[i]] = o
                if con is not None:
                    con.execute("INSERT OR REPLACE INTO result VALUES (?, ?)", (keys[i], json.dumps(o)))
        if con is not None:
            con.commit()
    if con is not None:
        con.close()
    out = []
    for r, v, c in zip(results, asked, cached):
        r = dict(r, cached=c)
        if v == "v44.1":
            # CMS posted the v44.1 code lists (2 diagnosis, 93 procedure codes, nothing that moves a DRG we
            # use) but not the software yet, so v44.1 claims run on v44 and say so.
            r["requested_version"] = "v44.1"
            r["note"] = "v44.1 software isn't posted yet; grouped with v44"
        out.append(r)
    return out[0] if single else out


def load_export(version: str) -> dict:
    path = DERIVED / f"msdrg_{normalize_version(version)}.json.gz"
    with gzip.open(path, "rt") as f:
        return json.load(f)
