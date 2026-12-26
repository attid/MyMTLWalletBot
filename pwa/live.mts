// Explicit opt-in smoke. Never accept user keys.
import { key, payment, sign } from "./src/lib/domain.ts";
const source = key(),
  destination = key().publicKey();
const base = "https://horizon-testnet.stellar.org";
for (const a of [source.publicKey(), destination]) {
  const response = await fetch("https://friendbot.stellar.org/?addr=" + a);
  if (!response.ok) throw Error("Friendbot " + response.status);
}
const account = await (
  await fetch(base + "/accounts/" + source.publicKey())
).json();
const tx = sign(
  payment(source.publicKey(), account.sequence, destination, "0.0000001"),
  source,
);
const response = await fetch(base + "/transactions", {
  method: "POST",
  body: new URLSearchParams({ tx }),
});
const result = await response.json();
if (!result.successful) throw Error("Horizon " + response.status);
console.log(result.hash);
