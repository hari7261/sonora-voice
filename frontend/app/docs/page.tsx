import Link from "next/link";

export const metadata = { title: "Developer API Docs • Vāchaspati AI" };

export default function DocsPage() {
  return (
    <main className="mx-auto max-w-4xl px-6 py-12 space-y-10">
      <header className="space-y-2 border-b pb-6">
        <p className="text-xs font-semibold uppercase tracking-widest text-muted-foreground">
          Vāchaspati AI • API v1
        </p>
        <h1 className="text-3xl font-bold tracking-tight">Developer REST &amp; Real-Time Voice API</h1>
        <p className="text-muted-foreground">
          Authenticate server-to-server calls with scoped Bearer keys (<code>vch_...</code>).
          OpenAPI schema is served by the FastAPI control plane at <code>/api/openapi.json</code>.
        </p>
      </header>

      <section className="space-y-4">
        <h2 className="text-xl font-semibold">Endpoints</h2>
        <div className="overflow-x-auto rounded-lg border">
          <table className="w-full text-left text-sm">
            <thead className="bg-muted/50">
              <tr>
                <th className="px-4 py-2 font-medium">Method</th>
                <th className="px-4 py-2 font-medium">Path</th>
                <th className="px-4 py-2 font-medium">Scope / Auth</th>
              </tr>
            </thead>
            <tbody className="divide-y">
              <tr><td className="px-4 py-2 font-mono">GET / POST</td><td className="px-4 py-2 font-mono">/api/v1/agents</td><td className="px-4 py-2">agents:read / agents:write</td></tr>
              <tr><td className="px-4 py-2 font-mono">GET / PATCH / DELETE</td><td className="px-4 py-2 font-mono">/api/v1/agents/:id</td><td className="px-4 py-2">agents:read / agents:write</td></tr>
              <tr><td className="px-4 py-2 font-mono">POST</td><td className="px-4 py-2 font-mono">/api/v1/agents/:id/chat</td><td className="px-4 py-2">Approved origin</td></tr>
              <tr><td className="px-4 py-2 font-mono">POST</td><td className="px-4 py-2 font-mono">/api/v1/agents/:id/chat/stream</td><td className="px-4 py-2">Approved origin (SSE)</td></tr>
              <tr><td className="px-4 py-2 font-mono">POST</td><td className="px-4 py-2 font-mono">/api/v1/agents/:id/voice/session</td><td className="px-4 py-2">Approved origin / session (LiveKit)</td></tr>
              <tr><td className="px-4 py-2 font-mono">POST</td><td className="px-4 py-2 font-mono">/api/v1/audio/transcriptions</td><td className="px-4 py-2">audio:write (PCM16 WAV)</td></tr>
              <tr><td className="px-4 py-2 font-mono">POST</td><td className="px-4 py-2 font-mono">/api/v1/audio/speech</td><td className="px-4 py-2">audio:write</td></tr>
              <tr><td className="px-4 py-2 font-mono">GET</td><td className="px-4 py-2 font-mono">/api/v1/usage</td><td className="px-4 py-2">usage:read</td></tr>
            </tbody>
          </table>
        </div>
      </section>

      <section className="space-y-4">
        <h2 className="text-xl font-semibold">cURL</h2>
        <pre className="overflow-x-auto rounded-lg bg-zinc-950 p-4 text-xs text-zinc-100">{`curl -H "Authorization: Bearer $VACHASPATI_API_KEY" \\
  https://your-domain.example/api/v1/agents

curl -X POST https://your-domain.example/api/v1/audio/speech \\
  -H "Authorization: Bearer $VACHASPATI_API_KEY" \\
  -H "Content-Type: application/json" \\
  -d '{"text":"Namaste, how can I help you today?","voice":"default","language":"en"}' \\
  --output reply.wav`}</pre>
      </section>

      <section className="space-y-4">
        <h2 className="text-xl font-semibold">Python</h2>
        <pre className="overflow-x-auto rounded-lg bg-zinc-950 p-4 text-xs text-zinc-100">{`import os, httpx

key = os.environ["VACHASPATI_API_KEY"]
headers = {"Authorization": f"Bearer {key}"}

with httpx.Client(base_url="https://your-domain.example") as client:
    agents = client.get("/api/v1/agents", headers=headers).json()
    print(agents)
    usage = client.get("/api/v1/usage", headers=headers).json()
    print(usage["balance"])`}</pre>
      </section>

      <section className="space-y-4">
        <h2 className="text-xl font-semibold">JavaScript / Embeddable Widget</h2>
        <pre className="overflow-x-auto rounded-lg bg-zinc-950 p-4 text-xs text-zinc-100">{`<!-- Embed widget on an approved domain configured in your dashboard -->
<script src="https://your-domain.example/widget.js" data-agent-id="YOUR_AGENT_UUID" async></script>

// Server-side API call
const res = await fetch("https://your-domain.example/api/v1/agents", {
  headers: { Authorization: \`Bearer \${process.env.VACHASPATI_API_KEY}\` },
});
const { data } = await res.json();`}</pre>
      </section>

      <footer className="border-t pt-6 text-sm text-muted-foreground">
        <Link href="/dashboard/keys" className="underline">Manage API Keys</Link> ·{" "}
        <Link href="/dashboard" className="underline">Back to Dashboard</Link>
      </footer>
    </main>
  );
}
