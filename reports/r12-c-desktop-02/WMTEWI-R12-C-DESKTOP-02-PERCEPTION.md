# WMTEWI R12-C Desktop 02 — Perception

## Verified perception path

- `/desktop-agent/health` reported `screen_perception: uia_structured_only`.
- The window list provides title, process ID, HWND, bounds, and DPI. The observation path captures UI Automation elements and associates them with window geometry.
- A local screenshot preview is displayed to the user. It is not supplied to the Qwen planner.
- Qwen planning uses the structured UIA tree; OCR is not used or described as full visual understanding.

## Image-input probe

Sent a synthetic 1×1 PNG and a short color-identification prompt directly to the existing loopback Qwen endpoint. The call returned HTTP 500 and the sanitized response classifier identified image input as unsupported. No real screenshot was uploaded and no external Provider was contacted.

**Conclusion:** image-input capability is not available in the current deployed interface. `IMAGE_INPUT_CAPABILITY_VERIFIED=PASS` means the unsupported boundary was tested; visual understanding itself is **NOT_SUPPORTED**. Keep the system explicitly UIA/text-only and do not claim screenshot understanding.

## Privacy

Window titles, screenshots, and UI text remain local by default. The model receives UIA structure only through the loopback endpoint. No screenshot payload or credentials were placed in repository evidence.
