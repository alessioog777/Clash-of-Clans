"""How runs end because of the screen, in the words of the panel."""

# How runs end that the window has a banner for (``app_text``).
WRONG_SHAPE = (
    "beendet: Das Bild des Spiels hat nicht das Format 16:10, das der Bot braucht. [F] richtet "
    "das: Das Spiel startet neu und der Bildschirm flackert etwa 20 Sekunden lang, auch wenn der "
    "Bot das Spiel später neu starten muss"
)
NO_MODE = (
    "beendet: Dieser Bildschirm kennt keine Größe im Format 16:10, wie 1920x1200 oder 1680x1050. "
    "Der Bot braucht einen anderen Bildschirm, im Querformat"
)
NOT_READY = (
    "beendet: Das geht im Format 16:9 noch nicht, es wurde nichts getan. [F] bringt das Spiel ins "
    "Format 16:10: Es startet neu und der Bildschirm flackert etwa 20 Sekunden lang, auch wenn "
    "der Bot das Spiel später neu starten muss"
)
NOT_FIXED = (
    "beendet: Das Bild des Spiels liess sich nicht auf das Format 16:10 bringen. "
    "Bitte den Bot noch einmal starten"
)
TOO_OFTEN = (
    "beendet: Das Spiel musste zu oft neu gestartet werden, dabei hat jedes Mal der Bildschirm "
    "geflackert. Bitte ins Spiel schauen und den Bot dann neu starten"
)
SCREEN_BUSY = (
    "beendet: Der Bildschirm liess sich nicht umstellen, meist wegen eines Programms im Vollbild. "
    "Bitte dieses Programm schließen, oder die Größe in den Anzeigeeinstellungen von Windows noch "
    "einmal wählen. Dann den Bot neu starten"
)
NOT_BACK = (
    "beendet: Die Größe des Bildschirms liess sich nicht zurückstellen. Bitte in den "
    "Anzeigeeinstellungen von Windows selbst wählen"
)
SHAPE_READY = "fertig: Das Spiel hat jetzt das richtige Format"
