import { describe, expect, test } from "bun:test";
import { consumeGenerationStream } from "../src/lib/api/generation-stream";

function reader(...parts: string[]) {
  return new ReadableStream<Uint8Array>({
    start(controller) {
      for (const part of parts) controller.enqueue(new TextEncoder().encode(part));
      controller.close();
    },
  }).getReader();
}

describe("generation stream completion", () => {
  test("reports premature EOF instead of leaving generation running", async () => {
    let complete = false;
    await expect(
      consumeGenerationStream(
        reader('event: thinking\ndata: {"message":"Diseñando"}\n\n', ": keepalive\n\n"),
        {
          evaluation() {},
          complete() {
            complete = true;
          },
          error() {},
        },
        new AbortController().signal,
      ),
    ).rejects.toThrow("sin recibir el resultado");
    expect(complete).toBe(false);
  });

  test("handles fragmented CRLF and a final event without trailing newline", async () => {
    let result: unknown;
    await consumeGenerationStream(
      reader("event: com", 'plete\r\ndata: {"content":', '"Diseño nuevo"}'),
      {
        evaluation() {},
        complete(data) {
          result = data;
        },
        error() {},
      },
      new AbortController().signal,
    );
    expect(result).toEqual({ content: "Diseño nuevo" });
  });

  test("does not swallow an invalid completion payload or callback failure", async () => {
    for (const payload of ['{"broken":', '{"content":"ok"}']) {
      await expect(
        consumeGenerationStream(
          reader(`event: complete\ndata: ${payload}\n\n`),
          {
            evaluation() {},
            complete() {
              throw new Error("Editor failed");
            },
            error() {},
          },
          new AbortController().signal,
        ),
      ).rejects.toThrow();
    }
  });

  test("awaits the editor update and delivers a provider error once", async () => {
    let applied = false;
    await consumeGenerationStream(
      reader('event: complete\ndata: {"content":"ok"}\n\n'),
      {
        evaluation() {},
        async complete() {
          await Promise.resolve();
          applied = true;
        },
        error() {},
      },
      new AbortController().signal,
    );
    expect(applied).toBe(true);
    const errors: unknown[] = [];
    await consumeGenerationStream(
      reader('event: error\ndata: {"error":{"code":"network_error"}}\n\n'),
      {
        evaluation() {},
        complete() {
          throw new Error("Unexpected success");
        },
        error(e) {
          errors.push(e);
        },
      },
      new AbortController().signal,
    );
    expect(errors).toEqual([{ code: "network_error" }]);
  });

  test("cancellation does not report false success", async () => {
    const controller = new AbortController();
    controller.abort();
    await consumeGenerationStream(
      reader(),
      {
        evaluation() {},
        complete() {
          throw new Error("Unexpected success");
        },
        error() {
          throw new Error("Unexpected error");
        },
      },
      controller.signal,
    );
  });
});
