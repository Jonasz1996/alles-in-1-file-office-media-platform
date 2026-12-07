"""Taken (plugin `taken`, vervangt Microsoft To Do; docs/taken.md).

Een takenlijst is een agenda (dav_collection) waarin taken passen, een taak een VTODO
(dav_object): dezelfde gegevens als in de agenda en in Tasks.org of Thunderbird via CalDAV, zodat
synchroniseren met de telefoon gewoon blijft werken. Geen eigen tabellen.

- vtodo.py: een VTODO lezen en de eigenschappen die Taken beheert wijzigen (de rest blijft staan)
- store.py: lijsten, taken en stappen uit de database, Mijn dag en de voorkeuren per gebruiker
- herinneringen.py: de herinneringen (VALARM) als melding (bel, ntfy, mail)
- overnemen.py: Microsoft To Do (Microsoft Graph, aanmelden met een code), JSON, CSV en iCalendar
"""
