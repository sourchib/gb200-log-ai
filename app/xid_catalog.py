"""Xid-Catalog.xlsx loader, XID 144-150 bitmask decoder, and XID Parsing Policy engine."""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.config import logger, settings
from app.fallback_catalog import FALLBACK_CATALOG
from app.models import (
    PolicyMatchResult,
    SopStep,
    Xid144150DecodeResult,
    XidEvent,
)

OPENXML_NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def _col_to_idx(ref: str) -> int:
    match = re.match(r"[A-Z]+", ref or "")
    if not match:
        return 0
    idx = 0
    for ch in match.group(0):
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return idx - 1


def _read_xlsx_stdlib(path: Path) -> Dict[str, List[List[str]]]:
    """Read XLSX sheets using pure Python stdlib (zipfile + ElementTree)."""
    with zipfile.ZipFile(path, "r") as zf:
        shared: List[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            s_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in s_root.findall("m:si", OPENXML_NS):
                parts = [
                    t.text or ""
                    for t in si.iter(
                        "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t"
                    )
                ]
                shared.append("".join(parts))

        wb = ET.fromstring(zf.read("xl/workbook.xml"))
        rels = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
        rel_map = {r.attrib["Id"]: r.attrib["Target"] for r in rels}

        sheets: Dict[str, List[List[str]]] = {}
        for sh in wb.findall(".//m:sheet", OPENXML_NS):
            name = sh.attrib["name"]
            rid = sh.attrib[
                "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
            ]
            target = rel_map[rid].lstrip("/")
            if not target.startswith("xl/"):
                target = "xl/" + target
            s_root = ET.fromstring(zf.read(target))
            rows: List[List[str]] = []
            for row in s_root.findall(".//m:sheetData/m:row", OPENXML_NS):
                rvals: Dict[int, str] = {}
                max_c = 0
                for c in row.findall("m:c", OPENXML_NS):
                    cidx = _col_to_idx(c.attrib.get("r", "A1"))
                    max_c = max(max_c, cidx)
                    t = c.attrib.get("t")
                    v_el = c.find("m:v", OPENXML_NS)
                    is_el = c.find("m:is", OPENXML_NS)
                    val = ""
                    if t == "s" and v_el is not None and v_el.text is not None:
                        val = shared[int(v_el.text)]
                    elif t == "inlineStr" and is_el is not None:
                        val = "".join(
                            x.text or ""
                            for x in is_el.iter(
                                "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t"
                            )
                        )
                    elif v_el is not None and v_el.text is not None:
                        val = v_el.text
                    rvals[cidx] = val
                row_list = [rvals.get(i, "").strip() for i in range(max_c + 1)]
                if any(row_list):
                    rows.append(row_list)
            sheets[name] = rows
        return sheets


def _read_xlsx_openpyxl(path: Path) -> Dict[str, List[List[str]]]:
    import openpyxl  # type: ignore

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    sheets: Dict[str, List[List[str]]] = {}
    try:
        for name in wb.sheetnames:
            ws = wb[name]
            rows: List[List[str]] = []
            for row in ws.iter_rows(values_only=True):
                row_list = ["" if v is None else str(v).strip() for v in row]
                if any(row_list):
                    rows.append(row_list)
            sheets[name] = rows
    finally:
        wb.close()
    return sheets


def _hex_norm(val: str) -> Optional[int]:
    if not val:
        return None
    cleaned = val.strip().lower()
    try:
        return int(cleaned, 16)
    except ValueError:
        return None


def _hex_to_bin32(val: str) -> Optional[str]:
    num = _hex_norm(val)
    if num is None:
        return None
    return f"{num & 0xFFFFFFFF:032b}"


def _match_bitmask(bits32: str, mask: str) -> bool:
    mask = mask.strip()
    if not mask or len(mask) != 32 or len(bits32) != 32:
        return False
    for b, m in zip(bits32, mask):
        if m in ("0", "1") and b != m:
            return False
    return True


def _split_top_level_specs(text: str) -> List[str]:
    """Split comma-separated XID specs while respecting {...} JSON blocks."""
    if not text or not text.strip():
        return []
    tokens: List[str] = []
    buf: List[str] = []
    depth = 0
    for ch in text:
        if ch == "{":
            depth += 1
            buf.append(ch)
        elif ch == "}":
            depth = max(0, depth - 1)
            buf.append(ch)
        elif ch == "," and depth == 0:
            tok = "".join(buf).strip()
            if tok:
                tokens.append(tok)
            buf = []
        else:
            buf.append(ch)
    tail = "".join(buf).strip()
    if tail:
        tokens.append(tail)
    return tokens


def _parse_spec_token(token: str) -> Optional[Tuple[int, Dict[str, Any]]]:
    token = token.strip()
    if not token:
        return None
    m = re.match(r"^(\d+)\s*(\{.*\})?$", token, flags=re.DOTALL)
    if not m:
        return None
    code = int(m.group(1))
    qualifiers: Dict[str, Any] = {}
    if m.group(2):
        raw_json = re.sub(r"\s+", " ", m.group(2)).strip()
        try:
            qualifiers = json.loads(raw_json)
        except json.JSONDecodeError:
            # Normalize single quotes or trailing spaces if present
            try:
                qualifiers = json.loads(raw_json.replace("'", '"'))
            except json.JSONDecodeError:
                qualifiers = {}
    return code, {k.lower(): v for k, v in qualifiers.items()}


def _event_matches_spec(event: XidEvent, spec: Tuple[int, Dict[str, Any]]) -> bool:
    code, quals = spec
    if event.code != code:
        return False
    if not quals:
        return True

    if "link" in quals:
        link_expr = str(quals["link"]).strip()
        if event.link is None:
            return False
        range_m = re.match(r"^\[(-?\d+):(-?\d+)\]$", link_expr)
        if range_m:
            lo, hi = int(range_m.group(1)), int(range_m.group(2))
            if not (lo <= event.link <= hi):
                return False
        else:
            try:
                if event.link != int(link_expr):
                    return False
            except ValueError:
                return False

    if "subcode" in quals:
        allowed = [
            s.strip().upper()
            for s in str(quals["subcode"]).split(";")
            if s.strip()
        ]
        ev_sub = (event.subcode or "").strip().upper()
        if not ev_sub or ev_sub not in allowed:
            return False

    if "intrinfo" in quals:
        masks = [
            m.strip()
            for m in str(quals["intrinfo"]).split(";")
            if m.strip()
        ]
        ev_bin = _hex_to_bin32(event.intr_info)
        if not ev_bin or not any(_match_bitmask(ev_bin, m) for m in masks):
            return False

    if "errorstatus" in quals:
        allowed_hex = [
            _hex_norm(x)
            for x in str(quals["errorstatus"]).split(";")
            if x.strip()
        ]
        ev_err = _hex_norm(event.error_status)
        if ev_err is None or ev_err not in allowed_hex:
            return False

    if "context" in quals:
        ctx_need = str(quals["context"]).strip().lower()
        haystack = f"{event.context} {event.raw_line}".lower()
        if ctx_need and ctx_need not in haystack:
            return False

    return True


class XidCatalogEngine:
    """Loads Xid-Catalog.xlsx (with fallback) and evaluates XID SOP rules."""

    def __init__(self, catalog_path: Optional[Path] = None) -> None:
        self.catalog_path = catalog_path or settings.xid_catalog_path
        self.source: str = "fallback_builtin"
        self.xids: Dict[int, Dict[str, Any]] = {}
        self.guidance: Dict[str, str] = {}
        self.decodes: List[Dict[str, Any]] = []
        self.policies: List[Dict[str, Any]] = []
        self._load()

    def _load(self) -> None:
        data = FALLBACK_CATALOG
        if self.catalog_path and self.catalog_path.exists():
            try:
                try:
                    sheets = _read_xlsx_openpyxl(self.catalog_path)
                    loader = "openpyxl"
                except ImportError:
                    sheets = _read_xlsx_stdlib(self.catalog_path)
                    loader = "stdlib_openxml"
                parsed = self._parse_sheets(sheets)
                if parsed["xids"] and parsed["guidance"] and parsed["policies"]:
                    data = parsed
                    self.source = f"xlsx:{self.catalog_path.name} ({loader})"
                else:
                    logger.warning(
                        "Xid-Catalog.xlsx incomplete; using built-in fallback catalog"
                    )
            except Exception as exc:
                logger.warning(
                    f"Failed to load {self.catalog_path}: {exc}. Using built-in fallback."
                )

        self.xids = {int(item["code"]): item for item in data["xids"]}
        self.guidance = dict(data["guidance"])
        self.decodes = list(data["decodes"])
        self.policies = sorted(data["policies"], key=lambda p: int(p["priority"]))
        logger.info(
            f"Loaded XID catalog from {self.source}: "
            f"{len(self.xids)} XIDs, {len(self.guidance)} guidance classes, "
            f"{len(self.decodes)} 144-150 decodes, {len(self.policies)} policy rules"
        )

    @staticmethod
    def _parse_sheets(sheets: Dict[str, List[List[str]]]) -> Dict[str, Any]:
        xids = []
        for r in sheets.get("XIDs", [])[1:]:
            if len(r) < 3 or not r[1]:
                continue
            r = r + [""] * max(0, 13 - len(r))
            try:
                code = int(float(r[1]))
            except ValueError:
                continue
            xids.append(
                {
                    "type": r[0] or "XID",
                    "code": code,
                    "mnemonic": r[2],
                    "applies_a100": r[3],
                    "applies_h": r[4],
                    "applies_b": r[5],
                    "applies_gb": r[6],
                    "applies_rubin": r[7],
                    "in_op": r[8],
                    "inv": r[9],
                    "trigger": r[10],
                    "description": r[11],
                    "xid154_linkage": r[12],
                }
            )

        guidance: Dict[str, str] = {}
        for r in sheets.get("Guidance Classes", [])[1:]:
            if len(r) >= 2 and r[0]:
                guidance[r[0].strip()] = r[1].strip()

        decodes = []
        for r in sheets.get("XID 144-150 Decode", [])[1:]:
            if not r or not r[0]:
                continue
            r = r + [""] * max(0, 14 - len(r))
            try:
                xid_num = int(float(r[0]))
            except ValueError:
                continue
            decodes.append(
                {
                    "xid": xid_num,
                    "subcode": r[1],
                    "v1_mask": r[2],
                    "v2_mask": r[3],
                    "error_status": r[4],
                    "in_op": r[5],
                    "v1_action2": r[6],
                    "v2_action2": r[7],
                    "action2": r[8],
                    "inv": r[9],
                    "severity": r[10],
                    "reported_severity": r[11],
                    "hw_sw": r[12],
                    "local_remote": r[13],
                }
            )

        policies = []
        for r in sheets.get("XID Parsing Policy", [])[1:]:
            if not r or not r[0]:
                continue
            r = r + [""] * max(0, 11 - len(r))
            try:
                prio = int(float(r[0]))
            except ValueError:
                continue
            policies.append(
                {
                    "priority": prio,
                    "category": r[1],
                    "sub_category": r[2],
                    "job_disruption": r[3],
                    "xids_present": r[4],
                    "xids_partial": r[5],
                    "xids_optional": r[6],
                    "xids_absent": r[7],
                    "comments": r[8],
                    "in_op": r[9],
                    "inv": r[10],
                }
            )

        return {
            "xids": xids,
            "guidance": guidance,
            "decodes": decodes,
            "policies": policies,
        }

    def resolve_guidance(self, key: str) -> str:
        clean = (key or "").strip()
        if not clean:
            return "Tidak ada aksi spesifik terdaftar."
        if clean in self.guidance:
            return self.guidance[clean]
        # Try normalized whitespace lookup
        for k, v in self.guidance.items():
            if k.strip().upper() == clean.upper():
                return v
        return f"Ikuti prosedur standar Guidance Class `{clean}`."

    def lookup_xid(self, code: int) -> Dict[str, Any]:
        entry = self.xids.get(code)
        if not entry:
            return {
                "type": "XID",
                "code": code,
                "mnemonic": "UNKNOWN_XID",
                "applies_gb": "UNKNOWN",
                "in_op": "REPORT_ISSUE",
                "in_op_guidance": self.resolve_guidance("REPORT_ISSUE"),
                "inv": "REPORT_ISSUE",
                "inv_guidance": self.resolve_guidance("REPORT_ISSUE"),
                "trigger": "",
                "description": f"XID {code} belum terdaftar di katalog standar.",
                "xid154_linkage": "",
            }
        return {
            **entry,
            "in_op_guidance": self.resolve_guidance(entry.get("in_op", "")),
            "inv_guidance": self.resolve_guidance(entry.get("inv", "")),
        }

    def decode_144_150(self, event: XidEvent) -> Optional[Xid144150DecodeResult]:
        if event.code < 144 or event.code > 150:
            return None

        ev_bin = _hex_to_bin32(event.intr_info)
        ev_err = _hex_norm(event.error_status)
        ev_sub = (event.subcode or "").strip().upper()
        ev_rep_sev = (event.reported_severity or "").strip().lower()

        candidates: List[Tuple[int, Dict[str, Any], str, str]] = []
        for row in self.decodes:
            if row["xid"] != event.code:
                continue

            sub_parts = [
                s.strip().upper()
                for s in row["subcode"].split("/")
                if s.strip()
            ]
            if ev_sub and sub_parts and ev_sub not in sub_parts:
                continue

            row_err_str = (row["error_status"] or "").strip()
            if row_err_str:
                allowed_errs = [
                    _hex_norm(p) for p in row_err_str.split("/") if p.strip()
                ]
                if ev_err is None or ev_err not in allowed_errs:
                    continue

            matched_ver = ""
            matched_mask = ""
            if ev_bin:
                if _match_bitmask(ev_bin, row["v2_mask"]):
                    matched_ver = "V2 (>=R575)"
                    matched_mask = row["v2_mask"]
                elif _match_bitmask(ev_bin, row["v1_mask"]):
                    matched_ver = "V1 (<R575)"
                    matched_mask = row["v1_mask"]
                else:
                    continue
            else:
                # Without IntrInfo, allow fallback match only when subcode is present
                if not ev_sub:
                    continue
                matched_ver = "Subcode Match (tanpa IntrInfo)"
                matched_mask = row["v2_mask"] or row["v1_mask"]

            row_rep_sev = (row.get("reported_severity") or "").strip().lower()
            score = 0
            if ev_rep_sev and row_rep_sev and row_rep_sev != "-":
                norm_ev = ev_rep_sev.replace("-", "")
                norm_row = row_rep_sev.replace("-", "")
                if norm_ev == norm_row:
                    score = 3
                else:
                    continue
            elif not ev_rep_sev and (not row_rep_sev or row_rep_sev == "-"):
                score = 2
            elif not row_rep_sev or row_rep_sev == "-":
                score = 1
            else:
                continue

            candidates.append((score, row, matched_ver, matched_mask))

        if not candidates:
            return None

        candidates.sort(key=lambda item: item[0], reverse=True)
        _, best, matched_ver, matched_mask = candidates[0]

        action_2_text = best.get("action2", "") or ""
        if ev_bin and best.get("v2_action2") and _match_bitmask(ev_bin, best["v2_action2"]):
            action_2_text = best.get("action2", "")
        elif ev_bin and best.get("v1_action2") and _match_bitmask(ev_bin, best["v1_action2"]):
            action_2_text = best.get("action2", "")

        return Xid144150DecodeResult(
            xid=event.code,
            subcode=event.subcode or best["subcode"],
            link=event.link,
            intr_info=event.intr_info,
            intr_info_bin=ev_bin or "",
            error_status=event.error_status or best["error_status"],
            matched_version=matched_ver,
            matched_mask=matched_mask,
            in_operation_action=best["in_op"],
            in_operation_guidance=self.resolve_guidance(best["in_op"]),
            investigatory_action=best["inv"],
            investigatory_guidance=self.resolve_guidance(best["inv"]),
            severity=best["severity"],
            reported_severity=best["reported_severity"],
            hw_sw=best["hw_sw"],
            local_remote=best["local_remote"],
            action_2=action_2_text,
        )

    def match_parsing_policy(self, events: List[XidEvent]) -> List[PolicyMatchResult]:
        if not events:
            return []

        xid_154_events = [ev for ev in events if ev.code == 154]
        xid_154_override_text: Optional[str] = None
        if xid_154_events:
            actions = [
                ev.recovery_action_154 or ev.raw_line.strip()
                for ev in xid_154_events
            ]
            xid_154_override_text = "; ".join(dict.fromkeys(a for a in actions if a))

        for rule in self.policies:
            present_specs = [
                sp
                for tok in _split_top_level_specs(rule["xids_present"])
                if (sp := _parse_spec_token(tok)) is not None
            ]
            partial_specs = [
                sp
                for tok in _split_top_level_specs(rule["xids_partial"])
                if (sp := _parse_spec_token(tok)) is not None
            ]
            optional_specs = [
                sp
                for tok in _split_top_level_specs(rule["xids_optional"])
                if (sp := _parse_spec_token(tok)) is not None
            ]

            # 1. All present specs must match at least one event
            if present_specs and not all(
                any(_event_matches_spec(ev, sp) for ev in events)
                for sp in present_specs
            ):
                continue

            # 2. If partial specs exist, at least one must match
            if partial_specs and not any(
                _event_matches_spec(ev, sp) for sp in partial_specs for ev in events
            ):
                continue

            # Ensure rule actually matched something
            if not present_specs and not partial_specs:
                continue

            # 3. Check Absent constraint
            absent_raw = (rule["xids_absent"] or "").strip()
            allowed_specs = present_specs + partial_specs + optional_specs
            if absent_raw == "*":
                uncovered = [
                    ev
                    for ev in events
                    if not any(_event_matches_spec(ev, sp) for sp in allowed_specs)
                ]
                if uncovered:
                    continue
            elif absent_raw:
                absent_specs = [
                    sp
                    for tok in _split_top_level_specs(absent_raw)
                    if (sp := _parse_spec_token(tok)) is not None
                ]
                if any(
                    _event_matches_spec(ev, sp)
                    for sp in absent_specs
                    for ev in events
                ):
                    continue

            matched_codes = sorted(
                {
                    ev.code
                    for ev in events
                    if any(_event_matches_spec(ev, sp) for sp in allowed_specs)
                }
            )

            in_op = rule["in_op"]
            inv = rule["inv"]
            in_op_guidance = self.resolve_guidance(in_op)
            if in_op == "XID_154_EVAL" and xid_154_override_text:
                in_op_guidance = (
                    f"XID 154 terdeteksi pada burst ini -> ikuti recovery action: "
                    f"{xid_154_override_text}"
                )
            elif in_op == "XID_154_EVAL" and not xid_154_override_text:
                in_op_guidance = (
                    f"{in_op_guidance} (Tidak ada XID 154 terdeteksi -> RESTART_APP)"
                )

            return [
                PolicyMatchResult(
                    priority_order=rule["priority"],
                    category=rule["category"],
                    sub_category=rule["sub_category"],
                    job_disruption=rule["job_disruption"],
                    matched_xids=matched_codes,
                    comments=rule["comments"],
                    in_operation_action=in_op,
                    in_operation_guidance=in_op_guidance,
                    investigatory_action=inv,
                    investigatory_guidance=self.resolve_guidance(inv),
                    xid_154_override=xid_154_override_text,
                )
            ]

        return []

    def build_sop_steps(
        self,
        events: List[XidEvent],
        policy_matches: List[PolicyMatchResult],
        decodes_144_150: List[Xid144150DecodeResult],
        has_thermal_or_power_alert: bool = False,
        has_sel_critical: bool = False,
    ) -> List[SopStep]:
        steps: List[SopStep] = []
        step_num = 1
        seen_keys = set()

        def add_step(
            phase: str,
            title: str,
            guidance_class: str,
            action_detail: str,
            related_xids: List[int],
            source_rule: str,
        ) -> None:
            nonlocal step_num
            dedup_key = (phase, guidance_class, tuple(sorted(related_xids)))
            if dedup_key in seen_keys:
                return
            seen_keys.add(dedup_key)
            steps.append(
                SopStep(
                    step_number=step_num,
                    phase=phase,  # type: ignore[arg-type]
                    title=title,
                    guidance_class=guidance_class,
                    action_detail=action_detail,
                    related_xids=sorted(set(related_xids)),
                    source_rule=source_rule,
                )
            )
            step_num += 1

        # 1. XID 154 override notice if present alongside other XIDs
        xid_154_events = [ev for ev in events if ev.code == 154]
        if xid_154_events:
            actions_154 = "; ".join(
                dict.fromkeys(
                    ev.recovery_action_154 or "Ikuti GPU Recovery Action pada XID 154"
                    for ev in xid_154_events
                )
            )
            add_step(
                "IN_OPERATION",
                "Prioritas Override XID 154 (GPU Recovery Action)",
                "XID_154",
                f"XID 154 terdeteksi pada log burst: {actions_154}. "
                f"Sesuai panduan XID Parsing Policy, aksi pemulihan pada XID 154 "
                f"meng-override aksi in-operation umum jika lebih ketat.",
                [154],
                "Xid-Catalog.xlsx / XID 154 Guidance",
            )

        # 2. Primary Policy Match (Tenant In-Operation)
        for pm in policy_matches:
            add_step(
                "IN_OPERATION",
                f"Pemulihan Layanan: {pm.category} - {pm.sub_category}",
                pm.in_operation_action,
                pm.in_operation_guidance,
                pm.matched_xids,
                f"XID Parsing Policy (Priority #{pm.priority_order})",
            )

        # 3. XID 144-150 Register Decode In-Operation Actions
        for dec in decodes_144_150:
            if dec.in_operation_action and dec.in_operation_action != "IGNORE":
                detail = (
                    f"XID {dec.xid} ({dec.subcode}, Link {dec.link if dec.link is not None else 'N/A'}, "
                    f"IntrInfo={dec.intr_info}, ErrStatus={dec.error_status}, "
                    f"Severity={dec.severity}, HW/SW={dec.hw_sw}): "
                    f"{dec.in_operation_guidance}"
                )
                if dec.local_remote:
                    detail += f" | Dampak: {dec.local_remote.replace(chr(10), ' ')}"
                add_step(
                    "IN_OPERATION",
                    f"NVLink5 Decode XID {dec.xid} ({dec.subcode})",
                    dec.in_operation_action,
                    detail,
                    [dec.xid],
                    f"XID 144-150 Decode ({dec.matched_version})",
                )

        # 4. Individual XID In-Operation fallback for XIDs not covered by Policy/Decode
        covered_xids = {
            x for pm in policy_matches for x in pm.matched_xids
        } | {dec.xid for dec in decodes_144_150} | {154}
        unique_codes = sorted({ev.code for ev in events})
        for code in unique_codes:
            if code in covered_xids:
                continue
            info = self.lookup_xid(code)
            in_op = info.get("in_op") or "REPORT_ISSUE"
            add_step(
                "IN_OPERATION",
                f"Tindakan Operasional XID {code} ({info.get('mnemonic', '')})",
                in_op,
                info.get("in_op_guidance", ""),
                [code],
                f"XIDs Sheet (XID {code})",
            )

        # 5. Investigatory Actions (Policy -> 144-150 Decode -> Per-XID)
        for pm in policy_matches:
            if pm.investigatory_action and pm.investigatory_action != "IGNORE":
                add_step(
                    "INVESTIGATORY",
                    f"Investigasi Root Cause: {pm.category} - {pm.sub_category}",
                    pm.investigatory_action,
                    pm.investigatory_guidance,
                    pm.matched_xids,
                    f"XID Parsing Policy (Priority #{pm.priority_order})",
                )

        for dec in decodes_144_150:
            if dec.investigatory_action and dec.investigatory_action != "IGNORE":
                add_step(
                    "INVESTIGATORY",
                    f"Investigasi NVLink5 XID {dec.xid} ({dec.subcode})",
                    dec.investigatory_action,
                    f"{dec.investigatory_guidance} | Local/Remote: {dec.local_remote.replace(chr(10), ' ')}",
                    [dec.xid],
                    f"XID 144-150 Decode ({dec.matched_version})",
                )

        for code in unique_codes:
            if code in covered_xids:
                continue
            info = self.lookup_xid(code)
            inv = info.get("inv") or ""
            if inv and inv != "IGNORE":
                add_step(
                    "INVESTIGATORY",
                    f"Investigasi Lanjutan XID {code} ({info.get('mnemonic', '')})",
                    inv,
                    info.get("inv_guidance", ""),
                    [code],
                    f"XIDs Sheet (XID {code})",
                )

        # 6. BMC SEL / Thermal SDR correlation steps
        if has_thermal_or_power_alert:
            add_step(
                "INVESTIGATORY",
                "Pemeriksaan Thermal / Coolant / Power Tray GB200",
                "THERMAL_SDR_CHECK",
                "Sensor SDR menunjukkan anomali suhu/daya/aliran coolant. Periksa CDU manifold, "
                "cold-plate delta-T, flow rate tray, dan PSU shelf sebelum mengembalikan node ke produksi.",
                [],
                "SDR Telemetry Correlation",
            )
        if has_sel_critical:
            add_step(
                "INVESTIGATORY",
                "Verifikasi Event Kritis BMC IPMI SEL",
                "BMC_SEL_AUDIT",
                "Terdapat event kritis pada BMC SEL. Lakukan audit hardware fault via Redfish/OpenBMC "
                "dan simpan snapshot onekeylog sebelum reset atau RMA.",
                [],
                "BMC SEL Correlation",
            )

        # 7. Final Verification Step
        add_step(
            "VERIFICATION",
            "Verifikasi Kesehatan GPU, NVLink & Workload",
            "POST_RECOVERY_CHECK",
            "Jalankan `nvidia-smi -q` (cek GPU Recovery Action = None & ECC Retired/Remapped Rows), "
            "`nvidia-smi nvlink -s` / Fabric Manager status, dan jalankan DCGM diagnostic (`dcgmi diag -r 2`) "
            "sebelum membuka kembali tray untuk workload AI produksi.",
            unique_codes,
            "GB200 Operational Verification SOP",
        )

        return steps


catalog_engine = XidCatalogEngine()
