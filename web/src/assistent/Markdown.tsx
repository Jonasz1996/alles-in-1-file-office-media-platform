// Een klein beetje opmaak voor de antwoorden van het model: alinea's, lijstjes, codeblokken,
// `code` en **vet**. Alles als React-elementen (nooit innerHTML), dus niets uit het antwoord kan
// als HTML of script in de pagina komen. Een pad van het platform in `code` is een link.

import { Fragment, type JSX, type ReactNode } from "react";
import { navigate } from "../router";
import { safePath } from "./tools";

export type Block =
  | { kind: "p"; text: string }
  | { kind: "ul"; items: string[] }
  | { kind: "ol"; items: string[] }
  | { kind: "code"; text: string }
  | { kind: "h"; text: string };

/** De tekst in blokken (zuiver, getest in assistent.test.ts). */
export function blocks(text: string): Block[] {
  const out: Block[] = [];
  const lines = text.replace(/\r\n/g, "\n").split("\n");
  let para: string[] = [];
  const flush = () => {
    if (para.length) out.push({ kind: "p", text: para.join("\n") });
    para = [];
  };
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (line.trim().startsWith("```")) {
      flush();
      const code: string[] = [];
      i++;
      while (i < lines.length && !lines[i].trim().startsWith("```")) code.push(lines[i++]);
      out.push({ kind: "code", text: code.join("\n") });
      continue;
    }
    const bullet = /^\s*[-*•]\s+(.*)$/.exec(line);
    const num = /^\s*\d+[.)]\s+(.*)$/.exec(line);
    const head = /^\s*#{1,6}\s+(.*)$/.exec(line);
    if (bullet || num) {
      flush();
      const kind = bullet ? "ul" : "ol";
      const last = out[out.length - 1];
      const item = (bullet ?? num)![1];
      if (last && last.kind === kind) last.items.push(item);
      else out.push({ kind, items: [item] });
      continue;
    }
    if (head) {
      flush();
      out.push({ kind: "h", text: head[1] });
      continue;
    }
    if (!line.trim()) flush();
    else para.push(line);
  }
  flush();
  return out;
}

/** `code` en **vet** binnen een regel. */
export function inline(text: string): ReactNode[] {
  const parts: ReactNode[] = [];
  const re = /`([^`\n]+)`|\*\*([^*\n]+)\*\*/g;
  let at = 0;
  let n = 0;
  for (let m = re.exec(text); m; m = re.exec(text)) {
    if (m.index > at) parts.push(text.slice(at, m.index));
    if (m[1] !== undefined) {
      const path = m[1].startsWith("/") ? safePath(m[1]) : null;
      parts.push(
        path ? (
          <a
            key={n++}
            href={path}
            onClick={(e) => {
              e.preventDefault();
              navigate(path);
            }}
          >
            <code>{m[1]}</code>
          </a>
        ) : (
          <code key={n++}>{m[1]}</code>
        ),
      );
    } else parts.push(<strong key={n++}>{m[2]}</strong>);
    at = m.index + m[0].length;
  }
  if (at < text.length) parts.push(text.slice(at));
  return parts;
}

function lines(text: string): ReactNode {
  return text.split("\n").map((l, i) => (
    <Fragment key={i}>
      {i > 0 && <br />}
      {inline(l)}
    </Fragment>
  ));
}

export function Markdown({ text }: { text: string }): JSX.Element {
  return (
    <>
      {blocks(text).map((b, i) => {
        switch (b.kind) {
          case "code":
            return (
              <pre key={i}>
                <code>{b.text}</code>
              </pre>
            );
          case "ul":
            return (
              <ul key={i}>
                {b.items.map((x, j) => (
                  <li key={j}>{inline(x)}</li>
                ))}
              </ul>
            );
          case "ol":
            return (
              <ol key={i}>
                {b.items.map((x, j) => (
                  <li key={j}>{inline(x)}</li>
                ))}
              </ol>
            );
          case "h":
            return (
              <p key={i} className="assistent-h">
                <strong>{inline(b.text)}</strong>
              </p>
            );
          default:
            return <p key={i}>{lines(b.text)}</p>;
        }
      })}
    </>
  );
}
