"""Watch the visible Backpack without opening it or selecting items."""
from zlib import crc32

from PySide6.QtCore import QObject, Signal

from src.utils.backpack import FRAME_SHAPE, read_count, visible_counter


class BackpackMonitor(QObject):
    changed = Signal()

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.reset()

    @property
    def enabled(self):
        return self.window.energy.enabled or self.window.pets.library.watch.enabled

    def reset(self, status=None):
        self.pending = None
        self.confirmed = None

    def sample(self, frame):
        if (frame.height, frame.width, 3) != FRAME_SHAPE:
            return None
        field = visible_counter(frame)
        if field is None:
            return None, None
        # Only skip OCR for a counter already verified during this visit.
        signature = crc32(field)
        if signature == self.confirmed:
            return signature, None
        bag = read_count(field)
        return (signature, bag) if frame.current() else (None, None)

    def receive(self, result, stamp):
        if result is None:
            self.reset()
            return 5.0
        signature, bag = result
        if signature is None:
            self.reset()
            return .75
        if signature == self.confirmed:
            return .45
        self.confirmed = None
        if bag is None:
            self.pending = None
            return .75
        if self.pending != bag:
            self.pending = bag
            return .15

        w = self.window
        alert = bag.alert(w.energy.backpack)
        w.energy.record_backpack(bag, stamp)
        self.pending = None
        self.confirmed = signature
        if w.desktop:
            w.desktop.bridge.publish()
        if alert and w.companion:
            w.companion.notify(alert)
        return .45

    def failed(self, error):
        self.reset()
        return 3.0
