// De favorieten rechts in de balk (tabbladbalk, testronde 8/12) wijken als eerste als de balk te
// smal is: eerst alleen het icoon (de naam blijft in de tooltip en voor een schermlezer), passen ook
// de iconen niet allemaal, dan vallen de laatste weg (in de launcher staan ze allemaal). Pas daarna
// scrollen de categorieën opzij, zoals voorheen. Zonder dit knipte de balk op 1440 px "Werkplaats"
// en de laatste favoriet half af.
import { type RefObject, useLayoutEffect } from "react";

/**
 * Past de favorieten (`.nav-favorites` in `bar`) aan de ruimte aan. `key` verandert als er iets
 * anders in de balk staat (andere favorieten, categorieën, taal of naam): dan opnieuw met namen.
 */
export function useFitFavorites(bar: RefObject<HTMLElement | null>, key: string): void {
  useLayoutEffect(() => {
    const header = bar.current;
    const favs = header?.querySelector<HTMLElement>(".nav-favorites");
    if (!header || !favs) return;
    const menu = header.querySelector<HTMLElement>("#hoofdmenu");
    const links = () => [...favs.children] as HTMLElement[];
    // De favorieten die op een tweede regel staan of rechts buiten de balk vallen
    const outside = () => {
      const box = favs.getBoundingClientRect();
      const top = links()[0]?.getBoundingClientRect().top ?? 0;
      return links().filter((a) => {
        const r = a.getBoundingClientRect();
        return r.top > top + 1 || r.right > box.right + 1;
      });
    };
    // De breedte van de balk waarop de namen niet pasten: pas als hij breder wordt, opnieuw proberen
    let narrowAt = 0;
    const fit = () => {
      if (favs.offsetParent === null) return; // telefoon: de favorieten staan in de onderbalk
      for (const a of links()) a.hidden = false;
      const width = header.clientWidth;
      if (favs.dataset.fit === "icons" && width > narrowAt) delete favs.dataset.fit;
      const scrolls = !!menu && menu.scrollWidth > menu.clientWidth + 1;
      if (!favs.dataset.fit && (scrolls || outside().length > 0)) {
        narrowAt = width;
        favs.dataset.fit = "icons";
      }
      for (const a of outside()) a.hidden = true; // ook weg voor de tab-toets
    };
    fit();
    // Bij een andere breedte, of als er later iets bij komt (de bel, de assistent, een lettertype).
    // Een frame later: een wijziging in de callback zelf gaf "ResizeObserver loop" in de console
    let frame = 0;
    const later = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(fit);
    };
    const ro = new ResizeObserver(later);
    for (const el of [header, favs, menu]) if (el) ro.observe(el);
    void document.fonts?.ready.then(later);
    return () => {
      ro.disconnect();
      cancelAnimationFrame(frame);
    };
  }, [bar, key]);
}
