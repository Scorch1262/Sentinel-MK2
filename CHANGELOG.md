# Änderungen

## 1.1.0
- RTSP-Kameras mit **Benutzer und Kennwort**: eigene Felder „Anmeldung“ je Stream (Kennwortfeld mit Anzeigen-Knopf)
- Sonderzeichen im Kennwort (z. B. `@ : / # % ä`) sind erlaubt – Sentinel kodiert sie beim Verbinden
  automatisch für ffmpeg, Aufnahme, Vorlauf-Puffer und Stream-Test
- Zugangsdaten, die direkt in der URL stehen (`rtsp://benutzer:kennwort@…`), werden beim Eintragen und
  beim Start automatisch in die Felder übernommen – auch unkodierte Sonderzeichen und Einträge aus Sentinel MK1
- Kennwort wird in der Oberfläche, der API und im Protokoll nie im Klartext angezeigt; beim Speichern bleibt
  ein unverändertes Kennwort erhalten

## 1.0.0
- Erste Version von Sentinel MK2 – abgeleitet von Sentinel MK1 v2.9.1, **ohne KI-Bilderkennung**
- Läuft auf jedem Linux-Gerät ohne NVIDIA-GPU oder NPU: Intel/AMD und ARM, z. B. Ubuntu, Debian,
  Raspberry Pi OS oder OpenWrt (GL.iNet Brume 2)
- Entfernt: Objekterkennung (YOLOX/NanoDet), Gesichts- und Personen-Wiedererkennung, Galerie,
  Objekt-Datenbank, Kategorien, gelernte Fehlerkennungen, TensorRT/GPU, Jetson-Lüfterregelung
- Bewegungserkennung neu aufgebaut: ffmpeg liefert direkt ein kleines Graustufenbild (256×144) –
  kaum Rechenlast, auch mit mehreren Kameras auf schwachen Geräten
- Mehrere bewegte Bereiche werden im Live-Bild einzeln rot umrahmt, Pegelanzeige je Kamera
- Neu je Stream: Bereiche ausblenden (Raster 32×18, im Kamerabild malen), Empfindlichkeit,
  Bilder bis zum Ereignis, Ende nach Ruhe, Pause zwischen Ereignissen, Hardware-Dekoder versuchen
- Alarmregeln für Bewegung: je Stream oder alle, Mindestfläche, Anzahl in Zeitraum, mehrere
  Streams, nur zu bestimmten Uhrzeiten (auch über Mitternacht); Meldung per Oberfläche/Ton, MQTT, Webhook
- Ein Installer `install.sh` für Ubuntu/Debian (systemd) und OpenWrt (procd); übernimmt Kameras
  und MQTT einer vorhandenen Sentinel-MK1-Installation
- Eigener Port (8098), eigener Dienst (`sentinel2`) und eigenes MQTT-Präfix (`sentinel2`) –
  läuft bei Bedarf parallel zu Sentinel MK1
