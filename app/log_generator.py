"""Live-time NVIDIA GB200 log generator for SEL, SDR, onekeylog, nvidia-bug-report, and XIDs."""

from __future__ import annotations

import io
import random
import tarfile
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Tuple

from app.models import GenerateLogRequest, GenerateLogResponse
from app.xid_catalog import catalog_engine

SCENARIOS: Dict[str, str] = {
    "nvlink5_si_disruption": "NVLink5 Signal Integrity Disruption (XID 149 + 145 + 154)",
    "nvdebug_gb200_bundle": "NVDebug GB200 Full Bundle (dmesg + kern.log + IPMI SEL/SDR + XID)",
    "hbm_ecc_row_remap": "HBM3e ECC DBE + Row Remap Pass (XID 48 + 63 + 94 + 171)",
    "hbm_ecc_remap_fail": "HBM3e ECC DBE + Row Remap Fail (XID 48 + 64 + 95)",
    "c2c_thermal_spike": "Grace-Blackwell C2C Link & Coolant Thermal Spike (XID 173 + SDR/SEL)",
    "gsp_timeout_oom": "GSP Firmware Timeout & Heap OOM (XID 183 + 119 + 120 + 154)",
    "pcie_fallen_off_bus": "PCIe Gen5 Link Drop / Fallen Off The Bus (XID 79 + AER + SEL)",
    "custom": "Custom XID Selection (Katalog Xid-Catalog.xlsx)",
}

KAYTUS_SCENARIOS: Dict[str, str] = {
    "kaytus_onekeylog_psu_thermal": "KAYTUS NF5468/G7: PSU Redundancy Lost & Thermal Spike (OneKeyLog + SEL/SDR)",
    "kaytus_pcie_gpu_aer": "KAYTUS Server: PCIe Gen5 AER Uncorrectable & GPU XID 79 (OneKeyLog + dmesg)",
    "kaytus_memory_ecc": "KAYTUS Server: DDR5/DIMM Memory ECC Uncorrectable & BMC SEL Assertion",
    "kaytus_onekeylog_ecc_pcie": "KAYTUS Server (2TE600612 Onekeylog): Memory Uncorrectable ECC + PCIe Bus Fatal",
}

ALL_SCENARIOS: Dict[str, str] = {**SCENARIOS, **KAYTUS_SCENARIOS}


def _live_ts(offset_sec: int = 0) -> str:
    dt = datetime.now().astimezone() + timedelta(seconds=offset_sec)
    ms = f"{dt.microsecond // 1000:03d}"
    tz_raw = dt.strftime("%z")  # e.g. +0700
    tz_fmt = f"{tz_raw[:3]}:{tz_raw[3:]}" if len(tz_raw) == 5 else "Z"
    return f"{dt.strftime('%Y-%m-%dT%H:%M:%S')}.{ms}{tz_fmt}"


def _ipmi_date_time(offset_sec: int = 0) -> Tuple[str, str]:
    dt = datetime.now().astimezone() + timedelta(seconds=offset_sec)
    return dt.strftime("%m/%d/%Y"), dt.strftime("%H:%M:%S")


def generate_live_gb200_logs(req: GenerateLogRequest) -> GenerateLogResponse:
    rack = (req.rack_identity or "CGK3A-RACK04-TRAY02").strip()
    scenario = req.scenario if req.scenario in ALL_SCENARIOS else "nvlink5_si_disruption"
    scenario_label = ALL_SCENARIOS[scenario]
    now_iso = _live_ts(0)
    d_date, d_time = _ipmi_date_time(0)
    d_date2, d_time2 = _ipmi_date_time(2)

    gpu_slot = random.choice(["0000:08:00.0", "0000:09:00.0", "0000:18:00.0", "0000:19:00.0"])
    mgmt_ip = f"10.140.{random.randint(10, 90)}.{random.randint(20, 220)}"
    bmc_ip = f"10.140.{random.randint(10, 90)}.{random.randint(20, 220)}"
    mac_addr = "0c:42:a1:{:02x}:{:02x}:{:02x}".format(
        random.randint(16, 240), random.randint(16, 240), random.randint(16, 240)
    )

    xid_lines: List[str] = [
        f"{_live_ts(-3)} {rack} kernel: NVRM: NVIDIA GB200 Grace-Blackwell Driver 575.51.03"
    ]
    sel_lines: List[str] = []
    sdr_lines: List[str] = []
    onekey_extra: List[str] = []
    bug_extra: List[str] = []

    if scenario in ("nvlink5_si_disruption", "nvdebug_gb200_bundle"):
        xid_lines.extend([
            f"{_live_ts(-2)} {rack} kernel: NVRM: Xid (PCI:{gpu_slot}): 149 NETIR_LINK_EVT Fatal XC0 Injected0 link 4 (0x00400011 0x00000000 0x00000001 0x00000000 0x00000000 0x00000000 0x00000000)",
            f"{_live_ts(-1)} {rack} kernel: NVRM: Xid (PCI:{gpu_slot}): 145 RLW_SRC_TRACK Nonfatal XC0 Injected0 link 4 (0x00000007 0x00000004 0x00000000 0x00000000 0x00000000 0x00000000 0x00000000)",
            f"{now_iso} {rack} kernel: NVRM: Xid (PCI:{gpu_slot}): 45, pid=51204, name=nccl_allreduce, Preemptive cleanup due to NVLink link 4 fault",
            f"{_live_ts(1)} {rack} kernel: NVRM: Xid (PCI:{gpu_slot}): 154, GPU recovery action changed from 0x0 (None) to 0x2 (Drain and Reset)",
        ])
        sel_lines.extend([
            f"0x0101 | {d_date} | {d_time} | NVLink Fabric | NVLINK5_Port_04 | Link Down SI Fault | Critical",
            f"0x0102 | {d_date2} | {d_time2} | GPU Subsystem | GPU_Recovery | Drain and Reset Asserted | Warning",
        ])
        sdr_lines.extend([
            "GPU0_Core_Temp   | 73.8 degrees C | ok",
            "NVSW_SerDes_Temp | 88.4 degrees C | nc",
            "Coolant_Inlet    | 29.5 degrees C | ok",
            "Coolant_Outlet   | 40.9 degrees C | ok",
            "Tray_Total_Power | 5310 Watts     | ok",
        ])
        onekey_extra.append("NVSwitch_Fabric=Link 4 high BER / retransmission timeout detected")
        bug_extra.extend([
            "  GPU Recovery Action: Drain and Reset",
            "  NVLink Link 4 State: Inactive (Signal Integrity Fault)",
        ])

    elif scenario == "hbm_ecc_row_remap":
        xid_lines.extend([
            f"{_live_ts(-2)} {rack} kernel: NVRM: Xid (PCI:{gpu_slot}): 171, pid=41902, name=train_llm, UNCORRECTABLE_DRAM_ERROR in HBM3e bank 14",
            f"{_live_ts(-1)} {rack} kernel: NVRM: Xid (PCI:{gpu_slot}): 48, pid=41902, name=train_llm, An uncorrectable double bit error (DBE) has been detected on GPU in the framebuffer",
            f"{now_iso} {rack} kernel: NVRM: Xid (PCI:{gpu_slot}): 63, pid=41902, name=train_llm, Successful row remapping event on HBM3e",
            f"{_live_ts(1)} {rack} kernel: NVRM: Xid (PCI:{gpu_slot}): 94, pid=41902, name=train_llm, Contained memory error",
            f"{_live_ts(2)} {rack} kernel: NVRM: Xid (PCI:{gpu_slot}): 154, GPU recovery action changed from 0x0 (None) to 0x1 (GPU Reset Required)",
        ])
        sel_lines.extend([
            f"0x0201 | {d_date} | {d_time} | Memory ECC | HBM3e_GPU0 | Uncorrectable ECC DBE Asserted | Critical",
            f"0x0202 | {d_date2} | {d_time2} | Memory ECC | Row_Remapper | Row Remapping Pending Reset | Asserted",
        ])
        sdr_lines.extend([
            "GPU0_Core_Temp   | 76.1 degrees C | ok",
            "GPU0_HBM_Temp    | 84.5 degrees C | ok",
            "Coolant_Inlet    | 30.1 degrees C | ok",
            "Coolant_Outlet   | 42.2 degrees C | ok",
            "Tray_Total_Power | 5480 Watts     | ok",
        ])
        onekey_extra.append("HBM3e_RAS=Uncorrectable DBE triggered dynamic row remapping (XID 63)")
        bug_extra.extend([
            "  GPU Recovery Action: GPU Reset Required",
            "  Row Remapping Pending: Yes",
            "  ECC Uncorrectable DRAM Count: 1",
        ])

    elif scenario == "hbm_ecc_remap_fail":
        xid_lines.extend([
            f"{_live_ts(-2)} {rack} kernel: NVRM: Xid (PCI:{gpu_slot}): 48, pid=62011, name=megatron, An uncorrectable double bit error (DBE) on HBM3e",
            f"{_live_ts(-1)} {rack} kernel: NVRM: Xid (PCI:{gpu_slot}): 64, pid=62011, name=megatron, Row remapping failure - spare rows exhausted",
            f"{now_iso} {rack} kernel: NVRM: Xid (PCI:{gpu_slot}): 95, pid=62011, name=megatron, Uncontained memory error affecting multiple channels",
            f"{_live_ts(1)} {rack} kernel: NVRM: Xid (PCI:{gpu_slot}): 154, GPU recovery action changed from 0x0 (None) to 0x2 (Node Reboot Required)",
        ])
        sel_lines.extend([
            f"0x0301 | {d_date} | {d_time} | Memory ECC | HBM3e_GPU0 | Row Remap Failure / Uncontained Poison | Critical",
        ])
        sdr_lines.extend([
            "GPU0_Core_Temp   | 79.4 degrees C | ok",
            "GPU0_HBM_Temp    | 89.2 degrees C | nc",
            "Coolant_Inlet    | 30.8 degrees C | ok",
            "Tray_Total_Power | 5510 Watts     | ok",
        ])
        onekey_extra.append("HBM3e_RAS=Row remapping failed (XID 64) - GPU RMA candidate")
        bug_extra.extend([
            "  GPU Recovery Action: Node Reboot Required",
            "  Row Remapping Failure: Yes",
            "  ECC Uncorrectable DRAM Count: 3",
        ])

    elif scenario == "c2c_thermal_spike":
        xid_lines.extend([
            f"{_live_ts(-2)} {rack} kernel: NVRM: Xid (PCI:{gpu_slot}): 121, C2C_ERROR corrected CRC/REPLAY threshold reached STATUS_REG=0x5",
            f"{now_iso} {rack} kernel: NVRM: Xid (PCI:{gpu_slot}): 173, C2C_FATAL_LINK_FAILURE high rate of C2C corrected errors to Grace CPU",
            f"{_live_ts(1)} {rack} kernel: NVRM: Xid (PCI:{gpu_slot}): 163, PSHC_DISENGAGED thermal event triggered power smoothing disengage",
        ])
        sel_lines.extend([
            f"0x0401 | {d_date} | {d_time} | Temperature | Coolant_Outlet | Upper Critical going high | Critical",
            f"0x0402 | {d_date2} | {d_time2} | Cooling Unit | CDU_Flow_Rate | Lower Critical going low | Critical",
        ])
        sdr_lines.extend([
            "GPU0_Core_Temp   | 93.6 degrees C | cr",
            "GPU0_HBM_Temp    | 96.1 degrees C | cr",
            "Coolant_Inlet    | 38.4 degrees C | nc",
            "Coolant_Outlet   | 56.8 degrees C | cr",
            "Coolant_Flow     | 6.1 LPM        | cr",
            "Tray_Total_Power | 5790 Watts     | nc",
        ])
        onekey_extra.append("CDU_Loop_Status=CRITICAL (Low flow rate 6.1 LPM, Coolant Outlet 56.8C)")
        bug_extra.extend([
            "  GPU Recovery Action: None (Thermal Throttling & C2C Link Instability)",
            "  Thermal Slowdown: Active (SW Thermal Slowdown)",
        ])

    elif scenario == "gsp_timeout_oom":
        xid_lines.extend([
            f"{_live_ts(-2)} {rack} kernel: NVRM: Xid (PCI:{gpu_slot}): 183, pid=19822, name=vllm_worker, GSP_OOM_ERROR internal firmware heap allocation failed",
            f"{_live_ts(-1)} {rack} kernel: NVRM: Xid (PCI:{gpu_slot}): 119, pid=19822, name=vllm_worker, GSP_RPC_TIMEOUT waiting for GSP RPC response",
            f"{now_iso} {rack} kernel: NVRM: Xid (PCI:{gpu_slot}): 120, pid=19822, name=vllm_worker, GSP_ERROR firmware halt detected",
            f"{_live_ts(1)} {rack} kernel: NVRM: Xid (PCI:{gpu_slot}): 154, GPU recovery action changed from 0x0 (None) to 0x1 (GPU Reset Required)",
        ])
        sel_lines.extend([
            f"0x0501 | {d_date} | {d_time} | Firmware | GSP_Core | GSP RPC Timeout / Halt | Critical",
        ])
        sdr_lines.extend([
            "GPU0_Core_Temp   | 69.2 degrees C | ok",
            "Coolant_Inlet    | 29.0 degrees C | ok",
            "Tray_Total_Power | 4120 Watts     | ok",
        ])
        onekey_extra.append("GSP_Firmware=RPC watchdog timeout observed after GSP internal heap OOM")
        bug_extra.extend([
            "  GPU Recovery Action: GPU Reset Required",
            "  GSP Firmware Status: Halted / Timeout",
        ])

    elif scenario == "pcie_fallen_off_bus":
        xid_lines.extend([
            f"{_live_ts(-2)} {rack} kernel: pcieport 0000:00:01.0: AER: Corrected/Uncorrected error received: 0000:08:00.0",
            f"{_live_ts(-1)} {rack} kernel: NVRM: Xid (PCI:{gpu_slot}): 79, GPU has fallen off the bus",
            f"{now_iso} {rack} kernel: NVRM: Xid (PCI:{gpu_slot}): 154, GPU recovery action changed from 0x0 (None) to 0x2 (Node Reboot Required)",
        ])
        sel_lines.extend([
            f"0x0601 | {d_date} | {d_time} | PCI Express | Slot_PCIe_08 | Surprise Link Down / Off Bus | Critical",
        ])
        sdr_lines.extend([
            "GPU0_Core_Temp   | 0.0 degrees C  | ns",
            "Coolant_Inlet    | 28.9 degrees C | ok",
            "Tray_Total_Power | 2950 Watts     | ok",
        ])
        onekey_extra.append("PCIe_RootPort=Link down on 0000:08:00.0 (PCIe Surprise Link Down)")
        bug_extra.extend([
            "  GPU Recovery Action: Node Reboot Required",
            "  PCIe Current Link Speed: Unknown (GPU Unreachable)",
        ])

    elif scenario == "kaytus_onekeylog_ecc_pcie":
        dmesg_lines.extend(
            [
                f"{_live_ts(-5)} {rack} kernel: ipmi_si: KAYTUS BMC SEL Memory Uncorrectable ECC / Memhot - Assert (OID 1.3.6.1.4.1.37945.1.1.0.814849)",
                f"{_live_ts(-3)} {rack} kernel: pcieport 0000:5d:00.0: AER: Uncorrectable (Fatal) error received - PCIe Bus Fatal Error (OID 1.3.6.1.4.1.37945.1.1.0.1273610)",
            ]
        )
        sel_lines.extend(
            [
                f"0x0901 | {_sel_ts(-4)} | Memory | DIMM_A1_Status | Uncorrectable ECC / Memhot - Assert | Critical",
                f"0x0902 | {_sel_ts(-2)} | PCIe | PCIe_Slot_02 | PCIe Bus Fatal / Uncorrectable Error - Assert | Critical",
            ]
        )
        sdr_lines.extend(
            [
                "DIMM_Temp_Max    | 86.0 degrees C | cr",
                "Sys_Inlet_Temp   | 34.5 degrees C | ok",
                "PSU0_Status      | 1 | ok",
                "PSU1_Status      | 1 | ok",
            ]
        )
        onekey_lines.extend(
            [
                "CriticalFlag=1",
                "NONCriticalFlag=1",
                "Event: Memory Uncorrectable ECC / Memhot - Assert (0x0c6f01)",
                "Event: PCIe Bus Fatal / Uncorrectable Error - Assert (0x136f0a)",
            ]
        )
        bug_lines.append("KAYTUS Onekeylog IEC_Diag/Maintenance/ipmi/sel_list: Memory ECC + PCIe Bus Fatal")
    elif scenario == "kaytus_onekeylog_psu_thermal":
        xid_lines.extend([
            f"{_live_ts(-1)} {rack} kernel: ipmi_si: BMC Power Supply 2 AC Lost / Redundancy Lost",
            f"{now_iso} {rack} kernel: NVRM: Xid (PCI:{gpu_slot}): 163, PSHC_DISENGAGED power brake / thermal throttling event on KAYTUS chassis",
        ])
        sel_lines.extend([
            f"0x0801 | {d_date} | {d_time} | Power Supply | PSU2_Status | Power Supply AC Lost / Redundancy Lost | Critical",
            f"0x0802 | {d_date2} | {d_time2} | Temperature | Sys_Inlet_Temp | Upper Critical going high | Critical",
        ])
        sdr_lines.extend([
            "Sys_Inlet_Temp   | 43.5 degrees C | cr",
            "CPU0_Core_Temp   | 89.0 degrees C | nc",
            "PSU1_Power_Out   | 1850 Watts     | ok",
            "PSU2_Power_Out   | 0 Watts        | cr",
            "Fan_Sys_01       | 14200 RPM      | ok",
        ])
        onekey_extra.extend([
            "Vendor=KAYTUS",
            "Model=NF5468G7",
            "BMC_Firmware=6.12.04-kaytus-openbmc",
            "PSU_Health=DEGRADED (PSU2 AC Lost, Redundancy Lost)",
        ])
        bug_extra.append("  GPU Power Brake: Active due to KAYTUS PSU2 AC Lost")

    elif scenario == "kaytus_pcie_gpu_aer":
        xid_lines.extend([
            f"{_live_ts(-2)} {rack} kernel: pcieport 0000:80:01.0: AER: Uncorrected (Fatal) error received: 0000:{gpu_slot[5:]}",
            f"{_live_ts(-1)} {rack} kernel: NVRM: Xid (PCI:{gpu_slot}): 79, GPU has fallen off the bus",
            f"{now_iso} {rack} kernel: NVRM: Xid (PCI:{gpu_slot}): 154, GPU recovery action changed from 0x0 (None) to 0x2 (Node Reboot Required)",
        ])
        sel_lines.extend([
            f"0x0811 | {d_date} | {d_time} | PCI Express | Riser2_Slot3 | PCIe Fatal AER / Surprise Link Down | Critical",
        ])
        sdr_lines.extend([
            "Sys_Inlet_Temp   | 27.2 degrees C | ok",
            "GPU0_Core_Temp   | 0.0 degrees C  | ns",
            "Tray_Total_Power | 1420 Watts     | ok",
        ])
        onekey_extra.extend([
            "Vendor=KAYTUS",
            "Model=NF5468G7",
            "PCIe_Riser2=Slot3 Link Down / AER Fatal Uncorrectable",
        ])
        bug_extra.append("  GPU Recovery Action: Node Reboot Required (PCIe Off Bus)")

    elif scenario == "kaytus_memory_ecc":
        xid_lines.extend([
            f"{_live_ts(-2)} {rack} kernel: EDAC MC1: 1 UE multi-bit ECC on DIMM_B1 (KAYTUS NF5280G7)",
            f"{_live_ts(-1)} {rack} kernel: NVRM: Xid (PCI:{gpu_slot}): 48, An uncorrectable double bit error (DBE) detected",
            f"{now_iso} {rack} kernel: NVRM: Xid (PCI:{gpu_slot}): 64, Row remapping failure",
        ])
        sel_lines.extend([
            f"0x0821 | {d_date} | {d_time} | Memory | DIMM_B1 | Uncorrectable ECC Memory Error | Critical",
        ])
        sdr_lines.extend([
            "Sys_Inlet_Temp   | 26.8 degrees C | ok",
            "DIMM_B1_Temp     | 54.0 degrees C | ok",
        ])
        onekey_extra.extend([
            "Vendor=KAYTUS",
            "Model=NF5280G7",
            "Memory_RAS=DIMM_B1 Uncorrectable ECC asserted in OneKeyLog",
        ])
        bug_extra.append("  ECC Uncorrectable Error: Asserted")

    else:  # custom
        codes = req.custom_xids or [48, 63, 154]
        for idx, code in enumerate(codes):
            info = catalog_engine.lookup_xid(int(code))
            mnemonic = info.get("mnemonic", "CUSTOM_XID")
            if 144 <= int(code) <= 150:
                xid_lines.append(
                    f"{_live_ts(idx)} {rack} kernel: NVRM: Xid (PCI:{gpu_slot}): {code} "
                    f"NETIR_LINK_EVT Fatal XC0 Injected0 link 2 (0x00400011 0x00000000 0x00000000)"
                )
            elif int(code) == 154:
                xid_lines.append(
                    f"{_live_ts(idx)} {rack} kernel: NVRM: Xid (PCI:{gpu_slot}): 154, "
                    "GPU recovery action changed from 0x0 (None) to 0x1 (GPU Reset Required)"
                )
            else:
                xid_lines.append(
                    f"{_live_ts(idx)} {rack} kernel: NVRM: Xid (PCI:{gpu_slot}): {code}, "
                    f"pid=33100, name=cuda_worker, {mnemonic}"
                )
        sel_lines.append(
            f"0x0701 | {d_date} | {d_time} | GPU Subsystem | Custom_XID_Trigger | Events: {','.join(str(c) for c in codes)} | Asserted"
        )
        sdr_lines.extend([
            "GPU0_Core_Temp   | 75.0 degrees C | ok",
            "Coolant_Inlet    | 29.4 degrees C | ok",
            "Tray_Total_Power | 5120 Watts     | ok",
        ])
        onekey_extra.append(f"Custom_Simulation=Generated XIDs {', '.join(str(c) for c in codes)}")
        bug_extra.append("  GPU Recovery Action: Check XID 154 / SOP")

    onekey_content = "\n".join(
        [
            "[ONEKEYLOG LIVE STREAM]",
            f"Tray_Identity={rack}",
            f"Timestamp={now_iso}",
            f"Scenario={scenario_label}",
            f"Mgmt_IP={mgmt_ip}",
            f"BMC_IP={bmc_ip}",
            f"OOB_MAC={mac_addr}",
            "BMC Firmware=24.08.02-gb200-openbmc",
            "SBIOS=02.11.04-grace",
            "Leak_Sensor=DRY",
            *onekey_extra,
        ]
    )

    bug_content = "\n".join(
        [
            "================================================================================",
            f"NVIDIA BUG REPORT (LIVE GENERATED) - {rack}",
            f"Timestamp: {now_iso}",
            f"Host Mgmt IP: {mgmt_ip} | MAC: {mac_addr}",
            "================================================================================",
            "Driver Version: 575.51.03",
            "CUDA Version: 12.9",
            "VBIOS Version: 97.00.90.00.00",
            "Product Name: NVIDIA GB200",
            f"GPU {gpu_slot}:",
            *bug_extra,
        ]
    )

    files: Dict[str, str] = {}
    if req.include_xid:
        files["dmesg_xid.log"] = "\n".join(xid_lines) + "\n"
    if req.include_sel:
        files["bmc_ipmi_sel.log"] = "\n".join(sel_lines) + "\n"
    if req.include_sdr:
        files["sdr_sensors.out"] = "\n".join(sdr_lines) + "\n"
    if req.include_onekeylog:
        files["onekeylog.txt"] = onekey_content + "\n"
    if req.include_nvidia_bug_report:
        files["nvidia-bug-report.log"] = bug_content + "\n"

    if not files:
        files["dmesg_xid.log"] = "\n".join(xid_lines) + "\n"

    preview_parts = [f"=== FILE: {name} ===\n{body}" for name, body in files.items()]
    return GenerateLogResponse(
        generated_at=now_iso,
        rack_identity=rack,
        scenario=scenario,
        scenario_label=scenario_label,
        files=files,
        combined_preview="\n".join(preview_parts),
    )


def package_generated_tar_gz(rack_identity: str, files: Dict[str, str]) -> bytes:
    buf = io.BytesIO()
    safe_rack = "".join(c if c.isalnum() or c in "-_" else "_" for c in rack_identity) or "gb200"
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for fname, content in files.items():
            raw = content.encode("utf-8")
            ti = tarfile.TarInfo(name=f"{safe_rack}/{fname}")
            ti.size = len(raw)
            tf.addfile(ti, io.BytesIO(raw))
    return buf.getvalue()
