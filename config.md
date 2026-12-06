Use **Tools → Steady Pomodoro → Settings…** for a friendlier settings window.

- `card_mode`: use a card target instead of a countdown timer for focus sessions (breaks stay timed).
- `card_target`: number of cards per focus session when `card_mode` is on.
- `menubar_counter`: show `[X/Y]` (during focus) or `[Break]` (during breaks) in Anki's top menu bar when `card_mode` is on.
- `focus_minutes`, `short_break_minutes`, `long_break_minutes`: phase lengths.
- `sessions_before_long_break`: focus sessions before a long break.
- `auto_start_on_review`: start the focus timer when a card is shown (unless you paused it yourself).
- `auto_start_breaks` / `auto_start_focus`: roll into the next phase automatically.
- `pause_when_leaving_review`: pause when you go back to the deck list.
- `allow_pause`: set to false to lock pause, skip and restart while a focus session runs.
- `pause_penalty` / `pause_penalty_minutes`: add time to the current focus session each time you pause it. Prayer and automatic pauses don't count.
- `position`: `bottom-right`, `bottom-left`, `top-right`, `top-left`, or `custom` (wherever you last dragged it).
- `thread_position`: `bottom` or `top` (edge where the progress line attaches, independent of the floating bar position).
- `custom_position`: filled in automatically when you drag the timer.
- `draggable`: drag the timer anywhere on the review screen.
- `size`: timer size as a percentage (50–250).
- `idle_opacity`: how visible the timer is when you're not hovering it (5–100).
- `focus_color` / `break_color` / `overtime_color`: any CSS colour such as `#5b7fa6`. Leave empty to follow Anki's light/dark theme.
- `answer_feedback`: briefly bounce and glow with the answer button's colour when you answer a card.
- `answer_feedback_target`: `both` (progress line and floating bar), `thread` (progress line only) or `pill` (floating bar only).
- `glow_size`: height and spread of the answer glow as a percentage (25–200).
- `again_color` / `hard_color` / `good_color` / `easy_color`: colours used for each answer button's feedback pulse.
- `show_time`: set to false to show only the dot and the progress thread.
- `show_thread`: the hairline progress line along the edge of the review screen.
- `break_screen`: a calm cover over the card during breaks. While it's up, review actions are locked.
- `break_tolerance_seconds`: extra tolerance seconds at the start of a break during which the colon blinks and you can still Undo your last card before the break countdown and full lock begin (0 turns it off).
- `auto_sync_on_break`: automatically sync with AnkiWeb when a break begins (after the tolerance window).
- `triple_space_skip`: press Space 3× quickly during a break to skip it (syncing first if still inside the tolerance window and `auto_sync_on_break` is on).
- `break_end_action`: `return` (Return to review screen immediately), `blink` (Blinking 0:00), or `stopwatch` (Overtime Stopwatch).
- `chime`: a soft two-note chime when a phase ends.
- `focus_coach`: watches your review cards during focus. If your accuracy and speed both drop clearly (never in the first 10 minutes), the timer shows "Focus is slipping · Break now". In the last minute of a sharp session it offers "+5 min". The break screen says when you started slipping, and on long breaks it points out patterns across your last two weeks.
- `shortcut`: start/pause from anywhere in the main window.

**Break screen.** Easiest to set up in Settings → Breaks.

- `your_name`: used to personalise the break messages.
- `message_mode`: `mix` (rotate between `message_types`), or just one kind: `inspiration`, `islamic`, `roast`, `facts`, `custom` (only your own), or `off`.
- `message_types`: used by `mix`; any of `inspiration`, `islamic`, `roast`, `facts` (history and niche facts).
- `custom_messages`: your own messages; `{name}` is replaced with your name.
- `break_stats`: show stats from the focus session you just finished (cards, retention, time per card, new cards, the Again/Hard/Good/Easy split, today's totals, and how many cards are left in the deck with roughly how many sessions that is).
- `break_games`: show Minesweeper, Snake or the Daily word on the break screen (needs `break_screen`). Unfinished games carry on at your next break.

**Background sound (optional, off by default).** Easiest to set up in Settings → Sound.

- `sound`: `off`, `rain`, `storm` (rain & thunder), `waves`, `wind`, `fire`, `white`, `pink` or `brown`. Every sound is generated on your computer as it plays, so it works offline and nothing is downloaded.
- `sound_volume`: 0–100.
- `sound_during`: `breaks` (default, keeps card audio clear) or `both` (focus sessions and breaks).
- It fades in and out, stays quiet while the timer is paused or during a prayer pause, and the speaker icon on the break screen mutes it for that break.

**Prayer-time pauses (optional, off by default).** Easiest to set up in Settings → Prayer times.

- `prayer_breaks`: turn prayer pauses on. While a pause is running, answering cards is blocked and the timer is paused.
- `prayer_city`, `prayer_latitude`, `prayer_longitude`: your location. Times are calculated offline and shown in your computer's time zone.
- `prayer_method`: `mwl`, `moonsighting`, `isna`, `egypt`, `karachi`, `makkah`, `dubai`, `qatar`, `kuwait`, `singapore`, `turkey` or `tehran`.
- `prayer_asr`: `standard` or `hanafi`.
- `prayer_high_latitude`: `middle`, `seventh` or `angle` (only matters far from the equator).
- `prayer_list`: which prayers pause your reviews.
- `prayer_break_minutes`: how long the pause lasts.
- `prayer_delay_minutes`: start the pause this many minutes after the adhan.
- `prayer_heads_up_minutes`: show a quiet note this many minutes before (0 turns it off).
- `prayer_allow_end_early`: show an "I've prayed" button.
- `prayer_adjust`: minutes to add or subtract per prayer, to match your local mosque.

**Telegram notifications (optional, off by default).** Easiest to set up in Settings → Telegram.

- `telegram_enabled`: notify you via your own Telegram bot when a break ends naturally.
- `telegram_bot_token` / `telegram_chat_id`: your bot token from `@BotFather` and your chat ID (use **Detect Chat ID** in Settings).
- `telegram_message`: message sent when a break ends. Supports `{name}`, `{target}`, `{sessions_done}`, `{cycle}`, `{cards_left}`.
- `telegram_heads_up_seconds` / `telegram_heads_up_message`: optional heads-up sent a few seconds before a break ends (0 turns it off).
- `telegram_nag_minutes` / `telegram_nag_message`: optional second reminder if you haven't returned to Anki after the break ended (0 turns it off).
- `telegram_bots`: list of configured Telegram bots, each with its own `send_offset_seconds` relative to the end of the break.

**Daily session persistence & Log tab.**

- Current session progress (`cards_done` globally across all decks, timer `focus_remaining`, completed session count in the cycle, and today's completed session history) is automatically saved in `user_files/session_state.json` across Anki restarts for the same study day. View or clear today's log from **Settings → Log** or **Tools → Steady Pomodoro → Today's session log…**.

**Qbank Break Quiz Mode (optional, off by default).** Easiest to set up in Settings → Quiz.

- `quiz_enabled`: show the Quiz icon on the break screen (`Pause` and `Skip` always render as compact icons with tooltips).
- `quiz_language`: `it` (Italian, default), `en` (English), or `auto` (match the reviewed flashcard language).
- `quiz_prompt`: custom USMLE/NBME Single-Best-Answer system prompt (fixed at the top for LLM prompt caching; reviewed flashcards and target question count `N/2..N` are appended at the bottom).
- `quiz_filter_scope` / `quiz_filter_query`: filter which reviewed notes from the selected break session bar(s) (`Click` / `Cmd+Click`) are sent for quiz generation (`all` or Anki search query).
- `quiz_llm_preset` / `quiz_llm_base_url` / `quiz_llm_api_key` / `quiz_llm_model` / `quiz_llm_structured_output`: configure OpenRouter, OpenAI, Google Gemini, Anthropic, local Ollama, or custom OpenAI-compatible endpoints.
- Saved quizzes and answers are stored in `user_files/quiz_bank.json` with smart recycling, programmatic Note ID verification/repair, and a full **Quiz Bank…** manager.
