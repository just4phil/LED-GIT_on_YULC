#pragma once	// Include-Schutz: der Inhalt wird pro .cpp-Datei nur einmal gelesen

//=====================================================================
// pixmobIr.h - IR-Sender für PixMob-Armbänder (nur Lampen mit HAS_PIXMOB_IR; im PC-Simulator ersetzt durch
// sim/simPixmob.cpp, das dieselben Funktionen mit nachgebildeter Sendezeit bereitstellt)
//=====================================================================
// WORUM ES GEHT
// An Kanal 2 (GPIO 2) der Lampe hängt statt eines LED-Strips die IR-Sendeplatine (docs/PixMob-IR-Sender.html).
// Diese Datei schickt fertige Befehle (Bitfolgen aus pixmobFrame.h) dorthin, OHNE die Show anzuhalten:
//   - Den 38-kHz-Träger erzeugt die LEDC-PWM-Hardware des ESP32 von selbst (läuft immer, kostet keine CPU).
//   - Ein eigener Hardware-Timer (Timer 1; Timer 0 ist der 2-ms-Takt der Show) meldet sich alle 700 µs = eine
//     Bitzeit. Seine Interrupt-Routine verbindet den Pin je Bit mit dem Träger (1) oder legt ihn auf Low (0).
//     Das Umschalten geht über die "GPIO-Matrix" des ESP32 (ein Registerzugriff, im Interrupt erlaubt).
//   - Befehle kommen in eine kleine Warteschlange (PIXMOB_QUEUE Plätze). Zwischen zwei Rahmen bleibt eine Pause
//     (PIXMOB_GAP_MS), damit die Bänder die Rahmen auseinanderhalten.
// RMT (die Hardware, die FastLED für die LEDs benutzt) wird bewusst nicht verwendet: zwei RMT-Nutzer neben
// FastLED 3.5.0 vertragen sich nicht sicher (Kap. 13.2 der Anleitung).
//
// Wer ruft was:  main.cpp setup() -> pixmobIr_begin(),  main.cpp loop() -> pixmobIr_loop() (Wächter),
//                pixmobShow.cpp -> pixmobIr_send() (zum richtigen Zeitpunkt im Song).

#include <stdint.h>
#include "pixmobFrame.h"

#define PIXMOB_QUEUE	4	// so viele Befehle können auf das Senden warten; ist die Schlange voll, fällt ein neuer weg

/** @brief Pins, Träger und Bit-Timer einrichten. Danach ist der Pin Low, es wird nichts gesendet. */
void pixmobIr_begin();

/**
 * @brief Einen fertigen Befehl in die Warteschlange stellen (kehrt sofort zurück)
 * @return false, wenn die Schlange voll war (Befehl verworfen)
 */
bool pixmobIr_send(const PixmobBits& bits);

/** @brief true, solange ein Befehl gesendet wird oder noch einer wartet */
bool pixmobIr_busy();

/**
 * @brief Wächter, aus loop() aufrufen: hängt der Träger länger als PIXMOB_CARRIER_MAX_MS ununterbrochen am Pin
 *        (dürfte nie passieren - nur falls der Bit-Timer stehen bleibt), wird er hart abgeschaltet.
 *
 * Die Hardware der Platine ist auch bei Dauer-An sicher (27-Ω-Widerstände, Kap. 8); der Wächter verhindert nur
 * unnötige Sendezeit.
 */
void pixmobIr_loop();
