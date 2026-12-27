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

   Fotos löschen: in der Fotoauswahl antippen, dann "Gewählte löschen" (oder
   Taste Entf). Sie verschwinden auch vom Gästebildschirm und liegen danach im
   Ordner "Papierkorb" im Speicherordner (normalerweise Bilder\Fotostation).
   Dort kann man sie zurückholen oder endgültig löschen.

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
   - Beim ersten Anschließen unter Einstellungen > Kamera und Drucker:
     "Druckeinstellungen öffnen" (randlos wählen, falls angeboten), dann
     "Testseite drucken" (druckt auch im Testmodus). Der Rahmen soll an allen Kanten zu sehen oder knapp
     abgeschnitten sein, das Quadrat 50 mm messen, die Farbfelder bunt sein.
   - Stimmt etwas nicht: "Druckerbericht speichern" und die Datei weitergeben.
   - Meldet Windows nach dem Senden ein Problem (offline, Papier leer ...),
     erscheint oben ein Hinweis und du bekommst die Meldung. Ob der CP1500 das
     zuverlässig meldet, ist noch nicht getestet.
   - "Quadrat" wird immer mit Schnittmarken auf eine Postkarte gedruckt.
   - Wird beim randlosen Druck zu viel abgeschnitten oder bleibt ein weißer
     Streifen, den Wert "Randlos vergrößern um" anpassen.

   Drucken ohne Windows (Notlösung, wenn Windows den Drucker nicht erkennt):
   - Der SELPHY braucht einen Stick mit USB-C-Stecker (Format FAT32 oder
     exFAT). Den Stick in den PC stecken. Unter "Ausgeben" auf "Für den Drucker auf
     USB-Stick speichern" klicken und den Stick wählen.
   - Gespeichert wird je ein Bild für jedes gewählte Foto mit mindestens
     1 Abzug, so zugeschnitten und gestaltet wie beim Drucken.
   - Stick sicher entfernen, am SELPHY einstecken und dort drucken. Anzahl und
     randlos stellt man am Drucker ein.
   - Diese Blätter zählt das Programm nicht beim Papiervorrat mit.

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
   - Beim Zuschneiden stehen links alle Fotos klein untereinander:
     antippen zeigt es groß, der Haken oben rechts wählt es für den Auftrag.
   - Auf der Seite "Ausgeben" alle gewählten Fotos drucken und/oder senden.
   - Die Auswahl zeigt die Fotos von gestern und heute.

8. Gästebildschirm (zweiter Monitor mit Touch) - die Fotobox
   - In Windows mit Windows-Taste + P "Erweitern" wählen, dann unter
     Einstellungen > Gäste-Bildschirm "Auf dem zweiten Monitor anzeigen".
     Dort auch: Name des Anlasses, eigenes Startbild, Drucken und E-Mail
     erlauben, Höchstmengen, PIN zum Beenden.
   - Startbild: Eine Berührung irgendwo genügt.
   - "Serie" (drei Aufnahmen auf einer Karte) oder "Porträt" (eine Aufnahme).
     Es zählt 3-2-1, jedes Foto ist kurz zu sehen.
   - Danach: Drucken (Anzahl mit - und +), Per E-Mail, Neue Aufnahme, Fertig.
     Bei einer Serie enthält die E-Mail die Karte und die drei Einzelfotos.
   - "Eure Bilder ansehen" zeigt alle Fotos seit dem letzten "Neue Gäste";
     man kann eines oder mehrere antippen und "Weiter" wählen.
   - Nach einer Minute ohne Berührung kommt wieder das Startbild.
   - Gäste fotografieren nur, wenn beim Bediener "Am PC" gewählt ist. Bei
     "An der Kamera" führt die Berührung direkt zu den Bildern.

9. Vorrat und Meldungen
   - Der CP1500 meldet keinen Füllstand. Das Programm zählt deshalb die an den
     Drucker übergebenen Blätter (nicht im Testmodus). Die Zahlen sind
     Schätzwerte.
   - Nach dem Nachfüllen: "Vorrat ansehen" > "Papier nachgelegt" oder
     "Neue Farbkassette" > Speichern. Beim ersten Mal dort den echten Bestand
     und die Kassettengröße eintragen.
   - Einstellungen > Vorrat und Meldungen: ab welchem Rest gewarnt wird.
     Jede Unterschreitung wird einmal gemeldet.
   - WhatsApp über den fremden, kostenlosen Dienst CallMeBot (ohne Garantie,
     nur für den privaten Gebrauch):
       1. Auf https://www.callmebot.com die aktuelle Bot-Nummer nachsehen und
          als Kontakt speichern. Ist der Bot voll, später erneut versuchen.
       2. Ihr per WhatsApp schreiben: I allow callmebot to send me messages
       3. Den Schlüssel aus der Antwort mit deiner Handynummer in den
          Einstellungen eintragen, dann "Testnachricht senden".
   - Zusätzlich oder ersatzweise: Meldung per E-Mail an die Absender-Adresse.
   - Beides braucht Internet. Die Warnung im Programm erscheint immer.
   - Ein leeres Fach oder eine leere Kassette, die der Drucker erst während des
     Drucks bemerkt, sieht man nur am Drucker.

Fotos werden unter Bilder\Fotostation\<Datum> gespeichert.
Bei Problemen: %LOCALAPPDATA%\Fotostation\fehler.log
