import { describe, expect, test } from "bun:test";
import { TranslationVisitGate, TranslationStreamError } from "../src/lib/translation";
import { consumeGenerationStream } from "../src/lib/api/generation-stream";

describe("Translation prompts follow project visits and UI language", () => {
  test("phase navigation and declining do not repeat a prompt, but locale changes and returning do", () => {
    const gate = new TranslationVisitGate();
    expect(gate.claim(null, "es")).toBeNull();
    const first = gate.claim("project-a", "es")!;
    gate.finish(first);
    expect(gate.claim("project-a", "es")).toBeNull();
    const english = gate.claim("project-a", "en")!;
    expect(english).not.toBeNull();
    gate.finish(english);
    expect(gate.claim("project-a", "en")).toBeNull();
    gate.finish(gate.claim("project-b", "en")!);
    expect(gate.claim("project-a", "en")).not.toBeNull();
    gate.claim(null, "en");
    expect(gate.claim("project-a", "en")).not.toBeNull();
  });

  test("React StrictMode cleanup retries an unfinished lookup, stale lookups cannot suppress another project", () => {
    const gate = new TranslationVisitGate();
    const ticket = gate.claim("a", "es")!;
    gate.cancel(ticket);
    const retry = gate.claim("a", "es")!;
    expect(retry).not.toBeNull();
    const other = gate.claim("b", "es")!;
    gate.finish(retry);
    gate.cancel(other);
    expect(gate.claim("b", "es")).not.toBeNull();
  });
});

test("translation SSE relays per-document progress and only completes after explicit save confirmation", async () => {
  const events: unknown[] = [];
  const encoder = new TextEncoder();
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      controller.enqueue(
        encoder.encode(
          'event: inventory\ndata: {"items":[{"id":"d"}]}\n\nevent: document\ndata: {"id":"d","status":"running"}\n\n',
        ),
      );
      controller.enqueue(
        encoder.encode(
          'event: document\ndata: {"id":"d","status":"ready"}\n\nevent: saving\ndata: {}\n\nevent: complete\ndata: {"language":"en"}\n\n',
        ),
      );
      controller.close();
    },
  });
  await consumeGenerationStream(
    stream.getReader(),
    {
      evaluation: () => {},
      progress: (value) => events.push(value),
      complete: (value) => {
        events.push(value);
      },
      error: () => {
        throw new Error("Unexpected error");
      },
    },
    new AbortController().signal,
  );
  expect(events).toEqual([
    { type: "inventory", items: [{ id: "d" }] },
    { type: "document", id: "d", status: "running" },
    { type: "document", id: "d", status: "ready" },
    { type: "saving" },
    { language: "en" },
  ]);
});

test("translation SSE preserves error codes and does not treat interrupted streams as success", async () => {
  const encoder = new TextEncoder();
  const stream = (text: string) =>
    new ReadableStream<Uint8Array>({
      start(c) {
        c.enqueue(encoder.encode(text));
        c.close();
      },
    });
  let completed = false;
  let error: unknown;
  const callbacks = {
    evaluation: () => {},
    complete: () => {
      completed = true;
    },
    error: (value: unknown) => {
      error = value;
    },
  };
  await consumeGenerationStream(
    stream('event: error\ndata: {"code":"translation_source_changed"}\n\n').getReader(),
    callbacks,
    new AbortController().signal,
  );
  expect(error).toEqual({ code: "translation_source_changed" });
  expect(completed).toBe(false);
  await expect(
    consumeGenerationStream(
      stream("event: saving\ndata: {}\n\n").getReader(),
      callbacks,
      new AbortController().signal,
    ),
  ).rejects.toThrow();
  expect(completed).toBe(false);
});

test("translation diagnostics preserve safe references and discard untrusted metadata", () => {
  const error = new TranslationStreamError({
    code: "translation_literals_changed",
    reference: "aabbcc112233",
    document_id: "doc-123",
    model: "gemini-2.5-flash",
    raw_response: "PRIVATE DOCUMENT",
    api_key: "SECRET",
  });
  expect(error.message).toBe("translation_literals_changed");
  expect(error.details).toEqual({
    reference: "aabbcc112233",
    document_id: "doc-123",
    model: "gemini-2.5-flash",
  });
  expect(JSON.stringify(error)).not.toContain("PRIVATE DOCUMENT");
  expect(JSON.stringify(error)).not.toContain("SECRET");
  const unsafe = new TranslationStreamError({
    reference: "<script>bad</script>",
    model: "secret with spaces",
  });
  expect(unsafe.message).toBe("translation_failed");
  expect(unsafe.details.reference).toBeUndefined();
  expect(unsafe.details.model).toBeUndefined();
});

test("ProjectTranslationModal never auto-prompts on project visit or UI locale switch", async () => {
  const source = await Bun.file(
    new URL("../src/components/kosmo/modals/ProjectTranslationModal.tsx", import.meta.url),
  ).text();
  expect(source).not.toContain("TranslationVisitGate");
  expect(source).toContain('window.addEventListener("kosmo:translate-project"');
});
