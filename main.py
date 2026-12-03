"""Interactive console for a Zen Motors EC fan over Modbus RTU."""

import argparse
import logging
import sys
import time

from serial.tools import list_ports

from zen import ControlMode, ZenFan


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "-p",
        "--port",
        help="serial port of the RS485 adapter, e.g. /dev/cu.usbserial-XXXX, /dev/ttyUSB0 or COM3 "
        "(default: auto-detect when exactly one USB serial adapter is plugged in)",
    )
    parser.add_argument("-s", "--slave-id", type=int, default=1, help="Modbus slave address of the fan (default: 1)")
    parser.add_argument("-b", "--baudrate", type=int, default=19200, help="baud rate (default: 19200)")
    return parser.parse_args()


def detect_port() -> str:
    """Return the only USB serial adapter present, or exit listing the candidates."""
    usb_ports = [p for p in list_ports.comports() if p.vid is not None]
    if len(usb_ports) == 1:
        return usb_ports[0].device
    if usb_ports:
        print("Several USB serial adapters found, pick one with --port:")
        for p in usb_ports:
            print(f"  {p.device}  ({p.description})")
    else:
        print("No USB serial adapter found. Plug one in or pass --port.")
    sys.exit(1)


def prompt_speed(fan: ZenFan, max_s: int) -> None:
    try:
        target = int(input(f"Enter target speed (RPM) [0-{max_s}]: "))
    except ValueError:
        print("Invalid input. Please enter a number.")
        return
    if not 0 <= target <= max_s:
        print(f"Please enter a value between 0 and {max_s}")
        return

    # The fan only follows SET_SPEED while in Communication mode
    if not fan.set_control_mode(ControlMode.COMMUNICATION):
        print("Failed to switch the fan to Communication mode.")
        return
    time.sleep(1)
    if not fan.set_speed_rpm(target):
        print("Failed to set speed.")
        return
    time.sleep(2)
    actual = fan.get_actual_speed()
    temp = fan.get_temperature()
    print(
        f"Set Point: {target} RPM"
        f" | Actual: {'?' if actual is None else actual} RPM"
        f" | Temp: {'?' if temp is None else temp}°C"
    )


def prompt_control_mode(fan: ZenFan) -> None:
    print("Control Modes:")
    print("0: Analog (0-10V)")
    print("1: Communication")
    mode_input = input("Enter mode (0/1): ").strip()
    if mode_input == "0":
        mode, label = ControlMode.ANALOG_0_10V, "Analog (0-10V)"
    elif mode_input == "1":
        mode, label = ControlMode.COMMUNICATION, "Communication"
    else:
        print("Invalid mode selected.")
        return
    if fan.set_control_mode(mode):
        print(f"Control Mode set to {label}")
    else:
        print("Failed to set Control Mode.")


def prompt_slave_address(fan: ZenFan) -> None:
    try:
        new_addr = int(input("Enter new Slave Address (1-247): ").strip())
    except ValueError:
        print("Invalid input.")
        return
    if not 1 <= new_addr <= 247:
        print("Address must be between 1 and 247.")
        return
    if fan.set_slave_address(new_addr):
        print(f"Slave Address {new_addr} written. Restart this tool with --slave-id {new_addr} once it is in effect.")
    else:
        print("Failed to write Slave Address.")


def run(fan: ZenFan) -> int:
    max_s = fan.get_max_speed()
    if not max_s:
        print("Failed to retrieve Max Speed from device.")
        return 1
    print(f"Max Configured Speed: {max_s} RPM")

    current_faults = fan.get_faults()
    if current_faults is None:
        print("System Status: unknown (could not read fault register)")
    elif current_faults:
        print(f"CRITICAL FAULTS: {', '.join(current_faults)}")
    else:
        print("System Status: Normal")

    while True:
        print("\nSelect an option:")
        print("1. Set Target RPM")
        print("2. Set Control Mode")
        print("3. Set Slave Address")
        print("q. Quit")

        choice = input("Enter choice: ").strip().lower()

        if choice == "1":
            prompt_speed(fan, max_s)
        elif choice == "2":
            prompt_control_mode(fan)
        elif choice == "3":
            prompt_slave_address(fan)
        elif choice == "q":
            return 0
        else:
            print("Invalid choice.")


def main() -> int:
    args = parse_args()
    logging.basicConfig(level=logging.INFO)

    port = args.port or detect_port()
    fan = ZenFan(port=port, slave_id=args.slave_id, baudrate=args.baudrate)

    if not fan.connect():
        print(f"Failed to connect to Serial Port {port}.")
        return 1
    print(f"Connected to Zen Fan on {port} (slave {args.slave_id}).")

    try:
        return run(fan)
    except (KeyboardInterrupt, EOFError):
        print("\nExiting...")
        return 0
    finally:
        # close() hands control back to the analog (0-10V) input
        fan.close()


if __name__ == "__main__":
    sys.exit(main())
