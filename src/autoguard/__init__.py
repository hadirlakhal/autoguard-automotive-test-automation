"""AutoGuard - simulated automotive driver authentication and access control.

Public entry points:

* :func:`autoguard.system.build_system` - wire up a complete system.
* :class:`autoguard.camera_simulator.SimulatedCamera` - simulated camera.
* :class:`autoguard.models.AccessStatus` - possible access decisions.
"""

from autoguard.models import AccessResult, AccessStatus, Driver, DriverProfile, Severity

__all__ = ["AccessResult", "AccessStatus", "Driver", "DriverProfile", "Severity"]
__version__ = "0.1.0"
