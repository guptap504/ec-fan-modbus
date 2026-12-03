# zen-fan-modbus

A small Python driver and interactive console for controlling a Zen Motors EC fan over Modbus RTU (RS485).

- `zen.py` — the `ZenFan` driver class and the register map
- `main.py` — an interactive console built on the driver: set speed, switch control mode, change slave address

## Requirements

- Python 3.11 or newer
- A USB-to-RS485 adapter wired to the fan's A/B terminals
- Fan serial settings: 19200 baud, 8 data bits, even parity, 1 stop bit (8E1), slave address 1 unless you changed it

## Setup

```sh
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

If you use [uv](https://docs.astral.sh/uv/), `uv run main.py` does the same without the manual steps.

## Usage

```sh
python main.py                                   # auto-detects the adapter if exactly one is plugged in
python main.py --port /dev/cu.usbserial-XXXX     # macOS
python main.py --port /dev/ttyUSB0               # Linux
python main.py --port COM3                       # Windows
```

| Option | Default | Meaning |
| --- | --- | --- |
| `-p`, `--port` | auto-detect | Serial port of the RS485 adapter |
| `-s`, `--slave-id` | `1` | Modbus slave address of the fan |
| `-b`, `--baudrate` | `19200` | Baud rate |

On start the console reads the fan's maximum speed and fault status, then offers a menu:

```
Connected to Zen Fan on /dev/cu.usbserial-XXXX (slave 1).
Max Configured Speed: 1500 RPM
System Status: Normal

Select an option:
1. Set Target RPM
2. Set Control Mode
3. Set Slave Address
q. Quit
```

Things to know:

- **Setting a speed switches the fan to Communication mode first**, the mode in which it takes its speed from Modbus rather than the 0-10V input.
- **Quitting hands the fan back to Analog (0-10V) mode**, so it does not keep running at the last speed set over Modbus. This applies to `q`, Ctrl-C and Ctrl-D.
- **A new slave address is only written to the fan.** The console keeps talking to the old address; restart it with `--slave-id` once the new address is in effect (see `apply_parameters()` below).

## Using the driver in your own code

```python
from zen import ControlMode, ZenFan

with ZenFan(port="/dev/ttyUSB0", slave_id=1) as fan:
    if not fan.connect():
        raise SystemExit("could not open serial port")

    print(fan.get_max_speed())      # RPM
    print(fan.get_faults())         # [] when healthy, None if the read failed

    fan.set_control_mode(ControlMode.COMMUNICATION)
    fan.set_speed_rpm(900)
    print(fan.get_actual_speed())   # RPM
    print(fan.get_temperature())    # IPM module temperature, °C
```

Leaving the `with` block calls `fan.close()`, which switches the fan back to Analog mode. Call `fan.close(restore_analog=False)` yourself if you want it to stay in Communication mode.

Methods do not raise on Modbus errors. Setters return `True`/`False`, getters return `None` on failure, and the error is logged to the `ZenFan` logger.

| Method | What it does |
| --- | --- |
| `get_max_speed(refresh=False)` | Maximum speed in RPM (cached after the first read) |
| `set_speed_rpm(rpm)` | Set target speed, clamped to 0–max |
| `get_actual_speed()` | Measured speed in RPM |
| `get_temperature()` | IPM module temperature in °C |
| `get_faults()` | List of active fault names |
| `set_control_mode(mode)` | `ControlMode.ANALOG_0_10V` or `ControlMode.COMMUNICATION` |
| `set_slave_address(addr)` | Write a new slave address (1–247) |
| `apply_parameters()` | Make changed configuration registers (address, baud, parity) effective |
| `save_current_speed_default()` | Save the current speed as the power-on default. Writes EEPROM, which has a limited write life — use sparingly |

## Register map

All registers are holding registers (read with function 3, written with function 6). Speeds are scaled so that 64000 equals the fan's maximum speed.

| Address | Name | Access | Notes |
| --- | --- | --- | --- |
| `0xD000` | Command / param valid | W | `0x02` apply changes, `0x08` factory reset |
| `0xD001` | Set speed | W | 0–64000 |
| `0xD010` | Actual speed | R | 0–64000 |
| `0xD011` | Fault status | R | Bitmask, see below |
| `0xD015` | IPM temperature | R | °C |
| `0xD01A` | Query set speed | R | Current target speed |
| `0xD100` | Fan address | R/W | 1–247 |
| `0xD101` | Control mode | R/W | 0 = Analog (0-10V), 1 = Communication |
| `0xD103` | Save speed | W | Write 1 to store the current speed in EEPROM |
| `0xD119` | Max speed | R/W | RPM |
| `0xD11A` | Limit speed | R | |
| `0xD149` | Baud rate | R/W | Index |
| `0xD14A` | Parity | R/W | Index |

Fault status bits:

| Bit | Fault |
| --- | --- |
| 0 | Power phase loss |
| 1 | Speed signal missing |
| 2 | IPM over temperature |
| 4 | Total fault |
| 7 | Fan blocked |
| 8 | Start failure |
| 10 | IPM hardware fault |
| 11 | Bus voltage high |
| 12 | Bus voltage low |
| 13 | Input voltage low |
| 14 | Input voltage high |

## Gateway config example

`config.example.json` holds the same register list in the JSON format of a Wi-Fi Modbus-to-MQTT gateway. The Python code does not read it. Its `start_addr` values are one higher than the addresses above (for example Set speed is `53250`, which is `0xD001 + 1`).

To use it, copy it to `config.json` and fill in your Wi-Fi and MQTT details. `config.json` is git-ignored so credentials stay out of the repository.
