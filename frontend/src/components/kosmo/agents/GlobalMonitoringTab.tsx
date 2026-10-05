import { AlertTriangle, BarChart3, Bot, Briefcase, Cpu, RefreshCw, Zap } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Card, CardHeader, KpiCard, fmtCost, fmtTokens } from "@/components/kosmo/common";
import { useWorkspaceMonitoring } from "@/hooks/use-monitoring";
import { PricingNotice } from "./PricingNotice";

const PROVIDER_LABELS: Record<string, string> = {
  openai: "OpenAI",
  anthropic: "Anthropic",
  google: "Google",
  deepseek: "DeepSeek",
  github: "GitHub",
};

const PROVIDER_COLORS: Record<string, string> = {
  openai: "from-emerald-500 to-teal-400",
  anthropic: "from-orange-500 to-amber-400",
  google: "from-sky-500 to-indigo-400",
  deepseek: "from-violet-500 to-fuchsia-400",
  github: "from-slate-700 to-slate-500",
};

function formatDate(date: string, language: string) {
  const [year, month, day] = date.split("-").map(Number);
  return new Intl.DateTimeFormat(language, { day: "numeric", month: "short" }).format(
    new Date(year, month - 1, day),
  );
}

export function GlobalMonitoringTab() {
  const { t, i18n } = useTranslation();
  const { data, isLoading, isError, refetch, isFetching } = useWorkspaceMonitoring();

  if (isLoading) {
    return (
      <div className="flex h-48 items-center justify-center text-sm text-muted-foreground">
        {t("globalMonitoring.loading")}
      </div>
    );
  }

  if (isError || !data) {
    return (
      <Card className="max-w-2xl border-amber-200 bg-amber-50/50">
        <div className="flex items-start gap-3">
          <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-amber-600" />
          <div>
            <h2 className="font-semibold text-amber-950">{t("globalMonitoring.errorTitle")}</h2>
            <p className="mt-1 text-sm text-amber-800">{t("globalMonitoring.errorDescription")}</p>
            <button
              id="global-monitoring-retry"
              onClick={() => refetch()}
              className="mt-4 inline-flex items-center gap-1.5 rounded-md bg-amber-700 px-3 py-1.5 text-xs font-semibold text-white transition-colors hover:bg-amber-800"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              {t("globalMonitoring.retry")}
            </button>
          </div>
        </div>
      </Card>
    );
  }

  const totalTokens = data.totalInputTokens + data.totalOutputTokens;
  const maxTrend = Math.max(...data.trend30d.map((day) => day.cost), 0.0001);
  const firstDay = data.trend30d.at(0);
  const lastDay = data.trend30d.at(-1);
  const providerTotal = data.providerCosts.reduce((sum, item) => sum + item.cost, 0);
  const projectMaxCost = Math.max(...data.projectCosts.map((item) => item.cost), 0.0001);

  return (
    <div className="space-y-6">
      <PricingNotice />
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <p className="text-sm text-muted-foreground">{t("globalMonitoring.description")}</p>
          <p className="mt-1 text-xs text-slate-400">{t("globalMonitoring.last30Days")}</p>
        </div>
        <button
          id="global-monitoring-refresh"
          onClick={() => refetch()}
          disabled={isFetching}
          className="inline-flex items-center justify-center gap-1.5 rounded-md border border-border bg-card px-3 py-1.5 text-xs font-semibold text-slate-700 transition-colors hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-60"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${isFetching ? "animate-spin" : ""}`} />
          {t("globalMonitoring.refresh")}
        </button>
      </div>

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <KpiCard
          icon={Zap}
          label={t("globalMonitoring.totalTokens")}
          value={fmtTokens(totalTokens)}
          sub={`${fmtTokens(data.totalInputTokens)} ${t("projectMonitoring.in")} · ${fmtTokens(data.totalOutputTokens)} ${t("projectMonitoring.out")}`}
        />
        <KpiCard
          icon={BarChart3}
          label={t("globalMonitoring.totalCost")}
          value={fmtCost(data.totalCost)}
          sub={t("globalMonitoring.realUsage")}
        />
        <KpiCard
          icon={Briefcase}
          label={t("globalMonitoring.projectsWithUsage")}
          value={String(data.projectsWithUsageCount)}
          sub={t("globalMonitoring.projectsWithUsageHint")}
        />
        <KpiCard
          icon={Cpu}
          label={t("globalMonitoring.modelsInUse")}
          value={String(data.modelsInUseCount)}
          sub={t("globalMonitoring.activeAgents", { count: data.activeAgentsCount })}
        />
      </div>

      {!data.hasRealData ? (
        <Card className="border-dashed">
          <div className="py-8 text-center">
            <BarChart3 className="mx-auto h-8 w-8 text-slate-300" />
            <h2 className="mt-3 font-semibold text-slate-800">
              {t("globalMonitoring.emptyTitle")}
            </h2>
            <p className="mx-auto mt-1 max-w-lg text-sm text-muted-foreground">
              {t("globalMonitoring.emptyDescription")}
            </p>
          </div>
        </Card>
      ) : (
        <>
          <div className="grid gap-4 lg:grid-cols-3">
            <Card className="lg:col-span-2">
              <CardHeader
                title={t("globalMonitoring.costByDay")}
                hint={t("globalMonitoring.last30Days")}
                icon={BarChart3}
              />
              <div className="mt-5 flex h-40 items-end gap-1.5 pb-1 pt-6">
                {data.trend30d.map((day, index) => {
                  const isPositive = day.cost > 0;
                  const height = isPositive ? Math.max(12, (day.cost / maxTrend) * 100) : 4;
                  return (
                    <div
                      key={day.date}
                      className="group relative flex h-full flex-1 items-end justify-center"
                    >
                      <div className="pointer-events-none absolute -top-7 z-10 hidden whitespace-nowrap rounded bg-slate-900 px-2 py-0.5 text-[10px] font-semibold text-white shadow-lg group-hover:block">
                        {formatDate(day.date, i18n.resolvedLanguage || i18n.language)} ·{" "}
                        {fmtCost(day.cost)}
                      </div>
                      <div
                        className={`w-full rounded-t transition-colors ${
                          isPositive
                            ? "bg-gradient-to-t from-indigo-600 to-violet-400 group-hover:from-indigo-700"
                            : "bg-slate-100"
                        }`}
                        style={{ height: `${height}%` }}
                        aria-label={t("globalMonitoring.dayCost", {
                          date: formatDate(day.date, i18n.resolvedLanguage || i18n.language),
                          cost: fmtCost(day.cost),
                        })}
                      />
                      {index % 7 === 0 && (
                        <span className="absolute -bottom-4 text-[9px] text-slate-400">
                          {
                            formatDate(day.date, i18n.resolvedLanguage || i18n.language).split(
                              " ",
                            )[0]
                          }
                        </span>
                      )}
                    </div>
                  );
                })}
              </div>
              <div className="mt-5 flex justify-between text-[10px] text-slate-400">
                <span>
                  {firstDay && formatDate(firstDay.date, i18n.resolvedLanguage || i18n.language)}
                </span>
                <span>
                  {lastDay && formatDate(lastDay.date, i18n.resolvedLanguage || i18n.language)}
                </span>
              </div>
            </Card>

            <Card>
              <CardHeader title={t("globalMonitoring.spendByRole")} icon={Bot} />
              <div className="mt-4 space-y-3">
                {data.roleCosts.map((role) => {
                  const percent = data.totalCost > 0 ? (role.cost / data.totalCost) * 100 : 0;
                  return (
                    <div key={role.role}>
                      <div className="mb-1 flex justify-between gap-3 text-xs">
                        <span className="truncate text-slate-600">
                          {t(`globalMonitoring.roles.${role.role}`, role.role)}
                        </span>
                        <span className="shrink-0 tabular-nums text-muted-foreground">
                          {fmtCost(role.cost)}
                        </span>
                      </div>
                      <div className="h-2 overflow-hidden rounded-full bg-slate-100">
                        <div
                          className="h-full rounded-full"
                          style={{ backgroundColor: role.color, width: `${percent}%` }}
                        />
                      </div>
                    </div>
                  );
                })}
              </div>
            </Card>
          </div>

          <div className="grid gap-4 lg:grid-cols-2">
            <Card>
              <CardHeader title={t("globalMonitoring.distributionByProvider")} icon={Cpu} />
              <div className="mt-4 space-y-3">
                {data.providerCosts.map((provider) => {
                  const percent = providerTotal > 0 ? (provider.cost / providerTotal) * 100 : 0;
                  return (
                    <div key={provider.provider}>
                      <div className="mb-1 flex justify-between gap-3 text-xs">
                        <span className="text-slate-600">
                          {PROVIDER_LABELS[provider.provider] ?? provider.provider}
                        </span>
                        <span className="shrink-0 tabular-nums text-muted-foreground">
                          {fmtCost(provider.cost)} · {Math.round(percent)}%
                        </span>
                      </div>
                      <div className="h-2 overflow-hidden rounded-full bg-slate-100">
                        <div
                          className={`h-full rounded-full bg-gradient-to-r ${
                            PROVIDER_COLORS[provider.provider] ?? "from-slate-500 to-slate-400"
                          }`}
                          style={{ width: `${percent}%` }}
                        />
                      </div>
                    </div>
                  );
                })}
              </div>
            </Card>

            <Card>
              <CardHeader title={t("globalMonitoring.costByProject")} icon={Briefcase} />
              <div className="mt-4 space-y-3">
                {data.projectCosts.map((project) => {
                  const percent = projectMaxCost > 0 ? (project.cost / projectMaxCost) * 100 : 0;
                  return (
                    <div key={project.projectId}>
                      <div className="mb-1 flex justify-between gap-3 text-xs">
                        <span className="truncate text-slate-600">{project.projectName}</span>
                        <span className="shrink-0 tabular-nums text-muted-foreground">
                          {fmtCost(project.cost)}
                        </span>
                      </div>
                      <div className="h-2 overflow-hidden rounded-full bg-slate-100">
                        <div
                          className="h-full rounded-full bg-gradient-to-r from-violet-500 to-fuchsia-400"
                          style={{ width: `${percent}%` }}
                        />
                      </div>
                    </div>
                  );
                })}
              </div>
            </Card>
          </div>
        </>
      )}
    </div>
  );
}
