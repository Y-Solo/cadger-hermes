"""cadger-control — the agent half: the box's whole API as Hermes tools.

The plugin manager imports this package and calls :func:`register` once with its context.
The tools live in :mod:`register`; this module only re-exports the entry point so the
manifest's ``provides_tools`` and the registrations stay in one obvious place.
"""
from .register import register

__all__ = ["register"]
