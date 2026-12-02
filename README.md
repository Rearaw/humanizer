# ESP32 HID Code Typer

ESP32-S3 acts as a composite USB keyboard + mouse, typing source code with human-like timing: word-length-dependent speed, random thinking pauses, function/block-sized pauses (10–120s), and probabilistic mouse actions (select/copy/paste, drag, scroll, wander).

## Hardware
- ESP32-S3 DevKit (native USB)
- Optional microSD module (set `USE_SD 1` in `src/config.h`)
- Optional stop button on GPIO0 (BOOT button works)

## Build
- Install PlatformIO.
- Edit `src/config.h`: WiFi creds, GitHub raw URL, pins.
- `pio run -t upload`

## Behaviour
- Loads source from GitHub (WiFi) → SD → Serial (paste then `<<<EOF>>>`).
- Parses into blocks/functions (brace-depth or indentation heuristic; fallback splits every 20 lines).
- Types each unit char-by-char; longer words type slower; thinking pauses every 5–12 words.
- After each unit: pause 10–120s scaled by unit size; ~40% chance of a mouse action during pause.
- Progress persisted in NVS; resumes after reboot if same file hash.

## Notes
- Emergency stop: press BOOT button (GPIO0 low).
- Use a focused editor window before starting.
- For private repos, add PAT to URL or fetch via SD.

## Python host typer (Windows + Interception)

`pytyper/` is a host-side port that injects keystrokes through the
[Interception](https://github.com/oblitum/Interception) driver, so no ESP32 is needed.

1. Install the driver once (Administrator), then reboot:
   `Interception\command line installer\install-interception.exe /install`
2. Install the Python dependencies for the interpreter you will actually run:
   `python -m pip install -r requirements.txt`
   (`flask`, `interception-python` and `pyclick`.)
3. Run it from a separate terminal, then focus the window that should receive the text:
   `python run_typer.py path\to\file.py`

### Options
- `--config` JSON config (defaults to `pytyper\config.json`; `SOURCE_PATH` lets you skip the positional argument).
- `--state` resume file (default `.typer_state.json`); a completed file restarts from the top.
- `--start-delay N` seconds before typing starts (default `START_DELAY_MS`), so you can focus the target window.
- `--keyboard N` / `--mouse N` pick specific Interception device numbers instead of the auto-detected ones.
- `--verify` checks every finished line in an editor (select → copy → compare with the source) and retypes any line that auto-complete or auto-brackets changed. It needs an editor window with a selection-based clipboard, so it is off for the CLI and on for the web UI.
- The `DRUNKEN_*` settings (typos, layout, randomness) also apply to the CLI, because they live in `config.json`; set them from the web UI's **Drunken** tab. The `ERGONOMICS_*` settings apply to the CLI in the same way (set them from the **Ergonomics** tab).

### Troubleshooting
- `ModuleNotFoundError: No module named 'interception'` - the selected Python (e.g. a uv interpreter) does not have the package; install it with that interpreter or select the one that does.
- `error: the following arguments are required: source` / `Source file not found` - pass a real file path, or set `SOURCE_PATH` in the config.
- Keys appear in the terminal instead of the editor - the terminal had focus; use `--start-delay` and click the editor.
- `Failed to capture input devices` - the driver is not installed/loaded; reinstall it and reboot.

## Web interface

The browser UI covers the whole flow: upload code, open it in VS Code, tweak settings, then type.

```powershell
python run_web.py                 # http://127.0.0.1:5000/ (opens a browser), LAN access on
python run_web.py --port 5055 --no-browser
python run_web.py --local         # 127.0.0.1 only, no remote control
```

- **Remote access (LAN, on by default)**: the server binds `0.0.0.0` and prints a token-protected link
  such as `http://192.168.1.20:5055/?token=...`. Requests from other devices need that token (via the
  URL, the `/login` page, or an `X-Auth-Token` header) while `127.0.0.1` stays open for this PC. Only
  the UI is remote: every keystroke is still injected into **this** computer.
- **Remote access card** in the UI always shows *This PC* (`<ip>:<port>`), the full link with the token
  and copy buttons, so you can type it on a phone/tablet without reading the terminal. With `--local`
  it shows the exact command to start the server with remote access instead.
- **Stable token**: the token is remembered in `~/.pytyper_token`, so a phone's bookmarked link keeps
  working after a restart. Use `--token <value>` (or `TYPER_TOKEN`) to pin your own.
- **Firewall**: at startup the typer checks inbound TCP on the port, tries to add a `Code Typer <port>`
  rule (needs an elevated prompt once) and otherwise reports whether an existing `python.exe` rule
  already allows it, or that the network is set to *Public* and needs to be switched to *Private*.
  `--no-firewall` skips the check. Only expose it on a network you trust.

- **Upload files or a whole folder** by drag & drop or with the pickers. Text/source files are kept (2 MB per file, 64 MB total); binaries and junk folders (`node_modules`, `.git`, `__pycache__`, ...) are skipped and reported.
- **Clone from GitHub** with `owner/repo`, `https://github.com/owner/repo` or `git@github.com:owner/repo.git` and an optional branch. It uses `git clone --depth 1` when Git is installed (it does not need to be on `PATH`) and otherwise falls back to downloading the repository ZIP from codeload.github.com. The `.git` folder is removed afterwards, so the clone becomes a normal typer workspace.
- **File browser** for folder uploads: expand the tree, filter, and click a file to preview it. Recommended source files (`.py`, `.cpp`, `.c`, `.h`, `.cs`, `.java`, `.js`, `.ts`, `.go`, `.rs`, ...) are highlighted; `.md`/`.json`/config files stay available with the *Recommended* toggle off.
- **Open in VS Code** detects the `code` CLI and creates a mirrored copy of the selected file inside `<workspace>/.retype/`, keeping the original name and relative path (e.g. `src/main.py` → `.retype/src/main.py`). It then runs
  `cmd /c cd /d "<workspace>/.retype" && code -n --disable-workspace-trust "<workspace>/.retype" -g "<copy>:1"`,
  so the editor shows exactly the original file name and the source is never modified. Without VS Code it creates the copy and opens Explorer instead.
- **Start typing** does the same preparation automatically if you have not opened a copy yet: it creates/opens the mirrored file, focuses *that* VS Code window (matched by `<file name> - .retype`, so a different VS Code window is never used), maximizes it instead of un-maximizing it, and switches it to **full screen** (or Zen mode, configurable) before the countdown ends. If the window cannot be found it waits and retries before giving up, and it never types into a different app. The window mode and retry delay are settings.
- **Auto-complete protection**: opening a copy writes `<workspace>/.retype/.vscode/settings.json`, which turns off quick suggestions, accept-on-enter, inline suggestions, parameter hints, auto-closing brackets/quotes, auto-indent and format-on-type for that folder. On top of that, every new line is selected (Home ×2 → Shift+End) before the first source character is typed, so any auto-indentation or auto-completed text on that line is replaced by the source's exact text instead of being doubled. *Verify typed lines* then re-reads every finished line (Home ×2 → Shift+End → Ctrl+C) and compares it with the source; anything the editor added (a stray bracket, an accepted suggestion, extra indentation, auto-complete replacing a word) is deleted and retyped `VERIFY_RETRY_EXTRA_MS` slower, up to `VERIFY_MAX_RETRIES` times. While that is on, mouse clicks and drags are skipped during block pauses (movement and the wheel still happen) so the caret stays at the end of the typed text. The Current-run card counts these fixes.
- **Thinking scroll**: short "thinking" pauses can also nudge the mouse wheel (`Scroll while thinking`, 20 % by default) so the pause looks like reading.
- **Drunken typing** (new **Drunken** settings tab): some words are finished with a mistake — the key next to the intended one on your layout (`a` → `o` on Dvorak), two swapped letters (`teh`), a dropped letter or a doubled letter — then the typer pauses, backspaces over the word and types it correctly. Mistakes are random but skewed to long words, never swap letters with digits (or pick characters the driver cannot type), and the tab shows the effective rate plus a **Preview typos** list. Settings: keyboard layout (`Dvorak`, `QWERTY`, `Colemak`, `AZERTY`; typos, and the fallback for ergonomic timing), randomness (`Low` ≈ 2 %, `Medium` ≈ 5 %, `High` ≈ 10 %, `Extreme` ≈ 18 % for average words, hard-capped at 30 % after the long-word boost), long-word bias/threshold, which mistake kinds are allowed, the "notice" pause and the slower retype delay. The Current-run card counts them as *typos* (with a live typos/words rate), and the **Ergonomics** tab shows how much the current typo rate lowers effective WPM.
- **Ergonomic timing** (new **Ergonomics** settings tab): typing speed is set in **WPM** (five characters count as one word). The model centres hand-travel costs around that average, so 60 WPM really produces about 60 WPM of clean typing while individual keys still speed up or slow down. Reaching across the keyboard (`a` → `9`) is slower than a short hop (`a` → `i`), same-finger pairs (`e` → `d`, `f` → `v`) are slower than alternating hands, the number row and Shift add extra time, and repeated keys (`ll`, `ee`) and repeated words are faster. The tab auto-detects the active Windows keyboard layout (Dvorak, QWERTY, Colemak or AZERTY) and falls back to the **Keyboard layout** setting when detection is unavailable; a **Refresh timing** table shows the result for representative pairs. Also included: per-word speed variation (words arrive in bursts), a configurable punctuation pause, and gradual session fatigue. The *Ergonomic strength* slider scales all of it, and turning *Ergonomic timing* off gives a flat WPM rhythm. Drunken typos are included in the effective WPM shown in the tab, together with thinking pauses, block pauses and line verification. Old `config.json` files that only contain `BASE_CHAR_DELAY_MS` are converted to an equivalent WPM when loaded.
- **+ File / + Folder** create new entries inside the uploaded workspace (the same thing `type nul > file` / `mkdir` would do in cmd; VS Code's own `Ctrl+N` / `Ctrl+Shift+P` work as usual).
- **Start / Pause / Resume / Stop** run the typer in the background; progress and resume state live inside the uploaded workspace, and the last upload is restored when the server restarts.
- **Human mouse movement** is generated with [pyclick](https://pypi.org/project/pyclick/) (`HumanCurve`):
  the curve is computed first, densified so no two samples are farther apart than *Mouse path
  resolution* (6 px by default), and then followed point by point as absolute `MOUSE_MOVE_NOCOALESCE`
  strokes with an eased speed profile (slow at the ends, quicker in the middle). The cursor accelerates
  along the path instead of teleporting, Windows cannot merge the samples away, and the last stroke lands
  exactly on the requested pixel.
- Settings are split into **Basic**, **Advanced**, **Ergonomics** and **Drunken** and saved to `pytyper/config.json`.

### Queue, sessions and estimated time

The **Queue** card turns the typer into a small scheduler:

- A **session** is an ordered group of files plus a **break** after the session. A queue is an ordered list of sessions.
- Add files with the checkboxes in the tree, the `＋` button on a file/folder, or **Add selected**. Files are added to the active session; click a session to make it active.
- Every file has its own **file pause** and every session has its own **break**, both written as random **min–max ranges** and chosen fresh on each run. The queue is stored in `<workspace>/.typer_queue.json`.
- A file can also be divided into **segments** (1–50). The queue splits the file by estimated typing time and gives every segment except the last its own **min–max break range**. A 1-hour file set to 3 segments therefore types roughly 20 minutes, takes a segment break, types the next 20 minutes, and so on. Progress is saved after every block, so stopping and resuming continues in the right segment.
- After the last file of a session, the **session break replaces** that file's pause. There is no break after the final session.
- **Start queue** runs the sessions and files in order. It opens each `.retype` copy in the same VS Code window, truncates a copy when the file starts from zero, resumes a partly typed file from its saved block (after checking that the copy still matches), and skips files that are already done.
- If the VS Code window is not found before a file, the run waits `VSCODE_RETRY_DELAY_MS` (3 minutes by default) and tries again, up to `VSCODE_RETRY_ATTEMPTS` total attempts. Pause and Stop still work during the wait.
- Missing, empty and fully unsupported files are marked **skipped** with a message; they do not stop the queue.
- **Pause** freezes typing, segment breaks, file pauses, session breaks and window retry waits. **Stop** aborts the run and keeps the current file's progress. **Reset progress** makes the queue start every file from the top again, and **Clear** removes all sessions.
- Estimates are shown **per file**, **per session** and **for the whole queue**, split into typing time, segment breaks, file pauses and session breaks. They use the same ergonomic timing, thinking/block pauses, typo correction and line-verification model as the real run, with the midpoint of each random range. Each row also shows the **total line count and how many lines are left** (partial progress is taken from the saved block position). A live ETA and live remaining-line count are shown while the queue is running.
- **Unsupported characters never stop a run.** Smart quotes, dashes, ellipses and non-breaking spaces are normalised to ASCII; anything the driver still cannot press (emoji, accented letters, arrows, ...) is skipped and counted. The preview, queue rows and Current-run card show the number of skipped characters. *Normalize unsupported characters* is in the **Advanced** tab.

### Recommended settings

The defaults now ship as the *Natural* preset, and there are *Fast* and *Careful* presets in the UI:

| Setting | Value | Why |
| --- | --- | --- |
| Typing speed | 60 WPM | About 300 clean characters/min; drunken typos and pauses lower the effective rate |
| Thinking pause | 250–1100 ms | Short, natural hesitations after words |
| Block pause | 6–45 s | Long enough to look like reading, short enough to finish a file |
| Mouse activity | 25 % | Fewer accidental selections/pastes while you work |
| Mouse movement | 450 ms, 45 pyclick points, 2 knots | Smooth curved path that reaches the target |
| Mouse path resolution | 6 px | Follows the pyclick curve closely so the cursor never jumps |
| Drunken typing | On, Dvorak, Medium (~5 %), 50 % long-word bias | Random neighbour/swapped/dropped/doubled letters that get fixed right away (capped at 30 %) |
| Ergonomic timing | On, auto-detect layout, 100 % | Hand-travel-aware keystrokes: far keys and same-finger pairs slower, repeats and alternating hands faster |
| Scroll while thinking | 20 % | Occasional wheel nudge during a thinking pause |
| Pause after Enter | 50 ms | Lets the editor settle on the new line before the next one starts |
| Verify typed lines | On (100 ms extra, 2 attempts) | Catches auto-complete, auto-brackets and auto-indent drift |
| Normalize unsupported characters | On | Turns typographic punctuation into ASCII and skips anything the driver cannot press instead of stopping the run |
| VS Code window | Full screen | Fills the display with no title/menu bar (*Zen mode* hides the editor chrome, *Leave as is* only maximizes) |
| Window retry | 2 attempts, 3 min wait | If VS Code is not found, wait and try again instead of failing immediately |
| Start countdown | 5 s | Time to switch to VS Code |
| Words between thoughts | 4–10 | Natural rhythm |

*Fast* is for quick runs (`90 WPM`, `2.5–15 s` block pauses), *Careful* is slower (`40 WPM`, `10–70 s`).
