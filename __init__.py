"""cadger for Hermes — the **tools and the desktop pane** half.

* the **tools**: the box's whole API, read and write (see :mod:`cadger.register`);
* the **desktop half**: the pane and its backend (see ``dashboard/plugin_api.py`` and
  ``desktop/plugin.js``).

The model provider — the entry in the model picker — is a **separate package**, because Hermes
allows one kind per folder: see ``model-providers/cadger/`` (``kind: model-provider``). The two
halves share nothing but two files under ``$HERMES_HOME/cache/cadger/`` (the box address and MAC,
and the cached model list), written by the pane and read by the provider.
"""
from .register import register

__all__ = ["register"]

