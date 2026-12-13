import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createInstance } from "i18next";
import { I18nextProvider } from "react-i18next";
import { renderToStaticMarkup } from "react-dom/server";
import { SpecsOverview } from "../../src/components/kosmo/workspace/SpecsOverview";
import en from "../../src/i18n/locales/en.json";
import es from "../../src/i18n/locales/es.json";

const instance = createInstance();
await instance.init({
  lng: process.argv[2] || "en",
  resources: { en: { translation: en }, es: { translation: es } },
});
const queryClient = new QueryClient();
process.stdout.write(
  renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <I18nextProvider i18n={instance}>
        <SpecsOverview
          projectId="project"
          specs={[
            { id: "base", name: "Núcleo de Identidad", display_name: "Identity Core" },
            {
              id: "routes",
              name: "Rutas",
              display_name: "Routes",
              dependencies: ["Núcleo de Identidad"],
            },
          ]}
          generatedLoaded
          generated={{}}
          onNavigateSpec={() => {}}
        />
      </I18nextProvider>
    </QueryClientProvider>,
  ),
);
