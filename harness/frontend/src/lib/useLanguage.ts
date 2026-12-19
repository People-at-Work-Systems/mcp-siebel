"use client";

// The UI language: the browser's language as the first guess, the switcher's
// choice stored in localStorage (per viewer). Shared by every page.

import { useCallback, useEffect, useState } from "react";
import { Lang, initialLang, isLang } from "@/i18n";

const STORAGE_KEY = "harness.language";

export function useLanguage(): [Lang, (value: Lang) => void] {
  const [lang, setLang] = useState<Lang>("en");

  useEffect(() => {
    // The preference is read *after* the first render, not in a useState
    // initializer, so the client's first render matches the statically
    // exported HTML — reading it during hydration would flash and risk a
    // mismatch. This is the one legitimate sync-setState-in-effect case,
    // hence the targeted rule disable.
    const stored = window.localStorage.getItem(STORAGE_KEY);
    // eslint-disable-next-line react-hooks/set-state-in-effect
    if (stored !== null && isLang(stored)) setLang(stored);
    else setLang(initialLang());
  }, []);

  useEffect(() => {
    document.documentElement.lang = lang;
  }, [lang]);

  const choose = useCallback((value: Lang) => {
    setLang(value);
    window.localStorage.setItem(STORAGE_KEY, value);
  }, []);

  return [lang, choose];
}
