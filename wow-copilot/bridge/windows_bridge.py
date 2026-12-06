#!/usr/bin/env python3
"""
Native Windows global keyboard + Xbox/XInput controller push-to-talk bridge.
Zero external dependencies — uses built-in Windows user32.dll and xinput DLLs.
Speaks the exact same stdin/stdout JSON protocol as macOS bridge/InputBridge.swift.
"""

import ctypes
import json
import sys
import threading
import time
from ctypes import wintypes

if sys.platform != "win32":
    print(json.dumps({"type": "bridge_status", "running": False, "message": "Windows only"}), flush=True)
    sys.exit(1)

user32 = ctypes.windll.user32

# Try built-in Windows XInput DLLs in order of preference
xinput = None
for dll_name in ("xinput1_4", "xinput1_3", "xinput9_1_0"):
    try:
        xinput = getattr(ctypes.windll, dll_name)
        break
    except OSError:
        continue


class XINPUT_GAMEPAD(ctypes.Structure):
    _fields_ = [
        ("wButtons", wintypes.WORD),
        ("bLeftTrigger", ctypes.c_ubyte),
        ("bRightTrigger", ctypes.c_ubyte),
        ("sThumbLX", ctypes.c_short),
        ("sThumbLY", ctypes.c_short),
        ("sThumbRX", ctypes.c_short),
        ("sThumbRY", ctypes.c_short),
    ]


class XINPUT_STATE(ctypes.Structure):
    _fields_ = [
        ("dwPacketNumber", wintypes.DWORD),
        ("Gamepad", XINPUT_GAMEPAD),
    ]


# Virtual key codes
VK_SPACE = 0x20
VK_CONTROL = 0x11
VK_RCONTROL = 0xA3
VK_MENU = 0x12      # Alt
VK_RMENU = 0xA5     # Right Alt
VK_F13 = 0x7C
VK_OEM_3 = 0xC0     # Backtick / Tilde (`)

# XInput button masks
BTN_START = 0x0010
BTN_BACK = 0x0020
BTN_L3 = 0x0040
BTN_R3 = 0x0080
BTN_LB = 0x0100
BTN_RB = 0x0200
BTN_B = 0x2000
BTN_Y = 0x8000


def is_vk_down(vk: int) -> bool:
    return (user32.GetAsyncKeyState(vk) & 0x8000) != 0


class WindowsInputBridge:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.hotkey = "right_option"
        self.controller_combo = "y_b"
        self.combined_ptt = False
        self.connected_controllers = []
        self.running = True

    def emit(self, obj: dict) -> None:
        print(json.dumps(obj), flush=True)

    def emit_status(self, message: str = "Native Windows input bridge ready") -> None:
        with self.lock:
            payload = {
                "type": "bridge_status",
                "running": True,
                "accessibility": True,  # Windows doesn't require macOS Accessibility permission
                "hotkey": self.hotkey,
                "controllerCombo": self.controller_combo,
                "controllers": list(self.connected_controllers),
                "message": message,
            }
        self.emit(payload)

    def check_keyboard(self) -> bool:
        with self.lock:
            hk = self.hotkey
        if hk == "none":
            return False
        if hk == "right_option":
            return is_vk_down(VK_RMENU)
        if hk == "right_command":
            return is_vk_down(VK_RCONTROL)
        if hk == "option_space":
            return is_vk_down(VK_MENU) and is_vk_down(VK_SPACE)
        if hk == "ctrl_space":
            return is_vk_down(VK_CONTROL) and is_vk_down(VK_SPACE)
        if hk == "f13":
            return is_vk_down(VK_F13)
        if hk == "grave":
            return is_vk_down(VK_OEM_3)
        return False

    def check_controllers(self) -> bool:
        if xinput is None:
            return False
        with self.lock:
            combo = self.controller_combo

        active_names = []
        pressed = False
        state = XINPUT_STATE()

        for slot in range(4):
            res = xinput.XInputGetState(slot, ctypes.byref(state))
            if res == 0:  # ERROR_SUCCESS
                active_names.append(f"Xbox / XInput #{slot + 1}")
                b = state.Gamepad.wButtons
                if combo == "y_b" and (b & BTN_Y) and (b & BTN_B):
                    pressed = True
                elif combo == "l1_r1" and (b & BTN_LB) and (b & BTN_RB):
                    pressed = True
                elif combo == "l3_r3" and (b & BTN_L3) and (b & BTN_R3):
                    pressed = True
                elif combo == "l1_l3" and (b & BTN_LB) and (b & BTN_L3):
                    pressed = True
                elif combo == "share" and ((b & BTN_BACK) or (b & BTN_START)):
                    pressed = True

        changed = False
        with self.lock:
            if active_names != self.connected_controllers:
                self.connected_controllers = active_names
                changed = True
        if changed:
            self.emit_status()

        return pressed

    def stdin_loop(self) -> None:
        for raw_line in sys.stdin:
            line = raw_line.strip()
            if not line:
                continue
            try:
                cmd = json.loads(line)
            except json.JSONDecodeError:
                continue
            if cmd.get("type") == "config":
                with self.lock:
                    if "hotkey" in cmd:
                        self.hotkey = str(cmd["hotkey"])
                    if "controllerCombo" in cmd:
                        self.controller_combo = str(cmd["controllerCombo"])
                self.emit_status()
        self.running = False

    def run(self) -> None:
        t = threading.Thread(target=self.stdin_loop, daemon=True)
        t.start()
        self.emit_status()

        while self.running:
            kb_down = self.check_keyboard()
            gp_down = self.check_controllers()
            next_down = kb_down or gp_down

            if next_down != self.combined_ptt:
                self.combined_ptt = next_down
                source = "controller" if gp_down else "hotkey"
                self.emit({
                    "type": "ptt_down" if next_down else "ptt_up",
                    "source": source,
                })
            time.sleep(0.02)  # 50Hz polling


if __name__ == "__main__":
    WindowsInputBridge().run()
