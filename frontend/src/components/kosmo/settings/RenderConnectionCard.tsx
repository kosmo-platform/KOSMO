import { useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Rocket } from "lucide-react";
import { useTranslation } from "react-i18next";
import { useApiKeys } from "@/hooks/use-api-keys";

export function RenderConnectionCard() {
  const { t } = useTranslation();
  const { keys, saveKey, deleteKey } = useApiKeys();
  const queryClient = useQueryClient();
  const [key, setKey] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");

  async function changeConnection(event?: FormEvent<HTMLFormElement>) {
    event?.preventDefault();
    setPending(true);
    setError("");
    try {
      if (event) {
        await saveKey("render", key.trim());
        setKey("");
      } else {
        await deleteKey("render");
      }
      await queryClient.invalidateQueries({ queryKey: ["project_deployment"] });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : t("renderDeployment.connectionError"));
    } finally {
      setPending(false);
    }
  }

  return (
    <section className="rounded-xl border border-border bg-card p-5 shadow-sm space-y-3">
      <div className="flex items-center gap-2">
        <Rocket className="h-5 w-5 text-violet-500" />
        <h4 className="font-semibold">Render</h4>
        {keys.render && (
          <span className="text-xs text-emerald-700 dark:text-emerald-400">
            {t("globalSettings.connected")}
          </span>
        )}
      </div>
      <p className="text-xs text-muted-foreground">{t("renderDeployment.connectionHelp")}</p>
      <form className="flex flex-wrap items-end gap-2" onSubmit={changeConnection}>
        <label className="min-w-48 flex-1 space-y-1">
          <span className="block text-xs font-medium">{t("renderDeployment.apiKey")}</span>
          <input
            className="w-full rounded-md border border-border bg-background p-2 text-sm"
            type="password"
            autoComplete="off"
            value={key}
            maxLength={512}
            onChange={(event) => setKey(event.target.value)}
          />
        </label>
        <button
          type="submit"
          disabled={!key.trim() || pending}
          className="rounded-md bg-primary px-3 py-2 text-sm text-primary-foreground disabled:opacity-50"
        >
          {t("renderDeployment.connect")}
        </button>
        {keys.render && (
          <button
            type="button"
            disabled={pending}
            onClick={() => void changeConnection()}
            className="rounded-md border border-border px-3 py-2 text-sm"
          >
            {t("renderDeployment.disconnect")}
          </button>
        )}
      </form>
      {error && (
        <p role="alert" className="text-xs text-destructive">
          {error}
        </p>
      )}
    </section>
  );
}
