import { ProjectLanguageField } from "@/components/kosmo/common/ProjectLanguageField";
import { useState } from "react";
import { Briefcase, AlertTriangle, AlertCircle, Plus } from "lucide-react";
import { MAX_PROJECTS } from "@/lib/constants";
import { useVisibleProjects, useCreateProject } from "@/hooks/use-project";

import { Card } from "@/components/kosmo/common";
import { useTranslation } from "react-i18next";

export function NewProjectView({ onCreated }: { onCreated: (projectId: string) => void }) {
  const { t, i18n } = useTranslation();
  const PROJECTS = useVisibleProjects();
  const [name, setName] = useState("");
  const [idea, setIdea] = useState("");
  const [contentLanguage, setContentLanguage] = useState<"es" | "en">(() =>
    (i18n.resolvedLanguage ?? i18n.language).startsWith("en") ? "en" : "es",
  );
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const createProject = useCreateProject();
  const projectCount = PROJECTS.length;
  const limitReached = projectCount >= MAX_PROJECTS;

  const isDuplicateName =
    name.trim().length > 0 &&
    PROJECTS.some((p) => p.name.trim().toLowerCase() === name.trim().toLowerCase());

  const canCreate =
    !limitReached &&
    !isDuplicateName &&
    name.trim().length > 1 &&
    idea.trim().length > 5 &&
    !createProject.isPending;

  const handleCreate = async () => {
    if (!canCreate) return;
    setErrorMessage(null);
    try {
      const id = await createProject.mutateAsync({
        name: name.trim(),
        idea: idea.trim(),
        contentLanguage,
      });
      onCreated(id);
    } catch (e: unknown) {
      const msg = (e as Error)?.message ?? t("newProject.errorCreating", "Error creando proyecto");
      setErrorMessage(msg);
    }
  };

  return (
    <div className="h-full overflow-y-auto px-10 py-8">
      <div className="max-w-3xl">
        <div className="flex items-start justify-between gap-4">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight">
              {t("newProject.title", "Nuevo proyecto")}
            </h1>
            <p className="mt-1 text-sm text-muted-foreground">
              {t(
                "newProject.subtitle",
                "Define la idea del proyecto. Podrás configurar los agentes y generar el Discovery después.",
              )}
            </p>
          </div>
          <div className="text-right">
            <div className="inline-flex items-center gap-1.5 rounded-md border border-border bg-card px-2.5 py-1 text-[11px] font-medium text-slate-600">
              <Briefcase className="h-3 w-3 text-slate-400" />{" "}
              {t("newProject.projectCount", "{{count}} / {{max}} proyectos", {
                count: projectCount,
                max: MAX_PROJECTS,
              })}
            </div>
          </div>
        </div>

        {limitReached && (
          <div className="mt-5 rounded-xl border border-amber-200 bg-amber-50/70 p-4 flex items-start gap-3">
            <div className="grid h-9 w-9 place-items-center rounded-md bg-amber-100 text-amber-700">
              <AlertTriangle className="h-4 w-4" />
            </div>
            <div className="flex-1">
              <div className="text-sm font-semibold text-amber-900">
                {t("newProject.limitReached", "Has alcanzado el límite de {{max}} proyectos", {
                  max: MAX_PROJECTS,
                })}
              </div>
              <p className="mt-1 text-xs text-amber-800/80">
                {t(
                  "newProject.limitDesc",
                  "Por ahora KOSMO permite hasta {{max}} proyectos por workspace. Archiva o elimina uno existente para crear uno nuevo.",
                  { max: MAX_PROJECTS },
                )}
              </p>
            </div>
          </div>
        )}

        {errorMessage && (
          <div className="mt-5 rounded-xl border border-rose-200 bg-rose-50/80 dark:border-rose-900/60 dark:bg-rose-950/40 p-3.5 flex items-center gap-2.5 text-xs text-rose-800 dark:text-rose-200">
            <AlertCircle className="h-4 w-4 shrink-0 text-rose-600 dark:text-rose-400" />
            <span>{errorMessage}</span>
          </div>
        )}

        <Card className="mt-6">
          <label className="text-xs font-medium text-slate-600 dark:text-slate-300">
            {t("newProject.projectName", "Nombre del proyecto")}
          </label>
          <input
            value={name}
            onChange={(e) => {
              setName(e.target.value);
              setErrorMessage(null);
            }}
            placeholder={t("newProject.projectNamePlaceholder", "Ej: Sistema Contable Empresarial")}
            className={`mt-1 w-full rounded-md border px-3 py-2 text-sm placeholder:text-slate-400 focus:outline-none focus:ring-2 ${
              isDuplicateName
                ? "border-rose-400 focus:border-rose-500 focus:ring-rose-500/30"
                : "border-border focus:border-indigo-500 focus:ring-indigo-500/30"
            }`}
          />
          <div className="mt-1 flex justify-end">
            <span
              className={`text-[11px] tabular-nums ${
                name.length > 120
                  ? "text-rose-600 dark:text-rose-400 font-medium"
                  : "text-muted-foreground"
              }`}
            >
              {name.length} / 120
            </span>
          </div>
          {isDuplicateName && (
            <p className="mt-1.5 text-xs text-rose-600 dark:text-rose-400 font-medium flex items-center gap-1.5">
              <AlertCircle className="h-3 w-3 shrink-0" />
              <span>
                {t(
                  "newProject.projectNameExists",
                  "Ya tienes un proyecto activo con este nombre. Elige un nombre diferente.",
                )}
              </span>
            </p>
          )}

          <label className="mt-5 block text-xs font-medium text-slate-600 dark:text-slate-300">
            {t("newProject.projectIdea", "Descripción del proyecto")}
          </label>
          <textarea
            value={idea}
            onChange={(e) => {
              setIdea(e.target.value);
              setErrorMessage(null);
            }}
            placeholder={t(
              "newProject.projectIdeaPlaceholder",
              "Describe en pocas líneas el problema que resuelve y para quién…",
            )}
            rows={5}
            className="mt-1 w-full rounded-md border border-border px-3 py-2 text-sm placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-indigo-500/30 focus:border-indigo-500"
          />
          <div className="mt-1 flex justify-end">
            <span
              className={`text-[11px] tabular-nums ${
                idea.length > 2000
                  ? "text-rose-600 dark:text-rose-400 font-medium"
                  : "text-muted-foreground"
              }`}
            >
              {idea.length} / 2000
            </span>
          </div>

          <div className="mt-5">
            <ProjectLanguageField
              id="new-project-content-language"
              value={contentLanguage}
              onChange={setContentLanguage}
              disabled={createProject.isPending}
            />
          </div>

          <div className="mt-6 flex items-center justify-end gap-2">
            <button
              onClick={handleCreate}
              disabled={!canCreate}
              className="inline-flex items-center gap-1.5 rounded-md bg-indigo-600 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer"
            >
              <Plus className="h-4 w-4" />{" "}
              {createProject.isPending
                ? t("newProject.creating", "Creando…")
                : t("newProject.createProject", "Crear proyecto")}
            </button>
          </div>
        </Card>
      </div>
    </div>
  );
}
