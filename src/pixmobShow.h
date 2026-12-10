#pragma once	// Include-Schutz: der Inhalt wird pro .cpp-Datei nur einmal gelesen

//=====================================================================
// pixmobShow.h - PixMob-Armbänder des Publikums als Teil der Show
//=====================================================================
// WORUM ES GEHT
// Ein Part meldet seine PixMob-Befehle an - genau wie Blinder oder Übergänge (fxPipeline.h): am Anfang des
// Part-"case", bei JEDEM Durchlauf. fxPixmob() rechnet aus der Zeit seit Part-Beginn (millisCounterForProgChange),
// ob ein Befehl fällig ist, und gibt ihn dann an den IR-Sender (pixmobIr.h). Jeder Befehl geht pro Part (bzw. pro
// Rastertreffer) genau einmal raus; switchToPart() setzt die Anmeldungen über pixmobShow_partReset() zurück.
//
// Timing: Ein Band reagiert erst, wenn der ganze Rahmen angekommen ist (30-50 ms). Damit es GENAU auf dem Beat
// aufleuchtet, beginnt das Senden um die Rahmendauer früher. Die zweite Lampe sendet einen Zeitschlitz
// (PIXMOB_SLOT_MS) später, damit sich die beiden Sender in der Mitte des Publikums nicht überlagern.
//
// Zwei Wege zu einem Befehl:
//   1. AUTOMATISCH (seit 10.12.2026, Wunsch des Users: "die pixmob effekte eher an die effekte anstatt an den song
//      koppeln"): jeder Blinder (auch nur auf Matrix/Gitarre), jedes Strobo-Tor (fxGate) und die Blitze der Lampen-
//      Effekte (Beat-Blitz, Frage/Antwort, Ping-Pong) melden ihren nächsten Treffer mit pixmobCue(), FastBling sendet mit pixmobBurst() so schnell es geht - ohne
//      dass im Song etwas steht. Abschalten: PIXMOB_AUTO in definitions.h (alles) oder fxPixmobAuto(false) im Part
//      (show.yaml: pixmob_auto: false). In Song 0 (Songpause) bleibt die Automatik aus.
//   2. VON HAND im Song: fxPixmob() / fxPixmobReset() aus show.yaml (Schlüssel pixmob:, tools/songgen.py) - für
//      Sonderfälle wie eigene Farben, Funkeln mit chance oder "Bänder aus".
// Alle Geräte rufen die Funktionen auf; senden tun nur Lampen mit HAS_PIXMOB_IR (definitions.h) - im PC-Simulator an
// den nachgebildeten Sender sim/simPixmob.cpp (showview zeigt damit das Publikum). Auf allen anderen Geräten kosten sie
// praktisch nichts.

#include <stdint.h>
#include <FastLED.h>		// CRGB
#include "definitions.h"	// FX_BLINDER_SLOTS
#include "pixmobFrame.h"	// PixmobTime, PixmobChance (PIX_T..., PIX_C...)

/**
 * @brief Einen PixMob-Befehl im laufenden Part anmelden (bei jedem Durchlauf des Parts aufrufen)
 *
 * @param slot      Platz 0..FX_PIXMOB_SLOTS-1: jeder Befehl eines Parts braucht seinen eigenen
 * @param atMs      Moment, in dem die Bänder aufleuchten sollen, ms ab Part-Beginn
 * @param everyMs   0 = einmal; sonst Raster: wieder alle everyMs, bis der Part endet
 * @param col       Farbe der Bänder (übertragen werden die oberen 6 Bit je Farbe)
 * @param attack, sustain, release  Hüllkurve des Bands (Einblenden, Halten, Ausblenden; PIX_T0 .. PIX_T3840)
 * @param chance    Anteil der Bänder, die mitmachen (PIX_C100 .. PIX_C4) - jedes Band würfelt selbst
 * @param prevSent  true = der ERSTE Treffer liegt so nah am Part-Beginn, dass der Part davor ihn schon gesendet hat
 *                  (songgen.py meldet ihn dort mit atMs = Länge des Parts davor + atMs an). Hier wird er dann nur
 *                  noch gesendet, wenn er auf diesem Gerät noch pünktlich zu schaffen ist.
 */
void fxPixmob(uint8_t slot, unsigned int atMs, unsigned int everyMs, CRGB col, PixmobTime attack, PixmobTime sustain,
			  PixmobTime release, PixmobChance chance, bool prevSent = false);

/** @brief Wie fxPixmob, aber Befehl "Do Reset": alle Band-LEDs sofort aus (einmal, bei atMs) */
void fxPixmobReset(uint8_t slot, unsigned int atMs, bool prevSent = false);

//--- Automatische Befehle aus den Effekten ------------------------------------------------------------------------
// Jede Quelle hat eine feste Nummer und merkt sich ihren zuletzt gesendeten Treffer: eine Quelle darf denselben
// Treffer bei jedem Durchlauf wieder melden, gesendet wird er nur einmal.
enum PixmobSource : uint8_t {
	PIXSRC_BLINDER  = 0,						// + Blinder-Platz 0..FX_BLINDER_SLOTS-1 (fxPipeline.cpp)
	PIXSRC_GATE     = FX_BLINDER_SLOTS,			// Strobo-Tor fxGate (fxPipeline.cpp)
	PIXSRC_FX,									// der Effekt des Parts (scenes.cpp, FXprograms.cpp)
	PIXSRC_FX_LAYER,							// der Effekt der Ebene (overlay) - eigene Quelle, damit sich beide nicht stören
	PIXSRC_COUNT
};

/**
 * @brief Sendet dieses Gerät gerade automatische Befehle? (HAS_PIXMOB_IR, PIXMOB_AUTO, nicht Song 0, im Part nicht
 *        abgeschaltet). Effekte fragen das zuerst und sparen sich sonst die Rechnerei.
 */
bool pixmobAutoOn();

/**
 * @brief Nächsten Treffer einer Quelle melden (bei jedem Durchlauf aufrufen, solange er noch bevorsteht)
 *
 * @param src       Quelle (PixmobSource)
 * @param targetMs  Moment, in dem die Bänder voll leuchten sollen, ms ab Part-Beginn. Beginnt die Hüllkurve mit
 *                  attack, wird um attack früher gesendet - der volle Moment bleibt targetMs.
 * Gesendet wird, sobald targetMs - Rahmendauer - attack (+ Zeitschlitz dieses Geräts) erreicht ist. Ein Treffer, den
 * der Part davor schon gesendet hat (weil er kurz nach dessen Ende lag), wird nicht noch einmal gesendet.
 */
void pixmobCue(uint8_t src, int32_t targetMs, CRGB col, PixmobTime sustain, PixmobTime release,
			   PixmobTime attack = PIX_T0, PixmobChance chance = PIX_C100);

/**
 * @brief Nächster Treffer eines Rasters, der für dieses Gerät noch zu senden ist
 *
 * Treffer k liegt bei phaseMs + k * num / den ms (exakt, ohne Rundungsfehler über viele Treffer; z. B. Beats:
 * num = 60000 * Beats je Treffer, den = bpm). Rückgabe: k (ab 0); targetMs bekommt den Zeitpunkt.
 */
uint32_t pixmobNextHit(int32_t phaseMs, uint32_t num, uint32_t den, int32_t& targetMs);

/**
 * @brief So schnell wie möglich: sendet einen Befehl, sobald der IR-Sender frei ist (bei jedem Durchlauf aufrufen)
 *
 * Für FastBling, das ohne Tempo immer mit der höchsten Geschwindigkeit funkelt (Vorgabe des Users 10.12.2026): auf den
 * Bändern ebenso - kein Raster, kein Zielzeitpunkt, der nächste Befehl folgt direkt auf den vorigen (ein Rahmen
 * dauert bis 51 ms, dazu die Pause PIXMOB_GAP_MS). Mit chance < 100 % macht jedes Mal nur ein Teil der Bänder mit.
 */
void pixmobBurst(CRGB col, PixmobTime sustain, PixmobTime release, PixmobChance chance);

/** @brief Im laufenden Part keine automatischen Befehle (bei jedem Durchlauf anmelden; show.yaml: pixmob_auto: false) */
void fxPixmobAuto(bool on);

/** @brief Von fxPartReset() (switchToPart) bei jedem Part-Wechsel: alle Anmeldungen löschen */
void pixmobShow_partReset();

/**
 * @brief Aus showEngine_step(), bei jedem Bild: wechselt der Song auf 0 (Songende, Notaus), bekommen die Bänder
 *        einmal "Do Reset" - so leuchtet im Publikum nichts nach.
 */
void pixmobShow_step();
