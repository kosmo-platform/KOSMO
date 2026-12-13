import { ProjectLanguageField } from "@/components/kosmo/common/ProjectLanguageField";
import { ProjectDescriptionEditor } from "@/components/kosmo/common/ProjectDescriptionEditor";
import { useState, useEffect, useRef } from "react";
import { Wrench, AlertCircle, CheckCircle2, Save, X } from "lucide-react";
import { useTranslation } from "react-i18next";
import { useProjectById, useUpdateProject, useVisibleProjects } from "@/hooks/use-project";
import { Card, PField, inputCls } from "@/components/kosmo/common";
import {
  PROJECT_DESCRIPTION_MAX_LENGTH,
  PROJECT_MAX_TAGS,
  PROJECT_NAME_MAX_LENGTH,
  PROJECT_NAME_MIN_LENGTH,
} from "@/lib/validation";

function normalizeTag(raw: string): string {
  return raw.trim().toLowerCase().replace(/\s+/g, "-");
}

function mergeTags(base: string[], rawDraft: string): string[] {
  const next = [...base];
  for (const part of rawDraft.split(",")) {
    const clean = normalizeTag(part);
    if (clean && !next.includes(clean)) {
      next.push(clean);
    }
  }
  return next.slice(0, PROJECT_MAX_TAGS);
}

export function ProjectGeneralTab({ projectId }: { projectId: string }) {
  const { t } = useTranslation();
  const project = useProjectById(projectId);
  const allProjects = useVisibleProjects();
  const update = useUpdateProject(projectId);
  const metadataLocked = Boolean(project.metadataLocked);

  const [name, setName] = useState(project.name);
  const [desc, setDesc] = useState(project.description);
  const [tags, setTags] = useState<string[]>(project.tags ?? []);
  const [tagDraft, setTagDraft] = useState("");
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saveSuccess, setSaveSuccess] = useState(false);
  const submittingRef = useRef(false);
  const prevProjectIdRef = useRef(project.id);

  const effectiveTags = tagDraft.trim() ? mergeTags(tags, tagDraft) : tags;
  const trimmedName = name.trim();
  const trimmedDesc = desc.trim();

  const isDuplicateName =
    !metadataLocked &&
    trimmedName.length > 0 &&
    trimmedName.toLowerCase() !== project.name.trim().toLowerCase() &&
    allProjects.some(
      (p) => p.id !== project.id && p.name.trim().toLowerCase() === trimmedName.toLowerCase(),
    );

  const nameError =
    !metadataLocked &&
    (trimmedName.length < PROJECT_NAME_MIN_LENGTH ||
      trimmedName.length > PROJECT_NAME_MAX_LENGTH ||
      isDuplicateName);
  const descError = !metadataLocked && trimmedDesc.length > PROJECT_DESCRIPTION_MAX_LENGTH;

  const isDirty =
    (!metadataLocked &&
      (trimmedName !== project.name.trim() ||
        trimmedDesc !== (project.description || "").trim())) ||
    JSON.stringify(effectiveTags) !== JSON.stringify(project.tags ?? []);

  // Sync on project switch, or when hydrated server fields change while the form has no unsaved edits.
  useEffect(() => {
    const projectSwitched = prevProjectIdRef.current !== project.id;
    if (!projectSwitched && isDirty) return;
    prevProjectIdRef.current = project.id;
    setName(project.name);
    setDesc(project.description);
    setTags(project.tags ?? []);
    if (projectSwitched) {
      setTagDraft("");
      setSaveError(null);
      setSaveSuccess(false);
    }
  }, [project.id, project.name, project.description, project.tags, isDirty]);

  const commitTagDraft = (raw: string) => {
    const merged = mergeTags(tags, raw);
    setTags(merged);
    setTagDraft("");
    setSaveSuccess(false);
  };

  const removeTag = (tagToRemove: string) => {
    setTags((prev) => prev.filter((item) => item !== tagToRemove));
    setSaveSuccess(false);
  };

  const handleSave = async () => {
    if (!isDirty || nameError || descError || update.isPending || submittingRef.current) return;
    submittingRef.current = true;
    setSaveError(null);
    setSaveSuccess(false);
    const nextTags = tagDraft.trim() ? mergeTags(tags, tagDraft) : tags;
    setTags(nextTags);
    setTagDraft("");

    const patch: Partial<{ name: string; description: string; tags: string[] }> = {
      tags: nextTags,
    };
    if (!metadataLocked) {
      patch.name = trimmedName;
      patch.description = trimmedDesc;
    }

    try {
      await update.mutateAsync(patch);
      setSaveSuccess(true);
    } catch (e: unknown) {
      const msg =
        (e as Error)?.message ||
        t("projectSettings.saveError", "No se pudieron guardar los cambios.");
      setSaveError(msg);
    } finally {
      submittingRef.current = false;
    }
  };

  return (
    <div className="max-w-3xl space-y-6">
      <Card>
        <div>
          <h3 className="font-semibold flex items-center gap-2">
            <Wrench className="h-4 w-4 text-indigo-500" />{" "}
            {t("projectSettings.generalInfo", "General information")}
          </h3>
          <p className="mt-1 text-sm text-muted-foreground">
            {t("projectSettings.generalInfoDesc", "Identify and describe the project.")}
          </p>
        </div>

        {metadataLocked && (
          <div className="mt-4 rounded-lg border border-amber-200 dark:border-amber-800/70 bg-amber-50/70 dark:bg-amber-950/30 px-3.5 py-2.5 text-xs text-amber-800 dark:text-amber-300 flex items-start gap-2">
            <AlertCircle className="h-4 w-4 shrink-0 mt-0.5 text-amber-600 dark:text-amber-400" />
            <span>
              {t(
                "projectSettings.metadataLockedHint",
                "El nombre y la descripción quedan en solo lectura una vez iniciada la generación del proyecto. Aún puedes editar sus etiquetas.",
              )}
            </span>
          </div>
        )}

        <div className="mt-5">
          <PField label={t("projectSettings.projectName", "Project name")}>
            <input
              value={name}
              disabled={metadataLocked}
              onChange={(e) => {
                setName(e.target.value);
                setSaveError(null);
                setSaveSuccess(false);
              }}
              className={`${inputCls} disabled:opacity-65 disabled:cursor-not-allowed`}
            />
            <div className="mt-1 flex items-center justify-between gap-2">
              <span className="text-[11px] text-rose-600 dark:text-rose-400 font-medium">
                {!metadataLocked && isDuplicateName
                  ? t(
                      "newProject.projectNameExists",
                      "Ya tienes un proyecto activo con este nombre.",
                    )
                  : !metadataLocked && trimmedName.length < 2
                    ? t("newProject.nameMinLength", "Mínimo 2 caracteres.")
                    : trimmedName.length > 120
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
          </PField>
        </div>

        <div className="mt-4">
          <PField label={t("projectSettings.description", "Project description")}>
            <ProjectDescriptionEditor
              value={desc}
              disabled={metadataLocked}
              onChange={(val) => {
                setDesc(val);
                setSaveError(null);
                setSaveSuccess(false);
              }}
              maxLength={2000}
              resetKey={project.id}
            />
            {descError && (
              <p className="mt-1 text-[11px] text-rose-600 dark:text-rose-400 font-medium">
                {t("newProject.ideaMaxLength", "La descripción no puede superar 2000 caracteres.")}
              </p>
            )}
          </PField>
        </div>

        <div className="mt-4">
          <PField label={t("projectSettings.tags", "Etiquetas")}>
            <div className="mt-1 flex flex-wrap items-center gap-1.5 rounded-md border border-border bg-card px-2.5 py-2 focus-within:border-indigo-500 focus-within:ring-2 focus-within:ring-indigo-500/20">
              {tags.map((tag) => (
                <span
                  key={tag}
                  className="inline-flex items-center gap-1 rounded-full bg-indigo-50 dark:bg-indigo-950/60 border border-indigo-200 dark:border-indigo-800 px-2.5 py-0.5 text-xs font-medium text-indigo-700 dark:text-indigo-300"
                >
                  <span>{tag}</span>
                  <button
                    type="button"
                    onClick={() => removeTag(tag)}
                    aria-label={`${t("common.remove", "Quitar")} ${tag}`}
                    className="text-indigo-500 hover:text-indigo-800 dark:hover:text-indigo-100 cursor-pointer"
                  >
                    <X className="h-3 w-3" />
                  </button>
                </span>
              ))}
              <input
                value={tagDraft}
                disabled={tags.length >= 12}
                onChange={(e) => {
                  const raw = e.target.value;
                  if (raw.includes(",")) {
                    commitTagDraft(raw);
                  } else {
                    setTagDraft(raw);
                    setSaveSuccess(false);
                  }
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === ",") {
                    e.preventDefault();
                    if (tagDraft.trim()) commitTagDraft(tagDraft);
                  } else if (e.key === "Backspace" && !tagDraft && tags.length > 0) {
                    removeTag(tags[tags.length - 1]);
                  }
                }}
                onBlur={() => {
                  if (tagDraft.trim()) commitTagDraft(tagDraft);
                }}
                placeholder={
                  tags.length >= 12
                    ? t("projectSettings.tagsLimitReached", "Máximo 12 etiquetas")
                    : t("projectSettings.tagsChipPlaceholder", "Escribe y presiona Enter o coma…")
                }
                className="min-w-[160px] flex-1 bg-transparent text-sm focus:outline-none disabled:cursor-not-allowed"
              />
            </div>
          </PField>
        </div>
      </Card>

      <Card>
        <ProjectLanguageField
          id="project-content-language"
          value={project.contentLanguage ?? "es"}
          disabled={update.isPending || !project.name}
          onChange={(targetLanguage) => {
            if (targetLanguage === (project.contentLanguage ?? "es")) return;
            // Preserve the persisted selection until consent and translation succeed.
            window.dispatchEvent(
              new CustomEvent("kosmo:translate-project", {
                detail: { projectId, targetLanguage, intent: "project-language" },
              }),
            );
          }}
          existingProject
        />
      </Card>

      {saveError && (
        <div
          role="alert"
          className="rounded-xl border border-rose-200 bg-rose-50 dark:border-rose-900 dark:bg-rose-950/40 px-4 py-3 flex items-center gap-2.5 text-xs text-rose-800 dark:text-rose-200"
        >
          <AlertCircle className="h-4 w-4 shrink-0 text-rose-600 dark:text-rose-400" />
          <span>{saveError}</span>
        </div>
      )}

      <div className="flex items-center justify-between gap-4">
        <div className="text-xs">
          {saveSuccess ? (
            <span className="inline-flex items-center gap-1.5 font-medium text-emerald-600 dark:text-emerald-400">
              <CheckCircle2 className="h-4 w-4" />
              {t("projectSettings.changesSaved", "Cambios guardados.")}
            </span>
          ) : isDirty ? (
            <span className="text-amber-600 dark:text-amber-400 font-medium">
              {t("editor.unsavedChanges", "Cambios sin guardar")}
            </span>
          ) : (
            <span className="text-muted-foreground">
              {t("projectSettings.upToDate", "Todos los cambios están guardados.")}
            </span>
          )}
        </div>
        <button
          type="button"
          onClick={handleSave}
          disabled={!isDirty || nameError || descError || update.isPending}
          className="inline-flex items-center gap-1.5 rounded-md bg-indigo-600 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer"
        >
          <Save className="h-4 w-4" />{" "}
          {update.isPending
            ? t("common.saving", "Saving...")
            : t("common.saveChanges", "Save changes")}
        </button>
      </div>
    </div>
  );
}
