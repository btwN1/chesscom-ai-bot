<div align="center">
  <img src="assets/banner.png" alt="CHESS BOT — chess.com AI Bot by btwN1" width="100%">

  <h1>Chess.com AI Bot</h1>

  <p><strong>Stockfish 19 plays chess.com computer bots for you — inside your real Yandex Browser profile, from a neon Windows control panel.</strong></p>

  <p>
    <img alt="Windows 10/11" src="https://img.shields.io/badge/Windows-10%20%2F%2011-0078D4?logo=windows&logoColor=white">
    <img alt="Python 3.10+" src="https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white">
    <img alt="Stockfish 19" src="https://img.shields.io/badge/Stockfish-19-ff2e88">
    <img alt="License MIT" src="https://img.shields.io/badge/License-MIT-b6ff3b">
    <img alt="100% local" src="https://img.shields.io/badge/Runs-100%25%20locally-22a6c4">
  </p>

  <p>
    <a href="#quick-start"><b>Quick start</b></a> &nbsp;·&nbsp;
    <a href="#controls">Controls</a> &nbsp;·&nbsp;
    <a href="#how-it-works">How it works</a> &nbsp;·&nbsp;
    <a href="#faq">FAQ</a> &nbsp;·&nbsp;
    <a href="README.ru.md"><b>Русский</b></a>
  </p>
  <p>
    <strong>Problems, cooperation, help:</strong> <a href="https://t.me/OGshizik">Telegram @OGshizik</a>
  </p>
</div>

---

**CHESS BOT** is a local auto-player for chess.com computer games. It attaches to the Yandex Browser you already use, reads the board straight from the page, asks Stockfish 19 for a move, waits a human-like moment and clicks the pieces. Press **СТАРТ** and watch; press **СТОП** and take over. Turn on **БЕЗ ОСТАНОВКИ** and it plays a whole series of games by itself, pressing *Rematch* / *Play* between games.

No cloud, no account, no browser extension, no downloaded Chromium. Everything runs on your PC.

## Quick start

**One download and three steps — no Python commands needed.**

| Step | What to do | What happens |
|:---:|---|---|
| **1** | Install **Python 3.10+** (tick **Add python.exe to PATH**) and **Yandex Browser**. Open Yandex once so it creates a profile. | Python runs the app; Yandex keeps your chess.com login and is used as the real browser. |
| **2** | Press **Code → Download ZIP** above, then extract the folder anywhere. | You get `chess_app.py`, `chess_bot.py`, `start_chess_bot.bat`, and the other files. |
| **3** | Double-click **`start_chess_bot.bat`**. | On first launch it creates `.venv`, installs the two Python packages, downloads Stockfish 19 (~80 MB) from the official GitHub release and opens the neon panel. |

> **What happens to my browser?** The app creates a local junction `yd_main` to your main Yandex profile (`%LOCALAPPDATA%\Yandex\YandexBrowser\User Data`) and restarts Yandex with `--remote-debugging-port=9222`. Open tabs are restored and your chess.com session stays signed in. Your passwords are never read or copied.

**First game:**

1. Wait for the log line `Яндекс подключён (CDP :9222) — можно жать СТАРТ`.
2. Yandex opens `chess.com/play/computer` on a cold start. Pick a computer opponent. In single-game mode press its **Play** button yourself; in auto mode the bot presses it for you.
3. Optional: switch **БЕЗ ОСТАНОВКИ** on and set **ПАРТИЙ** (games; `0` = endless).
4. Press **СТАРТ** and watch the log. Press **СТОП** at any time — the game stays on the board and you can finish it yourself.

<p align="center">
  <img src="assets/screenshot.png" alt="CHESS BOT neon control panel" width="620">
</p>
<p align="center"><sub>The neon control panel: engine status, settings, auto-series toggle and live move log.</sub></p>

<details>
<summary><b>Manual setup / run from source</b></summary>

```bat
git clone https://github.com/btwN1/chesscom-ai-bot.git
cd chesscom-ai-bot
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

Then either run `setup.bat` (it downloads Stockfish 19 for you) or download
`stockfish-windows-x86-64-universal.zip` from the [official Stockfish releases](https://github.com/official-stockfish/Stockfish/releases/tag/sf_19),
put the `.exe` in this folder and rename it to `stockfish.exe`. Run the app with `python chess_app.py` or `start_chess_bot.bat`.

Playwright is used only to attach to your installed Yandex via CDP, so `playwright install` and its browser downloads are **not** needed.

</details>

## Features

- **Plays computer bots end to end.** Finds the board DOM, converts it to a FEN, plays legal moves by clicking piece squares, handles promotions and check evasion, and detects checkmate / resign modals.
- **Human-like Stockfish 19.** Configurable Skill 0–20, a 5% chance to pick a near-best move within 40 centipawns, and a random 1.2–5.5 s pause before every move. The default Skill 15–18 range is tuned for roughly 85–90% accuracy against computer bots.
- **Auto-series ("БЕЗ ОСТАНОВКИ").** After each game it presses *Rematch* / *New game* → *Play*, waits for the new board and stops after the chosen number of games (`0` = never stop until you press **СТОП**). A progress bar and `СЕРИЯ x / y` counter keep score.
- **Real Yandex profile, no copy.** Uses your actual `browser.exe` and `User Data` folder over the DevTools protocol on port 9222, so you stay logged in and nothing extra is installed into the browser.
- **Self-healing by design.** A position is accepted only after two identical snapshots containing exactly one king per side. Failed clicks are retried and never mark a position as handled. If Stockfish crashes, exits or hits a bad FEN, it restarts itself. If the tab or browser disappears, the app reconnects without asking for STOP + START.
- **Optional post-game review.** The `НИК НА CHESS.COM` field activates an accuracy report (accuracy, average centipawn loss, inaccuracies / mistakes / blunders for both sides) via the public chess.com archive and local Stockfish. Computer games never reach that archive, so the report is skipped for them.
- **Everything local.** Settings live in `settings.json` next to the app; engine, board logic and UI all run on your machine.

## Controls

The UI is in Russian; here is what each control does.

| UI label | Meaning | Default |
|---|---|---|
| **SKILL 0–20** | Stockfish Skill Level. `15–18` targets human-like ~85–90% accuracy against weaker bots; `20` is maximum strength; low values play deliberately weakly. | `15` |
| **НЕТОЧНОСТЕЙ %** | Chance that the move is chosen from Stockfish's MultiPV alternatives within 40 cp of the best move. Adds human-looking slips. | `5%` |
| **ЗАДЕРЖКА ОТ / ДО** | Random delay range before each move, in seconds. | `1.2` / `5.5` |
| **НИК НА CHESS.COM** | Optional chess.com nickname for the public-archive accuracy report. Leave empty if you only play computer bots. | empty |
| **БЕЗ ОСТАНОВКИ** | Auto-series mode: start the next game and keep going without user input. Off = single game, then wait. | off |
| **ПАРТИЙ** | Number of games in a series. `0` = endless. Only active when **БЕЗ ОСТАНОВКИ** is on. | `10` |
| **СТАРТ** / **СТОП** | Start the bot / stop it safely at any moment. | — |

All values except the series counter are saved to `settings.json` when you flip the toggle or press **СТАРТ**.

> **Accuracy note.** "85–90%" is a tuning target, not a guarantee: final accuracy depends on the opponent, the position and your Skill / inaccuracy / delay values. Against a weak bot with Skill 15, 5% inaccuracies and `1.2–5.5 s` delays, games look fast and confident without perfect-engine precision. Raise Skill to 20 for maximum strength.

## How it works

<p align="center">
  <img src="assets/architecture.svg" alt="Architecture: Yandex Browser → Playwright DOM reader → python-chess validation → Stockfish 19 → mouse clicks" width="100%">
</p>

1. **Connect.** The app ensures Yandex is running with CDP on `127.0.0.1:9222`; Playwright attaches to that browser and picks the active chess.com tab.
2. **Read twice.** A JavaScript probe extracts every visible piece, the board rectangle, flip state, clocks, lobby screen and game-over modal from the DOM. The bot accepts a position only when two consecutive snapshots match and both kings are present.
3. **Validate.** `python-chess` builds the position, guesses castling rights, rejects inconsistent snapshots (for example, the opponent's king in check on our turn) and checks that the chosen UCI move is legal.
4. **Choose.** Stockfish 19 evaluates the FEN with MultiPV 4. With a small probability the bot picks a slightly inferior line inside the allowed centipawn window; otherwise it plays the best move.
5. **Move like a person.** It sleeps for a random delay, re-reads the board to make sure nothing changed, clicks the from- and to-squares (and the promotion queen if needed), then waits for the DOM to settle on the new position. Up to three attempts per move.
6. **Handle the end.** A visible game-over modal increments the series counter, optionally runs the review, and — in auto mode — presses *Rematch* / *New game* → *Play* until the series limit is reached.

**Reliability details baked in:** the Stockfish wrapper uses a re-entrant lock and raises on EOF instead of spinning forever, restarts the engine on `evaluate` / `choose` failures, and never passes a kingless FEN to the engine. The GUI runs a supervisor loop that restarts the engine or reconnects CDP after a crash, closed tab or missing board, without resetting your session.

## Live-tested scenarios

These checks were run in real games against chess.com computer bots, not just unit mocks.

| Scenario | Result |
|---|---|
| Check evasion | Opponent played `Bc3+`; the bot replied `bxc3` (`CHECK_EVASION_OK`) and won with `Qg7#`. |
| Auto-series | Two games back-to-back against a computer bot: pressed *Rematch* automatically after game 1, stopped itself after game 2 with `series_done` (2/2). |
| GUI end-to-end | Toggle ON, 1 game, **СТАРТ** → bot started from the result modal, played the full game, status `серия завершена · 1 из 1`, counter `СЕРИЯ 1 / 1`, buttons reset. |
| Engine recovery | The Stockfish process was killed mid-session → restarted itself and returned a move in 0.34 s. |
| Clean first launch | Fresh folder without `yd_main` / `settings.json`: the app recreated the junction, launched Yandex with CDP `:9222`, engine ready. |

## FAQ

**Is this allowed on chess.com?**
Use it only against **computer bots** (`/play/computer`), as this project is designed to. Using an engine in online games against people violates chess.com Fair Play rules and can get your account banned. You take full responsibility for how you use it.

**Does it play rated or online human games?**
No by default and not recommended. The app opens `/play/computer`. The engine can technically follow any chess.com board on screen, but online engine assistance is cheating — don't do it.

**Why did Yandex restart when I launched the app?**
A normal Yandex session does not expose the DevTools port. If Yandex is already open without CDP, the app closes it gracefully and relaunches it with `--remote-debugging-port=9222 --restore-last-session`, so tabs come back. If Yandex is already listening on 9222, it is reused as is.

**The log says "нет движка" / "не найден stockfish.exe".**
Run `setup.bat` (or `start_chess_bot.bat` again) — it downloads Stockfish 19 from the official GitHub release and verifies it. Check your internet connection and antivirus if the download is blocked.

**The log says "не нашёл профиль Яндекса".**
Open Yandex Browser once, close it and press **СТАРТ** again (or restart the app). The default profile folder must exist at `%LOCALAPPDATA%\Yandex\YandexBrowser\User Data`.

**The log says "не найден Яндекс Браузер".**
Install Yandex Browser from [browser.yandex.ru](https://browser.yandex.ru/) and launch it once. The app searches the registry and standard install paths, so custom installs are found too.

**Why is post-game review skipped?**
Games against computer bots are not published in the public chess.com archive. The review uses that archive, so it only runs for games that appear there. This is expected for bot games.

**Does it work on macOS or Linux?**
No. It is Windows-only: it uses Yandex's Windows profile, `mklink /J` junctions, `taskkill`, `CREATE_NO_WINDOW` and the DWM title bar.

**Does setup need Playwright browsers?**
No. `playwright` is installed as a Python package only to connect over CDP to the Yandex you already have.

**Windows SmartScreen / antivirus warns about the `.bat` files?**
`setup.bat` and `start_chess_bot.bat` are plain text scripts — open them in Notepad to inspect. They install Python packages with `pip` and download Stockfish from `github.com/official-stockfish/Stockfish/releases`. If Windows blocks a ZIP downloaded from the internet, right-click the ZIP → **Properties** → **Unblock** before extracting.

**How do I change strength or make the bot slower?**
Adjust Skill, inaccuracy percentage and delays in the panel before pressing **СТАРТ**. Higher delay range = slower, more deliberate play; `0` inaccuracies = no intentional slips.

## Project files

```text
chesscom-ai-bot/
├─ chess_app.py           neon tkinter control panel + supervisor loop
├─ chess_bot.py           Playwright CDP → DOM board → Stockfish → clicks, auto-series
├─ review.py              optional post-game accuracy report (public archive + Stockfish)
├─ setup.bat              one-time setup: .venv, pip packages, Stockfish 19
├─ start_chess_bot.bat    launcher; runs setup.bat automatically when needed
├─ requirements.txt       playwright, chess
├─ assets/                banner, architecture diagram, panel screenshot
├─ README.md              English docs (this file)
├─ README.ru.md           Russian docs
├─ LICENSE                MIT
└─ .gitignore             keeps local engine, profile link, settings and caches out of git
```

Created locally and **never** committed: `.venv/`, `stockfish.exe`, `yd_main/` (junction to your Yandex profile), `settings.json`, `__pycache__/`, logs.

## License & credits

Project code is released under the [MIT License](LICENSE) © 2026 btwN1.

- [Stockfish](https://stockfishchess.org/) 19 — GPLv3. The binary is downloaded from the [official release](https://github.com/official-stockfish/Stockfish/releases/tag/sf_19) by `setup.bat` and is not bundled in this repository.
- [python-chess](https://python-chess.readthedocs.io/) — GPLv3, installed as a dependency.
- [Playwright for Python](https://playwright.dev/python/) — Apache-2.0, installed as a dependency.
- chess.com is a trademark of Chess.com, LLC. This project is not affiliated with or endorsed by Chess.com.

> **Fair Play notice.** This bot exists for playing computer bots, learning automation and having fun with a hobby project. Do not use engine assistance in online games against other people — it ruins the game for them and risks your chess.com account.

<div align="center">
  <sub>Built by <a href="https://github.com/btwN1">btwN1</a> · if the bot won you a game, leave a star ⭐</sub>
</div>
