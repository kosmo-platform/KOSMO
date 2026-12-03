import {
  X,
  Bot,
  Wand2,
  ShieldCheck,
  HelpCircle,
  Terminal,
  Layers,
  Sparkles,
  CheckCircle2,
} from "lucide-react";
import { useTranslation } from "react-i18next";

interface AgentArchitectureModalProps {
  onClose: () => void;
}

export function AgentArchitectureModal({ onClose }: AgentArchitectureModalProps) {
  const { t } = useTranslation();

  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-slate-900/40 backdrop-blur-sm p-4 overflow-y-auto">
      <div className="w-full max-w-2xl rounded-2xl bg-card border border-border shadow-2xl overflow-hidden flex flex-col my-8 animate-in fade-in zoom-in-95 duration-200">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-border/80 px-6 py-4 bg-slate-50/50 dark:bg-slate-900/40">
          <div className="flex items-center gap-2.5">
            <div className="grid h-8 w-8 place-items-center rounded-lg bg-violet-100 text-violet-700 dark:bg-violet-950 dark:text-violet-300">
              <Bot className="h-4 w-4" />
            </div>
            <div>
              <h3 className="font-semibold text-sm text-foreground">
                {t("agentModal.title", "¿Cómo funciona la arquitectura de agentes en KOSMO?")}
              </h3>
              <p className="text-xs text-muted-foreground">
                {t(
                  "agentModal.subtitle",
                  "Desarrollo guiado por refinamiento de ideas con agentes colaborativos.",
                )}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="grid h-8 w-8 place-items-center rounded-lg text-muted-foreground hover:bg-slate-200/60 dark:hover:bg-slate-800 transition-colors cursor-pointer"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Content */}
        <div className="p-6 space-y-5 text-xs text-slate-600 dark:text-slate-300 leading-relaxed overflow-y-auto max-h-[75vh] kosmo-scroll">
          {/* Section 1: Progressive Refinement Pipeline */}
          <div className="rounded-xl border border-border/70 bg-slate-50/60 dark:bg-slate-900/30 p-4 space-y-2">
            <div className="flex items-center gap-2 font-semibold text-foreground text-xs">
              <Sparkles className="h-4 w-4 text-violet-500" />
              <span>
                {t("agentModal.pipelineTitle", "1. Flujo Estructurado de Refinamiento Progresivo")}
              </span>
            </div>
            <p>
              {t(
                "agentModal.pipelineText",
                "En KOSMO, la construcción de software no salta directo a código desordenado. Se organiza en 3 fases globales de proyecto (Descubrimiento → Hoja de Ruta → Especificaciones) y 3 etapas por área funcional (Visión → Requisitos → Generación de Código), permitiendo refinar la idea paso a paso y asegurando que cada incremento responda fielmente a las necesidades del negocio.",
              )}
            </p>
          </div>

          {/* Section 2: Creator & Reviewer */}
          <div className="rounded-xl border border-border/70 bg-slate-50/60 dark:bg-slate-900/30 p-4 space-y-3">
            <div className="flex items-center gap-2 font-semibold text-foreground text-xs">
              <Wand2 className="h-4 w-4 text-indigo-500" />
              <span>{t("agentModal.duoTitle", "2. Pareja Creador — Revisor por Fase")}</span>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-1">
              <div className="rounded-lg border border-border/60 bg-card p-3 space-y-1">
                <div className="flex items-center gap-1.5 font-medium text-foreground">
                  <Wand2 className="h-3.5 w-3.5 text-indigo-500" />
                  <span>{t("agentModal.creatorAgent", "Agente Creador")}</span>
                </div>
                <p className="text-[11px] text-muted-foreground">
                  {t(
                    "agentModal.creatorAgentDesc",
                    "Redacta la propuesta formal de la fase (brief de descubrimiento, áreas funcionales de negocio o requerimientos estructurados EARS).",
                  )}
                </p>
              </div>

              <div className="rounded-lg border border-border/60 bg-card p-3 space-y-1">
                <div className="flex items-center gap-1.5 font-medium text-foreground">
                  <ShieldCheck className="h-3.5 w-3.5 text-sky-500" />
                  <span>{t("agentModal.reviewerAgent", "Agente Revisor")}</span>
                </div>
                <p className="text-[11px] text-muted-foreground">
                  {t(
                    "agentModal.reviewerAgentDesc",
                    "Evalúa el entregable contra rúbricas objetivas, detectando inconsistencias y asignando un puntaje de calidad.",
                  )}
                </p>
              </div>
            </div>
          </div>

          {/* Section 3: Transversal Clarifier and Quality Gates */}
          <div className="rounded-xl border border-border/70 bg-slate-50/60 dark:bg-slate-900/30 p-4 space-y-2">
            <div className="flex items-center gap-2 font-semibold text-foreground text-xs">
              <HelpCircle className="h-4 w-4 text-amber-500" />
              <span>
                {t(
                  "agentModal.transversalTitle",
                  "3. Clarificador y Puertas de Calidad (Quality Gates)",
                )}
              </span>
            </div>
            <p>
              {t(
                "agentModal.transversalText",
                "El Agente Clarificador interviene de manera interactiva para refinar dudas tempranas en la visión y en los requerimientos. Las Puertas de Calidad (Verificador y Analizador de Coherencia) revisan la completitud y trazabilidad cruzada antes de que el código sea generado.",
              )}
            </p>
          </div>

          {/* Section 4: Autonomous Code Generation */}
          <div className="rounded-xl border border-border/70 bg-slate-50/60 dark:bg-slate-900/30 p-4 space-y-2">
            <div className="flex items-center gap-2 font-semibold text-foreground text-xs">
              <Terminal className="h-4 w-4 text-emerald-500" />
              <span>{t("agentModal.codeTitle", "4. Generación de Código con IA")}</span>
            </div>
            <p>
              {t(
                "agentModal.codeText",
                "La fase final toma las especificaciones refinadas y ejecuta el agente de generación de código en un entorno aislado. El código debe pasar verificaciones estrictas (linters, pruebas automatizadas y compilación) antes de realizar el commit y push definitivo a tu repositorio de GitHub.",
              )}
            </p>
          </div>
        </div>

        {/* Footer */}
        <div className="border-t border-border/80 px-6 py-3.5 bg-slate-50/50 dark:bg-slate-900/40 flex justify-end">
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg bg-violet-600 px-4 py-2 text-xs font-semibold text-white shadow-xs hover:bg-violet-700 transition-colors cursor-pointer"
          >
            {t("common.understand", "Entendido")}
          </button>
        </div>
      </div>
    </div>
  );
}
