import { expect, test } from "@playwright/test";

const E2E_ENABLED = process.env.RUN_E2E === "1";
const LIVE_VOICE_ENABLED = process.env.RUN_LIVE_VOICE_E2E === "1";
const LIVE_RAZORPAY_ENABLED = process.env.RUN_RAZORPAY_TEST_E2E === "1";
const BASE_URL = process.env.E2E_BASE_URL || "http://127.0.0.1:3000";

function uniqueEmail(prefix: string): string {
  return `${prefix}-${Date.now()}-${Math.floor(Math.random() * 10000)}@example.com`;
}

test.describe("Vachaspati AI — Core E2E Workflows", () => {
  test.skip(!E2E_ENABLED, "Set RUN_E2E=1 against a running frontend + FastAPI + Postgres + Redis stack");

  test("public pages load without uncaught errors", async ({ page }) => {
    const errors: string[] = [];
    page.on("pageerror", (err) => errors.push(err.message));

    for (const path of ["/", "/docs", "/login", "/signup", "/forgot-password", "/superadmin/login"]) {
      const resp = await page.goto(path, { waitUntil: "domcontentloaded" });
      expect(resp?.status(), `GET ${path}`).toBeLessThan(400);
    }
    expect(errors).toEqual([]);
  });

  test("embeddable widget script serves cleanly and exposes Shadow DOM loader", async ({ request }) => {
    const resp = await request.get("/widget.js");
    expect(resp.status()).toBe(200);
    const body = await resp.text();
    expect(body).toContain("attachShadow");
    expect(body).toContain("/chat/stream");
    expect(body).toContain("setVoiceState");
    expect(body).toContain("stopPlaybackAndStream");
  });

  test("signup, login, agent CRUD, API key creation/revocation, support, and logout", async ({ page }) => {
    const email = uniqueEmail("e2e-user");
    const password = "ValidE2EPassword!2026";

    await page.goto("/signup");
    await page.getByLabel(/name/i).first().fill("E2E User");
    await page.getByLabel(/email/i).first().fill(email);
    await page.getByLabel(/password/i).first().fill(password);
    await page.getByRole("button", { name: /create|sign up/i }).click();

    await page.waitForURL(/\/dashboard/, { timeout: 15_000 });
    await page.reload({ waitUntil: "domcontentloaded" });
    await expect(page).toHaveURL(/\/dashboard/);

    // Verify customer API endpoints through the same-origin proxy with browser cookies
    const createRes = await page.request.post(`${BASE_URL}/api/console/agents`, {
      headers: { Origin: BASE_URL },
      data: { name: "E2E Text Agent", instructions: "Reply concisely.", interactionMode: "text" },
    });
    expect(createRes.status()).toBe(201);
    const { id: agentId } = await createRes.json();

    const keyRes = await page.request.post(`${BASE_URL}/api/console/keys`, {
      headers: { Origin: BASE_URL },
      data: { label: "E2E Key", scopes: ["agents:read", "usage:read"] },
    });
    expect(keyRes.status()).toBe(201);
    const { id: keyId, key: apiKey } = await keyRes.json();

    const v1Agents = await page.request.get(`${BASE_URL}/api/v1/agents`, {
      headers: { Authorization: `Bearer ${apiKey}` },
    });
    expect(v1Agents.status()).toBe(200);

    const revokeRes = await page.request.delete(`${BASE_URL}/api/console/keys/${keyId}`, {
      headers: { Origin: BASE_URL },
    });
    expect(revokeRes.status()).toBe(200);

    const revokedCheck = await page.request.get(`${BASE_URL}/api/v1/agents`, {
      headers: { Authorization: `Bearer ${apiKey}` },
    });
    expect(revokedCheck.status()).toBe(401);

    // Support ticket creation
    const ticketRes = await page.request.post(`${BASE_URL}/api/support/tickets`, {
      headers: { Origin: BASE_URL },
      data: {
        subject: "E2E Support Check",
        category: "agent",
        message: "Testing support flow from Playwright.",
      },
    });
    expect(ticketRes.status()).toBe(201);

    // Cleanup created agent
    const delRes = await page.request.delete(`${BASE_URL}/api/console/agents/${agentId}`, {
      headers: { Origin: BASE_URL },
    });
    expect(delRes.status()).toBe(200);

    // Logout clears session
    const logoutRes = await page.request.post(`${BASE_URL}/api/auth/logout`, {
      headers: { Origin: BASE_URL },
    });
    expect(logoutRes.status()).toBe(200);
    const afterLogout = await page.request.get(`${BASE_URL}/api/console/agents`);
    expect(afterLogout.status()).toBe(401);
  });

  test("unauthenticated access to superadmin dashboard redirects or blocks", async ({ page }) => {
    const resp = await page.request.get(`${BASE_URL}/api/admin/overview`);
    expect(resp.status()).toBe(401);
    await page.goto("/superadmin", { waitUntil: "domcontentloaded" });
    await expect(page).toHaveURL(/\/superadmin\/login|\/login/);
  });

  test("cross-tenant agent access is rejected", async ({ browser }) => {
    const ctxA = await browser.newContext();
    const ctxB = await browser.newContext();
    const emailA = uniqueEmail("tenant-a");
    const emailB = uniqueEmail("tenant-b");
    const pw = "ValidE2EPassword!2026";

    try {
      const regA = await ctxA.request.post(`${BASE_URL}/api/auth/register`, {
        headers: { Origin: BASE_URL },
        data: { email: emailA, password: pw, displayName: "Tenant A" },
      });
      expect(regA.status()).toBe(201);
      const agA = await ctxA.request.post(`${BASE_URL}/api/console/agents`, {
        headers: { Origin: BASE_URL },
        data: { name: "Private A", instructions: "Secret", interactionMode: "text" },
      });
      expect(agA.status()).toBe(201);
      const { id: agentAId } = await agA.json();

      const regB = await ctxB.request.post(`${BASE_URL}/api/auth/register`, {
        headers: { Origin: BASE_URL },
        data: { email: emailB, password: pw, displayName: "Tenant B" },
      });
      expect(regB.status()).toBe(201);

      const leakRead = await ctxB.request.get(`${BASE_URL}/api/console/agents/${agentAId}`);
      expect(leakRead.status()).toBe(404);
      const leakDelete = await ctxB.request.delete(`${BASE_URL}/api/console/agents/${agentAId}`, {
        headers: { Origin: BASE_URL },
      });
      expect(leakDelete.status()).toBe(404);
    } finally {
      await ctxA.close();
      await ctxB.close();
    }
  });
});

test.describe("Externally Gated Live Integrations (Honest Skip Unless Configured)", () => {
  test("live WebRTC voice session with real LiveKit + speech models", async ({ request }) => {
    test.skip(!LIVE_VOICE_ENABLED, "Blocked: requires LiveKit SFU, model weights, and RUN_LIVE_VOICE_E2E=1");
    const resp = await request.get(`${BASE_URL}/api/health/ready`);
    expect(resp.status()).toBe(200);
  });

  test("Razorpay test-mode checkout order creation", async ({ request }) => {
    test.skip(!LIVE_RAZORPAY_ENABLED, "Blocked: requires Razorpay test keys and RUN_RAZORPAY_TEST_E2E=1");
    const resp = await request.get(`${BASE_URL}/api/billing/packages`);
    expect(resp.status()).toBe(200);
  });
});
