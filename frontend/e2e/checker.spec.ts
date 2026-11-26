import { expect, test, type Page } from "@playwright/test";

type Account = { email: string; course: string; chapter: string };
const accounts: Account[] = JSON.parse(process.env["E2E_ACCOUNTS"] ?? "[]");

test.afterEach(async ({ page }) => {
  await expect(page.locator("body")).not.toContainText("**");
});

async function login(page: Page, index: number) {
  const account = accounts[index]!;
  const response = await page.request.post("/api/auth/login", {
    data: { email: account.email, password: "test-password-123" },
  });
  expect(response.ok()).toBeTruthy();
  const reset = await page.request.delete(
    `/api/courses/${account.course}/chapters/${account.chapter}/progress`,
    {
      headers: { "sec-fetch-site": "same-origin" },
    },
  );
  expect(reset.status()).toBe(204);
  await page.goto(`/courses/${account.course}/chapters/${account.chapter}`);
  await expect(page.getByText(/Du bist dran/)).toBeVisible({ timeout: 20_000 });
  await expect(page.getByPlaceholder("Schreib Célestin…")).toBeEnabled();
  await send(page, "start_section");
  await expect
    .poll(
      async () => {
        const response = await page.request.get(
          `/api/courses/${account.course}/chapters/${account.chapter}/seance`,
        );
        return (await response.json()).seance?.section_id;
      },
      { timeout: 20_000 },
    )
    .toBe("uebungen");
  await expect(page.getByPlaceholder("Schreib Célestin…")).toBeEnabled();
  return account;
}

async function send(page: Page, text: string) {
  await page.getByPlaceholder("Schreib Célestin…").fill(text);
  await page.getByRole("button", { name: "Senden" }).click();
}

async function answer(page: Page, value: string, verdict: string) {
  const field = page.getByLabel("Deine Antwort");
  await expect(field).toBeEnabled();
  await field.fill(value);
  const submission = page.waitForResponse(
    (response) =>
      response.url().endsWith("/api/answers") &&
      response.request().method() === "POST" &&
      response.request().postDataJSON()?.answer === value,
  );
  await page.getByRole("button", { name: "Antwort prüfen" }).click();
  expect((await submission).status()).toBe(200);
  await expect(page.getByText(verdict, { exact: true })).toBeVisible();
  await expect(page.getByPlaceholder("Schreib Célestin…")).toBeEnabled();
}

test("Zahlenurteile, Reload und Heft", async ({ page }) => {
  const account = await login(page, 0);
  const turn = page.waitForResponse((response) => response.url().endsWith("/api/chat"));
  await send(page, "langsame Aufgabe");
  const response = await turn;
  const field = page.getByLabel("Deine Antwort");
  await expect(field).toBeDisabled();
  await expect(field).toBeEnabled({ timeout: 15_000 });
  expect(await response.text()).toContain("event: turn.stored");
  await expect(page.getByText(/Ein Weg ist 2100 m/)).toBeVisible();
  expect(await page.locator("body").innerText()).not.toContain("**");
  await answer(page, "374", "Die Antwort stimmt nicht.");
  await expect(page.getByText("Grundlage: Lösung im Material.")).toBeVisible();
  await answer(page, "3740", "Prüfe die Einheit.");
  await expect(page.getByText("Grundlage: Lösung im Material.")).toBeVisible();
  await answer(page, "3740 m", "Stimmt mit der Lösung in deinem Material überein.");
  await answer(page, "3,74 km", "Stimmt mit der Lösung in deinem Material überein.");
  await page.reload();
  await expect(page.getByLabel("Deine Antwort")).toHaveValue("3,74 km");
  await expect(
    page
      .getByRole("article")
      .filter({ hasText: "Ein Weg ist 2100 m" })
      .getByText("Stimmt mit der Lösung in deinem Material überein."),
  ).toBeVisible();
  await page.goto(`/courses/${account.course}/chapters/${account.chapter}/notebook`);
  await expect(
    page
      .getByRole("article")
      .filter({ hasText: "Ein Weg ist 2100 m" })
      .getByText("Stimmt mit der Lösung in deinem Material überein."),
  ).toBeVisible();
  await expect(page.getByLabel("Deine Antwort")).toHaveCount(0);
  expect(await page.locator("body").innerText()).not.toContain("**");
});

test("Auswahl B und C ohne Farben", async ({ page }) => {
  await login(page, 1);
  await send(page, "Auswahl");
  const b = page.getByRole("button", { name: "B", exact: true });
  const c = page.getByRole("button", { name: "C", exact: true });
  await expect(b).toBeEnabled();
  await b.click();
  await expect(b).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByText("Stimmt mit der Lösung in deinem Material überein.")).toBeVisible();
  await expect(c).toBeEnabled();
  await c.click();
  await expect(c).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByText("Die Antwort stimmt nicht.")).toBeVisible();
  for (const option of [b, c])
    expect(await option.getAttribute("class")).not.toMatch(/success|destructive|green|red/);
  expect(await page.locator("body").innerText()).not.toContain("**");
});

test("Variante aus berechneter Lösung", async ({ page }) => {
  await login(page, 2);
  await send(page, "Variante");
  await answer(page, "6", "Die Antwort stimmt.");
  await expect(page.getByText("Grundlage: berechnete Lösung.")).toBeVisible();
});

test("Stopp markiert ungespeicherte Karte vor der nächsten Abgabe", async ({ page }) => {
  await login(page, 3);
  await send(page, "Aufgabe");
  await expect(page.getByLabel("Deine Antwort")).toBeEnabled();
  await send(page, "langsame Variante");
  await expect(page.getByLabel("Deine Antwort")).toBeDisabled();
  await page.getByRole("button", { name: "Antwort stoppen" }).click();
  await expect(page.getByText("Diese Aufgabe kann hier nicht mehr geprüft werden.")).toBeVisible();
  await page.getByRole("button", { name: "Aufgabe gesehen Weg" }).click();
  await answer(page, "3740 m", "Stimmt mit der Lösung in deinem Material überein.");
  await page.getByRole("button", { name: "Aufgabe gesehen Variante" }).click();
  await expect(page.getByText("Diese Aufgabe kann hier nicht mehr geprüft werden.")).toBeVisible();
  await expect(page.getByPlaceholder("Schreib Célestin…")).toBeEnabled();
  expect(await page.locator("body").innerText()).not.toContain("conversation_busy");
  await expect(page.locator("body")).not.toContainText(
    "Célestin antwortet dir in diesem Gespräch schon.",
  );
  await expect(page.locator('[role="alert"]')).toHaveCount(0);
  const account = accounts[3]!;
  const read = await page.request.get(
    `/api/courses/${account.course}/chapters/${account.chapter}/seance`,
  );
  const entries = (await read.json()).seance.entries;
  const card = entries.findIndex(
    (entry: { name?: string; arguments?: { card?: { title?: string } } }) =>
      entry.name === "display_board" && entry.arguments?.card?.title === "Variante",
  );
  const submission = entries.findIndex(
    (entry: { kind?: string; answer?: string }) =>
      entry.kind === "submission" && entry.answer === "3740 m",
  );
  expect(card).toBeGreaterThanOrEqual(0);
  expect(submission).toBeGreaterThan(card);
});

test("Alte Auswahlkarte bleibt neutral", async ({ page }) => {
  const account = await login(page, 4);
  await page.goto(`/courses/${account.course}/chapters/${account.chapter}/discussion`);
  await expect(page.getByRole("article").getByText("Alte Auswahl?")).toBeVisible();
  await expect(page.getByText("Diese Aufgabe kann hier nicht mehr geprüft werden.")).toBeVisible();
  await page.getByRole("button", { name: /B.*Zwei/ }).click();
  await expect(page.getByRole("button", { name: /B.*Zwei/ })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  expect(await page.getByRole("button", { name: /B.*Zwei/ }).getAttribute("class")).not.toMatch(
    /success|destructive|green|red/,
  );
  await expect(page.getByText("Altes Feedback")).toHaveCount(0);
});

test("Wiederholung bindet eine Materialaufgabe", async ({ page }) => {
  const account = await login(page, 5);
  await page.getByRole("link", { name: "Wiederholung" }).click();
  await page.getByRole("button", { name: "Wiederholung starten" }).click();
  await expect
    .poll(
      async () => {
        const response = await page.request.get(`/api/courses/${account.course}/revision`);
        return (await response.json()).revision?.entries?.length ?? 0;
      },
      { timeout: 20_000 },
    )
    .toBeGreaterThan(0);
  await page.reload();
  await expect(page.getByText(/Du bist dran/)).toBeVisible({ timeout: 20_000 });
  await send(page, "Aufgabe");
  await answer(page, "3740 m", "Stimmt mit der Lösung in deinem Material überein.");
  expect(await page.locator("body").innerText()).not.toContain("**");
});
