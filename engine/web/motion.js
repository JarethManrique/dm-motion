/**
 * dm-motion: deterministic motion-graphics runtime for continuous-camera scenes.
 * Pure client-side JavaScript with zero external dependencies (MIT License).
 */
(function (global) {
  'use strict';

  function clamp(v, min, max) {
    if (min === void 0) min = 0;
    if (max === void 0) max = 1;
    return v < min ? min : v > max ? max : v;
  }

  function lerp(a, b, t) {
    return a + (b - a) * t;
  }

  function invLerp(a, b, v) {
    if (a === b) return 0;
    return clamp((v - a) / (b - a), 0, 1);
  }

  function mapRange(v, inMin, inMax, outMin, outMax) {
    return lerp(outMin, outMax, invLerp(inMin, inMax, v));
  }

  function smoothstep(x) {
    var c = clamp(x, 0, 1);
    return c * c * (3 - 2 * c);
  }

  function segment(t, t0, t1, easeFn) {
    var u = invLerp(t0, t1, t);
    return easeFn ? easeFn(u) : u;
  }

  function easeOutCubic(x) {
    var c = clamp(x, 0, 1);
    return 1 - Math.pow(1 - c, 3);
  }

  function easeInOutCubic(x) {
    var c = clamp(x, 0, 1);
    return c < 0.5 ? 4 * c * c * c : 1 - Math.pow(-2 * c + 2, 3) / 2;
  }

  function easeInOutQuart(x) {
    var c = clamp(x, 0, 1);
    return c < 0.5 ? 8 * c * c * c * c : 1 - Math.pow(-2 * c + 2, 4) / 2;
  }

  function easeOutExpo(x) {
    var c = clamp(x, 0, 1);
    return c === 1 ? 1 : 1 - Math.pow(2, -10 * c);
  }

  function easeOutBack(x, s) {
    if (s === void 0) s = 1.70158;
    var c = clamp(x, 0, 1) - 1;
    return 1 + (s + 1) * c * c * c + s * c * c;
  }

  /**
   * Closed-form analytical spring-damper response from 0 to 1.
   * Deterministic for any t >= 0.
   */
  function spring(t, opts) {
    if (t <= 0) return 0;
    opts = opts || {};
    var stiffness = opts.stiffness !== undefined ? opts.stiffness : 180;
    var damping = opts.damping !== undefined ? opts.damping : 20;
    var mass = opts.mass !== undefined ? opts.mass : 1;
    var v0 = opts.velocity !== undefined ? opts.velocity : 0;

    var w0 = Math.sqrt(stiffness / mass);
    var zeta = damping / (2 * Math.sqrt(stiffness * mass));
    var x0 = -1; // displacement from equilibrium (target = 0 in shifted frame, final = 1 + y)

    if (zeta < 1 - 1e-6) {
      var wd = w0 * Math.sqrt(1 - zeta * zeta);
      var A = x0;
      var B = (zeta * w0 * x0 + v0) / wd;
      var env = Math.exp(-zeta * w0 * t);
      return 1 + env * (A * Math.cos(wd * t) + B * Math.sin(wd * t));
    }
    if (Math.abs(zeta - 1) <= 1e-6) {
      var envC = Math.exp(-w0 * t);
      return 1 + envC * (x0 + (v0 + w0 * x0) * t);
    }
    var g = w0 * Math.sqrt(zeta * zeta - 1);
    var r1 = -w0 * zeta + g;
    var r2 = -w0 * zeta - g;
    var c2 = (v0 - r1 * x0) / (r2 - r1);
    var c1 = x0 - c2;
    return 1 + c1 * Math.exp(r1 * t) + c2 * Math.exp(r2 * t);
  }

  function stagger(t, start, index, step, dur, springOpts) {
    var localT = t - (start + index * step);
    if (localT <= 0) return 0;
    if (springOpts) {
      return spring(localT, springOpts);
    }
    return easeOutCubic(clamp(localT / (dur || 0.35), 0, 1));
  }

  function counter(t, t0, dur, from, to, decimals, easeFn) {
    var u = segment(t, t0, t0 + dur, easeFn || easeOutCubic);
    var val = lerp(from, to, u);
    return decimals ? val.toFixed(decimals) : String(Math.round(val));
  }

  var _pathLengthCache = new WeakMap();

  function drawPath(el, progress) {
    if (!el) return;
    var len = _pathLengthCache.get(el);
    if (len === undefined) {
      len = el.getTotalLength();
      _pathLengthCache.set(el, len);
      el.style.strokeDasharray = String(len);
    }
    var p = clamp(progress, 0, 1);
    el.style.strokeDashoffset = String(len * (1 - p));
  }

  /**
   * Continuous 2.5D camera rig interpolating sorted world keyframes.
   */
  function CameraRig(keyframes, viewport) {
    this.keyframes = (keyframes || []).slice().sort(function (a, b) {
      return a.t - b.t;
    });
    this.width = (viewport && viewport.width) || 1080;
    this.height = (viewport && viewport.height) || 1920;
  }

  CameraRig.prototype.sample = function (t) {
    var kfs = this.keyframes;
    if (!kfs.length) {
      return { x: this.width / 2, y: this.height / 2, scale: 1, rot: 0, tiltX: 0, tiltY: 0 };
    }
    if (t <= kfs[0].t) {
      return Object.assign({ scale: 1, rot: 0, tiltX: 0, tiltY: 0 }, kfs[0]);
    }
    var last = kfs[kfs.length - 1];
    if (t >= last.t) {
      return Object.assign({ scale: 1, rot: 0, tiltX: 0, tiltY: 0 }, last);
    }
    for (var i = 0; i < kfs.length - 1; i++) {
      var a = kfs[i];
      var b = kfs[i + 1];
      if (t >= a.t && t <= b.t) {
        var ease = b.ease || easeInOutCubic;
        var u = a.t === b.t ? 1 : ease(invLerp(a.t, b.t, t));
        return {
          x: lerp(a.x, b.x, u),
          y: lerp(a.y, b.y, u),
          scale: lerp(a.scale !== undefined ? a.scale : 1, b.scale !== undefined ? b.scale : 1, u),
          rot: lerp(a.rot || 0, b.rot || 0, u),
          tiltX: lerp(a.tiltX || 0, b.tiltX || 0, u),
          tiltY: lerp(a.tiltY || 0, b.tiltY || 0, u),
        };
      }
    }
    return Object.assign({ scale: 1, rot: 0, tiltX: 0, tiltY: 0 }, last);
  };

  CameraRig.prototype.apply = function (worldEl, t, tiltEl) {
    var s = this.sample(t);
    var cx = this.width * 0.5;
    var cy = this.height * 0.5;
    if (tiltEl) {
      tiltEl.style.transform =
        'rotateX(' + s.tiltX.toFixed(3) + 'deg) rotateY(' + s.tiltY.toFixed(3) + 'deg)';
    }
    if (worldEl) {
      worldEl.style.transformOrigin = '0 0';
      worldEl.style.transform =
        'translate3d(' + cx.toFixed(2) + 'px,' + cy.toFixed(2) + 'px,0) ' +
        'scale(' + s.scale.toFixed(5) + ') ' +
        'rotate(' + s.rot.toFixed(3) + 'deg) ' +
        'translate3d(' + (-s.x).toFixed(2) + 'px,' + (-s.y).toFixed(2) + 'px,0)';
    }
    return s;
  };

  CameraRig.prototype.applyParallax = function (el, state, depth) {
    if (!el || !state) return;
    var d = depth !== undefined ? depth : 0.25;
    var dx = -state.x * d;
    var dy = -state.y * d;
    el.style.transform = 'translate3d(' + dx.toFixed(2) + 'px,' + dy.toFixed(2) + 'px,0)';
  };

  /**
   * Word-by-word dynamic caption renderer from Whisper-compatible word timestamps.
   * Accepts [{ word, start, end }, ...] or [[start, end, word], ...].
   */
  function _normalizeWords(list) {
    if (!Array.isArray(list)) return [];
    var out = [];
    for (var i = 0; i < list.length; i++) {
      var item = list[i];
      if (!item) continue;
      if (Array.isArray(item) && item.length >= 3) {
        out.push({ start: Number(item[0]), end: Number(item[1]), word: String(item[2]).trim() });
      } else if (typeof item === 'object' && item.word) {
        out.push({ start: Number(item.start || 0), end: Number(item.end || 0), word: String(item.word).trim() });
      }
    }
    return out;
  }

  function CaptionOverlay(containerEl, words, opts) {
    this.el = containerEl;
    this.words = _normalizeWords(words);
    this.opts = Object.assign({ maxWordsPerGroup: 3, maxGapSec: 0.45 }, opts || {});
    this.groups = this._buildGroups();
  }

  CaptionOverlay.prototype.setWords = function (words) {
    this.words = _normalizeWords(words);
    this.groups = this._buildGroups();
  };

  var _pendingAssets = [];

  function loadCaptions(containerEl, fallbackWords, opts) {
    var overlay = new CaptionOverlay(containerEl, fallbackWords || [], opts);
    if (typeof fetch === 'function') {
      var p = fetch('/__captions.json', { cache: 'no-store' })
        .then(function (res) {
          return res.ok ? res.json() : [];
        })
        .then(function (data) {
          if (Array.isArray(data) && data.length > 0) {
            overlay.setWords(data);
          }
        })
        .catch(function () {
          // Keep fallbackWords when opened statically without server endpoint
        });
      _pendingAssets.push(p);
    }
    return overlay;
  }

  CaptionOverlay.prototype._buildGroups = function () {
    var groups = [];
    var cur = [];
    var maxW = this.opts.maxWordsPerGroup;
    var maxGap = this.opts.maxGapSec;

    for (var i = 0; i < this.words.length; i++) {
      var w = this.words[i];
      if (!w || !w.word) continue;
      if (cur.length > 0) {
        var prev = cur[cur.length - 1];
        var gap = w.start - prev.end;
        var prevPunct = /[.,?!:;]$/.test(prev.word.trim());
        if (cur.length >= maxW || gap > maxGap || prevPunct) {
          groups.push(cur);
          cur = [];
        }
      }
      cur.push(w);
    }
    if (cur.length) groups.push(cur);
    return groups;
  };

  CaptionOverlay.prototype.render = function (t) {
    if (!this.el) return;
    var activeGroup = null;
    for (var i = 0; i < this.groups.length; i++) {
      var g = this.groups[i];
      var gStart = g[0].start - 0.04;
      var gEnd = g[g.length - 1].end + 0.14;
      if (t >= gStart && t <= gEnd) {
        activeGroup = g;
        break;
      }
    }

    if (!activeGroup) {
      this.el.innerHTML = '';
      this.el.style.opacity = '0';
      return;
    }

    this.el.style.opacity = '1';
    var html = [];
    for (var j = 0; j < activeGroup.length; j++) {
      var item = activeGroup[j];
      var isActive = t >= item.start - 0.02 && t <= item.end + 0.06;
      var isPast = t > item.end + 0.06;
      var cls = 'dm-caption-word';
      if (isActive) cls += ' dm-caption-word--active';
      else if (isPast) cls += ' dm-caption-word--past';
      html.push('<span class="' + cls + '">' + escapeHtml(item.word) + '</span>');
    }
    this.el.innerHTML = html.join(' ');
  };

  function escapeHtml(str) {
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  /**
   * Registers the scene with the deterministic Playwright renderer.
   */
  function defineScene(config) {
    if (!config || typeof config.render !== 'function') {
      throw new Error('Motion.defineScene requires a render(t) function.');
    }
    var scene = {
      duration: Number(config.duration || 5.0),
      width: Number(config.width || 1080),
      height: Number(config.height || 1920),
      fps: Number(config.fps || 30),
      render: config.render,
    };

    global.__SCENE__ = scene;
    global.__renderFrame = function (t) {
      scene.render(Number(t));
    };

    var markReady = function () {
      Promise.all(_pendingAssets).finally(function () {
        try {
          scene.render(0);
        } finally {
          global.__READY__ = true;
        }
      });
    };

    if (document.fonts && document.fonts.ready) {
      document.fonts.ready.then(markReady);
    } else if (document.readyState === 'complete') {
      markReady();
    } else {
      global.addEventListener('load', markReady, { once: true });
    }

    return scene;
  }

  global.Motion = {
    clamp: clamp,
    lerp: lerp,
    invLerp: invLerp,
    mapRange: mapRange,
    smoothstep: smoothstep,
    segment: segment,
    easeOutCubic: easeOutCubic,
    easeInOutCubic: easeInOutCubic,
    easeInOutQuart: easeInOutQuart,
    easeOutExpo: easeOutExpo,
    easeOutBack: easeOutBack,
    spring: spring,
    stagger: stagger,
    counter: counter,
    drawPath: drawPath,
    CameraRig: CameraRig,
    CaptionOverlay: CaptionOverlay,
    loadCaptions: loadCaptions,
    defineScene: defineScene,
  };
})(window);
