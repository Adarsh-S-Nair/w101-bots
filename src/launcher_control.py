"""Small, line-oriented control channel for a bot started by the desktop app."""
import _thread
import os
import sys
import threading

LOGIN_PROMPT = "[W101:CONFIRM_LOGIN]"
CAPTCHA_PROMPT = "[W101:CAPTCHA]"


class DesktopControl:
    def __init__(self):
        self.waiting = threading.Event()
        self.confirmed = threading.Event()

    def start(self):
        if not sys.stdin or sys.stdin.isatty():
            raise RuntimeError("Start desktop mode from the launcher")
        threading.Thread(target=self._listen, daemon=True).start()

    def _listen(self):
        # Use a private stream so a blocked reader cannot lock stdin at shutdown.
        with os.fdopen(os.dup(sys.stdin.fileno()), "rb", buffering=0) as commands:
            for command in commands:
                if command.strip() == b"STOP":
                    break
                if command.strip() == b"READY" and self.waiting.is_set():
                    self.confirmed.set()
        # Also stop if the launcher closes. Let the bot release keys and record
        # interrupted runs through its normal KeyboardInterrupt/finally handlers.
        _thread.interrupt_main()

    def notify_captcha(self):
        print(CAPTCHA_PROMPT, flush=True)

    def confirm_login(self):
        self.confirmed.clear()
        self.waiting.set()
        try:
            print(LOGIN_PROMPT, flush=True)
            while not self.confirmed.wait(0.1):
                pass  # Allow the main thread to process a stop request.
            return True
        finally:
            self.waiting.clear()
