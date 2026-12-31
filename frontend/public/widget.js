(() => {
  const script = document.currentScript;
  if (!script) return;
  const base = new URL(script.src).origin;
  let sdk;
  function loadSDK() {
    if (!sdk)
      sdk = new Promise((resolve, reject) => {
        const el = document.createElement("script");
        el.src = base + "/livekit-client.js";
        el.onload = () => resolve(window.LivekitClient);
        el.onerror = () => {
          sdk = null;
          reject(
            new Error("Unable to load call audio. Check your connection."),
          );
        };
        document.head.append(el);
      });
    return sdk;
  }
  const icon =
    '<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><rect x="9" y="2" width="6" height="13" rx="3"/><path d="M5 10v2a7 7 0 0 0 14 0v-2M12 19v3"/></svg>';
  class VoiceCall extends HTMLElement {
    connectedCallback() {
      const id = this.dataset.agentId;
      if (!id || !/^[0-9a-f-]{36}$/i.test(id)) return;
      const studio = this.hasAttribute("studio") && base === location.origin;
      const api = base + "/api/v1/agents/" + id;
      const root = this.shadowRoot || this.attachShadow({ mode: "open" });
      root.innerHTML = `<style>
      :host{display:block;--accent:#244bca;color:#152443;font:15px/1.5 system-ui,sans-serif}
      *{box-sizing:border-box} [hidden]{display:none!important}
      section{background:white;text-align:center;border:1px solid #dfe5ee;border-radius:24px;padding:26px 18px;box-shadow:0 8px 28px #14316609}
      button{font:inherit;font-weight:600;cursor:pointer;color:white;background:var(--accent);border:0;padding:13px 20px;border-radius:40px;display:inline-flex;align-items:center;justify-content:center;gap:8px;transition:transform .2s}
      button:active{transform:scale(.96)}button:disabled{opacity:.55;cursor:default}
      h2{font-size:21px;letter-spacing:-.5px;line-height:1.25;margin:6px 0;overflow-wrap:anywhere}
      small{font-size:11px;font-weight:700;letter-spacing:1.8px;color:#566b8c}
      time{font-variant-numeric:tabular-nums;color:#657493}
      .orb{width:136px;height:136px;margin:34px auto;border-radius:50%;background:radial-gradient(circle at 32% 23%,#ecfcff,#83d7ff 23%,#4d7af6 48%,#233caf 78%,#8995fa);box-shadow:0 0 0 10px #5087fc12,0 0 0 22px #5087fc09,0 14px 26px #4855ca33,inset -5px -8px 14px #c8cfff66;display:flex;align-items:center;justify-content:center;gap:4px;transition:transform .14s}
      .orb i{background:white;width:4px;border-radius:4px;transition:height .11s}
      [data-state="Thinking"] .orb,[data-state="Connecting"] .orb{animation:pulse 1.25s ease-in-out infinite alternate}
      @keyframes pulse{to{transform:scale(.89);filter:hue-rotate(35deg)}}
      @media(prefers-reduced-motion:reduce){.orb{animation:none!important;transform:none!important}}
      p{font-size:14px;color:#536583;margin:12px auto 18px;max-width:310px}
      strong{display:block;font-weight:600} .end{background:#c72e46}.mute{background:#edf2fc;color:#244073}
      .float{position:fixed;z-index:2147483600;right:16px;bottom:max(16px,env(safe-area-inset-bottom));text-align:right}
      .float section{width:min(338px,calc(100vw - 32px));margin-bottom:12px;max-height:calc(100dvh - 104px);overflow:auto;box-shadow:0 14px 60px #15244329}
      </style><div><section><small></small><h2></h2><time>00:00</time><div class="orb" aria-hidden="true"></div>
      <strong role="status">Checking connection</strong><p></p>
      <button class="start" disabled>${icon} ${studio ? "Start test call" : "Start call"}</button>
      <button class="mute" hidden>Mute</button> <button class="end" hidden>End call</button></section>
      <button class="open" hidden>${icon} Talk to us</button></div>`;
      const $ = (q) => root.querySelector(q);
      const section = $("section"),
        start = $(".start"),
        mute = $(".mute"),
        end = $(".end"),
        open = $(".open");
      const bars = Array.from({ length: 11 }, () =>
        $(".orb").appendChild(document.createElement("i")),
      );
      const paint = (level) => {
        $(".orb").style.transform = "scale(" + (1 + level * 0.14) + ")";
        bars.forEach(
          (bar, i) =>
            (bar.style.height =
              6 +
              Math.abs(Math.sin(i * 1.4)) * 10 +
              level * (16 + 33 * Math.abs(Math.sin(i + Date.now() / 160))) +
              "px"),
        );
      };
      paint(0);
      $("small").textContent = studio ? "TEST CALL" : "VOICE CALL";
      $("h2").textContent = this.dataset.name || "Voice agent";
      let current = null,
        available = false,
        disposed = false;
      function state(label, detail = "") {
        section.dataset.state = label;
        $("strong").textContent = label;
        $("p").textContent = detail;
      }
      function stop(label = "Call ended", detail = "") {
        const c = current;
        current = null;
        if (c) {
          clearInterval(c.timer);
          clearTimeout(c.timeout);
          clearTimeout(c.expiry);
          c.abort.abort();
          c.mic?.stop();
          c.room?.disconnect();
          c.audio.pause();
          c.audio.srcObject = null;
          c.audio.remove();
        }
        paint(0);
        start.hidden = false;
        start.disabled = !available;
        end.hidden = mute.hidden = true;
        state(label, detail);
      }
      const close = () => stop();
      window.addEventListener("pagehide", close);
      this.cleanup = () => {
        disposed = true;
        window.removeEventListener("pagehide", close);
        stop();
      };
      end.onclick = close;
      if (!studio) {
        $("div").className = "float";
        open.hidden = false;
        section.hidden = true;
        open.onclick = () => {
          section.hidden = !section.hidden;
          open.innerHTML = section.hidden ? icon + " Talk to us" : "Close";
          if (section.hidden && current) stop();
        };
      }
      const credentials = studio ? "same-origin" : "omit";
      const check = async () => {
        try {
          const res = await fetch(
            studio
              ? base + "/api/console/agents/" + id + "/test"
              : api + "/config",
            { credentials, cache: "no-store" },
          );
          if (!res.ok) throw Error();
          const data = await res.json();
          if (disposed) return;
          if (!studio) {
            $("h2").textContent = data.name;
            if (/^#[a-f0-9]{6}$/i.test(data.accentColor))
              this.style.setProperty("--accent", data.accentColor);
          }
          available = !!data.realtimeReady;
          start.disabled = !available;
          if (available)
            state(
              "Ready to call",
              "Allow microphone access to speak naturally.",
            );
          else
            state(
              "Live calls unavailable",
              studio
                ? "Connect the voice engine and LiveKit to start a test call. You can still check your microphone and greeting below."
                : "Please try again later.",
            );
        } catch {
          state("Unable to connect", "Reload to try again.");
        }
      };
      check();
      start.onclick = async () => {
        if (!available || current) return;
        const c = (current = {
          abort: new AbortController(),
          audio: new Audio(),
          muted: false,
        });
        start.hidden = true;
        end.hidden = false;
        $("time").textContent = "00:00";
        state("Connecting", "Allow microphone access when prompted.");
        c.timeout = setTimeout(() => {
          if (current === c) stop("Connection timed out", "Try again.");
        }, 35000);
        try {
          if (!navigator.mediaDevices?.getUserMedia)
            throw Error("Use a secure browser with microphone access.");
          const lk = await loadSDK();
          if (current !== c) return;
          c.mic = await lk.createLocalAudioTrack({
            echoCancellation: true,
            noiseSuppression: true,
            autoGainControl: true,
          });
          if (current !== c) {
            c.mic.stop();
            return;
          }
          const res = await fetch(api + "/voice/session", {
            method: "POST",
            credentials,
            headers: { "Content-Type": "application/json" },
            body: "{}",
            signal: c.abort.signal,
          });
          const data = await res.json();
          if (current !== c) return;
          if (!res.ok || !data.workerDispatched)
            throw Error(data.error || "The agent could not join.");
          const room = (c.room = new lk.Room());
          const agent = "agent_" + data.sessionId.slice(0, 12);
          const fail = () => {
            if (current === c)
              stop("Call disconnected", "Check your connection and try again.");
          };
          room.on(lk.RoomEvent.Disconnected, fail);
          room.on(lk.RoomEvent.ParticipantDisconnected, (p) => {
            if (p.identity === agent) fail();
          });
          room.on(lk.RoomEvent.DataReceived, (bytes, p) => {
            if (current !== c || p?.identity !== agent) return;
            try {
              const message = JSON.parse(new TextDecoder().decode(bytes));
              if (message.type === "state")
                state(
                  {
                    idle: "Listening",
                    listening: "Listening",
                    speaking: "Speaking",
                    thinking: "Thinking",
                    interrupted: "Interrupted",
                  }[message.state] || "Listening",
                );
            } catch {}
          });
          const ready = () => {
            if (current !== c || !c.remote || !c.published || c.started) return;
            clearTimeout(c.timeout);
            c.started = Date.now();
            mute.hidden = false;
            mute.textContent = "Mute";
            state("Listening");
            room.localParticipant
              .publishData(new TextEncoder().encode('{"type":"ready"}'), {
                reliable: true,
              })
              .catch(fail);
            c.expiry = setTimeout(close, 1000 * data.maxDurationSeconds);
            c.timer = setInterval(() => {
              const seconds = Math.floor((Date.now() - c.started) / 1000);
              $("time").textContent = [Math.floor(seconds / 60), seconds % 60]
                .map((n) => String(n).padStart(2, "0"))
                .join(":");
              paint(
                Math.min(
                  1,
                  Math.max(
                    c.muted ? 0 : room.localParticipant.audioLevel,
                    c.remote.audioLevel,
                  ) * 3,
                ),
              );
            }, 100);
          };
          room.on(lk.RoomEvent.TrackSubscribed, (track, _, peer) => {
            if (
              current !== c ||
              track.kind !== "audio" ||
              peer.identity !== agent
            )
              return;
            track.attach(c.audio);
            c.audio
              .play()
              .then(() => {
                c.remote = peer;
                ready();
              })
              .catch(() => {
                if (current === c)
                  stop(
                    "Playback blocked",
                    "Allow audio playback and try again.",
                  );
              });
          });
          await room.connect(data.livekitUrl, data.token);
          if (current !== c) {
            room.disconnect();
            return;
          }
          await room.localParticipant.publishTrack(c.mic);
          c.published = true;
          ready();
          mute.onclick = async () => {
            mute.disabled = true;
            try {
              if (c.muted) await c.mic.unmute();
              else await c.mic.mute();
              c.muted = !c.muted;
              mute.textContent = c.muted ? "Unmute" : "Mute";
            } catch {
              fail();
            } finally {
              mute.disabled = false;
            }
          };
        } catch (err) {
          if (current === c)
            stop(
              "Call unavailable",
              err.name === "NotAllowedError"
                ? "Allow microphone access and try again."
                : err.message,
            );
        }
      };
    }
    disconnectedCallback() {
      this.cleanup?.();
    }
  }
  if (!customElements.get("vachaspati-call"))
    customElements.define("vachaspati-call", VoiceCall);
  const id = script.dataset.agentId;
  if (id && !document.getElementById("vachaspati-" + id)) {
    const widget = document.createElement("vachaspati-call");
    widget.id = "vachaspati-" + id;
    widget.dataset.agentId = id;
    (document.body || document.documentElement).append(widget);
  }
})();
