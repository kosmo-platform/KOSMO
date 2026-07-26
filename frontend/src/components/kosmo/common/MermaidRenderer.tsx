import { useEffect, useRef, useState } from "react";
import mermaid from "mermaid";
import { Loader2, Code2 } from "lucide-react";

mermaid.initialize({
  startOnLoad: false,
  theme: "neutral",
  securityLevel: "loose",
  fontFamily: "Inter, sans-serif",
});

export function MermaidRenderer({ chart, className = "" }: { chart: string; className?: string }) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [svg, setSvg] = useState<string>("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [showCode, setShowCode] = useState(false);

  useEffect(() => {
    let mounted = true;
    const id = `mermaid-${Math.random().toString(36).substring(2, 9)}`;

    setLoading(true);
    setError(null);

    mermaid
      .render(id, chart)
      .then(({ svg }) => {
        if (mounted) {
          setSvg(svg);
          setLoading(false);
        }
      })
      .catch((err) => {
        if (mounted) {
          console.warn("Mermaid render error:", err);
          setError(String(err?.message || err));
          setLoading(false);
        }
      });

    return () => {
      mounted = false;
    };
  }, [chart]);

  if (error) {
    return (
      <div className="p-3 my-2 text-xs bg-slate-900 text-slate-200 rounded-lg border border-slate-700 overflow-x-auto font-mono">
        <div className="font-semibold text-amber-400 mb-1">Diagrama Mermaid (Vista de Código)</div>
        <pre className="text-slate-300 whitespace-pre-wrap">{chart}</pre>
      </div>
    );
  }

  return (
    <div
      className={`my-4 flex flex-col items-center justify-center p-4 bg-slate-50/80 border border-slate-200 rounded-xl overflow-x-auto shadow-xs relative group ${className}`}
    >
      <button
        onClick={() => setShowCode(!showCode)}
        className="absolute top-2 right-2 p-1.5 text-slate-400 hover:text-slate-700 hover:bg-slate-200/60 rounded-md transition-colors text-xs flex items-center gap-1"
        title="Ver código fuente Mermaid"
      >
        <Code2 className="h-3.5 w-3.5" />
        <span className="text-[10px]">{showCode ? "Diagrama" : "Código"}</span>
      </button>

      {loading && <Loader2 className="h-6 w-6 text-indigo-500 animate-spin my-4" />}
      {!loading && !showCode && svg && (
        <div
          ref={containerRef}
          className="mermaid-container w-full flex justify-center overflow-x-auto py-2"
          dangerouslySetInnerHTML={{ __html: svg }}
        />
      )}
      {showCode && (
        <pre className="w-full text-xs font-mono bg-slate-900 text-slate-200 p-4 rounded-lg overflow-x-auto">
          {chart}
        </pre>
      )}
    </div>
  );
}
