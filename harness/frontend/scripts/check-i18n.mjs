// Fails when src/i18n/en.json and src/i18n/de.json do not carry exactly the
// same keys (complete translations in both languages — PLAN.md section 12.1).

import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const en = JSON.parse(readFileSync(join(here, "..", "src", "i18n", "en.json"), "utf-8"));
const de = JSON.parse(readFileSync(join(here, "..", "src", "i18n", "de.json"), "utf-8"));

const enKeys = Object.keys(en).sort();
const deKeys = Object.keys(de).sort();

const missingInDe = enKeys.filter((key) => !(key in de));
const missingInEn = deKeys.filter((key) => !(key in en));

if (missingInDe.length > 0 || missingInEn.length > 0) {
  if (missingInDe.length > 0) console.error("missing in de.json:", missingInDe.join(", "));
  if (missingInEn.length > 0) console.error("missing in en.json:", missingInEn.join(", "));
  process.exit(1);
}

console.log(`i18n ok: ${enKeys.length} keys in en.json and de.json`);
