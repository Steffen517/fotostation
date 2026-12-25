FOTOSTATION - Anleitung
=======================

1. Installieren (einmalig)
   - Auf GitHub unter "Releases" die Datei Fotostation-Setup-x.y.z.exe laden.
   - Doppelklicken. Python oder Administratorrechte sind nicht nötig.
   - Meldet Windows "Der Computer wurde durch Windows geschützt" (das Setup ist
     nicht signiert): "Weitere Informationen", dann "Trotzdem ausführen".

2. Starten und Updates
   - Start über das Symbol "Fotostation" auf dem Desktop.
   - Das Programm beginnt im TESTMODUS mit Testbildern. Es wird nichts
     wirklich gedruckt oder versendet.
     Testdrucke und Test-E-Mails liegen unter %LOCALAPPDATA%\Fotostation.
   - Gibt es eine neue Version, erscheint oben der Knopf "Update".
     Einstellungen und Fotos bleiben erhalten.

3. Absender-E-Mail eintragen
   Einstellungen > Absender-E-Mail: Name, Adresse, Anbieter und Passwort.
   "Testmail an mich senden" prüft die Daten (verschickt auch im Testmodus).
   Bei den meisten Anbietern muss man den Versand aus Programmen erlauben
   oder ein App-Passwort anlegen. Der Hinweis unter "Anbieter" sagt, was nötig ist.
   Das Passwort liegt in der Windows-Anmeldeinformationsverwaltung.

4. Drucker (Canon SELPHY CP1500)
   - In Windows einrichten, Postkartenpapier einlegen.
   - ZUERST aus der Windows-Fotoanzeige einen Testdruck machen: in Farbe und
     im Postkartenformat.
   - Kommt er nur in Grau oder fehlt das Format: Drucker-Firmware auf 1.0.7.0
     oder neuer bringen, Drucker in Windows entfernen und neu hinzufügen.
     (Von Nutzern berichtet, nicht von Canon bestätigt.)
   - Dann im Programm unter Einstellungen > Kamera und Drucker den Testmodus
     ausschalten.
   - Wird beim randlosen Druck zu viel abgeschnitten oder bleibt ein weißer
     Streifen, den Wert "Randlos vergrößern um" anpassen.

5. Kamera (Canon EOS 600D)
   Weg A - digiCamControl (mit Live-Bild und Auslösen am PC):
     - digiCamControl von https://digicamcontrol.com installieren.
     - Dort in den Einstellungen den Webserver einschalten und neu starten.
     - Kamera per USB anschließen, auf JPEG stellen, EOS Utility schließen.
     - In der Fotostation: Bildquelle "EOS 600D über digiCamControl".
     - Den Webserver (Port 5513) nicht in der Firewall freigeben.
   Weg B - Ordner überwachen:
     - EOS Utility speichert die Fotos in einen Ordner, an der Kamera wird
       ausgelöst. In der Fotostation diesen Ordner wählen.

Fotos werden unter Bilder\Fotostation\<Datum> gespeichert.
Bei Problemen: %LOCALAPPDATA%\Fotostation\fehler.log
