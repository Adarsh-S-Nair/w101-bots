"""Pets collection and next-step guide. Interactive scans run in a separate process."""
from base64 import b64decode, b64encode
from dataclasses import asdict, replace
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
import time

from PySide6.QtCore import QBuffer, QIODevice, QProcess, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from src.launcher import ROOT
from src.activity_timeline import SNACKS, _rows, _stamp, archive_pet, record_task
from src.launcher_activity import timestamp
from src.launcher_pet_watch import PetMonitor
from src.launcher_theme import DARK
from src.launcher_widgets import button, pixmap
from src.pet_builds import ATTRIBUTES, bonuses, summary
from src.pet_collection import (AGES, RARITIES, Pet, assess, check_talent_reading, learned_talent,
                                load_collection, merge_collection, portrait_path, rank, rank_collection,
                                save_portrait)
from src.pet_strategy import HATCH_GOLD, egg_plan, recommend, search_body
from src.pet_family import Family
from src.pet_eggs import EARLY_HATCH_LIMIT, link_hatches, load_eggs, pending_eggs
from src.training_forecast import recent_gains, save_gains
from src.snack_balance import archive_training, save_inventory, snack_report
from src.utils.game_session import GameSession, detect_game


@lru_cache(maxsize=8)
def _portrait_thumbnail(path, modified):
    """Cache the small Home image across refreshes until the next scan."""
    image = QImage(str(path), "PNG")
    if image.isNull():
        return None
    thumb = image.scaled(64, 64, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    buffer = QBuffer()
    if buffer.open(QIODevice.WriteOnly) and thumb.save(buffer, "JPEG", 90):
        return "data:image/jpeg;base64," + b64encode(buffer.data()).decode()


@lru_cache(maxsize=4)
def portrait_frame(size):
    """One transparent brass rim shared by all square portraits."""
    rim = QPixmap(size * 2, size * 2)
    rim.setDevicePixelRatio(2)
    rim.fill(Qt.transparent)
    brass = QLinearGradient(0, 0, size * .45, size)
    for stop, color in ((0, "#ffdf8a"), (.26, "#b8792b"), (.48, "#ffda77"),
                        (.73, "#9f6028"), (1, "#edc06a")):
        brass.setColorAt(stop, QColor(color))
    with QPainter(rim) as painter:
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.fillRect(0, 0, size, size, QColor("#43263a"))
        painter.fillRect(1, 1, size - 2, size - 2, brass)
        painter.setCompositionMode(QPainter.CompositionMode_Clear)
        painter.fillRect(3, 3, size - 6, size - 6, Qt.transparent)
        painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
        painter.setPen(QPen(QColor("#492336"), 1.5))
        painter.drawRect(QRectF(3.25, 3.25, size - 6.5, size - 6.5))
        # Rotate a four-point star into each corner.
        star = QPainterPath()
        star.moveTo(6, 0)
        for x, y in ((7.6, 4.4), (12, 6), (7.6, 7.6), (6, 12),
                     (4.4, 7.6), (0, 6), (4.4, 4.4)):
            star.lineTo(x, y)
        star.closeSubpath()
        painter.setPen(QPen(QColor("#683919"), .8))
        painter.setBrush(brass)
        for _ in range(4):
            painter.drawPath(star)
            painter.fillRect(5, 5, 2, 2, QColor("#fff1bd"))
            painter.translate(size, 0)
            painter.rotate(90)
    return rim


class Portrait(QLabel):
    def __init__(self, path, size, *, square=False):
        super().__init__()
        self.setFixedSize(size, size)
        self.setAlignment(Qt.AlignCenter)
        self.square = square
        source = QPixmap(str(path)) if path else QPixmap()
        self.placeholder = source.isNull()
        if self.placeholder:
            return
        # Keep the portrait sharp on high-DPI displays.
        side = size * 2
        photo = QPixmap(side, side)
        photo.fill(Qt.transparent)
        with QPainter(photo) as painter:
            painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            if not square:
                clip = QPainterPath()
                clip.addEllipse(0, 0, side, side)
                painter.setClipPath(clip)
            painter.drawPixmap(photo.rect(), source)
        photo.setDevicePixelRatio(2)
        self.setPixmap(photo)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.square:
            with QPainter(self) as painter:
                painter.drawPixmap(0, 0, portrait_frame(self.width()))

    def recolor(self, colors):
        if self.placeholder:
            self.setPixmap(pixmap("familiar", colors["dim"], self.width() // 2))


TALENT_MARKS = (("success", "Match"), ("error", "Off goal"), ("track", "Open"))


class Dot(QLabel):
    def __init__(self, color):
        super().__init__()
        self.color = color
        self.setFixedSize(8, 8)

    def recolor(self, colors):
        self.setStyleSheet(f"background: {colors[self.color]}; border-radius: 4px;")


class TalentDots(QWidget):
    def __init__(self):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(5)
        self.dots = [Dot("track") for _ in range(5)]
        for dot in self.dots:
            row.addWidget(dot)

    def show_match(self, match):
        counts = (len(match.matches), len(match.outside), 5 - len(match.pet.talents))
        colors = [color for (color, _), n in zip(TALENT_MARKS, counts) for _ in range(n)]
        for dot, color in zip(self.dots, colors):
            dot.color = color
        description = f"{counts[0]} match · {counts[1]} off goal · {counts[2]} open"
        self.setToolTip(description)
        self.setAccessibleName(description)


def text(value, style="muted", wrap=False):
    field = QLabel(value, objectName=style, wordWrap=wrap)
    field.setTextFormat(Qt.PlainText)
    if wrap:
        field.setMaximumWidth(402)
    return field


def divider(box):
    rule = QFrame(objectName="divider")
    rule.setFixedHeight(1)
    box.addWidget(rule)


def pair(box, left, right, style="caption"):
    line = QHBoxLayout()
    line.addWidget(text(left, "muted"))
    line.addStretch()
    line.addWidget(text(right, style))
    box.addLayout(line)


def section(box, title, detail):
    box.addSpacing(5)
    box.addWidget(text(title, "overviewTitle", True))
    box.addWidget(text(detail, "muted", True))


def pending_feed(path, pet):
    """Recognize a recent paid skip interrupted before pressing Feed Pet."""
    rows = list(_rows(path))
    if not rows or rows[-1].get("event") != "finish" or rows[-1].get("level") != "error":
        return None
    for index in range(len(rows)-1, 0, -1):
        row = rows[index]
        if row.get("event") != "skip_clicked":
            continue
        if rows[index-1].get("message") != f"Skipping once for {pet.name} · {row.get('cost')} energy":
            return None
        try:
            paid = _stamp(row)
        except (KeyError, TypeError, ValueError, OSError, OverflowError):
            return None
        if not 0 <= time.time() - paid < 3600 or row.get("cost") != 2*(AGES[pet.age]+1):
            return None
        selection = None
        for step in rows[index+1:-1]:
            if step.get("event") == "error":
                continue
            message = str(step.get("message", ""))
            if step.get("event") != "step":
                return None
            if message.startswith("Mega snacks ") and " · Selecting " in message:
                selection = message
            elif not message.startswith("Rechecking the feeding screen"):
                return None  # Includes any attempt to click Feed Pet.
        if selection:
            return dict(paid=paid, selection=selection)
        # A count mismatch happens before even selecting a card. Preserve
        # the disputed count as a check on the next live read, never a guess.
        error = rows[-2]
        if error.get("event") == "error":
            mismatch = re.fullmatch(r"(.+) shows \d{1,3}, expected ([1-9]\d{0,2}) after the last feed\.",
                                    str(error.get("message", "")))
            if mismatch and mismatch[1] in SNACKS:
                return dict(paid=paid, selection={mismatch[1]: int(mismatch[2])})
            # No inventory baseline yet on the first round. An empty mapping
            # requires two matching live trays without inventing a saved count.
            if row.get("verified") == 0 and error.get("message") in (
                    "Couldn’t read the mega snack quantities.",
                    "The mega snack digits don’t match the count."):
                return dict(paid=paid, selection={})
        return None


class PetLibrary(QWidget):
    busy = Signal(bool)
    training_ready = Signal(object, object)
    skip_clicked = Signal(int, int)
    progress = Signal(str)
    guide_requested = Signal()
    detail_changed = Signal()

    def __init__(self, path):
        super().__init__()
        self.path = path
        self.report = path.with_name("pet-scan-latest.jsonl")
        self.pending = []
        self.result = None
        self.training = False
        self.check_target = None
        self.batch_limit = 0
        self.leveled_up = False
        self.exit_session = None
        self.train_result = None
        self.talent_check = False
        self.reveal_preview = ""
        self.searching = False
        self.following_level = False
        self.level_client = None
        self.handoff_session = None
        self.retry_used = False
        self.cooldown = None
        self.timer_path = path.with_name("pet-hatch-ready.txt")
        try:
            self.hatch_ready = int(self.timer_path.read_text(encoding="ascii"))
        except (OSError, ValueError):
            self.hatch_ready = 0
        self.hatch_pending = False
        self.saved_egg = None
        self.search_result = self.partners = self.search_id = None
        self.worker = self.goal = self.selected = None
        self.watch = PetMonitor(self)
        self.gallery_scroll = 0
        self.guide = False
        self.tree = False
        self.family_path = path.with_name("pet-family.json")
        self.family_error = self.hatch_error = ""
        try:
            self.family = Family.load(self.family_path)
        except (OSError, ValueError):
            self.family = Family()
            self.family_error = "Couldn’t read pet-family.json. The file is protected."
        self.error = ""
        try:
            self.pets = load_collection(path)
        except (OSError, ValueError):
            self.pets = []
            self.error = "Couldn’t read pet-collection.json. The saved file is protected."

        self.egg_target = None
        self.sync_hatches()
        self.talent_checks = {p.key for p in self.pets if self._check_path(p).exists()}
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(9)
        heading = QHBoxLayout()
        self.title = text("", "crop")
        self.title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.title.setFixedHeight(25)
        self.matches = TalentDots()
        heading.addWidget(self.title, 1)
        heading.addWidget(self.matches)
        box.addLayout(heading)
        self.view = QScrollArea()
        self.view.setFrameShape(QFrame.NoFrame)
        self.view.setWidgetResizable(True)
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        box.addWidget(self.view)
        self.note = text("", "tileNote", True)
        actions = QHBoxLayout()
        self.legend = QWidget()
        keys = QHBoxLayout(self.legend)
        keys.setContentsMargins(0, 0, 0, 0)
        keys.setSpacing(5)
        for color, label in TALENT_MARKS:
            keys.addWidget(Dot(color))
            keys.addWidget(text(label, "tileNote"))
            keys.addSpacing(7)
        self.primary = button("launch", "Scan collection", self.primary_action)
        self.primary.setFixedHeight(36)
        self.train = button("launch", "Train", lambda: self.cancel() if self.worker else
                            self.start(training_id=self.step["trainingId"]))
        self.train.setFixedHeight(36)
        self.train.setToolTip("Travel to Pet Pavilion and equip the Guide pet. Preview stops at level selection. F8 stops setup.")
        self.train.hide()
        self.partner = button("launch", "Find Partner", lambda: self.cancel() if self.worker else
                              self.start(partner_id=self.step["partnerId"]))
        self.partner.setFixedHeight(36)
        self.partner.hide()
        actions.addWidget(self.legend)
        actions.addWidget(self.note)
        actions.addStretch(1)
        actions.addWidget(self.primary)
        actions.addWidget(self.partner)
        actions.addWidget(self.train)
        self.actions = actions
        actions.addStretch(0)
        box.addLayout(actions)

    def primary_action(self):
        if self.worker:
            self.cancel()
        elif self.tree:
            self.parentWidget().switch("Guide")
        elif self.guide and not self.goal:
            self.parentWidget().switch("Goal")
        elif self.guide and not self.pets and not self.error:
            self.parentWidget().switch("Collection")
            self.start()
        elif self.guide and self.step.get("eggId"):
            self.start(egg_id=self.step["eggId"])
        elif self.guide and self.step.get("checkId"):
            self.start(check_id=self.step["checkId"])
        elif self.guide:
            pet = self.review
            self.list_pets()
            if pet:
                self.detail(pet)
        elif self.selected:
            self.guide_requested.emit()
        else:
            self.start()

    def recolor(self, colors):
        for mark in self.findChildren(Dot) + self.findChildren(Portrait):
            mark.recolor(colors)

    def message(self, value):
        self.note.setText(value)
        self.note.setVisible(bool(value))
        self.legend.setVisible(bool(not value and self.pets and self.goal and
                                    not self.selected and not self.guide and not self.tree))

    def list_pets(self):
        self.selected = None
        if self.guide:
            self.parentWidget().switch("Collection")
        else:
            self.render()

    def detail(self, pet):
        self.gallery_scroll = self.view.verticalScrollBar().value()
        self.selected = pet
        self.render()

    def render(self):
        content = QWidget(self.view.viewport())
        box = QVBoxLayout(content)
        detail = bool(self.selected and not self.guide)
        box.setContentsMargins(0, 0, 7 if detail else 0, 0)
        box.setSpacing(6)
        self.title.setVisible(detail)
        self.matches.setVisible(detail and self.goal is not None)
        height = min(504, self.screen().availableGeometry().height() - 230)
        self.view.setFixedHeight(438 if self.guide else height - (34 if detail else 0))
        self.actions.setStretch(self.actions.count() - 1, int(self.guide))
        self.primary.setEnabled(not self.error or self.guide)
        self.train.hide()
        self.partner.hide()
        self.primary.setText("Collection" if self.guide else "View guide" if detail else "Scan collection")
        self.primary.setToolTip("" if detail or self.guide else
                                "Opens Pets and selects Talents. Leave the keyboard and mouse free. F8 stops the scan.")
        self.message(self.error or (
            f"{self.result['title']} · {self.result['detail']}"
            if self.result and not detail and not self.guide else ""))
        if self.tree:
            self.primary.setText("View guide")
            self.primary.setToolTip("")
            self.message(self.family_error)
            records = self.family.project(self.goal)
            if not records:
                section(box, "No hatches yet", "Record a hatch in the desktop Family tree.")
            for h in reversed(records):
                kiosk = isinstance(h.second, str)
                second = self.family.kiosk[h.second] if kiosk else h.second
                section(box, h.child.name, f"{h.first.name} × {second.name}" +
                        (" (kiosk)" if kiosk else "") + f" · {h.day}")
            box.addStretch()
        elif self.guide:
            self._guide(box)
        elif detail:
            self._detail(box, self.selected)
            box.addStretch()
        elif self.pets:
            self._gallery(box)
            box.addStretch()
        else:
            self._step(box, "Scan your pets", "Enter the world with your wizard. The scanner opens Pets for you.")
        self.view.setWidget(content)
        if not self.guide and not detail:
            self.view.verticalScrollBar().setValue(self.gallery_scroll)
        self.recolor(getattr(self.window(), "colors", DARK))
        self.detail_changed.emit()

    def _gallery(self, box):
        grid = QGridLayout()
        grid.setContentsMargins(0, 4, 0, 4)
        grid.setHorizontalSpacing(4)
        grid.setVerticalSpacing(11)
        for col in range(3):
            grid.setColumnStretch(col, 1)
        entries = ([(r.pet, r) for r in rank_collection(self.pets, self.goal)] if self.goal
                   else [(pet, None) for pet in self.pets])
        for i, (pet, match) in enumerate(entries):
            tile = button("petTile", "", lambda checked, p=pet: self.detail(p))
            tile.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            tile.setFixedHeight(158)
            layout = QVBoxLayout(tile)
            layout.setContentsMargins(0, 0, 0, 3)
            layout.setSpacing(4)
            photo = Portrait(portrait_path(self.path, pet), 120, square=True)
            layout.addWidget(photo, 0, Qt.AlignCenter)
            name = text(pet.name, "petName")
            name.ensurePolished()
            name.setText(name.fontMetrics().elidedText(pet.name, Qt.ElideRight, 125))
            layout.addWidget(name, 0, Qt.AlignCenter)
            info = [pet.name, pet.body + " · " + pet.age]
            if match:
                marks = TalentDots()
                marks.show_match(match)
                layout.addWidget(marks, 0, Qt.AlignCenter)
                place = f"Rank {match.place}" if match.place else "Unranked"
                info.append(f"{place} · {marks.accessibleName()}")
            tile.setToolTip("\n".join(info))
            tile.setAccessibleName(". ".join(info))
            for child in tile.findChildren(QWidget):
                child.setAttribute(Qt.WA_TransparentForMouseEvents)
            grid.addWidget(tile, i // 3, i % 3)
        box.addLayout(grid)

    def _detail(self, box, pet):
        self.title.setText(pet.name)
        self.title.setToolTip(pet.name)
        entry = assess(pet, self.goal, include_jewel=True) if self.goal else None
        if entry:
            self.matches.show_match(entry)
        pair(box, pet.body, pet.age)
        pair(box, "Experience", pet.experience_label)
        pair(box, "Jewel", pet.socket)
        divider(box)
        pair(box, "Training", "Current / cap     ·     Goal")
        base = pet.base_caps()
        for i, key in enumerate(ATTRIBUTES):
            target = self.goal.caps[i] if self.goal else "—"
            pair(box, key, f"{pet.trained[i]} / {pet.caps[i]}      ·      {target}")
        divider(box)
        pair(box, "Full talent view" if pet.pool else "Manifested talents", f"{len(pet.talents)} of 5 revealed")
        goal_names = {v.casefold() for v in entry.matches} if entry else set()
        for i, item in enumerate(pet.pool or pet.talents):
            hidden = item in RARITIES
            status = "Hidden" if hidden else ("Matches" if item.casefold() in goal_names else "Outside goal")
            pair(box, f"{i+1:02}    {item}", status if self.goal or hidden else "Revealed",
                 "muted" if hidden else "petGood" if status == "Matches" else "petOffGoal" if self.goal else "caption")
        if not pet.pool:
            box.addWidget(text("Scan Full Talent View to see all ten slots.", "tileNote"))
        elif entry and entry.missing and len(pet.talents) < 5:
            self._pool(box, entry)
        if self.goal and base:
            section(box, "If the goal talents were trained at these caps",
                    summary(bonuses(base, self.goal.slots), pet.body))

    def _step(self, box, heading, detail, pets=(), backups=()):
        self.step = dict(heading=heading, detail=detail,
                         pets=[self.pets.index(pet) for pet in pets],
                         backups=[self.pets.index(r.pet) for r in backups])
        box.addStretch()
        images = QHBoxLayout()
        images.setSpacing(12)
        images.addStretch()
        if not pets:
            images.addWidget(Portrait(None, 96))
        for pet in pets:
            images.addWidget(Portrait(portrait_path(self.path, pet), 114 if len(pets) > 1 else 144))
        images.addStretch()
        box.addLayout(images)
        box.addSpacing(14)
        lines = [(heading, "statValue"), (detail, "plantCaption")]
        if backups:
            lines.append(("Keep as backups" if len(backups) > 1 else "Keep as a backup", "overviewTitle"))
            lines.extend((f"{r.pet.name} · {r.pet.age}", "plantCaption") for r in backups)
        for value, style in lines:
            field = text(value, style, True)
            field.setFixedWidth(345)
            field.setAlignment(Qt.AlignCenter)
            box.addWidget(field, 0, Qt.AlignHCenter)
            field.ensurePolished()
            field.setFixedHeight(field.heightForWidth(field.width()))
        box.addStretch()

    def _check_path(self, pet):
        key = sha256(repr(pet.key).encode()).hexdigest()[:24]
        return self.path.with_name(f"talent-{key}.pending")

    def confirm_talents(self, previous, pet):
        """Only a fresh, successfully merged Talents reading releases the hold."""
        if pet.key not in self.talent_checks or not pet.has_xp or not previous:
            return ""
        try:
            self._check_path(pet).unlink(missing_ok=True)
        except OSError:
            return ""
        self.talent_checks.remove(pet.key)
        learned = [name for name in pet.talents if name not in previous.talents]
        result = " + ".join(learned) if learned else pet.experience_label
        detail = f"{pet.name} · {pet.age} · {result}"
        record_task(self.path.parent, "Pets", "New talent" if learned else "Talents checked", "Done", detail)
        return detail

    def sync_hatches(self):
        if self.error or self.family_error:
            return
        try:
            updated = link_hatches(self.family, load_eggs(self.path.with_name("pet-eggs.json")), self.pets)
            if updated is not self.family:
                updated.save(self.family_path)
                self.family = updated
        except (OSError, ValueError):
            self.family_error = "Couldn’t link the saved egg. Check the egg inventory and family tree."

    def breeding_plan(self, *, project=None):
        goal = project or self.goal
        if not goal or self.family_error:
            return None
        try:
            current = egg_plan(load_eggs(self.path.with_name("pet-eggs.json")), self.pets, goal)
        except (OSError, ValueError):
            return None
        if current:
            if current.route == "train" and current.parent.pet.key in self.talent_checks:
                return replace(current, route="verify", target="")
            return current
        ranked = rank(self.pets, goal)
        members = self.family.members(goal)
        if members:
            # A hatch record proves lineage, not suitability. Include clean
            # matches from other lines, but don't adopt unrelated babies.
            ranked = [r for r in ranked if r.pet.key in members or
                      (r.same_body and r.matches and not r.outside)]
        plan = recommend(ranked, goal, None if project else self.selected,
                         donors=self.family.donors(goal), generations=self.family.generations(goal)) if ranked else None
        if plan and plan.parent and plan.parent.pet.key in self.talent_checks:
            return replace(plan, route="verify", target="")
        return plan

    def _training_id(self, plan):
        # Bind the rendered action to the specific goal, pet reading and destination age.
        return sha256(repr((self.goal, plan.parent.pet, plan.target)).encode()).hexdigest()

    def _check_id(self, plan, goal=None):
        if (not self.error and plan and plan.route == "verify" and plan.parent
                and plan.parent.pet.key in self.talent_checks):
            return sha256(repr(("check", goal or self.goal, plan.parent.pet)).encode()).hexdigest()

    def cooling_down(self):
        now = time.time()
        return now < self.hatch_ready < now + 7*86400

    def training_portrait(self, pet):
        if pet is None:
            return None
        path = portrait_path(self.path, pet)
        try:
            stat = path.stat()
            if 0 < stat.st_size < 512000:
                return _portrait_thumbnail(path, stat.st_mtime_ns)
        except OSError:
            return None

    def hatch_timer(self, rate):
        if self.cooling_down():
            # Use the Member / Standard regeneration setting for the dial scale.
            # The game slot reading always determines the actual deadline.
            return dict(ready=self.hatch_ready, hours=12 if rate == 450 else 24)

    def egg_inventory(self):
        try:
            return pending_eggs(self.path.with_name("pet-eggs.json"), self.pets)
        except (ValueError, OSError):
            # A damaged egg file must not disable normal pet scans.
            return []

    def egg_action(self, plan):
        if not plan or plan.route != "egg" or self.error:
            return None
        egg = plan.egg
        verify = bool(egg.submitted or time.time() >= egg.ready)
        token = sha256(repr((egg, verify, EARLY_HATCH_LIMIT)).encode()).hexdigest()
        return dict(eggId=token, name=egg.name, parent=egg.parent, donor=egg.donor,
                    limit=0 if verify else EARLY_HATCH_LIMIT)

    def _partner_id(self, plan, goal=None):
        goal = goal or self.goal
        if (not plan or plan.egg or plan.route not in ("train", "keep", "kiosk", "pair") or self.error
                or goal not in getattr(self.parentWidget(), "builds", ())):
            return None
        parent = plan.parent.pet
        body = search_body(goal, parent, self.family.donors(goal))
        if body:
            return sha256(repr((goal, parent, body, HATCH_GOLD, EARLY_HATCH_LIMIT)).encode()).hexdigest()

    def _guide(self, box):
        goal = self.goal
        self.review = None
        if not goal:
            self.primary.setText("Choose goal")
            self._step(box, "Choose a goal", "Select a body and five talents to get started.")
            return
        if not self.pets:
            self.primary.setText("Scan collection")
            self._step(box, "Scan your pets", "Open Wizard101 and read your pet collection.")
            return
        if self.family_error:
            self._step(box, "Check your family tree", self.family_error)
            return
        plan = self.breeding_plan()
        if not plan:
            self._step(box, "Rescan your project pets", "No saved family members are in this collection.")
            return
        members = self.family.members(goal)
        if plan.route == "egg":
            egg = plan.egg
            action = self.egg_action(plan)
            if not action:
                self._step(box, "Check your egg inventory", self.error)
                return
            verify = not action["limit"]
            heading = f"Check {egg.name}" if verify else f"Hatch {egg.name}"
            detail = f"{egg.parent} × {egg.donor} · {egg.kind}. "
            detail += ("Read both talent views. No gold spent." if verify else
                       f"Find this egg in the Backpack and hatch for up to {EARLY_HATCH_LIMIT:,} gold.")
            self._step(box, heading, detail + " A matching baby trains automatically within the energy budget.")
            self.step.update(action)
            self.primary.setText("Check pet" if verify else "Hatch egg")
            return
        if plan.egg and plan.route == "verify" and plan.parent.pet.name == plan.egg.parent:
            self._step(box, "Check duplicate names", "Verify the new pet in Collection before continuing.")
            return
        if self.selected and not plan.egg and plan.parent.pet != self.selected:
            self._step(box, f"{self.selected.name} is outside this project",
                       "Return to the project plan to see the recommended pet.", (self.selected,))
            return
        pet = plan.parent.pet
        if plan.route == "fresh":
            self._step(box, f"Find your goal body · {goal.body}",
                       "Check that you can receive this body. For an exclusive, you must have owned it before.")
            return
        self.review = pet
        self.primary.setText("View pet")
        if plan.route == "pair":
            other = plan.pair.second.pet
            detail = ("Keep both parents at their current ages. " if members else "")
            detail += f"Train the baby to {plan.target}. Stop at the first off-goal talent."
            if plan.pair.missing:
                detail += " Unconfirmed in this pair — " + ", ".join(plan.pair.missing) + "."
            self._step(box, f"Hatch {pet.name} with {other.name}", detail, (pet, other))
            self.primary.setText("View collection")
            self.review = None
        elif plan.route == "kiosk":
            if plan.donor:
                detail = (f"Check whether {plan.donor.name} is available and the hatch can keep "
                          f"{goal.body}. Train the baby toward {plan.target}, stopping on a mismatch.")
            else:
                detail = (f"Search the kiosk for {' + '.join(plan.search)}. Prefer another {goal.body} or a "
                          "donor whose body you can’t receive. Train the baby to Adult.")
            self._step(box, f"Hatch with {pet.name}", detail, (pet,))
            self.step["kiosk"] = True
        elif plan.route == "verify":
            check_id = self._check_id(plan)
            detail = ("View pet checks both talent views. " + self._retry_note()
                      if check_id else "Verify the socket, stat caps and talent names.")
            self._step(box, f"Check {pet.name}", detail, (pet,))
            if check_id:
                self.step["checkId"] = check_id
                self.primary.setToolTip("Check both talent views in Wizard101. F8 stops the check.")
        elif plan.route == "train":
            detail = "Training stops on an off-goal talent."
            if plan.egg:
                detail = f"{plan.egg.parent} × {plan.egg.donor}"
            if plan.donor:
                fit = plan.parent.fit
                options = [name for name, slots in fit.slots if slots] if fit else plan.parent.missing
                aim = "Aim for " + " or ".join(options) + ". " if 0 < len(options) <= 2 else ""
                detail = aim or detail
                if pet.socket == "Unknown":
                    detail += " Confirm the hidden socket in regular view."
            self._step(box, f"Train {pet.name} to {plan.target}", detail.strip(), (pet,), plan.backups)
            if not self.error:
                self.step["retryNote"] = self._retry_note()
                self.step["preview"] = "Preview only · Equips this pet and stops at Grumpy Gobblers level selection."
                self.message(self.step["preview"])
                self.step["trainingId"] = self._training_id(plan)
                self.step["skipCost"] = 2*(AGES[pet.age]+1)
                self.step["target"] = plan.target
                self.train.setText(f"Preview {pet.name}")
                self.train.show()
        elif plan.route == "keep":
            detail = ("Keep this parent available in case training fails." if plan.parent in plan.backups
                      else "Follow the collection plan before investing more snacks here.")
            self._step(box, f"Keep {pet.name} at {pet.age}", detail, (pet,))
        elif plan.route == "stop":
            self._step(box, f"Stop training {pet.name}",
                       "Outside this goal — " + ", ".join(plan.parent.outside) + ".", (pet,))
        else:
            _, action = plan.parent.advice(goal, None)
            self._step(box, f"{pet.name} matches all five", action, (pet,))
        partner_id = self._partner_id(plan)
        if partner_id:
            self.step["partnerId"] = partner_id
            self.step["partnerName"] = pet.name
            self.step["hatchGold"] = HATCH_GOLD
            self.step["earlyLimit"] = EARLY_HATCH_LIMIT
            self.partner.setToolTip(f"Perfect match · {HATCH_GOLD:,} gold plus up to {EARLY_HATCH_LIMIT:,} to hatch early.")
            self.partner.show()

    @staticmethod
    def _retry_note():
        return ("A passing talent resumes training within the energy budget. "
                f"A missed talent can trigger one perfect kiosk hatch for {HATCH_GOLD:,} gold, "
                f"plus up to {EARLY_HATCH_LIMIT:,} to hatch early. A matching baby trains within the energy budget.")

    @staticmethod
    def _pool(box, entry):
        if not entry.pet.pool:
            return
        divider(box)
        fit = entry.fit
        if fit is None:
            section(box, "Pool comparison unavailable", "Check the scan and talent names. Only supported talents with consistent order can be compared.")
            return
        box.addWidget(text(f"Possible slots on {entry.pet.name}", "overviewTitle", True))
        for talent, slots in fit.slots:
            pair(box, talent, ", ".join(map(str, slots)) if slots else "No compatible slot",
                 "caption" if slots else "petBelow")
        message = "These slots are possibilities only. Hidden talents are unconfirmed."
        box.addWidget(text(message, "tileNote", True))

    def record(self, event, **fields):
        """Keep only the latest scan. Never write worker payloads or image bytes here."""
        try:
            self.report.parent.mkdir(parents=True, exist_ok=True)
            if event == "start":
                if self.report.name == "pet-train-latest.jsonl":
                    archive_training(self.report.parent)
                archive_pet(self.report)
            with self.report.open("w" if event == "start" else "a", encoding="utf-8") as stream:
                entry = dict(time=timestamp(), event=event, verified=len(self.pending), **fields)
                stream.write(json.dumps(entry, ensure_ascii=False) + "\n")
            if event == "feed_verified":
                tray = snack_report(self.report)
                if tray and tray["verified"]:
                    save_inventory(self.report.parent, tray["counts"], "training")
        except OSError:
            pass  # A diagnostic file must not prevent scanning or saving pets.

    def report_progress(self, message):
        if not self.training and not self.searching:
            self.message(message)
        self.record("step", message=message)
        self.progress.emit(message)

    def start(self, *, training_id=None, partner_id=None, check_id=None, budget=None, skip_once=False, batch=False,
              requested_runs=None, garden_session=None, owned=False, egg_id=None):
        monitor = getattr(self.window(), "wizards", None)
        if self.worker or self.error or (monitor and (monitor.blocker if garden_session else monitor.run_blocker)):
            return
        train = training_id is not None
        handoff = train and garden_session is not None and garden_session == self.handoff_session
        self.retry_used = bool(handoff and self.following_level)
        self.handoff_session = None
        self.level_client = self.cooldown = None
        self.following_level = False
        self.repair_safe = False
        self.talent_check = False
        self.reveal_frames = 0
        self.reveal_preview = ""
        self.leveled_up = False
        self.repair_training_id = training_id
        if (skip_once or batch) and (not train or not budget or (skip_once and batch)):
            return
        search = partner_id is not None
        self.check_target = None
        self.exit_session = None
        self.egg_target = None
        if egg_id is not None:
            if train or search or check_id or not self.guide or self.step.get("eggId") != egg_id:
                return
            plan = self.breeding_plan()
            if (self.egg_action(plan) or {}).get("eggId") != egg_id:
                self.render()
                return
            self.egg_target = plan.egg
            self.batch_goal = self.goal
        elif check_id is not None:
            if train or search or not self.guide or check_id != self.step.get("checkId"):
                return
            plan = self.breeding_plan()
            if self._check_id(plan) != check_id:
                self.render()
                return
            self.check_target = plan.parent.pet
            self.batch_goal = self.goal
            self.check_initial = detect_game().kind
        elif search:
            if (train or not self.guide or self.step.get("partnerId") != partner_id
                    or self.cooling_down()):
                return
            plan = self.breeding_plan()
            if self._partner_id(plan) != partner_id:
                self.render()
                return
            request = dict(goal=asdict(self.goal), parent=asdict(plan.parent.pet), hatchGold=HATCH_GOLD)
            self.batch_goal = self.goal
            self.hatch_pending = False
            self.saved_egg = None
            self.partner.setText("Stop   F8")
            self.train.setEnabled(False)
            self.primary.setEnabled(False)
        elif train:
            if not self.guide or self.step.get("trainingId") != training_id:
                return
            plan = self.breeding_plan()
            if not plan or plan.route != "train" or self._training_id(plan) != training_id:
                self.render()
                return
            self.trainee = plan.parent.pet
            self.batch_goal = self.goal
            self.batch_target = plan.target
            self.energy_limit = budget.limit if batch else 0
            self.energy_spent = 0
            self.xp_gains = list(recent_gains(self.path.parent, self.trainee, import_legacy=True))
            self.training_summary = ""
            self.skip_cost = budget.cost if skip_once or batch else None
            self.batch_limit = budget.runs if batch else 0
            self.run_limit = self.batch_limit
            self.quit_after_batch = bool(batch and requested_runs == budget.runs and
                                         (owned if garden_session else detect_game().kind == "closed"))
            self.garden_session = garden_session
            self.training_saved = False
            self.skips = self.feeds = 0
            self.updated_pet = None
            self.train.setText("Stop   F8")
            self.partner.setEnabled(False)
            self.primary.setEnabled(False)
        self.training = train
        self.searching = search
        self.search_id = partner_id
        self.partners = self.search_result = None
        self.train_result = None
        task = "kiosk" if search else "train" if train else "scan"
        self.report = self.path.with_name(f"pet-{task}-latest.jsonl")
        if not train and not search:
            self.result = None
            self.primary.setToolTip("Stop scanning")
            self.primary.setText("Stop   F8")
        self.canceling = False
        self.pending = []
        self.portraits = {}
        self.view.setDisabled(True)
        self.problem = ""
        self.stop_reason = ""
        self.complete = False
        self.pending_feed = pending_feed(self.report, self.trainee) if batch and not garden_session else None
        self.record("start", collection=len(self.pets))
        args = ["--start-game"]
        if monitor and monitor.run_target and not garden_session:
            args.extend(("--run-wizard", monitor.run_target))
        if train:
            args.extend(("--train", json.dumps(asdict(self.trainee))))
            if garden_session:
                args.extend(("--handoff-client" if handoff else "--garden-client", str(garden_session.pid)))
            if budget:
                args.extend(("--budget", json.dumps(asdict(budget))))
            if self.pending_feed:
                args.extend(("--pending-feed", json.dumps(self.pending_feed)))
            if skip_once or batch:
                args.append("--batch" if batch else "--skip-once")
                if self.quit_after_batch:
                    args.append("--quit-after-batch")
                self.record("batch_requested" if batch else "skip_requested", **asdict(budget))
        elif self.check_target:
            args.extend(("--check-talents", json.dumps(asdict(self.check_target))))
        elif search:
            args.extend(("--partner", json.dumps(request)))
        elif self.egg_target:
            args.extend(("--egg", json.dumps(asdict(self.egg_target))))
        self._launch_worker(args)

    def _launch_worker(self, args):
        worker = QProcess(self)
        self.worker = worker
        worker.setWorkingDirectory(str(ROOT))
        worker.readyReadStandardOutput.connect(self.read_output)
        worker.finished.connect(self.finished)
        worker.errorOccurred.connect(self.failed)
        python = Path(sys.executable)
        if python.name.lower() == "pythonw.exe":
            python = python.with_name("python.exe")
        if self.following_level:
            self.report_progress("Training ended · Checking the hatching slot…")
        else:
            self.busy.emit(True)
            self.report_progress("Looking for Wizard101…")
        worker.start(str(python), ["-u", "-m", "tools.pet_collection", "--launcher", "--live", *args])

    def _continue_after_miss(self, previous, current):
        """Keep the launcher busy through exactly one Guide-directed kiosk attempt."""
        if (self.retry_used or not self.level_client or self.canceling or self.problem or not self.complete
                or self.goal != self.batch_goal or self.family_error or self.hatch_error
                or current.age == previous.age or current.key in self.talent_checks
                or (self.exit_session and self.exit_session.pid != self.level_client)):
            return False
        missed = assess(current, self.goal, include_jewel=True).outside
        if not any(t not in previous.talents for t in missed):
            return False
        plan = self.breeding_plan(project=self.goal)
        if not plan or plan.route != "kiosk" or not self._partner_id(plan):
            return False
        parent = plan.parent.pet
        if parent.key == current.key or parent.key in self.talent_checks or self.egg_inventory():
            return False
        self.selected = None
        self.render()
        self.search_id = self._partner_id(plan)
        if self.step.get("partnerId") != self.search_id:
            return False
        request = dict(goal=asdict(self.goal), parent=asdict(parent), hatchGold=HATCH_GOLD,
                       afterLevelPid=self.level_client)
        self.training = False
        self.searching = self.following_level = True
        self.hatch_pending = self.complete = False
        self.saved_egg = self.partners = self.search_result = None
        self.pending = []
        self.report = self.path.with_name("pet-kiosk-latest.jsonl")
        self.record("start", collection=len(self.pets), after=current.name, missed=missed)
        self.partner.setText("Stop   F8")
        self.view.setDisabled(True)
        self.primary.setEnabled(False)
        self.train.setEnabled(False)
        self._launch_worker(["--partner", json.dumps(request)])
        return True

    def cancel(self):
        if self.worker and not self.canceling:
            self.canceling = True
            self.worker.write(b"STOP\n")
            self.report_progress("Stopping…")
            if not self.training:
                self.primary.setEnabled(False)

    @property
    def batch_complete(self):
        return (self.batch_limit > 0 and self.training_saved and not self.talent_check
                and 0 < self.feeds == self.skips <= self.batch_limit
                and (self.feeds == self.run_limit or self.leveled_up))

    def _save_training(self):
        if not self.updated_pet or self.training_saved:
            return
        try:
            self.pets = merge_collection(self.path, [self.updated_pet])
            if self.selected and self.selected.key == self.trainee.key:
                self.selected = self.updated_pet
            self.training_saved = True
            save_gains(self.path.parent, self.updated_pet, self.xp_gains)
        except (OSError, ValueError):
            self.problem = "Couldn’t save training progress. Rescan your pets."

    def _review_level(self, previous, runs):
        """Save first. Only the same Guide project and pet may resume a paid batch."""
        pet = self.updated_pet
        cost = 2 * (AGES[pet.age] + 1)
        if (type(runs) is not int or not 0 < runs <= self.run_limit - self.feeds
                or self.energy_spent + cost * runs > self.energy_limit):
            raise ValueError("Invalid remaining training allowance.")
        self._save_training()
        if self.problem or self.canceling:
            self.worker.write(b"STOP\n")
            return
        if not self.confirm_talents(previous, pet):
            raise ValueError("Couldn’t clear the talent reminder.")
        self.talent_check = False
        plan = self.breeding_plan(project=self.batch_goal)
        if not plan or self.goal != self.batch_goal:
            raise ValueError("The Guide changed during training.")
        if (AGES[pet.age] >= AGES[self.batch_target] or plan.route != "train"
                or plan.parent.pet != pet or AGES[plan.target] <= AGES[pet.age]
                or assess(pet, self.batch_goal, include_jewel=True).outside):
            self.worker.write(b"D")
            return
        self.batch_target = min(self.batch_target, plan.target, key=AGES.get)
        self.run_limit = self.feeds + runs
        self.skip_cost = cost
        self.leveled_up = False
        self.record("training_continued", age=pet.age, target=self.batch_target, cost=cost, runs=runs)
        self.worker.write(b"G")

    def read_output(self):
        while self.worker and self.worker.canReadLine():
            try:
                line = json.loads(bytes(self.worker.readLine()))
                if "babyClient" in line and (self.searching or self.egg_target):
                    pid = line["babyClient"]
                    if (type(pid) is not int or not 0 < pid < 2**32 or self.handoff_session is not None
                            or (self.following_level and pid != self.level_client)):
                        raise ValueError("Invalid hatch session.")
                    self.handoff_session = GameSession("client", pid)
                if "levelClient" in line and (self.training or self.check_target) and not self.searching:
                    pid = line["levelClient"]
                    if type(pid) is not int or not 0 < pid < 2**32 or self.level_client is not None:
                        raise ValueError("Invalid level-up session.")
                    self.level_client = pid
                if "progress" in line and not self.canceling:
                    self.report_progress(line["progress"])
                if self.training and "movement" in line:
                    self.record("movement", step=line["movement"])
                if self.training and "trainingSummary" in line:
                    self.training_summary = line["trainingSummary"]
                if self.training and self.batch_limit and line.get("talentCheck") is True:
                    if self.talent_check or self.skips != self.feeds + 1:
                        raise ValueError("Missing paid round.")
                    self.talent_check = True
                    self.talent_previous = self.updated_pet or self.trainee
                    self.reveal_preview = ""
                    self.reveal_frames = 0
                    self.talent_checks.add(self.trainee.key)
                    self.record("talent_check", run=self.skips)
                    try:
                        self._check_path(self.trainee).touch()
                    except OSError:
                        self.problem = "Couldn’t save the talent reminder. Rescan before training."
                if self.talent_check and isinstance(line.get("revealPreview"), str):
                    self.reveal_preview = line["revealPreview"][:80]
                    self.record("talent_preview", preview=self.reveal_preview)
                if self.talent_check and line.get("revealFrames") in (1, 2, 3):
                    self.reveal_frames = line["revealFrames"]
                if self.training and line.get("resumedFeed") is True:
                    if not self.pending_feed or not self.batch_limit or self.skips or self.feeds:
                        raise ValueError("Unexpected resumed feed.")
                    # This round counts toward the requested runs, but the last
                    # training attempt already debited the skip from the orb.
                    self.skips = 1
                    self.record("feed_resumed", run=1)
                if self.training and self.skip_cost and "skip" in line:
                    skip = line["skip"]
                    before = skip.get("before")
                    if (self.talent_check or self.leveled_up or self.skips != self.feeds or self.skips >= (self.run_limit or 1)
                            or (self.energy_limit and self.energy_spent + self.skip_cost > self.energy_limit)
                            or type(before) is not int or not self.skip_cost <= before <= 999
                            or skip.get("cost") != self.skip_cost):
                        raise ValueError("Invalid skip reading.")
                    self.skips += 1
                    self.energy_spent += self.skip_cost
                    self.skip_clicked.emit(before, self.skip_cost)
                    self.record("skip_clicked", before=before, cost=self.skip_cost)
                if self.training and self.batch_limit and "reward" in line:
                    reward = line["reward"]
                    previous = self.updated_pet or self.trainee
                    current = replace(previous, xp=reward.get("xp"), trained=tuple(reward.get("trained")))
                    if (self.talent_check or self.skips != self.feeds + 1 or current.xp <= (previous.xp or 0)
                            or not isinstance(reward.get("snack"), str)):
                        raise ValueError("Unexpected training reward.")
                    self.xp_gains.append(current.xp - (previous.xp or 0))
                    self.updated_pet = current
                    self.training_saved = False
                    self.feeds += 1
                    self.record("feed_verified", run=self.feeds, xp=current.xp, snack=reward["snack"])
                if self.training and "levelUp" in line:
                    current = Pet.decode(line["levelUp"])
                    previous = self.updated_pet or self.trainee
                    if (not self.talent_check or self.leveled_up or self.problem or self.complete
                            or self.skips != self.feeds + 1 or line.get("snack") not in SNACKS
                            or learned_talent(previous, current) != self.reveal_preview):
                        raise ValueError("Unexpected level-up.")
                    self.updated_pet = current
                    self.training_saved = False
                    self.leveled_up = True
                    self.feeds += 1
                    # A new XP bar starts at this age. Never log the reset as an XP gain.
                    self.record("feed_verified", run=self.feeds, xp=current.xp, snack=line["snack"])
                    if "nextRuns" in line:
                        self._review_level(previous, line["nextRuns"])
                if self.searching and "search" in line:
                    if "cooldown" in line["search"]:
                        seconds = line["search"]["cooldown"]
                        seen = line["search"].get("checkedAt")
                        if (type(seconds) is not int or not 0 <= seconds < 7*86400
                                or type(seen) is not int or abs(time.time() - seen) > 60):
                            raise ValueError("Invalid hatch timer.")
                        self.cooldown = seconds
                        self.hatch_ready = seen + seconds if seconds else 0
                        try:
                            self.timer_path.write_text(str(self.hatch_ready), encoding="ascii")
                        except OSError:
                            self.record("timer_save_failed")
                    if line["search"].get("egg"):
                        self.saved_egg = line["search"]["egg"]
                    if line["search"].get("hatch") == "confirming":
                        self.hatch_pending = True
                    self.record("search", step=line["search"])
                if self.searching and "partners" in line:
                    self.partners = line["partners"]
                if not (self.training or self.searching) and "pet" in line:
                    pet = Pet.decode(line["pet"])
                    self.pending.append(pet)
                    if line.get("portrait"):
                        self.portraits[pet.key] = b64decode(line["portrait"], validate=True)
                    self.record("verified", name=pet.name, portrait=pet.key in self.portraits,
                                xp_read=pet.has_xp, socket_read=pet.socket != "Unknown")
                if "error" in line:
                    self.repair_safe = line.get("beforeTraining") is True
                    self.problem = line["error"]
                    self.stop_reason = line.get("reason", "")
                    self.record("error", message=self.problem, reason=self.stop_reason)
                if line.get("complete") is True:
                    self.complete = True
                    pid = line.get("saveExitPid")
                    can_exit = ((self.training and self.quit_after_batch) or
                                (self.check_target and self.check_initial == "closed"))
                    if can_exit and type(pid) is int and 0 < pid < 2**32:
                        session = GameSession("client", pid)
                        if self.training and self.garden_session and session != self.garden_session:
                            self.problem = "Wizard101 changed before training."
                        else:
                            self.exit_session = session
            except (ValueError, TypeError, AttributeError):
                self.problem = "Couldn’t verify the worker output."
                if self.training:
                    self.worker.write(b"STOP\n")

    def failed(self, error):
        if error == QProcess.FailedToStart:
            self.problem = ("Couldn’t start the kiosk search." if self.searching else
                            "Couldn’t start training." if self.training else "Couldn’t start the scanner.")
            self.finished(-1)

    def _finish_search(self, code):
        child = None
        self.partner.setText("Find Partner")
        self.primary.setEnabled(True)
        if self.canceling or self.problem == "Search stopped.":
            level, title, detail = "warning", "Search stopped", self.stop_reason or "Search canceled."
        elif self.cooldown and self.complete and not code and not self.problem:
            ready = time.strftime("%a %I:%M %p", time.localtime(self.hatch_ready))
            level, title = "success", "Hatching on cooldown"
            detail = f"Try Find Partner around {ready}. No gold spent."
            self.render()
        elif self.problem or code or not self.complete or not self.partners:
            level, title = "error", "Search incomplete"
            detail = self.problem or "Couldn’t verify the final comparison."
        else:
            found = self.partners
            best = found["top"][0]
            level = "success" if best["verdict"] == "Good hatch" else "warning"
            title = f"{best['name']} · {best['matches']}/5"
            outcome = "No hatch made."
            if found.get("hatchGold") == HATCH_GOLD:
                outcome = found.get("eggStatus") or f"Hatch submitted for {HATCH_GOLD:,} gold."
            detail = f"{found['parent']} · {best['verdict']} · {found['checked']} checked. {outcome}"
            self.record("ranked", **found)
        if self.hatch_pending and (self.canceling or self.problem or code or not self.complete or not self.partners):
            level, title = "warning", "Check the hatch"
            detail = "Yes may have been clicked. Check Wizard101 before starting another search."
            if self.saved_egg:
                title = f"{self.saved_egg} · Egg saved"
                detail = self.problem or "Check the Backpack before continuing."
        if self.saved_egg:
            self.selected = None
            if self.partners and self.partners.get("child"):
                try:
                    child = Pet.decode(self.partners["child"])
                    if child.name.casefold() != self.saved_egg.casefold() or child.age != "Baby":
                        raise ValueError("Unexpected hatch result.")
                    self.pets = merge_collection(self.path, [child])
                    self.sync_hatches()
                except (ValueError, OSError):
                    level, detail = "warning", "Check the baby in Collection before training."
            self.render()
        self.search_result = dict(level=level, title=title, detail=detail)
        self.message(f"{title} · {detail}")
        self.record("finish", exit_code=code, **self.search_result)
        if child and level == "success" and self._continue_training(child, self.search_result):
            return
        if self.following_level:
            # Deliver one terminal result to Play All and Save & Exit. A kiosk
            # left on a comparison, a cancellation or an error needs attention.
            self.following_level = self.searching = False
            self.training = self.check_target is None
            result = self.train_result if self.training else self.result
            result.update(level=level, title=title, detail=f"{result['detail']} · {detail}")
            if level != "success" or not (self.cooldown or (self.partners and self.partners.get("child"))):
                self.exit_session = None
            self.busy.emit(False)
            self.training = False
            return
        self.busy.emit(False)
        self.searching = False

    def _continue_training(self, pet, result, *, after_check=False):
        """Only hand off a saved pet that is still the project's next trainee."""
        if (not self.guide or self.canceling or self.goal != self.batch_goal
                or self.review != pet or not self.step.get("trainingId")):
            return False
        plan = self.breeding_plan(project=self.batch_goal)
        if (not plan or plan.route != "train" or plan.parent.pet != pet
                or self._training_id(plan) != self.step["trainingId"]):
            return False
        if after_check:
            if (not self.level_client or pet.age == self.check_target.age
                    or (self.exit_session and self.exit_session.pid != self.level_client)
                    or AGES[plan.target] <= AGES[pet.age]
                    or assess(pet, self.batch_goal, include_jewel=True).outside):
                return False
            self.handoff_session = GameSession("client", self.level_client)
        elif not self.handoff_session or pet.age != "Baby" or not plan.egg or plan.egg.key != pet.key:
            return False
        self.training_ready.emit(pet, result)
        return self.worker is not None

    def _finish_check(self, code):
        """A targeted check cannot commit a partial scan or a different pet."""
        previous = self.check_target
        level, title = "warning", "Talent check stopped"
        detail = "Check Wizard101 and retry from the Guide."
        if not self.canceling and self.problem not in ("Scan stopped.", "Training stopped."):
            try:
                if self.problem or code or not self.complete or len(self.pending) != 1:
                    raise ValueError(self.problem or "Couldn’t confirm both talent views.")
                current, = self.pending
                check_talent_reading(previous, current)
                self.pets = merge_collection(self.path, [current])
                if self.selected and self.selected.key == previous.key:
                    self.selected = next(p for p in self.pets if p.key == previous.key)
                detail = self.confirm_talents(previous, current)
                if not detail:
                    raise ValueError("Couldn’t clear the talent reminder. Check this pet again.")
                level, title = "success", "Talents verified"
            except (OSError, ValueError) as exc:
                level, title = "error", "Talent check failed"
                detail = str(exc) if isinstance(exc, ValueError) else "Couldn’t save the pet. Retry from the Guide."
                self.problem = detail
        if level != "success":
            self.exit_session = None
        self.result = dict(level=level, title=title, detail=detail)
        self.record("finish", exit_code=code, **self.result)
        self.render()
        if level == "success":
            if self._continue_after_miss(previous, current):
                return
            if self._continue_training(current, self.result, after_check=True):
                return
        self.busy.emit(False)

    def finished(self, code):
        if self.worker is None:
            return
        self.read_output()
        self.worker.deleteLater()
        self.worker = None
        self.view.setEnabled(True)
        self.train.setEnabled(True)
        self.partner.setEnabled(True)
        if self.searching:
            self._finish_search(code)
            return
        if self.check_target:
            self._finish_check(code)
            return
        if self.training:
            self.train.setText(f"Preview {self.trainee.name}")
            self.primary.setEnabled(True)
            self._save_training()
            if (self.leveled_up and self.talent_check and self.training_saved and self.complete and not code
                    and not self.canceling and not self.problem and self.training_summary):
                if self.confirm_talents(self.talent_previous, self.updated_pet):
                    self.talent_check = False
                else:
                    self.problem = "Couldn’t clear the talent reminder. Rescan before training."
            if self.training_saved or self.talent_check:
                self.render()
            if self.talent_check:
                level, title = "warning", f"Check talents · {self.trainee.name}"
                preview = self.reveal_preview or "Possible level-up"
                detail = (f"{preview} · {self.energy_spent} energy budgeted. "
                          "Check Wizard101, then open Pets → Talents for this pet.")
                if not self.watch.enabled:
                    detail += " Run Scan collection."
                if self.reveal_frames:
                    detail += " Game images saved locally."
                if self.problem:
                    detail += " " + self.problem
            elif self.canceling or self.problem == "Training stopped.":
                level, title = "warning", "Training stopped"
                detail = self.stop_reason or ("Launcher requested a stop." if self.canceling
                                              else "Check the current game screen.")
            elif (self.problem or code or not self.complete or (self.skip_cost and not self.skips)
                  or (self.batch_limit and (self.feeds != self.skips or not self.training_summary))):
                level, title = "error", "Training incomplete"
                detail = self.problem or "The training worker exited unexpectedly."
            elif self.batch_limit:
                level, title = "success", f"Trained {self.trainee.name}"
                detail = self.training_summary
                if self.leveled_up:
                    outside = assess(self.updated_pet, self.batch_goal, include_jewel=True).outside
                    if outside:
                        detail = f"{outside[0]} is outside {self.batch_goal.name}. Training ended. {detail}"
            elif self.skips:
                level, title = "success", f"Skip clicked · {self.trainee.name}"
                detail = f"{self.skip_cost} energy budgeted. Stopped before feeding."
            else:
                level, title = "success", f"{self.trainee.name} equipped"
                detail = (self.training_summary or "Grumpy Gobblers ready.") + " No energy spent."
            if self.skips and level != "success" and not self.talent_check:
                if self.feeds:
                    detail += f" {self.feeds} verified. {self.energy_spent} energy budgeted."
                if self.skips > self.feeds:
                    detail += " Skip was clicked. Check the game before trying again."
            self.train_result = dict(level=level, title=title, detail=detail)
            if not (level == "success" and self.batch_complete):
                self.exit_session = None
            self.record("finish", exit_code=code, **self.train_result)
            if (level == "success" and self.batch_complete and self.leveled_up
                    and self._continue_after_miss(self.talent_previous, self.updated_pet)):
                return
            self.busy.emit(False)
            self.training = False
            return
        count = len(self.pending)
        conflicts = {}
        stopped = self.canceling or self.problem == "Scan stopped."
        if count:
            previous = {p.key: p for p in self.pets}
            try:
                self.pets = merge_collection(self.path, self.pending, conflicts=conflicts)
            except (OSError, ValueError):
                self.problem = "Couldn’t save. Check the collection file and duplicate pet names."
                stopped = False
                count = 0
            else:
                if conflicts:
                    count -= len(conflicts)
                    skipped = [p for p in self.pending if p.key in conflicts]
                    for pet in skipped:
                        self.record("conflict", name=pet.name, body=pet.body, reason=conflicts[pet.key])
                    first = skipped[0]
                    warning = f"Kept saved {first.name} · {conflicts[first.key]}."
                    if len(skipped) > 1:
                        warning += f" {len(skipped)} conflicts in the scan log."
                    self.problem = f"{warning} {self.problem}".strip()
                    stopped = False
                for pet in self.pending:
                    if pet.key not in conflicts:
                        self.confirm_talents(previous.get(pet.key), pet)
                    if pet.key not in conflicts and pet.key in self.portraits:
                        try:
                            save_portrait(self.path, pet, self.portraits[pet.key])
                        except OSError:
                            self.problem = "Couldn’t save all portraits."
                            stopped = False
        if count:
            self.sync_hatches()
        self.portraits.clear()
        saved = f"{count} pet{'s' if count != 1 else ''} saved."
        missing = [p.name for p in self.pending if not p.has_xp and p.key not in conflicts] if count else []
        if missing:
            who = missing[0] if len(missing) == 1 else f"{len(missing)} pets"
            saved += f" Couldn’t update XP for {who}."
        if stopped:
            level, title, detail = "warning", "Scan stopped", saved
        elif self.problem or code or not self.complete or not count:
            reason = self.problem or ("No pets were read." if self.complete else "The scanner exited unexpectedly.")
            level, title, detail = "error", "Scan incomplete" if count else "Scan failed", f"{saved} {reason}"
        else:
            level, title, detail = "success", "Scan complete", saved
        self.result = dict(level=level, title=title, detail=detail)
        self.record("finish", exit_code=code, saved=count, **self.result)
        self.render()
        if (self.egg_target and level == "success" and len(self.pending) == 1
                and self.pending[0].key == self.egg_target.key
                and self._continue_training(self.pending[0], self.result)):
            return
        self.busy.emit(False)
