"""Scope of the standard-device release. No preferences or environment overrides."""
import os

# Boot markers are the same ones used by system.hardware. Keep this module
# importable by the build process before native Params and drivers are ready.
STANDARD_ONLY = os.path.isfile('/TICI') or os.path.isfile('/AGNOS')
