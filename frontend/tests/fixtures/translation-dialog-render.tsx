import { createInstance } from "i18next";
import { I18nextProvider } from "react-i18next";
import { renderToStaticMarkup } from "react-dom/server";
import {
  TranslationDialogView,
  type TranslationDialogState,
} from "../../src/components/kosmo/modals/TranslationDialogView";
import en from "../../src/i18n/locales/en.json";
import es from "../../src/i18n/locales/es.json";

const instance = createInstance();
await instance.init({
  lng: process.argv[2] ?? "en",
  resources: { en: { translation: en }, es: { translation: es } },
});
const stage = (process.argv[3] as TranslationDialogState["stage"]) || "prompt";
const dialog: TranslationDialogState = {
  projectId: "example",
  stage,
  statuses: { brief: "ready", roadmap: "running" },
  preview: {
    source_language: "es",
    target_language: "en",
    configured: process.argv[4] !== "missing",
    needs_translation: true,
    version: "test",
    items: [
      { id: "brief", label: "Gestión de inventario / brief", doc_key: "brief" },
      { id: "roadmap", label: "Gestión de inventario / roadmap", doc_key: "roadmap" },
      { id: "overview", label: "Catálogo de productos / overview", doc_key: "overview" },
      {
        id: "requirements",
        label: "Catálogo de productos / requirements",
        doc_key: "requirements",
      },
    ],
  },
  ...(stage === "error"
    ? {
        error: process.argv[9] || "translation_structure_changed",
        errorDetails: {
          reference: "aabbcc112233",
          document_id: "requirements",
          model: "gemini-2.5-flash",
        },
      }
    : {}),
};
if (process.argv[5] === "project-language") {
  dialog.intent = "project-language";
  if (dialog.preview) dialog.preview.target_language = process.argv[6] === "es" ? "es" : "en";
}
if (process.argv[7] === "empty" && dialog.preview) dialog.preview.items = [];
if (process.argv[8] === "specs" && dialog.preview) {
  dialog.preview.items.push(
    { id: "spec-users", label: "Gestión de usuarios / Specs", doc_key: "specs" },
    { id: "spec-stock", label: "Inventario / Productos / Specs", doc_key: "specs" },
  );
}
if (process.argv[8] === "names" && dialog.preview) {
  dialog.preview.source_language = "en";
  dialog.preview.items = [
    { id: "spec-name:example", label: "Núcleo de Identidad / Name", doc_key: "spec_name" },
  ];
}
process.stdout.write(
  renderToStaticMarkup(
    <I18nextProvider i18n={instance}>
      <TranslationDialogView
        dialog={dialog}
        onClose={() => {}}
        onStart={() => {}}
        onConfigure={() => {}}
        onRetry={() => {}}
      />
    </I18nextProvider>,
  ),
);
