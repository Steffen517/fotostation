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
   Weg A - direkt über USB (empfohlen, kein Zusatzprogramm):
     - Kamera per USB direkt am PC anschließen (ohne Hub), einschalten.
     - Wahlrad auf P, Av, Tv oder M (nur dann gehen ISO und Belichtung).
     - Qualität auf JPEG stellen.
     - EOS Utility, digiCamControl und EOS Webcam Utility schließen.
     - In der Fotostation: Bildquelle "EOS 600D direkt über USB".
     - Die Fotos gehen an den PC, nicht auf die Speicherkarte.
     - Klappt etwas nicht: die Datei %LOCALAPPDATA%\Fotostation\kamera.log
       weitergeben. Darin stehen nur die Kamera-Befehle und Dateinamen.
   Weg B - digiCamControl:
     - digiCamControl von https://digicamcontrol.com installieren.
     - Dort den Webserver einschalten und neu starten.
     - In der Fotostation: Bildquelle "EOS 600D über digiCamControl".
     - Den Webserver (Port 5513) nicht in der Firewall freigeben.
   Weg C - Ordner überwachen:
     - EOS Utility speichert die Fotos in einen Ordner, an der Kamera wird
       ausgelöst. In der Fotostation diesen Ordner wählen.

6. Fotografieren: am PC oder an der Kamera
   Rechts oben auf der Startseite "Fotografieren" umschalten.
   - Am PC: Live-Bild, Auslösen per Knopf oder Leertaste.
   - An der Kamera: durch den Sucher fotografieren und dort auslösen. Das Kabel
     bleibt angeschlossen, die Fotos erscheinen nach und nach in der Auswahl.

7. Auswählen, drucken, senden
   - Fotos anklicken (nochmal anklicken wählt ab). "Abzüge" gilt für das
     zuletzt angeklickte Foto; 0 heißt: nicht drucken, nur senden.
   - "Foto bearbeiten" oder Doppelklick: zuschneiden. Dann "Übernehmen".
   - Auf der Seite "Ausgeben" alle gewählten Fotos drucken und/oder senden.
   - Die Auswahl zeigt die Fotos von gestern und heute.

Fotos werden unter Bilder\Fotostation\<Datum> gespeichert.
Bei Problemen: %LOCALAPPDATA%\Fotostation\fehler.log
