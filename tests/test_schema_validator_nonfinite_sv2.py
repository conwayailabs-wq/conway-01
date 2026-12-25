"""SV-2 (audit 2026-10-13): validate_arguments_against_schema accepted NaN
for {"type": "number", "minimum": 0, "maximum": 10} — every comparison with
NaN is False, so no bound rejected it — and accepted +/-inf when the field had
no bound. JSON has no NaN/Infinity: a tool argument must be a finite number."""
import math

import pytest

from agent_core.skills.registry import SkillSchemaValidationError, validate_arguments_against_schema

BOUNDED = {"properties": {"amount": {"type": "number", "minimum": 0, "maximum": 10}}}
FREE = {"properties": {"amount": {"type": "number"}}}


@pytest.mark.parametrize("schema", [BOUNDED, FREE], ids=["bounded", "free"])
@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf], ids=["nan", "inf", "-inf"])
def test_non_finite_numbers_rejected(schema, bad):
    with pytest.raises(SkillSchemaValidationError):
        validate_arguments_against_schema(schema, {"amount": bad})


@pytest.mark.parametrize("ok", [0, 2.5, 10])
def test_finite_numbers_still_accepted(ok):
    validate_arguments_against_schema(BOUNDED, {"amount": ok})
