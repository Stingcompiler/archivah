/** The public page as the server writes it, and what a review says about a value. */
// @ts-expect-error: its types are a package of their own, for this one call
import { renderToStaticMarkup } from "react-dom/server";
import { createElement } from "react";
import { expect, test } from "vitest";
import { Landing } from "@/landing/Landing";
import { settled } from "@/lib/labels";

const page = (whatsapp = "", email = "") => renderToStaticMarkup(createElement(Landing, { contact: { whatsapp, email } }));

test("with no address to write to, nothing offers to write", () => {
  const html = page();
  expect(html).not.toMatch(/wa\.me|mailto:|تواصل معنا|راسلنا|undefined|\[/);
  expect(html).toContain('href="/login/"');
});

test("a number, an address, or both", () => {
  expect(page("249900000000")).toContain('href="https://wa.me/249900000000"');
  expect(page("249900000000")).not.toContain("mailto:");
  expect(page("", "a@example.test")).toContain('href="mailto:a@example.test"');
  for (const html of [page("249900000000"), page("", "a@example.test"), page("249900000000", "a@example.test")])
    expect(html).toContain('href="#contact"');
});

test("the page promises nothing the platform does not do", () => {
  const text = page("1", "a@example.test").replace(/<[^>]+>/g, " ");
  expect(text).toContain("الصورة مرفق للرجوع إليه فقط. إثبات السداد هو الحركة في كشف الحساب."); // R18
  expect(text).not.toMatch(/كشف التزوير|يكشف المزو|تلقائي|آلياً|ذكاء|%/);
});

test("a typed value is not called read", () => {
  expect(settled("أمل", "أمل")[1]).toBe("مقروء");
  expect(settled("أمل", "")[1]).toBe("أُدخل يدوياً");
  expect(settled("", "")[1]).toBe("فارغ");
});
