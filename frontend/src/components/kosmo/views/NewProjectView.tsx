import { ProjectLanguageField } from "@/components/kosmo/common/ProjectLanguageField";
import { ProjectDescriptionEditor } from "@/components/kosmo/common/ProjectDescriptionEditor";
import { useRef, useState } from "react";
import { AlertCircle, Plus } from "lucide-react";
import { useVisibleProjects, useCreateProject } from "@/hooks/use-project";

import { Card } from "@/components/kosmo/common";
import { useTranslation } from "react-i18next";
import {
  PROJECT_DESCRIPTION_MAX_LENGTH,
  PROJECT_DESCRIPTION_MIN_LENGTH,
  PROJECT_NAME_MAX_LENGTH,
  PROJECT_NAME_MIN_LENGTH,
} from "@/lib/validation";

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
  const submittingRef = useRef(false);

  const trimmedName = name.trim();
  const trimmedIdea = idea.trim();

  const isDuplicateName =
    trimmedName.length > 0 &&
    PROJECTS.some((p) => p.name.trim().toLowerCase() === trimmedName.toLowerCase());

  const nameTooShort = trimmedName.length > 0 && trimmedName.length < PROJECT_NAME_MIN_LENGTH;
  const nameTooLong = trimmedName.length > PROJECT_NAME_MAX_LENGTH;
  const ideaTooShort =
    trimmedIdea.length > 0 && trimmedIdea.length < PROJECT_DESCRIPTION_MIN_LENGTH;
  const ideaTooLong = trimmedIdea.length > PROJECT_DESCRIPTION_MAX_LENGTH;

  const canCreate =
    !isDuplicateName &&
    trimmedName.length >= PROJECT_NAME_MIN_LENGTH &&
    trimmedName.length <= PROJECT_NAME_MAX_LENGTH &&
    trimmedIdea.length >= PROJECT_DESCRIPTION_MIN_LENGTH &&
    trimmedIdea.length <= PROJECT_DESCRIPTION_MAX_LENGTH &&
    !createProject.isPending;

  const handleCreate = async () => {
    if (!canCreate || submittingRef.current) return;
    submittingRef.current = true;
    setErrorMessage(null);
    try {
      const id = await createProject.mutateAsync({
        name: trimmedName,
        idea: trimmedIdea,
        contentLanguage,
      });
      onCreated(id);
    } catch (e: unknown) {
      const msg = (e as Error)?.message ?? t("newProject.errorCreating", "Error creando proyecto");
      setErrorMessage(msg);
    } finally {
      submittingRef.current = false;
    }
  };

  return (
    <div className="h-full overflow-y-auto px-10 py-8">
      <div className="max-w-3xl">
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
          <div className="mt-1 flex items-center justify-between gap-2">
            <span className="text-[11px] text-rose-600 dark:text-rose-400 font-medium">
              {nameTooShort
                ? t("newProject.nameMinLength", "Mínimo 2 caracteres.")
                : nameTooLong
                  ? t("newProject.nameMaxLength", "Máximo 120 caracteres.")
                  : ""}
            </span>
            <span
              className={`text-[11px] tabular-nums ${
                trimmedName.length > 120
                  ? "text-rose-600 dark:text-rose-400 font-medium"
                  : "text-muted-foreground"
              }`}
            >
              {trimmedName.length} / 120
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
          <ProjectDescriptionEditor
            value={idea}
            onChange={(val) => {
              setIdea(val);
              setErrorMessage(null);
            }}
            placeholder={t(
              "newProject.projectIdeaPlaceholder",
              "Describe en pocas líneas el problema que resuelve y para quién…",
            )}
            maxLength={2000}
            resetKey="new-project"
          />
          {(ideaTooShort || ideaTooLong) && (
            <p className="mt-1 text-[11px] text-rose-600 dark:text-rose-400 font-medium">
              {ideaTooShort
                ? t("newProject.ideaMinLength", "La descripción debe tener al menos 6 caracteres.")
                : t("newProject.ideaMaxLength", "La descripción no puede superar 2000 caracteres.")}
            </p>
          )}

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
