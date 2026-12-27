import { expect, test } from "vitest";
import { recordKey, records } from "./mtlap";

test("preserves Telegram recommendation numbering, including gaps", () => {
  expect(recordKey({}, "recommend")).toBe("RecommendToMTLA");
  const data = {
    RecommendToMTLA: btoa("first"),
    RecommendToMTLA9: btoa("last"),
    RecommendToMTLAjunk: btoa("unrelated"),
  };
  expect(recordKey(data, "recommend")).toBe("RecommendToMTLA10");
  expect(records(data).map((row) => row.value)).toEqual(["first", "last"]);
});
test("finds legacy A records and keeps C separate", () => {
  expect(recordKey({ mtlap_delegate: "" }, "a")).toBe("mtlap_delegate");
  expect(recordKey({}, "a")).toBe("mtla_a_delegate");
  expect(recordKey({ mtla_a_delegate: "" }, "c")).toBe("mtla_c_delegate");
});
