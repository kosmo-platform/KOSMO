import { AlertTriangle, Cpu, PlugZap, RefreshCw } from "lucide-react";
import type { ProviderKey } from "@/lib/types";
import { Card } from "@/components/kosmo/common";
import { useApiKeys } from "@/hooks/use-api-keys";
import { getModelProviderKeys, useProviderCatalogState } from "@/hooks/use-provider-catalog";
import { ProviderKeyCard } from "@/components/kosmo/settings/ProviderKeyCard";
import { GitHubOAuthCard } from "@/components/kosmo/settings/GitHubOAuthCard";
import { useTranslation } from "react-i18next";

function ProviderSection({
  title,
  description,
  providers,
  icon,
  isLoading,
  isError,
  onRetry,
}: {
  title: string;
  description: string;
  providers: ProviderKey[];
  icon: React.ReactNode;
  isLoading?: boolean;
  isError?: boolean;
  onRetry?: () => void;
}) {
  const { t } = useTranslation();
  const { keys, saveKey, deleteKey, testKey, revealKey } = useApiKeys();
  return (
    <div>
      <h3 className="font-semibold flex items-center gap-2">
        {icon} {title}
      </h3>
      <p className="mt-1 text-sm text-muted-foreground">{description}</p>
      <div className="mt-5 space-y-4">
        {isLoading && providers.length === 0 ? (
          <div className="space-y-3" aria-busy="true">
            {[1, 2].map((idx) => (
              <div
                key={idx}
                className="h-28 animate-pulse rounded-xl border border-border bg-muted/40"
              />
            ))}
          </div>
        ) : isError && providers.length === 0 ? (
          <div className="flex items-center justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50/70 p-4 text-xs text-amber-800 dark:border-amber-900/50 dark:bg-amber-950/30 dark:text-amber-200">
            <div className="flex items-center gap-2">
              <AlertTriangle className="h-4 w-4 shrink-0" />
              <span>
                {t(
                  "globalSettings.catalogLoadError",
                  "No se pudo cargar el catálogo de proveedores.",
                )}
              </span>
            </div>
            {onRetry && (
              <button
                type="button"
                onClick={onRetry}
                className="inline-flex items-center gap-1 rounded-md border border-amber-300 bg-white px-2.5 py-1 font-medium text-amber-900 hover:bg-amber-100 dark:border-amber-800 dark:bg-amber-900/40 dark:text-amber-100"
              >
                <RefreshCw className="h-3 w-3" />
                {t("common.retry", "Reintentar")}
              </button>
            )}
          </div>
        ) : (
          providers.map((provider) => (
            <ProviderKeyCard
              key={provider}
              provider={provider}
              savedKey={keys[provider] ?? ""}
              onSave={(key) => saveKey(provider, key)}
              onDelete={() => deleteKey(provider)}
              onTest={(key?) => testKey(provider, key)}
              onReveal={() => revealKey(provider)}
            />
          ))
        )}
      </div>
    </div>
  );
}

export function ApiKeysTab() {
  const { t } = useTranslation();
  const { catalog, isLoading, isError, refetch } = useProviderCatalogState();
  const modelProviders = getModelProviderKeys(catalog);

  return (
    <div className="max-w-2xl space-y-6">
      <Card>
        <p className="mb-4 rounded-lg bg-indigo-50 p-3 text-xs text-indigo-700 dark:bg-indigo-950/40 dark:text-indigo-300">
          {t("modelGuide.autoConfiguration")}
        </p>
        <ProviderSection
          title={t("globalSettings.modelProviders", "Proveedores de modelos")}
          description={t(
            "globalSettings.modelProvidersDesc",
            "Registra las API Keys de los proveedores. Solo los proveedores con clave podrán usarse al asignar agentes.",
          )}
          providers={modelProviders}
          icon={<Cpu className="h-4 w-4 text-indigo-500" />}
          isLoading={isLoading}
          isError={isError}
          onRetry={() => {
            void refetch();
          }}
        />
      </Card>

      <Card>
        <div>
          <h3 className="font-semibold flex items-center gap-2">
            <PlugZap className="h-4 w-4 text-violet-500" />{" "}
            {t("globalSettings.integrations", "Integraciones")}
          </h3>
          <p className="mt-1 text-sm text-muted-foreground">
            {t(
              "globalSettings.integrationsDesc",
              "Conexión con GitHub para sincronización de especificaciones y subida automática del código generado.",
            )}
          </p>
          <div className="mt-5">
            <GitHubOAuthCard />
          </div>
        </div>
      </Card>
    </div>
  );
}
