import { NextRequest } from "next/server";
import {
  accountAgent,
  apiError,
  readJson,
  safeOrigin,
  userWorkspace,
  validUuid,
} from "@/lib/server/platform";
import { agentChat } from "@/lib/server/agent-runtime";
import {
  QuotaError,
  finishUsage,
  reserveCredits,
} from "@/lib/server/credits";
import {
  synthesizeSpeech,
  transcribeAudio,
} from "@/lib/server/inference";
import { inspectWav } from "@/lib/server/wav";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

type Params = { params: Promise<{ id: string }> };

export async function GET(req: NextRequest, { params }: Params) {
  const { id } = await params;
  if (!validUuid(id)) return apiError("Invalid agent ID", 400);
  const who = await userWorkspace(req);
  if (!who) return apiError("Unauthorized", 401);
  const agent = await accountAgent(who.account_id, id);
  if (!agent) return apiError("Agent not found", 404);
  return Response.json({
    openrouterReady: !!process.env.OPENROUTER_API_KEY,
    voiceReady:
      !!process.env.SHERPA_INFERENCE_URL && !!process.env.SHERPA_WORKER_SECRET,
  });
}

export async function POST(req: NextRequest, { params }: Params) {
  if (!safeOrigin(req)) return apiError("Disallowed origin", 403);
  const { id } = await params;
  if (!validUuid(id)) return apiError("Invalid agent ID", 400);

  const who = await userWorkspace(req, [
    "owner",
    "admin",
    "developer",
    "viewer",
  ]);
  if (!who) return apiError("Unauthorized", 401);
  const agent = await accountAgent(who.account_id, id);
  if (!agent) return apiError("Agent not found", 404);

  const contentType = req.headers.get("content-type") || "";

  if (contentType.includes("multipart/form-data")) {
    try {
      const form = await req.formData();
      const file = form.get("file");
      if (!(file instanceof File)) return apiError("Audio file required", 400);
      if (file.size === 0 || file.size > 10 * 1024 * 1024) {
        return apiError("Audio must be between 1 byte and 10 MB", 413);
      }
      const bytes = await file.arrayBuffer();
      const wav = inspectWav(new Uint8Array(bytes));
      if (wav.seconds > 120) {
        return apiError("Maximum audio duration is 120 seconds", 400);
      }
      const units = Math.max(1, Math.ceil(wav.seconds / 10));
      const reserved = await reserveCredits(who.account_id, "stt", units);
      try {
        const out = await transcribeAudio(
          bytes,
          "audio/wav",
          agent.language_code || "en",
        );
        await finishUsage(
          who.account_id,
          reserved.requestId,
          "stt",
          units,
          reserved.credits,
          200,
        );
        return Response.json({ text: out.text });
      } catch (err) {
        await finishUsage(
          who.account_id,
          reserved.requestId,
          "stt",
          units,
          reserved.credits,
          503,
        );
        throw err;
      }
    } catch (e: unknown) {
      if (e instanceof QuotaError) return apiError(e.reason, e.status);
      if (e instanceof Error && e.message.startsWith("WAV_")) {
        return apiError("Audio must be PCM16 WAV format", 400);
      }
      if (e instanceof Error && e.message === "INFERENCE_HTTP_422") {
        return apiError("No speech detected. Please speak clearly and try again.", 422);
      }
      if (e instanceof Error && e.message === "INFERENCE_HTTP_400") {
        return apiError("Recording must be at least 0.1 seconds long.", 400);
      }
      return apiError("Speech transcription worker is unavailable", 503);
    }
  }

  const data = await readJson(req, 8000);
  if (!data) return apiError("Invalid request", 400);
  const action = typeof data.action === "string" ? data.action : "chat";

  if (action === "speak") {
    const text = typeof data.text === "string" ? data.text.trim() : "";
    if (!text || text.length > 1500) {
      return apiError("Text must be 1–1500 characters", 400);
    }
    try {
      const units = Math.max(1, Math.ceil(text.length / 100));
      const reserved = await reserveCredits(who.account_id, "tts", units);
      try {
        const audio = await synthesizeSpeech(
          text,
          agent.voice_id || "default",
          agent.language_code || "en",
        );
        await finishUsage(
          who.account_id,
          reserved.requestId,
          "tts",
          units,
          reserved.credits,
          200,
        );
        return new Response(Buffer.from(audio), {
          status: 200,
          headers: {
            "Content-Type": "audio/wav",
            "Cache-Control": "no-store",
          },
        });
      } catch (err) {
        await finishUsage(
          who.account_id,
          reserved.requestId,
          "tts",
          units,
          reserved.credits,
          503,
        );
        throw err;
      }
    } catch (e: unknown) {
      if (e instanceof QuotaError) return apiError(e.reason, e.status);
      return apiError("Speech synthesis worker is unavailable", 503);
    }
  }

  const text = typeof data.text === "string" ? data.text.trim() : "";
  const sessionToken =
    typeof data.sessionToken === "string" ? data.sessionToken : undefined;
  if (!text || text.length > 3000) {
    return apiError("Message must be 1–3000 characters", 400);
  }
  try {
    const reply = await agentChat(agent, text, sessionToken);
    return Response.json(reply, { headers: { "Cache-Control": "no-store" } });
  } catch (e: unknown) {
    if (e instanceof QuotaError) return apiError(e.reason, e.status);
    if (e instanceof Error && e.message === "INVALID_SESSION") {
      return apiError("Test session expired. Resetting conversation.", 401);
    }
    return apiError("AI model provider is temporarily unavailable", 503);
  }
}
