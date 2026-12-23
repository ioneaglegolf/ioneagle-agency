"""Strict JSON Schema subset validator (no third-party dependency).

Supported keywords: type, properties, required, additionalProperties (false or
schema), enum, const, pattern, minLength, maxLength, minimum, maximum,
items, minItems, maxItems, uniqueItems, format (date, date-time), oneOf (of
const/required alternatives), description (ignored). Unknown keywords raise at
tool registration so a schema can never silently be weaker than it looks.
"""
from __future__ import annotations

import re
from datetime import date, datetime

KNOWN = {"type", "properties", "required", "additionalProperties", "enum", "const", "pattern", "minLength",
         "maxLength", "minimum", "maximum", "items", "minItems", "maxItems", "uniqueItems", "format",
         "description", "oneOf", "default", "title", "examples"}
_TYPES = {"object": dict, "array": list, "string": str, "boolean": bool, "null": type(None)}


def check_schema(schema: dict, path: str = "$") -> None:
    """Raise ValueError if the schema uses keywords this validator does not enforce."""
    if not isinstance(schema, dict):
        raise ValueError(f"{path}: schema must be an object")
    unknown = set(schema) - KNOWN
    if unknown:
        raise ValueError(f"{path}: unsupported schema keywords {sorted(unknown)}")
    for k, sub in (schema.get("properties") or {}).items():
        check_schema(sub, f"{path}.{k}")
    if isinstance(schema.get("items"), dict):
        check_schema(schema["items"], f"{path}[]")
    if isinstance(schema.get("additionalProperties"), dict):
        check_schema(schema["additionalProperties"], f"{path}.*")
    for i, alt in enumerate(schema.get("oneOf", [])):
        check_schema(alt, f"{path}.oneOf[{i}]")


def _type_ok(value, t) -> bool:
    if isinstance(t, list):
        return any(_type_ok(value, x) for x in t)
    if t == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if t == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    py = _TYPES.get(t)
    if py is None:
        return False
    if t != "boolean" and isinstance(value, bool):
        return False
    return isinstance(value, py)


def validate(value, schema: dict, path: str = "$") -> list[str]:
    """Return a list of human-readable problems; empty means valid."""
    errs: list[str] = []
    t = schema.get("type")
    if t and not _type_ok(value, t):
        return [f"{path}: expected {t}, got {type(value).__name__}"]
    if "const" in schema and value != schema["const"]:
        errs.append(f"{path}: must equal {schema['const']!r}")
    if "enum" in schema and value not in schema["enum"]:
        errs.append(f"{path}: {value!r} is not one of {schema['enum']}")
    if isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            errs.append(f"{path}: shorter than {schema['minLength']}")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            errs.append(f"{path}: longer than {schema['maxLength']}")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            errs.append(f"{path}: does not match {schema['pattern']}")
        fmt = schema.get("format")
        if fmt == "date":
            try:
                date.fromisoformat(value)
            except ValueError:
                errs.append(f"{path}: not a YYYY-MM-DD date")
        elif fmt == "date-time":
            try:
                d = datetime.fromisoformat(value.replace("Z", "+00:00"))
                if d.tzinfo is None:
                    errs.append(f"{path}: date-time needs a UTC offset")
            except ValueError:
                errs.append(f"{path}: not an ISO 8601 date-time")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            errs.append(f"{path}: below minimum {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            errs.append(f"{path}: above maximum {schema['maximum']}")
    if isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            errs.append(f"{path}: fewer than {schema['minItems']} items")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            errs.append(f"{path}: more than {schema['maxItems']} items")
        if schema.get("uniqueItems"):
            seen = [repr(v) for v in value]
            if len(seen) != len(set(seen)):
                errs.append(f"{path}: items must be unique")
        if isinstance(schema.get("items"), dict):
            for i, v in enumerate(value):
                errs += validate(v, schema["items"], f"{path}[{i}]")
    if isinstance(value, dict):
        props = schema.get("properties", {})
        for r in schema.get("required", []):
            if r not in value:
                errs.append(f"{path}: missing required '{r}'")
        ap = schema.get("additionalProperties", True)
        for k, v in value.items():
            if k in props:
                errs += validate(v, props[k], f"{path}.{k}")
            elif ap is False:
                errs.append(f"{path}: unexpected property '{k}'")
            elif isinstance(ap, dict):
                errs += validate(v, ap, f"{path}.{k}")
    if "oneOf" in schema:
        ok = [alt for alt in schema["oneOf"] if not validate(value, alt, path)]
        if len(ok) != 1:
            errs.append(f"{path}: must match exactly one alternative (matched {len(ok)})")
    return errs
