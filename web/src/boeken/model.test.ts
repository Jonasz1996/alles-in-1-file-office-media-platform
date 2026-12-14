import { describe, expect, it } from "vitest";
import type { Author, Book } from "./api";
import {
  active,
  authorsSorted,
  booksOf,
  calendar,
  feedUrl,
  filtered,
  fromEdition,
  languagesOf,
  matches,
  move,
  parseView,
  pickLibrary,
  released,
  renderTemplate,
  seriesLabel,
  seriesOf,
  sorted,
  status,
  templateOk,
  termsFrom,
  titlesFrom,
  todayIso,
  upgradable,
  viewPath,
  wanted,
} from "./model";

function author(id: string, name: string, extra: Partial<Author> = {}): Author {
  return {
    id,
    name,
    sort_name: name.split(" ").reverse().join(", "),
    photo: null,
    monitored: true,
    monitor_new: "all",
    want: "ebook",
    path: null,
    folder_id: null,
    source: "openlibrary",
    ol_key: null,
    books: 0,
    have: 0,
    size: 0,
    ...extra,
  };
}

function book(id: string, title: string, extra: Partial<Book> = {}): Book {
  return {
    id,
    author_id: "a1",
    title,
    year: 2000,
    release_date: null,
    series: null,
    series_pos: null,
    language: "eng",
    monitored: true,
    want: "ebook",
    have: [],
    missing: ["ebook"],
    size: 0,
    cover: null,
    source: "openlibrary",
    added: "2026-12-01T10:00:00Z",
    grab: null,
    upgrade: [],
    ...extra,
  };
}

const pratchett = author("a1", "Terry Pratchett");
const asimov = author("a2", "Isaac Asimov", { monitored: false });
const authors = new Map([
  [pratchett.id, pratchett],
  [asimov.id, asimov],
]);

describe("boeken: adressen", () => {
  it("leest en maakt de weergave", () => {
    expect(parseView(undefined)).toBe("bibliotheek");
    expect(parseView("gewenst")).toBe("gewenst");
    expect(parseView("onzin")).toBe("bibliotheek");
    expect(viewPath("bibliotheek")).toBe("/boeken");
    expect(viewPath("kalender")).toBe("/boeken/kalender");
    expect(viewPath("boek", "a b")).toBe("/boeken/boek/a%20b");
  });

  it("kiest de bibliotheek uit het adres, dan de vorige keer, dan de eerste", () => {
    expect(pickLibrary(["x", "y"], "y", "x")).toBe("y");
    expect(pickLibrary(["x", "y"], "weg", "y")).toBe("y");
    expect(pickLibrary(["x", "y"], null, "weg")).toBe("x");
    expect(pickLibrary([], "x")).toBeNull();
  });
});

describe("boeken: stand van een boek", () => {
  it("binnen, deels, bezig, ontbreekt, niet gevolgd", () => {
    expect(status(book("1", "A", { have: ["ebook"], missing: [] }))).toBe("have");
    expect(status(book("1", "A", { want: "both", have: ["ebook"], missing: ["audiobook"] }))).toBe("partial");
    expect(status(book("1", "A", { grab: { id: "g", format: "ebook", state: "downloading", progress: 0.4 } }))).toBe("busy");
    expect(status(book("1", "A", { grab: { id: "g", format: "ebook", state: "failed", progress: 0 } }))).toBe("missing");
    expect(status(book("1", "A", { monitored: false }))).toBe("unmonitored");
    expect(active({ state: "importing" })).toBe(true);
    expect(active({ state: "imported" })).toBe(false);
  });

  it("verschenen: een datum die voorbij is, of alleen een jaar", () => {
    expect(released({ release_date: "2026-12-07", year: 2026 }, "2026-12-07")).toBe(true);
    expect(released({ release_date: "2027-01-10", year: 2027 }, "2026-12-07")).toBe(false);
    expect(released({ release_date: null, year: 2027 }, "2026-12-07")).toBe(false);
    expect(released({ release_date: null, year: null }, "2026-12-07")).toBe(true);
  });

  it("toont de reeks met nummer", () => {
    expect(seriesLabel({ series: "Discworld", series_pos: "8" })).toBe("Discworld #8");
    expect(seriesLabel({ series: "Discworld", series_pos: null })).toBe("Discworld");
    expect(seriesLabel({ series: null, series_pos: "1" })).toBeNull();
  });
});

describe("boeken: lijsten", () => {
  const books = [
    book("1", "Mort", { series: "Discworld", series_pos: "4", year: 1987, have: ["ebook"], missing: [] }),
    book("2", "Guards! Guards!", { series: "Discworld", series_pos: "8", year: 1989 }),
    book("3", "Equal Rites", { series: "Discworld", series_pos: "3", year: 1987, monitored: false }),
    book("4", "I, Robot", { author_id: "a2", year: 1950 }),
    book("5", "Good Omens", { series: null, year: 1990, want: "both", have: ["ebook"], missing: ["audiobook"] }),
  ];

  it("filtert op stand", () => {
    expect(filtered(books, "have").map((b) => b.id)).toEqual(["1", "5"]);
    expect(filtered(books, "missing").map((b) => b.id)).toEqual(["2", "4", "5"]);
    expect(filtered(books, "monitored").map((b) => b.id)).toEqual(["1", "2", "4", "5"]);
    expect(filtered(books, "all")).toHaveLength(5);
  });

  it("sorteert op schrijver en binnen een reeks op nummer", () => {
    expect(sorted(books, "author", authors).map((b) => b.id)).toEqual(["4", "3", "1", "2", "5"]);
    expect(sorted(books, "title", authors).map((b) => b.title)).toEqual([
      "Equal Rites",
      "Good Omens",
      "Guards! Guards!",
      "I, Robot",
      "Mort",
    ]);
    expect(sorted(books, "year", authors)[0].id).toBe("5");
    expect(booksOf(books, "a1").map((b) => b.id)).toEqual(["3", "1", "2", "5"]);
  });

  it("zoekt in titel, reeks en schrijver zonder accenten", () => {
    expect(matches(books[0], pratchett, "pratch")).toBe(true);
    expect(matches(books[0], pratchett, "DISCWORLD")).toBe(true);
    expect(matches(book("9", "Één café"), pratchett, "een cafe")).toBe(true);
    expect(matches(books[3], asimov, "mort")).toBe(false);
    expect(authorsSorted([pratchett, asimov], "").map((a) => a.id)).toEqual(["a2", "a1"]);
    expect(authorsSorted([pratchett, asimov], "terry").map((a) => a.id)).toEqual(["a1"]);
  });

  it("Gewenst: gevolgd, van een gevolgde schrijver, mist iets en al verschenen", () => {
    const future = book("6", "Nog niet uit", { year: null, release_date: "2027-02-01" });
    expect(wanted([...books, future], authors, "2026-12-07").map((b) => b.id)).toEqual(["5", "2"]);
  });

  it("de kalender: de laatste maand en wat komt, een jaar zonder datum achteraan", () => {
    const list = [
      book("1", "Vorige maand", { release_date: "2026-11-20" }),
      book("2", "Te oud", { release_date: "2026-10-01" }),
      book("3", "Januari", { release_date: "2027-01-15" }),
      book("4", "Ergens in 2027", { release_date: null, year: 2027 }),
      book("5", "Ook januari", { release_date: "2027-01-02" }),
      book("6", "Dit jaar zonder datum", { release_date: null, year: 2026 }),
    ];
    const months = calendar(list, "2026-12-07");
    expect(months.map((m) => m.key)).toEqual(["2026-11", "2027-01", "2027"]);
    expect(months[1].books.map((b) => b.id)).toEqual(["5", "3"]);
  });
});

describe("boeken: bewerken", () => {
  it("andere titels: één per regel, zonder lege en dubbele", () => {
    expect(titlesFrom("De kleuren van de magie\n\n  Kleur  \nkleur\n")).toEqual(["De kleuren van de magie", "Kleur"]);
  });

  it("een editie: hoes, ISBN, taal en haar titel als andere titel", () => {
    const b = { title: "Mort", alt_titles: ["Mort (NL)"] };
    expect(fromEdition(b, { title: "Mort", isbn: "9789022552540", language: "dut", cover_id: 12 })).toEqual({
      cover_id: 12,
      isbn: "9789022552540",
      language: "dut",
    });
    expect(fromEdition(b, { title: "Mort, de leerling van de dood", isbn: null, language: null, cover_id: null })).toEqual({
      alt_titles: ["Mort (NL)", "Mort, de leerling van de dood"],
    });
  });

  it("verschuift een formaat in de voorkeur", () => {
    expect(move(["epub", "mobi", "pdf"], 1, -1)).toEqual(["mobi", "epub", "pdf"]);
    expect(move(["epub", "mobi"], 1, 1)).toEqual(["epub", "mobi"]);
  });

  it("vandaag in de tijdzone van de browser", () => {
    expect(todayIso(new Date("2026-12-07T12:00:00Z"))).toMatch(/^2026-12-0[678]$/);
  });
});

describe("boeken: alles van Readarr (13-12)", () => {
  const list = [
    book("1", "Guards! Guards!", { series: "Discworld", series_pos: "8", have: ["ebook"], missing: [], upgrade: ["ebook"] }),
    book("2", "Mort", { series: "discworld", series_pos: "4", language: "dut" }),
    book("3", "Foundation", { author_id: "a2", have: ["audiobook"], missing: [], want: "audiobook", language: null }),
    book("4", "Sourcery", { series: "Discworld", series_pos: "5", monitored: false, have: ["ebook"], missing: [] }),
  ];

  it("filtert op niet gevolgd, kan beter, soort, reeks en taal", () => {
    expect(filtered(list, "unmonitored").map((b) => b.id)).toEqual(["4"]);
    expect(filtered(list, "upgrade").map((b) => b.id)).toEqual(["1"]);
    expect(filtered(list, "ebook").map((b) => b.id)).toEqual(["1", "4"]);
    expect(filtered(list, "audiobook").map((b) => b.id)).toEqual(["3"]);
    expect(filtered(list, "series").map((b) => b.id)).toEqual(["1", "2", "4"]);
    expect(filtered(list, "all", "dut").map((b) => b.id)).toEqual(["2"]);
    expect(filtered(list, "all", "").map((b) => b.id)).toEqual(["3"]);
    expect(languagesOf(list)).toEqual(["eng", "", "dut"]);
  });

  it("Beter formaat: gevolgd, van een gevolgde schrijver, en kan beter", () => {
    expect(upgradable(list, authors).map((b) => b.id)).toEqual(["1"]);
  });

  it("reeksen: per naam (zonder hoofdletters), op nummer, en of ze volledig zijn", () => {
    const [discworld] = seriesOf(list);
    expect(discworld.name).toBe("Discworld");
    expect(discworld.books.map((b) => b.series_pos)).toEqual(["4", "5", "8"]);
    expect([discworld.have, discworld.complete]).toEqual([2, false]);
    expect(seriesOf(list, "foundation")).toEqual([]);
  });

  it("woorden: één per regel, zonder lege en dubbele", () => {
    expect(termsFrom("retail\n\n  /\\bepub\\b/ \nRetail\nkepub")).toEqual(["retail", "/\\bepub\\b/", "kepub"]);
  });

  it("vult een sjabloon in zoals de server (lege stukjes en streepjes weg)", () => {
    const v = { Schrijver: "Terry Pratchett", Titel: "Mort", Jaar: null, Reeks: "Discworld", Deel: "4" };
    expect(renderTemplate("{Titel} ({Jaar})", v)).toBe("Mort");
    expect(renderTemplate("{Reeks} {Deel} - {Title} - {Author}", v)).toBe("Discworld 4 - Mort - Terry Pratchett");
    expect(renderTemplate("{Titel} - {Jaar}", v)).toBe("Mort");
    expect(renderTemplate("[{Jaar}] {Titel}", v)).toBe("Mort");
  });

  it("neemt alleen sjablonen aan die de server aanneemt", () => {
    expect(templateOk("{Schrijver}")).toBe(true);
    expect(templateOk("{Author Name}")).toBe(false);
    expect(templateOk("{Titel}/{Jaar}")).toBe(false);
    expect(templateOk("..{Titel}")).toBe(false);
    expect(templateOk("Boeken")).toBe(false);
    expect(templateOk("{Onbekend}")).toBe(false);
  });

  it("de iCal-link met het adres van de server", () => {
    const path = "/api/v1/boeken/kalender.ics?key=ab.cd";
    expect(feedUrl("https://media.example", path, false)).toBe("https://media.example/api/v1/boeken/kalender.ics?key=ab.cd");
    expect(feedUrl("https://media.example", path, true)).toBe("https://media.example/api/v1/boeken/kalender.ics?key=ab.cd&ongevolgd=1");
  });

  it("de instellingen hebben een eigen adres", () => {
    expect(parseView("instellingen")).toBe("instellingen");
    expect(viewPath("instellingen", "lijsten")).toBe("/boeken/instellingen/lijsten");
  });
});
