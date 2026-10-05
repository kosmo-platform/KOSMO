import { Cpu, PlugZap } from "lucide-react";
import type { ProviderKey } from "@/lib/types";
import { MODEL_PROVIDER_KEYS } from "@/lib/constants";
import { Card } from "@/components/kosmo/common";
import { useApiKeys } from "@/hooks/use-api-keys";
import { ProviderKeyCard } from "@/components/kosmo/settings/ProviderKeyCard";
import { GitHubOAuthCard } from "@/components/kosmo/settings/GitHubOAuthCard";
import { useTranslation } from "react-i18next";

function ProviderSection({
  title,
  description,
  providers,
  icon,
}: {
  title: string;
  description: string;
  providers: ProviderKey[];
  icon: React.ReactNode;
}) {
  const { keys, saveKey, deleteKey, testKey, revealKey } = useApiKeys();
  return (
    <div>
      <h3 className="font-semibold flex items-center gap-2">
        {icon} {title}
      </h3>
      <p className="mt-1 text-sm text-muted-foreground">{description}</p>
      <div className="mt-5 space-y-4">
        {providers.map((provider) => (
          <ProviderKeyCard
            key={provider}
            provider={provider}
            savedKey={keys[provider] ?? ""}
            onSave={(key) => saveKey(provider, key)}
            onDelete={() => deleteKey(provider)}
            onTest={(key?) => testKey(provider, key)}
            onReveal={() => revealKey(provider)}
          />
        ))}
      </div>
    </div>
  );
}

export function ApiKeysTab() {
  const { t } = useTranslation();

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
          providers={MODEL_PROVIDER_KEYS}
          icon={<Cpu className="h-4 w-4 text-indigo-500" />}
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
