// Een waarde in een tabel van de webscraper: links en afbeeldingen als (korte) link, lange
// tekst afgekapt met de rest in de tooltip.

import type { JSX } from "react";
import { safeUrl, shortUrl, show, type Value } from "./api";

export function Cell({ value, attr }: { value: Value | undefined; attr: string }): JSX.Element {
  if ((attr === "href" || attr === "src") && value) {
    const links = (Array.isArray(value) ? value : [value]).map((v) => [v, safeUrl(v)] as const);
    return (
      <>
        {links.map(([v, link], i) => (
          <span key={`${i}-${v}`} className="scraper-link">
            {link ? (
              <a href={link} target="_blank" rel="noopener noreferrer" title={v}>
                {shortUrl(v)}
              </a>
            ) : (
              v
            )}
          </span>
        ))}
      </>
    );
  }
  const text = show(value);
  return <span title={text.length > 200 ? text : undefined}>{text.length > 300 ? `${text.slice(0, 300)}…` : text}</span>;
}
