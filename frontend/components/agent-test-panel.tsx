"use client";

import * as React from "react";
import { useEffect, useRef, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import {
  AlertCircleIcon,
  MicIcon,
  RotateCcwIcon,
  SendIcon,
  SquareIcon,
  Volume2Icon,
  VolumeXIcon,
} from "lucide-react";
import { cn } from "cn";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupInput,
} from "@/components/ui/input-group";
import { Spinner } from "@/components/ui/spinner";

type ChatMessage = {
  id: string;
  role: "user" | "agent";
  text: string;
};

async function encodeWav16kMono(buffer: AudioBuffer): Promise<Blob> {
  const rate = 16000;
  const offline = new OfflineAudioContext(
    1,
    Math.max(1, Math.ceil(buffer.duration * rate)),
    rate,
  );
  const mono = offline.createBuffer(1, buffer.length, buffer.sampleRate);
  const target = mono.getChannelData(0);
  for (let i = 0; i < buffer.length; i++) {
    let sum = 0;
    for (let c = 0; c < buffer.numberOfChannels; c++) {
      sum += buffer.getChannelData(c)[i];
    }
    target[i] = sum / buffer.numberOfChannels;
  }
  const source = offline.createBufferSource();
  source.buffer = mono;
  source.connect(offline.destination);
  source.start();
  const rendered = await offline.startRendering();
  const samples = rendered.getChannelData(0);
  const view = new DataView(new ArrayBuffer(44 + samples.length * 2));
  const writeStr = (offset: number, s: string) => {
    for (let i = 0; i < s.length; i++) view.setUint8(offset + i, s.charCodeAt(i));
  };
  writeStr(0, "RIFF");
  view.setUint32(4, 36 + samples.length * 2, true);
  writeStr(8, "WAVE");
  writeStr(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, rate, true);
  view.setUint32(28, rate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeStr(36, "data");
  view.setUint32(40, samples.length * 2, true);
  for (let j = 0; j < samples.length; j++) {
    const v = Math.max(-1, Math.min(1, samples[j]));
    view.setInt16(44 + j * 2, Math.round(v * 32767), true);
  }
  return new Blob([view.buffer], { type: "audio/wav" });
}

export function AgentTestPanel({
  agentId,
  agentName,
  emoji,
  greeting,
  status,
  interactionMode,
}: {
  agentId: string;
  agentName: string;
  emoji: string;
  greeting: string;
  status: string;
  interactionMode: string;
}) {
  const [messages, setMessages] = useState<ChatMessage[]>(() =>
    greeting ? [{ id: "greeting", role: "agent", text: greeting }] : [],
  );
  const [input, setInput] = useState("");
  const [sessionToken, setSessionToken] = useState<string | undefined>();
  const [busy, setBusy] = useState(false);
  const [recording, setRecording] = useState(false);
  const [voiceEnabled, setVoiceEnabled] = useState(false);
  const [autoSpeak, setAutoSpeak] = useState(true);
  const [error, setError] = useState("");

  const scrollRef = useRef<HTMLDivElement>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);

  useEffect(() => {
    fetch(`/api/console/agents/${agentId}/test`, { cache: "no-store" })
      .then((r) => (r.ok ? r.json() : null))
      .then((d: { voiceReady?: boolean } | null) => {
        if (d) setVoiceEnabled(Boolean(d.voiceReady));
      })
      .catch(() => {});
  }, [agentId]);

  useEffect(() => {
    setMessages((prev) => {
      if (prev.length === 0 && greeting) {
        return [{ id: "greeting", role: "agent", text: greeting }];
      }
      if (prev.length === 1 && prev[0].id === "greeting") {
        return greeting ? [{ id: "greeting", role: "agent", text: greeting }] : [];
      }
      return prev;
    });
  }, [greeting]);

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [messages, busy]);

  function stopAudio() {
    if (audioRef.current) {
      audioRef.current.pause();
      audioRef.current = null;
    }
  }

  function resetConversation() {
    if (busy || recording) return;
    stopAudio();
    setSessionToken(undefined);
    setError("");
    setMessages(
      greeting ? [{ id: "greeting", role: "agent", text: greeting }] : [],
    );
  }

  async function playVoice(text: string) {
    if (!voiceEnabled || !text.trim()) return;
    stopAudio();
    try {
      const res = await fetch(`/api/console/agents/${agentId}/test`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: "speak", text }),
      });
      if (!res.ok) {
        const d = await res.json().catch(() => ({}));
        throw new Error(d.error || "Voice playback unavailable");
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const audio = new Audio(url);
      audioRef.current = audio;
      audio.onended = () => URL.revokeObjectURL(url);
      audio.onerror = () => URL.revokeObjectURL(url);
      await audio.play();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function sendMessage(textToSend: string, spokenInput = false) {
    const clean = textToSend.trim();
    if (!clean || busy) return;
    setError("");
    setBusy(true);
    stopAudio();
    setMessages((prev) => [
      ...prev,
      { id: "u-" + Date.now(), role: "user", text: clean },
    ]);

    try {
      const res = await fetch(`/api/console/agents/${agentId}/test`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: "chat", text: clean, sessionToken }),
      });
      const data = await res.json();
      if (!res.ok) {
        if (res.status === 401) setSessionToken(undefined);
        throw new Error(data.error || "Unable to get a response");
      }
      setSessionToken(data.sessionToken);
      setMessages((prev) => [
        ...prev,
        { id: "a-" + Date.now(), role: "agent", text: data.text },
      ]);
      if (
        (spokenInput || autoSpeak) &&
        voiceEnabled &&
        interactionMode !== "text"
      ) {
        void playVoice(data.text);
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function toggleMic() {
    if (recorderRef.current && recorderRef.current.state === "recording") {
      recorderRef.current.stop();
      return;
    }
    if (busy) return;
    setError("");
    if (typeof window !== "undefined" && !window.isSecureContext) {
      setError(
        "Voice recording requires HTTPS or http://localhost. You can continue testing via text here.",
      );
      return;
    }
    if (
      typeof navigator === "undefined" ||
      !navigator.mediaDevices?.getUserMedia ||
      typeof MediaRecorder === "undefined"
    ) {
      setError("Microphone recording is not supported in this browser.");
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;
      const recorder = new MediaRecorder(stream);
      recorderRef.current = recorder;
      const chunks: Blob[] = [];
      recorder.ondataavailable = (ev) => {
        if (ev.data.size > 0) chunks.push(ev.data);
      };
      recorder.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        streamRef.current = null;
        setRecording(false);
        setBusy(true);
        try {
          const blob = new Blob(chunks, { type: recorder.mimeType });
          const AudioCtx =
            window.AudioContext ||
            (window as unknown as { webkitAudioContext: typeof AudioContext })
              .webkitAudioContext;
          const ctx = new AudioCtx();
          const decoded = await ctx.decodeAudioData(await blob.arrayBuffer());
          const wav = await encodeWav16kMono(decoded);
          await ctx.close();
          const form = new FormData();
          form.append("file", wav, "test.wav");
          const res = await fetch(`/api/console/agents/${agentId}/test`, {
            method: "POST",
            body: form,
          });
          const data = await res.json();
          if (!res.ok) throw new Error(data.error || "Transcription failed");
          setBusy(false);
          await sendMessage(data.text, true);
        } catch (e) {
          setError((e as Error).message);
          setBusy(false);
        }
      };
      recorder.start();
      setRecording(true);
    } catch (e) {
      setError((e as Error).message || "Microphone access denied");
    }
  }

  const canUseVoice = voiceEnabled && interactionMode !== "text";

  return (
    <Card className="flex flex-col">
      <CardHeader className="flex flex-row items-center justify-between gap-2 border-b pb-4">
        <div className="flex items-center gap-3 min-w-0">
          <div className="flex size-10 shrink-0 items-center justify-center rounded-xl border bg-muted text-xl">
            {emoji || "🎙️"}
          </div>
          <div className="flex min-w-0 flex-col">
            <CardTitle className="truncate text-base">
              Test {agentName}
            </CardTitle>
            <CardDescription className="flex items-center gap-1.5 text-xs">
              <span>
                {status === "active"
                  ? "Live preview"
                  : "Pre-deploy sandbox"}
              </span>
              <Badge variant="secondary" className="text-[11px]">
                {status}
              </Badge>
            </CardDescription>
          </div>
        </div>

        <div className="flex items-center gap-1">
          {canUseVoice && (
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              aria-label={autoSpeak ? "Mute voice replies" : "Enable voice replies"}
              onClick={() => {
                setAutoSpeak((v) => !v);
                if (autoSpeak) stopAudio();
              }}
            >
              {autoSpeak ? <Volume2Icon /> : <VolumeXIcon />}
            </Button>
          )}
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            aria-label="Reset test conversation"
            disabled={busy || recording}
            onClick={resetConversation}
          >
            <RotateCcwIcon />
          </Button>
        </div>
      </CardHeader>

      <CardContent className="flex flex-col gap-3 pt-4">
        <div
          ref={scrollRef}
          className="flex h-80 flex-col gap-3 overflow-y-auto pr-1"
        >
          {messages.length === 0 && !busy && (
            <div className="m-auto flex max-w-xs flex-col items-center gap-1 text-center text-sm text-muted-foreground">
              <span>Send a message below to test your agent&apos;s behavior before deploying.</span>
            </div>
          )}

          <AnimatePresence initial={false}>
            {messages.map((m) => (
              <motion.div
                key={m.id}
                initial={{ opacity: 0, y: 4 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.16, ease: [0.16, 1, 0.3, 1] }}
                className={cn(
                  "flex flex-col gap-1",
                  m.role === "user" ? "items-end" : "items-start",
                )}
              >
                <div
                  className={cn(
                    "max-w-[85%] rounded-xl px-3.5 py-2.5 text-sm leading-relaxed whitespace-pre-wrap",
                    m.role === "user"
                      ? "bg-primary text-primary-foreground"
                      : "border bg-muted/50 text-foreground",
                  )}
                >
                  {m.text}
                </div>
                {m.role === "agent" && canUseVoice && (
                  <Button
                    type="button"
                    variant="ghost"
                    size="xs"
                    onClick={() => void playVoice(m.text)}
                  >
                    <Volume2Icon data-icon="inline-start" />
                    Listen
                  </Button>
                )}
              </motion.div>
            ))}
          </AnimatePresence>

          {busy && (
            <div className="flex items-center gap-2 self-start rounded-xl border bg-muted/50 px-3.5 py-2.5 text-sm text-muted-foreground">
              <Spinner />
              <span className="shimmer">
                {recording ? "Transcribing…" : "Thinking…"}
              </span>
            </div>
          )}
        </div>

        {error && (
          <Alert variant="destructive">
            <AlertCircleIcon />
            <AlertDescription>{error}</AlertDescription>
          </Alert>
        )}
      </CardContent>

      <CardFooter className="border-t pt-4">
        <form
          className="flex w-full items-center gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            const val = input;
            setInput("");
            void sendMessage(val, false);
          }}
        >
          <InputGroup>
            <InputGroupInput
              value={input}
              onChange={(e) => setInput(e.target.value)}
              disabled={busy || recording}
              placeholder={
                recording
                  ? "Listening… click stop to send"
                  : `Message ${agentName}…`
              }
            />
            {canUseVoice && (
              <InputGroupAddon align="inline-end">
                <InputGroupButton
                  size="icon-xs"
                  variant={recording ? "destructive" : "ghost"}
                  aria-label={recording ? "Stop recording" : "Speak message"}
                  disabled={busy}
                  onClick={() => void toggleMic()}
                >
                  {recording ? <SquareIcon /> : <MicIcon />}
                </InputGroupButton>
              </InputGroupAddon>
            )}
          </InputGroup>

          <Button
            type="submit"
            size="icon"
            disabled={busy || recording || !input.trim()}
            aria-label="Send test message"
          >
            <SendIcon />
          </Button>
        </form>
      </CardFooter>
    </Card>
  );
}
