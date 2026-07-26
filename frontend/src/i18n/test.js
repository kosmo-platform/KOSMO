import i18n from "i18next";
import en from "./locales/en.json";
import es from "./locales/es.json";

i18n.init({
  resources: {
    en: { translation: en },
    es: { translation: es },
  },
  lng: "en",
  fallbackLng: "en",
  interpolation: { escapeValue: false },
});

console.log("Login Btn in EN:", i18n.t("auth.loginBtn"));
console.log("Login Btn in ES:", i18n.getFixedT("es")("auth.loginBtn"));
console.log("Full Name in EN:", i18n.t("auth.fullName", "Nombre completo"));
