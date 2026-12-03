(function () {
  "use strict";
  // Break games. Whatever you're in the middle of is saved and picks up at the next break.
  if (window.SteadyGames && window.SteadyGames.stop) window.SteadyGames.stop();

  var saved = window.SteadyPomoGameSave || {};
  var data = {
    current: saved.current || "mines",
    mines: saved.mines || null,
    snake: saved.snake || null,
    word: saved.word || null,
    stats: saved.stats || {},
  };
  var GAMES = [["mines", "Minesweeper"], ["snake", "Snake"], ["word", "Daily word"]];
  var visible = false;
  var built = false;
  var saveTimer = null;
  var $ = function (id) { return document.getElementById(id); };

  function stat(k) { return data.stats[k] || 0; }
  function bump(k, by) { data.stats[k] = stat(k) + (by || 1); }

  function persist(now) {
    clearTimeout(saveTimer);
    var go = function () {
      if (typeof pycmd === "function") pycmd("steadypomo:game:" + JSON.stringify(data));
    };
    if (now) go(); else saveTimer = setTimeout(go, 400);
  }

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }

  function cssVar(name, fallback) {
    var root = $("sp-root");
    var v = root ? getComputedStyle(root).getPropertyValue(name).trim() : "";
    return v || fallback;
  }

  // A hidden text box holds keyboard focus while you play, so letters and arrows
  // go to the game instead of Anki's review shortcuts.
  function keys() { return $("sp-g-keys"); }
  function grabKeys() { var k = keys(); if (k && visible) k.focus({ preventScroll: true }); }
  function releaseKeys() { var k = keys(); if (k && document.activeElement === k) k.blur(); }

  // ======================================================================= Minesweeper
  var MW = 9, MH = 9, MN = 10;

  function newMines() {
    data.mines = { w: MW, h: MH, n: MN, bombs: null, open: [], flag: [], over: "", flagMode: false };
    for (var i = 0; i < MW * MH; i++) { data.mines.open.push(0); data.mines.flag.push(0); }
  }

  function around(g, i) {
    var x = i % g.w, y = Math.floor(i / g.w), out = [];
    for (var dy = -1; dy <= 1; dy++) for (var dx = -1; dx <= 1; dx++) {
      if (!dx && !dy) continue;
      var nx = x + dx, ny = y + dy;
      if (nx >= 0 && ny >= 0 && nx < g.w && ny < g.h) out.push(ny * g.w + nx);
    }
    return out;
  }

  function isBomb(g, i) { return g.bombs && g.bombs.indexOf(i) >= 0; }
  function count(g, i) { return around(g, i).filter(function (j) { return isBomb(g, j); }).length; }

  function layBombs(g, safe) {
    // The first click and its neighbours are always safe.
    var keep = around(g, safe).concat([safe]);
    var spots = [];
    for (var i = 0; i < g.w * g.h; i++) if (keep.indexOf(i) < 0) spots.push(i);
    g.bombs = [];
    while (g.bombs.length < g.n && spots.length) {
      g.bombs.push(spots.splice(Math.floor(Math.random() * spots.length), 1)[0]);
    }
    bump("mines_played");
  }

  function reveal(g, i) {
    if (g.over || g.flag[i] || g.open[i]) return;
    if (!g.bombs) layBombs(g, i);
    if (isBomb(g, i)) {
      g.open[i] = 1;
      g.over = "lost";
      g.boom = i;
      return;
    }
    var stack = [i];
    while (stack.length) {
      var c = stack.pop();
      if (g.open[c] || g.flag[c]) continue;
      g.open[c] = 1;
      if (count(g, c) === 0) stack = stack.concat(around(g, c));
    }
    var opened = g.open.reduce(function (a, b) { return a + b; }, 0);
    if (opened === g.w * g.h - g.n) {
      g.over = "won";
      bump("mines_won");
    }
  }

  function chord(g, i) {
    // Clicking an open number with the right flags around it opens the rest.
    if (g.over || !g.open[i]) return;
    var n = count(g, i);
    var ns = around(g, i);
    var flags = ns.filter(function (j) { return g.flag[j]; }).length;
    if (n && flags === n) ns.forEach(function (j) { reveal(g, j); });
  }

  function mineClick(i, flag) {
    var g = data.mines;
    if (g.over) return;
    if (flag || g.flagMode) {
      if (!g.open[i]) g.flag[i] = g.flag[i] ? 0 : 1;
    } else if (g.open[i]) {
      chord(g, i);
    } else {
      reveal(g, i);
    }
    drawMines();
    persist();
  }

  function drawMines() {
    var body = $("sp-g-body");
    if (!data.mines) newMines();
    var g = data.mines;
    body.innerHTML = "";

    var flags = g.flag.reduce(function (a, b) { return a + b; }, 0);
    var head = el("div", "sp-g-head");
    var status = g.over === "won" ? "Cleared! ✨" : g.over === "lost" ? "Boom. Next one’s yours." :
      (g.n - flags) + " mines left";
    head.appendChild(el("span", "sp-g-status", status));
    var tools = el("span", "sp-g-tools");
    var mode = el("span", "sp-g-btn" + (g.flagMode ? " sp-on" : ""), g.flagMode ? "⚑ Flagging" : "⚑ Flag");
    mode.title = "Switch between digging and flagging (or right-click a square)";
    mode.dataset.g = "mines-flag";
    var fresh = el("span", "sp-g-btn", "New");
    fresh.dataset.g = "mines-new";
    tools.appendChild(mode);
    tools.appendChild(fresh);
    head.appendChild(tools);
    body.appendChild(head);

    var grid = el("div", "sp-mines");
    grid.style.gridTemplateColumns = "repeat(" + g.w + ", 1fr)";
    for (var i = 0; i < g.w * g.h; i++) {
      var cell = el("span", "sp-cell");
      cell.dataset.i = i;
      var showBomb = g.over && isBomb(g, i);
      if (g.open[i] || showBomb) {
        cell.classList.add("sp-open");
        if (isBomb(g, i)) {
          cell.textContent = "✹";
          cell.classList.add("sp-bomb");
          if (g.boom === i) cell.classList.add("sp-boom");
        } else {
          var n = count(g, i);
          if (n) { cell.textContent = n; cell.classList.add("sp-n" + n); }
        }
      } else if (g.flag[i]) {
        cell.textContent = "⚑";
        cell.classList.add("sp-flag");
      }
      grid.appendChild(cell);
    }
    body.appendChild(grid);
    body.appendChild(el("div", "sp-g-foot",
      "Won " + stat("mines_won") + " of " + stat("mines_played") + " · right-click to flag"));
  }

  // ======================================================================= Snake
  var SW = 17, SH = 13, CELL = 20, SPEED = 125;
  var snakeLoop = null;
  var queued = [];

  function newSnake() {
    data.snake = { body: [[5, 6], [4, 6], [3, 6]], dir: [1, 0], food: null, score: 0, dead: false };
    placeFood(data.snake);
  }

  function placeFood(s) {
    var free = [];
    for (var y = 0; y < SH; y++) for (var x = 0; x < SW; x++) {
      if (!s.body.some(function (p) { return p[0] === x && p[1] === y; })) free.push([x, y]);
    }
    s.food = free.length ? free[Math.floor(Math.random() * free.length)] : null;
  }

  function snakeRunning() { return !!snakeLoop; }

  function snakePlay() {
    var s = data.snake;
    if (!s || s.dead) { newSnake(); s = data.snake; }
    if (snakeLoop || !visible) return;
    snakeLoop = setInterval(snakeStep, SPEED);
    grabKeys();
    drawSnakeHead();
  }

  function snakePause() {
    if (!snakeLoop) return;
    clearInterval(snakeLoop);
    snakeLoop = null;
    queued = [];
    persist();
    if (data.current === "snake" && $("sp-snake")) { drawSnakeHead(); paintSnake(); }
  }

  function turn(dx, dy) {
    if (!data.snake || data.snake.dead) { newSnake(); queued = []; }
    var s = data.snake;
    var last = queued.length ? queued[queued.length - 1] : s.dir;
    var reverse = last[0] === -dx && last[1] === -dy; // no reversing into yourself
    var same = last[0] === dx && last[1] === dy;
    if (!reverse && !same && queued.length < 3) queued.push([dx, dy]);
    if (!snakeRunning()) snakePlay();
  }

  function snakeStep() {
    var s = data.snake;
    if (queued.length) s.dir = queued.shift();
    var head = [s.body[0][0] + s.dir[0], s.body[0][1] + s.dir[1]];
    var eating = s.food && head[0] === s.food[0] && head[1] === s.food[1];
    var bodyToCheck = eating ? s.body : s.body.slice(0, -1);
    var hit = head[0] < 0 || head[1] < 0 || head[0] >= SW || head[1] >= SH ||
      bodyToCheck.some(function (p) { return p[0] === head[0] && p[1] === head[1]; });
    if (hit) {
      s.dead = true;
      clearInterval(snakeLoop);
      snakeLoop = null;
      bump("snake_games");
      if (s.score > stat("snake_best")) data.stats.snake_best = s.score;
      persist();
      drawSnakeHead();
      paintSnake();
      return;
    }
    s.body.unshift(head);
    if (eating) { s.score += 1; placeFood(s); drawSnakeHead(); }
    else s.body.pop();
    paintSnake();
  }

  function paintSnake() {
    var cv = $("sp-snake");
    if (!cv || !data.snake) return;
    var ctx = cv.getContext("2d");
    var s = data.snake;
    var ink = cssVar("--sp-ink", "#2e3338");
    var accent = cssVar("--sp-rest", "#7d9a84");
    ctx.clearRect(0, 0, cv.width, cv.height);
    ctx.globalAlpha = 0.06;
    ctx.fillStyle = ink;
    ctx.fillRect(0, 0, cv.width, cv.height);
    ctx.globalAlpha = 1;
    if (s.food) {
      ctx.fillStyle = "#c4705a";
      ctx.beginPath();
      ctx.arc(s.food[0] * CELL + CELL / 2, s.food[1] * CELL + CELL / 2, CELL / 2 - 3, 0, Math.PI * 2);
      ctx.fill();
    }
    s.body.forEach(function (p, i) {
      ctx.globalAlpha = s.dead ? 0.35 : (i === 0 ? 1 : 0.85);
      ctx.fillStyle = i === 0 ? ink : accent;
      ctx.fillRect(p[0] * CELL + 1, p[1] * CELL + 1, CELL - 2, CELL - 2);
    });
    ctx.globalAlpha = 1;
    if (!snakeRunning()) {
      ctx.fillStyle = cssVar("--sp-veil", "rgba(248,249,250,0.93)");
      ctx.globalAlpha = 0.7;
      ctx.fillRect(0, cv.height / 2 - 16, cv.width, 30);
      ctx.fillStyle = ink;
      ctx.globalAlpha = 0.75;
      ctx.font = "500 13px -apple-system, 'Segoe UI', sans-serif";
      ctx.textAlign = "center";
      var msg = s.dead ? "Game over · press an arrow key" :
        (s.score || s.body.length > 3 ? "Paused · press an arrow key" : "Press an arrow key to start");
      ctx.fillText(msg, cv.width / 2, cv.height / 2 + 4);
      ctx.globalAlpha = 1;
    }
  }

  function drawSnakeHead() {
    var st = $("sp-g-snake-status");
    if (!st || !data.snake) return;
    st.textContent = "Score " + data.snake.score + " · best " + Math.max(stat("snake_best"), data.snake.score);
    var btn = $("sp-g-snake-go");
    if (btn) btn.textContent = snakeRunning() ? "Pause" : (data.snake.dead ? "Again" : "Play");
  }

  function drawSnake() {
    var body = $("sp-g-body");
    if (!data.snake) newSnake();
    body.innerHTML = "";
    var head = el("div", "sp-g-head");
    var st = el("span", "sp-g-status");
    st.id = "sp-g-snake-status";
    head.appendChild(st);
    var tools = el("span", "sp-g-tools");
    var go = el("span", "sp-g-btn");
    go.id = "sp-g-snake-go";
    go.dataset.g = "snake-go";
    tools.appendChild(go);
    head.appendChild(tools);
    body.appendChild(head);

    var cv = el("canvas");
    cv.id = "sp-snake";
    cv.width = SW * CELL;
    cv.height = SH * CELL;
    cv.dataset.g = "snake-focus";
    body.appendChild(cv);

    var pad = el("div", "sp-g-pad");
    // Drawn arrows (not text) so they sit exactly in the middle of each button.
    [[180, -1, 0, "Left"], [270, 0, -1, "Up"], [90, 0, 1, "Down"], [0, 1, 0, "Right"]].forEach(function (b) {
      var k = el("span", "sp-g-btn sp-g-arrow");
      k.title = b[3];
      k.innerHTML = '<svg viewBox="0 0 16 16" style="transform: rotate(' + b[0] + 'deg)">' +
        '<path d="M3.5 8h9M9 4.5L12.5 8 9 11.5"/></svg>';
      k.dataset.g = "snake-turn";
      k.dataset.dx = b[1];
      k.dataset.dy = b[2];
      pad.appendChild(k);
    });
    body.appendChild(pad);
    body.appendChild(el("div", "sp-g-foot", "Arrow keys to steer · space to pause"));
    drawSnakeHead();
    paintSnake();
  }

  // ======================================================================= Daily word
  var WORDS = ("APPLE BRAIN CRANE DREAM EAGLE FLAME GRAPE HEART IVORY JOLLY KNIFE LEMON MANGO " +
    "NOBLE OCEAN PEARL QUEEN RIVER STONE TIGER UNITY VIVID WHALE YOUTH ZEBRA ANGEL BEACH CHAIR " +
    "DANCE EARTH FRUIT GHOST HONEY INDEX JUICE KOALA LIGHT MAGIC NIGHT OLIVE PIANO QUIET ROBIN " +
    "SUGAR TRAIN VOICE WATER YIELD BLOOM CLOUD DAISY FEAST GLOBE HOUSE JEWEL LUNAR MERIT NORTH " +
    "ORBIT PEACE QUEST RELAX SHINE TRUST VALUE WORLD AMBER BRAVE CANDY DELTA EMBER FROST GIANT " +
    "HAPPY IMAGE KARMA LOYAL MIGHT OASIS PLANT RADAR SMILE TOAST VAPOR WHEAT BREAD CHESS DWELL " +
    "FOCUS GRACE HASTE LEARN NOVEL OPERA PRIDE ROUTE SPARK THINK URBAN VITAL WORTH BLAZE CRISP " +
    "DRIFT FAITH GLEAM HUMOR LASER MEDAL NERVE PAUSE RAPID SCOPE TEACH WRITE STUDY CARDS SLEEP " +
    "DATES CAMEL SPICE MINTS LEMUR CORAL SWIFT PLAIN TOWER STORM LODGE CROWN FIELD BRUSH CHALK " +
    "PAPER CLOCK SHELF TABLE LEAFY MAPLE CEDAR OTTER PANDA RAVEN SHARK SNAIL TULIP ROAST PIZZA " +
    "SALAD CURRY BAGEL GRAIN HONOR MORAL SOLAR POLAR METAL RADIO VIDEO PHOTO MUSIC").split(" ");
  var KB = ["QWERTYUIOP", "ASDFGHJKL", "+ZXCVBNM-"];

  function today() {
    var d = new Date();
    return d.getFullYear() + "-" + (d.getMonth() + 1) + "-" + d.getDate();
  }

  function answerFor(day) {
    var p = day.split("-").map(Number);
    var n = Math.floor(Date.UTC(p[0], p[1] - 1, p[2]) / 86400000);
    return WORDS[(n * 7919) % WORDS.length];
  }

  function freshWord() {
    var w = data.word;
    if (!w || w.day !== today()) {
      if (w && w.day && !w.done && w.guesses && w.guesses.length) data.stats.word_streak = 0;
      data.word = { day: today(), guesses: [], typing: "", done: "" };
    }
    return data.word;
  }

  function score(guess, answer) {
    var res = [0, 0, 0, 0, 0]; // 0 absent, 1 present, 2 correct
    var left = {};
    for (var i = 0; i < 5; i++) {
      if (guess[i] === answer[i]) res[i] = 2;
      else left[answer[i]] = (left[answer[i]] || 0) + 1;
    }
    for (i = 0; i < 5; i++) {
      if (res[i] !== 2 && left[guess[i]]) { res[i] = 1; left[guess[i]]--; }
    }
    return res;
  }

  // Guesses must be real words. The list comes in as one long string of 5-letter words.
  var dict = null;
  function isWord(w) {
    var blob = window.SteadyPomoWords;
    if (!blob) return true; // no list, don't block anyone
    if (!dict) {
      dict = {};
      for (var i = 0; i + 5 <= blob.length; i += 5) dict[blob.substr(i, 5)] = 1;
    }
    return !!dict[w];
  }

  function wordKey(k) {
    var w = freshWord();
    if (w.done) return;
    if (k === "ENTER") {
      if (w.typing.length !== 5) { flashWord("Five letters, please"); return; }
      if (!isWord(w.typing)) { flashWord("Not in the word list"); return; }
      w.guesses.push(w.typing);
      w.typing = "";
      var ans = answerFor(w.day);
      if (w.guesses[w.guesses.length - 1] === ans) {
        w.done = "won";
        bump("word_wins");
        bump("word_streak");
        if (stat("word_streak") > stat("word_best")) data.stats.word_best = stat("word_streak");
      } else if (w.guesses.length >= 6) {
        w.done = "lost";
        data.stats.word_streak = 0;
      }
      if (w.done) bump("word_played");
    } else if (k === "BACK") {
      w.typing = w.typing.slice(0, -1);
    } else if (/^[A-Z]$/.test(k) && w.typing.length < 5) {
      w.typing += k;
    }
    drawWord();
    persist();
  }

  var flashTimer = null;
  function flashWord(msg) {
    var st = $("sp-g-word-status");
    if (!st) return;
    st.textContent = msg;
    clearTimeout(flashTimer);
    flashTimer = setTimeout(function () { if (data.current === "word") drawWord(); }, 1400);
  }

  function drawWord() {
    var body = $("sp-g-body");
    var w = freshWord();
    var ans = answerFor(w.day);
    body.innerHTML = "";

    var head = el("div", "sp-g-head");
    var status = w.done === "won" ? "Got it in " + w.guesses.length + "! Back tomorrow for a new one." :
      w.done === "lost" ? "It was " + ans + ". New word tomorrow." :
      "Guess today’s word · " + (6 - w.guesses.length) + " tries left";
    var st = el("span", "sp-g-status", status);
    st.id = "sp-g-word-status";
    head.appendChild(st);
    body.appendChild(head);

    var used = {};
    var grid = el("div", "sp-word");
    grid.dataset.g = "word-focus";
    for (var r = 0; r < 6; r++) {
      var row = el("div", "sp-word-row");
      var g = w.guesses[r];
      var res = g ? score(g, ans) : null;
      var letters = g || (r === w.guesses.length && !w.done ? w.typing : "");
      for (var i = 0; i < 5; i++) {
        var t = el("span", "sp-tile", letters[i] || "");
        if (res) {
          t.classList.add(["sp-no", "sp-near", "sp-yes"][res[i]]);
          used[g[i]] = Math.max(used[g[i]] == null ? -1 : used[g[i]], res[i]);
        } else if (letters[i]) t.classList.add("sp-typed");
        row.appendChild(t);
      }
      grid.appendChild(row);
    }
    body.appendChild(grid);

    var kb = el("div", "sp-kb");
    KB.forEach(function (line) {
      var row = el("div", "sp-kb-row");
      line.split("").forEach(function (ch) {
        var label = ch === "+" ? "Enter" : ch === "-" ? "⌫" : ch;
        var key = el("span", "sp-key" + (ch === "+" || ch === "-" ? " sp-wide" : ""), label);
        key.dataset.g = "word-key";
        key.dataset.k = ch === "+" ? "ENTER" : ch === "-" ? "BACK" : ch;
        if (used[ch] != null) key.classList.add(["sp-no", "sp-near", "sp-yes"][used[ch]]);
        row.appendChild(key);
      });
      kb.appendChild(row);
    });
    body.appendChild(kb);
    body.appendChild(el("div", "sp-g-foot",
      "Streak " + stat("word_streak") + " · best " + stat("word_best") + " · solved " + stat("word_wins")));
  }

  // ======================================================================= shell
  function build() {
    var host = $("sp-game");
    if (!host || built) return;
    built = true;
    host.innerHTML = "";
    var tabs = el("div", "sp-g-tabs");
    GAMES.forEach(function (g) {
      var t = el("span", "sp-g-tab", g[1]);
      t.dataset.g = "tab";
      t.dataset.game = g[0];
      tabs.appendChild(t);
    });
    host.appendChild(tabs);
    var body = el("div", "sp-g-body");
    body.id = "sp-g-body";
    host.appendChild(body);
    var input = el("input");
    input.id = "sp-g-keys";
    input.setAttribute("autocomplete", "off");
    input.setAttribute("aria-hidden", "true");
    input.tabIndex = -1;
    host.appendChild(input);

    host.addEventListener("mousedown", onMouseDown);
    host.addEventListener("click", onClick);
    host.addEventListener("contextmenu", onContext);
    input.addEventListener("keydown", onKey);
  }

  function draw() {
    if (!built) build();
    if (!$("sp-g-body")) return;
    var tabs = document.querySelectorAll("#sp-game .sp-g-tab");
    for (var i = 0; i < tabs.length; i++) {
      tabs[i].classList.toggle("sp-on", tabs[i].dataset.game === data.current);
    }
    if (data.current === "snake") drawSnake();
    else if (data.current === "word") drawWord();
    else { data.current = "mines"; drawMines(); }
  }

  function onMouseDown(e) {
    // Keep keys on the game, not on whatever was clicked.
    if (e.target.closest("[data-g], .sp-cell")) { e.preventDefault(); grabKeys(); }
  }

  function onContext(e) {
    var cell = e.target.closest(".sp-cell");
    if (!cell) return;
    e.preventDefault();
    e.stopPropagation();
    mineClick(Number(cell.dataset.i), true);
  }

  function onClick(e) {
    var cell = e.target.closest(".sp-cell");
    if (cell) { mineClick(Number(cell.dataset.i), e.shiftKey || e.altKey); return; }
    var t = e.target.closest("[data-g]");
    if (!t) return;
    var cmd = t.dataset.g;
    if (cmd === "tab") {
      if (data.current === t.dataset.game) return;
      snakePause();
      data.current = t.dataset.game;
      draw();
      persist();
    } else if (cmd === "mines-new") {
      newMines(); drawMines(); persist();
    } else if (cmd === "mines-flag") {
      data.mines.flagMode = !data.mines.flagMode; drawMines(); persist();
    } else if (cmd === "snake-go") {
      if (snakeRunning()) snakePause(); else snakePlay();
      drawSnakeHead(); paintSnake();
    } else if (cmd === "snake-turn") {
      turn(Number(t.dataset.dx), Number(t.dataset.dy));
    } else if (cmd === "word-key") {
      wordKey(t.dataset.k);
    }
    grabKeys();
  }

  var ARROWS = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };

  function onKey(e) {
    if (!visible) return;
    var k = e.key;
    if (data.current === "snake") {
      if (ARROWS[k]) turn(ARROWS[k][0], ARROWS[k][1]);
      else if (k === " ") { if (snakeRunning()) snakePause(); else snakePlay(); drawSnakeHead(); paintSnake(); }
      else return;
    } else if (data.current === "word") {
      if (k === "Enter") wordKey("ENTER");
      else if (k === "Backspace") wordKey("BACK");
      else if (/^[a-zA-Z]$/.test(k)) wordKey(k.toUpperCase());
      else return;
    } else {
      return;
    }
    e.preventDefault();
    e.stopPropagation();
  }

  // Called by the timer whenever the break cover shows or hides.
  function show(on) {
    on = !!on;
    if (on === visible) return;
    visible = on;
    if (on) {
      draw();
    } else {
      snakePause();
      releaseKeys();
      persist(true);
    }
  }

  window.SteadyGames = {
    show: show,
    stop: function () {
      if (snakeLoop) clearInterval(snakeLoop);
      snakeLoop = null;
      clearTimeout(saveTimer);
    },
  };
})();
