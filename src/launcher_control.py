"""Small, line-oriented control channel for a bot started by the desktop app."""
import _thread
import os
import sys
import threading

LOGIN_PROMPT = "[W101:CONFIRM_LOGIN]"
CAPTCHA_PROMPT = "[W101:CAPTCHA]"
REWARD_PROMPT = "[W101:CONFIRM_REWARD]"
SAVE_EXIT_PROMPT = "[W101:SAVE_EXIT]"


class DesktopControl:
    def __init__(self):
        self.waiting = threading.Event()
        self.confirmed = threading.Event()
        self.reward_number = 0
        self.pending_reward = None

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
                pending = self.pending_reward
                if pending and command.strip() == pending[0]:
                    pending[1].set()
        # Also stop if the launcher closes. Let the bot release keys and record
        # interrupted runs through its normal KeyboardInterrupt/finally handlers.
        _thread.interrupt_main()

    def notify_captcha(self):
        print(CAPTCHA_PROMPT, flush=True)

    def confirm_reward(self, visible):
        """Keep checking Chrome while the user handles a delayed reward."""
        self.reward_number += 1
        collected = threading.Event()
        # A late click for a screen that just cleared cannot accept the next quiz.
        self.pending_reward = (f"COLLECTED {self.reward_number}".encode(), collected)
        try:
            print(REWARD_PROMPT, self.reward_number, flush=True)
            while not collected.wait(0.5):
                if visible():
                    return "screen"
            return "manual"
        finally:
            self.pending_reward = None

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
