(function () {
  "use strict";
  // If the page is ever re-rendered in the same window, retire the old copy first.
  if (window.SteadyPomo && window.SteadyPomo.stop) window.SteadyPomo.stop();

  var state = null;
  var muted = false;      // mute the background sound for the current phase only
  var mutedPhase = "";
  var endAt = 0;
  var expiredStart = 0;
  var quizElapsedStart = 0;
  var prayerEnd = 0;
  var lastPrayerText = "";
  var lastText = "";
  var lastBreakText = "";
  var lastQuizElapsedText = "";
  var pulseTimer = null;
  var pulseState = null; // { color, target }
  var drag = null;
  var swallowClick = false;
  var selectedSessions = {};
  var pendingDeleteQuizId = "";
  var EDGE = 4; // keep the pill at least this far inside the window
  var $ = function (id) { return document.getElementById(id); };

  function clamp(v, lo, hi) { return Math.min(Math.max(v, lo), Math.max(lo, hi)); }

  function fmt(sec) {
    sec = Math.max(0, Math.ceil(sec));
    var m = Math.floor(sec / 60), s = sec % 60;
    return m + ":" + (s < 10 ? "0" : "") + s;
  }

  function fmtFloor(sec) {
    sec = Math.max(0, Math.floor(sec));
    var m = Math.floor(sec / 60), s = sec % 60;
    return m + ":" + (s < 10 ? "0" : "") + s;
  }

  function setBreakDigits(text) {
    if (text === lastBreakText) return;
    lastBreakText = text;
    var parts = String(text).split(":");
    var bm = $("sp-break-m"), bs = $("sp-break-s");
    if (bm && bs && parts.length === 2) {
      bm.textContent = parts[0];
      bs.textContent = parts[1];
    } else if ($("sp-break-digits")) {
      $("sp-break-digits").textContent = text;
    }
  }

  function remaining() {
    if (!state) return 0;
    return state.running ? Math.max(0, (endAt - performance.now()) / 1000) : state.remaining;
  }

  function render() {
    if (!state || !$("sp-root")) return;
    if (state.card_mode && state.mode === "focus") {
      var done = state.cards_done || 0;
      var tgt = Math.max(1, state.card_target || 20);
      var ctext = done + "/" + tgt;
      if (ctext !== lastText) {
        $("sp-time").textContent = ctext;
        lastText = ctext;
      }
      var cfrac = clamp(done / tgt, 0, 1);
      $("sp-thread-fill").style.transform = "scaleX(" + cfrac.toFixed(4) + ")";
    } else if (state.expired && state.mode !== "focus") {
      if (state.expired_mode === "stopwatch") {
        var elap = Math.max(0, (performance.now() - expiredStart) / 1000);
        var stext = fmtFloor(elap);
        var ptextSw = "+" + stext;
        if (ptextSw !== lastText) {
          $("sp-time").textContent = ptextSw;
          lastText = ptextSw;
        }
        setBreakDigits(stext);
      } else {
        if (lastText !== "0:00") {
          $("sp-time").textContent = "0:00";
          lastText = "0:00";
        }
        setBreakDigits("0:00");
      }
      $("sp-thread-fill").style.transform = "scaleX(1)";
    } else {
      var rem = remaining();
      var text = fmt(rem);
      if (text !== lastText) {
        $("sp-time").textContent = text;
        lastText = text;
      }
      setBreakDigits(text);
      var frac = state.total > 0 ? 1 - rem / state.total : 0;
      frac = clamp(frac, 0, 1);
      $("sp-thread-fill").style.transform = "scaleX(" + frac.toFixed(4) + ")";
    }
    var qEl = $("sp-quiz-elapsed");
    if (qEl && state.quiz_timer_visible) {
      var qSec = Math.max(0, (performance.now() - quizElapsedStart) / 1000);
      var qText = "+" + fmtFloor(qSec);
      if (qText !== lastQuizElapsedText) {
        qEl.textContent = qText;
        lastQuizElapsedText = qText;
      }
    }
    var pr = state.prayer;
    if (pr && pr.active) {
      var ptext = fmt(Math.max(0, (prayerEnd - performance.now()) / 1000));
      if (ptext !== lastPrayerText) { $("sp-prayer-time").textContent = ptext; lastPrayerText = ptext; }
    }
  }

  // Which corner the pill hangs from. Custom spots anchor to their nearest edges,
  // so the hover controls always open towards the middle of the screen.
  function anchors() {
    if (state.position === "custom" && state.custom) {
      return [state.custom.v, state.custom.h];
    }
    var pos = (state.position || "bottom-right").split("-");
    return [pos[0] === "top" ? "top" : "bottom", pos[1] === "left" ? "left" : "right"];
  }

  function place() {
    var pill = $("sp-pill");
    if (!pill || !state || (drag && drag.moved)) return;
    pill.style.left = pill.style.right = pill.style.top = pill.style.bottom = "";
    if (state.position !== "custom" || !state.custom) return; // presets come from CSS
    var c = state.custom;
    var vw = window.innerWidth, vh = window.innerHeight;
    pill.style[c.h] = clamp(c.x * vw, EDGE, vw - pill.offsetWidth - EDGE) + "px";
    pill.style[c.v] = clamp(c.y * vh, EDGE, vh - pill.offsetHeight - EDGE) + "px";
  }

  function applyLook() {
    var root = $("sp-root");
    if (!root || !state) return;
    var s = state;
    var a = anchors();
    var isCardFocus = !!(s.card_mode && s.mode === "focus");
    var threadPos = s.thread_position === "top" ? "top" : "bottom";
    var cls = [
      "sp-" + a[0],
      "sp-" + a[1],
      "sp-thread-" + threadPos,
      (s.running || isCardFocus) ? "sp-running" : "sp-paused",
      s.mode === "focus" ? "sp-focus" : "sp-rest",
    ];
    if (isCardFocus) cls.push("sp-card-mode");
    if (s.in_review !== false) cls.push("sp-in-review");
    if (s.night) cls.push("sp-night");
    if (!s.show_time) cls.push("sp-no-time");
    if (!s.show_thread) cls.push("sp-no-thread");
    if (s.draggable) cls.push("sp-draggable");
    if (s.locked) cls.push("sp-locked");
    if (drag && drag.moved) cls.push("sp-dragging");
    if (s.break_screen && s.mode !== "focus") cls.push("sp-cover");
    if (s.tolerance && s.mode !== "focus") cls.push("sp-tolerance");
    if (s.break_paused_manual && s.mode !== "focus") cls.push("sp-break-paused");
    if (s.quiz_timer_visible && s.mode !== "focus") cls.push("sp-quiz-timer-on");
    if (s.expired && s.mode !== "focus") {
      cls.push("sp-expired");
      cls.push(s.expired_mode === "stopwatch" ? "sp-expired-stopwatch" : "sp-expired-blink");
    }
    if (s.mode === "focus") {
      selectedSessions = {};
      pendingDeleteQuizId = "";
    }
    if (s.quiz_enabled) cls.push("sp-quiz-on");
    if (s.quiz && s.quiz.open) cls.push("sp-quiz-open");
    var pr = s.prayer || {};
    var snd = s.sound || {};
    var coveredNow = !!(pr.active || (s.break_screen && s.mode !== "focus"));
    if (document.documentElement) {
      document.documentElement.classList.toggle("sp-lock-scroll", coveredNow);
    }
    var phase = s.mode + ":" + s.completed;
    if (phase !== mutedPhase) { muted = false; mutedPhase = phase; }
    // Plays while the timer runs (breaks only, unless chosen for focus too), never during prayer.
    var soundOn = !!snd.kind && snd.kind !== "off" && !pr.active &&
      (snd.preview || ((s.running || isCardFocus) && (s.mode !== "focus" || snd.during === "both")));
    if (pr.active) cls.push("sp-praying");
    if (soundOn) cls.push("sp-sound-on");
    if (muted) cls.push("sp-muted");
    if (pr.active && !pr.can_end) cls.push("sp-no-end");
    var nudge = s.nudge;
    if (nudge && s.mode === "focus") cls.push("sp-nudging");
    if (pulseState) {
      if (pulseState.target === "thread" || pulseState.target === "both") cls.push("sp-pulse-thread");
      if (pulseState.target === "pill" || pulseState.target === "both") cls.push("sp-pulse-pill");
      root.style.setProperty("--sp-pulse-color", pulseState.color);
    } else {
      root.style.removeProperty("--sp-pulse-color");
    }
    root.className = cls.join(" ");

    root.style.setProperty("--sp-idle", String(s.opacity));
    root.style.setProperty("--sp-scale", String(s.scale || 1));
    root.style.setProperty("--sp-glow-scale", String(s.glow_scale || 1));
    if (s.focus_color) root.style.setProperty("--sp-focus", s.focus_color);
    else root.style.removeProperty("--sp-focus");
    if (s.break_color) root.style.setProperty("--sp-rest", s.break_color);
    else root.style.removeProperty("--sp-rest");
    if (s.overtime_color) root.style.setProperty("--sp-overtime", s.overtime_color);
    else root.style.removeProperty("--sp-overtime");

    $("sp-note").textContent = pr.active ? "" : (pr.note || "");
    if (nudge) {
      $("sp-nudge-text").textContent = nudge.text;
      var go = $("sp-nudge-go");
      go.textContent = nudge.kind === "zone" ? "+5 min" : "Break now";
      go.dataset.cmd = nudge.kind === "zone" ? "extend" : "breaknow";
    }
    $("sp-coach-line").textContent = s.coach_line || "";
    if (pr.active) {
      $("sp-prayer-ar").textContent = pr.arabic || "";
      $("sp-prayer-label").textContent = pr.name || "";
    }

    $("sp-break-label").textContent = s.mode === "long" ? "Long break" : "Short break";
    var m = s.message || {};
    $("sp-break-greeting").textContent = m.greeting || "";
    $("sp-break-arabic").textContent = m.arabic || "";
    $("sp-break-hint").textContent = m.text || "Look away, stand up, drink some water.";
    $("sp-break-source").textContent = m.source ? "\u2014 " + m.source : "";
    $("sp-break-hint").className = "sp-hint" + (m.kind ? " sp-msg-" + m.kind : "");
    $("sp-msg-nav").style.display = m.kind ? "" : "none";
    $("sp-msg-prev").classList.toggle("sp-off", !m.can_prev);
    showStats(s.stats, s.today_log, s.today_breaks);
    var covered = s.break_screen && s.mode !== "focus" && !(pr && pr.active);
    var quizOpen = !!(s.quiz && s.quiz.open);
    root.classList.toggle("sp-has-game", !!s.game_on && !quizOpen);
    if (window.SteadyGames) window.SteadyGames.show(covered && s.game_on && !s.tolerance && !quizOpen);
    $("sp-break-toggle").title = s.running ? "Pause break" : "Start break";
    var dotEl = $("sp-dot");
    if (dotEl) {
      if (s.mode !== "focus") dotEl.title = "Show break screen";
      else dotEl.title = (s.card_mode || s.locked) ? "" : "Start or pause";
    }
    var skipPillBtn = document.querySelector('#sp-controls [data-cmd="skip"]');
    if (skipPillBtn) {
      skipPillBtn.title = s.mode !== "focus" ? "Start next focus session" : "Skip to next phase";
    }
    renderQuiz(s.quiz);
    var done = s.completed % s.cycle;
    if (done === 0 && s.completed > 0) done = s.cycle;
    $("sp-break-meta").textContent = s.completed > 0 ? done + " of " + s.cycle + " sessions done" : "";

    place();
    if (window.SteadySound) SteadySound.update({ kind: snd.kind, volume: snd.volume, play: soundOn && !muted });
  }

  function showStats(st, todayLog, todayBreaks) {
    var box = $("sp-stats");
    if (!box) return;
    box.style.display = st ? "" : "none";
    $("sp-root").classList.toggle("sp-has-stats", !!st);
    if (!st) return;
    var has = st.cards > 0;
    box.classList.toggle("sp-st-none", !has);
    $("sp-st-cards").textContent = st.cards;
    $("sp-st-ret").textContent = st.retention == null ? "" : st.retention + "%";
    $("sp-st-ret-box").style.display = st.retention == null ? "none" : "";
    $("sp-st-pace").textContent = st.per_card == null ? "" : st.per_card + "s";
    $("sp-st-pace-box").style.display = st.per_card == null ? "none" : "";
    $("sp-st-new").textContent = st.new;
    var parts = [["sp-a", st.again], ["sp-h", st.hard], ["sp-g", st.good], ["sp-e", st.easy]];
    parts.forEach(function (p) {
      var seg = box.querySelector("." + p[0]);
      seg.style.flexGrow = p[1];
      seg.style.display = p[1] ? "" : "none";
    });
    $("sp-st-legend").textContent = "Again " + st.again + " \u00b7 Hard " + st.hard +
      " \u00b7 Good " + st.good + " \u00b7 Easy " + st.easy;
    var today = "";
    if (st.today_cards != null) {
      today = "Today " + st.today_cards + " cards";
      if (st.today_retention != null) today += " \u00b7 " + st.today_retention + "% retention";
    }
    $("sp-st-today").textContent = today;
    var leftEl = $("sp-st-left");
    leftEl.innerHTML = "";
    if (st.left === 0) {
      var doneSpan = document.createElement("span");
      doneSpan.className = "sp-left-base";
      doneSpan.textContent = "Nothing left in this deck today";
      leftEl.appendChild(doneSpan);
    } else if (st.left) {
      var baseTxt = st.left + (st.left === 1 ? " card" : " cards") + " left";
      if (st.sessions_left) {
        baseTxt += " \u00b7 about " + st.sessions_left + " more " + (st.sessions_left === 1 ? "session" : "sessions");
      }
      var baseSpan = document.createElement("span");
      baseSpan.className = "sp-left-base";
      baseSpan.textContent = baseTxt;
      leftEl.appendChild(baseSpan);
      if (st.eta_time) {
        var etaSpan = document.createElement("span");
        etaSpan.className = "sp-eta";
        etaSpan.textContent = " \u00b7 finish ~" + st.eta_time;
        leftEl.appendChild(etaSpan);
      }
    }
    renderProgressChart(st, todayLog);
    renderBreakPunctuality(todayBreaks);
  }

  function svgEl(tag, attrs) {
    var el = document.createElementNS("http://www.w3.org/2000/svg", tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (k) { el.setAttribute(k, String(attrs[k])); });
    }
    return el;
  }

  function renderProgressChart(st, todayLog) {
    var progBox = $("sp-st-progress");
    if (progBox) {
      var doneToday = st && st.today_cards != null ? Number(st.today_cards) : null;
      var leftToday = st && st.left != null ? Number(st.left) : null;
      var totalToday = doneToday != null && leftToday != null ? doneToday + leftToday : 0;
      if (totalToday > 0) {
        var pctDone = Math.min(100, Math.max(0, Math.round((100 * doneToday) / totalToday)));
        progBox.style.display = "block";
        $("sp-prog-val").textContent = doneToday + " / " + totalToday + " cards \u00b7 " + pctDone + "%";
        $("sp-prog-fill").style.width = pctDone + "%";
      } else {
        progBox.style.display = "none";
      }
    }

    var chartBox = $("sp-st-chart-box");
    var chartHost = $("sp-st-chart");
    var hoverEl = $("sp-chart-hover");
    var titleEl = $("sp-chart-title");
    if (!chartBox || !chartHost) return;

    chartHost.innerHTML = "";
    chartHost.classList.remove("sp-hovering", "sp-has-selection");
    var items = Array.isArray(todayLog) ? todayLog : [];
    if (!items.length) {
      chartBox.style.display = "none";
      return;
    }
    chartBox.style.display = "block";

    function fmtEntry(e) {
      var s = "#" + e.num + " \u00b7 " + (e.cards || 0) + "c";
      if (e.retention != null) s += " \u00b7 " + e.retention + "%";
      if (e.ended_at) s += " \u00b7 " + e.ended_at;
      return s;
    }
    var colEls = [];
    function refreshChartSelectionUI() {
      var selNums = getSelectedNums(items);
      var hasSel = selNums.length > 0;
      chartHost.classList.toggle("sp-has-selection", hasSel);
      for (var cIdx = 0; cIdx < colEls.length; cIdx++) {
        var pair = colEls[cIdx];
        pair.el.classList.toggle("sp-col-selected", !!selectedSessions[pair.num]);
      }
      if (titleEl) {
        if (hasSel) {
          titleEl.textContent = "Selected: " + selNums.length + (selNums.length === 1 ? " session" : " sessions");
        } else {
          titleEl.textContent = items.length >= 16 ? "Last 16 sessions" : "Today\u2019s sessions (" + items.length + ")";
        }
      }
      if (hoverEl) {
        if (hasSel) {
          hoverEl.textContent = selNums.map(function (num) { return "#" + num; }).join(", ");
        } else {
          hoverEl.textContent = fmtEntry(items[items.length - 1]);
        }
      }
    }
    var defaultReadout = fmtEntry(items[items.length - 1]);

    var W = 320;
    var H = 84;
    var sparkTop = 6;
    var sparkBottom = 25;
    var barTop = 31;
    var barBottom = 69;
    var barMaxH = barBottom - barTop;
    var labelY = 81;

    var n = items.length;
    var longCount = 0;
    for (var k = 0; k < n - 1; k++) {
      if (items[k].break_kind === "long") longCount++;
    }
    var cycleGap = 8;
    var gap = n > 10 ? 5 : 7;
    var availW = W - 12 - longCount * cycleGap - Math.max(0, n - 1) * gap;
    var bw = Math.min(18, Math.max(8, Math.floor(availW / Math.max(1, n))));
    var totalContentW = n * bw + Math.max(0, n - 1) * gap + longCount * cycleGap;
    var startX = Math.round((W - totalContentW) / 2);

    var maxCards = 1;
    for (var i = 0; i < n; i++) {
      var it = items[i];
      var segSum = (it.again || 0) + (it.hard || 0) + (it.good || 0) + (it.easy || 0);
      var cTot = Math.max(it.cards || 0, segSum);
      if (cTot > maxCards) maxCards = cTot;
    }

    var svg = svgEl("svg", { viewBox: "0 0 " + W + " " + H, role: "img", "aria-label": "Today's sessions progress" });
    var defs = svgEl("defs");
    var sparkGrad = svgEl("linearGradient", { id: "sp-spark-grad", x1: "0", y1: "0", x2: "0", y2: "1" });
    sparkGrad.appendChild(svgEl("stop", { offset: "0%", "stop-color": "var(--sp-accent)", "stop-opacity": "0.26" }));
    sparkGrad.appendChild(svgEl("stop", { offset: "100%", "stop-color": "var(--sp-accent)", "stop-opacity": "0" }));
    defs.appendChild(sparkGrad);

    // Subtle retention 80% reference guide in the sparkline band
    var y80 = sparkTop + ((100 - 80) / 55) * (sparkBottom - sparkTop);
    svg.appendChild(defs);
    svg.appendChild(svgEl("line", {
      x1: Math.max(4, startX - 4), y1: y80.toFixed(1),
      x2: Math.min(W - 4, startX + totalContentW + 4), y2: y80.toFixed(1),
      stroke: "var(--sp-hover-edge)", "stroke-width": "1", "stroke-dasharray": "2 3"
    }));

    var xPos = [];
    var curX = startX;
    for (i = 0; i < n; i++) {
      xPos.push(curX);
      curX += bw + gap;
      if (i < n - 1 && items[i].break_kind === "long") curX += cycleGap;
    }

    // Build retention sparkline points (clamp min scale at 45% so drops remain visible)
    var pts = [];
    for (i = 0; i < n; i++) {
      if (items[i].retention != null) {
        var rVal = Math.max(45, Math.min(100, Number(items[i].retention)));
        var py = sparkTop + ((100 - rVal) / 55) * (sparkBottom - sparkTop);
        pts.push({ x: xPos[i] + bw / 2, y: py, r: items[i].retention });
      }
    }
    if (pts.length >= 2) {
      var lineD = "M " + pts[0].x.toFixed(1) + " " + pts[0].y.toFixed(1);
      for (i = 1; i < pts.length; i++) {
        lineD += " L " + pts[i].x.toFixed(1) + " " + pts[i].y.toFixed(1);
      }
      var areaD = lineD + " L " + pts[pts.length - 1].x.toFixed(1) + " " + sparkBottom +
        " L " + pts[0].x.toFixed(1) + " " + sparkBottom + " Z";
      svg.appendChild(svgEl("path", { d: areaD, fill: "url(#sp-spark-grad)" }));
      svg.appendChild(svgEl("path", {
        d: lineD, fill: "none", stroke: "var(--sp-accent)",
        "stroke-width": "1.6", "stroke-linecap": "round", "stroke-linejoin": "round"
      }));
    }
    for (i = 0; i < pts.length; i++) {
      svg.appendChild(svgEl("circle", {
        cx: pts[i].x.toFixed(1), cy: pts[i].y.toFixed(1), r: "2.3",
        fill: "var(--sp-ink)", stroke: "var(--sp-veil)", "stroke-width": "1"
      }));
    }

    var segColors = [
      ["again", "#c4705a", "Again"],
      ["hard", "#c9a24d", "Hard"],
      ["good", "#6f9a6f", "Good"],
      ["easy", "#5b7fa6", "Easy"],
    ];

    for (i = 0; i < n; i++) {
      (function (e, bx) {
        var cx = bx + bw / 2;
        var a = e.again || 0, h = e.hard || 0, g = e.good || 0, ez = e.easy || 0;
        var segTotal = a + h + g + ez;
        var cards = Math.max(e.cards || 0, segTotal);
        var barH = cards > 0 ? Math.max(7, Math.round((cards / maxCards) * barMaxH)) : 3;
        var by = barBottom - barH;

        var colG = svgEl("g", {
          "class": "sp-chart-col" + (e.break_kind === "long" ? " sp-col-long" : "")
        });
        var tipLines = ["#" + e.num + (e.started_at ? " (" + e.started_at + "\u2013" + (e.ended_at || "") + ")" : "") +
          (e.break_kind === "long" ? " \u2022 Long break" : "")];
        tipLines.push(cards + " cards" + (e.retention != null ? " \u00b7 " + e.retention + "% retention" : ""));
        if (segTotal > 0) tipLines.push("Easy " + ez + " \u00b7 Good " + g + " \u00b7 Hard " + h + " \u00b7 Again " + a);
        var titleNode = svgEl("title");
        titleNode.textContent = tipLines.join("\n");
        colG.appendChild(titleNode);

        // Background track slot behind the bar
        colG.appendChild(svgEl("rect", {
          x: bx, y: barTop, width: bw, height: barMaxH, rx: 3,
          fill: "var(--sp-track)"
        }));

        if (segTotal > 0) {
          var clipId = "sp-bar-clip-" + i;
          var cp = svgEl("clipPath", { id: clipId });
          cp.appendChild(svgEl("rect", { x: bx, y: by, width: bw, height: barH, rx: 3 }));
          defs.appendChild(cp);

          var stackG = svgEl("g", { "clip-path": "url(#" + clipId + ")" });
          var curY = barBottom;
          var counts = [a, h, g, ez];
          var drawn = 0;
          for (var sIdx = 0; sIdx < segColors.length; sIdx++) {
            var cnt = counts[sIdx];
            if (!cnt) continue;
            var isLastSeg = true;
            for (var rem = sIdx + 1; rem < counts.length; rem++) {
              if (counts[rem] > 0) { isLastSeg = false; break; }
            }
            var sh = isLastSeg ? (barH - drawn) : Math.max(1, Math.round((cnt / segTotal) * barH));
            if (sh <= 0) continue;
            curY -= sh;
            drawn += sh;
            stackG.appendChild(svgEl("rect", {
              x: bx, y: curY, width: bw, height: sh + 0.5,
              fill: segColors[sIdx][1]
            }));
          }
          colG.appendChild(stackG);
        } else {
          colG.appendChild(svgEl("rect", {
            x: bx, y: by, width: bw, height: barH, rx: 2,
            fill: "var(--sp-accent)", opacity: "0.7"
          }));
        }

        var numTxt = svgEl("text", { x: cx.toFixed(1), y: labelY, "class": "sp-chart-num" });
        numTxt.textContent = String(e.num);
        colG.appendChild(numTxt);

        // Full-height transparent hit area for easy hovering
        colG.appendChild(svgEl("rect", {
          x: bx - 2, y: 0, width: bw + 4, height: H,
          fill: "transparent"
        }));

        colEls.push({ num: e.num, el: colG });
        colG.addEventListener("mousedown", function (ev) {
          ev.preventDefault();
        });
        colG.addEventListener("click", function (ev) {
          ev.preventDefault();
          ev.stopPropagation();
          var key = String(e.num);
          if (ev.metaKey || ev.ctrlKey) {
            if (selectedSessions[key]) delete selectedSessions[key];
            else selectedSessions[key] = true;
          } else {
            var keys = Object.keys(selectedSessions);
            if (keys.length === 1 && selectedSessions[key]) {
              selectedSessions = {};
            } else {
              selectedSessions = {};
              selectedSessions[key] = true;
            }
          }
          refreshChartSelectionUI();
        });
        colG.addEventListener("mouseenter", function () {
          chartHost.classList.add("sp-hovering");
          colG.classList.add("sp-col-active");
          if (hoverEl) hoverEl.textContent = fmtEntry(e);
        });
        colG.addEventListener("mouseleave", function () {
          chartHost.classList.remove("sp-hovering");
          colG.classList.remove("sp-col-active");
          var selNums = getSelectedNums(items);
          if (hoverEl) {
            hoverEl.textContent = selNums.length
              ? selNums.map(function (num) { return "#" + num; }).join(", ")
              : defaultReadout;
          }
        });

        svg.appendChild(colG);

        if (i < n - 1 && e.break_kind === "long") {
          var divX = bx + bw + (gap + cycleGap) / 2;
          svg.appendChild(svgEl("line", {
            x1: divX.toFixed(1), y1: barTop, x2: divX.toFixed(1), y2: barBottom,
            stroke: "var(--sp-hover-edge)", "stroke-width": "1", "stroke-dasharray": "2 2"
          }));
        }
      })(items[i], xPos[i]);
    }

    refreshChartSelectionUI();
    chartHost.appendChild(svg);
  }

  function renderBreakPunctuality(todayBreaks) {
    var box = $("sp-st-breaks-box");
    var host = $("sp-st-breaks-chart");
    var hoverEl = $("sp-breaks-hover");
    var titleEl = $("sp-breaks-title");
    if (!box || !host) return;

    host.innerHTML = "";
    host.classList.remove("sp-hovering");
    var items = Array.isArray(todayBreaks) ? todayBreaks : [];
    if (!items.length) {
      box.style.display = "none";
      return;
    }
    box.style.display = "block";
    var n = items.length;
    if (titleEl) titleEl.textContent = "Today's breaks (" + n + ")";

    var onTime = 0;
    var sumDelta = 0;
    var maxAbs = 30;
    for (var i = 0; i < n; i++) {
      var d = Number(items[i].delta_sec || 0);
      if (d <= 0) onTime++;
      sumDelta += d;
      if (Math.abs(d) > maxAbs) maxAbs = Math.abs(d);
    }
    maxAbs = Math.min(300, Math.max(45, maxAbs));
    var avgD = Math.round(sumDelta / n);
    var avgFmt = avgD === 0 ? "0s" : ((avgD > 0 ? "+" : "-") + Math.abs(avgD) + "s");
    var defaultReadout = "On time " + onTime + "/" + n + " \u00b7 avg " + avgFmt;
    if (hoverEl) hoverEl.textContent = defaultReadout;

    function fmtDelta(sec) {
      var s = Math.round(Number(sec || 0));
      if (s === 0) return "0:00";
      var sign = s > 0 ? "+" : "-";
      var a = Math.abs(s);
      return sign + Math.floor(a / 60) + ":" + (a % 60 < 10 ? "0" : "") + (a % 60);
    }

    function fmtEntry(b) {
      var line = "#" + b.num + " \u00b7 " + fmtFloor(b.target_sec || 0) + " \u2192 " +
        fmtFloor(b.actual_sec || 0) + " (" + fmtDelta(b.delta_sec || 0) + ")";
      if (b.quiz_sec > 0) line += " \u00b7 quiz " + fmtFloor(b.quiz_sec);
      return line;
    }

    var W = 236, H = 46;
    var zeroY = 20;
    var upMax = 16, downMax = 14;
    var padX = 4;
    var usableW = W - padX * 2;
    var gap = n > 10 ? 3 : 5;
    var bw = Math.min(18, Math.max(7, (usableW - gap * Math.max(0, n - 1)) / n));
    var groupW = n * bw + Math.max(0, n - 1) * gap;
    var startX = Math.max(padX, (W - groupW) / 2);

    var svg = svgEl("svg", { viewBox: "0 0 " + W + " " + H, role: "img", "aria-label": "Break punctuality chart" });
    svg.appendChild(svgEl("line", {
      x1: padX, y1: zeroY, x2: W - padX, y2: zeroY,
      stroke: "var(--sp-hover-edge)", "stroke-width": "1", "stroke-dasharray": "2 2"
    }));

    for (var j = 0; j < n; j++) {
      (function (b, idx) {
        var bx = startX + idx * (bw + gap);
        var cx = bx + bw / 2;
        var dSec = Number(b.delta_sec || 0);
        var colG = svgEl("g", { "class": "sp-brk-col" });

        var color = "#6f9a6f";
        if (dSec > 60) color = "#c4705a";
        else if (dSec > 0) color = "#c9a24d";

        if (dSec > 0) {
          var bh = Math.max(3, Math.round(Math.min(1, dSec / maxAbs) * upMax));
          colG.appendChild(svgEl("rect", {
            x: bx.toFixed(1), y: (zeroY - bh).toFixed(1),
            width: bw.toFixed(1), height: bh, rx: 2, fill: color
          }));
        } else {
          var bhDown = Math.max(4, Math.round(Math.min(1, Math.abs(dSec) / maxAbs) * downMax));
          colG.appendChild(svgEl("rect", {
            x: bx.toFixed(1), y: zeroY,
            width: bw.toFixed(1), height: bhDown, rx: 2, fill: color
          }));
        }

        if (b.quiz_sec > 0) {
          colG.appendChild(svgEl("circle", {
            cx: cx.toFixed(1), cy: zeroY, r: "2",
            fill: "var(--sp-quiz-green)"
          }));
        }

        var numTxt = svgEl("text", { x: cx.toFixed(1), y: H - 2, "class": "sp-brk-num" });
        numTxt.textContent = String(b.num);
        colG.appendChild(numTxt);

        colG.appendChild(svgEl("rect", {
          x: (bx - 2).toFixed(1), y: 0, width: (bw + 4).toFixed(1), height: H, fill: "transparent"
        }));

        colG.addEventListener("mouseenter", function () {
          host.classList.add("sp-hovering");
          colG.classList.add("sp-col-active");
          if (hoverEl) hoverEl.textContent = fmtEntry(b);
        });
        colG.addEventListener("mouseleave", function () {
          host.classList.remove("sp-hovering");
          colG.classList.remove("sp-col-active");
          if (hoverEl) hoverEl.textContent = defaultReadout;
        });

        svg.appendChild(colG);
      })(items[j], j);
    }

    host.appendChild(svg);
  }

  function getSelectedNums(logItems) {
    var out = [];
    var items = Array.isArray(logItems) ? logItems : (state && state.today_log ? state.today_log : []);
    var valid = {};
    for (var i = 0; i < items.length; i++) valid[String(items[i].num)] = true;
    Object.keys(selectedSessions).forEach(function (k) {
      if (selectedSessions[k] && valid[k]) out.push(Number(k));
    });
    out.sort(function (a, b) { return a - b; });
    return out;
  }

  function renderQuiz(q) {
    var panel = $("sp-quiz-panel");
    if (!panel) return;
    if (!q || !q.open) {
      pendingDeleteQuizId = "";
      return;
    }

    var skel = $("sp-q-skeleton");
    var errBox = $("sp-q-error");
    var body = $("sp-q-body");
    var doneBox = $("sp-q-done");
    var counter = $("sp-q-counter");
    var moreBadge = $("sp-q-more-badge");
    var delBtn = $("sp-q-del");
    var delConfirm = $("sp-q-del-confirm");

    if (moreBadge) moreBadge.style.display = q.loading_more ? "inline-block" : "none";
    skel.style.display = "none";
    errBox.style.display = "none";
    body.style.display = "none";
    doneBox.style.display = "none";

    var cur = q.current;
    if (!cur || pendingDeleteQuizId !== cur.id) {
      pendingDeleteQuizId = "";
    }
    if (delBtn) delBtn.style.display = (cur && !q.loading && !q.completed) ? "inline-flex" : "none";
    if (delConfirm) delConfirm.style.display = (pendingDeleteQuizId && cur && pendingDeleteQuizId === cur.id) ? "flex" : "none";

    if (q.loading) {
      counter.textContent = "Generating Qbank quiz\u2026";
      skel.style.display = "block";
      return;
    }
    if (q.completed) {
      counter.textContent = "Complete \u00b7 " + q.correct_count + "/" + q.total;
      var pct = q.total > 0 ? Math.round((100 * q.correct_count) / q.total) : 0;
      $("sp-q-done-score").textContent =
        "You answered " + q.correct_count + " of " + q.total + " correctly (" + pct + "%). " +
        "Your break timer has resumed.";
      doneBox.style.display = "block";
      return;
    }
    if (q.error && !cur) {
      counter.textContent = "Quiz";
      errBox.textContent = q.error;
      errBox.style.display = "block";
      return;
    }
    if (!cur) return;

    counter.textContent = "Question " + (q.index + 1) + " of " + q.total +
      (q.answered_count ? " \u00b7 Score " + q.correct_count + "/" + q.answered_count : "");
    $("sp-q-stem").textContent = cur.question || "";

    var optHost = $("sp-q-options");
    optHost.innerHTML = "";
    var opts = Array.isArray(cur.options) ? cur.options : [];
    var answered = cur.chosen != null;
    for (var idx = 0; idx < opts.length; idx++) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "sp-q-opt";
      btn.dataset.local = "quizopt";
      btn.dataset.quizId = cur.id;
      btn.dataset.optIdx = String(idx);
      if (answered) {
        btn.classList.add("sp-q-locked");
        if (idx === cur.correct_index) btn.classList.add("sp-q-correct");
        else if (idx === cur.chosen) btn.classList.add("sp-q-wrong");
        else btn.classList.add("sp-q-dim");
      }
      var letter = document.createElement("span");
      letter.className = "sp-q-letter";
      letter.textContent = String.fromCharCode(65 + idx);
      var txt = document.createElement("span");
      txt.textContent = opts[idx];
      btn.appendChild(letter);
      btn.appendChild(txt);
      optHost.appendChild(btn);
    }

    var fbBox = $("sp-q-feedback");
    if (answered) {
      fbBox.style.display = "block";
      var isOk = cur.chosen === cur.correct_index;
      var verdictEl = $("sp-q-verdict");
      verdictEl.textContent = isOk ? "Correct" : "Incorrect";
      verdictEl.className = isOk ? "sp-v-ok" : "sp-v-bad";
      $("sp-q-explanation").textContent = cur.explanation || "";

      var notesHost = $("sp-q-notes");
      notesHost.innerHTML = "";
      var nids = Array.isArray(cur.note_ids) ? cur.note_ids : [];
      for (var ni = 0; ni < nids.length; ni++) {
        var pill = document.createElement("span");
        pill.className = "sp-q-note-pill";
        pill.setAttribute("role", "button");
        pill.dataset.local = "quiznote";
        pill.dataset.nid = String(nids[ni]);
        pill.textContent = "Note #" + (ni + 1);
        pill.title = "Open linked flashcard in Anki Browser";
        notesHost.appendChild(pill);
      }
    } else {
      fbBox.style.display = "none";
    }

    var prevBtn = $("sp-q-prev");
    var nextBtn = $("sp-q-next");
    if (prevBtn) prevBtn.classList.toggle("sp-off", q.index <= 0);
    if (nextBtn) nextBtn.textContent = (q.index + 1 >= q.total) ? "Finish" : "Next";
    body.style.display = "block";
  }

  function sync(s) {
    state = s;
    endAt = performance.now() + s.remaining * 1000;
    if (s.expired) {
      expiredStart = performance.now() - (s.expired_elapsed || 0) * 1000;
    }
    quizElapsedStart = performance.now() - ((s.quiz_elapsed || 0) * 1000);
    if (s.prayer && s.prayer.active) prayerEnd = performance.now() + s.prayer.remaining * 1000;
    applyLook();
    lastText = "";
    lastBreakText = "";
    lastQuizElapsedText = "";
    lastPrayerText = "";
    render();
  }

  function chime() {
    try {
      var AC = window.AudioContext || window.webkitAudioContext;
      var ctx = new AC();
      var t0 = ctx.currentTime + 0.02;
      [[659.25, 0], [987.77, 0.22]].forEach(function (n) {
        var osc = ctx.createOscillator(), gain = ctx.createGain();
        osc.type = "sine";
        osc.frequency.value = n[0];
        gain.gain.setValueAtTime(0.0001, t0 + n[1]);
        gain.gain.exponentialRampToValueAtTime(0.09, t0 + n[1] + 0.03);
        gain.gain.exponentialRampToValueAtTime(0.0001, t0 + n[1] + 1.4);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(t0 + n[1]);
        osc.stop(t0 + n[1] + 1.5);
      });
      setTimeout(function () { ctx.close(); }, 2200);
    } catch (e) { /* audio is optional */ }
  }

  function send(msg) {
    if (typeof pycmd === "function") pycmd("steadypomo:" + msg);
  }

  // ---------- dragging ----------
  function onDown(e) {
    if (!state || !state.draggable || e.button !== 0) return;
    if (e.target.closest(".sp-btn")) return; // buttons stay buttons
    var r = $("sp-pill").getBoundingClientRect();
    drag = { id: e.pointerId, sx: e.clientX, sy: e.clientY, ox: r.left, oy: r.top, moved: false };
  }

  function onMove(e) {
    if (!drag || e.pointerId !== drag.id) return;
    var pill = $("sp-pill");
    var dx = e.clientX - drag.sx, dy = e.clientY - drag.sy;
    if (!drag.moved) {
      if (Math.abs(dx) + Math.abs(dy) < 5) return; // still a click
      drag.moved = true;
      $("sp-root").classList.add("sp-dragging");
    }
    var vw = window.innerWidth, vh = window.innerHeight;
    pill.style.right = pill.style.bottom = "auto";
    pill.style.left = clamp(drag.ox + dx, EDGE, vw - pill.offsetWidth - EDGE) + "px";
    pill.style.top = clamp(drag.oy + dy, EDGE, vh - pill.offsetHeight - EDGE) + "px";
  }

  function onUp(e) {
    if (!drag || e.pointerId !== drag.id) return;
    var moved = drag.moved;
    drag = null;
    if (!moved) return;
    swallowClick = true;
    setTimeout(function () { swallowClick = false; }, 0);

    var r = $("sp-pill").getBoundingClientRect();
    var vw = window.innerWidth, vh = window.innerHeight;
    var h = r.left + r.width / 2 > vw / 2 ? "right" : "left";
    var v = r.top + r.height / 2 > vh / 2 ? "bottom" : "top";
    var x = (h === "left" ? r.left : vw - r.right) / vw;
    var y = (v === "top" ? r.top : vh - r.bottom) / vh;
    state.position = "custom";
    state.custom = { h: h, v: v, x: x, y: y };
    applyLook();
    send("move:" + h + ":" + x.toFixed(4) + ":" + v + ":" + y.toFixed(4));
  }

  function isBreakCoverActive() {
    if (!state) return false;
    var pr = state.prayer || {};
    return !!(pr.active || (state.break_screen && state.mode !== "focus"));
  }

  function onKeyDown(e) {
    if (!isBreakCoverActive()) return;
    if (state.tolerance && state.mode !== "focus") {
      if ((e.key === "z" || e.key === "Z" || e.key === "u" || e.key === "U") && !e.altKey && !e.shiftKey) {
        e.preventDefault();
        e.stopPropagation();
        send("undo");
        return;
      }
      e.preventDefault();
      e.stopPropagation();
      return;
    }
    // After tolerance window: allow 'd'/'D' to exit to Decks, and allow break games input
    if ((e.key === "d" || e.key === "D") && !e.metaKey && !e.ctrlKey && !e.altKey) {
      if (!e.target || (e.target.tagName !== "INPUT" && e.target.tagName !== "TEXTAREA")) {
        return;
      }
    }
    if (e.target && e.target.id === "sp-g-keys" && !state.expired && !e.metaKey && !e.ctrlKey) {
      return;
    }
    e.preventDefault();
    e.stopPropagation();
  }

  function bind() {
    var root = $("sp-root");
    if (!root || root.dataset.bound) return;
    root.dataset.bound = "1";
    var pill = $("sp-pill");

    // Keep keyboard focus on the card so space and 1–4 keep working.
    root.addEventListener("mousedown", function (e) {
      if (e.target.closest("[data-cmd]") || e.target.closest("[data-local]") || e.target.closest("#sp-pill")) {
        e.preventDefault();
      }
    });
    root.addEventListener("click", function (e) {
      if (swallowClick) { swallowClick = false; e.preventDefault(); e.stopPropagation(); return; }
      var localEl = e.target.closest("[data-local]");
      if (localEl) {
        var act = localEl.dataset.local;
        e.preventDefault();
        e.stopPropagation();
        if (act === "mute") {
          muted = !muted;
          applyLook();
        } else if (act === "quizstart") {
          var selNums = getSelectedNums();
          send(selNums.length ? ("quizstart:" + selNums.join(",")) : "quizstart");
        } else if (act === "quizopt") {
          if (localEl.classList.contains("sp-q-locked")) return;
          send("quizanswer:" + localEl.dataset.quizId + ":" + localEl.dataset.optIdx);
        } else if (act === "quiznote") {
          send("quiznote:" + localEl.dataset.nid);
        } else if (act === "quizdelask") {
          if (state && state.quiz && state.quiz.current) {
            pendingDeleteQuizId = state.quiz.current.id;
            renderQuiz(state.quiz);
          }
        } else if (act === "quizdelcancel") {
          pendingDeleteQuizId = "";
          if (state && state.quiz) renderQuiz(state.quiz);
        } else if (act === "quizdelconfirm") {
          if (pendingDeleteQuizId) {
            var qid = pendingDeleteQuizId;
            pendingDeleteQuizId = "";
            send("quizdelete:" + qid);
          }
        }
        return;
      }
      if (state && state.expired && state.mode !== "focus" && e.target.closest("#sp-break")) {
        var quizOpen = !!(state.quiz && state.quiz.open);
        if (quizOpen || e.target.closest("#sp-quiz-panel") || e.target.closest("#sp-st-chart-box") ||
            e.target.closest("#sp-st-breaks-box") || e.target.closest("#sp-msg-nav") || e.target.closest("#sp-break-quiz")) {
          // Do not dismiss expired break when interacting with Quiz or chart selection.
          var cmdInExpired = e.target.closest("[data-cmd]");
          if (cmdInExpired && cmdInExpired.dataset.cmd !== "toggle" && cmdInExpired.dataset.cmd !== "skip") {
            e.preventDefault();
            e.stopPropagation();
            send(cmdInExpired.dataset.cmd);
          }
          return;
        }
        e.preventDefault();
        e.stopPropagation();
        send("dismissbreak");
        return;
      }
      if (state && state.mode !== "focus" && !state.tolerance) {
        if (e.target.closest("#sp-dot") || (state.expired && e.target.closest("#sp-time"))) {
          e.preventDefault();
          e.stopPropagation();
          send("togglebreakscreen");
          return;
        }
      }
      var el = e.target.closest("[data-cmd]");
      if (!el) return;
      if (el.dataset.cmd === "toggle" && state && state.card_mode && state.mode === "focus") return;
      if (state && state.expired && el.dataset.cmd === "toggle") return;
      e.preventDefault();
      e.stopPropagation();
      send(el.dataset.cmd);
    }, true);

    pill.addEventListener("pointerdown", onDown);
    // Track on the window so a fast drag can't outrun the pill.
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onUp);
    window.addEventListener("resize", place);
    window.addEventListener("keydown", onKeyDown, true);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bind);
  } else {
    bind();
  }
  var ticker = setInterval(render, 250);

  function pulse(color, target) {
    var root = $("sp-root");
    if (!root || !color) return;
    target = target || "both";
    if (pulseTimer) {
      clearTimeout(pulseTimer);
      pulseTimer = null;
    }
    // Remove pulse classes briefly so consecutive fast answers still re-trigger the bounce
    root.classList.remove("sp-pulse-thread", "sp-pulse-pill");
    void root.offsetWidth;
    pulseState = { color: color, target: target };
    root.style.setProperty("--sp-pulse-color", color);
    if (target === "thread" || target === "both") root.classList.add("sp-pulse-thread");
    if (target === "pill" || target === "both") root.classList.add("sp-pulse-pill");
    pulseTimer = setTimeout(function () {
      pulseState = null;
      pulseTimer = null;
      if ($("sp-root")) {
        $("sp-root").classList.remove("sp-pulse-thread", "sp-pulse-pill");
      }
    }, 520);
  }

  window.SteadyPomo = {
    sync: sync,
    chime: chime,
    pulse: pulse,
    stop: function () {
      clearInterval(ticker);
      if (pulseTimer) clearTimeout(pulseTimer);
      if (document.documentElement) {
        document.documentElement.classList.remove("sp-lock-scroll");
      }
      window.removeEventListener("resize", place);
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onUp);
      window.removeEventListener("keydown", onKeyDown, true);
    },
  };
})();
