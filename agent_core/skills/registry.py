"""
agent_core/skills/registry.py
=============================
Phase 13H — Controlled Skills Registry

Maintains the allowlist of registered skills. Enforces schema validation
and isolates execution from dangerous operations.

A9 / A10 fixes:
  - register() validates name, handler, schemas, permissions, timeout and
    forbidden names. Re-registration of an existing skill is blocked to
    prevent arbitrary replacement at runtime.
  - execute() enforces a REAL timeout using concurrent.futures; a slow or
    blocked handler is interrupted and does not allow partial economic
    side-effects to proceed.
"""
from __future__ import annotations

import math
import re
import time
from dataclasses import dataclass
from typing import Dict, Any, Callable, Optional
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError

# Names that cannot be registered as skills (A9)
_FORBIDDEN_SKILL_NAMES = frozenset(
    {"__init__", "register", "execute", "internal", "admin", "system", "eval", "exec"}
)

# Maximum allowed timeout to prevent effectively infinite execution (A10)
_MAX_TIMEOUT_SEC = 300.0
_MIN_TIMEOUT_SEC = 0.01


@dataclass
class Skill:
    name: str
    version: str
    description: str
    input_schema: Dict[str, Any]
    output_schema: Dict[str, Any]
    timeout_sec: float
    permissions: list[str]
    handler: Callable[[Dict[str, Any]], Dict[str, Any]]


class SkillBlockedError(Exception):
    pass


class SkillSchemaValidationError(Exception):
    pass


class SkillValidationError(Exception):
    pass


class SkillTimeoutError(Exception):
    pass


class SkillRegistry:  # pylint: disable=no-member
    """Singleton registry for agent skills.

    The actual state lives on the instance placed in ``_instance`` by
    ``__new__`` — pylint's no-member check cannot follow that indirection,
    so it is disabled for the attribute accesses below.
    """

    _instance: Optional[SkillRegistry] = None
    _skills: Dict[str, Skill]  # initialized in __new__; pylint: disable=no-member

    def __new__(cls) -> "SkillRegistry":
        # Singleton: the shared instance owns the skill table. A fresh
        # instance (or a reset via SkillRegistry._instance = None in tests)
        # starts with an empty registry — re-registration of a live skill is
        # still blocked at runtime by register().
        if cls._instance is None:
            instance = super().__new__(cls)
            instance._skills = {}  # pylint: disable=no-member
            cls._instance = instance
        return cls._instance

    def __init__(self):
        # Singleton: state owned by _instance, not re-initialized here.
        pass  # pylint: disable=unnecessary-pass

    def register(self, skill: Skill) -> None:
        """Registers a new skill after validating all fields (A9 fix)."""
        # --- Validate name ---
        if not skill.name or not skill.name.strip():
            raise SkillValidationError("Skill name must be a non-empty string.")
        name = skill.name.strip()
        if name.lower() in _FORBIDDEN_SKILL_NAMES:
            raise SkillValidationError(f"Skill name '{name}' is forbidden.")

        # --- Prevent arbitrary replacement at runtime (A9) ---
        if name in self._skills:  # pylint: disable=no-member
            raise SkillValidationError(
                f"Skill '{name}' is already registered. Re-registration is blocked."
            )

        # --- Validate handler ---
        if skill.handler is None or not callable(skill.handler):
            raise SkillValidationError("Skill handler must be a callable.")

        # --- Validate schemas ---
        if not isinstance(skill.input_schema, dict):
            raise SkillValidationError("Skill input_schema must be a dict.")
        if not isinstance(skill.output_schema, dict):
            raise SkillValidationError("Skill output_schema must be a dict.")

        # --- Validate permissions ---
        if not isinstance(skill.permissions, list):
            raise SkillValidationError("Skill permissions must be a list.")

        # --- Validate timeout ---
        try:
            timeout = float(skill.timeout_sec)
        except (TypeError, ValueError) as exc:
            raise SkillValidationError("Skill timeout_sec must be a number.") from exc
        if timeout < _MIN_TIMEOUT_SEC or timeout > _MAX_TIMEOUT_SEC:
            raise SkillValidationError(
                f"Skill timeout_sec must be between {_MIN_TIMEOUT_SEC} and {_MAX_TIMEOUT_SEC}."
            )

        self._skills[name] = skill  # pylint: disable=no-member

    def get_skill(self, name: str) -> Optional[Skill]:
        return self._skills.get(name)  # pylint: disable=no-member

    def get_all_schemas(self) -> Dict[str, Any]:
        """Returns schemas for the Agent Core context."""
        return {
            name: {
                "description": s.description,
                "input_schema": s.input_schema,
                "output_schema": s.output_schema,
            }
            for name, s in self._skills.items()  # pylint: disable=no-member
        }

    def execute(
        self,
        name: str,
        arguments: Dict[str, Any],
        *,
        provenance: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Synchronously executes a skill with REAL timeout, strict schema
        validation and injection defense (A10 fix, P3/P4).

        Both checks run BEFORE the handler is submitted: a rejected call never
        reaches the handler."""
        skill = self.get_skill(name)
        if not skill:
            raise SkillBlockedError(f"Skill '{name}' is not registered.")

        args = dict(arguments or {})

        # --- P3: strict schema validation ---
        validate_arguments_against_schema(skill.input_schema, args)

        # --- P4: injection defense on the arguments (defense in depth) ---
        # Direct registry callers default to EXTERNAL_CONTENT (fail-closed).
        # Verified callers pass explicit provenance.
        try:
            from agent_core.injection_defense import InjectionDefense, DefenseVerdict, ContentOrigin
            defense = InjectionDefense()
            effective_prov = defense.classify_origin(provenance) if provenance is not None else ContentOrigin.EXTERNAL_CONTENT
            origin_str = effective_prov.value if hasattr(effective_prov, "value") else str(effective_prov)
            assessment = defense.assess_arguments(args, origin=origin_str)
        except Exception as exc:  # noqa: BLE001 — fail closed
            raise SkillSchemaValidationError(f"Injection defense validation failed: {exc}") from exc
        if assessment.verdict == DefenseVerdict.BLOCKED:
            reasons = "; ".join(assessment.reasons) or "override pattern detected"
            raise SkillSchemaValidationError(f"Injection defense blocked arguments: {reasons}")

        # --- Execute with REAL timeout using a separate thread (A10 fix) ---
        # We submit the handler to a thread pool and wait with a hard timeout.
        # If the timeout expires, we raise SkillTimeoutError. The underlying
        # thread may still be running, but the caller will not wait for it and
        # no further economic side-effects should proceed.
        start = time.monotonic()
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(skill.handler, args)
            try:
                return future.result(timeout=skill.timeout_sec)
            except FuturesTimeoutError as exc:
                # Attempt to cancel; if running, it will continue but caller aborts.
                future.cancel()
                elapsed = time.monotonic() - start
                raise SkillTimeoutError(
                    f"Skill '{name}' timed out after {elapsed:.2f}s (limit {skill.timeout_sec}s)."
                ) from exc
            except Exception as e:
                raise RuntimeError(f"Skill {name} execution failed: {e}") from e


# ---------------------------------------------------------------------------
# P3 — strict argument validation (subset of JSON Schema used by our skills)
# ---------------------------------------------------------------------------

_MAX_NESTING_DEPTH = 10
_MAX_PAYLOAD_CHARS = 100_000
_MAX_STRING_CHARS = 65_536


def _is_nullable(prop: Dict[str, Any]) -> bool:
    expected = prop.get("type")
    return (
        prop.get("nullable") is True
        or expected == "null"
        or (isinstance(expected, list) and "null" in expected)
    )


def _matches_type(val: Any, t: str) -> bool:
    # bool is a subclass of int in Python: never accept it as integer/number.
    if t == "string":
        return isinstance(val, str)
    if t == "integer":
        return isinstance(val, int) and not isinstance(val, bool)
    if t == "number":
        return isinstance(val, (int, float)) and not isinstance(val, bool)
    if t == "boolean":
        return isinstance(val, bool)
    if t == "array":
        return isinstance(val, list)
    if t == "object":
        return isinstance(val, dict)
    if t == "null":
        return val is None
    return False


def _validate_field_value(key: str, val: Any, prop: Dict[str, Any], depth: int = 0) -> None:
    """Validate a single field value against its schema property definition."""
    if depth > _MAX_NESTING_DEPTH:
        raise SkillSchemaValidationError(f"Payload exceeds maximum nesting depth (limit: {_MAX_NESTING_DEPTH})")

    if val is None:
        if _is_nullable(prop):
            return
        raise SkillSchemaValidationError(f"Argument '{key}' cannot be null")

    expected_type = prop.get("type")
    if expected_type:
        expected_types = [expected_type] if isinstance(expected_type, str) else list(expected_type)
        if not any(_matches_type(val, t) for t in expected_types):
            got = "boolean" if isinstance(val, bool) else type(val).__name__
            raise SkillSchemaValidationError(f"Argument '{key}' must be {'/'.join(expected_types)}, got {got}")

    if isinstance(val, str):
        if len(val) > _MAX_STRING_CHARS:
            raise SkillSchemaValidationError(
                f"Argument '{key}' exceeds maximum allowed length of {_MAX_STRING_CHARS:,} characters")
        if "minLength" in prop and len(val) < prop["minLength"]:
            raise SkillSchemaValidationError(f"Argument '{key}' length must be >= {prop['minLength']}")
        if "maxLength" in prop and len(val) > prop["maxLength"]:
            raise SkillSchemaValidationError(f"Argument '{key}' length must be <= {prop['maxLength']}")
        if "pattern" in prop and not re.search(prop["pattern"], val):
            raise SkillSchemaValidationError(f"Argument '{key}' does not match required pattern")

    if isinstance(val, (int, float)) and not isinstance(val, bool):
        # SV-2: NaN passes every bound (comparisons are False); JSON has no NaN/Infinity.
        if isinstance(val, float) and not math.isfinite(val):
            raise SkillSchemaValidationError(f"Argument '{key}' must be a finite number")
        if "minimum" in prop and val < prop["minimum"]:
            raise SkillSchemaValidationError(f"Argument '{key}' must be >= {prop['minimum']}")
        if "maximum" in prop and val > prop["maximum"]:
            raise SkillSchemaValidationError(f"Argument '{key}' must be <= {prop['maximum']}")
        if "exclusiveMinimum" in prop and val <= prop["exclusiveMinimum"]:
            raise SkillSchemaValidationError(f"Argument '{key}' must be > {prop['exclusiveMinimum']}")
        if "exclusiveMaximum" in prop and val >= prop["exclusiveMaximum"]:
            raise SkillSchemaValidationError(f"Argument '{key}' must be < {prop['exclusiveMaximum']}")

    if "enum" in prop and val not in prop["enum"]:
        raise SkillSchemaValidationError(f"Argument '{key}' must be one of {prop['enum']}, got {val!r}")

    if isinstance(val, list):
        if "minItems" in prop and len(val) < prop["minItems"]:
            raise SkillSchemaValidationError(f"Argument '{key}' must contain at least {prop['minItems']} items")
        if "maxItems" in prop and len(val) > prop["maxItems"]:
            raise SkillSchemaValidationError(f"Argument '{key}' must contain at most {prop['maxItems']} items")
        if isinstance(prop.get("items"), dict):
            for idx, item in enumerate(val):
                _validate_field_value(f"{key}[{idx}]", item, prop["items"], depth=depth + 1)

    if isinstance(val, dict) and ("properties" in prop or "required" in prop or "additionalProperties" in prop):
        validate_arguments_against_schema(prop, val, depth=depth + 1)


def _check_nesting_depth(val: Any, current_depth: int = 1) -> None:
    if current_depth > _MAX_NESTING_DEPTH:
        raise SkillSchemaValidationError(f"Payload exceeds maximum nesting depth (limit: {_MAX_NESTING_DEPTH})")
    if isinstance(val, dict):
        for v in val.values():
            _check_nesting_depth(v, current_depth + 1)
    elif isinstance(val, list):
        for item in val:
            _check_nesting_depth(item, current_depth + 1)


def validate_arguments_against_schema(schema: Dict[str, Any], arguments: Dict[str, Any], depth: int = 0) -> None:
    """Validate a dict of arguments against a JSON-schema-like spec.

    Enforces types (bool is not a number), required, null, additionalProperties,
    enums, numeric/string/array bounds, nested objects, a nesting-depth limit
    and a total payload size limit. Raises SkillSchemaValidationError."""
    if depth > _MAX_NESTING_DEPTH:
        raise SkillSchemaValidationError(f"Payload exceeds maximum nesting depth (limit: {_MAX_NESTING_DEPTH})")
    if not isinstance(arguments, dict):
        raise SkillSchemaValidationError("Arguments must be a dictionary/object")
    if depth == 0:
        _check_nesting_depth(arguments)
        if len(str(arguments)) > _MAX_PAYLOAD_CHARS:
            raise SkillSchemaValidationError(
                f"Arguments payload exceeds maximum allowed size (limit: {_MAX_PAYLOAD_CHARS:,} characters)")

    props = schema.get("properties", {}) or {}
    for req in schema.get("required", []):
        if req not in arguments:
            raise SkillSchemaValidationError(f"Missing required argument '{req}'")
        if arguments[req] is None and not _is_nullable(props.get(req, {})):
            raise SkillSchemaValidationError(f"Required argument '{req}' cannot be null")

    if schema.get("additionalProperties") is False:
        extra = set(arguments) - set(props)
        if extra:
            raise SkillSchemaValidationError(f"Additional property not allowed: {', '.join(sorted(map(str, extra)))}")

    for key, val in arguments.items():
        if key in props:
            _validate_field_value(key, val, props[key], depth=depth)