"""The tool schemas sent to the provider, and the validation of what comes back.

Both come from the same Pydantic models, and these tests are what keep that true: a tool
added to the dispatch table without a schema (or the reverse) is caught here rather than
as a provider error at request time.
"""

import json

import pytest

from carbon_r.agent.toolspec import (
    ARG_MODELS,
    TOOL_DESCRIPTIONS,
    CalculateArgs,
    ExtractArgs,
    LookupFactorArgs,
    schema_for,
    tool_schemas,
)


def test_every_tool_has_a_description_and_a_schema():
    assert set(ARG_MODELS) == set(TOOL_DESCRIPTIONS)
    assert {schema["name"] for schema in tool_schemas()} == set(ARG_MODELS)


def test_schemas_are_strict():
    for schema in tool_schemas():
        assert schema["strict"] is True
        assert schema["type"] == "function"
        params = schema["parameters"]
        assert params["additionalProperties"] is False
        # Strict mode requires EVERY property to be required, including any with a default.
        assert set(params["required"]) == set(params["properties"])


def test_nested_definitions_are_strict_too():
    """Strict mode applies at every level, and `pairs` introduced a second level."""
    for schema in tool_schemas():
        for definition in schema["parameters"].get("$defs", {}).values():
            if definition.get("type") != "object":
                continue
            assert definition["additionalProperties"] is False
            assert set(definition["required"]) == set(definition["properties"])


def test_schemas_carry_no_keyword_strict_mode_rejects():
    serialised = json.dumps(tool_schemas())
    assert '"title"' not in serialised
    assert '"default"' not in serialised


def test_every_argument_is_described():
    for schema in tool_schemas():
        for name, prop in schema["parameters"]["properties"].items():
            assert prop.get("description"), f"{schema['name']}.{name} has no description"


def test_calculate_takes_handles_not_values():
    """The central rule: the model cannot put a quantity into a calculation."""
    schema = schema_for(CalculateArgs)
    assert set(schema["properties"]) == {"pairs"}

    # Each pair is two handles and nothing else. Asserted on the referenced definition
    # rather than on the top level, because the quantity would now have to sneak in one
    # level down - which is exactly where an incautious edit would put it.
    pair = schema["$defs"]["CalculatePair"]
    assert set(pair["properties"]) == {"activity_ref", "factor_ref"}
    for properties in (schema["properties"], pair["properties"]):
        assert not any(
            token in name
            for name in properties
            for token in ("amount", "unit", "value", "litres", "kwh", "kg")
        )


def test_calculate_takes_a_list_so_the_total_is_pythons_to_compute():
    """A fuel-card statement needs two factors and one total. The total is a sum."""
    schema = schema_for(CalculateArgs)
    assert schema["properties"]["pairs"]["type"] == "array"


def test_argument_models_reject_unknown_fields():
    with pytest.raises(ValueError):
        ExtractArgs.model_validate({"document_id": "doc_1", "path": "/etc/passwd"})


def test_argument_models_require_their_fields():
    with pytest.raises(ValueError):
        LookupFactorArgs.model_validate({"category": "electricity_grid_sg", "unit": "kg CO2 / kWh"})


def test_year_is_an_integer():
    assert (
        LookupFactorArgs.model_validate({"category": "c", "unit": "u", "year": "2025"}).year == 2025
    )


def test_factor_lookup_description_lists_the_loaded_category_and_unit_pairs():
    """The description is all an MCP client sees; a stale pair would send it to a no_results."""
    from load_desnz_factors import FUEL_FACTORS
    from seed_factors import EMA_SOURCE as FACTOR

    text = TOOL_DESCRIPTIONS["lookup_emission_factor"]
    assert f"'{FACTOR['category']}' with '{FACTOR['unit']}'" in text
    for category, spec in FUEL_FACTORS.items():
        assert f"'{category}'" in text
        assert f"'{spec['unit']}'" in text
