"use client";
import React, { useEffect, useRef, useState } from "react";
import Script from "next/script";
import { Play, Pause, Check, Mic, AudioLines } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import {
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from "@/components/ui/dialog";

export const defaults = {
  business: "",
  purpose: "Receptionist",
  speed: 1,
  silenceMs: 550,
  interrupt: true,
  knowledge: "",
};
type Pref = typeof defaults;
const templates: Record<string, string> = {
  Receptionist:
    "Greet callers warmly. Ask what they need, answer using the business information and collect a callback request if needed.",
  "Customer support":
    "Listen to the problem and guide the caller through one step at a time. Ask for clarification before suggesting a solution.",
  "Appointment booking":
    "Ask for the service, preferred day and time. Repeat details and explain that the team must confirm availability.",
  Sales:
    "Learn what the caller needs. Recommend only relevant services and explain verified prices clearly.",
  Restaurant:
    "Answer menu and opening hours questions. Collect the date, time and party size for reservation requests. Never promise a table without confirmation.",
  Custom: "",
};
const voices = [
  ["af_heart", "Heart", "American · Female"],
  ["af_bella", "Bella", "American · Female"],
  ["am_adam", "Adam", "American · Male"],
  ["bf_emma", "Emma", "British · Female"],
  ["bm_george", "George", "British · Male"],
  ["hf_alpha", "Alpha", "Hindi · Female"],
  ["hm_omega", "Omega", "Hindi · Male"],
];
export const voiceName = (id: string | null) =>
  voices.find((v) => v[0] === id)?.[1] || "Default voice";
type Props = {
  voice: string;
  setVoice: (id: string) => void;
  language: string;
  setLanguage: (lang: string) => void;
  pref: Pref;
  setPref: (p: Pref) => void;
};
const field = "flex flex-col gap-2 text-sm font-medium";
const select = "h-10 w-full rounded-lg border bg-background px-3 text-sm";
export function VoicePicker({
  voice,
  setVoice,
  language,
  setLanguage,
  pref,
  setPref,
}: Props) {
  const audio = useRef<HTMLAudioElement | null>(null);
  const [playing, play] = useState("");
  const [error, setError] = useState("");
  const [sample, setSample] = useState("");
  const [loading, setLoading] = useState(false);
  const req = useRef<AbortController | null>(null);
  function stop() {
    req.current?.abort();
    const a = audio.current;
    if (a) {
      a.pause();
      if (a.src.startsWith("blob:")) URL.revokeObjectURL(a.src);
      audio.current = null;
    }
  }
  useEffect(() => () => stop(), []);
  async function preview(id: string, custom = false) {
    stop();
    setError("");
    setLoading(false);
    if (playing === id && !custom) {
      play("");
      return;
    }
    const controller = (req.current = new AbortController());
    try {
      let src = "/" + id + ".mp3";
      if (custom) {
        setLoading(true);
        const r = await fetch("/api/console/agents/preview", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            voice: id,
            text: sample.trim(),
            speed: pref.speed,
          }),
          signal: controller.signal,
        });
        if (!r.ok)
          throw Error((await r.json()).error || "Custom preview unavailable");
        src = URL.createObjectURL(await r.blob());
      }
      const a = (audio.current = new Audio(src));
      a.playbackRate = custom ? 1 : pref.speed;
      a.onended = () => {
        if (audio.current === a) {
          stop();
          play("");
        }
      };
      play(id);
      await a.play();
    } catch (e) {
      if (!controller.signal.aborted) {
        play("");
        setError((e as Error).message);
      }
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }
  return (
    <div className="space-y-4">
      <label className={field}>
        Conversation language
        <select
          className={select}
          value={language}
          onChange={(e) => {
            stop();
            play("");
            setLoading(false);
            setLanguage(e.target.value);
            setVoice(e.target.value === "hi" ? "hf_alpha" : "af_heart");
          }}
        >
          <option value="en">English</option>
          <option value="hi">Hindi · हिन्दी</option>
          {!["en", "hi"].includes(language) && (
            <option value={language}>{language} · legacy</option>
          )}
        </select>
      </label>
      <div className="grid gap-2" aria-label="Voice library">
        {voices
          .filter(([id]) => id.startsWith("h") === (language === "hi"))
          .map(([id, name, accent]) => (
            <div
              key={id}
              className={
                "flex items-center gap-2 rounded-xl border p-2 " +
                (id === voice ? "border-blue-500 bg-blue-500/5" : "")
              }
            >
              <button
                type="button"
                aria-label={(playing === id ? "Stop " : "Play ") + name}
                onClick={() => preview(id)}
                className="grid size-10 shrink-0 place-items-center rounded-full bg-blue-600 text-white"
              >
                {playing === id ? <Pause size={16} /> : <Play size={16} />}
              </button>
              <button
                type="button"
                aria-pressed={voice === id}
                onClick={() => setVoice(id)}
                className="flex flex-1 items-center justify-between text-left text-sm"
              >
                <span>
                  <b>{name}</b>
                  <span className="block text-xs text-muted-foreground">
                    {accent}
                  </span>
                </span>
                {voice === id && <Check size={18} className="text-blue-600" />}
              </button>
            </div>
          ))}
      </div>
      <label className={field}>
        Speaking speed · {pref.speed.toFixed(2)}×
        <input
          type="range"
          min=".8"
          max="1.2"
          step=".05"
          value={pref.speed}
          onChange={(e) => {
            const speed = Number(e.target.value);
            setPref({ ...pref, speed });
            if (audio.current) audio.current.playbackRate = speed;
          }}
        />
      </label>
      <details>
        <summary className="cursor-pointer text-sm">
          Try a custom sentence
        </summary>
        <div className="mt-3 space-y-2">
          <Input
            placeholder="Enter a sample sentence"
            maxLength={300}
            value={sample}
            onChange={(e) => setSample(e.target.value)}
          />
          <Button
            type="button"
            variant="outline"
            disabled={loading || !sample.trim()}
            onClick={() => preview(voice, true)}
          >
            {loading ? "Preparing…" : "Preview " + voiceName(voice)}
          </Button>
          <p className="text-xs text-muted-foreground">
            Custom speech uses voice credits when the engine is connected.
            Library samples are free.
          </p>
        </div>
      </details>
      {error && (
        <p role="alert" className="text-sm text-red-600">
          {error}
        </p>
      )}
    </div>
  );
}
export function CallRules({ pref, setPref }: Pick<Props, "pref" | "setPref">) {
  const [error, setError] = useState("");
  return (
    <div className="space-y-3">
      <label className={field}>
        Business knowledge
        <Textarea
          maxLength={6000}
          rows={4}
          placeholder="Hours, services, prices and policies"
          value={pref.knowledge}
          onChange={(e) => setPref({ ...pref, knowledge: e.target.value })}
        />
      </label>
      <label className="block text-xs text-muted-foreground">
        Import plain text or Markdown · up to 6,000 characters
        <input
          type="file"
          className="mt-2 block w-full file:mr-2 file:rounded-md file:bg-muted file:p-2"
          accept=".txt,.md"
          onChange={async (e) => {
            const f = e.target.files?.[0];
            if (!f) return;
            try {
              if (f.size > 24000 || !/[.](txt|md)$/i.test(f.name))
                throw Error();
              const t = await f.text();
              if (t.length > 6000) throw Error();
              setPref({ ...pref, knowledge: t });
              setError("");
            } catch {
              setError("Choose a .txt or .md file of up to 6,000 characters.");
            }
          }}
        />
      </label>
      {error && <small role="alert">{error}</small>}
      <details className="text-sm">
        <summary className="cursor-pointer font-medium">Turn taking</summary>
        <div className="mt-3 space-y-4">
          <label className="flex gap-2">
            <input
              type="checkbox"
              checked={pref.interrupt}
              onChange={(e) =>
                setPref({ ...pref, interrupt: e.target.checked })
              }
            />
            Allow callers to interrupt
          </label>
          <label className={field}>
            Wait after speech · {pref.silenceMs} ms
            <input
              type="range"
              min={350}
              max={1500}
              step={50}
              value={pref.silenceMs}
              onChange={(e) =>
                setPref({ ...pref, silenceMs: Number(e.target.value) })
              }
            />
          </label>
        </div>
      </details>
    </div>
  );
}
export function Builder({
  onCreate,
  busy,
  error,
}: {
  onCreate: (data: object) => void;
  busy: boolean;
  error: string;
}) {
  const [step, go] = useState(0),
    [name, setName] = useState(""),
    [pref, setPref] = useState(defaults),
    [voice, setVoice] = useState("af_heart"),
    [language, setLanguage] = useState("en"),
    [instructions, setInstructions] = useState(templates.Receptionist),
    [greeting, setGreeting] = useState<string | null>(null);
  const first =
    greeting ??
    (language === "hi"
      ? "नमस्ते! मैं आपकी क्या मदद कर सकती हूँ?"
      : "Hello" +
        (pref.business.trim()
          ? ", thanks for calling " + pref.business.trim()
          : "") +
        ". How can I help you today?");
  const can =
    step === 0
      ? !!name.trim()
      : step === 2
        ? !!instructions.trim() && !!first.trim()
        : true;
  return (
    <>
      <DialogHeader>
        <DialogTitle>
          {
            [
              "Create voice agent",
              "Choose a voice",
              "Shape the conversation",
              "Ready for a test call",
            ][step]
          }
        </DialogTitle>
        <DialogDescription>
          Step {step + 1} of 4 ·{" "}
          {["Identity", "Voice library", "Behaviour", "Review"][step]}
        </DialogDescription>
      </DialogHeader>
      <div className="flex gap-1">
        {[0, 1, 2, 3].map((i) => (
          <div
            key={i}
            className={
              "h-1 flex-1 rounded-full " +
              (i <= step ? "bg-blue-600" : "bg-muted")
            }
          />
        ))}
      </div>
      <div key={step} className="min-h-0 space-y-4 overflow-y-auto px-1 py-2">
        {step === 0 && (
          <>
            <label className={field}>
              Agent name
              <Input
                autoFocus
                value={name}
                onChange={(e) => setName(e.target.value)}
                maxLength={90}
                placeholder="Meera"
              />
            </label>
            <label className={field}>
              Business name
              <Input
                value={pref.business}
                maxLength={100}
                onChange={(e) => setPref({ ...pref, business: e.target.value })}
                placeholder="Bihari Kitchen"
              />
            </label>
            <label className={field}>
              What should this agent do?
              <select
                className={select}
                value={pref.purpose}
                onChange={(e) => {
                  setPref({ ...pref, purpose: e.target.value });
                  setInstructions(templates[e.target.value]);
                }}
              >
                {Object.keys(templates).map((t) => (
                  <option key={t}>{t}</option>
                ))}
              </select>
            </label>
          </>
        )}
        {step === 1 && (
          <VoicePicker
            {...{ voice, setVoice, language, setLanguage, pref, setPref }}
          />
        )}
        {step === 2 && (
          <>
            <label className={field}>
              First spoken greeting
              <Textarea
                maxLength={300}
                value={first}
                onChange={(e) => setGreeting(e.target.value)}
              />
            </label>
            <label className={field}>
              Instructions and tone
              <Textarea
                rows={4}
                value={instructions}
                maxLength={10000}
                onChange={(e) => setInstructions(e.target.value)}
              />
            </label>
            <CallRules {...{ pref, setPref }} />
          </>
        )}
        {step === 3 && (
          <div className="space-y-3 text-center break-words">
            <AudioLines className="mx-auto size-12 text-blue-600" />
            <h3 className="text-xl font-semibold">{name}</h3>
            <p>
              {pref.purpose} · {voiceName(voice)} · {pref.speed}×
            </p>
            <blockquote className="rounded-xl bg-muted p-4 text-sm">
              “{first}”
            </blockquote>
            <p className="text-sm text-muted-foreground">
              Save a private draft. Start the call in the studio when you’re
              ready to use your microphone.
            </p>
          </div>
        )}
      </div>
      {error && (
        <p role="alert" className="text-sm text-red-600">
          {error}
        </p>
      )}
      <div className="flex justify-between gap-2 border-t pt-4">
        <Button
          variant="ghost"
          disabled={busy || !step}
          onClick={() => go(step - 1)}
        >
          Back
        </Button>
        <Button
          disabled={!can || busy}
          onClick={() =>
            step < 3
              ? go(step + 1)
              : onCreate({
                  name: name.trim(),
                  instructions,
                  greeting: first,
                  voiceId: voice,
                  preferences: pref,
                  language,
                  interactionMode: "voice",
                })
          }
        >
          {busy
            ? "Saving…"
            : ["Choose voice", "Continue", "Review", "Create & open test call"][
                step
              ]}
        </Button>
      </div>
    </>
  );
}
export function AgentTestPanel({
  agentId,
  agentName,
  greeting,
  language,
  speed,
  dirty,
}: {
  agentId: string;
  agentName: string;
  greeting: string;
  language: string;
  speed: number;
  dirty: boolean;
}) {
  const [note, setNote] = useState(""),
    [level, setLevel] = useState(-1);
  const release = useRef<() => void>(() => {});
  useEffect(
    () => () => {
      release.current();
      window.speechSynthesis?.cancel();
    },
    [],
  );
  async function check() {
    release.current();
    let done = false;
    release.current = () => {
      done = true;
    };
    setNote("Allow microphone access");
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const off = () => stream.getTracks().forEach((t) => t.stop());
      if (done) {
        off();
        return;
      }
      release.current = off;
      const ctx = new AudioContext(),
        meter = ctx.createAnalyser();
      ctx.createMediaStreamSource(stream).connect(meter);
      const data = new Uint8Array(meter.fftSize);
      setNote("Speak for five seconds");
      let peak = 0;
      const timer = setInterval(() => {
        meter.getByteTimeDomainData(data);
        const v = Math.max(...data) - Math.min(...data);
        peak = Math.max(peak, v);
        setLevel(v);
      }, 80);
      const timeout = setTimeout(() => {
        release.current();
        setNote(
          peak > 4
            ? "Microphone detected sound"
            : "No sound detected. Check your microphone.",
        );
      }, 5000);
      release.current = () => {
        clearInterval(timer);
        clearTimeout(timeout);
        off();
        void ctx.close();
        setLevel(-1);
      };
    } catch {
      release.current();
      setNote("Check your microphone permission and try again.");
    }
  }
  return (
    <div className="space-y-4">
      <Script src="/widget.js" strategy="afterInteractive" />
      {dirty ? (
        <p className="rounded-xl border p-6 text-sm">
          Save your changes before starting a call.
        </p>
      ) : (
        React.createElement("vachaspati-call", {
          studio: "",
          "data-agent-id": agentId,
          "data-name": agentName,
          key: agentId + agentName,
        })
      )}
      <div className="space-y-3 rounded-xl border bg-card p-4">
        <h3 className="text-sm font-semibold">Device sound check</h3>
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" size="sm" onClick={check}>
            <Mic />
            Check mic
          </Button>
          <Button
            variant="outline"
            size="sm"
            disabled={!greeting}
            onClick={() => {
              if (!window.speechSynthesis) {
                setNote("Speech playback unavailable on this device.");
                return;
              }
              const u = new SpeechSynthesisUtterance(greeting);
              u.lang = language;
              u.rate = speed;
              u.onerror = () => setNote("No compatible device voice found.");
              speechSynthesis.cancel();
              speechSynthesis.speak(u);
            }}
          >
            <Play />
            Hear greeting
          </Button>
        </div>
        {level >= 0 && <meter className="w-full" max={160} value={level} />}
        <p role="status" className="text-xs text-muted-foreground">
          {note ||
            "Greeting playback uses your device’s voice. Microphone checks stay on this device."}
        </p>
      </div>
    </div>
  );
}
