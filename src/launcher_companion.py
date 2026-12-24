"""PC-only pairing and lifetime management for the mobile web app."""
import json
import os
from pathlib import Path
import re
import threading
import time

from PySide6.QtCore import QObject, QProcess, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QImage, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from src.companion_api import Pairing, PhoneAPI
from src.companion_controls import Controls
from src.launcher_widgets import button


def _qr(url):
    import qrcode
    code = qrcode.QRCode(border=4)
    code.add_data(url)
    matrix = code.get_matrix()
    size = len(matrix)
    pixels = bytes(0 if cell else 255 for row in matrix for cell in row)
    image = QImage(pixels, size, size, size, QImage.Format_Grayscale8)
    return QPixmap.fromImage(image.scaled(size*4, size*4))


class PhonePanel(QWidget):
    def __init__(self):
        super().__init__()
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        self.status = QLabel(wordWrap=True, objectName="caption", textFormat=Qt.PlainText)
        box.addWidget(self.status)
        self.address = QLabel(objectName="muted", wordWrap=True, textFormat=Qt.PlainText)
        self.address.setTextInteractionFlags(Qt.TextSelectableByMouse)
        box.addWidget(self.address)
        body = QHBoxLayout()
        self.image = QLabel()
        body.addWidget(self.image)
        lines = QVBoxLayout()
        self.help = QLabel(wordWrap=True, objectName="muted")
        self.pin = QLabel(objectName="heading")
        lines.addWidget(self.help)
        lines.addWidget(self.pin)
        body.addLayout(lines, 1)
        box.addLayout(body)
        box.addStretch()
        row = QHBoxLayout()
        self.disable = button("removeAccount", "Turn off & unpair", self.disable_phone)
        self.enable = button("confirm", "Enable", self.setup)
        self.enable.setFixedHeight(36)
        row.addWidget(self.disable)
        row.addStretch()
        row.addWidget(self.enable)
        box.addLayout(row)
        self.timer = QTimer(self, interval=500)
        self.timer.timeout.connect(self.refresh)
        self.last_url = None

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()
        self.timer.start()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def setup(self):
        link = self.window().companion
        if link.ready:
            link.controls.pairing.issue()
        elif link.approval:
            QDesktopServices.openUrl(QUrl(link.approval))
            if not link.process:
                link.approval = ""
                link.status = "After approving Funnel in your browser, choose Enable again."
        else:
            link.start()
        self.refresh()

    def disable_phone(self):
        self.window().companion.disable()
        self.refresh()

    def refresh(self):
        link = self.window().companion
        pairing = link.controls.pairing if link.ready else None
        self.status.setText(link.status)
        self.address.setText(pairing.origin if pairing else "")
        self.disable.setVisible(bool(link.process or link.marker.exists() or link.store.exists()))
        self.enable.setEnabled(bool(pairing or link.approval or not link.process))
        self.enable.setText("Pair phone" if pairing else "Allow HTTPS" if link.approval else
                            "Try again" if link.login_needed else "Enable")
        self.pin.clear()
        url = ""
        if pairing:
            remaining = int(pairing.expires - time.monotonic())
            if pairing.code and remaining > 0 and pairing.tries:
                url = pairing.origin + "/#pair=" + pairing.code
                self.help.setText(f"Scan with your phone camera or enter this one-time code. "
                                  f"Expires in {remaining//60}:{remaining%60:02}. Pairing replaces the previous phone.")
                self.pin.setText(pairing.code[:5] + " " + pairing.code[5:])
                self.enable.setText("New code")
            else:
                paired = pairing.data.get("until", 0) > time.time()
                self.help.setText(("One browser paired. " if paired else "Ready to pair. ") +
                                  "Choose Pair phone for a five-minute code. Close Settings to run bots. "
                                  "Keep the launcher running and Windows awake and unlocked for game controls.")
        else:
            self.help.setText("Sign into Tailscale on this PC only. Enable publishes an HTTPS pairing page "
                              "through Tailscale Funnel. The address is public. Only your paired browser can "
                              "see activity, view Wizard101 or run bots. Access resumes with the launcher.")
        if url != self.last_url:
            self.last_url = url
            self.image.clear()
            if url:
                self.image.setPixmap(_qr(url))
        self.image.setVisible(bool(url))


class Companion(QObject):
    """Own only our foreground Funnel process. Never reset another Serve config."""
    def __init__(self, window, folder):
        super().__init__(window)
        self.controls = Controls(window, folder)
        self.marker = folder / "companion.enabled"
        self.store = folder / "companion.dat"
        self.exe = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Tailscale/tailscale.exe"
        self.process = self.server = self.api = None
        self.approval = ""
        self.ready = self.login_needed = False
        self.status = "Wizard Companion is off"
        self.buffer = ""
        self.last_due = None
        self.timer = QTimer(self, interval=5000)
        self.timer.timeout.connect(self.check_due)
        if self.marker.exists():
            QTimer.singleShot(0, self.start)

    def check_due(self):
        plan = self.controls.w.schedule
        if plan.due and plan.due != self.last_due and 0 <= plan.due - time.time() <= 300:
            self.last_due = plan.due
            self.notify("Garden visit due in five minutes.")

    def notify(self, text):
        self.controls.refresh_at = 0
        self.controls.ticket = None
        if self.ready and self.controls.pairing:
            self.controls.pairing.notify(text)

    def start(self):
        if self.process or self.server:
            return
        self.login_needed = False
        if not self.exe.exists():
            self.status = "Install Tailscale for Windows and sign in first."
            return
        self.status = "Checking the PC connection…"
        self._run(["status", "--json"], self._identity)

    def _run(self, args, callback=None):
        process = self.process = QProcess(self)
        process.setProcessChannelMode(QProcess.MergedChannels)
        self.buffer = ""

        def output():
            if self.process is not process:
                return
            self.buffer += bytes(process.readAllStandardOutput()).decode("utf-8", "replace")
            if not callback:
                match = re.search(r"https://login\.tailscale\.com/[a-zA-Z0-9/?&=_.%~-]+", self.buffer)
                if match and not self.ready:
                    self.approval = match[0]
                    self.status = "Tailscale needs approval. Allow Funnel for this PC."
                if self.controls.pairing.origin in self.buffer and not self.ready:
                    self.connected()

        def finished(code):
            if self.process is not process:
                return
            output()
            self.process = None
            process.deleteLater()
            if callback and code == 0:
                try:
                    callback(json.loads(self.buffer))
                    return
                except (ValueError, KeyError, TypeError, AttributeError):
                    pass
            approval = self.approval
            self.stop()
            if approval:
                self.approval = approval
                return
            self.status = "Tailscale stopped. Check sign-in and Funnel permissions, then try again."

        process.readyReadStandardOutput.connect(output)
        process.finished.connect(lambda code, _: finished(code))
        process.errorOccurred.connect(lambda err: finished(1) if err == QProcess.FailedToStart else None)
        process.start(str(self.exe), args)

    def _identity(self, info):
        host = info["Self"].get("DNSName", "").rstrip(".").lower() if info.get("Self") else ""
        if info.get("BackendState") != "Running" or not host:
            self.status = "Sign in to Tailscale from the Windows system tray, then try again."
            self.login_needed = True
            return
        if not re.fullmatch(r"[a-z0-9.-]+\.ts\.net", host):
            self.status = "No supported Tailscale HTTPS name on this PC."
            return
        self._run(["serve", "status", "--json"], lambda config: self._serve(host, config))

    def _serve(self, host, config):
        # Some CLI versions return JSON null for a machine with no Serve config.
        if config is None:
            config = {}
        if not isinstance(config, dict) or any(config.get(field) for field in (
                "TCP", "Web", "Foreground", "AllowFunnel")):
            self.status = "An existing Tailscale service is active. Its settings were left alone."
            return
        try:
            import qrcode  # Check pairing support before starting the phone server.
            import pywebpush
            from waitress import create_server
            pairing = Pairing(self.store, "https://" + host)
            self.api = PhoneAPI(pairing, self.controls.dispatch)
            self.server = create_server(self.api, host="127.0.0.1", port=0, threads=4,
                                        max_request_body_size=8192, max_request_header_size=16384,
                                        channel_timeout=20, asyncore_loop_timeout=1)
        except ImportError:
            self.status = "Install the updated launcher requirements first."
            return
        except Exception:
            self.status = "Couldn’t load the phone bundle or saved pairing. Rebuild the app or unpair."
            return
        self.controls.pairing = pairing
        threading.Thread(target=self.server.run, daemon=True).start()
        self.status = "Starting the HTTPS connection…"
        self._run(["funnel", "--https=443", f"http://127.0.0.1:{self.server.effective_port}"])

    def connected(self):
        try:
            self.marker.touch()
        except OSError:
            self.status = "Couldn’t save the Companion setting."
            self.stop()
            return
        self.ready = True
        self.approval = ""
        self.status = "Wizard Companion is online"
        self.timer.start()
        pairing = self.controls.pairing
        if not pairing.data and self.controls.w.account.phone.isVisible():
            pairing.issue()

    def stop(self):
        self.ready = False
        self.approval = ""
        self.timer.stop()
        self.controls.pairing = None
        if self.api:
            self.api.active = False
            self.api = None
        if self.process:
            process, self.process = self.process, None
            process.kill()
            process.waitForFinished(1500)
            process.deleteLater()
        if self.server:
            server, self.server = self.server, None
            server.close()
            threading.Thread(target=server.task_dispatcher.shutdown, daemon=True).start()

    def disable(self):
        pairing = self.controls.pairing
        self.stop()
        try:
            self.marker.unlink(missing_ok=True)
            if pairing:
                pairing.revoke()
            else:
                self.store.unlink(missing_ok=True)
            self.status = "Wizard Companion is off"
        except OSError:
            self.status = "Stopped. Unpair failed. Check your local storage before restarting."
