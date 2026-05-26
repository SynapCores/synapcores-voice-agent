/* SynapCores Voice Support — browser front-end.
 *
 *  Ears  : Web Speech API SpeechRecognition  (STT, in the browser)
 *  Mouth : Web Speech API speechSynthesis     (TTS, in the browser)
 *  Brain : SynapCores, reached over a WebSocket to this server's /ws
 *
 * Turn flow: FINAL transcript  -->  ws.send({type:"turn",...})
 *            server streams     -->  thinking / brain / reply
 *            on "reply"         -->  speechSynthesis speaks it
 *
 * This file is an OPTICS/branding pass: same protocol + same brain behavior,
 * restyled to match the chat demo so the two demos look like one product.
 */
(function () {
  "use strict";

  // ---- elements -----------------------------------------------------------
  const $ = (id) => document.getElementById(id);
  const connDot = $("conn-dot");
  const connText = $("conn-text");
  const statusWrap = connDot ? connDot.closest(".status") : null;
  const dimBadge = $("dim-badge");
  const srcBadge = $("src-badge");
  const modelNoteEl = $("model-note");

  const brandTitle = $("brand-title");
  const brandAvatar = $("brand-avatar");
  const pageTitle = $("page-title");

  const callerInput = $("caller");
  const callIdLabel = $("call-id-label");
  const transcriptEl = $("transcript");
  const convoHint = $("convo-hint");

  const micBtn = $("mic");
  const micStatus = $("mic-status");
  const interimEl = $("interim");
  const speakingEl = $("speaking");

  const typeForm = $("type-form");
  const typeInput = $("type-input");
  const sttNotice = $("stt-notice");

  // brain cards
  const memoryBody = $("memory-body");
  const skillBody = $("skill-body");
  const cacheBody = $("cache-body");
  const groundingBody = $("grounding-body");
  const sourceBody = $("source-body");

  // ---- state --------------------------------------------------------------
  const CALL_ID = "call-web-" + Math.random().toString(36).slice(2, 8);
  callIdLabel.textContent = "call: " + CALL_ID;

  let ws = null;
  let wsReady = false;
  let thinkingBubble = null;
  let preferredVoice = null;
  let companyName = "Northwind";

  function callerId() {
    return (callerInput.value || "sam").trim() || "sam";
  }

  // ---- branding -----------------------------------------------------------
  function applyBranding(name) {
    if (!name) return;
    companyName = name;
    if (brandTitle) brandTitle.textContent = `${name} Voice Support`;
    if (pageTitle) pageTitle.textContent = `${name} — Voice Support`;
    // company initial on the avatar unless the default headset is preferred
    if (brandAvatar) brandAvatar.textContent = "🎧";
  }

  async function loadInfo() {
    try {
      const res = await fetch("/api/info", { cache: "no-store" });
      if (!res.ok) return;
      const info = await res.json();
      if (info.company_name) applyBranding(info.company_name);
      if (info.embed_dim) setDim(info.embed_dim);
    } catch (e) { /* WS info also carries these; non-fatal */ }
  }

  function setDim(dim) {
    if (dim && dimBadge) dimBadge.innerHTML = `embed dim <b>${esc(String(dim))}</b>`;
  }

  // ---- WebSocket ----------------------------------------------------------
  function connect() {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    ws = new WebSocket(`${proto}://${location.host}/ws`);

    ws.onopen = () => {
      wsReady = true;
      if (connDot) connDot.classList.add("on");
      if (statusWrap) statusWrap.classList.remove("off");
      if (connText) connText.textContent = "Online";
    };
    ws.onclose = () => {
      wsReady = false;
      if (connDot) connDot.classList.remove("on");
      if (statusWrap) statusWrap.classList.add("off");
      if (connText) connText.textContent = "Reconnecting…";
      setTimeout(connect, 1500);
    };
    ws.onerror = () => {
      if (statusWrap) statusWrap.classList.add("off");
      if (connText) connText.textContent = "Connection error";
    };
    ws.onmessage = (ev) => {
      let msg;
      try { msg = JSON.parse(ev.data); } catch { return; }
      handleMessage(msg);
    };
  }

  function handleMessage(msg) {
    switch (msg.type) {
      case "info":
        if (msg.company_name) applyBranding(msg.company_name);
        if (msg.embed_dim) setDim(msg.embed_dim);
        if (msg.model_note) modelNoteEl.textContent = msg.model_note;
        break;
      case "thinking":
        showThinking();
        break;
      case "brain":
        renderBrain(msg);
        break;
      case "reply":
        clearThinking();
        addBubble("agent", msg.text || "(no reply)");
        speak(msg.text || "");
        break;
      case "error":
        clearThinking();
        addBubble("agent", "⚠️ " + (msg.message || "error"));
        break;
    }
  }

  function sendTurn(text) {
    text = (text || "").trim();
    if (!text) return;
    if (!wsReady) {
      addBubble("agent", "⚠️ Not connected to the brain yet — try again in a moment.");
      return;
    }
    if (convoHint) convoHint.style.display = "none";
    addBubble("user", text);
    ws.send(JSON.stringify({
      type: "turn",
      caller_id: callerId(),
      call_id: CALL_ID,
      text: text,
    }));
  }

  // ---- transcript ---------------------------------------------------------
  function addBubble(who, text) {
    const b = document.createElement("div");
    b.className = "bubble " + who;
    const tag = document.createElement("span");
    tag.className = "who";
    tag.textContent = who === "user" ? "Caller" : "Agent";
    b.appendChild(tag);
    b.appendChild(document.createTextNode(text));
    transcriptEl.appendChild(b);
    transcriptEl.scrollTop = transcriptEl.scrollHeight;
    return b;
  }

  function showThinking() {
    clearThinking();
    thinkingBubble = document.createElement("div");
    thinkingBubble.className = "bubble agent thinking";
    thinkingBubble.innerHTML = 'thinking<span class="ell">…</span>';
    transcriptEl.appendChild(thinkingBubble);
    transcriptEl.scrollTop = transcriptEl.scrollHeight;
  }
  function clearThinking() {
    if (thinkingBubble) { thinkingBubble.remove(); thinkingBubble = null; }
  }

  // ---- brain panel --------------------------------------------------------
  function flash(cardId) {
    const card = document.getElementById(cardId);
    if (!card) return;
    card.classList.remove("flash");
    void card.offsetWidth; // restart animation
    card.classList.add("flash");
  }

  function renderBrain(b) {
    // 1) caller memory recalled
    if (Array.isArray(b.recalled_memory) && b.recalled_memory.length) {
      memoryBody.innerHTML = b.recalled_memory
        .map((m) => `<div class="mem-item">${esc(m)}</div>`).join("");
    } else {
      memoryBody.innerHTML = '<span class="empty">no prior memory for this caller</span>';
    }

    // 2) skill routed
    const score = (b.skill_score || 0);
    const pct = Math.max(0, Math.min(100, Math.round(score * 100)));
    const decision = (b.skill_decision || "REPROMPT");
    skillBody.innerHTML =
      `<span class="skill-name">${esc(b.skill || "—")}</span>
       <span class="tag ${decision === "TRIGGER" ? "trigger" : "reprompt"}">${esc(decision)}</span>
       <div class="bar"><i style="width:${pct}%"></i></div>
       <span class="metric">match score <b>${score.toFixed(3)}</b></span>`;

    // 3) semantic cache
    const sim = (b.cache_similarity || 0);
    cacheBody.innerHTML = b.cache_hit
      ? `<span class="tag hit">HIT</span> <span class="metric">similarity <b>${sim.toFixed(3)}</b> — LLM skipped</span>`
      : `<span class="tag miss">MISS</span> <span class="metric">best similarity <b>${sim.toFixed(3)}</b> — fell through to RAG</span>`;

    // 4) grounding (RAG)
    if (Array.isArray(b.grounding) && b.grounding.length) {
      groundingBody.innerHTML = b.grounding
        .map((g) => `<div class="ground-item">${esc(g)}</div>`).join("");
    } else if (b.cache_hit) {
      groundingBody.innerHTML = '<span class="empty">not used (answer came from cache)</span>';
    } else {
      groundingBody.innerHTML = '<span class="empty">no grounding chunks retrieved</span>';
    }

    // 5) source
    const src = (b.source || "—").toLowerCase();
    sourceBody.innerHTML = `<span class="source-val ${esc(src)}">${esc(src)}</span>`;
    if (srcBadge) srcBadge.textContent = "source " + src;

    // animate the cards in sequence so the "brain working" beat is visible
    flash("card-memory");
    setTimeout(() => flash("card-skill"), 120);
    setTimeout(() => flash("card-cache"), 240);
    setTimeout(() => flash("card-grounding"), 360);
    setTimeout(() => flash("card-source"), 480);
  }

  function esc(s) {
    return String(s).replace(/[&<>"']/g, (c) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[c]));
  }

  // ---- TTS (speechSynthesis) ---------------------------------------------
  function pickVoice() {
    const voices = window.speechSynthesis ? speechSynthesis.getVoices() : [];
    if (!voices.length) return null;
    // prefer a clear English voice
    return (
      voices.find((v) => /en[-_]US/i.test(v.lang) && /female|samantha|zira|aria|jenny/i.test(v.name)) ||
      voices.find((v) => /en[-_]US/i.test(v.lang)) ||
      voices.find((v) => /^en/i.test(v.lang)) ||
      voices[0]
    );
  }

  function setSpeaking(on) {
    if (speakingEl) speakingEl.hidden = !on;
    if (micBtn && !micBtn.classList.contains("listening")) {
      micBtn.classList.toggle("speaking", on);
    }
    if (on && micStatus) micStatus.textContent = "Speaking…";
    else if (micStatus && !micBtn.classList.contains("listening")) micStatus.textContent = "Tap to talk";
  }

  function speak(text) {
    if (!text || !window.speechSynthesis) return;
    try {
      speechSynthesis.cancel();
      const u = new SpeechSynthesisUtterance(text);
      u.lang = "en-US";
      u.rate = 1.02;
      u.pitch = 1.0;
      if (!preferredVoice) preferredVoice = pickVoice();
      if (preferredVoice) u.voice = preferredVoice;
      u.onstart = () => setSpeaking(true);
      u.onend = () => setSpeaking(false);
      u.onerror = () => setSpeaking(false);
      speechSynthesis.speak(u);
    } catch (e) { /* TTS is best-effort */ }
  }
  if (window.speechSynthesis) {
    speechSynthesis.onvoiceschanged = () => { preferredVoice = pickVoice(); };
  }

  // ---- STT (SpeechRecognition) -------------------------------------------
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  let recognition = null;
  let listening = false;

  function setupSTT() {
    if (!SR) {
      micBtn.disabled = true;
      if (micStatus) micStatus.textContent = "Mic unavailable";
      sttNotice.hidden = false;
      sttNotice.textContent =
        "Speech recognition is not available in this browser (use Chrome or Edge for voice). " +
        "You can still talk to the agent using the typed box below.";
      typeInput.focus();
      return;
    }

    recognition = new SR();
    recognition.lang = "en-US";
    recognition.interimResults = true;
    recognition.continuous = false;
    recognition.maxAlternatives = 1;

    recognition.onstart = () => {
      listening = true;
      micBtn.classList.remove("speaking");
      micBtn.classList.add("listening");
      if (micStatus) micStatus.textContent = "Listening… (tap to stop)";
      interimEl.textContent = "";
    };
    recognition.onresult = (e) => {
      let interim = "";
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const r = e.results[i];
        if (r.isFinal) {
          const finalText = r[0].transcript.trim();
          interimEl.textContent = "";
          if (finalText) sendTurn(finalText);
        } else {
          interim += r[0].transcript;
        }
      }
      if (interim) interimEl.textContent = interim;
    };
    recognition.onerror = (e) => {
      interimEl.textContent = "";
      if (e.error === "not-allowed" || e.error === "service-not-allowed") {
        sttNotice.hidden = false;
        sttNotice.textContent =
          "Microphone permission denied. Allow the mic in your browser, or use the typed box below.";
      }
    };
    recognition.onend = () => {
      listening = false;
      micBtn.classList.remove("listening");
      if (micStatus) micStatus.textContent = "Tap to talk";
    };

    micBtn.addEventListener("click", () => {
      if (listening) { recognition.stop(); return; }
      // a user gesture also unlocks speechSynthesis on some browsers
      try { speechSynthesis.cancel(); } catch (e) {}
      try { recognition.start(); } catch (e) { /* already started */ }
    });
  }

  // ---- typed fallback (always available; also makes the page headless-testable)
  typeForm.addEventListener("submit", (e) => {
    e.preventDefault();
    const text = typeInput.value.trim();
    if (!text) return;
    typeInput.value = "";
    sendTurn(text);
  });

  // ---- go -----------------------------------------------------------------
  setupSTT();
  loadInfo();
  connect();
})();
