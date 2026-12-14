// Plugin afvalkalender (api/app/routers/afval.py): postcode, straat en huisnummer kiezen bij
// recycleapp.be; het adres wordt een abonnement dat elke dag ververst. Wijzigen (naam, kleur,
// interval), verversen en opzeggen gaat in de lijst Abonnementen erboven. Eigen chunk: alleen
// geladen als de plugin aan staat.

import { type FormEvent, type JSX, useEffect, useState } from "react";
import { api } from "../api";
import { errorText, t } from "../i18n";
import { Button } from "../ui/Button";
import { Field } from "../ui/Field";
import { toast } from "../ui/toast";
import type { DavCollection } from "./api";

const API = "/api/v1/afval";

interface Zipcode {
  id: string;
  code: string;
  name: string;
}

interface Street {
  id: string;
  name: string;
  /** De postcode-regel (deelgemeente) van de straat: 9506 heeft er meer dan één. */
  zipcode_id: string;
  city: string;
}

/** Zoekt na een korte pauze in het typen; [] onder 2 tekens. */
function useSearch<T>(q: string, load: (q: string) => Promise<T[]>, deps: unknown[]): { list: T[]; busy: boolean; error: string | null } {
  const [state, setState] = useState<{ list: T[]; busy: boolean; error: string | null }>({ list: [], busy: false, error: null });
  useEffect(() => {
    const s = q.trim();
    if (s.length < 2) {
      setState({ list: [], busy: false, error: null });
      return;
    }
    let live = true;
    setState((old) => ({ ...old, busy: true, error: null }));
    const timer = window.setTimeout(() => {
      load(s).then(
        (list) => live && setState({ list, busy: false, error: null }),
        (err: unknown) => live && setState({ list: [], busy: false, error: errorText(err) }),
      );
    }, 300);
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
  }, [q, ...deps]);
  return state;
}

export default function WasteCalendar({ onAdded }: { onAdded: () => void }): JSX.Element {
  const [zipQ, setZipQ] = useState("");
  const [streetQ, setStreetQ] = useState("");
  const [pick, setPick] = useState("");
  const [number, setNumber] = useState("");
  const [name, setName] = useState(t("agenda.waste.nameDefault"));
  const [color, setColor] = useState("#2e7d32");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const code = /^\d{4}$/.test(zipQ.trim()) ? zipQ.trim() : "";
  // Alleen ter info: welke (deel)gemeenten bij de postcode horen
  const zips = useSearch<Zipcode>(code, (q) => api.request<Zipcode[]>("GET", `${API}/postcodes?${new URLSearchParams({ q })}`), []);
  // Straten in alle deelgemeenten van de postcode; de keuze geeft ook de juiste regel
  const streets = useSearch<Street>(
    code ? streetQ : "",
    (q) => api.request<Street[]>("GET", `${API}/straten?${new URLSearchParams({ postcode: code, q })}`),
    [code],
  );
  const key = (s: Street) => `${s.zipcode_id}|${s.id}`;
  const chosen = streets.list.find((s) => key(s) === pick) ?? null;

  // Het eerste resultaat staat meteen gekozen
  useEffect(() => {
    if (!streets.list.some((s) => key(s) === pick)) setPick(streets.list[0] ? key(streets.list[0]) : "");
  }, [streets.list, pick]);
  const cities = [...new Set(zips.list.flatMap((z) => z.name.split(", ")).filter(Boolean))].join(", ");

  async function add(e: FormEvent) {
    e.preventDefault();
    if (busy || !chosen || !number.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const c = await api.request<DavCollection>("POST", API, {
        zipcode_id: chosen.zipcode_id,
        street_id: chosen.id,
        house_number: number.trim(),
        name: name.trim() || null,
        color,
      });
      toast(t("agenda.waste.added", { n: c.items }));
      setNumber("");
      onAdded();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  const hint = (s: { busy: boolean; error: string | null; list: unknown[] }, q: string, base: string) =>
    s.error ?? (s.busy ? t("agenda.waste.searching") : q.trim().length >= 2 && s.list.length === 0 ? t("agenda.waste.none") : base);

  return (
    <section aria-labelledby="agenda-waste">
      <h2 id="agenda-waste">{t("agenda.waste.title")}</h2>
      <p className="muted">{t("agenda.waste.intro")}</p>
      <form className="agenda-subscribe" onSubmit={(e) => void add(e)}>
        <Field label={t("agenda.waste.zipcode")} hint={hint(zips, code, cities || t("agenda.waste.zipcodeHint"))}>
          {(c) => <input {...c} inputMode="numeric" value={zipQ} maxLength={4} autoComplete="postal-code" onChange={(e) => setZipQ(e.target.value)} />}
        </Field>
        <Field label={t("agenda.waste.street")} hint={hint(streets, code ? streetQ : "", t("agenda.waste.streetHint"))}>
          {(c) => <input {...c} value={streetQ} maxLength={100} disabled={!code} autoComplete="address-line1" onChange={(e) => setStreetQ(e.target.value)} />}
        </Field>
        {streets.list.length > 0 && (
          <select aria-label={t("agenda.waste.street")} value={pick} onChange={(e) => setPick(e.target.value)}>
            {streets.list.map((s) => (
              <option key={key(s)} value={key(s)}>
                {s.city ? `${s.name} (${s.city})` : s.name}
              </option>
            ))}
          </select>
        )}
        <Field label={t("agenda.waste.number")}>
          {(c) => <input {...c} value={number} maxLength={20} onChange={(e) => setNumber(e.target.value)} />}
        </Field>
        <Field label={t("agenda.waste.name")}>
          {(c) => <input {...c} value={name} maxLength={200} onChange={(e) => setName(e.target.value)} />}
        </Field>
        <Field label={t("agenda.subscribe.color")}>
          {(c) => <input {...c} type="color" value={color} onChange={(e) => setColor(e.target.value)} />}
        </Field>
        {error && (
          <p className="field-error" role="alert">
            {error}
          </p>
        )}
        <Button type="submit" variant="primary" busy={busy} disabled={!chosen || !number.trim()}>
          {t("agenda.waste.add")}
        </Button>
      </form>
    </section>
  );
}
