"""Request-level controls that sit in front of the agent graph (in-memory, per process).

``rate_limit`` and ``dedup`` guard the endpoints that start a graph turn; ``pii_tagging``
labels input and masks the access log. Payloads are never rewritten here: identity lookup
and tools need the real values, and masking stays at the model and log boundaries.
"""
