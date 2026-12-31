import {
  test,
  expect,
  request,
  type APIRequestContext,
  type APIResponse,
  type Page,
} from "@playwright/test";
import { randomUUID } from "node:crypto";

const api = process.env.WS_TEST_API ?? "http://127.0.0.1:8000/api/v1";
const browserHeaders = {
  Origin: process.env.WS_TEST_ORIGIN ?? "http://localhost:3000",
  "X-CSRF-Protection": "1",
};

function requireRateWindow(response: APIResponse, operation: string) {
  if (response.status() !== 429) return;
  const seconds = response.headers()["retry-after"];
  const wait =
    seconds && /^[0-9]{1,5}$/.test(seconds)
      ? `Wait at least ${seconds} seconds (Retry-After)`
      : "Wait for the configured rate-limit window to expire";
  throw new Error(
    `${operation}: HTTP 429. ${wait} before rerunning the test. Do not reset Redis or disable rate limits.`,
  );
}

async function createIdentity(client: APIRequestContext) {
  const credentials = {
    email: `phase12-${randomUUID()}@example.com`,
    password: `Test-${randomUUID()}!`,
  };
  const registered = await client.post(api + "/auth/register", {
    headers: browserHeaders,
    data: { ...credentials, full_name: "Synthetic QA account" },
  });
  requireRateWindow(registered, "Synthetic registration");
  expect(registered.status(), "synthetic registration").toBe(201);
  const login = await client.post(api + "/auth/login", {
    headers: browserHeaders,
    data: credentials,
  });
  requireRateWindow(login, "Synthetic login");
  expect(login.status(), "synthetic login").toBe(200);
  const token = (await login.json()).access_token as string;
  return { credentials, headers: { Authorization: "Bearer " + token } };
}

async function workspace(
  client: APIRequestContext,
  headers: Record<string, string>,
  name: string,
) {
  const res = await client.post(api + "/workspaces", {
    headers,
    data: { name, description: "Local synthetic Phase 12 verification only" },
  });
  expect(res.status()).toBe(201);
  return (await res.json()).id as string;
}

async function loginPage(page: Page, credentials: { email: string; password: string }) {
  await page.goto("/login");
  await page.getByLabel("Email address").fill(credentials.email);
  await page.getByLabel("Password", { exact: true }).fill(credentials.password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page).toHaveURL(/\/dashboard|\/workspaces/, { timeout: 30_000 });
}

test("local release: authentication, document lifecycle, tenant isolation, search, approval and history", async ({
  browser,
  page,
}) => {
  const a = await request.newContext();
  const b = await request.newContext();
  const other = await browser.newContext();
  try {
    const owner = await createIdentity(a);
    const outsider = await createIdentity(b);
    const wid = await workspace(
      a,
      owner.headers,
      "Phase12 Owner " + randomUUID().slice(0, 8),
    );
    const foreign = await workspace(
      b,
      outsider.headers,
      "Phase12 Other " + randomUUID().slice(0, 8),
    );
    const base = api + "/workspaces/" + wid;
    const tokenText = "Synthetic QA policy: Team lunch is Friday.";
    await test.step("Bearer and browser-origin defenses", async () => {
      expect((await a.get(base)).status()).toBe(401);
      expect(
        (await a.get(base, { headers: { Authorization: "Bearer invalid" } })).status(),
      ).toBe(401);
      const csrf = await a.post(api + "/auth/refresh", {
        headers: { Origin: "https://invalid.example" },
      });
      expect(csrf.status()).toBe(403);
      const ok = await a.get(base, { headers: owner.headers });
      expect(ok.status()).toBe(200);
      expect(ok.headers()["cache-control"]).toBe("no-store");
      expect(ok.headers()["x-content-type-options"]).toBe("nosniff");
    });
    let did = "";
    await test.step("Synthetic ingestion and owner download", async () => {
      const uploaded = await a.post(base + "/documents", {
        headers: owner.headers,
        multipart: {
          file: {
            name: "phase12-policy.txt",
            mimeType: "text/plain",
            buffer: Buffer.from(tokenText),
          },
        },
      });
      expect(uploaded.status()).toBe(202);
      did = (await uploaded.json()).document_id;
      await expect
        .poll(
          async () => {
            const response = await a.get(base + "/documents/" + did, {
              headers: owner.headers,
            });
            return response.status() === 200
              ? (await response.json()).status
              : "HTTP " + response.status();
          },
          { timeout: 180_000, intervals: [3000, 5000] },
        )
        .toBe("READY");
      const download = await a.get(base + "/documents/" + did + "/download", {
        headers: owner.headers,
      });
      expect(download.status()).toBe(200);
      expect(await download.text()).toBe(tokenText);
    });
    await test.step("Search, protected routes and mismatched nested document", async () => {
      const search = { query: "Which day is team lunch?", mode: "hybrid", limit: 5 };
      const own = await a.post(base + "/search", {
        headers: owner.headers,
        data: search,
      });
      expect(own.status()).toBe(200);
      expect(
        (await own.json()).items.some(
          (x: { document_id: string }) => x.document_id === did,
        ),
      ).toBe(true);
      for (const endpoint of [
        "",
        "/documents",
        "/documents/" + did,
        "/documents/" + did + "/download",
        "/conversations",
        "/agent-runs",
        "/requests",
        "/usage/summary",
        "/members",
      ]) {
        const result = await b.get(base + endpoint, { headers: outsider.headers });
        expect(
          result.status(),
          "Outsider must be denied: " + endpoint.replace(did, "{did}"),
        ).toBe(404);
      }
      const denied = await b.post(base + "/search", {
        headers: outsider.headers,
        data: search,
      });
      expect(denied.status()).toBe(404);
      const wrongParent = await b.get(
        api + "/workspaces/" + foreign + "/documents/" + did,
        { headers: outsider.headers },
      );
      expect(wrongParent.status()).toBe(404);
    });
    await test.step("Owner browser renders documents and chat", async () => {
      await loginPage(page, owner.credentials);
      await page.goto("/workspaces/" + wid + "/documents");
      await expect(
        page.getByText("phase12-policy.txt", { exact: true }).first(),
      ).toBeVisible();
      await page.goto("/workspaces/" + wid + "/chat");
      await expect(page.getByRole("button", { name: /new/i }).first()).toBeVisible();
    });
    await test.step("Explicit approval, rejection and persisted audit history", async () => {
      await page.goto("/workspaces/" + wid + "/workflows");
      const prepare = async (title: string) => {
        await page.getByLabel("Task").selectOption({ label: "Internal request" });
        await page.getByLabel("Title", { exact: true }).fill(title);
        await page
          .getByLabel("Description", { exact: true })
          .fill("Only a synthetic release test request.");
        await page.getByRole("button", { name: "Prepare for approval" }).click();
        await expect(page.getByRole("button", { name: "Review decision" })).toBeVisible(
          { timeout: 60_000 },
        );
        await page.getByRole("button", { name: "Review decision" }).click();
      };
      await prepare("Synthetic approve");
      await page.getByRole("button", { name: "Approve and create" }).click();
      await expect(page.getByText(/Internal request created\. Reference:/)).toBeVisible(
        { timeout: 60_000 },
      );
      await page.goto("/workspaces/" + wid + "/workflows");
      await prepare("Synthetic reject");
      await page.getByRole("button", { name: "Reject", exact: true }).click();
      await expect(
        page.getByText("Internal request — rejected", { exact: true }),
      ).toBeVisible({ timeout: 60_000 });
      const requests = await a.get(base + "/requests", { headers: owner.headers });
      expect(requests.status()).toBe(200);
      const rows = (await requests.json()).items;
      expect(
        rows.filter((x: { title: string }) => x.title === "Synthetic approve"),
      ).toHaveLength(1);
      expect(rows.some((x: { title: string }) => x.title === "Synthetic reject")).toBe(
        false,
      );
      await page.reload();
      await expect(
        page.getByRole("heading", { name: "Execution history" }),
      ).toBeVisible();
      const completed = page
        .getByRole("button")
        .filter({ hasText: "COMPLETED" })
        .first();
      await completed.click();
      await expect(
        page.getByText("AGENT INTERNAL REQUEST CREATED", { exact: false }),
      ).toBeVisible();
    });
    await test.step("Independent browser session cannot read owner data", async () => {
      const visitor = await other.newPage();
      await loginPage(visitor, outsider.credentials);
      await visitor.goto("/workspaces/" + wid + "/documents");
      // Wait for protected view to finish rather than just testing initial emptiness.
      await expect(
        visitor
          .getByText(/not found|could not|unavailable|access denied|not authorized/i)
          .first(),
      ).toBeVisible({ timeout: 30_000 });
      await expect(
        visitor.getByText("phase12-policy.txt", { exact: true }),
      ).toHaveCount(0);
    });
    console.log(
      "[PASS] Synthetic local E2E scenarios passed; no cloud inference requested.",
    );
  } finally {
    await other.close();
    await a.dispose();
    await b.dispose();
  }
});
