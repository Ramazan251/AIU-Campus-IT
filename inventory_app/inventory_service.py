"""Import observed devices and compare them with registered assets.

An observation file is evidence of devices that were observed, not proof that
every unobserved asset is physically missing.  This module performs no network
scan and never changes the inventory records while comparing them.
"""

from __future__ import annotations

import csv
import io
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .db import normalize_barcode, normalize_identifier

_ALIASES = {
    "barcode": "barcode",
    "bar_code": "barcode",
    "штрихкод": "barcode",
    "штрих-код": "barcode",
    "inventory_no": "inventory_no",
    "inventory_number": "inventory_no",
    "asset_tag": "inventory_no",
    "инвентарлық нөмір": "inventory_no",
    "инвентарный номер": "inventory_no",
    "serial_no": "serial_no",
    "serial": "serial_no",
    "serial_number": "serial_no",
    "serialnumber": "serial_no",
    "сериялық нөмір": "serial_no",
    "серийный номер": "serial_no",
    "name": "name",
    "device_name": "name",
    "атауы": "name",
    "жабдық атауы": "name",
    "название": "name",
    "location": "location",
    "observed_location": "location",
    "орналасуы": "location",
    "расположение": "location",
    "observed_at": "observed_at",
    "last_seen": "observed_at",
    "hostname": "hostname",
    "source": "source",
}


def _value(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _normalized_observation(data: dict[str, Any]) -> dict[str, Any]:
    row = dict(data)
    row["barcode"] = normalize_barcode(data.get("barcode"))
    row["inventory_no"] = normalize_identifier(data.get("inventory_no"))
    row["serial_no"] = normalize_identifier(data.get("serial_no"))
    row["name"] = _value(data.get("name"))
    row["location"] = _value(data.get("location", data.get("observed_location", "")))
    row["observed_at"] = _value(data.get("observed_at"))
    return row


def read_scan_csv(path: str | Path) -> list[dict[str, Any]]:
    """Read UTF-8 CSV observations; a barcode, asset tag, or serial is required.

    Canonical columns: barcode, inventory_no, serial_no, name, location, observed_at.
    Extra collector metadata is preserved.  Comma, semicolon and tab-separated
    exports are accepted; a few common English/Russian/Kazakh headers are mapped.
    """
    raw = Path(path).read_bytes()
    if len(raw) > 25 * 1024 * 1024:
        raise ValueError("Бақылау CSV файлы 25 МБ-тан аспауы керек.")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("Бақылау CSV файлын UTF-8 пішімінде сақтаңыз.") from exc
    if not text.strip():
        raise ValueError("Бақылау CSV файлы бос.")
    try:
        dialect = csv.Sniffer().sniff(text[:8192], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.DictReader(io.StringIO(text, newline=""), dialect=dialect)
    headers = [
        _ALIASES.get(_value(header).casefold(), _value(header))
        for header in (reader.fieldnames or [])
    ]
    if len(headers) != len(set(headers)):
        raise ValueError("CSV ішінде қайталанатын баған атаулары бар.")
    if not {"barcode", "inventory_no", "serial_no"}.intersection(headers):
        raise ValueError("CSV ішінде barcode, inventory_no немесе serial_no бағаны болуы керек.")
    reader.fieldnames = headers
    results = []
    try:
        for line_number, row in enumerate(reader, 2):
            if None in row:
                raise ValueError(f"CSV {line_number}-жолында артық баған бар.")
            if not any(_value(value) for value in row.values()):
                continue
            try:
                result = _normalized_observation(row)
            except ValueError as exc:
                raise ValueError(f"CSV {line_number}-жолы: {exc}") from exc
            if not any(result[field] for field in ("barcode", "inventory_no", "serial_no")):
                raise ValueError(
                    f"CSV {line_number}-жолында штрихкод, инвентарлық не сериялық нөмір жоқ."
                )
            result["csv_line"] = line_number
            results.append(result)
            if len(results) > 100000:
                raise ValueError(
                    "Бақылау CSV ішінде 100000 жолдан артық болмауы керек."
                )
    except csv.Error as exc:
        raise ValueError("Бақылау CSV құрылымы дұрыс емес.") from exc
    # A header-only scan is permitted: it truthfully records zero observations.
    return results


def reconcile_assets(
    assets: list[dict[str, Any]], observations: list[dict[str, Any]]
) -> dict[str, Any]:
    """Compare an immutable registry snapshot and immutable observations.

    Identifiers determine identity; location changes are reported but never
    applied automatically. Retired assets are excluded from the expected set.
    Inconsistent duplicate observations and conflicting identifiers are kept as
    unknown/ambiguous evidence, rather than silently assigned to an asset.
    """
    expected = [dict(asset) for asset in assets]
    observed = [_normalized_observation(row) for row in observations]
    result: dict[str, Any] = {
        "matched": [],
        "missing": [],
        "unknown": [],
        "changed": [],
        "warnings": [],
        "duplicates": [],
        "scope_note": "CSV немесе сканер тек осы тексеруде байқалған құрылғыларды көрсетеді. Бақыланбаған жабдық жоғалды деген қорытынды жасалмайды.",
    }
    identity_fields = ("barcode", "inventory_no", "serial_no")
    mappings = {field: defaultdict(list) for field in identity_fields}
    for index, asset in enumerate(expected):
        asset["_index"] = index
        asset["_identity"] = {
            "barcode": normalize_barcode(asset.get("barcode")),
            "inventory_no": normalize_identifier(asset.get("inventory_no")),
            "serial_no": normalize_identifier(asset.get("serial_no")),
        }
        for field, code in asset["_identity"].items():
            if code:
                mappings[field][code].append(asset)
    for label, mapping in mappings.items():
        for identifier, group in mapping.items():
            if len(group) > 1:
                result["warnings"].append(
                    f"Тізілімдегі {label} нөмір қайталанады: {identifier}. Автоматты сәйкестік қолданылмады."
                )

    def resolve(row):
        if not any(row[field] for field in identity_fields):
            return None, "Сәйкестік белгісіз", "Штрихкод, инвентарлық және сериялық нөмір көрсетілмеген."
        candidates = {}
        for field in identity_fields:
            group = mappings[field].get(row[field], []) if row[field] else []
            if len(group) > 1:
                return None, "Сәйкестік екіұшты", "Тізілімде қайталанған идентификатор бар."
            if group:
                candidates[group[0]["_index"]] = group[0]
        if len(candidates) > 1:
            return None, "Идентификаторлар қайшы", "Штрихкод, инвентарлық немесе сериялық нөмірлер бөлек жабдықтарға тиесілі. Қолмен тексеріңіз."
        if not candidates:
            return None, "Тізілімде жоқ", "Бұл штрихкод, инвентарлық немесе сериялық нөмір тізілімнен табылмады."
        asset = next(iter(candidates.values()))
        # An unknown extra identifier is still a contradiction, not permission
        # to select the known code and ignore the other physical-unit identity.
        wrong = [field for field in identity_fields if row[field] and row[field] != asset["_identity"][field]]
        if wrong:
            return None, "Идентификаторлар қайшы", "Берілген идентификаторлар бір жабдықтың тіркелген кодтарына сәйкес емес: " + ", ".join(wrong) + ". Қолмен тексеріңіз."
        return asset, "", ""

    resolutions = [resolve(row) for row in observed]

    # Count duplication first so a conflicting later row cannot retroactively
    # make an already accepted match appear trustworthy.
    observation_groups = defaultdict(list)
    for index, row in enumerate(observed):
        for field in identity_fields:
            if row[field]:
                observation_groups[(field, row[field])].append(index)
        candidate = resolutions[index][0]
        if candidate is not None:
            # Barcode-only and serial-only scans of the same physical unit must
            # also be checked together before either location is trusted.
            observation_groups[("asset_id", str(candidate["_index"]))].append(index)
    ambiguous_rows = set()
    handled_groups = set()
    for (field, identifier), indices in observation_groups.items():
        group_key = tuple(indices)
        if len(indices) < 2 or group_key in handled_groups:
            continue
        handled_groups.add(group_key)
        conflict = any(resolutions[i][1] in ("Идентификаторлар қайшы", "Сәйкестік екіұшты") for i in indices)
        for key in (*identity_fields, "location"):
            values = {observed[i][key].casefold() if key == "location" else observed[i][key] for i in indices if observed[i][key]}
            conflict = conflict or len(values) > 1
        description = "Қайшы бақылаулар" if conflict else "Қайталанған бірдей бақылау"
        result["warnings"].append(
            f"{description}: {field}={identifier}, {len(indices)} жол."
        )
        result["duplicates"].append(
            {
                "field": field,
                "identifier": identifier,
                "count": len(indices),
                "conflict": conflict,
            }
        )
        if conflict:
            ambiguous_rows.update(indices)

    def item(asset=None, observation=None, *, status, details, changes=None):
        asset, observation = asset or {}, observation or {}
        return {
            "asset_id": asset.get("id"),
            "barcode": asset.get("barcode") or observation.get("barcode") or "",
            "inventory_no": asset.get("inventory_no")
            or observation.get("inventory_no")
            or "—",
            "serial_no": asset.get("serial_no") or observation.get("serial_no") or "",
            "name": asset.get("name")
            or observation.get("name")
            or observation.get("hostname")
            or "Атауы көрсетілмеген",
            "expected_location": _value(asset.get("location")),
            "observed_location": _value(observation.get("location")),
            "status": status,
            "details": details,
            "observed_at": _value(observation.get("observed_at")),
            "observation_count": observation.get("_observation_count", 1),
            "changes": changes or [],
            "observation": {
                key: value
                for key, value in observation.items()
                if not key.startswith("_")
            },
        }

    consistent_groups = defaultdict(list)
    for index, (candidate, _, _) in enumerate(resolutions):
        if candidate is not None and index not in ambiguous_rows:
            consistent_groups[candidate["_index"]].append(observed[index])

    def merged_observation(asset):
        group = consistent_groups[asset["_index"]]
        merged = dict(group[0])
        for key in (*identity_fields, "name", "location"):
            merged[key] = next((row[key] for row in group if row[key]), "")

        def timestamp(row):
            try:
                value = datetime.fromisoformat(row["observed_at"].replace("Z", "+00:00"))
                return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
            except (ValueError, TypeError):
                return datetime.min.replace(tzinfo=timezone.utc)

        latest = max(group, key=timestamp)
        merged["observed_at"] = latest["observed_at"]
        merged["_observation_count"] = len(group)
        return merged

    seen_assets, seen_signatures = set(), set()
    for index, observation in enumerate(observed):
        signature = tuple(observation[field] for field in identity_fields) + (observation["location"].casefold(),)
        if signature in seen_signatures and index not in ambiguous_rows:
            continue
        seen_signatures.add(signature)
        if index in ambiguous_rows:
            result["unknown"].append(
                item(
                    observation=observation,
                    status="Сәйкестік екіұшты",
                    details="Бір идентификаторға қайшы бақылау жолдары берілген. Қолмен тексеріңіз.",
                )
            )
            continue
        asset, status, details = resolutions[index]
        if asset is None:
            result["unknown"].append(
                item(
                    observation=observation,
                    status=status,
                    details=details,
                )
            )
            continue
        if asset["_index"] in seen_assets:
            result["warnings"].append(
                f"{asset.get('inventory_no', '')}: бір жабдық бірнеше бақылаумен сәйкестенді; артық жол есептелмеді."
            )
            continue
        seen_assets.add(asset["_index"])
        observation = merged_observation(asset)
        changes = []
        if (
            observation["location"]
            and observation["location"].casefold()
            != _value(asset.get("location")).casefold()
        ):
            changes.append(
                {
                    "field": "location",
                    "expected": asset.get("location", ""),
                    "observed": observation["location"],
                }
            )
        if asset.get("status") == "Есептен шығарылған":
            changes.append(
                {
                    "field": "status",
                    "expected": "Есептен шығарылған",
                    "observed": "Бақылауда бар",
                }
            )
        if changes:
            names = {
                "inventory_no": "инвентарлық нөмір",
                "serial_no": "сериялық нөмір",
                "location": "орналасуы",
                "status": "есептен шығару күйі",
            }
            details = (
                "Айырмашылық: "
                + ", ".join(names[change["field"]] for change in changes)
                + ". Тізілім автоматты өзгертілген жоқ."
            )
            result["changed"].append(
                item(
                    asset,
                    observation,
                    status="Айырмашылық бар",
                    details=details,
                    changes=changes,
                )
            )
        else:
            details = "Идентификатор сәйкес. " + (
                "Орналасуы да сәйкес."
                if observation["location"]
                else "Орналасуы CSV ішінде берілмеген, сондықтан расталмады."
            )
            result["matched"].append(
                item(asset, observation, status="Сәйкес", details=details)
            )

    retired_count = 0
    for asset in expected:
        if asset.get("status") == "Есептен шығарылған":
            retired_count += 1
            continue
        if asset["_index"] not in seen_assets:
            result["missing"].append(
                item(
                    asset,
                    status="Бақыланбады",
                    details="Осы CSV деректерінде жоқ. Құрылғы өшірулі, желіден тыс не тексеру аясынан тыс болуы мүмкін; бұл физикалық жоғалу дәлелі емес.",
                )
            )
    if retired_count:
        result["warnings"].append(
            f"Есептен шығарылған {retired_count} жазба күтілетін құрылғылар санынан алынды."
        )
    result["summary"] = {
        "expected": len(expected) - retired_count,
        "observed": len(observed),
        **{
            key: len(result[key])
            for key in ("matched", "missing", "unknown", "changed")
        },
        "duplicate_groups": len(result["duplicates"]),
    }
    return result
