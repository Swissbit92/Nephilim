# src/coordinator/models/__init__.py
# Pydantic models for type-safe data structures

from .persona_schema import (
    Rarity,
    VoiceProfile,
    EmotionalProfile,
    BehaviorProfile,
    BoundaryConfig,
    DialoguePreferences,
    ExpertiseConfig,
    EscalationPolicy,
    SamplingPreset,
    PsychologicalProfile,
    ExampleDialogue,
    PersonaCard,
    validate_persona_file,
)

from .sampling_presets import (
    SamplingConfig,
    PRESETS,
    get_preset,
    get_preset_or_default,
    build_sampling_config,
)

from .mcp_models import (
    SearchResult,
    MCPError,
    MCPConnectionError,
    MCPTimeoutError,
)

__all__ = [
    # Persona schema
    "Rarity",
    "VoiceProfile",
    "EmotionalProfile",
    "BehaviorProfile",
    "BoundaryConfig",
    "DialoguePreferences",
    "ExpertiseConfig",
    "EscalationPolicy",
    "SamplingPreset",
    "PsychologicalProfile",
    "ExampleDialogue",
    "PersonaCard",
    "validate_persona_file",
    # Sampling presets
    "SamplingConfig",
    "PRESETS",
    "get_preset",
    "get_preset_or_default",
    "build_sampling_config",
    # MCP models
    "SearchResult",
    "MCPError",
    "MCPConnectionError",
    "MCPTimeoutError",
]
