"""Realistic NVIDIA GB200 NVL72 sample log bundle for 'Uji Sample GB200'."""

from __future__ import annotations

import io
import tarfile
from datetime import datetime, timezone
from typing import List, Tuple


def build_sample_gb200_bundle(rack_identity: str = "CGK3A-RACK04-TRAY02") -> List[Tuple[str, bytes]]:
    """Build an in-memory .tar.gz GB200 log bundle with onekeylog, nvidia-bug-report, SEL, SDR, and XIDs."""
    local_now = datetime.now().astimezone()
    now = local_now.isoformat(timespec="seconds")
    sel_date = local_now.strftime("%m/%d/%Y")
    sel_time = local_now.strftime("%H:%M:%S")

    dmesg_xid = f"""{now} {rack_identity} kernel: NVRM: loading NVIDIA UNIX Open Kernel Module for aarch64  575.51.03
{now} {rack_identity} kernel: NVRM: Xid (PCI:0000:08:00.0): 149 NETIR_LINK_EVT Fatal XC0 Injected0 link 4 (0x00400011 0x00000000 0x00000001 0x00000000 0x00000000 0x00000000 0x00000000)
{now} {rack_identity} kernel: NVRM: Xid (PCI:0000:08:00.0): 145 RLW_SRC_TRACK Nonfatal XC0 Injected0 link 4 (0x00000007 0x00000004 0x00000000 0x00000000 0x00000000 0x00000000 0x00000000)
{now} {rack_identity} kernel: NVRM: Xid (PCI:0000:08:00.0): 45, pid=48102, name=pt_main_thread, Preemptive cleanup due to previous NVLink error
{now} {rack_identity} kernel: NVRM: Xid (PCI:0000:08:00.0): 154, GPU recovery action changed from 0x0 (None) to 0x2 (Drain and Reset)
{now} {rack_identity} kernel: NVRM: Xid (PCI:0000:09:00.0): 149 NETIR_LINK_DOWN Nonfatal XC0 Injected0 link -1 (0x00400011 0x00000000 0x00000000 0x00000000 0x00000000 0x00000000 0x00000000)
"""

    nvidia_bug_report = f"""================================================================================
NVIDIA BUG REPORT - GB200 Grace Blackwell Superchip
Timestamp: {now}
Host Tray: {rack_identity}
Mgmt IPv4: 10.140.22.48 | OOB MAC: 0c:42:a1:8f:33:b2
================================================================================
Driver Version: 575.51.03
CUDA Version: 12.9
VBIOS Version: 97.00.90.00.00
Product Name: NVIDIA GB200
GPU 00000008:00:00.0:
  GPU Recovery Action: Drain and Reset
  Fabric State: In Progress / Degraded on Link 4
  NVLink Link 4 State: Inactive (SI Link Issue Detected)
  ECC Errors (Volatile Uncorrectable SRAM/DRAM): 0
  Row Remapping Pending: No
  PCIe Current Link Speed: 32.0 GT/s (Gen5), Width: x16
"""

    onekeylog = f"""[ONEKEYLOG COLLECTOR v3.4]
Tray_Identity={rack_identity}
Collected_At={now}
BMC_IP=10.140.22.148
BMC_MAC=a4:bf:01:9c:44:10
BMC Firmware=24.08.02-gb200-openbmc
SBIOS=02.11.04-grace
NVSwitch_Tray=NVSW-04 Link4 CRC/Replay spike observed before NETIR_LINK_EVT
CDU_Loop_Status=OK (Differential Pressure 112 kPa)
Leak_Sensor=DRY
PSU_Shelf_Status=OK (Redundant 6+6 Active)
"""

    bmc_sel = f"""0x00A1 | {sel_date} | {sel_time} | System Event | NVLink_Port_04 | Link Down Asserted | Critical
0x00A2 | {sel_date} | {sel_time} | GPU Subsystem | GPU0_Fault_Pin | GPU Recovery Drain and Reset | Asserted
0x00A3 | {sel_date} | {sel_time} | Cooling Unit | Coolant_Inlet | Nominal Operating Range | Deasserted
"""

    sdr_log = """GPU0_Core_Temp   | 74.5 degrees C | ok
GPU0_HBM_Temp    | 79.0 degrees C | ok
NVSW_Die_Temp    | 86.2 degrees C | nc
Coolant_Inlet    | 29.8 degrees C | ok
Coolant_Outlet   | 41.4 degrees C | ok
Coolant_Flow     | 14.2 LPM       | ok
Tray_Total_Power | 5380 Watts     | ok
"""

    tar_buf = io.BytesIO()
    with tarfile.open(fileobj=tar_buf, mode="w:gz") as tf:
        files_map = {
            f"{rack_identity}/dmesg_xid.log": dmesg_xid,
            f"{rack_identity}/nvidia-bug-report.log": nvidia_bug_report,
            f"{rack_identity}/onekeylog_summary.txt": onekeylog,
            f"{rack_identity}/bmc_ipmi_sel.csv": bmc_sel,
            f"{rack_identity}/sdr_sensors.out": sdr_log,
        }
        for fname, content in files_map.items():
            raw = content.encode("utf-8")
            ti = tarfile.TarInfo(name=fname)
            ti.size = len(raw)
            tf.addfile(ti, io.BytesIO(raw))

    return [(f"sample_{rack_identity}_gb200.tar.gz", tar_buf.getvalue())]


def build_sample_kaytus_bundle(rack_identity: str = "KAYTUS-NF5468-NODE01") -> List[Tuple[str, bytes]]:
    """Build an in-memory .tar.gz KAYTUS Server OneKeyLog + SEL + SDR + XID bundle."""
    local_now = datetime.now().astimezone()
    now = local_now.isoformat(timespec="seconds")
    sel_date = local_now.strftime("%m/%d/%Y")
    sel_time = local_now.strftime("%H:%M:%S")

    onekeylog = f"""[KAYTUS ONEKEYLOG COLLECTOR]
Vendor=KAYTUS
Model=NF5468G7
Node_Identity={rack_identity}
Collected_At={now}
BMC_IP=10.140.55.12
BMC_MAC=70:85:c2:4a:91:08
BMC_Firmware=6.12.04-kaytus-openbmc
PSU_Status=DEGRADED (PSU2 AC Lost, Redundancy Lost)
PCIe_Riser2=Slot3 Link Down / AER Uncorrectable
"""

    bmc_sel = f"""0x0801 | {sel_date} | {sel_time} | Power Supply | PSU2_Status | Power Supply AC Lost / Redundancy Lost | Critical
0x0802 | {sel_date} | {sel_time} | PCI Express | Riser2_Slot3 | PCIe Fatal AER / Surprise Link Down | Critical
"""

    sdr_log = """Sys_Inlet_Temp   | 41.2 degrees C | nc
CPU0_Core_Temp   | 85.0 degrees C | ok
PSU1_Power_Out   | 1820 Watts     | ok
PSU2_Power_Out   | 0 Watts        | cr
Fan_Sys_01       | 14100 RPM      | ok
"""

    dmesg = f"""{now} {rack_identity} kernel: pcieport 0000:80:01.0: AER: Uncorrected (Fatal) error received: 0000:81:00.0
{now} {rack_identity} kernel: NVRM: Xid (PCI:0000:81:00.0): 79, GPU has fallen off the bus
{now} {rack_identity} kernel: NVRM: Xid (PCI:0000:81:00.0): 154, GPU recovery action changed from 0x0 (None) to 0x2 (Node Reboot Required)
"""

    tar_buf = io.BytesIO()
    with tarfile.open(fileobj=tar_buf, mode="w:gz") as tf:
        files_map = {
            f"{rack_identity}/onekeylog_kaytus.txt": onekeylog,
            f"{rack_identity}/kaytus_bmc_sel.log": bmc_sel,
            f"{rack_identity}/kaytus_sdr_sensors.out": sdr_log,
            f"{rack_identity}/dmesg_pcie_xid.log": dmesg,
        }
        for fname, content in files_map.items():
            raw = content.encode("utf-8")
            ti = tarfile.TarInfo(name=fname)
            ti.size = len(raw)
            tf.addfile(ti, io.BytesIO(raw))

    return [(f"sample_{rack_identity}_kaytus.tar.gz", tar_buf.getvalue())]
