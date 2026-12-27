"""Version-controlled, static release expectations for a local wheel."""

from __future__ import annotations

from dataclasses import dataclass
import fnmatch
import json
from pathlib import Path
import re

MAX_CONTRACT_BYTES = 64 * 1024
MAX_RULES = 64
MAX_TEXT = 512
PACKAGE_NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?\Z", re.ASCII)
ENTRYPOINT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*\Z", re.ASCII)
FIELDS = {"package", "version", "required_files", "forbidden_files", "required_entrypoints",
          "max_size_bytes", "max_uncompressed_bytes"}


@dataclass(frozen=True)
class ReleaseContract:
    package: str | None = None
    version: str | None = None
    required_files: tuple[str, ...] = ()
    forbidden_files: tuple[str, ...] = ()
    required_entrypoints: tuple[str, ...] = ()
    max_size_bytes: int | None = None
    max_uncompressed_bytes: int | None = None


@dataclass(frozen=True)
class ContractCheck:
    phase: str
    passed: bool
    detail: str
    hint: str | None = None


def canonical_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def distinct_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate contract key: {key!r}")
        result[key] = value
    return result


def valid_text(value) -> bool:
    return (isinstance(value, str) and 0 < len(value) <= MAX_TEXT
            and not any(ind < 32 or ind == 127 for ind in map(ord, value)))


def valid_pattern(value: str) -> bool:
    # Archive-relative, slash-separated glob syntax; no filesystem dereferencing.
    return (valid_text(value) and not value.startswith("/") and "\\" not in value
            and ":" not in value and all(part not in {"", ".", ".."} for part in value.split("/")))


def text_rules(data: dict, key: str, predicate) -> tuple[str, ...]:
    if key not in data:
        return ()
    values = data[key]
    if not isinstance(values, list) or not 1 <= len(values) <= MAX_RULES:
        raise ValueError(f"{key} must be a nonempty array of up to {MAX_RULES} strings")
    if any(not valid_text(value) or not predicate(value) for value in values):
        raise ValueError(f"invalid value in {key}")
    if len(set(values)) != len(values):
        raise ValueError(f"duplicate rule in {key}")
    return tuple(values)


def load_contract(path: Path) -> ReleaseContract:
    """Reject malformed or ambiguous rules before examining any wheel."""
    with path.open("rb") as file:
        raw = file.read(MAX_CONTRACT_BYTES + 1)
    if len(raw) > MAX_CONTRACT_BYTES:
        raise ValueError("contract exceeds 64 KiB")
    data = json.loads(raw.decode("utf-8"), object_pairs_hook=distinct_object)
    if not isinstance(data, dict) or not data:
        raise ValueError("contract must be a nonempty JSON object")
    unknown = data.keys() - FIELDS
    if unknown:
        raise ValueError(f"unknown contract key: {sorted(unknown)[0]!r}")
    package = data.get("package")
    if "package" in data and (not valid_text(package) or not PACKAGE_NAME.fullmatch(package)):
        raise ValueError("package must be a valid distribution name")
    version = data.get("version")
    if "version" in data and (not valid_text(version) or version.strip() != version):
        raise ValueError("version must be a nonempty exact metadata version")
    sizes = {}
    for key in ("max_size_bytes", "max_uncompressed_bytes"):
        if key in data:
            value = data[key]
            if type(value) is not int or not 1 <= value <= 512 * 1024 * 1024:
                raise ValueError(f"{key} must be an integer from 1 to 536870912")
            sizes[key] = value
    return ReleaseContract(
        package=package, version=version,
        required_files=text_rules(data, "required_files", valid_pattern),
        forbidden_files=text_rules(data, "forbidden_files", valid_pattern),
        required_entrypoints=text_rules(data, "required_entrypoints", ENTRYPOINT.fullmatch),
        **sizes,
    )


def evaluate(
    contract: ReleaseContract,
    *,
    package: str,
    version: str,
    paths: list[str],
    entrypoints: list[str],
    size_bytes: int,
    uncompressed_bytes: int,
) -> list[ContractCheck]:
    checks = []
    if contract.package is not None:
        ok = canonical_name(package) == canonical_name(contract.package)
        checks.append(ContractCheck("contract package", ok,
                                    f"expected {contract.package}, found {package}"))
    if contract.version is not None:
        ok = version == contract.version
        checks.append(ContractCheck("contract version", ok,
                                    f"expected {contract.version}, found {version}"))
    for key, actual, limit in [
        ("wheel size", size_bytes, contract.max_size_bytes),
        ("uncompressed size", uncompressed_bytes, contract.max_uncompressed_bytes),
    ]:
        if limit is not None:
            ok = actual <= limit
            checks.append(ContractCheck("contract " + key, ok,
                                        f"{actual} bytes (maximum {limit})",
                                        None if ok else "Review unexpectedly large packaged assets or adjust the deliberate release budget."))
    for pattern in contract.required_files:
        count = sum(fnmatch.fnmatchcase(name, pattern) for name in paths)
        checks.append(ContractCheck("contract required file", bool(count),
                                    f"{pattern}: {count} matching archive files",
                                    None if count else "Check package-data configuration and build the wheel again."))
    for pattern in contract.forbidden_files:
        matches = [name for name in paths if fnmatch.fnmatchcase(name, pattern)]
        detail = f"{pattern}: {len(matches)} matching archive files"
        if matches:
            detail += " (" + ", ".join(matches[:5]) + (f", +{len(matches)-5} more" if len(matches) > 5 else "") + ")"
        checks.append(ContractCheck("contract forbidden file", not matches, detail,
                                    "Review the package inclusion/exclusion configuration." if matches else None))
    for name in contract.required_entrypoints:
        ok = name in entrypoints
        checks.append(ContractCheck("contract entrypoint", ok, f"{name}: {'present' if ok else 'missing'}",
                                    None if ok else "Check declared console_scripts in package metadata."))
    return checks
