import Foundation
import CoreGraphics
import ApplicationServices
import GameController

/// Native macOS global keyboard + game controller push-to-talk bridge.
/// Communicates with server.py via newline-delimited JSON on stdin/stdout.
final class InputBridge {
    static let shared = InputBridge()

    var hotkey: String = "right_option"
    var controllerCombo: String = "l1_r1"

    private var eventTap: CFMachPort?
    private var accessibilityGranted: Bool = false
    private var keyboardPttActive: Bool = false
    private var controllerPttActive: Bool = false
    private var combinedPttActive: Bool = false

    private init() {}

    func emit(_ dict: [String: Any]) {
        guard let data = try? JSONSerialization.data(withJSONObject: dict),
              let str = String(data: data, encoding: .utf8) else {
            return
        }
        print(str)
        fflush(stdout)
    }

    func emitStatus(message: String? = nil) {
        let names = GCController.controllers().map { $0.vendorName ?? "Game Controller" }
        var payload: [String: Any] = [
            "type": "bridge_status",
            "accessibility": accessibilityGranted,
            "hotkey": hotkey,
            "controllerCombo": controllerCombo,
            "controllers": names,
        ]
        if let msg = message {
            payload["message"] = msg
        }
        emit(payload)
    }

    private func updatePttState(source: String) {
        let next = keyboardPttActive || controllerPttActive
        if next != combinedPttActive {
            combinedPttActive = next
            emit([
                "type": next ? "ptt_down" : "ptt_up",
                "source": source,
            ])
        }
    }

    // MARK: - Global Keyboard Tap (CoreGraphics)

    func startKeyboardTap() {
        accessibilityGranted = AXIsProcessTrusted()

        let mask: CGEventMask =
            (1 << CGEventType.keyDown.rawValue) |
            (1 << CGEventType.keyUp.rawValue) |
            (1 << CGEventType.flagsChanged.rawValue)

        let callback: CGEventTapCallBack = { _, type, event, _ in
            let bridge = InputBridge.shared
            if type == .tapDisabledByTimeout || type == .tapDisabledByUserInput {
                if let tap = bridge.eventTap {
                    CGEvent.tapEnable(tap: tap, enable: true)
                }
                return Unmanaged.passUnretained(event)
            }
            bridge.handleKeyEvent(type: type, event: event)
            return Unmanaged.passUnretained(event)
        }

        if let tap = CGEvent.tapCreate(
            tap: .cgSessionEventTap,
            place: .headInsertEventTap,
            options: .listenOnly,
            eventsOfInterest: mask,
            callback: callback,
            userInfo: nil
        ) {
            eventTap = tap
            accessibilityGranted = true
            let source = CFMachPortCreateRunLoopSource(kCFAllocatorDefault, tap, 0)
            CFRunLoopAddSource(CFRunLoopGetMain(), source, .commonModes)
            CGEvent.tapEnable(tap: tap, enable: true)
        } else {
            accessibilityGranted = false
        }
    }

    private func handleKeyEvent(type: CGEventType, event: CGEvent) {
        if hotkey == "none" {
            if keyboardPttActive {
                keyboardPttActive = false
                updatePttState(source: "keyboard")
            }
            return
        }

        let keyCode = event.getIntegerValueField(.keyboardEventKeycode)
        let flags = event.flags

        switch hotkey {
        case "right_option":
            // kVK_RightOption = 61
            if type == .flagsChanged && keyCode == 61 {
                keyboardPttActive = flags.contains(.maskAlternate)
                updatePttState(source: "hotkey")
            }

        case "right_command":
            // kVK_RightCommand = 54
            if type == .flagsChanged && keyCode == 54 {
                keyboardPttActive = flags.contains(.maskCommand)
                updatePttState(source: "hotkey")
            }

        case "option_space":
            // kVK_Space = 49
            if keyCode == 49 {
                if type == .keyDown && flags.contains(.maskAlternate) {
                    keyboardPttActive = true
                    updatePttState(source: "hotkey")
                } else if type == .keyUp && keyboardPttActive {
                    keyboardPttActive = false
                    updatePttState(source: "hotkey")
                }
            } else if type == .flagsChanged && keyboardPttActive && !flags.contains(.maskAlternate) {
                keyboardPttActive = false
                updatePttState(source: "hotkey")
            }

        case "ctrl_space":
            if keyCode == 49 {
                if type == .keyDown && flags.contains(.maskControl) {
                    keyboardPttActive = true
                    updatePttState(source: "hotkey")
                } else if type == .keyUp && keyboardPttActive {
                    keyboardPttActive = false
                    updatePttState(source: "hotkey")
                }
            } else if type == .flagsChanged && keyboardPttActive && !flags.contains(.maskControl) {
                keyboardPttActive = false
                updatePttState(source: "hotkey")
            }

        case "f13":
            // kVK_F13 = 105
            if keyCode == 105 {
                if type == .keyDown {
                    keyboardPttActive = true
                    updatePttState(source: "hotkey")
                } else if type == .keyUp {
                    keyboardPttActive = false
                    updatePttState(source: "hotkey")
                }
            }

        case "grave":
            // kVK_ANSI_Grave = 50
            if keyCode == 50 {
                if type == .keyDown {
                    keyboardPttActive = true
                    updatePttState(source: "hotkey")
                } else if type == .keyUp {
                    keyboardPttActive = false
                    updatePttState(source: "hotkey")
                }
            }

        default:
            break
        }
    }

    // MARK: - Native Game Controller Monitoring (Background-capable!)

    func startGameControllerMonitor() {
        if #available(macOS 11.3, *) {
            GCController.shouldMonitorBackgroundEvents = true
        }

        NotificationCenter.default.addObserver(
            forName: .GCControllerDidConnect,
            object: nil,
            queue: .main
        ) { [weak self] notification in
            if let controller = notification.object as? GCController {
                self?.attach(controller: controller)
            }
            self?.emitStatus()
        }

        NotificationCenter.default.addObserver(
            forName: .GCControllerDidDisconnect,
            object: nil,
            queue: .main
        ) { [weak self] _ in
            self?.controllerPttActive = false
            self?.updatePttState(source: "controller")
            self?.emitStatus()
        }

        for controller in GCController.controllers() {
            attach(controller: controller)
        }
        GCController.startWirelessControllerDiscovery(completionHandler: nil)
    }

    private func attach(controller: GCController) {
        guard let gp = controller.extendedGamepad else { return }
        gp.valueChangedHandler = { [weak self] gamepad, _ in
            self?.evaluateGamepad(gamepad)
        }
    }

    private func evaluateGamepad(_ gp: GCExtendedGamepad) {
        let pressed: Bool
        switch controllerCombo {
        case "y_b":
            pressed = gp.buttonY.isPressed && gp.buttonB.isPressed
        case "l1_r1":
            pressed = gp.leftShoulder.isPressed && gp.rightShoulder.isPressed
        case "l3_r3":
            let l3 = gp.leftThumbstickButton?.isPressed ?? false
            let r3 = gp.rightThumbstickButton?.isPressed ?? false
            pressed = l3 && r3
        case "l1_l3":
            let l3 = gp.leftThumbstickButton?.isPressed ?? false
            pressed = gp.leftShoulder.isPressed && l3
        case "share":
            let opt = gp.buttonOptions?.isPressed ?? false
            pressed = opt || gp.buttonMenu.isPressed
        default:
            pressed = false
        }

        if pressed != controllerPttActive {
            controllerPttActive = pressed
            updatePttState(source: "controller")
        }
    }

    // MARK: - Stdin Command Listener

    func startStdinListener() {
        DispatchQueue.global(qos: .utility).async {
            while let line = readLine(strippingNewline: true) {
                guard let data = line.data(using: .utf8),
                      let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else {
                    continue
                }
                DispatchQueue.main.async {
                    if let type = obj["type"] as? String, type == "config" {
                        if let hk = obj["hotkey"] as? String {
                            self.hotkey = hk
                            self.keyboardPttActive = false
                        }
                        if let cc = obj["controllerCombo"] as? String {
                            self.controllerCombo = cc
                            self.controllerPttActive = false
                        }
                        self.updatePttState(source: "config")
                        self.emitStatus()
                    }
                }
            }
            // Parent server closed stdin -> exit cleanly
            DispatchQueue.main.async {
                exit(0)
            }
        }
    }
}

let bridge = InputBridge.shared
bridge.startKeyboardTap()
bridge.startGameControllerMonitor()
bridge.startStdinListener()
bridge.emitStatus(message: "Native macOS input bridge ready")

RunLoop.main.run()
