/* Undercard: small gigs near you, on a map. Plain JavaScript, no build step. */
(function () {
  "use strict";

  var KEY = "undercard-";
  var data = null, map = null, markers = null, nearLayer = null, nearDot = null, tiles = null;
  // Where gigs are shown from: a town or postcode, a city, home, or near me; null means anywhere.
  var CITIES = [["Glasgow", 55.8609, -4.2514], ["Edinburgh", 55.9533, -3.1883], ["Aberdeen", 57.1497, -2.0943],
                ["Dundee", 56.4620, -2.9707], ["Inverness", 57.4778, -4.2247], ["Stirling", 56.1165, -3.9369], ["Perth", 56.3950, -3.4308]];
  var RADII = [1, 2, 3, 5, 10, 15, 25, 40, 60];
  var state = {
    near: loadNear(),
    radius: load("radius", 10),
    when: "tonight",
    size: load("size", "small"),
    price: "any",
    venue: null,
    likes: load("likes", []),
    profile: loadProfile(),
    saved: loadSaved(),
    savedOnly: false,
    from: null, to: null,
    pos: null
  };
  var playing = null;

  function load(k, d) {
    try { var v = localStorage.getItem(KEY + k); return v === null ? d : JSON.parse(v); } catch (e) { return d; }
  }
  function loadProfile() {
    var p = load("profile", null) || { place: null, modes: ["walk", "train", "bus"], station: null };
    var oldHome = load("home", null);  // the first version kept only a home station
    if (oldHome && !p.station) p.station = oldHome;
    if (!p.modes) p.modes = ["walk", "train", "bus"];
    return p;
  }
  function loadNear() {
    var n = load("near", "unset");
    if (n !== "unset") return n;
    var old = load("area", null);  // the first version had a Glasgow / Edinburgh switch
    var city = CITIES.filter(function (c) { return old && c[0].toLowerCase() === old; })[0];
    if (city) return { kind: "city", label: city[0], lat: city[1], lon: city[2] };
    var p = load("profile", null);
    return p && p.place ? { kind: "home" } : null;
  }
  function loadSaved() {
    var s = load("saved", null) || {};
    return { artists: s.artists || {}, venues: s.venues || {} };
  }
  function save(k, v) {
    try { localStorage.setItem(KEY + k, JSON.stringify(v)); } catch (e) {}
    if (k === "saved" || k === "likes" || k === "profile") account.changed();
  }
  function $(id) { return document.getElementById(id); }
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function safeUrl(u) { return /^https?:\/\//i.test(u || "") ? u : null; }

  // The same folding as the Python side, so names match across the two.
  function norm(t) {
    if (!t) return "";
    t = String(t).normalize("NFKD").replace(/[̀-ͯ]/g, "").toLowerCase();
    t = t.replace(/&/g, " and ").replace(/['’]/g, "").replace(/[^a-z0-9]+/g, " ").trim();
    return t.replace(/^the /, "").replace(/\s+/g, " ");
  }

  // ---------------------------------------------------------------- dates

  function ukDate(d) { return d.toLocaleDateString("en-CA", { timeZone: "Europe/London" }); }
  function addDays(iso, n) {
    var d = new Date(iso + "T12:00:00Z"); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10);
  }
  function dayLabel(iso, today) {
    if (iso === today) return "Tonight";
    if (iso === addDays(today, 1)) return "Tomorrow";
    return new Date(iso + "T12:00:00Z").toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long", timeZone: "UTC" });
  }
  function nowMinutes() {
    var p = new Date().toLocaleTimeString("en-GB", { timeZone: "Europe/London", hour12: false }).split(":");
    return +p[0] * 60 + +p[1];
  }

  // ---------------------------------------------------------------- distances

  function km(a, b, c, d) {
    var r = 6371, p1 = a * Math.PI / 180, p2 = c * Math.PI / 180;
    var dp = p2 - p1, dl = (d - b) * Math.PI / 180;
    var h = Math.sin(dp / 2) * Math.sin(dp / 2) + Math.cos(p1) * Math.cos(p2) * Math.sin(dl / 2) * Math.sin(dl / 2);
    return 2 * r * Math.asin(Math.sqrt(h));
  }
  function walkMin(k) { return Math.max(1, Math.round(k * 1.25 / 5 * 60)); }
  function nearPoint() {
    var n = state.near; if (!n) return null;
    if (n.kind === "home") { var p = state.profile.place; return p ? { lat: p.lat, lon: p.lon, label: "home" } : null; }
    return n;
  }
  function milesTo(v) { var c = nearPoint(); return c ? km(c.lat, c.lon, v.lat, v.lon) / 1.609 : null; }
  function fmtMiles(m) { return (m < 10 ? Math.max(0.1, Math.round(m * 10) / 10) : Math.round(m)) + " mi"; }
  function walkFromYou(v) { return state.pos ? walkMin(km(state.pos.lat, state.pos.lon, v.lat, v.lon)) : null; }

  // ---------------------------------------------------------------- taste

  function likedKeys() {
    var direct = {}, similar = {};
    state.likes.forEach(function (l) {
      direct[l.key] = l.name;
      (l.related || []).forEach(function (r) { if (!similar[r]) similar[r] = l.name; });
    });
    return { direct: direct, similar: similar };
  }

  function matchFor(gig, liked) {
    if (!state.likes.length) return null;
    var best = null;
    gig.acts.forEach(function (key) {
      var act = data.acts[key] || {};
      if (liked.direct[key]) { best = { strong: true, text: "You listen to " + act.name }; return; }
      if (best && best.strong) return;
      if (liked.similar[key]) { best = best || { text: "Sounds like " + liked.similar[key] }; return; }
      var rel = (act.related || []).map(norm);
      for (var i = 0; i < state.likes.length; i++) {
        if (rel.indexOf(state.likes[i].key) >= 0) { best = best || { text: "Sounds like " + state.likes[i].name }; return; }
      }
    });
    return best;
  }

  function jsonp(url) {
    return new Promise(function (resolve, reject) {
      var cb = "dz" + Math.random().toString(36).slice(2);
      var s = document.createElement("script");
      var timer = setTimeout(function () { done(); reject(new Error("timeout")); }, 9000);
      function done() { clearTimeout(timer); try { delete window[cb]; } catch (e) { window[cb] = undefined; } s.remove(); }
      window[cb] = function (d) { done(); resolve(d); };
      s.onerror = function () { done(); reject(new Error("network")); };
      s.src = url + (url.indexOf("?") >= 0 ? "&" : "?") + "output=jsonp&callback=" + cb;
      document.head.appendChild(s);
    });
  }

  function addLike(name) {
    var status = $("like-status");
    var key = norm(name);
    if (!key) return;
    if (state.likes.some(function (l) { return l.key === key; })) { status.textContent = name + " is already on your list."; return; }
    if (state.likes.length >= 12) { status.textContent = "That's 12 artists. Remove one to add another."; return; }
    status.textContent = "Looking up " + name + "…";
    jsonp("https://api.deezer.com/search/artist?limit=10&q=" + encodeURIComponent(name)).then(function (res) {
      var found = (res && res.data) || [];
      var pick = found.filter(function (a) { return norm(a.name) === key; })[0] || found[0];
      if (!pick) throw new Error("none");
      return jsonp("https://api.deezer.com/artist/" + pick.id + "/related?limit=40").then(function (rel) {
        return { name: pick.name, key: norm(pick.name), id: pick.id,
                 related: ((rel && rel.data) || []).map(function (a) { return norm(a.name); }) };
      });
    }).then(function (like) {
      state.likes.push(like); save("likes", state.likes);
      status.textContent = "Added " + like.name + ".";
      $("like-input").value = "";
      renderLikes(); render();
    }).catch(function () {
      status.textContent = "Couldn't find " + name + ". Check the spelling, or try another artist.";
    });
  }

  function renderLikes() {
    var ul = $("likes");
    ul.innerHTML = state.likes.map(function (l, i) {
      return '<li><span>' + esc(l.name) + '</span><button type="button" data-remove="' + i + '" aria-label="Remove ' + esc(l.name) + '">×</button></li>';
    }).join("");
    $("taste-sub").textContent = state.likes.length
      ? "Matching against " + state.likes.map(function (l) { return l.name; }).slice(0, 3).join(", ") + (state.likes.length > 3 ? " and " + (state.likes.length - 3) + " more" : "") + "."
      : "Add a few artists and we'll pick out small acts that sound like them.";
  }

  // ---------------------------------------------------------------- previews

  function preview(btn) {
    var id = btn.getAttribute("data-deezer"), name = btn.getAttribute("data-name");
    var audio = $("player");
    if (playing === btn) { audio.pause(); return; }
    stopPlaying();
    btn.classList.add("is-loading");
    btn.querySelector("span").textContent = "Loading…";
    jsonp("https://api.deezer.com/artist/" + encodeURIComponent(id) + "/top?limit=3").then(function (res) {
      var track = ((res && res.data) || []).filter(function (t) { return t.preview; })[0];
      if (!track) throw new Error("none");
      audio.src = track.preview;
      return audio.play().then(function () {
        playing = btn;
        btn.classList.remove("is-loading"); btn.classList.add("is-playing");
        btn.querySelector("svg").innerHTML = '<path d="M7 5h4v14H7zM13 5h4v14h-4z"/>';
        btn.querySelector("span").textContent = "Pause “" + track.title + "”";
      });
    }).catch(function () {
      btn.classList.remove("is-loading");
      btn.querySelector("span").textContent = "No preview for " + name;
      btn.disabled = true;
    });
  }
  function stopPlaying() {
    if (!playing) return;
    playing.classList.remove("is-playing");
    playing.querySelector("svg").innerHTML = '<path d="M8 5v14l11-7z"/>';
    playing.querySelector("span").textContent = "Listen to " + playing.getAttribute("data-name");
    playing = null;
  }

  // ---------------------------------------------------------------- filtering

  function sizeOk(g) {
    if (state.size === "all") return true;
    if (state.size === "rising") return g.size !== "big";
    return g.size === "small" || g.size === "unknown";
  }
  function priceOk(g) {
    if (state.price === "any") return true;
    if (state.price === "free") return g.price_min === 0;
    return g.price_min != null && g.price_min < 15;
  }
  function whenOk(g, today) {
    if (state.when === "tonight") {
      if (g.date !== today) return false;
      if (!g.time) return true;
      var t = g.time.split(":"); return (+t[0] * 60 + +t[1]) > nowMinutes() - 150;
    }
    if (state.when === "week") return g.date < addDays(today, 7);
    if (state.when === "range") return (!state.from || g.date >= state.from) && (!state.to || g.date <= state.to);
    return true;
  }
  function isSaved(g) {
    if (state.saved.venues[g.venue]) return true;
    return g.acts.some(function (k) { return state.saved.artists[k]; });
  }
  function hasSaves() { return Object.keys(state.saved.artists).length + Object.keys(state.saved.venues).length > 0; }
  function baseFiltered() {
    var today = ukDate(new Date());
    return data.gigs.filter(function (g) {
      var v = data.venues[g.venue];
      if (!v) return false;
      if (state.near) { var mi = milesTo(v); if (mi !== null && mi > state.radius) return false; }
      if (!whenOk(g, today) || !sizeOk(g) || !priceOk(g)) return false;
      if (state.savedOnly && !isSaved(g)) return false;
      return true;
    });
  }

  // ---------------------------------------------------------------- rendering

  function fmtFans(n) {
    if (n == null) return null;
    if (n >= 1000) return (n >= 10000 ? Math.round(n / 1000) : (Math.round(n / 100) / 10)) + "k fans";
    return n + " fan" + (n === 1 ? "" : "s");
  }
  function sizeLabel(g) {
    var top = null, unsure = false;
    g.acts.forEach(function (k) { var a = data.acts[k] || {}; if (a.fans != null && (top == null || a.fans > top)) top = a.fans; if (a.unsure) unsure = true; });
    var fans = fmtFans(top);
    var text = { small: "Small act", rising: "Rising act", big: "Big show", unknown: "Too new to size" }[g.size] || "";
    if (fans && g.size !== "unknown") text += ", " + fans;
    if (unsure) text += " (size unsure)";
    return text;
  }
  function price(g) {
    if (g.price_min === 0) return "Free";
    if (g.price_min == null) return "Price tbc";
    var lo = "£" + (g.price_min % 1 ? g.price_min.toFixed(2) : g.price_min);
    if (g.price_max && g.price_max > g.price_min) lo += "+";
    return lo;
  }
  var SOURCE_NAMES = { venue: "Venue websites", ticketmaster: "Ticketmaster", skiddle: "Skiddle", added: "the venue or artist" };

  // ---------------------------------------------------------------- getting there and home

  function hhmm(mins) { mins = Math.max(0, Math.min(23 * 60 + 59, mins)); return String(Math.floor(mins / 60)).padStart(2, "0") + String(mins % 60).padStart(2, "0"); }
  function startMin(g) { var t = (g.time || "20:00").split(":"); return +t[0] * 60 + +t[1]; }
  function endMin(g) { return Math.min(23 * 60 + 30, startMin(g) + 150); }
  function clock(code) { return code.slice(0, 2) + ":" + code.slice(2); }
  function rtt(from, to, date, code) {
    return "https://www.realtimetrains.co.uk/search/simple/gb-nr:" + from + (to ? "/to/gb-nr:" + to : "") + "/" + date + "/" + code;
  }
  function gmaps(a, b) {
    return "https://www.google.com/maps/dir/?api=1&origin=" + a.lat + "," + a.lon + "&destination=" + b.lat + "," + b.lon + "&travelmode=transit";
  }
  function link(url, text) { return '<a href="' + esc(url) + '" target="_blank" rel="noopener">' + esc(text) + '</a>'; }
  function has(mode) { return (state.profile.modes || []).indexOf(mode) >= 0; }
  function stationByCrs(crs) {
    var s = (data.stations || []).filter(function (x) { return x[1] === crs; })[0];
    return s ? { name: s[0], crs: s[1], lat: s[2], lon: s[3] } : null;
  }
  function homeStation() {
    var p = state.profile;
    if (p.station) return stationByCrs(p.station.crs) || p.station;
    if (!p.place) return null;
    var best = null;
    (data.stations || []).forEach(function (s) {
      if (s[2] == null) return;
      var k = km(p.place.lat, p.place.lon, s[2], s[3]);
      if (!best || k < best.k) best = { k: k, name: s[0], crs: s[1], lat: s[2], lon: s[3] };
    });
    return best && best.k <= 4 ? best : null;
  }

  // The best way from home to this gig and back, from distance, stations and how you travel.
  function trip(g, v) {
    var out = [], links = [], home = state.profile.place, vs = v.station;
    var walkYou = walkFromYou(v);
    if (walkYou != null) out.push(walkYou + " min walk from where you are now.");
    var endCode = hhmm(endMin(g));
    if (!home) {
      if (vs) {
        out.push(esc(vs.name) + " station is " + vs.walk_min + " min away.");
        links.push(link(rtt(vs.crs, null, g.date, endCode), "Trains after " + clock(endCode)));
      }
      return { text: out.join(" "), links: links };
    }
    var d = km(home.lat, home.lon, v.lat, v.lon);
    var walk = walkMin(d), cycle = Math.max(2, Math.round(d * 1.3 / 15 * 60)), drive = Math.round(d * 1.4 / 25 * 60) + 5;
    var hs = homeStation();
    var hsWalk = hs && hs.lat != null ? walkMin(km(home.lat, home.lon, hs.lat, hs.lon)) : null;
    var train = has("train") && hs && vs && hs.crs !== vs.crs && d > 4 && (hsWalk == null || hsWalk <= 30) && vs.walk_min <= 20;
    var best, from = "<b>From " + esc(home.label.split(",")[0]) + ":</b> ";
    if (has("walk") && walk <= 30) best = "walk, about " + walk + " min.";
    else if (has("cycle") && cycle <= 35) best = "cycle, about " + cycle + " min.";
    else if (train) best = "train from " + esc(hs.name) + ". The venue is a " + vs.walk_min + " min walk from " + esc(vs.name) + ".";
    else if (has("bus") || has("train")) best = "about " + (d < 10 ? d.toFixed(1) : Math.round(d)) + " km by public transport.";
    else if (has("drive")) best = "car or taxi, about " + drive + " min.";
    else best = "about " + (d < 10 ? d.toFixed(1) : Math.round(d)) + " km away.";
    out.push(from + best);
    // Routes open in Google Maps, which knows the timetables, changes and last trains.
    if (train) {
      links.push(link(gmaps(home, v), "Route there"));
      links.push(link(gmaps(v, home), "Route home after " + clock(endCode)));
      if (endMin(g) >= 22 * 60 + 30) out.push("Check the last train home before you buy.");
    } else if (!(has("walk") && walk <= 30) && !(has("cycle") && cycle <= 35)) {
      if (has("bus") || has("train")) {
        links.push(link(gmaps(home, v), "Route there"));
        links.push(link(gmaps(v, home), "Route home after " + clock(endCode)));
      } else if (has("drive")) {
        out.push("Cabs are busiest at closing time, so book ahead.");
      }
    }
    return { text: out.join(" "), links: links };
  }

  var SIZE_WORD = { small: "Small", rising: "Rising", big: "Big", unknown: "New" };
  var openGigs = {};

  function card(g, liked) {
    var v = data.venues[g.venue], match = matchFor(g, liked), open = !!openGigs[g.id];
    var acts = g.acts.map(function (k) { return data.acts[k] || { name: k }; });
    var head = acts[0], rest = acts.slice(1);
    var t = trip(g, v);
    var links = g.links.map(function (l) {
      var name = SOURCE_NAMES[l.source] || l.source, url = safeUrl(l.url);
      var label = l.source === "venue" ? "Tickets from " + v.name : "Tickets on " + (l.source === "added" ? "the gig page" : name);
      return url ? '<a class="btn btn-main" href="' + esc(url) + '" target="_blank" rel="noopener">' + esc(label) + '</a>'
                 : '<span class="listed">Listed by ' + esc(l.source === "venue" ? v.name : name) + '</span>';
    }).join("");
    var playable = acts.filter(function (a) { return a.deezer; });
    var play = head.deezer
      ? '<button type="button" class="play" data-deezer="' + esc(head.deezer) + '" data-name="' + esc(head.name) + '">' +
        '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8 5v14l11-7z"/></svg><span class="visually-hidden">Listen to ' + esc(head.name) + '</span></button>'
      : "";
    var listenMore = playable.filter(function (a) { return a !== head; }).slice(0, 2).map(function (a) {
      return '<button type="button" class="btn btn-play" data-deezer="' + esc(a.deezer) + '" data-name="' + esc(a.name) + '">' +
        '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8 5v14l11-7z"/></svg><span>Listen to ' + esc(a.name) + '</span></button>';
    }).join("");
    var cost = g.price_min == null ? "" : price(g), away = milesTo(v);
    var about = (g.size === "unknown" ? "Not on Deezer yet, so too new to size" : sizeLabel(g) + (/fans/.test(sizeLabel(g)) ? " on Deezer" : "")) +
      (g.genres && g.genres.length ? ". " + g.genres.slice(0, 2).join(", ") : "") + ".";
    var more = "more-" + g.id;
    var STAR = '<svg class="star" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3l2.7 5.6 6.1.9-4.4 4.3 1 6.1L12 17l-5.4 2.9 1-6.1-4.4-4.3 6.1-.9z"/></svg>';
    var chip = function (kind, key, name) {
      var on = !!state.saved[kind][key];
      return '<button type="button" class="chip" data-save="' + esc(kind + ":" + key) + '" data-label="' + esc(name) + '" aria-pressed="' + on + '">' + STAR + esc(name) + '</button>';
    };
    var saves = g.acts.slice(0, 4).map(function (k, i) { return chip("artists", k, acts[i].name); }).join("") + chip("venues", g.venue, v.name);
    return '<article class="gig' + (match ? " is-for-you" : "") + '" id="gig-' + esc(g.id) + '">' +
      '<h3 class="gig-head"><button type="button" class="gig-toggle" data-open="' + esc(g.id) + '" aria-expanded="' + open + '" aria-controls="' + esc(more) + '">' +
        '<span class="gig-when"><span class="gig-time">' + esc(g.time || "tbc") + '</span>' +
          '<span class="gig-size size-' + esc(g.size) + '">' + esc(SIZE_WORD[g.size] || "") + '</span></span>' +
        '<span class="gig-body">' +
          (match ? '<span class="match">' + esc(match.text) + '</span>' : "") +
          '<span class="headliner">' + (isSaved(g) ? STAR.replace('aria-hidden="true"', 'role="img" aria-label="Saved"') : "") + esc(head.name) + '</span>' +
          (rest.length ? '<span class="with">with ' + esc(rest.map(function (a) { return a.name; }).join(", ")) + '</span>' : "") +
          '<span class="where"><span class="venue-name">' + esc(v.name) + '</span>' + (away !== null ? '<span class="cost">' + esc(fmtMiles(away)) + '</span>' : "") + (cost ? '<span class="cost">' + esc(cost) + '</span>' : "") + '</span>' +
        '</span>' +
      '</button></h3>' +
      play +
      '<div class="more" id="' + esc(more) + '"' + (open ? "" : " hidden") + '>' +
        '<p class="about-gig">' + esc(about) + '</p>' +
        '<div class="saves" role="group" aria-label="Save"><span class="saves-label">Save</span>' + saves + '</div>' +
        (t.text || t.links.length ? '<p class="travel">' + t.text + (t.links.length ? ' <span class="trip-links">' + t.links.join("") + '</span>' : "") + '</p>' : "") +
        '<div class="actions">' + links + listenMore +
          '<button type="button" class="btn btn-quiet" data-cal="' + esc(g.id) + '">Add to calendar</button>' +
          (state.venue === g.venue ? "" : '<button type="button" class="btn btn-quiet" data-venue="' + esc(g.venue) + '">More at this venue</button>') +
        '</div>' +
      '</div></article>';
  }

  function render() {
    if (!data) return;
    stopPlaying();
    var today = ukDate(new Date()), liked = likedKeys();
    var gigs = baseFiltered();
    renderMap(gigs, liked);
    var shown = state.venue ? gigs.filter(function (g) { return g.venue === state.venue; }) : gigs;
    var groups = {}, order = [];
    shown.forEach(function (g) { if (!groups[g.date]) { groups[g.date] = []; order.push(g.date); } groups[g.date].push(g); });
    var forYou = 0, html = "";
    order.forEach(function (d) {
      var list = groups[d].map(function (g) { var m = matchFor(g, liked); if (m) forYou++; return { g: g, m: m ? (m.strong ? 2 : 1) : 0 }; });
      list.sort(function (a, b) { return (b.m - a.m) || ((a.g.time || "99") < (b.g.time || "99") ? -1 : 1); });
      html += '<section class="day"><h2>' + esc(dayLabel(d, today)) + '</h2>' + list.map(function (x) { return card(x.g, liked); }).join("") + '</section>';
    });
    var c = nearPoint();
    var where = c ? "within " + state.radius + " mile" + (state.radius === 1 ? "" : "s") + " of " + (state.near.kind === "me" ? "you" : state.near.kind === "home" ? "home" : c.label)
                  : "in " + ((data.coverage && data.coverage.name) || "Scotland");
    var whenText = { tonight: "tonight", week: "this week", month: "coming up", range: rangeText() }[state.when];
    var kind = { small: "small gigs", rising: "small and rising gigs", all: "gigs" }[state.size];
    if (state.savedOnly) kind = kind.replace(/gigs$/, "gigs by your saved artists and venues");
    var n = shown.length;
    var countText = n ? n + " " + (n === 1 ? kind.replace(/gigs$/, "gig") : kind) + " " + whenText + (state.venue ? " at " + data.venues[state.venue].name : " " + where) + "."
                      : "No " + kind + " " + whenText + " with these filters.";
    if (state.likes.length) countText += forYou ? " " + forYou + " sound" + (forYou === 1 ? "s" : "") + " like what you listen to." : " None sound like your artists yet.";
    $("count").textContent = countText;
    var wider = state.near ? RADII.filter(function (r) { return r > state.radius; })[state.radius < 10 ? 1 : 0] : null;
    var tries = [];
    if (wider) tries.push('<button type="button" class="link" data-widen="radius" data-to="' + wider + '">' + wider + ' miles</button>');
    if (state.when !== "month") tries.push('<button type="button" class="link" data-widen="1">all dates</button>');
    if (state.size !== "all") tries.push('<button type="button" class="link" data-widen="size">bigger acts</button>');
    $("list").innerHTML = html || (tries.length ? '<p class="empty">Try ' + tries.slice(0, -1).join(", ") + (tries.length > 1 ? " or " : "") + tries[tries.length - 1] + '.</p>' : "");
    renderSaved();
  }
  function shortDate(iso) {
    return new Date(iso + "T12:00:00Z").toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });
  }
  function rangeText() {
    if (!state.from && !state.to) return "coming up";
    if (state.from && state.from === state.to) return "on " + shortDate(state.from);
    if (!state.to) return "from " + shortDate(state.from);
    if (!state.from) return "until " + shortDate(state.to);
    return "from " + shortDate(state.from) + " to " + shortDate(state.to);
  }
  // Friday to Sunday; from Friday on, the weekend we're in.
  function weekend(today) {
    var dow = new Date(today + "T12:00:00Z").getUTCDay();  // 0 Sunday
    var fri = dow === 0 ? addDays(today, -2) : dow === 6 ? addDays(today, -1) : addDays(today, 5 - dow);
    return [fri < today ? today : fri, addDays(fri, 2)];
  }
  function showRange() {
    var box = $("range"), today = ukDate(new Date()), last = addDays(today, (data && data.days_ahead) || 90);
    box.hidden = state.when !== "range";
    if (box.hidden) return;
    if (!state.from) { var w = weekend(today); state.from = w[0]; state.to = w[1]; }
    ["from", "to"].forEach(function (id) { var el = $(id); el.min = today; el.max = last; el.value = state[id] || ""; });
  }

  // ---------------------------------------------------------------- saved artists and venues

  function toggleSave(kind, key, label) {
    var bucket = state.saved[kind];
    if (bucket[key]) delete bucket[key]; else bucket[key] = label;
    save("saved", state.saved);
    if (!hasSaves()) state.savedOnly = false;
    render();
  }
  function renderSaved() {
    if (!data) return;
    var today = ukDate(new Date());
    var upcoming = function (test) { return data.gigs.filter(function (g) { return g.date >= today && test(g); }).length; };
    var row = function (kind, key, name, n) {
      return '<li><span>' + esc(name) + ' <span class="saved-n">' + (n ? n + " gig" + (n === 1 ? "" : "s") + " coming up" : "no gigs listed yet") + '</span></span>' +
        '<button type="button" data-unsave="' + esc(kind + ":" + key) + '" aria-label="Remove ' + esc(name) + '">×</button></li>';
    };
    var artists = Object.keys(state.saved.artists).map(function (k) {
      return row("artists", k, state.saved.artists[k], upcoming(function (g) { return g.acts.indexOf(k) >= 0; }));
    });
    var venues = Object.keys(state.saved.venues).map(function (k) {
      return row("venues", k, state.saved.venues[k], upcoming(function (g) { return g.venue === k; }));
    });
    $("saved-lists").innerHTML =
      (artists.length ? '<h3 class="saved-h">Artists</h3><ul class="saved-list">' + artists.join("") + '</ul>' : "") +
      (venues.length ? '<h3 class="saved-h">Venues</h3><ul class="saved-list">' + venues.join("") + '</ul>' : "");
    var total = data.gigs.filter(function (g) { return g.date >= today && isSaved(g); }).length;
    var parts = [];
    if (artists.length) parts.push(artists.length + " artist" + (artists.length === 1 ? "" : "s"));
    if (venues.length) parts.push(venues.length + " venue" + (venues.length === 1 ? "" : "s"));
    $("saved-sub").textContent = parts.length
      ? parts.join(" and ") + " saved, with " + total + " gig" + (total === 1 ? "" : "s") + " coming up."
      : "Open a gig and save its artists or venue to keep track of them.";
    $("saved-group").hidden = !hasSaves();
    $("saved-only").setAttribute("aria-pressed", String(state.savedOnly));
  }

  // ---------------------------------------------------------------- the map

  function initMap() {
    map = L.map("map", { zoomControl: true, attributionControl: true, scrollWheelZoom: false });
    tiles = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
    }).addTo(map);
    markers = L.layerGroup().addTo(map);
  }
  // Zoom to the venues on show; with none, to the chosen city.
  function fitArea() {
    if (nearLayer) { map.fitBounds(nearLayer.getBounds(), { padding: [12, 12] }); return; }
    var pts = [];
    baseFiltered().forEach(function (g) { var v = data.venues[g.venue]; pts.push([v.lat, v.lon]); });
    if (pts.length > 1) { map.fitBounds(pts, { padding: [36, 36], maxZoom: 14 }); return; }
    if (pts.length === 1) { map.setView(pts[0], 14); return; }
    if (data.coverage && data.coverage.bounds) map.fitBounds(data.coverage.bounds);
  }
  function renderMap(gigs, liked) {
    markers.clearLayers();
    var byVenue = {};
    gigs.forEach(function (g) { (byVenue[g.venue] = byVenue[g.venue] || []).push(g); });
    Object.keys(byVenue).forEach(function (vid) {
      var v = data.venues[vid], list = byVenue[vid];
      var mine = list.some(function (g) { return matchFor(g, liked); });
      var cls = "pin" + (mine ? " pin-you" : "") + (state.venue === vid ? " pin-on" : "");
      var icon = L.divIcon({ className: "pin-wrap", html: '<span class="' + cls + '">' + list.length + '</span>', iconSize: [30, 30], iconAnchor: [15, 15] });
      var m = L.marker([v.lat, v.lon], { icon: icon, title: v.name + ": " + list.length + " gig" + (list.length === 1 ? "" : "s"), keyboard: true });
      var items = list.slice(0, 5).map(function (g) {
        var a = data.acts[g.acts[0]] || {};
        return '<li><b>' + esc(g.date === ukDate(new Date()) ? (g.time || "tonight") : dayLabel(g.date, ukDate(new Date())).replace(/ \w+$/, "")) + '</b> ' + esc(a.name || g.title) + '</li>';
      }).join("");
      m.bindPopup('<div class="pop"><p class="pop-name">' + esc(v.name) + '</p><ul>' + items + '</ul>' +
        (list.length > 5 ? '<p>and ' + (list.length - 5) + ' more</p>' : "") +
        '<button type="button" class="btn" data-venue="' + esc(vid) + '">Show ' + (list.length === 1 ? "this gig" : "these " + list.length + " gigs") + '</button></div>');
      markers.addLayer(m);
    });
  }

  function chooseVenue(vid) {
    state.venue = vid;
    var box = $("venue-filter");
    if (vid) { $("venue-filter-name").textContent = "Showing " + data.venues[vid].name + " only"; box.hidden = false; }
    else box.hidden = true;
    map.closePopup();
    render();
    $("list").focus({ preventScroll: true });
    $("count").scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
  }

  function locate() {
    var btn = $("locate");
    var say = function (t) { btn.querySelector("span").textContent = t === "Near me" || t === "Finding you…" ? t : "Near me"; $("where-status").textContent = t === "Near me" ? "" : t; };
    if (!navigator.geolocation) { say("Your browser can't share your location. Type a town or postcode instead."); showWhere(true); return; }
    say("Finding you…");
    navigator.geolocation.getCurrentPosition(function (p) {
      state.pos = { lat: p.coords.latitude, lon: p.coords.longitude };
      say("Near me");
      setNear({ kind: "me", label: "you", lat: state.pos.lat, lon: state.pos.lon });
      $("locate").classList.add("is-on");
    }, function () {
      say("Location is blocked. Type a town or postcode instead.");
      showWhere(true);
    }, { enableHighAccuracy: false, timeout: 10000, maximumAge: 300000 });
  }

  // ---------------------------------------------------------------- where, and how far

  function setNear(n) {
    state.near = n;
    if (!n || n.kind !== "me") { save("near", n); $("locate").classList.remove("is-on"); }
    state.venue = null; $("venue-filter").hidden = true;
    showWhere(false);
    updateWhere(); drawNear(); render(); fitArea();
  }
  function showWhere(open) {
    $("where-box").hidden = !open;
    $("where-btn").setAttribute("aria-expanded", String(open));
    if (open) $("where-input").focus();
  }
  function updateWhere() {
    var c = nearPoint(), n = state.near, place = state.profile.place;
    $("where-label").textContent = !c ? "Anywhere in Scotland" : n.kind === "me" ? "Near you" : n.kind === "home" ? "Home, " + place.label.split(",")[0] : c.label;
    $("radius-wrap").hidden = !c;
    var i = RADII.indexOf(state.radius); if (i < 0) { i = 4; state.radius = RADII[4]; }
    $("radius").value = String(i);
    $("radius-label").textContent = "within " + state.radius + " mile" + (state.radius === 1 ? "" : "s");
    $("radius").setAttribute("aria-valuetext", state.radius + " miles");
    $("near-home").hidden = !place;
    if (place) $("near-home").textContent = "Home, " + place.label.split(",")[0];
  }
  function drawNear() {
    if (!map) return;
    if (nearLayer) { nearLayer.remove(); nearLayer = null; }
    if (nearDot) { nearDot.remove(); nearDot = null; }
    var c = nearPoint(); if (!c) return;
    var blue = getComputedStyle(document.documentElement).getPropertyValue("--blue").trim() || "#2440e6";
    nearLayer = L.circle([c.lat, c.lon], { radius: state.radius * 1609.34, color: blue, weight: 1.5, fillColor: blue, fillOpacity: 0.06, interactive: false }).addTo(map);
    nearDot = L.circleMarker([c.lat, c.lon], { radius: 6, weight: 3, color: "#fff", fillColor: blue, fillOpacity: 1, interactive: false }).addTo(map);
  }

  // ---------------------------------------------------------------- calendar

  function calendar(id) {
    var g = data.gigs.filter(function (x) { return x.id === id; })[0];
    if (!g) return;
    var v = data.venues[g.venue], a = data.acts[g.acts[0]] || {};
    var t = (g.time || "20:00").replace(":", "") + "00";
    var d = g.date.replace(/-/g, "");
    var endMin = Math.min(23 * 60 + 59, parseInt(t.slice(0, 2), 10) * 60 + parseInt(t.slice(2, 4), 10) + 180);
    var end = String(Math.floor(endMin / 60)).padStart(2, "0") + String(endMin % 60).padStart(2, "0") + "00";
    var link = (g.links.map(function (l) { return safeUrl(l.url); }).filter(Boolean)[0]) || location.href;
    var clean = function (s) { return String(s || "").replace(/[\\;,]/g, "\\$&").replace(/\n/g, " "); };
    var ics = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Undercard//EN", "BEGIN:VEVENT",
      "UID:" + g.id + "@undercard", "DTSTAMP:" + new Date().toISOString().replace(/[-:]/g, "").slice(0, 15) + "Z",
      "DTSTART;TZID=Europe/London:" + d + "T" + t, "DTEND;TZID=Europe/London:" + d + "T" + end,
      "SUMMARY:" + clean((a.name || g.title) + " at " + v.name),
      "LOCATION:" + clean([v.name, v.postcode, v.city].filter(Boolean).join(", ")),
      "DESCRIPTION:" + clean("Found on Undercard. " + link), "END:VEVENT", "END:VCALENDAR"].join("\r\n");
    var blob = new Blob([ics], { type: "text/calendar" });
    var aEl = document.createElement("a");
    aEl.href = URL.createObjectURL(blob); aEl.download = (a.name || "gig").replace(/[^\w]+/g, "-") + ".ics";
    document.body.appendChild(aEl); aEl.click(); aEl.remove();
  }

  // ---------------------------------------------------------------- the rest of the page

  function renderSources() {
    var s = data.sources || {}, rows = [];
    var label = { ok: "working", stale: "using the last good copy", failed: "not working right now", "no key": "not connected yet", sample: "sample data" };
    ["venue", "skiddle", "ticketmaster", "added"].forEach(function (k) {
      var x = s[k]; if (!x || (k === "ticketmaster" && x.state === "no key")) return;
      var extra = "";
      if (k === "venue") {
        var bad = (x.problems || []).length;
        extra = " from " + (x.sites - bad) + " venue" + (x.sites - bad === 1 ? "" : "s") + (bad ? " (" + bad + " not working right now)" : "");
      }
      rows.push("<li><b>" + esc(k === "added" ? "Added by venues and artists" : SOURCE_NAMES[k]) + ":</b> " +
        (x.state === "ok" || x.state === "stale" ? esc(x.gigs) + " gigs" + esc(extra) + ", " : "") + esc(label[x.state] || x.state) + "</li>");
    });
    var one = (data.listed_in || {})["1"] || 0, total = data.gigs.length;
    var when = new Date(data.generated);
    $("sources").innerHTML = "<h2>Where these gigs come from</h2><ul>" + rows.join("") + "</ul>" +
      (total ? "<p>" + one + " of " + total + " gigs are listed in only one of these places, which is why Undercard checks them all.</p>" : "") +
      "<p>Updated " + esc(when.toLocaleString("en-GB", { weekday: "short", hour: "2-digit", minute: "2-digit", day: "numeric", month: "short", timeZone: "Europe/London" })) + ".</p>";
    if (data.repo) $("add-link").href = "https://github.com/" + data.repo + "/issues/new?template=add-a-gig.yml";
  }

  function renderStations() {
    $("stations").innerHTML = (data.stations || []).map(function (s) { return '<option value="' + esc(s[0]) + '">'; }).join("");
    renderProfile();
  }

  var MODE_NAMES = { walk: "on foot", cycle: "by bike", train: "by train", bus: "by bus", drive: "by car or taxi" };
  function renderProfile() {
    var p = state.profile;
    document.querySelectorAll('input[name="mode"]').forEach(function (c) { c.checked = has(c.value); });
    var hs = data ? homeStation() : null;
    $("home-input").value = p.station ? p.station.name : "";
    $("home-input").placeholder = hs && !p.station ? hs.name + " (nearest)" : "We'll pick the nearest one";
    $("place-input").placeholder = p.place ? p.place.label : "Postcode or town, e.g. G12 8QQ or Stirling";
    var modes = (p.modes || []).map(function (m) { return MODE_NAMES[m]; });
    $("profile-sub").textContent = p.place
      ? "From " + p.place.label + (modes.length ? ", " + (modes.length > 1 ? modes.slice(0, -1).join(", ") + " or " + modes[modes.length - 1] : modes[0]) : "") + "."
      : "Add your postcode or town and we'll show the best way to each gig and back.";
    $("you-label").textContent = p.place ? p.place.label.split(",")[0] : "Add home";
  }
  function saveProfile() {
    save("profile", state.profile); renderProfile();
    if (data) { updateWhere(); drawNear(); }
    render();
  }

  // Postcode, postcode district or town, looked up on postcodes.io from the browser.
  function findPlace(text) {
    var pc = text.toUpperCase().replace(/[^A-Z0-9]/g, "");
    var base = "https://api.postcodes.io/";
    var round = function (x) { return Math.round(x * 1000) / 1000; };
    if (/^[A-Z]{1,2}\d[A-Z\d]?\d[A-Z]{2}$/.test(pc)) {
      return fetch(base + "postcodes/" + pc).then(function (r) { return r.json(); }).then(function (d) {
        var r = d.result; if (!r) throw new Error("none");
        return { label: r.outcode + ", " + (r.admin_district || r.region || ""), lat: round(r.latitude), lon: round(r.longitude) };
      });
    }
    if (/^[A-Z]{1,2}\d[A-Z\d]?$/.test(pc)) {
      return fetch(base + "outcodes/" + pc).then(function (r) { return r.json(); }).then(function (d) {
        var r = d.result; if (!r) throw new Error("none");
        return { label: r.outcode + ", " + ((r.admin_district || [])[0] || ""), lat: round(r.latitude), lon: round(r.longitude) };
      });
    }
    return fetch(base + "places?limit=20&q=" + encodeURIComponent(text)).then(function (r) { return r.json(); }).then(function (d) {
      var rank = { City: 0, Town: 1, "Suburban Area": 2, Village: 3, Hamlet: 4, "Other Settlement": 5 };
      var list = (d.result || []).filter(function (p) { return p.local_type in rank; });
      list.sort(function (a, b) {
        var sa = a.country === "Scotland" ? 0 : 10, sb = b.country === "Scotland" ? 0 : 10;
        return (sa + rank[a.local_type]) - (sb + rank[b.local_type]);
      });
      var p = list[0]; if (!p) throw new Error("none");
      return { label: p.name_1 + (p.county_unitary && p.county_unitary !== p.name_1 ? ", " + p.county_unitary : ""), lat: round(p.latitude), lon: round(p.longitude) };
    });
  }

  function setPressed(attr, value) {
    document.querySelectorAll("[data-" + attr + "]").forEach(function (b) {
      if (b.closest(".seg") || b.closest(".areas")) b.setAttribute("aria-pressed", String(b.getAttribute("data-" + attr) === value));
    });
  }

  function wire() {
    document.addEventListener("click", function (e) {
      var b = e.target.closest("button, a");
      if (!b) return;
      if (b.id === "where-btn") { showWhere($("where-box").hidden); }
      else if (b.hasAttribute("data-near")) {
        var k = b.dataset.near;
        if (k === "me") locate(); else if (k === "home") setNear({ kind: "home" }); else setNear(null);
      }
      else if (b.hasAttribute("data-city")) {
        var city = CITIES[+b.dataset.city]; setNear({ kind: "city", label: city[0], lat: city[1], lon: city[2] });
      }
      else if (b.hasAttribute("data-when")) { state.when = b.dataset.when; setPressed("when", state.when); showRange(); render(); fitArea(); }
      else if (b.hasAttribute("data-size")) { state.size = b.dataset.size; save("size", state.size); setPressed("size", state.size); render(); fitArea(); }
      else if (b.hasAttribute("data-price")) { state.price = b.dataset.price; setPressed("price", state.price); render(); fitArea(); }
      else if (b.hasAttribute("data-venue")) { chooseVenue(b.dataset.venue); }
      else if (b.hasAttribute("data-remove")) { state.likes.splice(+b.dataset.remove, 1); save("likes", state.likes); renderLikes(); render(); }
      else if (b.hasAttribute("data-deezer")) { preview(b); }
      else if (b.hasAttribute("data-cal")) { calendar(b.dataset.cal); }
      else if (b.hasAttribute("data-save")) {
        var sv = b.dataset.save.split(":"); toggleSave(sv[0], sv.slice(1).join(":"), b.dataset.label);
      }
      else if (b.hasAttribute("data-unsave")) {
        var us = b.dataset.unsave.split(":"), bucket = state.saved[us[0]]; delete bucket[us.slice(1).join(":")];
        save("saved", state.saved); if (!hasSaves()) state.savedOnly = false; render();
      }
      else if (b.id === "saved-only") { state.savedOnly = !state.savedOnly; render(); fitArea(); }
      else if (b.id === "weekend") {
        var w = weekend(ukDate(new Date())); state.from = w[0]; state.to = w[1]; showRange(); render(); fitArea();
      }
      else if (b.hasAttribute("data-open")) {
        var id = b.dataset.open, panel = $("more-" + id), now = b.getAttribute("aria-expanded") !== "true";
        b.setAttribute("aria-expanded", String(now)); panel.hidden = !now;
        if (now) openGigs[id] = true; else delete openGigs[id];
      }
      else if (b.hasAttribute("data-widen")) {
        if (b.dataset.widen === "size") { state.size = "all"; setPressed("size", "all"); }
        else if (b.dataset.widen === "radius") { state.radius = +b.dataset.to; save("radius", state.radius); updateWhere(); drawNear(); fitArea(); }
        else { state.when = "month"; setPressed("when", "month"); showRange(); }
        render();
      }
    });
    $("venue-clear").addEventListener("click", function () { chooseVenue(null); });
    $("where-form").addEventListener("submit", function (e) {
      e.preventDefault();
      var text = $("where-input").value.trim(); if (!text) return;
      $("where-status").textContent = "Looking up " + text + "…";
      findPlace(text).then(function (pl) {
        $("where-input").value = ""; $("where-status").textContent = "";
        setNear({ kind: "place", label: pl.label.split(",")[0], lat: pl.lat, lon: pl.lon });
      }).catch(function () { $("where-status").textContent = "Couldn't find " + text + ". Try a town or a full postcode."; });
    });
    $("radius").addEventListener("input", function () {
      state.radius = RADII[+this.value] || 10; save("radius", state.radius);
      updateWhere(); drawNear(); render();
    });
    $("radius").addEventListener("change", function () { fitArea(); });
    document.addEventListener("keydown", function (e) { if (e.key === "Escape" && !$("where-box").hidden) { showWhere(false); $("where-btn").focus(); } });
    $("near-cities").innerHTML = CITIES.map(function (c, i) { return '<button type="button" class="chip" data-city="' + i + '">' + esc(c[0]) + '</button>'; }).join("");
    $("email-form").addEventListener("submit", function (e) { e.preventDefault(); var a = $("email-input").value.trim(); if (a) account.sendLink(a); });
    $("code-form").addEventListener("submit", function (e) { e.preventDefault(); var c = $("code-input").value.replace(/\s/g, ""); if (c) account.useCode(c); });
    $("sign-out").addEventListener("click", function () { account.signOut(); });
    $("delete-account").addEventListener("click", function () { account.remove(); });
    ["from", "to"].forEach(function (id) {
      $(id).addEventListener("change", function () {
        state[id] = this.value || null;
        if (state.from && state.to && state.from > state.to) { if (id === "from") state.to = state.from; else state.from = state.to; showRange(); }
        render(); fitArea();
      });
    });
    $("locate").addEventListener("click", locate);
    $("like-form").addEventListener("submit", function (e) { e.preventDefault(); addLike($("like-input").value.trim()); });
    $("home-input").addEventListener("change", function () {
      var val = norm(this.value);
      var hit = (data.stations || []).filter(function (s) { return norm(s[0]) === val; })[0];
      state.profile.station = hit ? { name: hit[0], crs: hit[1] } : null;
      saveProfile();
    });
    $("place-form").addEventListener("submit", function (e) {
      e.preventDefault();
      var text = $("place-input").value.trim(), status = $("place-status");
      if (!text) return;
      status.textContent = "Finding " + text + "…";
      findPlace(text).then(function (place) {
        state.profile.place = place;
        state.profile.station = null;  // pick the nearest station to the new home
        $("place-input").value = "";
        status.textContent = "Saved. Showing trips from " + place.label + ".";
        saveProfile();
      }).catch(function () {
        status.textContent = "Couldn't find " + text + ". Try a full postcode or the name of your town.";
      });
    });
    document.querySelectorAll('input[name="mode"]').forEach(function (c) {
      c.addEventListener("change", function () {
        state.profile.modes = Array.prototype.filter.call(document.querySelectorAll('input[name="mode"]'), function (x) { return x.checked; }).map(function (x) { return x.value; });
        saveProfile();
      });
    });
    $("profile-clear").addEventListener("click", function () {
      state.profile = { place: null, modes: ["walk", "train", "bus"], station: null };
      try { localStorage.removeItem(KEY + "home"); } catch (e) {}
      $("place-status").textContent = "Cleared.";
      saveProfile();
    });
    $("you-link").addEventListener("click", function (e) {
      e.preventDefault();
      $("profile").open = true;
      $("profile").scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
      setTimeout(function () { $("place-input").focus({ preventScroll: true }); }, 350);
    });
    $("player").addEventListener("pause", stopPlaying);
    $("player").addEventListener("ended", stopPlaying);
    $("theme").addEventListener("click", function () {
      var next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
      document.documentElement.dataset.theme = next;
      try { localStorage.setItem("undercard-theme", next); } catch (e) {}
      this.setAttribute("aria-label", next === "dark" ? "Switch to light mode" : "Switch to dark mode");
    });
  }

  // ---------------------------------------------------------------- accounts
  // Optional. With a Supabase project in the config, people can sign in by email and their saves,
  // artists and home follow them between devices. Without one, everything stays in the browser.

  var account = (function () {
    var SB_JS = "https://cdn.jsdelivr.net/npm/@supabase/supabase-js@2.120.0/dist/umd/supabase.js";
    var SB_SRI = "sha384-52qrr4g2otI6DO3GY9aVkrMvpcIQmZsUFXzMF3SqV/x7cWDxfdXmNBaNj1lio1MV";
    var sb = null, user = null, timer = null, quiet = false, email = "", deleting = false;

    function status(t) { $("account-status").textContent = t || ""; }
    function show() {
      $("signed-out").hidden = !!user; $("signed-in").hidden = !user;
      if (user) $("signed-in-as").textContent = "Signed in as " + user.email + ". Your saves, home and artists are kept in your account.";
      $("profile-where").textContent = user ? "Kept in your account and on this device." : "Saved on this device only.";
      $("delete-account").textContent = "Delete my account"; deleting = false;
    }
    function push() {
      if (!sb || !user) return;
      sb.from("user_data").upsert({ user_id: user.id, saved: state.saved, likes: state.likes, profile: state.profile, updated_at: new Date().toISOString() })
        .then(function (r) { if (r.error) status("Couldn't reach your account. Your changes are kept on this device for now."); });
    }
    function changed() { if (!user || quiet) return; clearTimeout(timer); timer = setTimeout(push, 800); }
    function apply(saved, likes, profile) {
      quiet = true;
      state.saved = { artists: saved.artists || {}, venues: saved.venues || {} }; save("saved", state.saved);
      state.likes = likes; save("likes", state.likes);
      if (profile) { state.profile = profile; save("profile", state.profile); }
      quiet = false;
      renderLikes(); renderProfile(); if (data) { updateWhere(); drawNear(); } render();
    }
    // First sign-in on this device: keep what's here and what's in the account.
    // After that, the account is the record, so a removal on one device sticks everywhere.
    function sync(firstHere) {
      sb.from("user_data").select("saved, likes, profile").maybeSingle().then(function (r) {
        if (r.error) { status("Couldn't load your account. Showing what's saved on this device."); return; }
        var remote = r.data;
        if (!remote) { push(); return; }
        if (!firstHere) { apply(remote.saved || {}, remote.likes || [], remote.profile && remote.profile.modes ? remote.profile : null); return; }
        var saved = { artists: Object.assign({}, (remote.saved || {}).artists, state.saved.artists),
                      venues: Object.assign({}, (remote.saved || {}).venues, state.saved.venues) };
        var likes = (remote.likes || []).slice(), have = likes.map(function (l) { return l.key; });
        state.likes.forEach(function (l) { if (have.indexOf(l.key) < 0) likes.push(l); });
        var profile = remote.profile && remote.profile.place ? remote.profile : state.profile;
        apply(saved, likes, profile);
        push();
      });
    }
    function signedIn(u) {
      if (user && user.id === u.id) return;
      user = u; show();
      var firstHere = load("account", null) !== u.id;
      save("account", u.id);
      setTimeout(function () { sync(firstHere); }, 0);  // not inside the auth callback
    }
    function init(cfg) {
      if (!cfg || !cfg.url || !cfg.key) return;
      var tag = document.createElement("script");
      tag.src = SB_JS; tag.integrity = SB_SRI; tag.crossOrigin = "anonymous";
      tag.onload = function () {
        sb = window.supabase.createClient(cfg.url, cfg.key, {
          auth: { flowType: "implicit", detectSessionInUrl: true, persistSession: true, storageKey: "undercard-auth" }
        });
        $("account").hidden = false; show();
        var fromLink = /access_token=|error_description=/.test(location.hash);
        if (/error_description=/.test(location.hash)) {
          $("saved").open = true;
          status("That sign-in link has expired or was already used. Ask for a new one below.");
        }
        sb.auth.onAuthStateChange(function (event, session) {
          if (session && session.user) {
            signedIn(session.user);
            if (fromLink || event === "SIGNED_IN" && $("code-form").hidden === false) { $("saved").open = true; status("You're signed in."); $("code-form").hidden = true; }
          } else if (event === "SIGNED_OUT") { user = null; show(); }
        });
      };
      tag.onerror = function () { /* accounts unavailable; the page works without them */ };
      document.head.appendChild(tag);
    }
    function sendLink(addr) {
      email = addr;
      status("Sending…");
      sb.auth.signInWithOtp({ email: addr, options: { emailRedirectTo: location.origin + location.pathname } }).then(function (r) {
        if (r.error) {
          var m = r.error.message || "";
          status(/not authori[sz]ed/i.test(m) ? "Sign-in isn't open to everyone yet. Your saves still work on this device."
               : /rate|limit|seconds/i.test(m) ? "Too many sign-in emails have gone out. Wait a few minutes and try again."
               : "Couldn't send the email. Check the address and try again.");
          return;
        }
        $("code-form").hidden = false;
        status("Check your email for a link from Undercard. Open it on this device, or type the code from the email here.");
      });
    }
    function useCode(code) {
      status("Checking…");
      sb.auth.verifyOtp({ email: email, token: code, type: "email" }).then(function (r) {
        if (r.error) { status("That code didn't work. It may have expired: ask for a new email."); return; }
        $("code-form").hidden = true; $("code-input").value = ""; status("You're signed in.");
      });
    }
    function signOut() { sb.auth.signOut().then(function () { user = null; show(); status("Signed out. Your saves stay on this device."); }); }
    function remove() {
      if (!deleting) { deleting = true; $("delete-account").textContent = "Tap again to delete your account and everything in it"; return; }
      status("Deleting…");
      sb.rpc("delete_my_account").then(function (r) {
        if (r.error) { status("Couldn't delete your account. Try again later."); show(); return; }
        try { localStorage.removeItem(KEY + "account"); } catch (e) {}
        sb.auth.signOut({ scope: "local" }).then(function () { user = null; show(); status("Your account and everything in it are deleted. Your saves are still on this device."); });
      });
    }
    return { init: init, changed: changed, sendLink: sendLink, useCode: useCode, signOut: signOut, remove: remove };
  })();

  function start() {
    wire();
    setPressed("size", state.size);
    if (state.likes.length) $("taste").open = false;
    renderLikes();
    fetch("data/gigs.json", { cache: "no-cache" }).then(function (r) {
      if (!r.ok) throw new Error(r.status);
      return r.json();
    }).then(function (d) {
      data = d;
      account.init(d.accounts);
      if (d.sample) {
        var n = $("notice");
        n.innerHTML = "<b>These gigs are made up.</b> Undercard is waiting to connect to the real listings, so you can try everything, but don't go looking for these acts.";
        n.hidden = false;
      }
      // Open on tonight, or the first window that has a gig in it.
      ["tonight", "week", "month"].some(function (w) { state.when = w; return baseFiltered().length > 0; });
      setPressed("when", state.when);
      showRange();
      initMap(); updateWhere(); drawNear(); renderSources(); renderStations(); render(); fitArea();
    }).catch(function () {
      $("count").textContent = "Couldn't load the gigs. Check your connection and refresh the page.";
    });
  }

  start();
})();
