import {
  Sparkles,
  Github,
  Heart,
  GraduationCap,
  Scale,
  FileText,
  Layers,
  Bot,
  ShieldCheck,
  Mail,
  ExternalLink,
  Code2,
  Wand2,
  Cpu,
  CheckCircle2,
} from "lucide-react";
import { useTranslation } from "react-i18next";

export function AboutView() {
  const { t } = useTranslation();

  return (
    <div className="h-full overflow-y-auto bg-slate-50/50 dark:bg-slate-950">
      <div className="w-full px-8 lg:px-12 py-8 space-y-6">
        {/* Sleek Refined Hero Banner */}
        <div className="relative overflow-hidden rounded-2xl border border-slate-200/80 bg-white p-8 shadow-2xs dark:bg-slate-900 dark:border-slate-800 transition-all">
          <div className="absolute top-0 right-0 h-64 w-64 bg-gradient-to-bl from-indigo-500/10 via-violet-500/5 to-transparent rounded-full blur-3xl pointer-events-none" />
          <div className="absolute bottom-0 left-0 h-48 w-48 bg-sky-500/5 rounded-full blur-2xl pointer-events-none" />

          <div className="relative flex flex-col md:flex-row items-start md:items-center gap-6">
            <div className="grid h-14 w-14 shrink-0 place-items-center rounded-2xl bg-indigo-50 text-indigo-600 border border-indigo-100 shadow-2xs dark:bg-indigo-950/50 dark:border-indigo-800/50 dark:text-indigo-400">
              <Sparkles className="h-7 w-7" />
            </div>

            <div className="flex-1 min-w-0">
              <div className="flex items-center gap-2">
                <span className="text-[11px] font-bold uppercase tracking-widest text-indigo-600 dark:text-indigo-400">
                  {t("about.label", "Acerca de")}
                </span>
                <span className="h-1 w-1 rounded-full bg-slate-300 dark:bg-slate-700" />
                <span className="text-xs font-semibold text-slate-500 dark:text-slate-400">
                  {t("about.tagline", "KOSMO · Plataforma Low-Code Asistida por IA")}
                </span>
              </div>

              <h1 className="mt-1 text-3xl font-extrabold tracking-tight text-slate-900 dark:text-slate-100">
                KOSMO
              </h1>

              <p className="mt-2 text-sm leading-relaxed text-slate-600 dark:text-slate-300 max-w-3xl">
                {t(
                  "about.desc",
                  "Plataforma low-code impulsada por IA generativa que permite refinar una idea de negocio paso a paso hasta transformarla en una aplicación web funcional y desplegable, combinando un flujo guiado de especificaciones con agentes autónomos y control humano continuo.",
                )}
              </p>

              <div className="mt-4 flex flex-wrap items-center gap-2">
                <span className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-50 text-indigo-700 border border-indigo-200/60 px-3 py-1 text-xs font-semibold dark:bg-indigo-950/40 dark:text-indigo-300 dark:border-indigo-800/40">
                  <CheckCircle2 className="h-3.5 w-3.5 text-indigo-500" />
                  {t("about.version", "v1.0.0 · Prototipo")}
                </span>
                <span className="inline-flex items-center gap-1.5 rounded-lg bg-slate-100 text-slate-700 border border-slate-200 px-3 py-1 text-xs font-medium dark:bg-slate-800 dark:text-slate-300 dark:border-slate-700">
                  <Scale className="h-3.5 w-3.5 text-slate-500" />
                  {t("about.license", "Licencia MIT")}
                </span>
                <span className="inline-flex items-center gap-1.5 rounded-lg bg-sky-50 text-sky-700 border border-sky-200/60 px-3 py-1 text-xs font-medium dark:bg-sky-950/40 dark:text-sky-300 dark:border-sky-800/40">
                  <GraduationCap className="h-3.5 w-3.5 text-sky-500" />
                  {t("about.academic", "Proyecto académico EPN")}
                </span>
                <span className="inline-flex items-center gap-1.5 rounded-lg bg-violet-50 text-violet-700 border border-violet-200/60 px-3 py-1 text-xs font-medium dark:bg-violet-950/40 dark:text-violet-300 dark:border-violet-800/40">
                  <Cpu className="h-3.5 w-3.5 text-violet-500" />
                  {t("about.lowCodeAi", "IA Generativa + Low-Code")}
                </span>
              </div>
            </div>
          </div>
        </div>

        {/* Features Capabilities Cards */}
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5">
          {[
            {
              icon: Sparkles,
              color: "bg-indigo-50 text-indigo-600 dark:bg-indigo-950/50 dark:text-indigo-400",
              k: t("about.featRefinement", "Refinamiento de ideas"),
              d: t(
                "about.featRefinementDesc",
                "De una visión abstracta a especificaciones claras paso a paso.",
              ),
            },
            {
              icon: FileText,
              color: "bg-violet-50 text-violet-600 dark:bg-violet-950/50 dark:text-violet-400",
              k: t("about.featLiveSpecs", "Flujo estructurado"),
              d: t(
                "about.featLiveSpecsDesc",
                "Descubrimiento → Hoja de ruta → Requisitos funcionales.",
              ),
            },
            {
              icon: ShieldCheck,
              color: "bg-sky-50 text-sky-600 dark:bg-sky-950/50 dark:text-sky-400",
              k: t("about.featQuality", "Control y calidad"),
              d: t(
                "about.featQualityDesc",
                "Clarify, Analyze y Checklist con aprobación humana en cada etapa.",
              ),
            },
            {
              icon: Bot,
              color: "bg-amber-50 text-amber-600 dark:bg-amber-950/50 dark:text-amber-400",
              k: t("about.featAgents", "Agentes por etapa"),
              d: t(
                "about.featAgentsDesc",
                "Patrón creador y revisor con rúbricas objetivas de evaluación.",
              ),
            },
            {
              icon: Wand2,
              color: "bg-emerald-50 text-emerald-600 dark:bg-emerald-950/50 dark:text-emerald-400",
              k: t("about.featByok", "Trae tu propia clave"),
              d: t(
                "about.featByokDesc",
                "Tus credenciales, tu control (OpenAI, Anthropic, Google, DeepSeek).",
              ),
            },
          ].map((f) => (
            <div
              key={f.k}
              className="rounded-xl border border-slate-200/80 bg-white p-4 shadow-2xs hover:border-indigo-200 transition-all dark:bg-slate-900 dark:border-slate-800 dark:hover:border-indigo-800"
            >
              <div className={`grid h-9 w-9 place-items-center rounded-lg ${f.color}`}>
                <f.icon className="h-4.5 w-4.5" />
              </div>
              <div className="mt-3 text-sm font-semibold text-slate-800 dark:text-slate-200">
                {f.k}
              </div>
              <div className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">{f.d}</div>
            </div>
          ))}
        </div>

        {/* University & License Grid */}
        <div className="grid gap-6 lg:grid-cols-2">
          {/* University */}
          <section className="rounded-2xl border border-slate-200/80 bg-white p-6 shadow-2xs dark:bg-slate-900 dark:border-slate-800">
            <div className="flex items-center gap-2.5 text-indigo-600 dark:text-indigo-400">
              <div className="grid h-8 w-8 place-items-center rounded-lg bg-indigo-50 dark:bg-indigo-950/50">
                <GraduationCap className="h-4.5 w-4.5" />
              </div>
              <h2 className="text-xs font-bold tracking-wider uppercase">
                {t("about.university", "Universidad")}
              </h2>
            </div>
            <div className="mt-4">
              <div className="text-base font-bold text-slate-900 dark:text-slate-100">
                {t("about.universityName", "Escuela Politécnica Nacional")}
              </div>
              <div className="text-xs font-medium text-slate-500 dark:text-slate-400 mt-0.5">
                {t("about.universityShort", "EPN · Quito, Ecuador")}
              </div>
              <p className="mt-3 text-sm text-slate-600 dark:text-slate-300 leading-relaxed">
                {t(
                  "about.universityDesc",
                  "Proyecto desarrollado en la Facultad de Ingeniería en Sistemas como investigación aplicada de plataformas low-code, ingeniería de software asistida por IA y agentes generativos.",
                )}
              </p>
              <a
                href="https://www.epn.edu.ec"
                target="_blank"
                rel="noreferrer"
                className="mt-4 inline-flex items-center gap-1.5 text-xs font-semibold text-indigo-600 hover:text-indigo-700 dark:text-indigo-400 dark:hover:text-indigo-300 transition"
              >
                epn.edu.ec <ExternalLink className="h-3.5 w-3.5" />
              </a>
            </div>
          </section>

          {/* License */}
          <section className="rounded-2xl border border-slate-200/80 bg-white p-6 shadow-2xs dark:bg-slate-900 dark:border-slate-800">
            <div className="flex items-center gap-2.5 text-indigo-600 dark:text-indigo-400">
              <div className="grid h-8 w-8 place-items-center rounded-lg bg-indigo-50 dark:bg-indigo-950/50">
                <Scale className="h-4.5 w-4.5" />
              </div>
              <h2 className="text-xs font-bold tracking-wider uppercase">
                {t("about.licenseTitle", "Licencia MIT")}
              </h2>
            </div>
            <p className="mt-4 text-sm text-slate-600 dark:text-slate-300 leading-relaxed">
              {t(
                "about.licenseDesc",
                "KOSMO se distribuye bajo licencia MIT. Eres libre de usar, copiar, modificar, fusionar, publicar, distribuir y sublicenciar el código, siempre que se conserve el aviso de copyright.",
              )}
            </p>
            <pre className="mt-3 rounded-xl border border-slate-200/80 bg-slate-50/80 p-3.5 text-[11px] leading-relaxed text-slate-600 font-mono whitespace-pre-wrap dark:bg-slate-950 dark:border-slate-800 dark:text-slate-400">
              {`MIT License

Copyright (c) ${new Date().getFullYear()} KOSMO — EPN

Permission is hereby granted, free of charge, to any person
obtaining a copy of this software and associated documentation
files (the "Software"), to deal in the Software without
restriction…`}
            </pre>
          </section>
        </div>

        {/* Tech Stack */}
        <section className="rounded-2xl border border-slate-200/80 bg-white p-6 shadow-2xs dark:bg-slate-900 dark:border-slate-800">
          <div className="flex items-center gap-2.5 text-indigo-600 dark:text-indigo-400">
            <div className="grid h-8 w-8 place-items-center rounded-lg bg-indigo-50 dark:bg-indigo-950/50">
              <Code2 className="h-4.5 w-4.5" />
            </div>
            <h2 className="text-xs font-bold tracking-wider uppercase">
              {t("about.techStack", "Stack tecnológico")}
            </h2>
          </div>
          <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
            {[
              { k: "Frontend", v: "React 19 · TanStack · Tailwind CSS v4" },
              { k: "Backend", v: "FastAPI (Python) · Pydantic" },
              {
                k: t("about.database", "Base de datos"),
                v: "PostgreSQL · SQLAlchemy 2.0 · Alembic",
              },
              { k: "Auth", v: "PostgreSQL Local Auth (JWT + Bcrypt)" },
              { k: t("about.ai", "IA"), v: "Multi-proveedor: OpenAI, Anthropic, Google, DeepSeek" },
              { k: t("about.sandbox", "Sandboxing"), v: "Docker aislado · OpenCode Runner" },
              { k: t("about.git", "Control de versiones"), v: "GitHub API (Sincronización Git)" },
              { k: t("about.deploy", "Despliegue"), v: "Blueprints en la nube (Render / Docker)" },
            ].map((s) => (
              <div
                key={s.k}
                className="rounded-xl border border-slate-200/60 bg-slate-50/60 px-3.5 py-3 dark:bg-slate-950/50 dark:border-slate-800/80"
              >
                <div className="text-[10px] uppercase tracking-wider text-slate-400 font-bold">
                  {s.k}
                </div>
                <div className="mt-1 text-xs font-medium text-slate-700 dark:text-slate-300">
                  {s.v}
                </div>
              </div>
            ))}
          </div>
        </section>

        {/* Team / Credits */}
        <section className="rounded-2xl border border-slate-200/80 bg-white p-6 shadow-2xs dark:bg-slate-900 dark:border-slate-800">
          <div className="flex items-center gap-2.5 text-indigo-600 dark:text-indigo-400">
            <div className="grid h-8 w-8 place-items-center rounded-lg bg-indigo-50 dark:bg-indigo-950/50">
              <Heart className="h-4.5 w-4.5" />
            </div>
            <h2 className="text-xs font-bold tracking-wider uppercase">
              {t("about.credits", "Créditos")}
            </h2>
          </div>
          <p className="mt-3 text-sm text-slate-600 dark:text-slate-300 leading-relaxed">
            {t(
              "about.creditsDesc",
              "Diseño, ingeniería y especificación de KOSMO por el equipo de estudiantes e investigadores de la",
            )}{" "}
            <strong className="text-slate-800 dark:text-slate-200">
              {t("about.creditsEpn", "Escuela Politécnica Nacional")}
            </strong>
            .{" "}
            {t(
              "about.creditsThanks",
              "Gracias al cuerpo docente que acompañó el proceso de investigación y dirección de la plataforma KOSMO.",
            )}
          </p>
          <div className="mt-4 flex flex-wrap gap-2.5">
            <a
              href="https://github.com/CesarPantoja1/KOSMO"
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 hover:border-slate-300 shadow-2xs transition dark:bg-slate-800 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-700"
            >
              <Github className="h-4 w-4" /> {t("about.repository", "Repositorio")}
            </a>
            <a
              href="mailto:kosmo@epn.edu.ec"
              className="inline-flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 hover:border-slate-300 shadow-2xs transition dark:bg-slate-800 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-700"
            >
              <Mail className="h-4 w-4" /> {t("about.contact", "Contacto")}
            </a>
          </div>
        </section>

        <p className="py-4 text-center text-xs font-medium text-slate-400 dark:text-slate-600">
          {t("about.madeIn", "Hecho en Quito · © {{year}} KOSMO", {
            year: new Date().getFullYear(),
          })}
        </p>
      </div>
    </div>
  );
}
