// UI strings, English and German (PLAN.md section 8.6). The chat is a
// static export, so the language is chosen client-side: the browser's
// language is the initial guess, the switcher stores the choice in
// localStorage (per viewer), and the model is asked to answer in the
// user's language. `npm run check:i18n` enforces that both files carry
// exactly the same keys.

import en from "./en.json";
import de from "./de.json";

export type Lang = "en" | "de";

export const LANGUAGES: Lang[] = ["en", "de"];

// Keys are the English file's keys; the German file must match (checked by
// scripts/check-i18n.mjs).
export type MessageKey = keyof typeof en;

const dictionaries: Record<Lang, Record<MessageKey, string>> = {
  en: en as Record<MessageKey, string>,
  de: de as Record<MessageKey, string>,
};

export function t(lang: Lang, key: MessageKey): string {
  return dictionaries[lang][key];
}

export function isLang(value: string): value is Lang {
  return value === "en" || value === "de";
}

export function initialLang(): Lang {
  // The static export has no server round-trip: guess from the browser,
  // fall back to English. The default_language of the backend config
  // reaches the page once /api/me exists (WP4).
  if (typeof navigator !== "undefined" && isLang(navigator.language.slice(0, 2))) {
    return navigator.language.slice(0, 2) as Lang;
  }
  return "en";
}
