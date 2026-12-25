import { readFileSync } from "node:fs";
import { expect, it, test } from "vitest";
import type { DocField } from "../src/lib/db";
import { broken, flagsFor, type Rules, type TemplateField } from "../src/lib/fields";
import { money, parseMoney } from "../src/lib/money";

const cases = JSON.parse(readFileSync("../server/tests/field_rules.json", "utf8")) as [DocField["type"], Rules, string, boolean][];
test.each(cases)("the server's own case: %s %j %s", (type, rules, value, wrong) => expect(broken(type, rules, value)).toBe(wrong));

it("adds an invoice exactly", () => {
  const field = (key: string, type: DocField["type"], rules: Rules = {}): TemplateField => ({ key, label: key, words: [], type, rules });
  const template = [field("items", "items"), field("total", "number", { sum_of: "items" })];
  const items = JSON.stringify([{ name: "a", qty: "1", price: "0.1", total: "0.1" }, { name: "b", qty: "1", price: "0.2", total: "0.2" }]);
  expect(flagsFor(template, { items, total: "0.3" })).toEqual({});
  expect(flagsFor(template, { items, total: "0.31" })).toEqual({ total: "sum" });
  expect(flagsFor(template, { items: "", total: "5" })).toEqual({ total: "sum" });
});

test.each([["77000", 7_700_000], ["٧٧٬٠٠٠٫٥٠", 7_700_050], ["77,000.5", 7_700_050], ["0", null], ["-5", null], ["1.234", null], ["abc", null], ["", null],
  ["99999999999999", null]])("reads the amount %s", (text, minor) => expect(parseMoney(text)).toBe(minor));
test.each([[7_700_050, "77,000.50"], [5, "0.05"], [-10_050, "-100.50"]])("writes %d", (minor, text) => expect(money(minor)).toBe(text));
