import { beforeEach, afterEach, expect, test } from "bun:test";
import { persistProjectDocument } from "../src/lib/project-documents";

const originalFetch = globalThis.fetch;
let originalWindow: PropertyDescriptor | undefined;
beforeEach(() => {
  originalWindow = Object.getOwnPropertyDescriptor(globalThis, "window");
});
function setWindow(value: unknown) {
  Object.defineProperty(globalThis, "window", { value, configurable: true, writable: true });
}
afterEach(() => {
  globalThis.fetch = originalFetch;
  if (originalWindow) Object.defineProperty(globalThis, "window", originalWindow);
  else Reflect.deleteProperty(globalThis, "window");
});

test("accepted Specs refresh all lists from the server, including additions and removals", async () => {
  for (const specs of [
    Array.from({ length: 5 }, (_, i) => ({ id: String(i), name: `Spec ${i}` })),
    [],
  ]) {
    const calls: string[] = [];
    const events: Event[] = [];
    setWindow({
      dispatchEvent: (event: Event) => {
        events.push(event);
        return true;
      },
    });
    globalThis.fetch = (async (input, init) => {
      calls.push(`${init?.method || "GET"} ${input}`);
      return Response.json(init?.method === "PUT" ? { status: "success" } : specs);
    }) as typeof fetch;
    await persistProjectDocument("test", "p", "specs", "# Specs");
    expect(calls.length).toBe(2);
    expect(calls[0]).toContain("PUT");
    expect(calls[1]).toContain("/projects/p/specs");
    expect(events.length).toBe(1);
    expect((events[0] as CustomEvent).detail).toEqual({ projectId: "p", specs });
  }
});

test("a failed save neither publishes a new list nor reports success", async () => {
  let published = false;
  setWindow({
    dispatchEvent: () => {
      published = true;
      return true;
    },
  });
  globalThis.fetch = (async () =>
    Response.json({ detail: "specs_dependencies_invalid" }, { status: 422 })) as typeof fetch;
  await expect(persistProjectDocument("test", "p", "specs", "# Bad graph")).rejects.toThrow();
  expect(published).toBe(false);
});
