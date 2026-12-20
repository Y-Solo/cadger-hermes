"""cadger tool plugin for Hermes Agent (kind: standalone).

Registers the agent tools that pilot the PC gaming over the cadger API, plus the
dashboard/desktop pane. No side effects at import: `register(ctx)` is the only
entry point Hermes calls, and every setting is read live on each call.
"""
from .tools import register

__all__ = ["register"]
