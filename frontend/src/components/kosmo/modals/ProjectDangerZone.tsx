import { useState } from "react";
import { AlertTriangle, RefreshCw, Trash2 } from "lucide-react";
import { useDeletedProjects, useProjectById } from "@/hooks/use-project";

import { Card } from "@/components/kosmo/common";

import { useTranslation } from "react-i18next";

export function ProjectDangerZone({
  projectId,
  onDeleted,
}: {
  projectId: string;
  onDeleted: (projectName: string) => void;
}) {
  const { t } = useTranslation();
  const project = useProjectById(projectId);
  const [deleted, setDeleted] = useDeletedProjects();
  const [confirm, setConfirm] = useState("");
  const [isDeleting, setIsDeleting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const canDelete = !!project.name && confirm.trim() === project.name;

  const handleDelete = async () => {
    if (!canDelete || isDeleting) return;
    setIsDeleting(true);
    setErrorMsg(null);

    try {
      await setDeleted([...deleted, projectId]);
      const pName = project.name || t("projectSettings.projectFallbackName", "Project");
      onDeleted(pName);
    } catch (err) {
      console.error("Error soft-deleting project in backend:", err);
      setErrorMsg(
        (err as Error)?.message ||
          t("projectSettings.deleteError", "No se pudo eliminar el proyecto. Inténtalo de nuevo."),
      );
      setIsDeleting(false);
    }
  };

  return (
    <div className="max-w-3xl">
      {/* Deleting Progress Modal Overlay */}
      {isDeleting && (
        <div className="fixed inset-0 z-[9999] flex items-center justify-center bg-slate-900/60 backdrop-blur-sm animate-in fade-in duration-200">
          <div className="w-full max-w-md rounded-2xl border border-border bg-card p-6 shadow-2xl flex flex-col items-center text-center animate-in zoom-in-95 duration-200">
            <div className="relative mb-4 flex h-14 w-14 items-center justify-center rounded-2xl bg-red-50 text-red-600 dark:bg-red-950/50">
              <RefreshCw className="h-7 w-7 animate-spin text-red-600" />
            </div>
            <h3 className="text-lg font-bold text-slate-800 dark:text-slate-100">
              {t("projectSettings.deletingProject", "Deleting project...")}
            </h3>
            <p className="mt-1.5 text-sm text-slate-500 dark:text-slate-400">
              {t(
                "projectSettings.deletingProjectDesc",
                "Deleting documents, specifications, and data for",
              )}{" "}
              <span className="font-semibold text-slate-700 dark:text-slate-200">
                {project.name}
              </span>
              .
            </p>
            <div className="mt-5 w-full bg-slate-100 dark:bg-slate-800 rounded-full h-1.5 overflow-hidden">
              <div className="bg-red-500 h-full w-full animate-pulse" />
            </div>
          </div>
        </div>
      )}

      <Card className="border-red-200 bg-red-50/40">
        <h3 className="font-semibold flex items-center gap-2 text-red-700">
          <AlertTriangle className="h-4 w-4" /> {t("projectSettings.dangerZone", "Danger Zone")}
        </h3>
        <p className="mt-2 text-sm text-red-700/80">
          {t(
            "projectSettings.deleteProjectDesc",
            "Deleting this project will remove all its specs, documents, agent configuration, and associated prompts. This action cannot be undone.",
          )}
        </p>
        <div className="mt-5">
          <label className="block mb-1.5 text-xs font-medium text-red-700">
            {t("projectSettings.typeToConfirm", "Type")}{" "}
            <span className="font-mono font-semibold">{project.name}</span>{" "}
            {t("projectSettings.toConfirm", "to confirm")}
          </label>
          <input
            value={confirm}
            onChange={(e) => setConfirm(e.target.value)}
            placeholder={project.name}
            disabled={isDeleting}
            className="mt-1 w-full max-w-sm rounded-md border border-red-200 bg-card px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-red-500/30 focus:border-red-500 disabled:opacity-50"
          />
        </div>
        {errorMsg && (
          <p className="mt-3 text-xs font-medium text-red-700 bg-red-100/80 border border-red-200 rounded-md px-3 py-2">
            {errorMsg}
          </p>
        )}
        <div className="mt-5 flex justify-end">
          <button
            onClick={handleDelete}
            disabled={!canDelete || isDeleting}
            className="inline-flex items-center gap-1.5 rounded-md bg-red-600 px-3.5 py-2 text-sm font-semibold text-white shadow-sm hover:bg-red-700 disabled:opacity-40 disabled:cursor-not-allowed transition"
          >
            {isDeleting ? (
              <RefreshCw className="h-4 w-4 animate-spin" />
            ) : (
              <Trash2 className="h-4 w-4" />
            )}
            {isDeleting
              ? t("projectSettings.deleting", "Deleting...")
              : t("projectSettings.deleteProject", "Delete project")}
          </button>
        </div>
      </Card>
    </div>
  );
}
