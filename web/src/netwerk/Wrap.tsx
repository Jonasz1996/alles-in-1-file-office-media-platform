// De omlijsting van Snelheidstest en Site-check: een eigen pagina, of een deel van Netwerk.
import type { JSX, ReactNode } from "react";
import { PageTitle } from "../ui/PageTitle";

export function Wrap({ embedded, title, children }: { embedded: boolean; title: string; children: ReactNode }): JSX.Element {
  if (embedded) {
    return (
      <section className="net-page" aria-label={title}>
        <h2>{title}</h2>
        {children}
      </section>
    );
  }
  return (
    <main className="net-page">
      <PageTitle>{title}</PageTitle>
      {children}
    </main>
  );
}
