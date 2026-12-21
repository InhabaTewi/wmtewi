import ctypes
from ctypes import wintypes
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from io import BytesIO
import json
import sys
import time
from typing import Any

from apps.windows_desktop_agent.models import (
    ActionType,
    DisplayInfo,
    ElementInfo,
    PlannedAction,
    ScreenObservation,
    WindowBounds,
    WindowInfo,
)


class DesktopAdapterError(RuntimeError):
    def __init__(self, code: str, *, uncertain: bool = False) -> None:
        super().__init__(code)
        self.code = code
        self.uncertain = uncertain


@dataclass(frozen=True)
class WindowIdentity:
    handle: int
    process_id: int
    title_sha256: str


class WindowsDesktop:
    def __init__(self) -> None:
        if sys.platform != "win32":
            raise RuntimeError("windows_desktop_agent_requires_windows")
        from pywinauto import Desktop, keyboard, mouse
        import win32api

        self._desktop_factory = Desktop
        self.keyboard = keyboard
        self.mouse = mouse
        self.win32api = win32api

    def list_windows(self) -> list[WindowInfo]:
        windows: list[WindowInfo] = []
        for wrapper in self._desktop_factory(backend="uia").windows():
            if not wrapper.is_visible():
                continue
            info = self._window_info(wrapper)
            if info.title.strip():
                windows.append(info)
        return windows

    def observe(self, handle: int) -> ScreenObservation:
        wrapper = self._wrapper(handle)
        window = self._window_info(wrapper)
        elements = self._element_infos(wrapper)
        displays = self._display_infos()
        stable_state = {
            "window": {
                "handle": window.handle,
                "process_id": window.process_id,
                "bounds": window.bounds.model_dump(),
                "dpi": window.dpi,
            },
            "elements": [
                {
                    "automation_id": item.automation_id,
                    "control_type": item.control_type,
                    "bounds": item.bounds.model_dump(),
                    "enabled": item.enabled,
                    "offscreen": item.offscreen,
                }
                for item in elements
            ],
        }
        fingerprint = sha256(
            json.dumps(stable_state, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        return ScreenObservation(
            window=window,
            displays=displays,
            elements=elements,
            state_fingerprint=fingerprint,
            observed_at=datetime.now(UTC),
        )

    def screenshot_png(self, handle: int) -> bytes:
        wrapper = self._wrapper(handle)
        image = wrapper.capture_as_image()
        buffer = BytesIO()
        image.save(buffer, format="PNG")
        return buffer.getvalue()

    def identity(self, handle: int) -> WindowIdentity:
        window = self._window_info(self._wrapper(handle))
        return WindowIdentity(
            handle=window.handle,
            process_id=window.process_id,
            title_sha256=sha256(window.title.encode("utf-8")).hexdigest(),
        )

    def focus(self, identity: WindowIdentity) -> None:
        wrapper = self._verified_wrapper(identity)
        wrapper.set_focus()
        if ctypes.windll.user32.GetForegroundWindow() != identity.handle:
            raise DesktopAdapterError("target_window_focus_failed")

    def element_name(self, handle: int, action: PlannedAction) -> str:
        if action.action in {ActionType.WAIT, ActionType.HOTKEY}:
            return ""
        if action.coordinates is not None:
            if action.action not in {ActionType.CLICK, ActionType.DOUBLE_CLICK}:
                return ""
            x, y = action.coordinates
            matches = []
            for item in self._wrapper(handle).descendants():
                info = item.element_info
                if not info.enabled or not info.visible:
                    continue
                rect = item.rectangle()
                if rect.left <= x < rect.right and rect.top <= y < rect.bottom:
                    name = str(info.name or info.automation_id or info.control_type or "")
                    if name:
                        area = max(1, (rect.right - rect.left) * (rect.bottom - rect.top))
                        matches.append((area, name))
            if not matches:
                raise DesktopAdapterError("coordinate_target_not_accessible")
            return min(matches, key=lambda match: match[0])[1]
        element = self._resolve_element(self._wrapper(handle), action)
        return str(element.element_info.name or "")

    def perform(
        self,
        identity: WindowIdentity,
        action: PlannedAction,
        *,
        observed_bounds: WindowBounds,
        observed_dpi: int,
    ) -> None:
        wrapper = self._verified_wrapper(identity)
        if ctypes.windll.user32.GetForegroundWindow() != identity.handle:
            raise DesktopAdapterError("foreground_window_changed")

        if action.action == ActionType.WAIT:
            time.sleep(action.wait_seconds)
            return

        if action.coordinates is not None:
            self._validate_coordinates(action, observed_bounds, observed_dpi)
            point = action.coordinates
            if action.action == ActionType.MOVE:
                self.mouse.move(coords=point)
            elif action.action == ActionType.SCROLL:
                self.mouse.scroll(coords=point, wheel_dist=action.scroll_delta)
            elif action.action == ActionType.CLICK:
                self.mouse.click(button="left", coords=point)
            elif action.action == ActionType.DOUBLE_CLICK:
                self.mouse.double_click(button="left", coords=point)
            else:
                raise DesktopAdapterError("coordinates_not_allowed_for_action")
            return

        if action.action == ActionType.HOTKEY:
            self._send_hotkey(action.key_combo or "")
            return

        element = self._resolve_element(wrapper, action)
        if action.action in {ActionType.CLICK, ActionType.DOUBLE_CLICK}:
            if action.action == ActionType.CLICK:
                element.click_input()
            else:
                element.double_click_input()
            return
        if action.action in {ActionType.TYPE_TEXT, ActionType.SELECT_OPTION}:
            control_type = str(element.element_info.control_type or "")
            if action.action == ActionType.SELECT_OPTION:
                if control_type != "ComboBox":
                    raise DesktopAdapterError("option_target_is_not_a_combobox")
                try:
                    element.click_input()
                    deadline = time.monotonic() + 2
                    options = []
                    while time.monotonic() < deadline:
                        options = [
                            item
                            for item in wrapper.descendants()
                            if str(item.element_info.control_type or "") == "ListItem"
                            and str(item.element_info.name or "") == (action.text or "")
                            and item.element_info.enabled
                            and item.element_info.visible
                        ]
                        if options:
                            break
                        time.sleep(0.05)
                    if len(options) != 1:
                        raise DesktopAdapterError("select_option_not_found_or_ambiguous")
                    options[0].click_input()
                except DesktopAdapterError:
                    raise
                except (AttributeError, IndexError, OSError, RuntimeError, ValueError) as exc:
                    raise DesktopAdapterError("select_option_failed") from exc
                return
            if control_type != "Edit":
                raise DesktopAdapterError("text_target_is_not_editable")
            element.click_input()
            self.keyboard.send_keys("^a")
            self._send_unicode_text(action.text or "")
            return
        if action.action in {ActionType.MOVE, ActionType.SCROLL}:
            rect = element.rectangle()
            center = ((rect.left + rect.right) // 2, (rect.top + rect.bottom) // 2)
            if action.action == ActionType.MOVE:
                self.mouse.move(coords=center)
            else:
                self.mouse.scroll(coords=center, wheel_dist=action.scroll_delta)
            return
        raise DesktopAdapterError("unsupported_action")

    def read_element_value(self, handle: int, action: PlannedAction) -> str:
        element = self._resolve_element(self._wrapper(handle), action)
        if action.action == ActionType.SELECT_OPTION:
            try:
                return str(element.selected_text() or "")
            except (AttributeError, OSError, RuntimeError) as exc:
                raise DesktopAdapterError("selected_option_unavailable") from exc
        try:
            return str(element.get_value())
        except (AttributeError, OSError, RuntimeError) as exc:
            raise DesktopAdapterError("element_value_unavailable") from exc

    def element_exists(self, handle: int, automation_id: str) -> bool:
        wrapper = self._wrapper(handle)
        matches = [
            item
            for item in wrapper.descendants()
            if str(item.element_info.automation_id or "") == automation_id
        ]
        return len(matches) == 1

    def _wrapper(self, handle: int) -> Any:
        spec = self._desktop_factory(backend="uia").window(handle=handle)
        if not spec.exists(timeout=0.2):
            raise DesktopAdapterError("target_window_not_found")
        return spec.wrapper_object()

    def _verified_wrapper(self, identity: WindowIdentity) -> Any:
        wrapper = self._wrapper(identity.handle)
        current = self._window_info(wrapper)
        if (
            current.process_id != identity.process_id
            or sha256(current.title.encode("utf-8")).hexdigest() != identity.title_sha256
        ):
            raise DesktopAdapterError("target_window_identity_changed")
        return wrapper

    def _window_info(self, wrapper: Any) -> WindowInfo:
        rect = wrapper.rectangle()
        handle = int(wrapper.handle)
        dpi = int(ctypes.windll.user32.GetDpiForWindow(handle))
        return WindowInfo(
            handle=handle,
            process_id=int(wrapper.process_id()),
            title=str(wrapper.window_text()),
            bounds=WindowBounds(left=rect.left, top=rect.top, right=rect.right, bottom=rect.bottom),
            dpi=dpi,
        )

    def _element_infos(self, wrapper: Any) -> list[ElementInfo]:
        result: list[ElementInfo] = []
        for item in wrapper.descendants()[:300]:
            info = item.element_info
            rect = item.rectangle()
            result.append(
                ElementInfo(
                    automation_id=str(info.automation_id or ""),
                    name=str(info.name or "")[:300],
                    control_type=str(info.control_type or ""),
                    bounds=WindowBounds(
                        left=rect.left,
                        top=rect.top,
                        right=rect.right,
                        bottom=rect.bottom,
                    ),
                    enabled=bool(info.enabled),
                    offscreen=not bool(info.visible),
                )
            )
        return result

    def _display_infos(self) -> list[DisplayInfo]:
        displays: list[DisplayInfo] = []
        for monitor, _, _ in self.win32api.EnumDisplayMonitors():
            info = self.win32api.GetMonitorInfo(monitor)
            left, top, right, bottom = info["Monitor"]
            displays.append(
                DisplayInfo(
                    device=str(info["Device"]),
                    bounds=WindowBounds(left=left, top=top, right=right, bottom=bottom),
                    primary=bool(info["Flags"] & 1),
                )
            )
        return displays

    @staticmethod
    def _resolve_element(wrapper: Any, action: PlannedAction) -> Any:
        matches = []
        for item in wrapper.descendants():
            info = item.element_info
            if action.automation_id and str(info.automation_id or "") != action.automation_id:
                continue
            if action.element_name and str(info.name or "") != action.element_name:
                continue
            if action.control_type and str(info.control_type or "") != action.control_type:
                continue
            matches.append(item)
        if len(matches) != 1:
            code = "target_element_not_found" if not matches else "target_element_ambiguous"
            raise DesktopAdapterError(code)
        return matches[0]

    def _validate_coordinates(
        self,
        action: PlannedAction,
        observed_bounds: WindowBounds,
        observed_dpi: int,
    ) -> None:
        if (
            action.expected_window_bounds != observed_bounds
            or action.expected_window_dpi != observed_dpi
        ):
            raise DesktopAdapterError("stale_coordinates")
        x, y = action.coordinates or (0, 0)
        if not (
            observed_bounds.left <= x < observed_bounds.right
            and observed_bounds.top <= y < observed_bounds.bottom
        ):
            raise DesktopAdapterError("coordinates_outside_target_window")
        if not any(
            display.bounds.left <= x < display.bounds.right
            and display.bounds.top <= y < display.bounds.bottom
            for display in self._display_infos()
        ):
            raise DesktopAdapterError("coordinates_outside_display")

    @staticmethod
    def _send_unicode_text(text: str) -> None:
        class KEYBDINPUT(ctypes.Structure):
            _fields_ = [
                ("wVk", wintypes.WORD),
                ("wScan", wintypes.WORD),
                ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.c_size_t),
            ]

        class MOUSEINPUT(ctypes.Structure):
            _fields_ = [
                ("dx", wintypes.LONG),
                ("dy", wintypes.LONG),
                ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.c_size_t),
            ]

        class HARDWAREINPUT(ctypes.Structure):
            _fields_ = [
                ("uMsg", wintypes.DWORD),
                ("wParamL", wintypes.WORD),
                ("wParamH", wintypes.WORD),
            ]

        class INPUTUNION(ctypes.Union):
            _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]

        class INPUT(ctypes.Structure):
            _fields_ = [("type", wintypes.DWORD), ("union", INPUTUNION)]

        inputs: list[INPUT] = []
        for character in text:
            scan = ord(character)
            inputs.append(INPUT(1, INPUTUNION(ki=KEYBDINPUT(0, scan, 0x0004, 0, 0))))
            inputs.append(INPUT(1, INPUTUNION(ki=KEYBDINPUT(0, scan, 0x0004 | 0x0002, 0, 0))))
        if not inputs:
            return
        buffer = (INPUT * len(inputs))(*inputs)
        user32 = ctypes.windll.user32
        user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
        user32.SendInput.restype = wintypes.UINT
        sent = user32.SendInput(len(inputs), buffer, ctypes.sizeof(INPUT))
        if sent != len(inputs):
            raise DesktopAdapterError("keyboard_input_failed", uncertain=sent > 0)

    def _send_hotkey(self, combo: str) -> None:
        allowed = {
            "CTRL+A": "^a",
            "CTRL+Z": "^z",
            "SHIFT+TAB": "+{TAB}",
            "TAB": "{TAB}",
            "ENTER": "{ENTER}",
            "ESC": "{ESC}",
            "ALT+LEFT": "%{LEFT}",
        }
        sequence = allowed.get(combo.upper())
        if sequence is None:
            raise DesktopAdapterError("hotkey_not_allowed")
        self.keyboard.send_keys(sequence)
