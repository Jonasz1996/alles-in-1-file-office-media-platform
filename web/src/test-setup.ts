// Vitest: de tests zijn in het Nederlands geschreven. In Node is er geen taal van de browser, en
// zonder taal kiest de app sinds 13/12 Engels (FALLBACK_LOCALE); hier dus vast Nederlands, vóór
// een test i18n laadt. Een test die Engels wil, zet het zelf (resetI18nForTests("en")).
import { setCurrentLocale } from "./i18n/locale";

setCurrentLocale("nl");
