// Run only against the local Compose gateway, with its verified leaf SPKI.
import { chromium } from "@playwright/test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { connect } from "node:tls";
import { once } from "node:events";
import { createHash, randomUUID, X509Certificate } from "node:crypto";

const socket = connect({
  host: "127.0.0.1",
  port: 8443,
  servername: "localhost",
  ca: readFileSync("../wallet_api/.local/ca.crt"),
});
await once(socket, "secureConnect");
const cert = new X509Certificate(socket.getPeerCertificate().raw);
socket.end();
const pin = createHash("sha256")
  .update(cert.publicKey.export({ type: "spki", format: "der" }))
  .digest("base64");
const browser = await chromium.launch({
  args: ["--ignore-certificate-errors-spki-list=" + pin],
});
try {
  const context = await browser.newContext();
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  await page.goto("https://localhost:8443/");
  const password = randomUUID();
  await page.getByLabel(/Локальный пароль/).fill(password);
  await page.getByText("Создать кошелёк", { exact: true }).click();
  await page.locator("article summary").click();
  const id = await page.locator("article code").innerText();
  assert.match(id, /^G[A-Z2-7]{55}$/);
  await page.evaluate(async () => {
    await navigator.serviceWorker.ready;
  });
  await context.setOffline(true);
  await page.reload();
  await page.getByLabel("Локальный пароль").fill(password);
  await page.getByText("Открыть", { exact: true }).click();
  await page.getByText("Перевод", { exact: true }).waitFor();
  await page.locator("article summary").click();
  assert.equal(await page.locator("article code").innerText(), id);
  assert.equal(
    await page.evaluate(async () => !!(await caches.match("/api/v1/health"))),
    false,
  );
  console.log("Testnet HTTPS: local wallet reopened offline");
} finally {
  await browser.close();
}
