"""CAN bus gateway: connects the access controller to a (virtual) CAN bus.

The gateway plays the role of the AutoGuard ECU on the bus:

1. It receives ``AG_AccessRequest`` frames from the Body ECU.
2. It validates each frame (identifier, frame type, length, checksum,
   alive counter). Invalid frames are **dropped and counted** - they never
   trigger an access check. This protects against corrupted and replayed
   frames.
3. For a valid request it runs ``VehicleAccessController.request_access()``
   and publishes the decision as an ``AG_AccessStatus`` frame.

It works with any ``python-can`` bus. Tests and the demo use the
``virtual`` interface, so no CAN hardware is required. Real hardware would
only need a different bus object (for example a Vector or PCAN interface);
that has **not** been tested in this project.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from enum import Enum

import can

from autoguard.can_codec import REQUEST_FRAME_ID, STATUS_FRAME_ID, AccessCanCodec
from autoguard.exceptions import CanFrameError
from autoguard.models import AccessResult
from autoguard.vehicle_controller import VehicleAccessController

logger = logging.getLogger(__name__)


class CounterCheck(str, Enum):
    """Result of checking a received alive counter."""

    OK = "OK"
    REPEATED = "REPEATED"  # same counter again: replayed or duplicated frame
    WRONG_SEQUENCE = "WRONG_SEQUENCE"  # jumped too far: frames were lost


class AliveCounterMonitor:
    """Checks that a sender's alive counter advances correctly (mod 16).

    * The first frame is accepted and synchronises the monitor.
    * ``delta == 0`` -> ``REPEATED``; the frame is rejected and the state is
      kept, so a replayed frame stays rejected however often it is sent.
    * ``1 <= delta <= max_delta`` -> ``OK``.
    * ``delta > max_delta`` -> ``WRONG_SEQUENCE``; the frame is rejected but
      the monitor re-synchronises, so the *next* correct frame is accepted.

    Args:
        max_delta: Largest accepted jump (1 = no lost frame tolerated).
    """

    def __init__(self, max_delta: int = 2) -> None:
        if not 1 <= max_delta <= 14:
            raise ValueError("max_delta must be between 1 and 14")
        self.max_delta = max_delta
        self._last: int | None = None

    def check(self, counter: int) -> CounterCheck:
        """Check ``counter`` (0..15) against the previous one."""
        if self._last is None:
            self._last = counter
            return CounterCheck.OK
        delta = (counter - self._last) % 16
        if delta == 0:
            return CounterCheck.REPEATED
        self._last = counter
        return CounterCheck.OK if delta <= self.max_delta else CounterCheck.WRONG_SEQUENCE

    def reset(self) -> None:
        """Forget the last counter (e.g. after the sender restarted)."""
        self._last = None


@dataclass
class GatewayStatistics:
    """Counters for diagnostics; also handy for test assertions."""

    received: int = 0  # every frame seen
    ignored: int = 0  # frames for other identifiers (normal bus traffic)
    rejected: int = 0  # request frames that failed validation
    accepted: int = 0  # valid requests that triggered an access check
    sent: int = 0  # status frames transmitted
    send_errors: int = 0  # status frames that could not be transmitted
    last_rejection: str | None = None


class AccessCanGateway:
    """The AutoGuard ECU node on the CAN bus.

    Args:
        bus: Any ``python-can`` bus.
        controller: Access controller that makes the decisions.
        codec: Frame codec; a default :class:`AccessCanCodec` if ``None``.
        max_counter_delta: See :class:`AliveCounterMonitor`.
    """

    def __init__(
        self,
        bus: can.BusABC,
        controller: VehicleAccessController,
        codec: AccessCanCodec | None = None,
        max_counter_delta: int = 2,
    ) -> None:
        self.bus = bus
        self._controller = controller
        self._codec = codec or AccessCanCodec()
        self._counter_monitor = AliveCounterMonitor(max_counter_delta)
        self._tx_counter = 0
        self.stats = GatewayStatistics()

    # ----------------------------------------------------------------- tx
    def publish(self, result: AccessResult) -> can.Message | None:
        """Send ``result`` as an ``AG_AccessStatus`` frame.

        Returns the sent message, or ``None`` if the bus rejected it. A send
        failure is logged and counted; it never raises.
        """
        message = can.Message(
            arbitration_id=STATUS_FRAME_ID,
            data=self._codec.encode_status(result, self._tx_counter),
            is_extended_id=False,
            timestamp=time.time(),
        )
        try:
            self.bus.send(message)
        except can.CanError as exc:
            self.stats.send_errors += 1
            logger.error("could not send AG_AccessStatus: %s", exc)
            return None
        self._tx_counter = (self._tx_counter + 1) % 16
        self.stats.sent += 1
        return message

    # ----------------------------------------------------------------- rx
    def _reject(self, reason: str) -> None:
        self.stats.rejected += 1
        self.stats.last_rejection = reason
        logger.warning("AG_AccessRequest rejected: %s", reason)

    def handle_message(self, message: can.Message) -> AccessResult | None:
        """Process one received frame.

        Returns:
            The access result if the frame was a valid access request,
            otherwise ``None`` (ignored or rejected).
        """
        self.stats.received += 1
        if message.arbitration_id != REQUEST_FRAME_ID or message.is_extended_id:
            self.stats.ignored += 1
            return None
        if message.is_remote_frame or message.is_error_frame:
            self._reject("remote or error frame")
            return None
        try:
            request = self._codec.decode_request(bytes(message.data))
        except CanFrameError as exc:
            self._reject(str(exc))
            return None
        counter_state = self._counter_monitor.check(request.alive_counter)
        if counter_state is not CounterCheck.OK:
            self._reject(f"alive counter {request.alive_counter}: {counter_state.value}")
            return None

        self.stats.accepted += 1
        result = self._controller.request_access()
        self.publish(result)
        return result

    def poll(self, timeout: float = 0.0) -> AccessResult | None:
        """Receive and handle at most one frame, waiting up to ``timeout`` s."""
        message = self.bus.recv(timeout)
        return self.handle_message(message) if message is not None else None

    def serve(self, stop: threading.Event, poll_interval: float = 0.05) -> None:
        """Handle frames until ``stop`` is set (run this in a thread)."""
        while not stop.is_set():
            self.poll(poll_interval)
