#!/usr/bin/env python3
"""Collect the current computer only; no administrator rights or network scan.

Windows hardware data comes from local Get-CimInstance calls. Other systems use
platform/hostname metadata and explicitly label a hostname-based fallback ID.
The UTF-8 CSV is accepted by inventory_app.inventory_service.read_scan_csv.
"""

from __future__ import annotations

import argparse
import csv
import json
import platform
import socket
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

FIELDS = (
    "inventory_no",
    "serial_no",
    "name",
    "location",
    "observed_at",
    "hostname",
    "manufacturer",
    "model",
    "os",
    "source",
    "identifier_source",
)
_PLACEHOLDERS = {
    "",
    "NONE",
    "UNKNOWN",
    "DEFAULT STRING",
    "TO BE FILLED BY O.E.M.",
    "SYSTEM SERIAL NUMBER",
    "0",
    "00000000",
}


def _clean_identifier(value) -> str:
    return " ".join(str(value or "").split()).upper()


def collect_local_device(
    inventory_no: str = "", location: str = "", name: str = ""
) -> tuple[dict, list[str]]:
    hostname = socket.gethostname()
    row = {
        "inventory_no": _clean_identifier(inventory_no),
        "serial_no": "",
        "name": name.strip(),
        "location": location.strip(),
        "observed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "hostname": hostname,
        "manufacturer": "",
        "model": platform.machine(),
        "os": " ".join((platform.system(), platform.release(), platform.version())),
        "source": "local-computer",
        "identifier_source": "",
    }
    warnings = []
    if platform.system() == "Windows":
        script = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding
$computer = Get-CimInstance -ClassName Win32_ComputerSystem
$bios = Get-CimInstance -ClassName Win32_BIOS
$os = Get-CimInstance -ClassName Win32_OperatingSystem
[pscustomobject]@{
    serial_no = [string]$bios.SerialNumber
    manufacturer = [string]$computer.Manufacturer
    model = [string]$computer.Model
    os = [string]$os.Caption
} | ConvertTo-Json -Compress
"""
        try:
            completed = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                check=False,
                capture_output=True,
                text=True,
                encoding="utf-8-sig",
                errors="replace",
                timeout=25,
            )
            if completed.returncode != 0:
                raise RuntimeError("local CIM query failed")
            metadata = json.loads(completed.stdout.strip())
            if not isinstance(metadata, dict):
                raise ValueError("CIM result is not an object")
            for field in ("manufacturer", "model", "os"):
                row[field] = str(metadata.get(field) or row[field]).strip()
            serial = _clean_identifier(metadata.get("serial_no"))
            if serial not in _PLACEHOLDERS:
                row["serial_no"] = serial
                row["identifier_source"] = "local-bios-serial"
            else:
                warnings.append(
                    "BIOS does not provide a usable serial number; hostname fallback is used."
                )
        except (
            OSError,
            subprocess.SubprocessError,
            RuntimeError,
            ValueError,
            json.JSONDecodeError,
        ):
            warnings.append(
                "Local Windows CIM data could not be read; platform/hostname fallback is used."
            )
    else:
        warnings.append(
            "This platform uses basic metadata; the hostname fallback is not a hardware serial number."
        )
    if not row["serial_no"]:
        row["serial_no"] = "HOST-" + _clean_identifier(hostname)
        row["identifier_source"] = "hostname-fallback"
    if not row["name"]:
        row["name"] = (
            " ".join(part for part in (row["manufacturer"], row["model"]) if part)
            or hostname
        )
    if not row["inventory_no"]:
        warnings.append(
            "No asset tag supplied. Matching will rely on serial_no; pass --inventory-no when known."
        )
    if not row["location"]:
        warnings.append(
            "Location was not supplied and will not be confirmed by reconciliation."
        )
    return row, warnings


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Collect metadata about this computer only and write observation CSV."
    )
    parser.add_argument(
        "--output",
        "-o",
        default="device_observation.csv",
        help="Output CSV path (UTF-8 for Excel).",
    )
    parser.add_argument(
        "--json", dest="json_path", help="Optional JSON evidence output path."
    )
    parser.add_argument(
        "--inventory-no", default="", help="Known asset tag, e.g. INV-001."
    )
    parser.add_argument(
        "--location",
        default="",
        help="Known room/location; not discovered automatically.",
    )
    parser.add_argument(
        "--name", default="", help="Optional human-readable device name."
    )
    args = parser.parse_args(argv)
    row, warnings = collect_local_device(args.inventory_no, args.location, args.name)
    try:
        destination = Path(args.output).expanduser().resolve()
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerow(row)
        if args.json_path:
            json_destination = Path(args.json_path).expanduser().resolve()
            if json_destination == destination:
                raise ValueError("CSV and JSON output paths must be different.")
            json_destination.parent.mkdir(parents=True, exist_ok=True)
            json_destination.write_text(
                json.dumps(
                    {"device": row, "warnings": warnings}, ensure_ascii=False, indent=2
                ),
                encoding="utf-8",
            )
    except (OSError, ValueError) as exc:
        print(f"Could not write output: {exc}", file=sys.stderr)
        return 1
    print(f"Collected this computer only: {row['hostname']}")
    print(f"CSV: {destination}")
    for warning in warnings:
        print(f"Note: {warning}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
