/** The payer's page on a weak network, without a browser: its own module, with the page and the server made here. */
import { beforeAll, expect, test, vi } from "vitest";

type Handler = (event?: unknown) => unknown;
const make = () => ({
  value: "", textContent: "", hidden: false, disabled: false, handlers: {} as Record<string, Handler>,
  addEventListener(name: string, run: Handler) { this.handlers[name] = run; },
  setAttribute() {}, focus() {}, replaceChildren() {}, append() {},
});
const elements: Record<string, ReturnType<typeof make>> = {};
const at = (id: string) => (elements[id] ??= make());
const pause = (ms: number) => new Promise((done) => setTimeout(done, ms));
const claims: Record<string, unknown>[] = [];
let down = false;

const fill = (reference: string) => {
  for (const [id, value] of Object.entries({ payer_id: "2023001", reference, amount: "100" })) {
    at(id).value = value;
    at(id).handlers.input!();
  }
};
const choose = (name: string, type = "image/png") =>
  at("picture").handlers.change!({ target: { files: [new Blob([name], { type })], value: "" } }) as Promise<void>;
const send = () => at("form").handlers.submit!({ preventDefault() {} });

beforeAll(async () => {
  vi.stubGlobal("location", { pathname: "/pay/demo" });
  vi.stubGlobal("document", { getElementById: at, querySelectorAll: () => [], createElement: make, title: "", visibilityState: "visible",
                              addEventListener() {} });
  vi.stubGlobal("navigator", { onLine: true }); // what a phone says on a network that does not work
  vi.stubGlobal("scrollTo", () => {});
  vi.stubGlobal("addEventListener", () => {});
  vi.stubGlobal("fetch", async (url: string, init: RequestInit = {}) => {
    const json = (data: unknown) => new Response(JSON.stringify(data));
    const path = url.replace("/api/v1/public/demo", "");
    if (path === "") return json({ name: "D", note: "", reading: true, accounts: [{ id: "a", bank: "b", number: "1", holder: "", currency: "SDG" }] });
    if (down) throw new TypeError("weak");
    if (path === "/payer") return json({ ticket: "t" });
    if (path === "/pictures") {
      const name = new TextDecoder().decode(init.body as ArrayBuffer);
      await pause(name === "A" ? 60 : 120);
      return json({ id: `r${name}`, status: "failed", reference: "", amount: null, paid_on: null, file: `file-${name}` });
    }
    claims.push(JSON.parse(String(init.body)));
    return json({ number: 1000 + claims.length });
  });
  await import("@/pay/main");
  await pause(50);
});

test("the claim takes the picture on the screen, whatever was still being sent", async () => {
  fill("11115678");
  await choose("A");
  await pause(20);
  await choose("B");
  send();
  await vi.waitFor(() => expect(claims).toHaveLength(1));
  expect(claims[0]!.file).toBe("file-B");
  await pause(200); // a late answer does not reach the next claim
  at("another").handlers.click!();
  fill("22225678");
  send();
  await vi.waitFor(() => expect(claims).toHaveLength(2));
  expect(claims[1]!.file).toBe("");
});

test("it tries again by itself when the network failed and the phone did not notice", async () => {
  at("another").handlers.click!();
  fill("33335678");
  down = true;
  vi.useFakeTimers();
  send();
  await vi.advanceTimersByTimeAsync(20_000);
  expect(claims).toHaveLength(2);
  expect(at("waiting").hidden).toBe(false);
  down = false;
  await vi.advanceTimersByTimeAsync(60_000);
  vi.useRealTimers();
  await vi.waitFor(() => expect(claims).toHaveLength(3));
  expect(claims[2]).toMatchObject({ reference: "33335678", file: "" });
});

test("sending waits for a picture that is still being made smaller", async () => {
  at("another").handlers.click!();
  fill("44445678");
  let free = () => {};
  vi.stubGlobal("createImageBitmap", () => new Promise((_, no) => { free = () => no(new Error()); }));
  const chosen = choose("C", "image/jpeg");
  await pause(5);
  send();
  await pause(50);
  expect(claims).toHaveLength(3);
  free();
  await chosen;
  await vi.waitFor(() => expect(claims).toHaveLength(4));
  expect(claims[3]!.file).toBe("file-C");
});
