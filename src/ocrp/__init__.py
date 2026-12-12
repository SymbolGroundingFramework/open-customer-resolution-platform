"""OCRP - Open Customer Resolution Platform.

Public package surface. The safety-critical rule of the system lives here in one
sentence: conversation engines and models *propose*; `ocrp.core.gateway` is the
only path to a business effect.
"""

# Keep in sync with pyproject.toml (version) and migrations/ (SCHEMA_VERSION
# = highest migration file present). Found stale at 4.1.0/0004 during the
# 2026-12-11 documentation audit; the migrator itself discovers files by name,
# so this is a label, not a gate.
__version__ = "4.2.0"
SCHEMA_VERSION = "0005"
