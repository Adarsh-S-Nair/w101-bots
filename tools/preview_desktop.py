"""Exercise the embedded React UI with no bots, game input or schedule."""
import argparse
import json
from datetime import datetime, timedelta
from pathlib import Path
import tempfile
import time
from unittest.mock import Mock, patch

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QFontDatabase, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from launcher import Launcher
from src.energy import Energy, Gear
from src.garden_status import PlantReading
from src.launcher import default_settings
from src.trivia_history import Recent
from src.trivia_stats import Attempt
from src.utils.backpack import Backpack
from src.utils.character_stats import Balances
from src.utils.game_session import GameSession


def render(app, folder, theme, hover=False):
    batch = Recent(10, frozenset(map(str, range(10))), time.time()+44000, 726)
    plants = PlantReading(time.time(), "Mature", likes=("Garden Gnomes", "King Parsley", "This house"),
                          needs=("None currently",), pests="None currently", progress=69)
    runs = [Attempt(datetime.now()-timedelta(days=i), 726+i, n, 0, "Completed" if n==10 else "Stopped",
                    "Sample run") for i, n in enumerate((10, 7, 10, 8, 9, 10))]
    timeline = [
        dict(id="train", bot="Pets", title="Pet training", status="Done", at=int(time.time()*1000),
             summary="3 runs · +135 XP · 30 energy", details=["3 × Captain Canteloupe"], seconds=85),
        dict(id="garden", bot="Gardening", title="Gardening", status="Failed", at=int((time.time()-3600)*1000),
             summary="Gusty Winds · Couldn’t verify aim", details=["Scheduled visit"], seconds=63),
    ]
    with patch("launcher.load_settings", return_value=dict(default_settings(),theme=theme)), \
            patch("launcher.detect_game", return_value=GameSession("closed")), \
            patch("launcher.readings", return_value=[plants]), patch("launcher.launcher_recent",return_value=batch), \
            patch("src.desktop.load_attempts",return_value=(runs,"")), patch("launcher.save_settings"), \
            patch("src.desktop.load_timeline", return_value=timeline), \
            patch("launcher.start_process",side_effect=AssertionError("No bots in preview")), \
            patch("src.launcher_pets.save_builds",side_effect=AssertionError("No writes in preview")):
        w = Launcher()
        w.energy.last_exit = Balances(114, 150, 145530, 525000, 82420, int(time.time()), Backpack(143, 180))
        w.energy.gear = Gear(regular=150)
        w.energy.state = Energy(rate=600).observe(114, int(time.time()))
        w.setAttribute(Qt.WA_DontShowOnScreen)
        w.enable_desktop()
        w.show()
        web = w.desktop
        for i in range(120):
            QTest.qWait(70)
            if web.bridge.ready:
                break
        assert web.bridge.ready, "React failed to connect"
        # Give the offscreen compositor a first paint before capturing Home.
        w.grab(w.shell.geometry())
        QTest.qWait(1200)

        def capture(name, selector=None):
            if selector:
                web.page().runJavaScript("document.querySelector('"+selector+"').click()")
            QTest.qWait(800)
            labels = []
            web.page().runJavaScript("document.querySelector('main')?.innerText.slice(0,60)", labels.append)
            QTest.qWait(100)
            print(name, ascii(labels), flush=True)
            assert labels and labels[0]
            assert w.grab(w.shell.geometry()).save(str(folder / f"{theme}-{name}.png"))

        def preview_hover(name, selector):
            """Send a local event to the offscreen renderer without moving the desktop cursor."""
            if not hover:
                return

            def evaluate(script):
                result = []
                web.page().runJavaScript(script, result.append)
                for _ in range(50):
                    QTest.qWait(10)
                    if result:
                        return result[0]
                raise AssertionError("No response from preview")

            def move(pos):
                event = QMouseEvent(QEvent.MouseMove, pos, web.mapToGlobal(pos),
                                    Qt.NoButton, Qt.NoButton, Qt.NoModifier)
                app.sendEvent(web.focusProxy(), event)

            target = f"document.querySelector('{selector}')"
            bounds = f"JSON.stringify({target}.getBoundingClientRect())"
            box = json.loads(evaluate(bounds))
            move(QPointF(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2))
            QTest.qWait(450)
            assert evaluate(f"{target}.matches(':hover')"), selector
            assert json.loads(evaluate(bounds)) == box, f"Hover moved the hit target for {selector}"
            if name == "sidebar":
                for _ in range(15):
                    if evaluate(f"getComputedStyle({target}.querySelector('span')).opacity") == "1":
                        break
                    QTest.qWait(40)
                else:
                    raise AssertionError("Sidebar label did not appear")
                assert evaluate("document.querySelector('nav').style.getPropertyValue('--marker')") == "2"
            if name in ("day", "pet"):
                assert evaluate("""(() => {
                    const tip = document.querySelector('.tooltip')
                    const box = tip.getBoundingClientRect()
                    return !tip.hidden && tip.textContent && box.left >= 0 && box.top >= 0 &&
                           box.right <= innerWidth && box.bottom <= innerHeight
                })()"""), "Tooltip missing or clipped"
            assert w.grab(w.shell.geometry()).save(str(folder / f"{theme}-hover-{name}.png"))
            move(QPointF(1, 1))
            QTest.qWait(280)
            assert not evaluate(f"{target}.matches(':hover')"), selector
            if name in ("day", "pet"):
                assert evaluate("document.querySelector('.tooltip').hidden")
            if name == "sidebar":
                assert evaluate("document.querySelector('nav').style.getPropertyValue('--marker')") == "0"

        capture("home")
        preview_hover("sidebar", "nav button:nth-child(3)")
        preview_hover("overview", ".summary")
        assert web.bridge.mounted
        layout = []
        web.page().runJavaScript("""(() => {
            const home = document.querySelector('.home')
            const bounds = selector => home.querySelector(selector).getBoundingClientRect()
            const balances = bounds('.hero .wallet')
            const activity = bounds('.activityLink')
            const [gold, crowns, bag] = [...home.querySelectorAll('.balances .currency')].map(el => el.getBoundingClientRect())
            return home.scrollHeight <= home.clientHeight && home.scrollWidth <= home.clientWidth &&
                bounds('h1').right <= balances.left && balances.bottom <= bounds('.vista').top &&
                gold.right <= crowns.left && crowns.right <= bag.left && bag.right <= bounds('.hero').right &&
                bounds('.energyDial').bottom <= bounds('.playQueue').top &&
                bounds('.energyDial .smallOrb').width > 2 * bounds('.currency svg').width &&
                !home.querySelector('.exitBar') && activity.bottom <= innerHeight
        })()""", layout.append)
        QTest.qWait(150)
        assert layout == [True], "Home balances and footer actions must fit without overlap"
        capture("timeline", ".activityLink")
        capture("timeline-details", ".runHead")
        details = []
        web.page().runJavaScript("document.querySelector('.runDetails')?.innerText", details.append)
        QTest.qWait(150)
        assert details and "Canteloupe" in details[0]
        capture("timeline-issues", ".runFilters button:last-child")
        issues = []
        web.page().runJavaScript("Array.from(document.querySelectorAll('.runTitle b'), n => n.innerText).join()", issues.append)
        QTest.qWait(150)
        assert issues == ["Gardening"], issues
        capture("timeline-back", ".timeline .backButton")
        with patch("src.account.account_name",return_value=None):
            geometry = w.geometry(), w.shell.geometry()
            w.toggle_settings()
            assert w.account.isVisible() and web.isHidden()
            QTest.qWait(100)
            assert (w.geometry(), w.shell.geometry()) == geometry
            assert w.grab(w.shell.geometry()).save(str(folder / f"{theme}-settings.png"))
            w.account.back.click()
            assert web.isVisible()
            assert (w.geometry(), w.shell.geometry()) == geometry
        capture("trivia","nav button:nth-child(2)")
        combined = []
        web.page().runJavaScript("""!!document.querySelector('.quizProgress') &&
            !!document.querySelector('.quizHistory') && !document.querySelector('.tabs') &&
            !document.querySelector('.footer .primary')""",
            combined.append)
        QTest.qWait(150)
        assert combined == [True], "Completed Trivia must show progress and history without a run button"
        preview_hover("day", ".bars > div:last-child")
        preview_hover("history", ".quizHistory summary")
        capture("history",".quizHistory summary")
        capture("garden","nav button:nth-child(3)")
        garden = []
        web.page().runJavaScript("""(() => {
            const page = document.querySelector('.gardenPage')
            return !!page?.querySelector('.gardenArt') && !!page.querySelector('.gardenVisit') &&
                page.scrollHeight <= page.clientHeight && page.scrollWidth <= page.clientWidth &&
                !page.querySelector('.fold.open') &&
                !!page.querySelector('.gardenSchedule > [role="switch"]') &&
                !document.querySelector('.footer .primary')
        })()""", garden.append)
        QTest.qWait(150)
        assert garden == [True], "The Gardening summary and controls should fit without scrolling"
        preview_hover("fold", ".foldButton")
        preview_hover("switch", ".gardenSchedule > .switch")
        capture("preferences",".foldButton")
        capture("debug",".section button:last-child")
        assert w.debug.isVisible() and web.isHidden()
        w.back.click()
        assert web.isVisible()
        capture("farm","nav button:nth-child(4)")
        preview_hover("launch", ".primary")
        capture("modes",".trigger")
        preview_hover("menu", ".menu button:nth-child(2)")
        capture("guide","nav button:nth-child(5)")
        assert w.pets.page == "Guide"
        if w.pets.library.step.get("trainingId"):
            saved = w.energy.state
            w.energy.state = Energy(rate=600).observe(0, int(time.time()))
            web.bridge.publish()
            capture("guide-waiting")
            waiting = []
            web.page().runJavaScript("""(() => {
                const page = document.querySelector('.guide')
                return !!page?.querySelector('.talentList') && !page.querySelector('.primary') &&
                    page.scrollWidth <= page.clientWidth
            })()""", waiting.append)
            QTest.qWait(150)
            assert waiting == [True], "Waiting for energy should hide Train and keep talents visible"
            w.energy.state = saved
            web.bridge.publish()
            if (web.bridge.snapshot()["pets"]["energy"]["pet"] or {}).get("runsNow"):
                capture("guide-options", ".guide .primary")
                capture("guide-ready", ".guidePlan .link")
        capture("goal",".tabs button:nth-child(4)")
        preview_hover("tab", ".tabs button:nth-child(2)")
        preview_hover("field", ".talents input")
        capture("choices",".talents input")
        choices = []
        web.page().runJavaScript("document.querySelectorAll('.suggestions button').length", choices.append)
        QTest.qWait(150)
        assert choices and choices[0] > 0
        web.page().runJavaScript("document.querySelector('.talents input').blur()")
        capture("gallery",".tabs button:nth-child(2)")
        if w.pets.library.pets:
            preview_hover("pet", ".pet")
            capture("detail",".pet")
            capture("back",".section button")
        lib = w.pets.library
        monitor = w.game_monitor
        monitor.setAttribute(Qt.WA_DontShowOnScreen)
        with patch("src.launcher_collection.QProcess") as process, \
                patch.object(lib, "record"), \
                patch("src.launcher_monitor.exclude_from_capture", return_value=True), \
                patch("launcher.QApplication.alert"), patch.object(w, "reveal", side_effect=w.show):
            worker = process.return_value
            worker.canReadLine.side_effect = [True, False, True, False]
            worker.readLine.side_effect = [
                b'{"progress":"Crusty Lorenzo - Opening Full Talent View..."}',
                b'{"error":"Could not verify the talent view button after hovering. No click was sent."}']
            web.page().runJavaScript("document.querySelector('.primary').click()")
            QTest.qWait(150)
            worker.start.assert_called_once()
            lib.read_output()
            assert monitor.timer.isActive() and not w.isVisible()
            assert monitor.grab().save(str(folder / f"{theme}-scan-widget.png"))
            lib.finished(1)
            assert monitor.notice_timer.isActive() and w.isVisible()
            assert monitor.grab().save(str(folder / f"{theme}-scan-notice.png"))
            capture("scan-failed")
            retry = []
            web.page().runJavaScript("document.querySelector('.primary').innerText", retry.append)
            QTest.qWait(150)
            assert retry and "Retry scan" in retry[0]
            monitor.dismiss()
        capture("family",".tabs button:nth-child(3)")
        assert w.pets.page == "Family tree"
        capture("guide",".tabs button:first-child")
        capture("home-back",".section .backButton")
        assert w.bot == "home"
        assert not w.process and not w.pets.library.worker
        with patch.object(w, "reload_launcher") as reload_launcher:
            web.page().runJavaScript("window.dispatchEvent(new KeyboardEvent('keydown',{ctrlKey:true,key:'r'}))")
            QTest.qWait(120)
            reload_launcher.assert_called_once()
        # Verify the run handoff and pinned prompt against a fake worker only.
        worker = Mock()
        worker.poll.return_value = None
        with patch("launcher.start_process",return_value=worker) as start, \
                patch("launcher.launcher_recent",return_value=Recent(10)), \
                patch.object(w.game_monitor,"present",return_value=True), \
                patch.object(w.log,"start_run"), patch.object(w, "reveal", side_effect=w.show):
            web.bridge.command("select", '"Trivia"')
            QTest.qWait(100)
            web.page().runJavaScript("document.querySelector('.primary').click()")
            QTest.qWait(250)
            start.assert_called_once()
            assert w.process is worker
            w.ask_reward("1")
            assert w.confirm.isVisible() and web.isHidden()
            w.stop()
            worker.stdin.write.assert_called_with("STOP\n")
            worker.poll.return_value = 0
            w.output.put(None)
            w.poll()
            assert web.isVisible() and not w.process
            capture("stopped")
        web.fallback()
        assert w.home.isVisible() and w.bar.menu.isVisible()
        w.close()
        w.deleteLater()
        QTest.qWait(120)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--theme", choices=("Dark", "Light"), default="Dark")
    parser.add_argument("--hover", action="store_true", help="Also check hover states offscreen")
    args = parser.parse_args()
    directory = Path(tempfile.gettempdir(), "w101-preview")
    directory.mkdir(exist_ok=True)
    QApplication.setAttribute(Qt.AA_ShareOpenGLContexts)
    app = QApplication(["preview"])
    app.setStyle("Fusion")
    for name in ("segoeui", "seguisb", "segoeuib"):
        QFontDatabase.addApplicationFont("C:/Windows/Fonts/" + name + ".ttf")
    render(app, directory, args.theme, args.hover)
