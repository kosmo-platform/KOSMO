// Run separately because the existing Codegen tests mock react-i18next globally.
import { createInstance } from "i18next";
import { I18nextProvider } from "react-i18next";
import { renderToStaticMarkup } from "react-dom/server";
import { ProjectLanguageField } from "../../src/components/kosmo/common/ProjectLanguageField";
import en from "../../src/i18n/locales/en.json";
import es from "../../src/i18n/locales/es.json";

const instance = createInstance();
await instance.init({
  lng: process.argv[2],
  resources: { en: { translation: en }, es: { translation: es } },
});
process.stdout.write(
  renderToStaticMarkup(
    <I18nextProvider i18n={instance}>
      <ProjectLanguageField
        id="project-language"
        value={process.argv[3] as "es" | "en"}
        onChange={() => {}}
        disabled={process.argv[4] === "existing"}
        existingProject={process.argv[4] === "existing"}
      />
    </I18nextProvider>,
  ),
);
