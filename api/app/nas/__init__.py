"""Het platform als NAS (docs/nas-protocollen.md): SFTP, FTP, NFS en SMB als plugins.

- `access`: wie mag wat, per protocol (setting "nas_access"), en inloggen met een app-wachtwoord.
- `vfs`: de bestanden van een gebruiker als een eenvoudig bestandssysteem, via dezelfde functies
  als /api/v1/files en WebDAV (quotum, versies, prullenbak, live updates).
- `sftp`: de SFTP-server (plugin nas-sftp).

De kern importeert niets hiervan: alleen de plugins (app/plugins/catalog.py).
"""
