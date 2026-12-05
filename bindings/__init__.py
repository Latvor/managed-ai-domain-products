"""Products domain-binding/1 plug-in surface.

Platforms read ``bindings/binding.json`` and resolve the four port entries
(``intake``, ``propose``, ``evidence``, ``publish``) from it. Each port is a
function over the envelopes published by ``managed_ai_domain_sdk.contracts``.
Platform capabilities arrive as injected handles; compiling, admitting,
scheduling and committing stay with the receiving platform.
"""
