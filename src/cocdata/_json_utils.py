"""Strict JSON reading and primitive type-checking helpers for cocdata."""

import json
import math
from pathlib import Path
from typing import Any

from cocdata.validation import DataValidationError


def read_json(path: Path) -> dict[str, Any]:
    def _reject_constant(value: str) -> Any:
        raise DataValidationError(f"{path.name}: invalid JSON constant '{value}'")

    def _parse_finite_float(raw_value: str) -> float:
        value = float(raw_value)
        if not math.isfinite(value):
            raise DataValidationError(f"{path.name}: non-finite JSON number '{raw_value}'")
        return value

    def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise DataValidationError(f"{path.name}: duplicate JSON key '{key}'")
            result[key] = value
        return result

    try:
        with path.open("r", encoding="utf-8") as handle:
            raw = json.load(
                handle,
                parse_constant=_reject_constant,
                parse_float=_parse_finite_float,
                object_pairs_hook=_reject_duplicate_keys,
            )
    except UnicodeDecodeError as exc:
        raise DataValidationError(f"{path.name}: file is not valid UTF-8: {exc.reason}") from exc
    except RecursionError as exc:
        raise DataValidationError(f"{path.name}: JSON nesting depth exceeded") from exc
    except json.JSONDecodeError as exc:
        raise DataValidationError(f"{path.name}: invalid JSON: {exc.msg}") from exc
    if not isinstance(raw, dict):
        raise DataValidationError(f"{path.name}: top-level JSON value must be an object")
    return raw


def reject_unknown_keys(raw: dict[str, Any], allowed: frozenset[str], ctx: str) -> None:
    unknown = sorted(set(raw) - allowed)
    if unknown:
        raise DataValidationError(f"{ctx}: unknown key(s): {', '.join(unknown)}")


def require_key(raw: dict[str, Any], key: str, ctx: str) -> Any:
    if key not in raw:
        raise DataValidationError(f"{ctx}: missing required key '{key}'")
    return raw[key]


def require_str(raw: dict[str, Any], key: str, ctx: str) -> str:
    val = require_key(raw, key, ctx)
    if not isinstance(val, str):
        raise DataValidationError(f"{ctx}: '{key}' must be a string, got {type(val).__name__}")
    return val


def optional_str(raw: dict[str, Any], key: str, ctx: str) -> str | None:
    val = raw.get(key)
    if val is None:
        return None
    if not isinstance(val, str):
        raise DataValidationError(
            f"{ctx}: '{key}' must be a string or null, got {type(val).__name__}"
        )
    return val


def require_int(raw: dict[str, Any], key: str, ctx: str) -> int:
    val = require_key(raw, key, ctx)
    if type(val) is not int:
        raise DataValidationError(f"{ctx}: '{key}' must be an integer, got {type(val).__name__}")
    return val


def optional_int(raw: dict[str, Any], key: str, ctx: str) -> int | None:
    val = raw.get(key)
    if val is None:
        return None
    if type(val) is not int:
        raise DataValidationError(
            f"{ctx}: '{key}' must be an integer or null, got {type(val).__name__}"
        )
    return val


def require_number(raw: dict[str, Any], key: str, ctx: str) -> float:
    val = require_key(raw, key, ctx)
    if type(val) not in (int, float):
        raise DataValidationError(f"{ctx}: '{key}' must be a number, got {type(val).__name__}")
    return float(val)


def optional_number(
    raw: dict[str, Any],
    key: str,
    ctx: str,
    default: float | None = None,
) -> float | None:
    if key not in raw or raw[key] is None:
        return default
    val = raw[key]
    if type(val) not in (int, float):
        raise DataValidationError(
            f"{ctx}: '{key}' must be a number or null, got {type(val).__name__}"
        )
    return float(val)


def require_bool(raw: dict[str, Any], key: str, ctx: str) -> bool:
    val = require_key(raw, key, ctx)
    if type(val) is not bool:
        raise DataValidationError(f"{ctx}: '{key}' must be a boolean, got {type(val).__name__}")
    return val


def optional_bool(raw: dict[str, Any], key: str, ctx: str, default: bool = False) -> bool:
    if key not in raw or raw[key] is None:
        return default
    val = raw[key]
    if type(val) is not bool:
        raise DataValidationError(f"{ctx}: '{key}' must be a boolean, got {type(val).__name__}")
    return val


def require_list(raw: dict[str, Any], key: str, ctx: str) -> list[Any]:
    val = require_key(raw, key, ctx)
    if not isinstance(val, list):
        raise DataValidationError(f"{ctx}: '{key}' must be a list, got {type(val).__name__}")
    return val


def require_dict(raw: dict[str, Any], key: str, ctx: str) -> dict[str, Any]:
    val = require_key(raw, key, ctx)
    if not isinstance(val, dict):
        raise DataValidationError(f"{ctx}: '{key}' must be an object, got {type(val).__name__}")
    return val


def optional_int_dict(raw: dict[str, Any], key: str, ctx: str) -> dict[str, int] | None:
    val = raw.get(key)
    if val is None:
        return None
    if not isinstance(val, dict):
        raise DataValidationError(
            f"{ctx}: '{key}' must be an object or null, got {type(val).__name__}"
        )
    result: dict[str, int] = {}
    for k, v in val.items():
        if not isinstance(k, str) or type(v) is not int:
            raise DataValidationError(f"{ctx}: '{key}.{k}' must map string to integer")
        result[k] = v
    return result
