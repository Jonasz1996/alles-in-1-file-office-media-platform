// Foutcodes van Inzichten (plugin inzichten, api/app/routers/insights.py en app/insights/).
export default {
  insights_admin_only: { en: "Only the administrator can see this source" },
  insights_dashboard_not_found: { en: "Dashboard not found" },
  insights_dim_unknown: { en: "Unknown breakdown" },
  insights_file_not_found: { en: "File not found" },
  insights_file_too_big: { en: "The file is too big (max 25 MB)" },
  insights_file_unreadable: { en: "This file is not a usable table" },
  insights_measure_unknown: { en: "Unknown measure" },
  insights_no_time: { en: "This file has no column with dates" },
  insights_not_owner: { en: "Only the person who made this dashboard can change it" },
  insights_rule_duplicate: { en: "Two rules have the same id" },
  insights_period_needed: { en: "Choose a period for this source" },
  insights_share_admin_only: { en: "Only the administrator can share a dashboard" },
  insights_source_unknown: { en: "Unknown source" },
  insights_split_needs_time: { en: "A second breakdown only works over time" },
  insights_timeout: { en: "This question took too long" },
  insights_too_many: { en: "Too many dashboards" },
} satisfies Record<string, { en: string }>;
