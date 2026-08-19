import { useState, useEffect, useRef } from "react";
import type { ReactNode } from "react";
import {
  CheckCircle2,
  Globe,
  Sparkles,
  Terminal,
  Cpu,
  GitCommit,
  RefreshCw,
  X,
  Rocket,
  Bug,
  Send,
  FileWarning,
} from "lucide-react";
import { useAuth } from "@/hooks/use-auth";
import { useProjectAgents } from "@/hooks/use-agents";
import type { AgentsConfig, ProviderKey } from "@/lib/types";

export function CodeGenView({
  projectId,
  specId,
  specName,
  onGenerated,
}: {
  projectId: string;
  specId: string | null;
  specName: string | null;
  onGenerated?: () => void;
}) {
  const [agents] = useProjectAgents(projectId);
  const [generating, setGenerating] = useState(false);
  const [log, setLog] = useState<string[]>([]);
  const [streamBuffer, setStreamBuffer] = useState("");
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [backendUrl, setBackendUrl] = useState<string | null>(null);
  const [githubRepo, setGithubRepo] = useState<string | null>(null);
  const [runId, setRunId] = useState<string | null>(null);
  const [repairMessage, setRepairMessage] = useState("");
  const [repairing, setRepairing] = useState(false);
  const [repairLog, setRepairLog] = useState<string[]>([]);
  const [diagnostics, setDiagnostics] = useState<{ stdout: string; stderr: string } | null>(null);
  const [targetDir, setTargetDir] = useState<string>(() => {
    try {
      return localStorage.getItem(`kosmo.project.${projectId}.target_dir`) || "";
    } catch {
      return "";
    }
  });

  const handleTargetDirChange = (val: string) => {
    setTargetDir(val);
    try {
      localStorage.setItem(`kosmo.project.${projectId}.target_dir`, val);
    } catch {}
  };
  const [showModal, setShowModal] = useState(false);
  const logContainerRef = useRef<HTMLDivElement>(null);

  const { session } = useAuth();
  const token = session?.access_token ?? null;

  useEffect(() => {
    if (logContainerRef.current) {
      logContainerRef.current.scrollTop = logContainerRef.current.scrollHeight;
    }
  }, [log, streamBuffer]);

  const generate = async () => {
    if (!token) return;
    setShowModal(true);
    setGenerating(true);
    setLog(["Initializing local sandbox..."]);
    setStreamBuffer("");
    setPreviewUrl(null);
    setBackendUrl(null);
    setRunId(null);
    setRepairLog([]);
    setDiagnostics(null);

    try {
      const provider = agents.code?.provider || "deepseek";
      const model = agents.code?.model || "deepseek-v4-flash";

      let repoName: string | undefined = undefined;
      try {
        const storedRepo = localStorage.getItem(`kosmo.project.${projectId}.git.repo`);
        if (storedRepo) {
          const parsed = JSON.parse(storedRepo);
          repoName = parsed?.full_name;
        }
      } catch {}

      setLog((prev) => [...prev, `Agent: ${provider} / ${model}`]);
      if (targetDir.trim()) {
        setLog((prev) => [...prev, `Target Folder: ${targetDir.trim()}`]);
      }
      if (repoName) {
        setLog((prev) => [...prev, `Linked Repo: ${repoName}`]);
      }

      const backendUrl = import.meta.env.VITE_BACKEND_URL || "http://localhost:8000";
      const response = await fetch(`${backendUrl}/api/v1/code-agent/${projectId}/generate`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({
          spec_id: specId ?? "root",
          spec_name: specName ?? undefined,
          provider,
          model,
          repo_name: repoName,
          target_dir: targetDir.trim() || undefined,
        }),
      });

      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
      }

      const reader = response.body?.getReader();
      const decoder = new TextDecoder("utf-8");

      if (reader) {
        let buffer = "";
        while (true) {
          const { value, done } = await reader.read();
          if (done) break;

          buffer += decoder.decode(value, { stream: true });
          const lines = buffer.split("\n");
          buffer = lines.pop() || "";

          for (const line of lines) {
            if (line.startsWith("data: ")) {
              const dataStr = line.slice(6);
              if (!dataStr.trim()) continue;
              try {
                const event = JSON.parse(dataStr);
                if (event.type === "log") {
                  setStreamBuffer((prev) => {
                    if (prev.trim()) {
                      setLog((l) => [...l, prev.trim()]);
                    }
                    return "";
                  });
                  setLog((prev) => [...prev, event.message]);
                } else if (event.type === "stream") {
                  setStreamBuffer((prev) => prev + event.message);
                } else if (event.type === "error") {
                  setLog((prev) => [...prev, `ERROR: ${event.message}`]);
                } else if (event.type === "done") {
                  setStreamBuffer((prev) => {
                    if (prev.trim()) {
                      setLog((l) => [...l, prev.trim()]);
                    }
                    return "";
                  });
                  setLog((prev) => [...prev, `READY: ${event.message}`]);
                  if (event.preview_url) {
                    setPreviewUrl(event.preview_url);
                  }
                  if (event.backend_url) {
                    setBackendUrl(event.backend_url);
                  }
                  if (event.github_repo) {
                    setGithubRepo(event.github_repo);
                  }
                  if (event.run_id) {
                    setRunId(event.run_id);
                  }
                  onGenerated?.();
                }
              } catch {
                // ignore parse errors for partial chunks
              }
            }
          }
        }
      }
    } catch (err: unknown) {
      setLog((prev) => [...prev, `CONNECTION ERROR: ${(err as Error)?.message || String(err)}`]);
    } finally {
      setGenerating(false);
    }
  };

  const apiOrigin = import.meta.env.VITE_BACKEND_URL || "http://localhost:8000";

  const loadDiagnostics = async () => {
    if (!token || !runId) return;
    try {
      const response = await fetch(
        `${apiOrigin}/api/v1/code-agent/${projectId}/runs/${runId}/diagnostics`,
        {
          headers: { Authorization: `Bearer ${token}` },
        },
      );
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const data = (await response.json()) as { stdout: string; stderr: string };
      setDiagnostics(data);
    } catch (error: unknown) {
      setRepairLog((previous) => [
        ...previous,
        `ERROR: No se pudieron cargar los diagnósticos: ${(error as Error)?.message || String(error)}`,
      ]);
    }
  };

  const repair = async () => {
    if (!token || !runId || !repairMessage.trim() || repairing) return;
    setRepairing(true);
    setRepairLog(["Analizando el problema y los logs de la ejecución activa..."]);
    try {
      const response = await fetch(
        `${apiOrigin}/api/v1/code-agent/${projectId}/runs/${runId}/repair`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
          body: JSON.stringify({ message: repairMessage.trim() }),
        },
      );
      if (!response.ok || !response.body) throw new Error(`HTTP ${response.status}`);
      const reader = response.body.getReader();
      const decoder = new TextDecoder("utf-8");
      let buffer = "";
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop() || "";
        for (const line of lines) {
          if (!line.startsWith("data: ")) continue;
          try {
            const event = JSON.parse(line.slice(6));
            if (event.type === "done") {
              setRepairLog((previous) => [...previous, `READY: ${event.message}`]);
              if (event.preview_url) setPreviewUrl(event.preview_url);
              if (event.backend_url) setBackendUrl(event.backend_url);
              setRepairMessage("");
              void loadDiagnostics();
            } else {
              setRepairLog((previous) => [
                ...previous,
                `${event.type === "error" ? "ERROR: " : ""}${event.message}`,
              ]);
            }
          } catch {
            // Wait for a complete SSE event.
          }
        }
      }
    } catch (error: unknown) {
      setRepairLog((previous) => [
        ...previous,
        `ERROR: ${(error as Error)?.message || String(error)}`,
      ]);
    } finally {
      setRepairing(false);
    }
  };

  const activeRepo =
    githubRepo ||
    (() => {
      try {
        const stored = localStorage.getItem(`kosmo.project.${projectId}.git.repo`);
        return stored ? JSON.parse(stored)?.full_name : null;
      } catch {
        return null;
      }
    })();

  return (
    <div className="rounded-2xl border border-border bg-card shadow-sm overflow-hidden">
      <div className="flex items-center justify-between border-b border-border px-5 py-3">
        <div className="flex items-center gap-2">
          <Terminal className="h-4 w-4 text-muted-foreground" />
          <span className="text-sm font-semibold text-slate-800">Code Generation</span>
          {specName && <span className="text-[11px] text-slate-400">· {specName}</span>}
        </div>
        <div className="flex items-center gap-3">
          <button
            onClick={generate}
            disabled={generating}
            title="Regenerar código con IA"
            className="inline-flex items-center gap-1.5 rounded-md border border-indigo-200 dark:border-indigo-800 bg-indigo-50/90 dark:bg-indigo-950/80 px-2.5 py-1.5 text-xs font-semibold text-indigo-700 dark:text-indigo-300 shadow-2xs hover:bg-indigo-100 dark:hover:bg-indigo-900 transition-colors cursor-pointer disabled:opacity-50"
          >
            {generating ? (
              <RefreshCw className="h-3.5 w-3.5 text-indigo-600 dark:text-indigo-400 animate-spin" />
            ) : (
              <Sparkles className="h-3.5 w-3.5 text-indigo-600 dark:text-indigo-400" />
            )}
            <span>{generating ? "Generando…" : "Regenerar Código"}</span>
          </button>
          <div className="text-[11px] text-muted-foreground">
            <span className="inline-flex items-center gap-1.5">
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
              Local Sandbox
            </span>
          </div>
        </div>
      </div>

      <div className="px-6 py-6 space-y-5">
        <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60 p-4 space-y-2">
          <label className="block text-xs font-semibold text-slate-800 dark:text-slate-200">
            📁 Carpeta de Destino Local para el Código Generado:
          </label>
          <input
            type="text"
            value={targetDir}
            onChange={(e) => handleTargetDirChange(e.target.value)}
            placeholder="Ej: F:\MiCarpetaLocal\CodigoGenerado (Dejar en blanco para guardar en /generated_projects del proyecto)"
            className="w-full px-3 py-2 text-xs font-mono rounded-lg border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 text-slate-800 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-indigo-500"
          />
          <p className="text-[11px] text-slate-500 dark:text-slate-400">
            Los archivos del proyecto (backend, frontend, docs) se escribirán y persistirán
            directamente en esta ruta de tu disco local.
          </p>
        </div>

        <div className="rounded-xl border border-border bg-gradient-to-br from-slate-50 to-white dark:from-slate-900 dark:to-slate-950 p-5">
          <div className="flex items-start gap-4">
            <div className="grid h-11 w-11 place-items-center rounded-lg bg-indigo-50 text-indigo-600">
              <Cpu className="h-5 w-5" />
            </div>
            <div className="flex-1 min-w-0">
              <h3 className="text-sm font-semibold">Technology Stack</h3>
              <p className="mt-1 text-xs text-muted-foreground max-w-xl">
                Code is generated and executed in a local sandbox. No cloud dependencies. KOSMO uses
                the following base technologies:
              </p>
              <div className="mt-4 grid gap-3 md:grid-cols-3">
                <div className="rounded-md border border-slate-200 bg-white p-3">
                  <div className="text-[10px] font-bold uppercase text-slate-400">Frontend</div>
                  <div className="mt-1 text-xs font-semibold text-slate-700">
                    React · Vite · TS · TailwindCSS v4
                  </div>
                </div>
                <div className="rounded-md border border-slate-200 bg-white p-3">
                  <div className="text-[10px] font-bold uppercase text-slate-400">Backend</div>
                  <div className="mt-1 text-xs font-semibold text-slate-700">
                    FastAPI · Python · SQLAlchemy
                  </div>
                </div>
                <div className="rounded-md border border-slate-200 bg-white p-3">
                  <div className="text-[10px] font-bold uppercase text-slate-400">Database</div>
                  <div className="mt-1 text-xs font-semibold text-slate-700">
                    SQLite (aiosqlite)
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>

        <div className="flex items-center justify-between mt-6 border-t border-border pt-5">
          <div className="text-xs text-muted-foreground max-w-md">
            The agent reads <span className="font-medium text-slate-700">requirements.md</span> and{" "}
            <span className="font-medium text-slate-700">design.md</span>, then generates a
            full-stack app in a local sandbox. Preview at{" "}
            <span className="font-medium text-slate-700">localhost:5173</span>.
          </div>
          <div className="flex items-center gap-3">
            {activeRepo && (
              <a
                href={`https://render.com/deploy?repo=https://github.com/${activeRepo}`}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1.5 rounded-md border border-indigo-200 bg-indigo-50 px-3.5 py-2 text-sm font-semibold text-indigo-700 shadow-sm hover:bg-indigo-100 transition-colors"
              >
                <Rocket className="h-4 w-4 text-indigo-600" /> Desplegar en Render
              </a>
            )}
            <button
              onClick={generate}
              disabled={generating}
              className="inline-flex items-center gap-1.5 rounded-md bg-indigo-600 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:opacity-40 disabled:cursor-not-allowed"
            >
              <Sparkles className="h-4 w-4" /> Generate Code
            </button>
          </div>
        </div>
      </div>

      {showModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4 backdrop-blur-sm">
          <div className="w-full max-w-3xl rounded-xl bg-white shadow-2xl overflow-hidden flex flex-col">
            <div className="flex items-center justify-between border-b border-slate-100 bg-slate-50/50 px-5 py-4">
              <div className="flex items-center gap-3">
                <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-indigo-100 text-indigo-600">
                  <Terminal className="h-5 w-5" />
                </div>
                <div>
                  <h2 className="text-base font-semibold text-slate-800">Generating Code</h2>
                  <p className="text-xs text-slate-500">Spec: {specName || "Root"}</p>
                </div>
              </div>
              {!generating && (
                <button
                  onClick={() => setShowModal(false)}
                  className="rounded-full p-2 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
                >
                  <X className="h-5 w-5" />
                </button>
              )}
            </div>

            <div className="p-6 bg-slate-50 flex-1 overflow-y-auto max-h-[70vh]">
              <div
                ref={logContainerRef}
                className="rounded-xl border border-slate-800 bg-slate-950 text-slate-100 p-4 font-mono text-[13px] leading-relaxed min-h-[300px] overflow-y-auto max-h-[400px] whitespace-pre-wrap"
              >
                {log.map((l, i) => (
                  <div
                    key={i}
                    className={
                      l.startsWith("READY")
                        ? "text-emerald-400 font-semibold"
                        : l.startsWith("ERROR")
                          ? "text-red-400 font-semibold"
                          : l.startsWith("Tool:")
                            ? "text-slate-400"
                            : "text-slate-400"
                    }
                  >
                    {l}
                  </div>
                ))}
                {streamBuffer && (
                  <div className="text-indigo-300 italic opacity-80">
                    {streamBuffer}
                    <span className="animate-pulse">|</span>
                  </div>
                )}
                {generating && !streamBuffer && (
                  <div className="text-indigo-400 animate-pulse mt-2">| Processing...</div>
                )}
              </div>

              {(previewUrl || backendUrl) && !generating && (
                <div className="mt-6 rounded-xl border border-emerald-200 bg-emerald-50 p-5 shadow-sm">
                  <div className="flex items-start justify-between gap-4">
                    <div>
                      <h4 className="text-sm font-bold text-emerald-800 flex items-center gap-2">
                        <CheckCircle2 className="h-5 w-5" /> Code Generated & Pushed Successfully!
                      </h4>
                      <p className="text-xs text-emerald-600 mt-2 leading-relaxed max-w-lg">
                        The application is running in a local sandbox and the mapped code with
                        render.yaml has been pushed to GitHub.
                      </p>
                    </div>
                  </div>
                  <div className="mt-5 flex flex-wrap items-center gap-3 pt-4 border-t border-emerald-200/50">
                    {activeRepo && (
                      <a
                        href={`https://render.com/deploy?repo=https://github.com/${activeRepo}`}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-2 rounded-md bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-indigo-700 transition-colors"
                      >
                        <Rocket className="h-4 w-4" /> Desplegar en Render
                      </a>
                    )}
                    {previewUrl && (
                      <a
                        href={previewUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-2 rounded-md bg-white border border-emerald-300 px-4 py-2.5 text-sm font-semibold text-emerald-700 shadow-sm hover:bg-emerald-100 transition-colors"
                      >
                        <Globe className="h-4 w-4" /> Open App (Frontend)
                      </a>
                    )}
                    {backendUrl && (
                      <a
                        href={backendUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-2 rounded-md bg-white border border-slate-300 px-4 py-2.5 text-sm font-semibold text-slate-700 shadow-sm hover:bg-slate-100 transition-colors"
                      >
                        <Globe className="h-4 w-4" /> API Docs (Swagger)
                      </a>
                    )}
                  </div>
                </div>
              )}

              {runId && !generating && (
                <section className="mt-5 rounded-xl border border-amber-200 bg-amber-50 p-5 space-y-4">
                  <div className="flex items-start gap-3">
                    <div className="grid h-9 w-9 place-items-center rounded-lg bg-amber-100 text-amber-700">
                      <Bug className="h-4 w-4" />
                    </div>
                    <div>
                      <h3 className="text-sm font-semibold text-slate-800">
                        Reparar aplicación en prueba
                      </h3>
                      <p className="mt-1 text-xs text-slate-600">
                        Describe el fallo. El agente leerá los logs de esta ejecución, aplicará un
                        cambio acotado, validará el build y reiniciará la aplicación.
                      </p>
                    </div>
                  </div>
                  <textarea
                    value={repairMessage}
                    onChange={(event) => setRepairMessage(event.target.value)}
                    rows={3}
                    placeholder="Ej.: Al guardar la configuración inicial, POST /auth/setup responde 500. Ocurre después de llenar el formulario."
                    className="w-full resize-y rounded-lg border border-amber-200 bg-white px-3 py-2 text-xs text-slate-800 outline-none focus:ring-2 focus:ring-amber-400"
                  />
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      onClick={repair}
                      disabled={repairing || !repairMessage.trim()}
                      className="inline-flex items-center gap-1.5 rounded-md bg-amber-600 px-3 py-2 text-xs font-semibold text-white hover:bg-amber-700 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      {repairing ? (
                        <RefreshCw className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Send className="h-3.5 w-3.5" />
                      )}
                      {repairing ? "Reparando…" : "Analizar y reparar"}
                    </button>
                    <button
                      onClick={() => void loadDiagnostics()}
                      disabled={repairing}
                      className="inline-flex items-center gap-1.5 rounded-md border border-amber-300 bg-white px-3 py-2 text-xs font-medium text-amber-800 hover:bg-amber-100"
                    >
                      <FileWarning className="h-3.5 w-3.5" /> Ver logs actuales
                    </button>
                  </div>
                  {repairLog.length > 0 && (
                    <pre className="max-h-56 overflow-auto rounded-lg bg-slate-950 p-3 text-[11px] leading-relaxed text-slate-200 whitespace-pre-wrap kosmo-scroll">
                      {repairLog.join("\n")}
                    </pre>
                  )}
                  {diagnostics && (
                    <details className="rounded-lg border border-amber-200 bg-white/80 p-3">
                      <summary className="cursor-pointer text-xs font-medium text-slate-700">
                        Diagnósticos de la ejecución actual
                      </summary>
                      <pre className="mt-3 max-h-64 overflow-auto text-[10px] leading-relaxed text-slate-600 whitespace-pre-wrap kosmo-scroll">
                        {(
                          diagnostics.stderr ||
                          diagnostics.stdout ||
                          "Aún no hay salida de procesos."
                        ).slice(-16000)}
                      </pre>
                    </details>
                  )}
                </section>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
