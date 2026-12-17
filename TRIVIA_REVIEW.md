# Trivia reliability update

This is an offline-reviewed working copy, not a live-validated bot. No account
login, quiz submission, reward claim, credential transfer, GitHub push, or local
Windows changes were performed while developing this update.

## Changes

- Run tracking is finalized on every exit, including initialization errors and interrupts.
- Run summaries include failures. Confirmed quizzes persist individually for automatic runs. The launcher uses a [20-hour estimate reported by players](https://www.reddit.com/r/Wizard101/comments/19a6goj/) from the last confirmation for a complete batch. The website determines actual eligibility.
- Page errors and missing visual elements no longer count as completed quizzes.
- Questions and answers match conservatively (case, whitespace, Unicode), not by
  80% word overlap. Unknown or ambiguous questions stop the run.
- A matched answer is required before submission; unchanged questions and failed
  transitions stop the run.
- Reward-flow failure propagates all the way to the run result. A visible return
  to the quiz flow is distinguished from independently verified currency credit.
- After both claim clicks, a delayed result prompts for review. The desktop
  keeps checking for the return screen while the user handles verification.
  Explicit confirmation applies only to that quiz. Stopping leaves it uncounted.
- Password prefixes and password length are no longer logged. Automatic sign-in uses the saved Windows credential or legacy configuration through
  field-bound Windows UI Automation. No real credential values were accessed during development.
- Failed clipboard copy cannot accidentally reuse old clipboard content.

## Verification

Run without desktop packages or credentials:

```sh
python -m unittest discover tests/offline -v
python -m compileall -q src/automation/trivia_automation.py src/utils/trivia_matching.py
```

The offline suite loads the actual class through AST while excluding imports
that open a display, load credentials, or write run history. It mocks all desktop
and network effects. This checks logic, not live recognition accuracy.

The existing `python run_tests.py` suite requires missing desktop packages in
this Linux workspace and is blocked at `pyautogui`. Its positioning tests also
reference old methods absent from the upstream class. It is not a passing full
suite. Upstream requirements.txt is empty; dependency installation has not been
invented or silently changed.

## Remaining live limitations

The current Windows implementation uses the installed Chrome executable and its
normal default profile, then drives pixels/clipboard with PyAutoGUI. Display
scaling, zoom, focus, and updated site layout may invalidate its templates.
Automatic sign-in now uses a conservative Windows UI Automation adapter on the
installed Chrome browser and existing normal profile. It obtains credentials
from Windows Credential Manager or legacy configuration at runtime; it does not transfer them to a
service, clipboard, source file, or log. The agent did not read the local .env.

Install the accessibility adapter in the existing Windows venv:

```sh
python -m pip install -r requirements-trivia-auth.txt
python main.py --type trivia --custom-only
```

The trivia bot matches the login form visually and checks the HTTPS document,
field types, and keyboard focus through Windows UI Automation. Live Windows
Chrome behavior has yet to be verified.

Both sign-in modes require Windows UI Automation. A Login click alone never
starts a quiz. The original Chrome window must show the exact trivia URL,
no visible challenge or login control, and a visible logout control on two
consecutive checks. Automatic mode also checks the configured account when
available. For manual sign-in, confirm the intended account yourself.

Automatic mode checks for a CAPTCHA only after the first Login click.
Complete the challenge in Chrome and leave the original tab in front. The
bot waits for the check to clear and activates one verified second Login
control if needed. It does not re-enter credentials or require a READY
prompt. A field or focus error stops the run. Only Manual mode uses READY.
Press F8 in the launcher or Ctrl+C in the terminal to stop.

Adapter API references: [pywinauto UIA wrapper](https://pywinauto.readthedocs.io/en/latest/code/pywinauto.controls.uiawrapper.html),
[Microsoft IUIAutomationElement](https://learn.microsoft.com/en-us/windows/win32/api/uiautomationclient/nn-uiautomationclient-iuiautomationelement).

The 12-question limit is retained as a bounded safety assumption. The script
stops if the layout/question flow differs; it does not guess or retry around a
site block. Already-completed quizzes currently cause a conservative stop if
the expected banner is absent, rather than assuming an unexplained page is safe.

No stealth capabilities were added. Site permission for unattended automation
has not been established. A live trial needs a supported Windows desktop, review of site rules, and
supervision for any automatic-login fallback or human-verification prompts.
