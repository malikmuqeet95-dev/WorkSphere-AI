import { test, expect } from "@playwright/test";
import { randomUUID } from "node:crypto";
const api = process.env.WS_TEST_API ?? "http://localhost:8000/api/v1";
test("Workspace productivity and role administration", async ({
  page,
  request,
  baseURL,
}) => {
  test.skip(process.env.WORKSPHERE_E2E !== "1", "Synthetic local QA only");
  for (const url of [baseURL!, api])
    expect(["localhost", "127.0.0.1"]).toContain(new URL(url).hostname);
  const email = randomUUID() + "@example.org",
    password = randomUUID();
  const signup = await request.post(api + "/auth/register", {
    headers: { Origin: baseURL!, "X-CSRF-Protection": "1" },
    data: { email, password, full_name: "QA Owner" },
  });
  expect(signup.status()).toBe(201);
  await page.goto("/login");
  await page.getByLabel("Email address").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByText("No workspaces yet")).toBeVisible();
  await page.getByRole("link", { name: "+ Create workspace" }).click();
  await page.getByLabel("Workspace name").fill("Operations");
  await page.getByRole("button", { name: "Create workspace", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Operations" })).toBeVisible();
  await page.getByLabel("Switch color theme").click();
  await expect(page.getByLabel("Switch color theme")).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await page.getByLabel("Toggle sidebar").click();
  await page.getByLabel("Toggle sidebar").click();
  await page.getByRole("link", { name: "Members", exact: true }).click();
  await page.getByLabel("Email address").fill(randomUUID() + "@example.org");
  await page.getByRole("button", { name: "Create invitation" }).click();
  await expect(page.getByText(/No email was sent/)).toBeVisible();
  await page.getByRole("button", { name: "Revoke" }).click();
  await expect(page.getByRole("button", { name: "Revoke" })).toHaveCount(0);
  await page.getByLabel("Global search").click();
  await page.getByLabel("Search titles").fill("Operations");
  await page
    .getByRole("dialog")
    .getByRole("link", { name: "Operations", exact: true })
    .click();
  await page
    .getByRole("link", { name: "Workspace settings", exact: true })
    .last()
    .click();
  await page.getByLabel("Description", { exact: true }).fill("Travel and logistics");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Changes saved")).toBeVisible();
  const nav = page.getByRole("navigation", { name: "Main navigation" });
  await nav.getByRole("link", { name: "Automation studio", exact: true }).click();
  await page.getByRole("button", { name: "Validate & preview" }).click();
  await expect(page.getByText(/Preview only/)).toBeVisible();
  await page.getByRole("button", { name: "Save draft" }).click();
  await page.getByRole("button", { name: "Approve & publish" }).click();
  await page.getByRole("button", { name: "Start run" }).click();
  await expect(
    page.getByRole("heading", { name: "IT support request · PENDING" }),
  ).toBeVisible();
  page.once("dialog", (dialog) => dialog.accept());
  await page.getByRole("button", { name: "Approve & execute" }).click();
  await expect(page.getByText(/Receipt ·/)).toBeVisible();
  await page.getByRole("button", { name: "Notifications", exact: true }).last().click();
  await expect(
    page.getByRole("heading", { name: "Notification center" }),
  ).toBeVisible();
  await nav.getByRole("link", { name: "Connectors", exact: true }).click();
  await expect(page.getByText("No connected sources.")).toBeVisible();
  await page
    .getByRole("combobox", { name: "Provider", exact: true })
    .selectOption("notion");
  await expect(page.getByLabel("Notion page ID")).toBeVisible();
  await nav.getByRole("link", { name: "Documents", exact: true }).click();
  for (const [name, value] of [
    ["north.txt", "30"],
    ["south.txt", "60"],
  ]) {
    await page.locator("#ws-upload").setInputFiles({
      name,
      mimeType: "text/plain",
      buffer: Buffer.from("Notice period: " + value + " days"),
    });
    await page.getByRole("button", { name: "Upload document", exact: true }).click();
    await expect(
      page.getByText("Uploaded " + name + ".", { exact: false }),
    ).toBeVisible();
  }
  await expect(page.getByText("Ready", { exact: true })).toHaveCount(2, {
    timeout: 120000,
  });
  await nav.getByRole("link", { name: "Search & compare", exact: true }).click();
  await page.getByLabel("Search indexed text").fill("notice period");
  await page.getByRole("button", { name: "Find passages" }).click();
  await expect(page.getByRole("link", { name: "north.txt" })).toBeVisible();
  await page
    .getByRole("combobox", { name: "Source A", exact: true })
    .selectOption({ index: 1 });
  await page
    .getByRole("combobox", { name: "Source B", exact: true })
    .selectOption({ index: 2 });
  await expect(page.getByText(/possible conflicts · 1/i)).toBeVisible();
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export PDF" }).click();
  expect((await download).suggestedFilename()).toBe("comparison.pdf");
  await page
    .getByRole("navigation", { name: "Main navigation" })
    .getByRole("link", { name: "Analytics", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "Generation", exact: true }),
  ).toBeVisible();
  await expect(page.getByText("Recall@5")).toBeVisible();
});
