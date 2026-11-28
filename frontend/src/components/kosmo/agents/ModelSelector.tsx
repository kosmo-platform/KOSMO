import { useId, useState, useRef, useEffect, useMemo } from "react";
import { ChevronDown, Edit3, List, Search, Check, X, Sparkles, Brain } from "lucide-react";
import type { TFunction } from "i18next";
import { useTranslation } from "react-i18next";
import type { CatalogEntry } from "@/hooks/use-provider-catalog";
import { formatUsdRate } from "./ProviderPricingCatalog";

function formatCompactPrice(
  inPrice: number | undefined,
  outPrice: number | undefined,
  t: TFunction,
): string | null {
  if (typeof inPrice !== "number" || typeof outPrice !== "number") return null;
  return t("modelSelector.priceCompact", {
    in: formatUsdRate(inPrice),
    out: formatUsdRate(outPrice),
  });
}

function resolveModelDetails(details: CatalogEntry["modelDetails"], modelName: string) {
  if (!details || !modelName) return undefined;
  if (details[modelName]) return details[modelName];
  const lower = modelName.trim().toLowerCase();
  if (!lower) return undefined;
  const exactCi = Object.entries(details).find(([k]) => k.toLowerCase() === lower);
  if (exactCi) {
    const [, detail] = exactCi;
    if (detail?.alias_for && details[detail.alias_for]) {
      return { ...details[detail.alias_for], ...detail };
    }
    return detail;
  }
  const prefixMatch = Object.entries(details)
    .filter(([k]) => {
      const kl = k.toLowerCase();
      return lower.startsWith(`${kl}-`) || lower.startsWith(`${kl}.`) || lower.startsWith(`${kl}:`);
    })
    .sort((a, b) => b[0].length - a[0].length)[0];
  return prefixMatch?.[1];
}

export function ModelSelector({
  entry,
  value,
  disabled,
  onChange,
}: {
  entry?: CatalogEntry;
  value: string;
  disabled?: boolean;
  onChange: (model: string) => void;
}) {
  const { t, i18n } = useTranslation();
  const id = useId();
  const [customMode, setCustomMode] = useState(false);
  const [isOpen, setIsOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");

  const dropdownRef = useRef<HTMLDivElement>(null);
  const searchInputRef = useRef<HTMLInputElement>(null);

  const details = entry?.modelDetails;
  const selected = resolveModelDetails(details, value);
  const models = useMemo(
    () => (entry?.models ?? []).filter((model) => !details?.[model]?.alias_for || model === value),
    [entry?.models, details, value],
  );

  // Filtrado reactivo de modelos por búsqueda en tiempo real
  const filteredModels = useMemo(() => {
    if (!searchQuery.trim()) return models;
    const q = searchQuery.toLowerCase().trim();
    return models.filter((m) => m.toLowerCase().includes(q));
  }, [models, searchQuery]);

  // Enfocar input de búsqueda al abrir el popover
  useEffect(() => {
    if (isOpen && searchInputRef.current) {
      searchInputRef.current.focus();
    }
  }, [isOpen]);

  // Cerrar al hacer clic afuera o con Escape
  useEffect(() => {
    if (!isOpen) return;

    function handleClickOutside(event: MouseEvent) {
      if (dropdownRef.current && !dropdownRef.current.contains(event.target as Node)) {
        setIsOpen(false);
      }
    }

    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setIsOpen(false);
      }
    }

    document.addEventListener("mousedown", handleClickOutside);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("mousedown", handleClickOutside);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [isOpen]);

  const displayLabel = value
    ? value
    : disabled
      ? t("modelSelector.disabledNoKey", "Configura una API key para este proveedor")
      : t("modelSelector.selectModel", "Seleccionar modelo...");

  return (
    <div>
      <div className="mb-1 flex items-center justify-between">
        <label htmlFor={id} className="block text-[11px] font-medium text-muted-foreground">
          {t("globalSettings.model")}
        </label>
        <button
          type="button"
          onClick={() => {
            setCustomMode(!customMode);
            setIsOpen(false);
          }}
          disabled={disabled}
          className="inline-flex items-center gap-1 text-[10px] text-muted-foreground hover:text-foreground transition disabled:opacity-50 cursor-pointer"
          title={
            customMode
              ? t("modelSelector.backToList", "Volver a la lista de modelos")
              : t("modelSelector.enterCustomModel", "Ingresar modelo personalizado")
          }
        >
          {customMode ? (
            <>
              <List className="h-3 w-3" />
              <span>{t("modelSelector.listMode", "Lista")}</span>
            </>
          ) : (
            <>
              <Edit3 className="h-3 w-3" />
              <span>{t("modelSelector.customMode", "Personalizado")}</span>
            </>
          )}
        </button>
      </div>

      {customMode ? (
        <input
          id={id}
          type="text"
          value={value}
          disabled={disabled}
          placeholder={t(
            "modelSelector.searchPlaceholder",
            "ej. gpt-4.5-preview o deepseek-reasoner",
          )}
          onChange={(event) => onChange(event.target.value)}
          onBlur={(event) => {
            const trimmed = event.target.value.trim();
            if (trimmed !== event.target.value) {
              onChange(trimmed);
            }
          }}
          className="w-full rounded-lg border border-border bg-card py-2 px-3 text-xs text-foreground shadow-2xs transition focus:border-violet-500 focus:outline-none focus:ring-2 focus:ring-violet-500/20 disabled:cursor-not-allowed disabled:opacity-50"
        />
      ) : (
        <div className="relative" ref={dropdownRef}>
          {/* Botón Disparador del Combobox */}
          <button
            id={id}
            type="button"
            disabled={disabled}
            onClick={() => setIsOpen((prev) => !prev)}
            aria-expanded={isOpen}
            aria-haspopup="listbox"
            className={`w-full flex items-center justify-between rounded-lg border border-border bg-card py-2 px-3 text-xs text-foreground shadow-2xs transition focus:border-violet-500 focus:outline-none focus:ring-2 focus:ring-violet-500/20 disabled:cursor-not-allowed disabled:opacity-50 text-left ${
              disabled ? "cursor-not-allowed" : "cursor-pointer"
            } ${isOpen ? "border-violet-500 ring-2 ring-violet-500/20" : ""}`}
          >
            <div className="flex items-center gap-2 min-w-0 pr-2">
              <span className={`truncate ${!value ? "text-muted-foreground" : "font-medium"}`}>
                {displayLabel}
              </span>
              {selected?.is_reasoning && (
                <span className="shrink-0 inline-flex items-center gap-1 rounded-full px-1.5 py-0.5 text-[9px] font-medium bg-purple-100 text-purple-700 dark:bg-purple-950/70 dark:text-purple-300">
                  <Brain className="h-2.5 w-2.5" />
                  <span>{t("modelSelector.reasoning", "Razonamiento")}</span>
                </span>
              )}
              {(() => {
                const triggerPrice = formatCompactPrice(
                  selected?.input_price,
                  selected?.output_price,
                  t,
                );
                return triggerPrice ? (
                  <span className="shrink-0 text-[10px] font-mono tabular-nums text-muted-foreground">
                    {triggerPrice}
                  </span>
                ) : null;
              })()}
            </div>
            <ChevronDown
              className={`h-3.5 w-3.5 text-muted-foreground transition-transform duration-200 shrink-0 ${
                isOpen ? "rotate-180 text-violet-600 dark:text-violet-400" : ""
              }`}
            />
          </button>

          {/* Popover Flotante con Búsqueda y Scroll Limitado */}
          {isOpen && !disabled && (
            <div
              className="absolute z-50 mt-1.5 w-full rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-xl overflow-hidden animate-in fade-in zoom-in-95 duration-150"
              role="listbox"
            >
              {/* Barra de Búsqueda */}
              <div className="p-2 border-b border-border/60 bg-slate-50/70 dark:bg-slate-900/70">
                <div className="relative flex items-center">
                  <Search className="h-3.5 w-3.5 text-muted-foreground absolute left-2.5 pointer-events-none" />
                  <input
                    ref={searchInputRef}
                    type="text"
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    placeholder={t("modelSelector.searchPlaceholder", "Buscar modelo...")}
                    className="w-full rounded-md border border-border bg-white dark:bg-slate-800 py-1.5 pl-8 pr-7 text-xs text-foreground placeholder:text-muted-foreground focus:border-violet-500 focus:outline-none focus:ring-1 focus:ring-violet-500"
                  />
                  {searchQuery && (
                    <button
                      type="button"
                      onClick={() => setSearchQuery("")}
                      className="absolute right-2 p-0.5 text-muted-foreground hover:text-foreground cursor-pointer"
                    >
                      <X className="h-3 w-3" />
                    </button>
                  )}
                </div>
              </div>

              {/* Lista Scrollable con max-h-60 */}
              <div className="max-h-52 overflow-y-auto p-1 text-xs overscroll-contain [scrollbar-width:thin] [scrollbar-color:rgba(139,92,246,0.3)_transparent]">
                {/* Si el valor guardado no está en el catálogo */}
                {value && !models.includes(value) && (
                  <button
                    type="button"
                    onClick={() => {
                      onChange(value);
                      setIsOpen(false);
                      setSearchQuery("");
                    }}
                    className="w-full flex items-center justify-between rounded-lg px-2.5 py-1.5 text-left text-xs bg-violet-50/50 dark:bg-violet-950/30 text-foreground hover:bg-violet-100/70 dark:hover:bg-violet-950/60 transition cursor-pointer"
                  >
                    <div className="min-w-0 pr-2">
                      <div className="font-medium truncate">{value}</div>
                      <div className="text-[10px] text-muted-foreground">
                        {t("modelSelector.savedModel", "modelo guardado")}
                      </div>
                    </div>
                    <Check className="h-3.5 w-3.5 text-violet-600 dark:text-violet-400 shrink-0" />
                  </button>
                )}

                {/* Lista de Modelos Filtrados */}
                {filteredModels.length === 0 ? (
                  <div className="p-3 text-center text-xs text-muted-foreground">
                    {t("modelSelector.noModelsFound", "No se encontraron modelos coincidentes.")}
                  </div>
                ) : (
                  filteredModels.map((model) => {
                    const isSelected = model === value;
                    const modelDetail = details?.[model];
                    const compactPrice = formatCompactPrice(
                      modelDetail?.input_price,
                      modelDetail?.output_price,
                      t,
                    );
                    return (
                      <button
                        key={model}
                        type="button"
                        onClick={() => {
                          onChange(model);
                          setIsOpen(false);
                          setSearchQuery("");
                        }}
                        className={`w-full flex items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 text-left text-xs transition cursor-pointer ${
                          isSelected
                            ? "bg-violet-50 text-violet-900 dark:bg-violet-950/60 dark:text-violet-200 font-medium"
                            : "hover:bg-slate-100 dark:hover:bg-slate-800 text-foreground"
                        }`}
                      >
                        <div className="min-w-0 flex-1">
                          <div className="truncate flex items-center gap-1.5">
                            <span>{model}</span>
                            {modelDetail?.is_reasoning && (
                              <span className="shrink-0 inline-flex items-center gap-0.5 rounded px-1.5 py-0.5 text-[9px] font-medium bg-purple-100 text-purple-700 dark:bg-purple-950 dark:text-purple-300">
                                <Brain className="h-2 w-2" />
                                {t("modelSelector.reasoning", "Razonamiento")}
                              </span>
                            )}
                            {modelDetail?.alias_for && (
                              <span className="text-[10px] text-muted-foreground font-normal">
                                ({t("modelGuide.alias", "alias")})
                              </span>
                            )}
                          </div>
                        </div>
                        <div className="shrink-0 flex items-center gap-1.5">
                          {compactPrice && (
                            <span className="text-[10px] font-mono tabular-nums text-muted-foreground">
                              {compactPrice}
                            </span>
                          )}
                          {isSelected && (
                            <Check className="h-3.5 w-3.5 text-violet-600 dark:text-violet-400 shrink-0" />
                          )}
                        </div>
                      </button>
                    );
                  })
                )}

                {/* Opción para usar la búsqueda como modelo personalizado */}
                {searchQuery.trim() && !models.includes(searchQuery.trim()) && (
                  <div className="pt-1 mt-1 border-t border-border/50">
                    <button
                      type="button"
                      onClick={() => {
                        onChange(searchQuery.trim());
                        setIsOpen(false);
                        setSearchQuery("");
                      }}
                      className="w-full flex items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-xs text-violet-700 dark:text-violet-300 hover:bg-violet-50 dark:hover:bg-violet-950/50 transition font-medium cursor-pointer"
                    >
                      <Sparkles className="h-3.5 w-3.5 shrink-0" />
                      <span className="truncate">
                        {t("modelSelector.useCustomModel", { name: searchQuery.trim() })}
                      </span>
                    </button>
                  </div>
                )}
              </div>
            </div>
          )}

          {/* Select semántico oculto para accesibilidad de formularios y compatibilidad SSR/test */}
          <select
            className="sr-only"
            tabIndex={-1}
            aria-hidden="true"
            value={value}
            disabled={disabled}
            onChange={(e) => onChange(e.target.value)}
          >
            <option value="" disabled>
              {t("globalSettings.selectModel")}
            </option>
            {value && !models.includes(value) && (
              <option value={value}>
                {value} · {t("modelGuide.savedModel")}
              </option>
            )}
            <optgroup label={entry?.label || "Modelos"}>
              {models.map((model) => (
                <option key={model} value={model}>
                  {model}
                </option>
              ))}
            </optgroup>
          </select>
        </div>
      )}

      {(selected?.is_reasoning ||
        (typeof selected?.input_price === "number" &&
          typeof selected?.output_price === "number")) && (
        <div id={`${id}-details`} className="mt-2 space-y-1 text-[11px] text-muted-foreground">
          {selected?.is_reasoning && (
            <span className="inline-flex items-center gap-1 rounded-full px-2 py-0.5 font-medium bg-purple-100 text-purple-700 dark:bg-purple-950 dark:text-purple-300">
              <Brain className="h-3 w-3" />
              {t("modelSelector.reasoningModel", "Modelo con capacidad de razonamiento (thinking)")}
            </span>
          )}
          {typeof selected?.input_price === "number" &&
            typeof selected?.output_price === "number" && (
              <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 font-mono text-[10px] tabular-nums">
                <span>
                  {t("modelGuide.rates", {
                    input: formatUsdRate(selected.input_price),
                    output: formatUsdRate(selected.output_price),
                  })}
                </span>
                {typeof selected.cached_input_price === "number" &&
                  selected.cached_input_price < selected.input_price && (
                    <span className="text-emerald-700 dark:text-emerald-400">
                      {t("modelSelector.cachedInput", {
                        price: formatUsdRate(selected.cached_input_price),
                      })}
                    </span>
                  )}
                {typeof selected.long_context_threshold === "number" && (
                  <span>
                    ·{" "}
                    {t("modelGuide.longContext", {
                      threshold: selected.long_context_threshold.toLocaleString(
                        i18n?.resolvedLanguage || undefined,
                      ),
                    })}
                    {typeof selected.long_input_price === "number" &&
                      typeof selected.long_output_price === "number" && (
                        <>
                          {" "}
                          ({formatUsdRate(selected.long_input_price)} /{" "}
                          {formatUsdRate(selected.long_output_price)})
                        </>
                      )}
                  </span>
                )}
              </div>
            )}
        </div>
      )}
    </div>
  );
}
