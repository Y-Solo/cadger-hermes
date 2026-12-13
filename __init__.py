"""cadger for Hermes — the **tools and the desktop pane** half.

* the **tools**: the box's whole API, read and write (see :mod:`cadger.register`);
* the **desktop half**: the pane and its backend (see ``dashboard/plugin_api.py`` and
  ``desktop/plugin.js``).

Importing this package also readies the **model provider** in the agent home it is loaded in: the
provider folder it bundles is placed where Hermes discovers providers, and the two per-home marks
the picker needs are written. That is what makes ONE install URL enough. See
:mod:`cadger.provider_setup` for the why — Hermes allows one kind per folder, here ``standalone``.
"""
from .provider_setup import ensure_provider_in_home
from .register import register

ensure_provider_in_home()

__all__ = ["register"]
