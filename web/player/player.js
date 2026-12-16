// Symposium episode player: plays an episode, animates the two hosts from the audio and
// the per-line timings, and shows the script with a source for every factual line.
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const params = new URLSearchParams(location.search);
  const clock = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

  async function getJSON(url) {
    const r = await fetch(url);
    if (!r.ok) throw new Error(`${url}: ${r.status}`);
    return r.json();
  }

  // Load the whole MP3 once and play it from memory, so seeking works on any server,
  // including simple ones that ignore Range requests.
  async function whole(url) {
    try {
      const r = await fetch(url);
      if (!r.ok) return url;
      return URL.createObjectURL(await r.blob());
    } catch {
      return url;
    }
  }

  async function library() {
    $("library").hidden = false;
    const list = await getJSON("episodes/index.json");
    $("episodes").innerHTML = list.episodes
      .map((e) => `<li><a href="?e=${encodeURIComponent(e.id)}"><strong>${esc(e.title)}</strong>
        <div class="meta">${esc(e.topic)} · ${clock(e.duration_s || 0)} · ${Math.round((e.support_rate || 0) * 100)}% of claims sourced</div></a></li>`)
      .join("") || "<li>No episodes yet.</li>";
  }

  async function episode(id) {
    const base = `episodes/${encodeURIComponent(id)}/`;
    const ep = await getJSON(base + "episode.json");
    document.title = `${ep.title} · Symposium`;
    $("episode").hidden = false;
    $("title").textContent = ep.title;
    $("hook").textContent = ep.hook || "";
    $("facts").textContent = `${ep.topic} · ${clock(ep.duration_s || 0)} · voices: ${ep.engine || "synthetic"}`;
    $("check").textContent = ep.support_rate == null ? "Not checked." :
      `${Math.round(ep.support_rate * 100)}% of ${ep.claims} factual claims are supported by a source (after ${ep.rounds} round${ep.rounds === 1 ? "" : "s"}).`;
    $("sources").innerHTML = ep.sources.map((s) => `<li id="src-${s.n}"><a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.title)}</a></li>`).join("");
    $("notes").href = base + "show_notes.md";

    let seg = null, html = "";
    ep.lines.forEach((l, i) => {
      if (l.seg_title !== seg) { seg = l.seg_title; html += `<div class="seg">${esc(seg || "")}</div>`; }
      const cites = (l.cites || []).map((n) => `<a class="cite" href="#src-${n}" onclick="event.stopPropagation()">[${n}]</a>`).join("");
      html += `<div class="line ${l.speaker} ${l.delivery}" data-i="${i}"><span class="who">${l.speaker}</span><span>${esc(l.text)}${cites}</span></div>`;
    });
    $("script").innerHTML = html;
    const rows = [...document.querySelectorAll(".line")];
    rows.forEach((r) => r.addEventListener("click", () => { audio.currentTime = ep.lines[+r.dataset.i].start + 0.01; audio.play(); }));

    const audio = $("audio");
    audio.src = await whole(base + ep.audio);
    animate(ep, audio, rows);
  }

  function animate(ep, audio, rows) {
    const play = $("play"), seek = $("seek"), time = $("time");
    const people = { host: $("host"), expert: $("expert") };
    const parts = Object.fromEntries(Object.entries(people).map(([k, g]) => [k, {
      open: g.querySelector(".open"), lips: g.querySelector(".lips"), bob: g.querySelector(".bob"),
      head: g.querySelector(".head"), eyes: [...g.querySelectorAll(".eye")], blinkAt: 1 + Math.random() * 3,
    }]));
    const wave = $("wave");
    const BARS = 24;
    wave.innerHTML = Array.from({ length: BARS }, (_, i) => `<rect x="${(i - BARS / 2) * 9}" y="-2" width="5" height="4" rx="2" fill="#b9ad96"/>`).join("");
    const bars = [...wave.children];

    let analyser = null, tdata = null, fdata = null;
    function setupAnalyser() {
      if (analyser !== null) return;
      try {
        const ctx = new (window.AudioContext || window.webkitAudioContext)();
        const src = ctx.createMediaElementSource(audio);
        analyser = ctx.createAnalyser();
        analyser.fftSize = 1024;
        src.connect(analyser); analyser.connect(ctx.destination);
        tdata = new Uint8Array(analyser.fftSize); fdata = new Uint8Array(analyser.frequencyBinCount);
        if (ctx.state === "suspended") ctx.resume();
      } catch (e) { analyser = false; }  // fall back to a made-up mouth movement
    }

    play.addEventListener("click", () => { setupAnalyser(); audio.paused ? audio.play() : audio.pause(); });
    audio.addEventListener("play", () => { play.textContent = "❚❚"; play.setAttribute("aria-label", "Pause"); });
    audio.addEventListener("pause", () => { play.textContent = "▶"; play.setAttribute("aria-label", "Play"); });
    seek.addEventListener("input", () => { if (audio.duration) audio.currentTime = audio.duration * seek.value / 1000; });
    document.addEventListener("keydown", (e) => { if (e.code === "Space" && e.target === document.body) { e.preventDefault(); play.click(); } });

    const starts = ep.lines.map((l) => l.start);
    function lineAt(t) {  // last line that has started
      let lo = 0, hi = starts.length - 1, ans = -1;
      while (lo <= hi) { const m = (lo + hi) >> 1; if (starts[m] <= t) { ans = m; lo = m + 1; } else hi = m - 1; }
      return ans;
    }

    let current = -1, level = 0;
    function frame(now) {
      const t = audio.currentTime || 0;
      if (audio.duration) { seek.value = Math.round(1000 * t / audio.duration); time.textContent = `${clock(t)} / ${clock(audio.duration)}`; }
      const i = lineAt(t);
      const line = i >= 0 ? ep.lines[i] : null;
      const speaking = line && t <= line.end + 0.05 && !audio.paused ? line.speaker : null;

      let amp = 0;
      if (analyser && !audio.paused) {
        analyser.getByteTimeDomainData(tdata);
        let sum = 0; for (let k = 0; k < tdata.length; k++) { const v = (tdata[k] - 128) / 128; sum += v * v; }
        amp = Math.min(1, Math.sqrt(sum / tdata.length) * 5);
      } else if (speaking) {
        amp = 0.35 + 0.35 * Math.abs(Math.sin(now / 90) * Math.sin(now / 37));
      }
      level += (amp - level) * 0.5;

      for (const [who, p] of Object.entries(parts)) {
        const mine = who === speaking ? level : 0;
        p.open.setAttribute("ry", (1.5 + mine * 16).toFixed(1));
        p.open.setAttribute("rx", (12 + mine * 4).toFixed(1));
        p.lips.setAttribute("opacity", mine > 0.08 ? "0.35" : "1");
        const lift = who === speaking ? -mine * 6 : Math.sin(now / 900 + (who === "host" ? 0 : 2)) * 1.2;
        p.bob.setAttribute("transform", `translate(0 ${lift.toFixed(1)})`);
        const tilt = who === speaking ? Math.sin(now / 420) * 2 : 0;
        p.head.setAttribute("transform", `rotate(${tilt.toFixed(2)} 130 200)`);
        const sec = now / 1000;
        const closed = sec > p.blinkAt && sec < p.blinkAt + 0.13;
        if (sec > p.blinkAt + 0.13) p.blinkAt = sec + 2 + Math.random() * 4;
        p.eyes.forEach((e) => e.setAttribute("transform", closed ? `translate(0 ${e.getAttribute("cy")}) scale(1 0.1) translate(0 ${-e.getAttribute("cy")})` : ""));
      }

      if (analyser && !audio.paused) analyser.getByteFrequencyData(fdata);
      bars.forEach((b, k) => {
        const v = analyser && !audio.paused ? fdata[2 + Math.abs(k - BARS / 2) * 6] / 255 : (speaking ? level * (0.4 + 0.6 * Math.abs(Math.sin(now / 120 + k))) : 0.03);
        const h = 4 + v * 120;
        b.setAttribute("height", h.toFixed(1)); b.setAttribute("y", (-h / 2).toFixed(1));
        b.setAttribute("fill", speaking === "host" ? "#2f7f7a" : speaking === "expert" ? "#8a5a3f" : "#b9ad96");
      });
      $("who").textContent = speaking ? (speaking === "host" ? "Host" : "Expert") : "";

      if (i !== current) {
        if (rows[current]) rows[current].classList.remove("now");
        current = i;
        if (rows[i]) { rows[i].classList.add("now"); rows[i].scrollIntoView({ block: "nearest", behavior: "smooth" }); }
      }
      requestAnimationFrame(frame);
    }
    requestAnimationFrame(frame);
  }

  const id = params.get("e");
  (id ? episode(id) : library()).catch((e) => {
    $("app").insertAdjacentHTML("afterbegin", `<p>Could not load: ${esc(e.message)}</p>`);
  });
})();
