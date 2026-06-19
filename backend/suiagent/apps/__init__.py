"""Per-service runtime entrypoints.

Each sub-package is a standalone service built on top of :mod:`suiagent_core`
plus whichever ``suiagent`` modules implement its business logic. During the
phased migration they import heavily from the existing monolith; long-term
they will vendor only what they need.
"""
