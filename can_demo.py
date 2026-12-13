"""AutoGuard CAN bus demo (virtual bus, no hardware needed).

Three nodes share one virtual CAN channel:

* **AutoGuard ECU** - the gateway, running in its own thread;
* **Body ECU** - sends ``AG_AccessRequest`` frames (this script);
* **Logger** - passively records all traffic to an ASC trace file
  (Vector ASCII log format).

The demo runs the standard access scenarios over the bus and then injects
two faults - a corrupted frame and a replayed frame - to show that the
gateway rejects them.

Usage::

    python can_demo.py
    python can_demo.py --trace data/can_trace.asc --db data/can_demo.db
"""

from __future__ import annotations

import argparse
import logging
import sys
import threading
import time
from pathlib import Path

import can

PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from autoguard.can_codec import REQUEST_FRAME_ID, STATUS_FRAME_ID, AccessCanCodec  # noqa: E402
from autoguard.can_gateway import AccessCanGateway  # noqa: E402
from autoguard.config import load_config  # noqa: E402
from autoguard.exceptions import AutoGuardError  # noqa: E402
from autoguard.system import build_system  # noqa: E402
from main import DEFAULT_CONFIG, demo_scenarios, seed_demo_drivers  # noqa: E402

DEFAULT_DB = PROJECT_ROOT / "data" / "autoguard_can_demo.db"
DEFAULT_TRACE = PROJECT_ROOT / "data" / "can_trace.asc"
RESPONSE_TIMEOUT_S = 1.0
DEMO_CHANNEL = "autoguard-vcan0"  # python-can counts from 0; the ASC trace shows CAN 1


def wait_for_status(bus: can.BusABC, timeout: float) -> can.Message | None:
    """Return the next AG_AccessStatus frame, or None after ``timeout``."""
    deadline = time.monotonic() + timeout
    while (remaining := deadline - time.monotonic()) > 0:
        message = bus.recv(remaining)
        if message is not None and message.arbitration_id == STATUS_FRAME_ID:
            return message
    return None


def describe_status(codec: AccessCanCodec, message: can.Message) -> str:
    """Human-readable summary of a status frame (like a CANoe trace)."""
    frame = codec.decode_status(bytes(message.data))
    alert = frame.alert_level.value if frame.alert_level else "NONE"
    text = (
        f"{frame.status.value}, {'UNLOCKED' if frame.vehicle_unlock else 'LOCKED'}, "
        f"alert={alert}"
    )
    if frame.profile_valid:
        text += (
            f", seat={frame.seat_position}%, mirror={frame.mirror_angle}deg, "
            f"climate={frame.climate_temperature_c}C"
        )
    return text


def hex_bytes(data: bytes | bytearray) -> str:
    return bytes(data).hex(" ").upper()


def run_can_demo(db_path: Path, trace_path: Path, config_path: Path) -> int:
    """Run the demo. Returns the number of rejected frames (expected: 2)."""
    system = build_system(db_path, load_config(config_path))
    seed_demo_drivers(system)
    codec = AccessCanCodec()
    channel = DEMO_CHANNEL
    trace_path.parent.mkdir(parents=True, exist_ok=True)

    with (
        can.Bus(interface="virtual", channel=channel) as ecu_bus,
        can.Bus(interface="virtual", channel=channel) as body_bus,
        can.Bus(interface="virtual", channel=channel) as logger_bus,
    ):
        writer = can.ASCWriter(trace_path)
        notifier = can.Notifier(logger_bus, [writer])
        gateway = AccessCanGateway(ecu_bus, system.controller)
        stop = threading.Event()
        ecu_thread = threading.Thread(target=gateway.serve, args=(stop,), daemon=True)
        ecu_thread.start()

        def send(data: bytes) -> None:
            body_bus.send(can.Message(arbitration_id=REQUEST_FRAME_ID, data=data,
                                      is_extended_id=False))
            print(f"   TX 0x{REQUEST_FRAME_ID:03X} AG_AccessRequest  {hex_bytes(data)}")

        def receive() -> None:
            reply = wait_for_status(body_bus, RESPONSE_TIMEOUT_S)
            if reply is None:
                time.sleep(0.05)
                print(f"   -- no AG_AccessStatus (rejected: {gateway.stats.last_rejection})")
            else:
                print(f"   RX 0x{STATUS_FRAME_ID:03X} AG_AccessStatus   {hex_bytes(reply.data)}"
                      f"  -> {describe_status(codec, reply)}")

        try:
            print("\n=== AutoGuard CAN demo (virtual bus) ===\n")
            counter = 0
            last_request = b""
            for number, (description, setup) in enumerate(demo_scenarios(system.camera), 1):
                setup()
                print(f"{number}. {description}")
                last_request = codec.encode_request(counter)
                counter = (counter + 1) % 16
                send(last_request)
                receive()

            print("\n=== Fault injection ===\n")
            print("A. Corrupted frame (one bit flipped during transmission)")
            corrupted = bytearray(codec.encode_request(counter))
            corrupted[1] ^= 0x10
            send(bytes(corrupted))
            receive()

            print("B. Replay attack (last valid request sent again)")
            send(last_request)
            receive()
        finally:
            stop.set()
            ecu_thread.join(timeout=2.0)
            time.sleep(0.1)  # let the logger write the last frames
            notifier.stop()
            writer.stop()

    s = gateway.stats
    print("\n=== Gateway statistics ===")
    print(f"received={s.received} accepted={s.accepted} rejected={s.rejected} "
          f"ignored={s.ignored} sent={s.sent} send_errors={s.send_errors}")
    print(f"\nTrace (Vector ASC format): {trace_path}")
    print(f"Database: {db_path}")
    return s.rejected


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AutoGuard CAN bus demo")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB, help="SQLite database file")
    parser.add_argument("--trace", type=Path, default=DEFAULT_TRACE, help="ASC trace output")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="JSON config file")
    args = parser.parse_args(argv)
    # The demo prints rejection reasons itself; avoid duplicate log lines.
    package_logger = logging.getLogger("autoguard")
    previous_level = package_logger.level
    package_logger.setLevel(logging.ERROR)
    try:
        if args.db.exists():
            args.db.unlink()
        run_can_demo(args.db, args.trace, args.config)
    except AutoGuardError as exc:
        print(f"AutoGuard error: {exc}", file=sys.stderr)
        return 1
    finally:
        package_logger.setLevel(previous_level)
    return 0


if __name__ == "__main__":
    sys.exit(main())
