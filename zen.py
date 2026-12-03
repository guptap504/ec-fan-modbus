"""Modbus RTU driver for Zen Motors EC fans."""

import logging
from enum import Enum
from typing import Self, final

from pymodbus.client import ModbusSerialClient
from pymodbus.exceptions import ModbusException

logger = logging.getLogger("ZenFan")

# Speed registers are scaled so that 64000 == the fan's configured max speed.
SPEED_SCALE = 64000


@final
class ZenRegisters:
    """Register Map based on Zen Motors Protocol"""

    # Command & Configuration
    CMD_PARAM_VALID = 0xD000  # Write 0x02 to apply changes, 0x08 to factory reset
    SET_SPEED = 0xD001  # Write speed (0-64000 scale)

    # Status & Monitoring
    ACTUAL_SPEED = 0xD010  # Read actual speed
    FAULT_STATUS = 0xD011  # Read fault bitmask
    IPM_TEMP = 0xD015  # Read IPM Temperature (Integer)
    QUERY_SET_SPEED = 0xD01A  # Query the currently set target speed

    # Parameters
    FAN_ADDRESS = 0xD100  # Read/Write Slave Address (1-247)
    CONTROL_MODE = 0xD101  # 0=Analog (0-10V), 1=Communication
    SAVE_SPEED = 0xD103  # Write 1 to save current speed to EEPROM
    MAX_SPEED = 0xD119  # Read/Write Max Speed (RPM)
    LIMIT_SPEED = 0xD11A  # Read Limit Speed
    BAUD_RATE = 0xD149  # Baud rate index
    PARITY = 0xD14A  # Parity index


class ControlMode(Enum):
    ANALOG_0_10V = 0
    COMMUNICATION = 1


# Bit position in the FAULT_STATUS register -> fault name
FAULT_BITS: dict[int, str] = {
    0: "Power Phase Loss",
    1: "Speed Signal Missing",
    2: "IPM Over Temp",
    4: "Total Fault",
    7: "Fan Blocked",
    8: "Start Failure",
    10: "IPM Hardware Fault",
    11: "Bus Voltage High",
    12: "Bus Voltage Low",
    13: "Input Voltage Low",
    14: "Input Voltage High",
}


class ZenFan:
    def __init__(self, port: str, slave_id: int = 1, baudrate: int = 19200, timeout: float = 1.0):
        self.slave_id: int = slave_id
        self.client: ModbusSerialClient = ModbusSerialClient(
            port=port,
            baudrate=baudrate,
            parity="E",  # Default is Even (8E1)
            stopbits=1,
            bytesize=8,
            timeout=timeout,
        )
        self._max_speed_cache: int | None = None

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def connect(self) -> bool:
        """Open the serial connection."""
        return self.client.connect()

    def close(self, restore_analog: bool = True) -> None:
        """Close the serial connection.

        By default the fan is first switched back to analog (0-10V) control, so
        it does not keep running at the last speed commanded over Modbus.
        Pass restore_analog=False to leave the control mode untouched.
        """
        if restore_analog and self.client.connected:
            _ = self.set_control_mode(ControlMode.ANALOG_0_10V)
        self.client.close()

    def _read_register(self, address: int) -> int | None:
        """Helper to read a single holding register."""
        try:
            rr = self.client.read_holding_registers(address, count=1, device_id=self.slave_id)
            if rr.isError():
                logger.error(f"Modbus Read Error at {hex(address)}: {rr}")
                return None
            return rr.registers[0]
        except ModbusException as e:
            logger.error(f"Exception reading {hex(address)}: {e}")
            return None

    def _write_register(self, address: int, value: int) -> bool:
        """Helper to write a single holding register."""
        try:
            wr = self.client.write_register(address, value, device_id=self.slave_id)
            if wr.isError():
                logger.error(f"Modbus Write Error at {hex(address)}: {wr}")
                return False
            return True
        except ModbusException as e:
            logger.error(f"Exception writing {hex(address)}: {e}")
            return False

    def get_max_speed(self, refresh: bool = False) -> int | None:
        """Max speed in RPM. Cached after the first successful read."""
        if self._max_speed_cache is None or refresh:
            val = self._read_register(ZenRegisters.MAX_SPEED)
            if val is not None:
                self._max_speed_cache = val
        return self._max_speed_cache

    def set_control_mode(self, mode: ControlMode) -> bool:
        return self._write_register(ZenRegisters.CONTROL_MODE, mode.value)

    def set_speed_rpm(self, target_rpm: int) -> bool:
        """Set the target speed. Only takes effect in COMMUNICATION control mode."""
        max_rpm = self.get_max_speed()
        if max_rpm is None or max_rpm == 0:
            logger.error("Cannot set speed: Failed to retrieve Max Speed from device.")
            return False

        if target_rpm > max_rpm:
            logger.warning(f"Target {target_rpm} RPM exceeds Max {max_rpm} RPM. Clamping.")
            target_rpm = max_rpm
        elif target_rpm < 0:
            logger.warning(f"Target {target_rpm} RPM is negative. Clamping to 0.")
            target_rpm = 0

        reg_value = round(target_rpm / max_rpm * SPEED_SCALE)

        logger.info(f"Setting speed: {target_rpm} RPM (Reg Val: {reg_value})")
        return self._write_register(ZenRegisters.SET_SPEED, reg_value)

    def set_slave_address(self, address: int) -> bool:
        """Write a new Modbus slave address (1-247) to the fan.

        This only writes the parameter; see apply_parameters() for making it
        effective. self.slave_id is not changed.
        """
        if not 1 <= address <= 247:
            logger.error(f"Invalid slave address {address}: must be 1-247.")
            return False
        return self._write_register(ZenRegisters.FAN_ADDRESS, address)

    def get_actual_speed(self) -> int | None:
        """Actual speed in RPM, or None if it could not be read."""
        raw_val = self._read_register(ZenRegisters.ACTUAL_SPEED)
        max_rpm = self.get_max_speed()

        if raw_val is None or max_rpm is None:
            return None

        return round(raw_val / SPEED_SCALE * max_rpm)

    def get_temperature(self) -> int | None:
        """Returns the IPM Module temperature in Celsius."""
        return self._read_register(ZenRegisters.IPM_TEMP)

    def get_faults(self) -> list[str] | None:
        """
        Reads the fault register (0xD011) and returns the names of active faults.
        An empty list means no faults; None means the register could not be read.
        """
        val = self._read_register(ZenRegisters.FAULT_STATUS)
        if val is None:
            return None

        return [name for bit, name in FAULT_BITS.items() if val & (1 << bit)]

    def apply_parameters(self) -> bool:
        """
        Write 0x02 to D000.
        Necessary after changing configuration registers (like ID, Baud, Parity)
        to copy EEPROM to RAM and make them effective.
        """
        return self._write_register(ZenRegisters.CMD_PARAM_VALID, 0x02)

    def save_current_speed_default(self) -> bool:
        """
        Write 1 to D103.
        Saves the current communication speed as the default power-on speed.
        WARNING: EEPROM life limit ~1 million writes. Use sparingly.
        """
        return self._write_register(ZenRegisters.SAVE_SPEED, 0x01)
