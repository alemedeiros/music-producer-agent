"""music-producer-agent: macOS + Logic Pro personal music-production agent toolkit."""

from .models import (
    MarkerSpec,
    PluginSpec,
    ProjectPlan,
    StackSpec,
    TrackSpec,
    load_project_plan,
    validate_project_plan,
)

__version__ = "0.2.0"

__all__ = [
    "__version__",
    "MarkerSpec",
    "PluginSpec",
    "ProjectPlan",
    "StackSpec",
    "TrackSpec",
    "load_project_plan",
    "validate_project_plan",
]
