"""Synchroniseren (plugin `sync`, docs/synchroniseren.md): het platform als Syncthing-apparaat.

Bestaande Syncthing-apparaten (pc's, telefoons, NAS) koppelen aan het platform zoals aan elk ander
Syncthing-apparaat: het Block Exchange Protocol (BEP v1) is hier zelf gebouwd. Het platform is
één apparaat voor alle gebruikers; elke gebruiker koppelt eigen apparaten en deelt er mappen uit
Bestanden mee.

- ident: het eigen certificaat en apparaat-ID's
- tls, conn, proto, lz4: de verbinding en de berichten
- store: de index per map en apparaat in de database (sync_file)
- fs: lezen en schrijven in Bestanden (blobs, versies, prullenbak)
- folder: scannen, de globale versie bepalen, ophalen, conflicten
- ignore: negeerpatronen (.stignore)
- engine: de motor (één per cluster, achter een eigen advisory lock)
- manage: mappen aanmaken en aanvaarden (gedeeld door router en motor)
- qr: de QR-code met het apparaat-ID
"""
