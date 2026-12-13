"""Printserver (plugin printserver, docs/printserver.md).

CUPS doet de drivers en de wachtrijen, in een eigen container (infra/printserver), en is alleen
bereikbaar via zijn Unix-socket in een gedeelde map. Alles wat klanten zien, is eigen code in het
API-proces (alleen geladen als de plugin aan staat): IPP en AirPrint (`front`), LPD (`lpd`), raw
9100 (`raw`) en printen via de eigen SMB-server (`smbprint`), met de rechten per printer uit
Beheer (`config`). `cups` praat met CUPS, `ipp` is het berichtformaat.
"""
