import json
from enum import Enum
from functools import lru_cache
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, create_model, field_validator

from config import MQM_PROMPTS


# ============================================================================
# SEVERITY LEVELS
# ============================================================================
class Severity(str, Enum):
    NEUTRAL = "neutral"
    MINOR = "minor"
    MAJOR = "major"
    CRITICAL = "critical"


# ============================================================================
# MAIN ERROR TYPE (Level 0)
# ============================================================================
class ErrorCategory(str, Enum):
    # """Top-level MQM error categories"""

    TERMINOLOGY = "terminology"
    ACCURACY = "accuracy"
    FLUENCY = "fluency"
    STYLE = "style"
    LOCALE_CONVENTIONS = "locale-conventions"
    VERITY = "verity"
    DESIGN = "design"


# ============================================================================
# TOKEN INFO (where in a given text an error is located)
# ============================================================================
class TokenInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Offsets are plain integers, not lists: the LLM can get stuck counting inside an unbounded
    # list[int] until it hits the output limit, which truncates the JSON.
    # `token` comes first so that the LLM has written the words before locating them.
    token: Optional[str] = Field(
        None, description="The token(s) (single or adjacent full words) in question in the text"
    )
    token_start: Optional[int] = Field(
        None, description="Position of the first word of the token(s) (word offset, 0-indexed)"
    )
    token_end: Optional[int] = Field(
        None,
        description="Position of the last word of the token(s), inclusive (word offset, 0-indexed)",
    )
    character_start: Optional[int] = Field(
        None, description="Start position in the text (character offset, 0-indexed)"
    )
    character_end: Optional[int] = Field(
        None, description="End position in the text (character offset, 0-indexed)"
    )

    # Checked here instead of with `Field(ge=0)` so that no `minimum` keyword ends up in the
    # schema sent to OpenAI (strict mode is picky about unsupported keywords).
    @field_validator("token_start", "token_end", "character_start", "character_end")
    @classmethod
    def _non_negative(cls, value: Optional[int]) -> Optional[int]:
        if value is not None and value < 0:
            raise ValueError("offsets must be >= 0")
        return value


# ============================================================================
# SCENARIO-DEPENDENT MODELS
# ============================================================================
class MQMErrorBase(BaseModel):
    # Represents a single MQM error annotation with hierarchical error taxonomy.
    # The span fields (in_source / in_reference / in_target) are NOT declared here: they are
    # added by `build_annotation_model` depending on the scenario, so that the LLM is only ever
    # shown the fields that make sense for it.
    model_config = ConfigDict(extra="forbid")

    # Error classification
    category: ErrorCategory = Field()  # description="Top-level error category (Level 0)")

    # Severity
    severity: Severity = Field()  # description="Error severity: neutral/minor/major/critical")


class MQMAnnotationBase(BaseModel):
    # """Complete MQM annotation for a translation segment or document."""
    model_config = ConfigDict(extra="forbid")  # additionalProperties: false, mandatory by OpenAI


# Scenario letter (as used in the MQM_PROMPTS keys, e.g. "S-R-T") -> (field name, model name,
# description). The description lives on a dedicated TokenInfo subclass rather than on the field:
# a field-level description would be emitted next to the `$ref`, which OpenAI strict mode rejects.
SPAN_FIELDS: dict[str, tuple[str, str, str]] = {
    "S": ("in_source", "SourceSpan", "Location of the error in the source text"),
    "R": ("in_reference", "ReferenceSpan", "Location of the error in the reference translation"),
    "T": ("in_target", "TargetSpan", "Location of the error in the translation being evaluated"),
}


def parse_scenario(scenario: str) -> tuple[str, ...]:
    """Split a scenario key such as "S-R-T" into its parts, validating it against config."""
    if scenario not in MQM_PROMPTS:
        raise ValueError(f"Unknown MQM scenario {scenario!r}; expected one of {list(MQM_PROMPTS)}")
    return tuple(scenario.split("-"))


@lru_cache(maxsize=None)
def build_annotation_model(scenario: str) -> type[MQMAnnotationBase]:
    """
    Build the MQM annotation model for a scenario ("T", "S-T", "R-T" or "S-R-T").

    Each error only has span fields for the texts that exist in the scenario, e.g. `in_reference`
    is absent from "S-T", so the LLM cannot populate it (and validation rejects it if it tries).
    """
    parts = parse_scenario(scenario)
    span_fields: dict[str, Any] = {
        field_name: (create_model(model_name, __base__=TokenInfo, __doc__=description), ...)
        for letter, (field_name, model_name, description) in SPAN_FIELDS.items()  # S, R, T order
        if letter in parts
    }

    error_model = create_model("MQMError", __base__=MQMErrorBase, **span_fields)
    return create_model(
        "MQMAnnotation",
        __base__=MQMAnnotationBase,
        errors=(
            list[error_model],  # type: ignore
            Field(default_factory=list, description="List of identified MQM errors"),
        ),
    )


def get_openai_schema(model_class: type[BaseModel]) -> dict[str, Any]:
    """
    Convert a Pydantic model into a OpenAI-compliant JSON Schema suitable for `response_format` by:

    - Recursively adding additionalProperties: false
    - Ensuring required contains all property keys
    - Moving descriptions inside definitions if needed
    - Cleaning any $ref nodes for OpenAI validator.

    Args:
        model_class (type[BaseModel]): The Pydantic model to be converted.

    Returns:
        dict[str, Any]: The OpenAI-compliant JSON schema for an LLM's response format.
    """
    # Default ref_template ("#/$defs/{model}") so that every $ref resolves to the `$defs`
    # block Pydantic emits.
    schema = model_class.model_json_schema()

    def fix_node(node: dict):
        if not isinstance(node, dict):
            return

        # OpenAI strict mode: a $ref cannot have sibling keywords (e.g. description)
        if "$ref" in node:
            for key in [k for k in node if k != "$ref"]:
                del node[key]

        # Objects must have additionalProperties: false
        if node.get("type") == "object":
            node.setdefault("additionalProperties", False)
            props = node.get("properties")
            if isinstance(props, dict):
                node["required"] = list(props.keys())

        # Recurse into standard keys
        for key in ("properties", "$defs", "definitions"):
            if key in node and isinstance(node[key], dict):
                for child in node[key].values():
                    fix_node(child)

        # Recurse into array items
        if "items" in node:
            fix_node(node["items"])

        # Recurse into combinators
        for combo in ("oneOf", "anyOf", "allOf"):
            if combo in node and isinstance(node[combo], list):
                for child in node[combo]:
                    fix_node(child)

    fix_node(schema)
    return schema


@lru_cache(maxsize=None)
def get_scenario_schema(scenario: str) -> dict[str, Any]:
    """OpenAI-compliant response schema for a scenario. Cached, so treat it as read-only."""
    return get_openai_schema(build_annotation_model(scenario))


if __name__ == "__main__":
    for scenario in MQM_PROMPTS:
        sep = "#" * 10 * len(scenario)
        print(sep, f"Scenario {scenario}", sep, sep="\n", end="\n\n")
        print(json.dumps(get_scenario_schema(scenario), ensure_ascii=False, indent=2), end="\n\n")
