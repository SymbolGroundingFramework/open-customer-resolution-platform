'use strict';
/* OCRP browser voice client.
 *
 * Genuine acoustic duplex: the microphone is captured CONTINUOUSLY, including
 * while agent audio is playing. It is never muted to "stop" the agent. Echo is
 * suppressed acoustically by the browser (echoCancellation) and substantively by
 * the controller, which classifies what the user actually said.
 *
 * What the client reports is exactly what its own audio graph observed:
 *  - audio_started / audio_progress / audio_finished with monotonic timestamps
 *    derived from AudioContext.currentTime (a real playback clock), so
 *    "agent audio was playing when the user started speaking" is measured, not
 *    inferred.
 *  - on stop_playback it disconnects the source node immediately, which is what
 *    actually stops sound in the room.
 *
 * Stopping audio here cancels SPEECH ONLY. It never touches a business
 * transaction; that separation is enforced server-side in VoiceController.
 */
const Voice = (() => {
  const state = {
    ws: null,
    stream: null,
    inCtx: null,
    playCtx: null,
    node: null,
    source: null,
    generation: null,
    speaking: false,
    muted: false,
    t0: null,
    playbackStarted: null,
    playedMs: 0,
    progressTimer: null,
    queue: [],
    playing: false,
    active: false,
    stats: { interruptions: 0, lastStopLatencyMs: null, hardestOverlapMs: 0 },
  };

  const TARGET_RATE = 16000;

  function now() {
    return state.inCtx ? Math.round((state.inCtx.currentTime - state.t0) * 1000) : 0;
  }

  function send(obj) {
    if (state.ws && state.ws.readyState === WebSocket.SO_DONE) return;
    if (state.ws && state.ws.readyState === 1) state.ws.send(JSON.stringify(obj));
  }

  // ------------------------------------------------------------ status hooks
  function ui() {
    return {
      button: document.getElementById('voice-toggle'),
      status: document.getElementById('voice-status'),
      captions: document.getElementById('voice-captions'),
      meter: document.getElementById('voice-meter'),
    };
  }

  function setStatus(text) {
    const u = ui();
    if (u.status) u.status.textContent = text;
  }

  function setCaption(text, partial) {
    const u = ui();
    if (!u.captions) return;
    u.captions.textContent = text;
    u.captions.dataset.partial = partial ? 'true' : 'false';
  }

  // ------------------------------------------------------------ mic capture
  async function startMic() {
    state.stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        channelCount: 1,
        echoCancellation: true,   // lets us keep the mic open during playback
        noiseSuppression: true,
        autoGainControl: true,
      },
      video: false,
    });
    state.inCtx = new (window.AudioContext || window.webkitAudioContext)();
    state.t0 = state.inCtx.currentTime;
    const src = state.inCtx.createMediaStreamSource(state.stream);

    // Worklet-free approach that is widely supported: ScriptProcessor at a small
    // buffer, downsampled to 16 kHz mono and streamed to the server.
    const node = state.inCtx.createScriptProcessor(2048, 1, 1);
    state.node = node;
    const inRate = state.inCtx.sampleRate;
    let voicedFrames = 0;
    let silenceFrames = 0;
    const VAD_RMS = 0.012;

    node.onaudioprocess = (ev) => {
      if (state.muted) return;
      const input = ev.inputBuffer.getChannelData(0);
      let sum = 0;
      for (let i = 0; i < input.length; i += 1) sum += input[i] * input[i];
      const rms = Math.sqrt(sum / input.length);
      const u = ui();
      if (u.meter) u.meter.style.width = Math.min(100, Math.round(rms * 900)) + '%';

      if (rms > VAD_RMS) {
        voicedFrames += 1;
        silenceFrames = 0;
        if (!state.speaking && voicedFrames >= 2) {
          state.speaking = true;
          // Reported immediately; the server stops playback on the fast path.
          send({ type: 'user_speech_started', monotonic_ms: now(),
                 generation_id: state.generation });
          if (state.playing) state.stats.interruptions += 1;
        }
      } else if (state.speaking) {
        silenceFrames += 1;
        if (silenceFrames > 45) {   // ~ 45 * 2048/48000 s of silence
          state.speaking = false;
          voicedFrames = 0;
          send({ type: 'user_audio_end', monotonic_ms: now() });
        }
      }

      const down = downsample(input, inRate, TARGET_RATE);
      if (down.length) {
        send({ type: 'audio_chunk', sample_rate: TARGET_RATE,
               pcm_b64: b64FromInt16(down) });
      }
    };

    src.connect(node);
    // A zero-gain sink keeps the graph alive without acoustic feedback.
    const mute = state.inCtx.createGain();
    mute.gain.value = 0;
    node.connect(mute);
    mute.connect(state.inCtx.destination);
    state.source = src;
  }

  function downsample(float32, inRate, outRate) {
    if (outRate >= inRate) return float32;
    const ratio = inRate / outRate;
    const n = Math.floor(float32.length / ratio);
    const out = new Float32Array(n);
    for (let i = 0; i < n; i += 1) {
      const start = Math.floor(i * ratio);
      const end = Math.floor((i + 1) * ratio);
      let acc = 0;
      for (let j = start; j < end && j < float32.length; j += 1) acc += float32[j];
      out[i] = acc / Math.max(1, end - start);
    }
    return out;
  }

  function b64FromInt16(f32) {
    const buf = new ArrayBuffer(f32.length * 2);
    const view = new DataView(buf);
    for (let i = 0; i < f32.length; i += 1) {
      const s = Math.max(-1, Math.min(1, f32[i]));
      view.setInt16(i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true);
    }
    let bin = '';
    const bytes = new Uint8Array(buf);
    for (let i = 0; i < bytes.length; i += 1) bin += String.fromCharCode(bytes[i]);
    return btoa(bin);
  }

  function i16FromB64(b64) {
    const bin = atob(b64);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i += 1) bytes[i] = bin.charCodeAt(i);
    return new Int16Array(bytes.buffer);
  }

  // -------------------------------------------------------------- playback
  function enqueueAudio(msg) {
    state.queue.push(msg);
    if (!state.playing) playNext();
  }

  async function playNext() {
    const msg = state.queue.shift();
    if (!msg) { state.playing = false; return; }
    state.playing = true;
    if (!state.playCtx) state.playCtx = new (window.AudioContext || window.webkitAudioContext)();
    const ctx = state.playCtx;
    if (ctx.state === 'suspended') await ctx.resume();

    const pcm = i16FromB64(msg.audio_b64);
    const f32 = new Float32Array(pcm.length);
    for (let i = 0; i < pcm.length; i += 1) f32[i] = pcm[i] / 32768;
    const buffer = ctx.createBuffer(1, f32.length, msg.sample_rate);
    buffer.copyToChannel(f32, 0);
    const source = ctx.createBufferSource();
    source.buffer = buffer;
    source.connect(ctx.destination);

    state.generation = msg.generation_id;
    state.playbackStarted = ctx.currentTime;
    state.playedMs = 0;
    send({ type: 'audio_started', generation_id: msg.generation_id, monotonic_ms: now() });

    // Report progress from the real playback clock; this is the watermark that
    // proves overlap ("agent audio playing when user spoke") is measured.
    clearInterval(state.progressTimer);
    state.progressTimer = setInterval(() => {
      const elapsed = (ctx.currentTime - state.playbackStarted) * 1000;
      if (elapsed > state.playedMs) {
        state.playedMs = elapsed;
        send({ type: 'audio_progress', generation_id: msg.generation_id,
               played_ms: Math.round(elapsed), monotonic_ms: now() });
        if (state.speaking) {
          state.stats.hardestOverlapMs = Math.max(state.stats.hardestOverlapMs, elapsed);
        }
      }
    }, 100);

    source.onended = () => {
      clearInterval(state.progressTimer);
      const wasOurGen = state.generation === msg.generation_id;
      if (wasOurGen) {
        send({ type: 'audio_finished', generation_id: msg.generation_id });
        state.generation = null;
      }
      playNext();
    };
    state.node_out = source;
    source.start();
  }

  function stopPlayback(generationId, reason) {
    const t = performance.now();
    if (state.progressTimer) clearInterval(state.progressTimer);
    const src = state.node_out;
    if (src) {
      try { src.stop(); } catch (e) { /* already ended */ }
    }
    state.queue.length = 0;
    state.playing = false;
    if (state.generation) {
      send({ type: 'playback_stopped_ack', generation_id: state.generation,
             monotonic_ms: now(), reason: reason || 'server' });
      state.stats.lastStopLatencyMs = Math.round(performance.now() - t);
      state.generation = null;
    }
    setStatus('Listening (agent audio stopped)');
  }

  // ------------------------------------------------------------------ socket
  async function open(token, caseId) {
    // Ask the server where the voice bridge lives; it is a separate loopback
    // listener with its own lifecycle, not the HTTP port.
    let wsUrl = `ws://${location.hostname}:${Number(location.port || 80) + 1}`;
    try {
      const res = await fetch('/v1/voice/status', {
        headers: { Authorization: 'Bearer ' + token }, credentials: 'same-origin',
      });
      if (res.ok) {
        const info = await res.json();
        if (info.ws_url) wsUrl = info.ws_url;
      }
    } catch (e) { /* fall back to the derived port */ }
    const ws = new WebSocket(wsUrl);
    state.ws = ws;
    await new Promise((resolve, reject) => {
      ws.onopen = () => {
        ws.send(JSON.stringify({ type: 'hello', token, case_id: caseId }));
        resolve();
      };
      ws.onerror = reject;
    });
    ws.onmessage = (ev) => {
      const msg = JSON.parse(ev.data);
      switch (msg.type) {
        case 'ready':
          state.active = true;
          setStatus('Connected. Speak any time - you can interrupt me.');
          break;
        case 'partial':
          setCaption(msg.text, true);
          break;
        case 'final':
          setCaption(msg.text, false);
          if (msg.interrupted) {
            setStatus('Interrupted - I stopped speaking.');
            App.addTurn('user', msg.text);
          } else {
            App.addTurn('user', msg.text);
          }
          break;
        case 'speak':
          enqueueAudio(msg);
          break;
        case 'stop_playback':
          stopPlayback(msg.generation_id, msg.reason);
          break;
        case 'proposal':
          App.showProposal(msg.proposal);
          break;
        case 'degraded':
          setStatus('Speech degraded: ' + (msg.reason || 'unavailable') + ' - text still works.');
          break;
        case 'transcript_only':
          App.addTurn('agent', msg.text);
          break;
        case 'error':
          setStatus('Voice error: ' + msg.code);
          break;
        default:
          break;
      }
    };
    ws.onclose = () => { state.active = false; setStatus('Voice disconnected.'); };
  }

  async function connect({ token, caseId }) {
    if (state.active) return;
    try {
      await startMic();
      await open(token, caseId);
      const b = ui().button;
      if (b) { b.textContent = 'End voice'; b.setAttribute('aria-pressed', 'true'); }
    } catch (e) {
      setStatus('Microphone unavailable or permission denied. Text chat still works.');
      throw e;
    }
  }

  function disconnect() {
    send({ type: 'bye' });
    stopPlayback(state.generation, 'user_ended');
    if (state.node) { state.node.onaudioprocess = null; state.node.disconnect(); }
    if (state.source) state.source.disconnect();
    if (state.stream) state.stream.getTracks().forEach((t) => t.stop());
    if (state.inCtx) state.inCtx.close();
    if (state.playCtx) state.playCtx.close();
    state.inCtx = null; state.playCtx = null; state.stream = null; state.active = false;
    const b = ui().button;
    if (b) { b.textContent = 'Talk to us'; b.setAttribute('aria-pressed', 'false'); }
    setStatus('Voice ended. Your case and any pending result are unchanged.');
  }

  function toggleMute() {
    state.muted = !state.muted;
    if (state.stream) state.stream.getAudioTracks().forEach((t) => { t.enabled = !state.muted; });
    setStatus(state.muted ? 'Microphone muted.' : 'Microphone live.');
  }

  return { connect, disconnect, toggleMute, state, setStatus };
})();
