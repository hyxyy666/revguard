"""Snapshot: copy a project, open it headlessly in 嘉立创EDA, extract & normalize."""

from __future__ import annotations

import datetime
import json
import shutil
import tempfile
from pathlib import Path

from . import __version__
from .lceda import LcedaError, Session, open_project

JS_DIR = Path(__file__).parent / "js"
SNAPSHOT_SCHEMA = "revguard.snapshot/1"
_SCRIPT_DIR = Path(__file__).resolve().parent


def _now():
    return datetime.datetime.now().astimezone().replace(microsecond=0).isoformat()


def _clean_json(obj):
    return json.loads(json.dumps(obj, ensure_ascii=False, default=str))


# ---------------------------------------------------------------- raw extract

def extract_raw(project_path, *, exe=None, session_id=None, workdir=None, timeout=240, keep_session=False):
    """Extract raw editor data for a project.

    With ``session_id`` the already-open session is reused (no copy). Otherwise
    a throw-away copy of ``project_path`` is opened headlessly and closed after
    extraction, so the user's project is never touched.

    Returns ``(raw, info)`` where ``info`` holds session/tempdir details.
    """
    code = (JS_DIR / "extract.js").read_text(encoding="utf-8")
    info = {"sessionId": session_id, "tempDir": None, "project": str(project_path) if project_path else None}
    if session_id:
        session = Session(session_id, exe=exe)
        raw = session.invoke(code, timeout=timeout)
        return _clean_json(raw), info

    if not project_path:
        raise LcedaError("extract_raw 需要 project_path 或 session_id")
    src = Path(project_path)
    if not src.exists():
        raise LcedaError(f"工程路径不存在: {src}")
    temp_dir = tempfile.mkdtemp(prefix="revguard-")
    try:
        if src.is_dir():
            copy_path = Path(temp_dir) / src.name
            shutil.copytree(src, copy_path)
        else:
            copy_path = Path(temp_dir) / src.name
            shutil.copy2(src, copy_path)
        info["tempDir"] = temp_dir
        session = open_project(copy_path, headless=True, exe=exe)
        info["sessionId"] = session.id
        try:
            raw = session.invoke(code, timeout=timeout)
        finally:
            if not keep_session:
                try:
                    session.close(destroy=True)
                except LcedaError:
                    pass
    except Exception:
        if not keep_session:
            shutil.rmtree(temp_dir, ignore_errors=True)
        raise
    if not keep_session:
        shutil.rmtree(temp_dir, ignore_errors=True)
        info["tempDir"] = None
    return _clean_json(raw), info


# ----------------------------------------------------------------- normalizers

def _norm_pin(ref, pin_number):
    return f"{ref}.{pin_number}"


def parse_netlist(netlist):
    """Parse JLCEDA netlist JSON/str into (components_by_designator, nets).

    components: {designator: {designator, deviceName, footprintName,
                 supplierPart, manufacturerPart, manufacturer, uniqueId,
                 pins: [{number, name, net}]}}
    nets: {net_name: ["REF.PIN", ...]} (sorted)
    """
    if isinstance(netlist, str):
        if not netlist.strip():
            return {}, {}
        netlist = json.loads(netlist)
    if not isinstance(netlist, dict):
        return {}, {}
    comps = {}
    nets = {}
    for uid, raw_comp in (netlist.get("components") or {}).items():
        props = raw_comp.get("props") or {}
        des = str(props.get("Designator") or "").strip()
        entry = {
            "designator": des,
            "deviceName": props.get("DeviceName") or "",
            "footprintName": props.get("FootprintName") or "",
            "supplierPart": props.get("Supplier Part") or "",
            "manufacturerPart": props.get("Manufacturer Part") or "",
            "manufacturer": props.get("Manufacturer") or "",
            "uniqueId": uid,
            "pins": [],
        }
        for key, pin in (raw_comp.get("pinInfoMap") or {}).items():
            if not isinstance(pin, dict):
                continue
            number = pin.get("number")
            number = str(number) if number is not None else str(key)
            name = str(pin.get("name") or "")
            net = str(pin.get("net") or "")
            entry["pins"].append({"number": number, "name": name, "net": net})
            if net and des:
                nets.setdefault(net, set()).add(_norm_pin(des, number))
        if des and des not in comps:
            comps[des] = entry
    out_nets = {k: sorted(v) for k, v in sorted(nets.items())}
    return comps, out_nets


def parse_pcb(raw_pcb):
    """Normalize raw PCB components into {comps, nets} (nets from pad net assignments)."""
    comps = {}
    nets = {}
    for c in raw_pcb.get("components") or []:
        des = str(c.get("designator") or "").strip()
        pads = []
        for p in c.get("pads") or []:
            num = str(p.get("padNumber") or "")
            net = str(p.get("net") or "")
            pads.append({"padNumber": num, "net": net})
            if net and des:
                nets.setdefault(net, set()).add(_norm_pin(des, num))
        if des and des not in comps:
            comps[des] = {
                "designator": des,
                "device": c.get("device") or "",
                "footprint": c.get("footprint") or "",
                "x": c.get("x"),
                "y": c.get("y"),
                "rotation": c.get("rotation"),
                "layer": c.get("layer"),
                "addIntoBom": c.get("addIntoBom"),
                "pads": pads,
            }
    out_nets = {k: sorted(v) for k, v in sorted(nets.items())}
    return comps, out_nets


def _sch_drc(raw_drc, raw_error):
    if raw_error:
        return {"broken": True, "error": raw_error, "total": 0, "errors": 0, "warnings": 0, "violations": []}
    if isinstance(raw_drc, list):
        raw_items = raw_drc
        counts = {}
    elif isinstance(raw_drc, dict):
        raw_items = raw_drc.get("violations") or []
        counts = raw_drc
    else:
        raw_items = []
        counts = {}
    violations = []
    for v in raw_items:
        if not isinstance(v, dict):
            continue
        vtype = str(v.get("type") or "")
        rule = str(v.get("rule") or "")
        prims = [str((p or {}).get("name") or (p or {}).get("primitiveId") or "") for p in (v.get("primitives") or [])]
        violations.append({"type": vtype, "rule": rule, "objects": sorted(prims)})
    total = int(counts.get("total") or len(violations) or 0)
    errors = int(counts.get("errors") or sum(1 for v in violations if v["type"].lower() in ("error", "fatalerror", "fatal")))
    warnings = int(counts.get("warnings") or sum(1 for v in violations if v["type"].lower() == "warn"))
    return {"broken": False, "total": total, "errors": errors, "warnings": warnings, "violations": violations}


def _pcb_drc(raw_drc, raw_error):
    if raw_error:
        return {"broken": True, "error": raw_error, "state": "error", "totalCount": 0,
                "failedItems": 0, "violations": []}
    if isinstance(raw_drc, list):
        raw_items = raw_drc
        counts = {}
    elif isinstance(raw_drc, dict):
        raw_items = raw_drc.get("violations") or []
        counts = raw_drc
    else:
        raw_items = []
        counts = {}
    violations = []
    for v in raw_items:
        if not isinstance(v, dict):
            continue
        violations.append({
            "ruleName": str(v.get("ruleName") or ""),
            "errorType": str(v.get("errorType") or ""),
            "explanation": str(v.get("explanation") or ""),
            "obj1": str(v.get("obj1") or ""),
            "obj2": str(v.get("obj2") or ""),
            "obj1Type": str(v.get("obj1Type") or ""),
            "obj2Type": str(v.get("obj2Type") or ""),
        })
    state = counts.get("state") or ("passed" if not violations else "failed")
    return {
        "broken": False,
        "state": str(state),
        "totalCount": int(counts.get("totalCount") or len(violations) or 0),
        "failedItems": int(counts.get("failedItems") or 0),
        "violations": violations,
    }


def _consistency(sch_nets, pcb_nets):
    sch_pin = {}
    for net, pins in sch_nets.items():
        for pin in pins:
            sch_pin.setdefault(pin, net)
    pcb_pin = {}
    for net, pins in pcb_nets.items():
        for pin in pins:
            pcb_pin.setdefault(pin, net)
    diffs = []
    for pin in sorted(set(sch_pin) | set(pcb_pin)):
        a = sch_pin.get(pin)
        b = pcb_pin.get(pin)
        if a != b:
            diffs.append({"pin": pin, "schematicNet": a, "pcbNet": b})
    return {"match": len(diffs) == 0, "differences": diffs}


def normalize(raw):
    raw = raw or {}
    sch_raw = raw.get("schematic") or {}
    pcb_raw = raw.get("pcb") or {}

    comps, sch_nets = parse_netlist(sch_raw.get("netlist"))
    pcb_comps, pcb_nets = parse_pcb(pcb_raw)

    snap = {
        "schema": SNAPSHOT_SCHEMA,
        "createdAt": _now(),
        "tool": {"name": "revguard", "version": __version__},
        "project": {
            "name": (raw.get("project") or {}).get("name") or "",
            "uuid": (raw.get("project") or {}).get("uuid") or "",
        },
        "warnings": list(raw.get("warnings") or []),
        "schematic": {
            "pageCount": len(sch_raw.get("pages") or []),
            "canvasComponentCount": len(sch_raw.get("canvasComponents") or []),
            "components": comps,
            "nets": sch_nets,
            "drc": _sch_drc(sch_raw.get("drc"), sch_raw.get("drcError")),
        },
        "pcb": {
            "pcbCount": len(pcb_raw.get("pcbs") or []),
            "components": pcb_comps,
            "nets": pcb_nets,
            "drc": _pcb_drc(pcb_raw.get("drc"), pcb_raw.get("drcError")),
        },
    }
    snap["consistency"] = _consistency(sch_nets, pcb_nets)
    return snap


def take_snapshot(project_path, *, exe=None, session_id=None, timeout=240):
    raw, info = extract_raw(project_path, exe=exe, session_id=session_id, timeout=timeout)
    snap = normalize(raw)
    snap["source"] = {"projectPath": str(Path(project_path).resolve()) if project_path else None}
    return snap, raw, info


# ---------------------------------------------------------------------- IO

def save_json(obj, path):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    return p


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def pin_net_map(snapshot, side="schematic"):
    nets = (snapshot.get(side) or {}).get("nets") or {}
    mapping = {}
    for net, pins in nets.items():
        for pin in pins:
            mapping.setdefault(pin, net)
    return mapping


# ----------------------------------------------------------------- re-exported helpers

def snapshot_brief(snapshot):
    """Compact human/agent-readable summary of a snapshot (used by CLI and MCP)."""
    sch = snapshot.get("schematic") or {}
    pcb = snapshot.get("pcb") or {}
    cons = snapshot.get("consistency") or {}
    return {
        "project": (snapshot.get("project") or {}).get("name"),
        "createdAt": snapshot.get("createdAt"),
        "schematicPages": sch.get("pageCount"),
        "netlistComponents": len(sch.get("components") or {}),
        "nets": len(sch.get("nets") or {}),
        "schematicDrc": {
            "errors": (sch.get("drc") or {}).get("errors", 0),
            "warnings": (sch.get("drc") or {}).get("warnings", 0),
        },
        "pcbComponents": len(pcb.get("components") or {}),
        "pcbDrc": {
            "state": (pcb.get("drc") or {}).get("state"),
            "totalCount": (pcb.get("drc") or {}).get("totalCount"),
        },
        "pcbMatchesSchematic": cons.get("match"),
        "consistencyDifferences": len(cons.get("differences") or []),
        "warnings": snapshot.get("warnings") or [],
    }


def component_map(snapshot):
    return (snapshot.get("schematic") or {}).get("components") or {}


def net_map(snapshot):
    return (snapshot.get("schematic") or {}).get("nets") or {}


def pcb_component_map(snapshot):
    return (snapshot.get("pcb") or {}).get("components") or {}
