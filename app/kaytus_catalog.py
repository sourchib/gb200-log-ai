"""Separated KAYTUS Server SNMP OID & Trap Alert Reference Catalog (V1.0)."""

from __future__ import annotations

import re
from typing import Any, Dict, List

from app.models import SopStep

KAYTUS_ENTERPRISE_OID = "1.3.6.1.4.1.37945"

# Key SNMP Get/Set OID Reference groups from KAYTUS Reference Library V1.0
KAYTUS_OID_GROUPS: Dict[str, Dict[str, str]] = {
    "serverCPUStatusInfo": {
        "oid": "1.3.6.1.4.1.37945.3.1.1.1",
        "description": "CPU health status (0: Absent, 1: OK, 2: Warning, 3: Critical) & cores/TDP/cache",
    },
    "serverMEMStatusInfo": {
        "oid": "1.3.6.1.4.1.37945.3.1.1.2",
        "description": "Memory DIMM health status, manufacturer, SN, capacity, speed",
    },
    "serverPCIEStatusInfo": {
        "oid": "1.3.6.1.4.1.37945.3.1.1.3",
        "description": "PCIe device overall health, slot location, vendor, rated width & speed",
    },
    "serverPSUStatusInfo": {
        "oid": "1.3.6.1.4.1.37945.3.1.1.7",
        "description": "PSU health, input/output power/voltage/current, temperature, status word",
    },
    "serverFANStatusInfo": {
        "oid": "1.3.6.1.4.1.37945.3.1.1.8",
        "description": "Fan health, speed (RPM), duty ratio, and thresholds",
    },
    "serverRAIDStatusInfo": {
        "oid": "1.3.6.1.4.1.37945.3.1.1.9",
        "description": "RAID controller health, model, SN, firmware version",
    },
    "serverTemperatureMonitorStatusInfo": {
        "oid": "1.3.6.1.4.1.37945.3.1.2.1",
        "description": "Inlet_Temp, Outlet_Temp, CPU_Temp_Max, DIMM_Temp_Max, GPU_Temp_Max",
    },
    "serverHealthSummary": {
        "oid": "1.3.6.1.4.1.37945.3.1.3.1",
        "description": "Overall server, PSU, temperature, fan, HDD, memory, CPU, voltage, RAID status",
    },
}

# Trap Alert Reference Library entries (Assert events with actionable KAYTUS SOPs)
KAYTUS_TRAP_ALERTS: List[Dict[str, Any]] = [
    {
        "alarm_type": "Temperature Alarm",
        "alarm_name": "Temperature Upper Critical / Non-Recoverable - Assert",
        "severity_level": 2,
        "oid": "1.3.6.1.4.1.37945.1.1.0.65801",
        "hex_oid": "0x010189",
        "keywords": ["temperature upper critical", "inlet_temp", "outlet_temp", "overtemperature", "thermal trip"],
        "suggestion": (
            "Step 1: Check that the ambient temperature is within the normal range.\n"
            "Step 2: Check that all the fans are functioning properly.\n"
            "Step 3: Check that the air inlet or outlet is not blocked.\n"
            "Step 4: Power off the server and make sure the air duct & heatsink are installed correctly.\n"
            "Step 5: Replace the abnormal device/DIMM/CPU if needed and contact KAYTUS technical support."
        ),
    },
    {
        "alarm_type": "Power Alarm",
        "alarm_name": "Power Supply Redundancy Lost / AC Lost - Assert",
        "severity_level": 2,
        "oid": "1.3.6.1.4.1.37945.1.1.0.527105",
        "hex_oid": "0x080b00",
        "keywords": ["redundancy lost", "ac lost", "power supply input lost", "power supply failure", "psu throttle"],
        "suggestion": (
            "Step 1: Power off the server and check if the PSU has failed, is properly seated, or has loose cable connections.\n"
            "Step 2: Replace the failed PSU and check if the alarm clears.\n"
            "Step 3: Contact the KAYTUS technical support engineer."
        ),
    },
    {
        "alarm_type": "Power Alarm",
        "alarm_name": "Voltage / Current Threshold Alarm - Assert",
        "severity_level": 2,
        "oid": "1.3.6.1.4.1.37945.1.1.0.131330",
        "hex_oid": "0x020100",
        "keywords": ["voltage lower critical", "voltage upper critical", "current upper critical"],
        "suggestion": (
            "Step 1: Replace the failed PSU and check if the alarm clears.\n"
            "Step 2: Replace the motherboard and check if the alarm clears.\n"
            "Step 3: Contact the KAYTUS technical support engineer."
        ),
    },
    {
        "alarm_type": "Hardware Alarm",
        "alarm_name": "Fan Speed / Fan Failure Alarm - Assert",
        "severity_level": 2,
        "oid": "1.3.6.1.4.1.37945.1.1.0.262402",
        "hex_oid": "0x040701",
        "keywords": ["fan speed lower", "fan status transition", "fan redundancy lost", "fan_sys"],
        "suggestion": (
            "Step 1: Swap the fans to see if the error follows the fan.\n"
            "Step 2: Replace the faulty fan module and check if the alarm clears.\n"
            "Step 3: Replace the fan board and check if the alarm clears.\n"
            "Step 4: Contact the KAYTUS technical support engineer."
        ),
    },
    {
        "alarm_type": "System Alarm",
        "alarm_name": "Cooling Liquid Leakage & Power Off - Assert",
        "severity_level": 2,
        "oid": "1.3.6.1.4.1.37945.1.1.0.356103",
        "hex_oid": "0x0a0a15",
        "keywords": ["liquid leakage", "leakage line"],
        "suggestion": (
            "Step 1: Check if any liquid leakage occurs and verify leakage detection cable seating.\n"
            "Step 2: Replace the cold plate module.\n"
            "Step 3: Contact the KAYTUS technical support engineer."
        ),
    },
    {
        "alarm_type": "Hardware Alarm",
        "alarm_name": "CPU Catterror / IERR / Machine Check Exception - Assert",
        "severity_level": 2,
        "oid": "1.3.6.1.4.1.37945.1.1.0.487168",
        "hex_oid": "0x076f00",
        "keywords": ["catterror", "ierr", "machine check exception", "cpu socket disable", "prochot"],
        "suggestion": (
            "Step 1: Swap the CPUs to see if the error follows the CPU.\n"
            "Step 2: Replace the faulty CPU and check if the alarm clears.\n"
            "Step 3: Replace the motherboard and check if the alarm clears.\n"
            "Step 4: Contact the KAYTUS technical support engineer."
        ),
    },
    {
        "alarm_type": "Hardware Alarm",
        "alarm_name": "Memory Uncorrectable ECC / Memhot - Assert",
        "severity_level": 2,
        "oid": "1.3.6.1.4.1.37945.1.1.0.814849",
        "hex_oid": "0x0c6f01",
        "keywords": ["uncorrectable ecc", "multi-bit ecc", "dimm", "memhot", "memory scrub failed"],
        "suggestion": (
            "Step 1: Power off the server and check if the suspect DIMM is properly seated.\n"
            "Step 2: Reseat the DIMM properly and check if the alarm clears.\n"
            "Step 3: Replace the failed DIMM and check if the alarm clears.\n"
            "Step 4: Contact the KAYTUS technical support engineer."
        ),
    },
    {
        "alarm_type": "Hardware Alarm",
        "alarm_name": "PCIe Bus Fatal / Uncorrectable Error - Assert",
        "severity_level": 2,
        "oid": "1.3.6.1.4.1.37945.1.1.0.1273610",
        "hex_oid": "0x136f0a",
        "keywords": ["pcie fatal", "aer", "bus fatal error", "bus uncorrectable", "surprise link down", "riser"],
        "suggestion": (
            "Step 1: Power off the server and check if the PCIe card is receiving proper power and properly seated.\n"
            "Step 2: Replace the suspect PCIe card / riser and check if the alarm clears.\n"
            "Step 3: Replace the motherboard and check if the alarm clears.\n"
            "Step 4: Contact the KAYTUS technical support engineer."
        ),
    },
    {
        "alarm_type": "Hardware Alarm",
        "alarm_name": "Hard Disk Drive / RAID Fault - Assert",
        "severity_level": 2,
        "oid": "1.3.6.1.4.1.37945.1.1.0.880385",
        "hex_oid": "0x0d6f01",
        "keywords": ["hard disk drive detected fault", "disk in failed array", "raid physical device failed", "nvme"],
        "suggestion": (
            "Step 1: Check if the failed drive is properly seated; reseat or replace the failed drive.\n"
            "Step 2: Rebuild the RAID array if applicable and verify the alarm clears.\n"
            "Step 3: Contact the KAYTUS technical support engineer."
        ),
    },
]


def match_kaytus_traps(text_blob: str) -> List[Dict[str, Any]]:
    """Match KAYTUS SNMP Trap Library rules against parsed SEL/SDR/OneKeyLog text."""
    lower = (text_blob or "").lower()
    if not lower:
        return []
    matched: List[Dict[str, Any]] = []
    for trap in KAYTUS_TRAP_ALERTS:
        if any(kw in lower for kw in trap["keywords"]) or trap["hex_oid"].lower() in lower:
            matched.append(trap)
    return matched


def build_kaytus_sop_steps(matched_traps: List[Dict[str, Any]], start_step: int = 1) -> List[SopStep]:
    """Convert matched KAYTUS SNMP Trap Alerts into structured SopStep entries with LED & Escalation SOP."""
    steps: List[SopStep] = []
    num = start_step
    for trap in matched_traps:
        steps.append(
            SopStep(
                step_number=num,
                phase="IN_OPERATION" if trap["severity_level"] >= 2 else "INVESTIGATORY",
                title=f"[KAYTUS {trap['alarm_type']}] {trap['alarm_name']}",
                guidance_class=f"SNMP_OID_{trap['hex_oid']}",
                action_detail=trap["suggestion"],
                related_xids=[],
                source_rule=f"KAYTUS SNMP Trap Library V1.0 ({trap['oid']})",
            )
        )
        num += 1

    steps.append(
        SopStep(
            step_number=num,
            phase="INVESTIGATORY",
            title="[KAYTUS SOP-STORAGE-SERVER-002] Verifikasi LED Indicator & Escalation Matrix",
            guidance_class="KAYTUS_LED_ESCALATION",
            action_detail=(
                "1. Cek LED Panel: System/Memory/Fan/Power Status (Off=Normal, Blinking Red=Warning, Solid Red=Critical); "
                "PSU LED (Solid Green=Normal, Blinking Amber=Warning, Solid Amber=Critical Shutdown); "
                "Drive LED (Solid Red=Fail, Solid Pink=Rebuild).\n"
                "2. Escalation Matrix: Minor (recover otomatis) -> Monitor L2; "
                "Major (amber tidak recover) -> Power cycle, inspeksi fisik & eskalasi Aivres/KAYTUS Support; "
                "Critical (totally down) -> Inspeksi fisik segera & replace sparepart via Aivres/KAYTUS Support."
            ),
            related_xids=[],
            source_rule="SOP-STORAGE-SERVER-002 & KAYTUS KR2280V2/KR2290 User Manual",
        )
    )
    return steps
