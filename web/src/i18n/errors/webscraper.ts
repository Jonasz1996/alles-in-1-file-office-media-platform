// Foutcodes van de Webscraper (plugin webscraper; app/routers/webscraper.py). De Nederlandse
// tekst komt van de server, dit is de Engelse.
export default {
  webscraper_too_many: { en: "You already have the maximum number of jobs" },
  webscraper_running: { en: "This job is already running" },
  webscraper_name: { en: "Give the job a name" },
  webscraper_url: { en: "This address is not valid (it starts with http or https): {about}" },
  webscraper_urls: { en: "Give one to twenty addresses" },
  webscraper_source: { en: "Pick HTML or JSON" },
  webscraper_method: { en: "Pick GET or POST" },
  webscraper_headers: { en: "This header is not possible: {about}" },
  webscraper_notify: { en: "Pick when you want a notification" },
  webscraper_webhook: { en: "The webhook address is not valid (it starts with http or https)" },
  webscraper_detail_field: { en: "The field with the link to the detail page does not exist: {about}" },
  webscraper_selector: { en: "This selector is not understood ({about}): a CSS selector or simple XPath" },
  webscraper_path: { en: "This JSON path is not valid ({about}): keys with dots, like data.items" },
  webscraper_regex: { en: "This regex is not valid ({about})" },
  webscraper_regex_slow: { en: "This regex can get very slow ({about}): no repetition inside a repetition like (a+)+" },
  webscraper_field_name: { en: "Every field needs its own name, without a leading _ ({about})" },
  webscraper_field_attr: { en: "This attribute is not possible ({about})" },
  webscraper_fields: { en: "The fields are not valid (at most 30)" },
  webscraper_no_fields: { en: "Give at least one field" },
  webscraper_not_json: { en: "The page is not JSON" },
} satisfies Record<string, { en: string }>;
