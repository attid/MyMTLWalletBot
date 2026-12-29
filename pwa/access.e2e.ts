import { expect, test, type Page } from "@playwright/test";

const origin = "https://wallet.example:8443";
const caps = {
  network: "testnet",
  origin,
  rpId: "wallet.example",
  linking: true,
};
const device = "a".repeat(32);
test.use({ serviceWorkers: "block" });

async function serve(page: Page, settings = caps) {
  await page.route(origin + "/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/v1/capabilities")
      return route.fulfill({ json: settings });
    if (path.startsWith("/api/")) return route.fulfill({ status: 401 });
    const response = await route.fetch({ url: "http://127.0.0.1:4173" + path });
    await route.fulfill({ response });
  });
}

test("recovery and pairing require the enabled API for this origin", async ({
  page,
}) => {
  for (const settings of [
    { ...caps, linking: false },
    { ...caps, rpId: "example" },
    { ...caps, origin: "https://wallet.example" },
    caps,
  ]) {
    await page.unrouteAll();
    await serve(page, settings);
    const received = page.waitForResponse((r) =>
      r.url().endsWith("/capabilities"),
    );
    await page.goto(origin);
    await received;
    await page.getByText("Создать кошелёк", { exact: true }).waitFor();
    for (const name of ["Восстановить с сервера", "Подключить Telegram"]) {
      await expect(page.getByText(name, { exact: true })).toHaveCount(
        settings === caps ? 1 : 0,
      );
    }
  }
});

for (const failure of ["storage", "response", "interrupted", "write"]) {
  test("pairing failure: " + failure, async ({ page }) => {
    await serve(page);
    let finishes = 0,
      lookups = 0;
    await page.addInitScript((fail) => {
      Object.defineProperty(navigator, "credentials", {
        value: {
          get: async () => {
            throw Error("Unexpected login");
          },
          create: async (options: CredentialCreationOptions) => {
            if (options.publicKey?.rp.id !== location.hostname)
              throw Error("RP");
            const rawId = new Uint8Array([1]).buffer;
            return {
              rawId,
              id: "AQ",
              type: "public-key",
              response: { clientDataJSON: rawId, attestationObject: rawId },
            };
          },
        },
      });
      if (fail === "storage" || fail === "write") {
        const put = IDBObjectStore.prototype.put;
        IDBObjectStore.prototype.put = function (value, key) {
          if (
            (fail === "storage" && value?.pending) ||
            (fail === "write" &&
              value?.device &&
              !sessionStorage.getItem("failed"))
          ) {
            sessionStorage.setItem("failed", "1");
            throw new DOMException("full", "QuotaExceededError");
          }
          return put.call(this, value, key);
        };
      }
    }, failure);
    await page.route("**/api/v1/link/start", (r) =>
      r.fulfill({
        json: {
          rid: "b".repeat(32),
          code: "123456",
          fingerprint: "ab".repeat(32),
        },
      }),
    );
    await page.route("**/api/v1/link/status", (r) =>
      r.fulfill({
        json: { state: "approved", challenge: "AQ", device, count: 1 },
      }),
    );
    await page.route("**/api/v1/link/finish", (r) => {
      finishes++;
      if (failure === "write") return r.fulfill({ json: { device, count: 1 } });
      return r.abort();
    });
    await page.route("**/api/v1/session/start", (r) => {
      expect(r.request().postDataJSON()).toEqual({ device });
      if (++lookups === 1 && failure === "interrupted") return r.abort();
      return r.fulfill({ json: { credential: "AQ", challenge: "AQ" } });
    });
    await page.goto(origin);
    for (const name of [
      "Подключить Telegram",
      "Получить код",
      "Завершить подключение",
    ])
      await page.getByRole("button", { name, exact: true }).click();
    if (failure === "storage") {
      await expect(
        page.getByText(/Не удалось сохранить ключ устройства/),
      ).toBeVisible();
      expect(finishes).toBe(0);
      return;
    }
    if (failure === "interrupted") {
      await expect(
        page.getByText(/Не удалось проверить регистрацию/),
      ).toBeVisible();
      await page.reload();
    }
    await expect(page.getByText("Устройство зарегистрировано")).toBeVisible();
    expect(finishes).toBe(1);
    expect(lookups).toBe(failure === "interrupted" ? 2 : 1);
  });
}

test("denied persistence warns without blocking wallet creation", async ({
  page,
}) => {
  await page.addInitScript(() => {
    Object.defineProperty(navigator, "storage", {
      value: {
        persisted: async () => false,
        persist: async () => {
          sessionStorage.setItem("requested", "yes");
          return false;
        },
      },
    });
  });
  await page.goto("/");
  await page.getByLabel(/Локальный пароль/).fill("test-only-password");
  await page.getByText("Создать кошелёк", { exact: true }).click();
  await expect(
    page.getByText(/Постоянное хранение данных не подтверждено/),
  ).toBeVisible();
  expect(await page.evaluate(() => sessionStorage.getItem("requested"))).toBe(
    "yes",
  );
});

test("Telegram watch import without WebAuthn", async ({ page }) => {
  await serve(page);
  await page.addInitScript(() => {
    Object.defineProperty(window, "PublicKeyCredential", { value: undefined });
    Object.defineProperty(navigator, "credentials", { value: undefined });
  });
  const a = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
  await page.route("**/api/v1/link/start", (r) =>
    r.fulfill({
      json: {
        rid: "b".repeat(32),
        code: "123456",
        fingerprint: "ab".repeat(32),
      },
    }),
  );
  await page.route("**/api/v1/link/status", (r) => {
    expect(r.request().postDataJSON().watch).toBe(true);
    return r.fulfill({ json: { addresses: [a, a] } });
  });
  await page.goto(origin);
  for (const name of [
    "Подключить Telegram",
    "Получить код",
    "Импортировать для наблюдения",
  ])
    await page.getByRole("button", { name, exact: true }).click();
  await expect(page.locator("code")).toHaveText(a);
  await expect(page.getByRole("button", { name: "Перевод" })).toHaveCount(0);
});
