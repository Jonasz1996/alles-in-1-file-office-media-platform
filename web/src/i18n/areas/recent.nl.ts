// Recent (BACKLOG punt 13): de pagina /recent (recent/).
export default {
  title: "Recent",
  intro: "Je laatst gewijzigde en geüploade bestanden, uit alle mappen.",
  empty: "Nog geen bestanden.",
  today: "Vandaag",
  yesterday: "Gisteren",
  more: "Meer tonen",
  // BACKLOG punt 25: de pagina /favorieten
  favorites: {
    title: "Favorieten",
    intro: "Mappen en bestanden met een ster. Een ster zet je via het menu van een map of bestand.",
    empty: "Nog geen favorieten.",
    remove: "Ster weghalen bij {name}",
    tooMany: "Alleen de eerste 500 staan hier.",
  },
  // BACKLOG punt 32: de pagina /activiteit (ook per map: ?map=<id>)
  activity: {
    title: "Activiteit",
    intro: "Wie wat toevoegde, wijzigde, verplaatste, weggooide of deelde, de nieuwste eerst. Ook wat anderen deden in mappen die je met hen deelt.",
    introFolder: "Wat er gebeurde in {name} en alles daaronder.",
    all: "Alle activiteit",
    empty: "Nog geen activiteit.",
    you: "Jij",
    someone: "Iemand via een link of het systeem",
    action: {
      created: "toegevoegd",
      updated: "nieuwe inhoud",
      renamed: "hernoemd (was {detail})",
      moved: "verplaatst naar {place}",
      deleted: "naar de prullenbak",
      restored: "teruggezet uit de prullenbak",
      shared: "gedeeld met {detail}",
      linked: "openbare link gemaakt",
    },
    gone: "Niet meer te openen",
  },
};
