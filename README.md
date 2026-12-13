# W101 Bot Launcher

On Windows, double-click **Launch W101.bat**. The launcher uses the project's
`venv` or `.venv` and opens on **Trivia**. Opening the launcher does not run a bot.
Click the bot name to switch bots. Drag the top bar to move the window.
The window expands when you open **Activity** or need to confirm sign-in.

## Run trivia

1. Pick **Automatic** to try the existing local sign-in or **Manual** to sign in yourself in Chrome.
2. Choose a start delay and click **Launch Trivia**. The window minimizes and the bot opens Chrome. Keep the trivia tab in front and let the bot control the mouse and keyboard.
3. If a CAPTCHA appears after Login, complete it yourself in Chrome. Click **Finish login** in the launcher and bring the original trivia tab back to the front within five seconds. If the challenge is still visible, the bot pauses again. If the site still requires Login and the filled form can be verified, the bot can submit it once after your confirmation.
4. For manual sign-in, sign in at [Wizard101 Trivia](https://www.wizard101.com/game/trivia), check the account, click **I’m signed in** and focus that tab within five seconds.

Both paths require the Windows accessibility adapter. Before opening any quiz,
the bot checks the original Chrome window, exact trivia URL, absence of a
visible challenge and presence of a logout control. Automatic sign-in also
checks the configured account when available. If those checks fail, the bot
waits for help or stops. It never solves a CAPTCHA.

Press **F8** during the countdown or a run, or restore the window and click **Stop**.
The bot may take a moment to finish its current action. The launcher reopens
when the bot exits. Expand **Activity** for the log. It opens automatically
on failure. Stopping leaves the browser and game open.

Trivia can submit answers and attempt to claim rewards. Stay present and review
the site's rules before running it. A completed run does not verify the account
balance. See [the trivia review](TRIVIA_REVIEW.md) for limitations.

## Troubleshooting a run

Open **Activity** and select a step for its event code and source location.
After the run, use **Copy details** to share the diagnostic events. The button
stays disabled during automation because the bot uses the clipboard.
The latest run is also saved in `logs/launcher-latest.jsonl`. This report
uses predefined descriptions and excludes raw browser text, credentials,
clipboard content and exception messages. The separate daily Python log
has more detail and may contain local paths. Review it before sharing.

## Other bots

**Gardening** navigates to the garden and checks, tends, harvests or replants crops.
**Farming** runs battles continuously until stopped. For either bot, choose one of these modes.

| Run mode | What it does |
| --- | --- |
| Full workflow | Starts the game, signs in and runs the bot |
| Already in game | Skips startup and runs the bot in the current game window |
| Game startup only | Starts the game and signs in without running bot tasks |

The launcher saves the delay and per-bot selections in `data/launcher.json`.
Account details stay in the existing local environment or `.env`. The launcher
doesn't edit them. Advanced bot settings are in [config](config/README.md).

## Setup and command line

If you already run the bots, install the launcher's Qt dependency in the same
environment with `.\venv\Scripts\python.exe -m pip install -r requirements-launcher.txt`.
For a fresh setup, install Python and Chrome, then run these commands from
PowerShell in the repository.

```powershell
python -m venv venv
.\venv\Scripts\python.exe -m pip install pyautogui pyperclip pillow opencv-python numpy pytesseract psutil pyyaml python-dotenv colorama
.\venv\Scripts\python.exe -m pip install -r requirements-launcher.txt
.\venv\Scripts\python.exe -m pip install -r requirements-trivia-auth.txt
.\venv\Scripts\python.exe launcher.py
```

The last install adds the Windows accessibility adapter for trivia.
For game workflows, configure the launcher path and credentials
using `env.example` as a guide. OCR features also use the Tesseract executable.

For direct trivia startup, double-click **run_trivia_bot.bat** or run
`.\venv\Scripts\python.exe main.py --type trivia --custom-only`. Add
`--manual-login` to skip automatic sign-in. For the offline tests, run
`.\venv\Scripts\python.exe -m unittest discover tests/offline`.
