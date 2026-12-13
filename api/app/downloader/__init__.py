"""Downloader (plugin downloader, vervangt pyLoad; docs/downloader.md): alles downloaden naar
een map in Bestanden of naar de eigen pc. links.py herkent de links, fetch.py downloadt http(s)
en ftp(s) hervatbaar en in stukken, service.py is de wachtrij (één node tegelijk) en het afwerken
(ClamAV, uitpakken, in Bestanden zetten). Video's gaan via de YouTube-helper (yt-dlp), torrents
via Media → Torrents (qBittorrent van mediabeheer)."""
