"""OPNsense (plugin opnsense, docs/opnsense.md): de config van de firewall bewaren, met versies,
en terugzetten.

- config.py: een config.xml nakijken en de gegevens eruit halen, versleutelen zoals OPNsense
  (om een versleutelde export in te lezen of er een te maken), versleuteld bewaren, vergelijken.
- client.py: praten met OPNsense (de API met sleutel en geheim; voor volledig terugzetten de
  webinterface met gebruikersnaam en wachtwoord).
- backup.py: een versie nemen en bewaren, opruimen, de geplande taak.
"""
