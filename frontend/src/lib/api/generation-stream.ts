type Callbacks = {
  evaluation: (data: Record<string, unknown>) => void;
  status?: (message: string) => void;
  progress?: (data: Record<string, unknown>) => void;
  complete: (data: Record<string, unknown>) => void | Promise<void>;
  error: (error: string | Record<string, unknown>) => void;
};

/** An EOF is not success: only a complete/error event terminates generation. */
export async function consumeGenerationStream(
  reader: ReadableStreamDefaultReader<Uint8Array>,
  callbacks: Callbacks,
  signal: AbortSignal,
): Promise<void> {
  const decoder = new TextDecoder();
  let buffer = "";
  let event = "";
  let data: string[] = [];
  let terminal = false;

  async function dispatch() {
    if (!data.length) return;
    const text = data.join("\n");
    data = [];
    const kind = event;
    event = "";
    if (["inventory", "document", "saving"].includes(kind)) {
      callbacks.progress?.({ type: kind, ...JSON.parse(text) });
      return;
    }
    if (!["complete", "error", "rubric_evaluation", "status", "thinking"].includes(kind)) return;
    const value = JSON.parse(text);
    if (kind === "complete") {
      await callbacks.complete(value);
      terminal = true;
    } else if (kind === "error") {
      callbacks.error(value.error || (value.code ? value : "Error de generación."));
      terminal = true;
    } else if (kind === "rubric_evaluation") callbacks.evaluation(value);
    else callbacks.status?.(value.message || text);
  }

  async function line(value: string) {
    value = value.replace(/\r$/, "");
    if (!value) await dispatch();
    else if (value.startsWith("event:")) event = value.slice(6).trim();
    else if (value.startsWith("data:")) data.push(value.slice(5).replace(/^ /, ""));
  }

  try {
    while (!terminal && !signal.aborted) {
      const result = await reader.read();
      buffer += decoder.decode(result.value, { stream: !result.done });
      let index;
      while (!terminal && (index = buffer.indexOf("\n")) >= 0) {
        const value = buffer.slice(0, index);
        buffer = buffer.slice(index + 1);
        await line(value);
      }
      if (result.done) {
        if (!terminal && buffer) await line(buffer);
        if (!terminal) await dispatch();
        break;
      }
    }
    if (!terminal && !signal.aborted) {
      throw new Error(
        "La conexión terminó sin recibir el resultado de la generación. Vuelve a intentar. Se conserva el diseño anterior.",
      );
    }
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}
