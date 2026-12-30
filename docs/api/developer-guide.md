# Developer API Guide — Vāchaspati AI v2

## Authentication
- **Server-to-server Developer API (`/api/v1/*`):** `Authorization: Bearer vch_...` scoped API key.
  - Scopes: `agents:read`, `agents:write`, `audio:write`, `usage:read`.
- **Embeddable Widget (`/api/v1/agents/{id}/*`):** Public agent UUID + approved domain `Origin` header + short-lived session tokens.
- **Dashboard & Console (`/api/console/*`, `/api/billing/*`, `/api/support/*`):** `HttpOnly`, `SameSite=Strict` session cookie (`vachaspati_session`) + `Origin` CSRF validation.
- **Super Admin (`/api/admin/*`):** Separate MFA-verified cookie (`vachaspati_admin_session`).
- **OpenAPI Schema:** Available live at `/api/openapi.json` (interactive Swagger UI at `/api/docs` outside production).

## Quick Examples

### cURL
```bash
# List agents
curl -H "Authorization: Bearer $VACHASPATI_API_KEY" http://localhost:8000/api/v1/agents

# Transcribe PCM16 WAV (0.1–120s, max 10 MB)
curl -X POST http://localhost:8000/api/v1/audio/transcriptions \
  -H "Authorization: Bearer $VACHASPATI_API_KEY" \
  -F "file=@sample.wav" -F "language=en"

# Synthesize speech
curl -X POST http://localhost:8000/api/v1/audio/speech \
  -H "Authorization: Bearer $VACHASPATI_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"text":"Hello from Vachaspati AI","voice":"default","language":"en"}' \
  --output reply.wav
```

### Python (`httpx`)
```python
import os, httpx

headers = {"Authorization": f"Bearer {os.environ['VACHASPATI_API_KEY']}"}
with httpx.Client(base_url="http://localhost:8000") as client:
    print(client.get("/api/v1/agents", headers=headers).json())
    print(client.get("/api/v1/usage", headers=headers).json())
```

### JavaScript (`fetch`)
```javascript
const res = await fetch("http://localhost:8000/api/v1/agents", {
  headers: { Authorization: `Bearer ${process.env.VACHASPATI_API_KEY}` },
});
console.log(await res.json());
```

### Real-Time Voice Session Minting
```bash
curl -X POST http://localhost:8000/api/v1/agents/$AGENT_ID/voice/session \
  -H "Origin: https://your-approved-domain.example" \
  -H "Content-Type: application/json" \
  -d '{"participantName":"Customer"}'
```
Returns `{ sessionId, roomName, livekitUrl, token, conversationId, sessionToken, maxDurationSeconds }`.
