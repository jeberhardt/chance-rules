#!/usr/bin/env python3
"""Print "Pressed" each time a button on a GPIO pin is pressed.

Wiring: one leg of the button to the GPIO pin, the other to GND.
The Pi's internal pull-up is used, so no resistor is needed.

Usage: python3 button_test.py [BCM pin number, default 17]
Ctrl+C to quit.
"""
import sys
from signal import pause

from gpiozero import Button

pin = int(sys.argv[1]) if len(sys.argv) > 1 else 17

button = Button(pin, pull_up=True, bounce_time=0.05)
button.when_pressed = lambda: print("Pressed", flush=True)

print(f"Listening for presses on GPIO{pin} (Ctrl+C to quit)", flush=True)
try:
    pause()
except KeyboardInterrupt:
    pass
