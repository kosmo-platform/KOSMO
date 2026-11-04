import { createInstance } from "i18next";
import { I18nextProvider } from "react-i18next";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { TranslatorAgentDialog } from "../../src/components/kosmo/agents/TranslatorConfigCard";
import en from "../../src/i18n/locales/en.json";
import es from "../../src/i18n/locales/es.json";

const instance = createInstance();
await instance.init({
  lng: process.argv[2] ?? "en",
  resources: { en: { translation: en }, es: { translation: es } },
});
const client = new QueryClient();
client.setQueryData(["provider_catalog"], {
  deepseek: {
    label: "DeepSeek",
    is_llm: true,
    models: ["example-model"],
    key_url: "",
    key_prefix: "",
    default_model: "example-model",
  },
});
const missing = process.argv[3] === "missing";
process.stdout.write(
  renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <I18nextProvider i18n={instance}>
        <TranslatorAgentDialog
          draft={{ provider: "deepseek", model: "example-model" }}
          keys={missing ? {} : { deepseek: "masked" }}
          source="global"
          projectId="example"
          saving={process.argv[3] === "saving"}
          failed={process.argv[3] === "error"}
          saved={process.argv[3] === "saved"}
          onChange={() => {}}
          onRetry={() => {}}
          onOpenApiKeys={() => {}}
          onClose={() => {}}
          onInherit={() => {}}
        />
      </I18nextProvider>
    </QueryClientProvider>,
  ),
);
