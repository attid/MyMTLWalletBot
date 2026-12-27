import { test, expect } from "@playwright/test";
import QR from "qrcode";
import { Networks, Transaction } from "@stellar/stellar-sdk/base";
import { key, payment } from "./src/lib/domain";
test("SEP-7: QR image, camera, paste and deliberate callback", async ({
  page,
}) => {
  const k = key(),
    a = k.publicKey(),
    b = key().publicKey();
  const uri =
    "web+stellar:tx?" +
    new URLSearchParams({
      xdr: payment(a, "10", b, "0.125"),
      network_passphrase: Networks.TESTNET,
      callback: "url:https://localhost:19443/receive?id=57",
      return_url: "https://localhost:19443/done",
    });
  const pay = "web+stellar:pay?destination=" + b + "&amount=1&asset_code=XLM";
  const calls: string[] = [];
  await page.route("https://localhost:19443/**", (r) => {
    const request = r.request();
    expect(request.url()).toBe("https://localhost:19443/receive?id=57");
    expect(request.method()).toBe("POST");
    expect(request.headers()["content-type"]).toContain(
      "application/x-www-form-urlencoded",
    );
    expect(request.headers().cookie).toBeUndefined();
    calls.push(request.postData()!);
    return r.fulfill({
      status: 200,
      headers: { "Access-Control-Allow-Origin": "http://127.0.0.1:4173" },
      body: "ok",
    });
  });
  await page.goto("/");
  const click = (name: string) =>
    page.getByRole("button", { name, exact: true }).click();
  await click("Импорт");
  const pass = page.getByLabel(/Локальный пароль/);
  await pass.fill("test-only-password");
  await page.getByLabel("Тестовый секрет").fill(k.secret());
  await click("Импорт ключа");
  await pass.fill("test-only-password");
  await click("Открыть");
  await click("Подписать");
  const input = page.getByLabel("XDR", { exact: true });
  await page.locator('input[type="file"]').setInputFiles({
    name: "invoice.png",
    mimeType: "image/png",
    buffer: await QR.toBuffer(pay, { width: 540 }),
  });
  await expect(input).toHaveValue(pay);
  await click("Проверить SEP-7");
  await expect(
    page.getByText("Подтвердите использование Testnet."),
  ).toBeVisible();
  await page.evaluate(
    async (src) => {
      const img = new Image();
      img.src = src;
      await img.decode();
      const canvas = document.createElement("canvas");
      canvas.width = img.width;
      canvas.height = img.height;
      const ctx = canvas.getContext("2d")!;
      navigator.mediaDevices.getUserMedia = async () => {
        const stream = canvas.captureStream(5);
        ctx.drawImage(img, 0, 0);
        const timer = setInterval(() => {
          if (!stream.active) {
            clearInterval(timer);
            document.body.dataset.stopped = "yes";
            return;
          }
          ctx.drawImage(img, 0, 0);
        }, 100);
        return stream;
      };
    },
    await QR.toDataURL(uri, { width: 820 }),
  );
  await click("Сканировать QR");
  await expect(input).toHaveValue(uri);
  await expect(page.locator("body")).toHaveAttribute("data-stopped", "yes");
  await input.fill(uri + "&callback=invalid");
  await click("Проверить SEP-7");
  await expect(page.getByText(/Не удалось обработать ссылку/)).toBeVisible();
  await input.fill(uri);
  await click("Проверить SEP-7");
  await expect(page.getByText("https://localhost:19443/receive")).toBeVisible();
  await click("Добавить подпись");
  await expect(page.getByText("Отправить в Testnet")).toHaveCount(0);
  expect(calls).toHaveLength(0);
  const signed = await page.getByLabel("Подписанный XDR").inputValue();
  await click("Отправить XDR на localhost:19443");
  await expect(
    page.getByText("Сервис подтвердил получение XDR."),
  ).toBeVisible();
  await expect(
    page.getByRole("link", { name: /Вернуться на/ }),
  ).toHaveAttribute("href", "https://localhost:19443/done");
  expect(calls).toEqual([new URLSearchParams({ xdr: signed }).toString()]);
  const tx = new Transaction(signed, Networks.TESTNET);
  expect(k.verify(tx.hash(), tx.signatures[0].signature)).toBe(true);
});
