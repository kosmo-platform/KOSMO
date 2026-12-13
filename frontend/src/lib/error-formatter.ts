/**
 * Formateador y normalizador de errores de proveedores LLM en el Frontend.
 * Garantiza que nunca se muestren diccionarios crudos de Python, volcados JSON
 * o trazas de excepción ininteligibles en la interfaz de usuario de KOSMO.
 */

export interface FormattedLLMError {
  code: string;
  provider: string;
  providerLabel: string;
  title: string;
  description: string;
  billingUrl?: string;
  technicalDetail?: string;
}

const PROVIDER_ALIASES: Record<string, string> = {
  google_genai: "google",
};

type CatalogMeta = { label?: string; billingUrl?: string };

function resolveProviderMeta(
  providerKey: string,
  catalog?: Record<string, CatalogMeta>,
): CatalogMeta | undefined {
  if (!catalog || !providerKey) return undefined;
  const canonical = PROVIDER_ALIASES[providerKey] ?? providerKey;
  return catalog[canonical] ?? catalog[providerKey];
}

/**
 * Normaliza cualquier error recibido por SSE, HTTP o estado de React en un objeto
 * legible, estilizado y adaptado al idioma activo (Español o Inglés).
 */
export function formatLLMError(
  err: unknown,
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  t: any,
  lang: string = "es",
  catalog?: Record<string, CatalogMeta>,
): FormattedLLMError {
  if (!err) {
    return {
      code: "unknown_error",
      provider: "",
      providerLabel: "IA",
      title: t("workspace.errorGenericTitle", "Error de generación"),
      description: t(
        "workspace.errorGeneric",
        "Ocurrió un error inesperado durante la generación.",
      ),
    };
  }

  // 1. Si el backend envió un objeto normalizado
  if (typeof err === "object" && err !== null && "code" in err) {
    const rawObj = err as {
      code?: string;
      provider?: string;
      provider_label?: string;
      billing_url?: string;
      title_es?: string;
      title_en?: string;
      description_es?: string;
      description_en?: string;
      technical_detail?: string;
      message?: string;
    };

    const code = rawObj.code || "unknown_error";
    const providerKey = (rawObj.provider || "").toLowerCase();
    const meta = resolveProviderMeta(providerKey, catalog);
    const providerLabel = rawObj.provider_label || meta?.label || rawObj.provider || "IA";
    const billingUrl =
      code === "insufficient_balance" ? rawObj.billing_url || meta?.billingUrl : undefined;

    const isEnglish = (lang || "").startsWith("en");

    // Título y descripción con prioridad: texto del backend según idioma -> traducción i18n -> fallback
    let title = isEnglish ? rawObj.title_en : rawObj.title_es;
    let description = isEnglish ? rawObj.description_en : rawObj.description_es;

    if (!title) {
      if (code === "insufficient_balance") {
        title = t("workspace.errorInsufficientBalanceTitle", "Saldo o créditos agotados");
      } else if (code === "rate_limit") {
        title = t("workspace.errorRateLimitTitle", "Límite de solicitudes alcanzado");
      } else if (code === "invalid_key") {
        title = t("workspace.errorInvalidKeyTitle", "API Key inválida o no autorizada");
      } else if (code === "model_not_found") {
        title = t("workspace.errorModelNotFoundTitle", "Modelo no disponible");
      } else if (code === "network_error") {
        title = t("workspace.errorNetworkTitle", "Error de conexión");
      } else if (code === "provider_unavailable") {
        title = t(
          "workspace.errorProviderUnavailableTitle",
          "Proveedor temporalmente no disponible",
        );
      } else {
        title = t("workspace.errorGenericTitle", "Error de generación");
      }
    }

    if (!description) {
      if (code === "insufficient_balance") {
        description = t(
          "workspace.errorInsufficientBalanceDesc",
          "Tu cuenta de {{provider}} no tiene saldo o créditos suficientes. Recarga tu balance en el portal de facturación o configura otra API Key.",
          { provider: providerLabel },
        );
      } else if (code === "rate_limit") {
        description = t(
          "workspace.errorRateLimitDesc",
          "Has alcanzado el límite de peticiones por minuto (Rate Limit) de {{provider}}.",
          { provider: providerLabel },
        );
      } else if (code === "invalid_key") {
        description = t(
          "workspace.errorInvalidKeyDesc",
          "La API Key de {{provider}} es inválida o no tiene permisos.",
          { provider: providerLabel },
        );
      } else if (code === "network_error") {
        description = t(
          "workspace.errorNetworkDesc",
          "No fue posible conectar con los servidores de {{provider}}.",
          { provider: providerLabel },
        );
      } else {
        description =
          rawObj.message ||
          t("workspace.errorGeneric", "Ocurrió un error inesperado durante la generación.");
      }
    }

    return {
      code,
      provider: providerKey,
      providerLabel,
      title: title || t("workspace.errorGenericTitle", "Error de generación"),
      description: description || t("workspace.errorGeneric", "Ocurrió un error inesperado."),
      billingUrl,
      technicalDetail: rawObj.technical_detail || undefined,
    };
  }

  // 2. Si el error es un string o Error crudo (defensa en profundidad del frontend)
  const rawString = typeof err === "string" ? err : (err as Error)?.message || JSON.stringify(err);

  const lower = rawString.toLowerCase();

  // Detectar proveedor dinámicamente desde el catálogo cargado
  const catalogKeys = Object.keys(catalog ?? {}).filter((k) => k !== "github");
  let detectedProvider = catalogKeys.find((k) => lower.includes(k.toLowerCase())) ?? "";
  if (!detectedProvider) {
    if (lower.includes("claude")) detectedProvider = "anthropic";
    else if (lower.includes("gemini")) detectedProvider = "google";
  }

  const meta = resolveProviderMeta(detectedProvider, catalog);
  const providerLabel = meta?.label || (detectedProvider ? detectedProvider : "IA");
  const billingUrl = meta?.billingUrl;

  // Extraer mensaje limpio eliminando diccionarios de python {'error': ...}
  let cleanDetail: string;
  const matchMsg =
    rawString.match(/'message':\s*'([^']+)'/) || rawString.match(/"message":\s*"([^"]+)"/);
  if (matchMsg && matchMsg[1]) {
    cleanDetail = matchMsg[1];
  } else {
    // Limpieza general
    cleanDetail = rawString
      .replace(/^Error al invocar el proveedor de IA \([^)]+\):\s*/i, "")
      .replace(/^Error code:\s*\d+\s*-\s*/i, "")
      .replace(/\[links\s*\{[^}]+\}\]/g, "")
      .replace(/\{.*\}$/, "")
      .trim();
  }

  // Si cleanDetail quedó como JSON o dict, vaciarlo
  if (cleanDetail.startsWith("{") && cleanDetail.endsWith("}")) {
    cleanDetail = "";
  }

  // Clasificación por patrones en el texto crudo
  let code = "unknown_error";
  if (
    lower.includes("insufficient_quota") ||
    lower.includes("credit_balance_exhausted") ||
    lower.includes("credit_balance_too_low") ||
    lower.includes("insufficient balance") ||
    lower.includes("no credits remaining") ||
    lower.includes("code: 402")
  ) {
    code = "insufficient_balance";
  } else if (
    lower.includes("rate limit") ||
    lower.includes("rate_limit") ||
    lower.includes("too many requests") ||
    lower.includes("resource has been exhausted") ||
    lower.includes("code: 429")
  ) {
    code = "rate_limit";
  } else if (
    lower.includes("invalid_api_key") ||
    lower.includes("incorrect api key") ||
    lower.includes("authentication fails") ||
    lower.includes("api key not valid") ||
    lower.includes("code: 401") ||
    lower.includes("code: 403")
  ) {
    code = "invalid_key";
  } else if (
    lower.includes("connecterror") ||
    lower.includes("timeout") ||
    lower.includes("network")
  ) {
    code = "network_error";
  }

  const isEnglish = (lang || "").startsWith("en");

  let title = t("workspace.errorGenericTitle", "Error de generación");
  let description = t(
    "workspace.errorGeneric",
    "Ocurrió un error inesperado durante la generación.",
  );

  if (code === "insufficient_balance") {
    title = t("workspace.errorInsufficientBalanceTitle", "Saldo o créditos agotados");
    description = t(
      "workspace.errorInsufficientBalanceDesc",
      isEnglish
        ? "Your {{provider}} account does not have enough balance or credits. Please add credits at the billing portal or configure another API Key."
        : "Tu cuenta de {{provider}} no tiene saldo o créditos suficientes. Recarga tu balance en el portal de facturación o configura otra API Key.",
      { provider: providerLabel },
    );
  } else if (code === "rate_limit") {
    title = t("workspace.errorRateLimitTitle", "Límite de solicitudes alcanzado");
    description = t(
      "workspace.errorRateLimitDesc",
      isEnglish
        ? "You have reached the requests-per-minute limit for {{provider}}. Please wait a moment before trying again."
        : "Has alcanzado el límite de peticiones por minuto (Rate Limit) de {{provider}}. Por favor espera unos momentos antes de reintentar.",
      { provider: providerLabel },
    );
  } else if (code === "invalid_key") {
    title = t("workspace.errorInvalidKeyTitle", "API Key inválida o no autorizada");
    description = t(
      "workspace.errorInvalidKeyDesc",
      isEnglish
        ? "The API Key for {{provider}} is incorrect or lacks required permissions."
        : "La API Key para {{provider}} es incorrecta o no tiene permisos.",
      { provider: providerLabel },
    );
  } else if (code === "network_error") {
    title = t("workspace.errorNetworkTitle", "Error de conexión");
    description = t(
      "workspace.errorNetworkDesc",
      isEnglish
        ? "Could not connect to {{provider}} servers. Please check your internet or VPN connection."
        : "No fue posible conectar con los servidores de {{provider}}. Revisa tu conexión a internet o VPN.",
      { provider: providerLabel },
    );
  }

  return {
    code,
    provider: detectedProvider,
    providerLabel,
    title,
    description,
    billingUrl: code === "insufficient_balance" ? billingUrl : undefined,
    technicalDetail: cleanDetail || undefined,
  };
}
