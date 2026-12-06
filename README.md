# Steady Pomodoro for Anki

A quiet, customizable Pomodoro timer & study focus companion for Anki's reviewer, forked/cloned and extended from AnkiWeb add-on [`1910196240`](https://ankiweb.net/shared/info/1910196240).

## Features

- **Timer & Card Modes**: Focus by countdown timer or global card target across all decks, with optional menu bar counter (`[X/Y]`).
- **Look & Answer Feedback**: Independent positioning for the floating timer pill and edge progress thread (top or bottom), custom colors, smooth thickness bounce & configurable glow on answer buttons (`Again / Hard / Good / Easy`).
- **Break Cover & Safe Controls**: Calming full-screen break cover with quotes/facts/custom messages, ambient offline synthesized sounds, and optional mini-games (Minesweeper, Snake, Daily Word).
- **Undo Tolerance Window & Auto-Sync**: Configurable buffer at the start of a break where Undo remains active before full lock and optional AnkiWeb-only sync (`sync_collection` without triggering AnkiHub deck syncs).
- **Quick Triple-Space Skip**: Optional 3× rapid Spacebar press on the break screen to skip straight back to focus (syncing first if still inside the tolerance buffer).
- **Break End Modes**: Immediately return to review, stay on a blinking `0:00`, or switch to an Overtime Stopwatch (`+mm:ss`) until you click to resume.
- **Multi-Bot Telegram Notifications**: Configure multiple Telegram bots, each with its own template, relative timing offset (before/at/after break end), optional heads-up, and second reminder (automatically cancelled if you resume studying).
- **Persistent Session Log & Progress Chart**: Saves daily progress across Anki restarts (`user_files/session_state.json`), provides a **Log** tab & menu viewer, and visualizes daily completion + stacked session bars (`Again / Hard / Good / Easy`) with click / `Cmd+Click` multi-session selection and a retention sparkline on the break screen.
- **USMLE/NBME Qbank Break Quiz Mode (optional)**: Practice 5-option single-best-answer clinical vignettes generated from your reviewed cards (`N/2..N` questions) in a split-view panel (auto-pauses and resumes the break timer), with prompt-cache-friendly ordering, custom Anki search pre-filtering, programmatic Note ID verification, smart recycling of unanswered quizzes, clickable `Note #N` links, and a full **Quiz Bank…** manager.
- **Optional Prayer-Time Pauses**: Offline prayer-time calculation and automatic study pauses.

## Installation

### Option 1 — `.ankiaddon` Release (Recommended)
1. Download the latest `.ankiaddon` file (e.g. `steady_pomodoro-v0.2.0.ankiaddon`) from the [Releases](https://github.com/atturk/anki-SteadyPomodoro/releases) page.
2. Double-click the file or open **Anki → Tools → Add-ons → Install from file…** and restart Anki.

### Option 2 — From Source
Clone this repository into your Anki `addons21` directory and restart Anki.

## Configuration
Open **Tools → Steady Pomodoro → Settings…** inside Anki (all personal settings and tokens are stored locally in `meta.json` and `user_files/`, which are excluded from git).
