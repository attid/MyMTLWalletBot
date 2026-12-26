import { test, expect } from "vitest";
import { key } from "./domain";
import { pack, unpack, recoveryCode } from "./container";
test("remote copy binds every field and requires its own code", async () => {
  const k = key(),
    code = recoveryCode(),
    box = await pack(k, code, recoveryCode(), "A".repeat(32));
  expect(box).not.toContain(k.secret());
  expect(box).not.toContain(code);
  expect((await unpack(box, code)).publicKey()).toBe(k.publicKey());
  await expect(unpack(box, recoveryCode())).rejects.toThrow();
  for (const i of JSON.parse(box).keys()) {
    const row = JSON.parse(box);
    row[i] =
      i === 5
        ? key().publicKey()
        : (row[i][0] === "A" ? "B" : "A") + row[i].slice(1);
    await expect(unpack(JSON.stringify(row), code)).rejects.toThrow();
  }
  for (const bad of [" " + box, box.slice(1), box.repeat(20)])
    await expect(unpack(bad, code)).rejects.toThrow();
});
