"""On-demand, read-only equipment scan and a single local, reviewed snapshot."""
import json

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QLabel

from src.activity_timeline import record_task
from src.run_diagnostics import capture_failure


def _item_name(text):
    words = text.title().replace("'S", "'s").split()
    return " ".join(w.lower() if i and w in ("Of", "The", "And", "For") else w
                    for i, w in enumerate(words))


def _valid(rows):
    def label(value):
        return isinstance(value, str) and 0 < len(value.strip()) <= 80 and value.isprintable()

    return (isinstance(rows, list) and 1 <= len(rows) <= 9
            and all(isinstance(row, dict) and label(row.get("name"))
                    and isinstance(row.get("items"), list) and len(row["items"]) == 9
                    and all(map(label, row["items"])) for row in rows))


class GearPanel(QLabel):
    """The native fallback displays the last scan. The desktop handles review."""
    changed = Signal()
    notice = Signal(str, str, str, int)
    cleared = Signal()
    scan_started = Signal()
    scan_failed = Signal()

    def __init__(self, path):
        super().__init__()
        self.setTextFormat(Qt.PlainText)
        self.setMinimumHeight(225)
        self.path = path
        self.saved = dict(sets=[], equipped=0, stamp=0)
        self.draft = None
        self.enabled = False
        self.error = self.prompt = ""
        self.last_notice = None
        self.timer = QTimer(self, singleShot=True, interval=90000)
        self.timer.timeout.connect(lambda: self._stop("Scan timed out. Hover each set until it’s read."))
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if (not isinstance(data, dict) or not _valid(data.get("sets"))
                    or type(data.get("equipped")) is not int or not 0 <= data["equipped"] <= len(data["sets"])
                    or type(data.get("stamp")) is not int):
                raise ValueError()
            self.saved = data
        except FileNotFoundError:
            pass
        except (ValueError, OSError):
            self.error = "Couldn’t read the saved sets. Saving a scan will replace the local copy."
        self._summary()

    def _summary(self):
        rows = [f"Ctrl + {i}    {row['name']}" + ("    · Equipped at scan" if i == self.saved["equipped"] else "")
                for i, row in enumerate(self.saved["sets"], 1)]
        self.setText("\n".join(rows) or "Open the desktop launcher to scan equipment sets.")

    def snapshot(self):
        source = self.draft or (dict(sets=[]) if self.enabled else self.saved)
        return dict(source, scanning=self.enabled, error=self.error,
                    review=bool(self.draft and not self.enabled), prompt=self.prompt)

    def start(self):
        monitor = getattr(self.window(), "wizards", None)
        if self.enabled or self.draft or (monitor and monitor.blocker):
            return
        self.enabled = True
        self.scan_started.emit()
        self.error = self.prompt = ""
        self.last_notice = None
        self.timer.start()
        self.changed.emit()

    def cancel(self):
        if self.enabled:
            self._stop("")

    def _stop(self, error):
        self.enabled = False
        self.timer.stop()
        self.draft = None
        self.error = error
        self.cleared.emit()
        self.changed.emit()
        if error:
            capture_failure(self.path.parent, "gear")
            self.scan_failed.emit()
            record_task(self.path.parent, "Gear", "Gear scan", "Failed", error)
            self.notice.emit("Gear scan stopped", error, "warning", 5000)

    def reset(self, status="checking"):
        self.last_notice = None

    @staticmethod
    def sample(frame):
        from src.utils.gear_reader import observe_equipment
        return observe_equipment(frame)

    def _guide(self, message, count=0):
        if self.last_notice != (message, count):
            self.last_notice = message, count
            self.prompt = message
            title = "Scanning gear"
            if self.draft:
                title += f" · {count}/{len(self.draft['sets'])}"
            self.notice.emit(title, message, "active", 0)

    def receive(self, page, stamp):
        if not self.enabled:
            return 1
        if page is None:
            self._guide("Open Backpack → Equipment Sets and keep the list visible.")
            return .5
        if not page.names:
            self._stop("No equipment sets found. Your saved scan is unchanged.")
            return 1
        if self.draft is None:
            self.draft = dict(sets=[dict(name=name.title(), items=[]) for name in page.names],
                              equipped=page.equipped, stamp=stamp)
        rows = self.draft["sets"]
        if (page.names != tuple(row["name"].upper() for row in rows)
                or page.equipped != self.draft["equipped"]):
            self._stop("The set list or equipped gear changed. Please scan again.")
            return 1
        if page.hover and len(page.items) == 9:
            rows[page.hover-1]["items"] = [_item_name(item) for item in page.items]
        pending = [row for row in rows if not row["items"]]
        if pending:
            target = pending[0]["name"]
            if page.hover and not page.items and not rows[page.hover-1]["items"]:
                message = "Keep the pointer still until all nine items and the shortcut are visible."
            else:
                message = f"Hover over {target} until its items are read."
            self._guide(message, len(rows)-len(pending))
        else:
            self.enabled = False
            self.timer.stop()
            self.draft["stamp"] = stamp
            self.notice.emit("Gear scan complete", "Press Shift + Tab to review your sets.", "success", 5000)
        return .25

    def failed(self, error):
        self._stop("Couldn’t read equipment. Check the game window and Tesseract.")
        return 1

    def discard(self):
        if not self.enabled:
            self.draft = None
            self.error = ""

    def save(self, rows):
        if self.enabled or not self.draft or not _valid(rows) or len(rows) != len(self.draft["sets"]):
            return
        data = dict(self.draft, sets=[dict(name=row["name"].strip(),
                                         items=[v.strip() for v in row["items"]]) for row in rows])
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_suffix(".tmp")
            temp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
            temp.replace(self.path)
        except OSError:
            self.error = "Couldn’t save these sets. Your previous scan is unchanged."
            return
        self.saved = data
        record_task(self.path.parent, "Gear", "Gear scan", "Done", f"{len(rows)} equipment sets saved")
        self.discard()
        self._summary()
