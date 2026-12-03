(function () {
  "use strict";
  // Background sounds. Everything is generated live with Web Audio, so there are no
  // audio files to download and it all works offline.
  if (window.SteadySound && window.SteadySound.stop) window.SteadySound.stop();

  // Loudness of each sound at the same volume setting, so switching between them doesn't jump.
  var LEVEL = { storm: 1.8, rain: 2.25, waves: 1.6, wind: 3.0, fire: 1.6, white: 0.35, pink: 1.0, brown: 1.0 };
  // Timed sounds (drops, waves, gusts, crackles, thunder) are planned AHEAD seconds in advance,
  // so a busy moment in Anki can't interrupt them.
  var FADE_IN = 2.0, FADE_OUT = 1.5, AHEAD = 4, TICK = 250;

  function rand(lo, hi) { return lo + Math.random() * (hi - lo); }

  // If Anki was frozen for longer than we plan ahead, carry on from now: missed events are
  // skipped, never played late all at once.
  function catchUp(ctx, t) { return Math.max(t, ctx.currentTime + 0.05); }

  // ---------------------------------------------------------------- noise
  var bufferCache = [];
  function noise(ctx, type) {
    for (var c = 0; c < bufferCache.length; c++) {
      if (bufferCache[c].ctx === ctx && bufferCache[c].type === type) return bufferCache[c].buf;
    }
    // Longer loops, a different length for each kind, so no seams ever line up.
    var seconds = { white: 13, pink: 17, brown: 19 }[type] || 17;
    var rate = ctx.sampleRate, len = Math.floor(rate * seconds), fade = Math.floor(rate * 0.5);
    var buf = ctx.createBuffer(2, len, rate);
    for (var ch = 0; ch < 2; ch++) {
      // Make a little extra and fold the end over the start, so the loop has no seam to hear.
      // The blend is equal-power: two unrelated noises mixed half-and-half (a plain linear blend)
      // come out ~3 dB quieter, which you hear as a little dip each time the loop comes round.
      var tmp = new Float32Array(len + fade);
      var b0 = 0, b1 = 0, b2 = 0, b3 = 0, b4 = 0, b5 = 0, b6 = 0, last = 0;
      for (var i = 0; i < tmp.length; i++) {
        var w = Math.random() * 2 - 1;
        if (type === "white") {
          tmp[i] = w;
        } else if (type === "pink") { // Paul Kellet's pink filter
          b0 = 0.99886 * b0 + w * 0.0555179; b1 = 0.99332 * b1 + w * 0.0750759;
          b2 = 0.96900 * b2 + w * 0.1538520; b3 = 0.86650 * b3 + w * 0.3104856;
          b4 = 0.55000 * b4 + w * 0.5329522; b5 = -0.7616 * b5 - w * 0.0168980;
          tmp[i] = (b0 + b1 + b2 + b3 + b4 + b5 + b6 + w * 0.5362) * 0.11;
          b6 = w * 0.115926;
        } else { // brown: gently leaky random walk
          last = (last + 0.02 * w) / 1.02;
          tmp[i] = last * 3.5;
        }
      }
      for (var j = 0; j < fade; j++) {
        var a = (j / fade) * Math.PI / 2;
        tmp[j] = tmp[j] * Math.sin(a) + tmp[len + j] * Math.cos(a);
      }
      buf.getChannelData(ch).set(tmp.subarray(0, len));
    }
    bufferCache.push({ ctx: ctx, type: type, buf: buf });
    return buf;
  }

  function loop(ctx, type, nodes) {
    var s = ctx.createBufferSource();
    s.buffer = noise(ctx, type);
    s.loop = true;
    s.start(ctx.currentTime, rand(0, 7)); // random start point, so layers don't line up
    nodes.push(s);
    return s;
  }

  function filter(ctx, kind, freq, q) {
    var f = ctx.createBiquadFilter();
    f.type = kind;
    f.frequency.value = freq;
    if (q != null) f.Q.value = q;
    return f;
  }

  function gain(ctx, v) {
    var g = ctx.createGain();
    g.gain.value = v;
    return g;
  }

  function chain() {
    for (var i = 0; i < arguments.length - 1; i++) arguments[i].connect(arguments[i + 1]);
    return arguments[arguments.length - 1];
  }

  // A tiny burst of filtered noise: a raindrop or a crackle.
  function tick(ctx, out, at, opts) {
    var s = ctx.createBufferSource();
    s.buffer = noise(ctx, "white");
    var f = filter(ctx, opts.type, opts.freq, opts.q);
    var g = ctx.createGain();
    g.gain.setValueAtTime(0, at);
    g.gain.linearRampToValueAtTime(opts.amp, at + opts.attack);
    g.gain.exponentialRampToValueAtTime(0.0001, at + opts.attack + opts.decay);
    var last = g;
    if (ctx.createStereoPanner) {
      var p = ctx.createStereoPanner();
      p.pan.value = rand(-0.8, 0.8);
      g.connect(p);
      last = p;
    }
    chain(s, f, g);
    last.connect(out);
    s.start(at, rand(0, 7));
    s.stop(at + opts.attack + opts.decay + 0.02);
  }

  // Steady rain: a hiss on everything, a low rumble underneath, and drops landing nearby.
  function rainLayer(ctx, out, heavy) {
    var nodes = [];
    chain(loop(ctx, "pink", nodes), filter(ctx, "highpass", 400), filter(ctx, "lowpass", 7000), gain(ctx, 0.55 * heavy), out);
    chain(loop(ctx, "brown", nodes), filter(ctx, "lowpass", 250), gain(ctx, 0.25 * heavy), out);
    var next = ctx.currentTime, rate = 40 * heavy;
    return {
      nodes: nodes,
      schedule: function (until) {
        next = catchUp(ctx, next);
        while (next < until) {
          tick(ctx, out, next, {
            type: "bandpass", freq: rand(1800, 6500), q: rand(1.5, 5),
            amp: rand(0.05, 0.35), attack: 0.002, decay: rand(0.015, 0.06),
          });
          next += -Math.log(1 - Math.random()) / rate; // drops land at random
        }
      },
    };
  }

  // One roll of thunder: a few overlapping low rumbles that swell and die away.
  // Mostly far off (slow, deep); sometimes closer, with a sharper start.
  function thunder(ctx, out, at, close) {
    var parts = close ? Math.floor(rand(3, 5)) : Math.floor(rand(2, 4));
    var pan = rand(-0.6, 0.6);
    for (var i = 0; i < parts; i++) {
      var t0 = at + i * rand(0.25, 1.1) + (i ? rand(0, 0.4) : 0);
      var attack = close && i === 0 ? rand(0.04, 0.12) : rand(0.4, 1.2);
      var decay = rand(2.5, 6.5);
      var amp = (close ? rand(1.3, 1.7) : rand(0.8, 1.1)) * (i ? rand(0.5, 0.9) : 1);
      var s = ctx.createBufferSource();
      s.buffer = noise(ctx, "brown");
      var lp = filter(ctx, "lowpass", 0, 0.7);
      var top = close && i === 0 ? rand(900, 1500) : rand(160, 320);
      lp.frequency.setValueAtTime(top, t0);
      lp.frequency.exponentialRampToValueAtTime(rand(60, 110), t0 + attack + decay); // the rumble sinks as it fades
      var g = ctx.createGain();
      g.gain.setValueAtTime(0.0001, t0);
      g.gain.exponentialRampToValueAtTime(amp, t0 + attack);
      g.gain.exponentialRampToValueAtTime(0.0001, t0 + attack + decay);
      chain(s, lp, g);
      var last = g;
      if (ctx.createStereoPanner) {
        var p = ctx.createStereoPanner();
        p.pan.value = Math.max(-1, Math.min(1, pan + rand(-0.2, 0.2)));
        g.connect(p);
        last = p;
      }
      last.connect(out);
      s.start(t0, rand(0, 10));
      s.stop(t0 + attack + decay + 0.1);
    }
  }

  // ---------------------------------------------------------------- the sounds
  // Each returns { nodes, schedule(until) }. schedule() queues timed events up to `until`.
  var SOUNDS = {
    white: function (ctx, out) {
      var nodes = [];
      chain(loop(ctx, "white", nodes), filter(ctx, "lowpass", 9000), out);
      return { nodes: nodes };
    },
    pink: function (ctx, out) {
      var nodes = [];
      chain(loop(ctx, "pink", nodes), out);
      return { nodes: nodes };
    },
    brown: function (ctx, out) {
      var nodes = [];
      chain(loop(ctx, "brown", nodes), filter(ctx, "lowpass", 1000), out);
      return { nodes: nodes };
    },

    rain: function (ctx, out) {
      return rainLayer(ctx, out, 1);
    },

    storm: function (ctx, out) {
      var rain = rainLayer(ctx, out, 1.25); // a heavier downpour
      var nextThunder = ctx.currentTime + rand(4, 12);
      return {
        nodes: rain.nodes,
        schedule: function (until) {
          rain.schedule(until);
          nextThunder = catchUp(ctx, nextThunder);
          while (nextThunder < until) {
            thunder(ctx, out, nextThunder, Math.random() < 0.25);
            nextThunder += rand(20, 70); // a roll every 20 to 70 seconds, at random
          }
        },
      };
    },

    waves: function (ctx, out) {
      var nodes = [];
      var bodyF = filter(ctx, "lowpass", 400), body = gain(ctx, 0.15);
      chain(loop(ctx, "brown", nodes), bodyF, body, out);
      var foamF = filter(ctx, "highpass", 1200), foam = gain(ctx, 0.0);
      chain(loop(ctx, "pink", nodes), foamF, foam, out);
      var next = ctx.currentTime;
      return {
        nodes: nodes,
        schedule: function (until) { // one wave at a time: swell, break, wash back
          next = catchUp(ctx, next);
          while (next < until) {
            var len = rand(7, 12), rise = len * rand(0.35, 0.45), peak = rand(0.75, 1.0);
            body.gain.setValueAtTime(0.15, next);
            body.gain.linearRampToValueAtTime(peak, next + rise);
            body.gain.linearRampToValueAtTime(0.15, next + len);
            bodyF.frequency.setValueAtTime(350, next);
            bodyF.frequency.linearRampToValueAtTime(rand(1400, 2000), next + rise);
            bodyF.frequency.linearRampToValueAtTime(350, next + len);
            foam.gain.setValueAtTime(0, next);
            foam.gain.setValueAtTime(0, next + rise * 0.8);
            foam.gain.linearRampToValueAtTime(peak * 0.35, next + rise + 0.6);
            foam.gain.linearRampToValueAtTime(0, next + len * 0.85);
            next += len;
          }
        },
      };
    },

    wind: function (ctx, out) {
      var nodes = [], layers = [];
      for (var i = 0; i < 2; i++) {
        var f = filter(ctx, "bandpass", rand(300, 700), 1.2), g = gain(ctx, 0.5);
        chain(loop(ctx, "pink", nodes), f, g, out);
        layers.push({ f: f, g: g, next: ctx.currentTime });
      }
      chain(loop(ctx, "brown", nodes), filter(ctx, "lowpass", 200), gain(ctx, 0.2), out);
      return {
        nodes: nodes,
        schedule: function (until) { // gusts: the pitch and strength drift slowly
          layers.forEach(function (l) {
            l.next = catchUp(ctx, l.next);
            while (l.next < until) {
              var dur = rand(3, 7), strong = Math.random() < 0.3;
              l.f.frequency.linearRampToValueAtTime(strong ? rand(700, 1100) : rand(250, 600), l.next + dur);
              l.g.gain.linearRampToValueAtTime(strong ? rand(0.8, 1.1) : rand(0.1, 0.45), l.next + dur);
              l.next += dur;
            }
          });
        },
      };
    },

    fire: function (ctx, out) {
      var nodes = [];
      chain(loop(ctx, "brown", nodes), filter(ctx, "lowpass", 400), gain(ctx, 0.5), out); // the roar
      chain(loop(ctx, "pink", nodes), filter(ctx, "bandpass", 900, 0.7), gain(ctx, 0.08), out); // hiss
      var next = ctx.currentTime;
      return {
        nodes: nodes,
        schedule: function (until) { // crackles, sometimes in little clusters
          next = catchUp(ctx, next);
          while (next < until) {
            var n = Math.random() < 0.25 ? Math.floor(rand(2, 5)) : 1;
            for (var k = 0; k < n; k++) {
              tick(ctx, out, next + k * rand(0.01, 0.05), {
                type: "highpass", freq: rand(1200, 3500), q: 0.7,
                amp: rand(0.05, 0.35), attack: 0.001, decay: rand(0.004, 0.03),
              });
            }
            next += -Math.log(1 - Math.random()) / 7; // about 7 a second
          }
        },
      };
    },
  };

  // Build a sound into any context; also used to check them offline.
  function build(ctx, kind, dest) {
    var level = gain(ctx, LEVEL[kind] || 1);
    level.connect(dest);
    var s = SOUNDS[kind](ctx, level);
    s.level = level;
    if (s.schedule) s.schedule(ctx.currentTime + AHEAD);
    return s;
  }

  function teardown(s) {
    (s.nodes || []).forEach(function (n) { try { n.stop(); } catch (e) { /* already stopped */ } });
    try { s.level.disconnect(); } catch (e) { /* gone */ }
  }

  // ---------------------------------------------------------------- live playback
  var ctx = null, current = null, timer = null, limiter = null;

  function volumeGain(v) {
    v = Math.max(0, Math.min(100, Number(v) || 0)) / 100;
    return v * v * 0.6; // ears hear volume roughly logarithmically
  }

  function fadeOut(s) {
    var now = ctx.currentTime;
    s.out.gain.cancelScheduledValues(now);
    s.out.gain.setValueAtTime(s.out.gain.value, now);
    s.out.gain.linearRampToValueAtTime(0, now + FADE_OUT);
    setTimeout(function () { teardown(s); s.out.disconnect(); }, FADE_OUT * 1000 + 100);
  }

  function pump() {
    if (current && current.schedule) current.schedule(ctx.currentTime + AHEAD);
  }

  function update(cfg) {
    var want = cfg && cfg.play && SOUNDS[cfg.kind];
    if (!want) {
      if (current) { fadeOut(current); current = null; }
      if (timer) { clearInterval(timer); timer = null; }
      return;
    }
    try {
      if (!ctx) {
        var AC = window.AudioContext || window.webkitAudioContext;
        if (!AC) return;
        ctx = new AC();
        // A safety limiter on the way out: loud moments (a close thunderclap at full volume)
        // get held down instead of distorting.
        limiter = ctx.createDynamicsCompressor();
        limiter.threshold.value = -6;
        limiter.knee.value = 3;
        limiter.ratio.value = 20;
        limiter.attack.value = 0.003;
        limiter.release.value = 0.25;
        limiter.connect(ctx.destination);
      }
      if (ctx.state === "suspended" && ctx.resume) ctx.resume();
    } catch (e) { return; }

    var target = volumeGain(cfg.volume);
    if (current && current.kind === cfg.kind) {
      current.out.gain.setTargetAtTime(target, ctx.currentTime, 0.3);
      return;
    }
    if (current) fadeOut(current);
    var out = ctx.createGain();
    out.gain.setValueAtTime(0, ctx.currentTime);
    out.gain.linearRampToValueAtTime(target, ctx.currentTime + FADE_IN);
    out.connect(limiter);
    current = build(ctx, cfg.kind, out);
    current.kind = cfg.kind;
    current.out = out;
    if (!timer) timer = setInterval(pump, TICK);
  }

  window.SteadySound = {
    update: update,
    build: build,
    kinds: Object.keys(SOUNDS),
    stop: function () {
      if (timer) clearInterval(timer);
      timer = null;
      if (current) { teardown(current); current = null; }
      if (ctx && ctx.close) { try { ctx.close(); } catch (e) { /* closing */ } }
      ctx = null;
      limiter = null;
    },
  };
})();
