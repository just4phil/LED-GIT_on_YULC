#include <Arduino.h>
#include <FastLED.h>
#include "definitions.h"
#include "FXprograms.h"
#include "guitarShapeFX.h"
#include "colorSchemes.h"
#include "scenes.h"
#include "fxPipeline.h"	// fxPixmobSource(): Quelle für die PixMob-Automatik
#include "pixmobShow.h"	// pixmobCue / pixmobNextHit: die Blitze der Lampen gehen auch an die Armbänder des Publikums
//---------------------------------------------------------------------

extern CRGB leds[NUMMATRIX];
extern byte songID;
extern volatile byte prog;
extern volatile unsigned int millisCounterForProgChange;
extern FastLED_NeoMatrix* matrix;
//---------------------------------------------------------------------

//=====================================================================
// scenes.cpp - Szenen: ein Look für die ganze Bühne
//=====================================================================
// Die Geräte sind sehr verschieden gebaut (Gitarren-Kontur, senkrechte Lampe, LED-Fläche). Eine "Szene"
// beschreibt nur die Stimmung (ruhig, Aufbau, Drop ...); die Funktion scene() ganz unten wählt für jedes
// Gerät den Effekt, der auf dessen Bauart gut aussieht. So schreibt ein Song nur EINE Zeile je Part.
//
// Aufbau der Datei:
//   1. Hilfsfunktionen (gemeinsamer "Zufall", Blitz-Verlauf)
//   2. einfache Effekte, die auf jedem Gerät laufen (füllen alle LEDs mit einer Farbe)
//   3. Effekte nur für die Lampen
//   4. scene(): die Zuordnung Szene -> Effekt je Gerät
//
// So ist jeder Effekt ("prog...") hier aufgebaut - das Muster wiederholt sich in allen Effekt-Dateien:
//   fxPartStart(dauer, naechsterPart)   legt beim ersten Durchlauf des Parts dessen Länge und den Folge-Part
//                                       fest; liefert genau dann true (Gelegenheit, eigene Zähler zu nullen)
//   if (fxFrameDue(10)) { ... }         der Block läuft höchstens alle 10 ms: hier wird das Bild in leds[] gemalt
//   fxShow();                           gibt das Bild über die Ausgabestufe aus (fxPipeline.cpp)
// (fxPartStart, fxFrameDue, fxShow, fxBeats, fxBeatPhase stehen in guitarShapeFX.cpp.)
//
// Die Effekte dürfen nichts "merken", was auf den Geräten verschieden wäre: alles wird aus der Zeit seit
// Part-Beginn (millisCounterForProgChange) und dem Tempo (bpm) berechnet - so laufen alle Geräte gleich.

#define SCENE_BLAST_MS	600		// Explosion am Ende von SCENE_BUILDUP (wie BLAST_MILLIS in guitarShapeFX)

// "Zufallszahl" 0..255, die auf ALLEN Geräten dieselbe ist. Echter Zufall wäre auf jedem Gerät anders; hier wird
// stattdessen aus Song, Part und einer mitgegebenen Zahl (salt) eine wild gemischte Zahl berechnet ("Hash").
// Gleiche Eingaben ergeben immer dasselbe Ergebnis - das Durchmischen besorgen die Multiplikationen und
// Verschiebungen (">>" schiebt die Bits nach rechts, "^" ist exklusives ODER).
uint8_t sharedRand8(uint32_t salt) {
	uint32_t h = ((uint32_t)songID << 24) ^ ((uint32_t)prog << 16) ^ (salt * 0x9E3779B1u);
	h ^= h >> 16; h *= 0x85EBCA6Bu;
	h ^= h >> 13; h *= 0xC2B2AE35u;
	h ^= h >> 16;
	return h & 0xFF;
}

// Ist ein "kaltes" Farbschema aktiv? Dann zeigen die Feuer-Effekte blaues statt rotes Feuer.
static bool isColdScheme() {
	uint8_t s = getColorScheme();
	return s == SCHEME_ICE || s == SCHEME_ROYAL || s == SCHEME_BLUE;
}

// Farbton (0..255 = einmal um den Farbkreis) einer Farbe; manche Effekte wollen den Farbton statt R/G/B
static uint8_t hueOf(CRGB c) {
	return rgb2hsv_approximate(c).hue;
}

// kurzer Flash am Beatanfang, t = ms seit dem Beat
// period = Länge eines Beats in ms. Ergebnis: Helligkeit 255 direkt auf dem Schlag, danach schnell abfallend.
// Nicht "static": auch progText (fxText.cpp) benutzt die Kurve, damit ein Wort genau wie die Lampen abklingt.
uint8_t flashEnvelope(unsigned int t, unsigned int period) {
	unsigned int decay = min(period * 7 / 10, 450u);	// Abklingzeit: 70 % des Beats, höchstens 450 ms
	if (t >= decay) return 0;
	uint8_t v = 255 - t * 255 / decay;
	return scale8(v, v);
}

// Leichtes Anschwellen im Beat für die Strophen-Effekte: auf dem Schlag voll (255), dann fällt die Helligkeit mit der
// Kurve von flashEnvelope() auf floorVal zurück und bleibt dort bis zum nächsten Beat. ms = Zeit seit Part-Beginn;
// fxBeatPhase() rechnet daraus exakt über bpm, wie weit der Beat schon her ist - auf allen Geräten gleich.
uint8_t beatSwell(unsigned int ms, uint8_t bpm, uint8_t floorVal) {
	if (bpm == 0) bpm = 1;
	uint8_t env = flashEnvelope(fxBeatPhase(ms, bpm), 60000 / bpm);
	return floorVal + scale8(env, 255 - floorVal);
}

//==================================================================
//=========== Primitive für alle Geräte ============================
//==================================================================

// "Atmen": alle LEDs in einer Farbe, die Helligkeit schwillt sanft an und ab (bis ganz dunkel).
// periodMillis = Dauer eines Atemzugs, maxVal = größte Helligkeit (0..255)
void progBreathe(unsigned int durationMillis, byte nextPart, CRGB col, unsigned int periodMillis, uint8_t maxVal) {
	fxPartStart(durationMillis, nextPart);

	if (fxFrameDue(10)) {
		unsigned int phase = millisCounterForProgChange % periodMillis;	// Lage im Atemzug: 0 .. periodMillis
		// quadwave8 macht aus 0..255 eine weiche Welle 0 -> 255 -> 0. Am tiefsten Punkt gehen die LEDs ganz aus
		// (früher blieb ein Rest von 3/255 stehen - Wunsch des Users vom 06.10.2026: ganz ausfaden ist schöner).
		uint8_t val = scale8(quadwave8(phase * 256 / periodMillis), maxVal);
		CRGB c = col;
		fill_solid(leds, anz_LEDs, c.nscale8(val));
	}
	fxShow();
}

// Einfarbig, blendet über die ganze Partdauer nach Schwarz aus (für Song-Enden)
void progFadeOut(unsigned int durationMillis, byte nextPart, CRGB col) {
	fxPartStart(durationMillis, nextPart);

	if (fxFrameDue(10)) {
		unsigned int ms = millisCounterForProgChange;
		uint8_t lin = (ms < durationMillis) ? 255 - (uint32_t)ms * 255 / durationMillis : 0;
		uint8_t val = scale8(scale8(lin, lin), 200);	// quadratisch: fällt erst zügig, läuft dann lang und flach aus
		CRGB c = col;
		fill_solid(leds, anz_LEDs, val ? c.nscale8_video(val) : CRGB::Black);
	}
	fxShow();
}

// Blitz auf jedem Beat. delayMillis verschiebt den Blitz dieses Geräts nach hinten: geben die Geräte von links nach
// rechts steigende Werte an, läuft der Blitz als Welle über die Bühne (SCENE_WAVE_...).
// beatsPerFlash (Vorgabe 1): nur auf jedem n-ten Beat blitzen, z.B. 4 = einmal pro Takt (SCENE_WAVE_LR_BAR). Der Blitz
// selbst klingt dabei genauso schnell ab wie beim Blitz auf jedem Beat, dazwischen bleibt das Gerät dunkel.
// schemeCycle = true (SCENE_DROP der Lampen): jeder Blitz in der nächsten Schemafarbe (Blitz k in schemeColor(k)),
// col wird dann nicht benutzt. So kennt auch die PixMob-Automatik die Farbe des KOMMENDEN Blitzes.
// PixMob: jeder Blitz geht auch an die Armbänder (pixmobCue, nur Lampen mit IR-Sender), gleiche Farbe, kurz.
void progBeatFlash(unsigned int durationMillis, byte nextPart, uint8_t bpm, CRGB col, unsigned int delayMillis,
				   uint8_t beatsPerFlash, bool schemeCycle) {
	fxPartStart(durationMillis, nextPart);

	if (fxFrameDue(10)) {
		if (bpm == 0) bpm = 1;
		if (beatsPerFlash == 0) beatsPerFlash = 1;
		unsigned int period = 60000 / bpm;
		unsigned int ms = millisCounterForProgChange;
		uint8_t env = 0;
		if (ms >= delayMillis) {
			// ms seit dem letzten Blitz-Beat, exakt über bpm gerechnet wie in fxBeatPhase(): erst mit bpm malnehmen,
			// den Rest zu (60000 * Beats je Blitz) nehmen, erst zum Schluss teilen - so läuft nichts aus dem Takt.
			// uint64_t: ms * bpm passt nach gut 9 Minuten nicht mehr in 32 Bit.
			uint32_t cycle = 60000UL * beatsPerFlash;
			unsigned int t = (unsigned int)(((uint64_t)(ms - delayMillis) * bpm % cycle) / bpm);
			env = flashEnvelope(t, period);
		}
		// Blitz Nummer = Beats seit dem ersten Blitz / beatsPerFlash (bei schemeCycle: seine Farbe)
		CRGB c = schemeCycle ? schemeColor((uint8_t)(ms >= delayMillis ? (uint64_t)(ms - delayMillis) * bpm / (60000UL * beatsPerFlash) : 0)) : col;
		fill_solid(leds, anz_LEDs, c.nscale8(env));
	}
	// PixMob: bei jedem Durchlauf (nicht nur alle 10 ms), damit pünktlich gesendet wird
	if (pixmobAutoOn()) {
		int32_t target;
		uint32_t k = pixmobNextHit(delayMillis, 60000UL * max((uint8_t)1, beatsPerFlash), max((uint8_t)1, bpm), target);
		pixmobCue(fxPixmobSource(), target, schemeCycle ? schemeColor((uint8_t)k) : col, PIX_T32, PIX_T192);
	}
	fxShow();
}

static uint32_t pingPongBeat = 0;	// bis zu diesem Beat ist die Folge schon berechnet
static uint8_t pingPongPos = 0;		// Bühnenposition, die im aktuellen Beat leuchtet

// Pro Beat leuchtet genau EIN Gerät. Jedes Gerät rechnet für sich aus, wer dran ist - weil alle mit
// sharedRand8() dieselbe "Zufalls"-Folge berechnen, kommen alle zum selben Ergebnis, ganz ohne Funk.
// firstPos / positions: nur diese Bühnenplätze spielen mit (Vorgabe: alle). Maniac, drums intro: 1, 3 = Bass, Matrix
// und Gitarre, die Lampen bleiben dunkel und bekommen eigene Blinder. pingPongPos zählt dann 0 .. positions-1 und
// meint den Platz firstPos + pingPongPos.
void progPingPong(unsigned int durationMillis, byte nextPart, uint8_t bpm, uint8_t firstPos, uint8_t positions) {
	if (positions == 0) positions = STAGE_POSITIONS;		// 0 = Vorgabe: alle Bühnenplätze
	positions = constrain(positions, 2, STAGE_POSITIONS);	// mindestens 2, sonst gäbe es nichts zum Hin- und Herspringen
	if (fxPartStart(durationMillis, nextPart)) {
		pingPongBeat = 0;
		pingPongPos = sharedRand8(0) % positions;
	}

	if (fxFrameDue(10)) {
		// alle Geräte rechnen dieselbe Folge: pro Beat eine andere Bühnenposition
		uint32_t beat = fxBeats(bpm);
		while (pingPongBeat < beat) {
			pingPongBeat++;
			// um 1 bis positions-1 Plätze weiterspringen (nie um 0): dadurch ist nie zweimal hintereinander dasselbe Gerät dran
			pingPongPos = (pingPongPos + 1 + sharedRand8(pingPongBeat) % (positions - 1)) % positions;
		}

		CRGB c = CRGB::Black;
		if (firstPos + pingPongPos == STAGE_POS) {	// bin ich dran? (STAGE_POS = mein Platz auf der Bühne)
			unsigned int period = 60000 / max((uint8_t)1, bpm);
			unsigned int t = fxBeatPhase(millisCounterForProgChange, bpm);
			c = deviceColor();
			c.nscale8(255 - t * 200 / period);	// hell rein, bis zum nächsten Beat abklingen
		}
		fill_solid(leds, anz_LEDs, c);
	}
	// PixMob: ist dieses Gerät beim nächsten Beat dran, geht der Blitz auch an die Armbänder. Die Folge wird dafür
	// auf einer Kopie bis zu diesem Beat weitergerechnet (dieselbe Rechnung wie oben).
	if (pixmobAutoOn()) {
		int32_t target;
		uint32_t beat = pixmobNextHit(0, 60000UL, max((uint8_t)1, bpm), target);
		uint32_t b = pingPongBeat;
		uint8_t pos = pingPongPos;
		while (b < beat) {
			b++;
			pos = (pos + 1 + sharedRand8(b) % (positions - 1)) % positions;
		}
		if (b == beat && firstPos + pos == STAGE_POS) pixmobCue(fxPixmobSource(), target, deviceColor(), PIX_T32, PIX_T192);
	}
	fxShow();
}

// Frage/Antwort: die Bühne ist in eine linke und eine rechte Hälfte geteilt, die sich Beat für Beat abwechseln.
//   Beat 1 und 3 (gerade Beats, ab 0 gezählt): links blitzt - Lampe 1 und Bass
//   Beat 2 und 4 (ungerade Beats):             rechts blitzt - Gitarre und Lampe 2
//   Matrix (Bühnenmitte): macht jeden Beat mit, aber nur mit der Hälfte ihrer Fläche, die zur Seite gehört, die dran ist
// Anders als beim Ping-Pong (ein Gerät pro Beat in zufälliger Folge) hat hier jedes Gerät einen festen Puls: alle
// 2 Beats, immer auf derselben Zählzeit - deshalb ist der Takt auch auf einem einzelnen Gerät gut zu sehen
// (Anlass: APT., 06.10.2026 - das Ping-Pong wirkte dort nicht im Takt).
// Der Blitz klingt wie der Beat-Blitz der Lampen ab (flashEnvelope) und ist vor dem nächsten Schlag ganz dunkel.
// Farbe: beide Seiten haben je eine Farbe aus der gemeinsamen Farbfolge (sharedColor); alle 8 Beats (2 Takte)
// rückt das Farbpaar eins weiter. Es wird nichts gemerkt: alles wird aus der Zeit seit Part-Beginn gerechnet.
// offbeat = true (SCENE_CALL_RESPONSE_OFFBEAT, Maniac 18.10.2026): nur die Beats 2 und 4 blitzen - auf 2 die linke,
// auf 4 die rechte Hälfte -, auf 1 und 3 ist die ganze Bühne schwarz. Jedes Gerät blitzt dann einmal pro Takt.
void progCallResponse(unsigned int durationMillis, byte nextPart, uint8_t bpm, bool offbeat) {
	fxPartStart(durationMillis, nextPart);

	if (fxFrameDue(10)) {
		bpm = max((uint8_t)1, bpm);
		unsigned int ms = millisCounterForProgChange;	// einmal lesen: Beat-Nummer und Lage im Beat passen dann sicher zusammen
		unsigned int period = 60000 / bpm;				// Länge eines Beats in ms (nur für die Abklingzeit des Blitzes)
		uint32_t beat = (uint32_t)((uint64_t)ms * bpm / 60000);	// Beats seit Part-Beginn, exakt gerechnet (wie fxBeats)
		bool leftTurn = (beat & 1) == 0;				// "& 1" = letztes Bit: 0 bei geraden Beats -> links ist dran
		if (offbeat) leftTurn = (beat & 3) == 1;		// "& 3" = Beat im Takt 0..3: 1 (= Schlag 2) links, 3 (= Schlag 4) rechts
		CRGB c = sharedColor((leftTurn ? 0 : 1) + beat / 8);	// Farbe der Seite, die dran ist
		c.nscale8(flashEnvelope(fxBeatPhase(ms, bpm), period));	// hell auf dem Schlag, dann abklingen
		if (offbeat && (beat & 1) == 0) c = CRGB::Black;	// Schlag 1 und 3 (gerade Beats): niemand blitzt

#if DEVICE_CLASS == CLASS_MATRIX
		// Matrix: die Spalten links der Mitte gehören zur "Frage", die rechts davon zur "Antwort"
		for (int x = 0; x < MATRIX_WIDTH; x++) {
			CRGB px = ((x < MATRIX_WIDTH / 2) == leftTurn) ? c : CRGB(CRGB::Black);
			for (int y = 0; y < MATRIX_HEIGHT; y++) leds[matrix->XY(x, y)] = px;
		}
#else
		// STAGE_POS = Platz dieses Geräts auf der Bühne (0 = ganz links). Ein Gerät genau in der Mitte macht jeden Beat mit.
		const int mid = (STAGE_POSITIONS - 1) / 2;
		bool mine = (STAGE_POS == mid) || ((STAGE_POS < mid) == leftTurn);
		fill_solid(leds, anz_LEDs, mine ? c : CRGB(CRGB::Black));
#endif
	}
	// PixMob: die eigenen Blitze dieses Geräts gehen auch an die Armbänder (Lampe 1 links, Lampe 2 rechts). Eigene Beats:
	// mit offbeat alle 4 Beats ab Beat 1 (links) bzw. 3 (rechts), sonst alle 2 Beats ab 0 (links) bzw. 1 (rechts);
	// ein Gerät genau in der Mitte macht jeden Beat (offbeat: jeden zweiten) mit.
	if (pixmobAutoOn()) {
		uint8_t b = max((uint8_t)1, bpm);
		const int mid = (STAGE_POSITIONS - 1) / 2;
		bool left = STAGE_POS < mid;
		uint32_t every = offbeat ? 4 : 2, first = offbeat ? (left ? 1 : 3) : (left ? 0 : 1);
		if (STAGE_POS == mid) { every = offbeat ? 2 : 1; first = offbeat ? 1 : 0; }
		int32_t target;
		uint32_t k = pixmobNextHit((int32_t)(first * 60000UL / b), 60000UL * every, b, target);
		uint32_t beat = first + k * every;
		bool leftTurn = offbeat ? (beat & 3) == 1 : (beat & 1) == 0;
		pixmobCue(fxPixmobSource(), target, sharedColor((leftTurn ? 0 : 1) + beat / 8), PIX_T32, PIX_T192);
	}
	fxShow();
}

// k-te Farbe einer Farbfolge, die auf allen Geräten gleich ist: aus dem Farbschema des Parts, ohne Schema
// vom Farbkreis (CHSV = Farbe aus Farbton, Sättigung, Helligkeit).
CRGB sharedColor(uint32_t k) {
	if (!colorSchemeActive()) return CHSV(sharedRand8(0x5C) + k * 97, 255, 255);	// 97/256 Umlauf: Nachbarn liegen weit auseinander
	if (schemeSize() == 1) {	// einfarbiges Schema: hell/dunkel im Wechsel
		CRGB c = schemeColor(0);
		if (k & 1) c.nscale8(70);
		return c;
	}
	return schemeColor(k % schemeSize());
}

// Ganze Bühne einfarbig, alle beatsPerColor Beats die nächste Farbe. wave = true: die Farbe wandert von Gerät
// zu Gerät nach rechts, weil jedes Gerät in der Farbfolge um seinen Bühnenplatz versetzt ist.
void progBeatColors(unsigned int durationMillis, byte nextPart, uint8_t bpm, uint8_t beatsPerColor, bool wave) {
	fxPartStart(durationMillis, nextPart);

	if (fxFrameDue(10)) {
		beatsPerColor = max((uint8_t)1, beatsPerColor);
		uint32_t k = fxBeats(bpm) / beatsPerColor;	// fxBeats = Zahl der Beats seit Part-Beginn -> Nummer der aktuellen Farbe
		if (wave) k += STAGE_POSITIONS - 1 - STAGE_POS;	// links ist einen Schritt voraus -> Farbe wandert nach rechts
		CRGB c = sharedColor(k);
		uint8_t next = fxSoftBlend(bpm, beatsPerColor);	// fxSoft(): zum Ende des Schritts in die nächste Farbe blenden
		if (next) c = blend(c, sharedColor(k + 1), next);
		fill_solid(leds, anz_LEDs, c);
	}
	fxShow();
}

static uint16_t glowAcc = 0;	// "Sparschwein" für progGlow: sammelt Bruchteile von Pixeln, bis ein ganzer fällig ist

// Das Gerät füllt sich Pixel für Pixel mit einer Farbe; alle periodMillis wechselt die Farbe und die neue
// überschreibt nach und nach die alte. leds[] wird dabei nie gelöscht - das Bild "wächst" von Durchlauf zu Durchlauf.
void progGlow(unsigned int durationMillis, byte nextPart, unsigned int periodMillis) {
	if (fxPartStart(durationMillis, nextPart)) glowAcc = 0;

	if (fxFrameDue(20)) {
		CRGB col = sharedColor(millisCounterForProgChange / max(1u, periodMillis));
		// 1 Pixel pro Frame bei 160 LEDs (wie progBlingBlingColoring auf der Gitarre), größere Geräte entsprechend mehr
		glowAcc += anz_LEDs;
		while (glowAcc >= 160) {
			glowAcc -= 160;
			leds[random16(anz_LEDs)] = col;	// eine zufällige LED einfärben ...
			if (random8(3) == 0) leds[random16(anz_LEDs)] = CRGB::Black;	// ... und in 1 von 3 Fällen eine andere löschen (bleibt lebendig)
		}
	}
	fxShow();
}

// Ein Farbverlauf ("Palette" aus den Schemafarben) liegt quer über der ganzen Bühne und wandert nach rechts.
// Ein Paletten-Index 0..255 entspricht einmal dem ganzen Verlauf.
void progStageBand(unsigned int durationMillis, byte nextPart, unsigned int periodMillis) {
	fxPartStart(durationMillis, nextPart);

	if (fxFrameDue(20)) {
		CRGBPalette16 pal = schemePalette();
		periodMillis = max(1u, periodMillis);
		// jedes Gerät zeigt sein Fünftel des Bandes, die Zeit schiebt es nach rechts
		const uint8_t span = 256 / STAGE_POSITIONS;
		uint8_t base = STAGE_POS * span - (uint8_t)((uint32_t)(millisCounterForProgChange % periodMillis) * 256 / periodMillis);
#if DEVICE_CLASS == CLASS_MATRIX
		for (int x = 0; x < MATRIX_WIDTH; x++) {
			CRGB c = ColorFromPalette(pal, base + x * span / MATRIX_WIDTH);
			for (int y = 0; y < MATRIX_HEIGHT; y++) leds[matrix->XY(x, y)] = c;
		}
#else
		for (int i = 0; i < anz_LEDs; i++) leds[i] = ColorFromPalette(pal, base + i * span / anz_LEDs);
#endif
	}
	fxShow();
}

//==================================================================
//=========== Lampen ===============================================
//==================================================================

// Rechnet eine Höhe an der Lampe in die LED-Nummer um. So können alle Lampen-Effekte "von unten nach oben"
// denken, egal an welchem Ende des Streifens LED 0 sitzt.
static uint16_t lampLed(int h) {	// h = 0 unten
	return LAMP_IDX0_AT_BOTTOM ? h : anz_LEDs - 1 - h;
}

// Die Lampe füllt sich über die Dauer des Parts von unten nach oben (wie ein Glas) und "explodiert" am Ende hell.
void progLampFill(unsigned int durationMillis, byte nextPart, CRGB col) {
	fxPartStart(durationMillis, nextPart);

	if (fxFrameDue(10)) {
		unsigned int ms = millisCounterForProgChange;
		// die letzten SCENE_BLAST_MS des Parts gehören der Explosion, davor wird gefüllt
		unsigned int fillMs = durationMillis > 2 * SCENE_BLAST_MS ? durationMillis - SCENE_BLAST_MS : durationMillis;

		if (ms < fillMs) {
			int level = (long)ms * anz_LEDs / fillMs;	// Füllstand in LEDs
			for (int h = 0; h < anz_LEDs; h++) {
				CRGB c = CRGB::Black;
				if (h >= level - 2 && h <= level) c = blend(col, CRGB::White, 160);	// helle Kante
				else if (h < level) {
					c = col;
					c.nscale8(60 + 150 * h / anz_LEDs + random8(40));
				}
				leds[lampLed(h)] = c;
			}
		}
		else {
			// Explosion synchron zu ChargeBlast auf Gitarre/Bass
			uint8_t v = 255 - min(255L, (long)(ms - fillMs) * 255 / SCENE_BLAST_MS);
			fill_solid(leds, anz_LEDs, blend(col, CRGB::White, v).nscale8(v));
		}
	}
	fxShow();
}

// Matrix-Teil von SCENE_BUILDUP: erst das Sternenfeld (Sterne fliegen aus der Mitte nach außen, progStarfield), in
// den letzten SCENE_BLAST_MS des Parts die Explosion - gleichzeitig mit dem Blitz der Lampen (progLampFill) und
// Gitarre/Bass (progChargeBlast). Neu am 02.11.2026 (Wunsch des Users: "wenn die lampen am ende aufblitzen sollte die
// matrix ... auch aufblitzen"); vorher lief das Sternenfeld einfach bis zum Ende.
// Die Explosion: eine Druckwelle läuft in 150 ms von der Mitte bis an die Ränder (vorn ein weißer Saum), hinter ihr
// ist die Fläche hell in col, zu Beginn fast weiß; über die ganze Explosionsdauer klingt alles nach Schwarz ab -
// dieselbe Kurve v wie bei den Lampen.
static void progMatrixChargeBlast(unsigned int durationMillis, byte nextPart, CRGB col) {
	unsigned int fillMs = durationMillis > 2 * SCENE_BLAST_MS ? durationMillis - SCENE_BLAST_MS : durationMillis;
	unsigned int ms = millisCounterForProgChange;
	if (ms < fillMs) {								// Aufbau: das bekannte Sternenfeld
		progStarfield(durationMillis, nextPart, 20);
		return;
	}

	fxPartStart(durationMillis, nextPart);			// hält wie jeder Effekt die Part-Länge ein
	if (fxFrameDue(10)) {
		unsigned int tb = ms - fillMs;				// ms seit Beginn der Explosion
		uint8_t v = 255 - min(255L, (long)tb * 255 / SCENE_BLAST_MS);	// Helligkeit: 255 -> 0 wie bei den Lampen
		// Radius der Druckwelle in Zehntel-LEDs: in 150 ms von 0 bis zur entferntesten Ecke
		int maxR = (int)(sqrtf((float)(center_x * center_x + center_y * center_y)) * 10) + 10;
		int radius = (long)min(tb, 150U) * maxR / 150;
		CRGB fill = blend(col, CRGB::White, v);		// erst fast weiß, dann immer mehr die Gerätefarbe ...
		fill.nscale8(v);							// ... und dabei dunkler
		CRGB edge = CRGB::White;
		edge.nscale8(v);
		for (int y = 0; y < MATRIX_HEIGHT; y++) {
			for (int x = 0; x < MATRIX_WIDTH; x++) {
				int dx = x - center_x, dy = y - center_y;
				int d = (int)(sqrtf((float)(dx * dx + dy * dy)) * 10);	// Abstand zur Mitte in Zehntel-LEDs
				CRGB c = CRGB::Black;
				if (d <= radius - 15) c = fill;		// schon von der Welle erfasst
				else if (d <= radius) c = edge;		// die Front der Welle: ein heller Saum von 1,5 LEDs
				leds[matrix->XY(x, y)] = c;
			}
		}
	}
	fxShow();
}

// Auf jedem Beat: die ganze Lampe blitzt kurz auf und ein Lichtpunkt mit Schweif schießt von unten nach oben.
void progLampPulse(unsigned int durationMillis, byte nextPart, uint8_t bpm, CRGB col) {
	fxPartStart(durationMillis, nextPart);

	if (fxFrameDue(10)) {
		unsigned int period = 60000 / max((uint8_t)1, bpm);
		unsigned int t = fxBeatPhase(millisCounterForProgChange, bpm);

		CRGB base = col;
		fill_solid(leds, anz_LEDs, base.nscale8(max((uint8_t)8, scale8(flashEnvelope(t, period), 100))));

		// Schuss von unten nach oben, oben nach 60 % des Beats
		int p = (long)t * anz_LEDs * 10 / (period * 6);
		for (int j = 0; j < 6; j++) {
			int h = p - j;
			if (h < 0 || h >= anz_LEDs) continue;
			CRGB c = col;
			leds[lampLed(h)] = c.nscale8(255 >> j);	// Schweif: jede LED weiter hinten halb so hell (255, 127, 63 ...)
		}
	}
	fxShow();
}

// Farbverlauf des Schemas (ohne Schema Regenbogen) liegt über die halbe Lampenhöhe und wandert in cycleMillis einmal
// ganz nach oben durch; dazu schwillt die ganze Lampe auf jedem Beat leicht an (beatSwell). Aus der Zeit seit
// Part-Beginn gerechnet - Lampe 1 und Lampe 2 zeigen trotz unterschiedlicher LED-Zahl denselben Stand.
void progLampFlow(unsigned int durationMillis, byte nextPart, uint8_t bpm, unsigned long cycleMillis) {
	fxPartStart(durationMillis, nextPart);

	if (fxFrameDue(20)) {
		if (cycleMillis == 0) cycleMillis = 1;
		unsigned int ms = millisCounterForProgChange;
		uint8_t offset = (uint32_t)(ms % cycleMillis) * 256 / cycleMillis;
		CRGBPalette16 pal = colorSchemeActive() ? schemePalette() : CRGBPalette16(RainbowColors_p);
		uint8_t val = beatSwell(ms, bpm, 140);
		for (int h = 0; h < anz_LEDs; h++) {
			// h * 128 / anz_LEDs: von unten bis oben ein halber Verlauf; "- offset" lässt die Farben nach oben steigen
			uint8_t idx = (uint8_t)(h * 128 / anz_LEDs - offset);
			leds[lampLed(h)] = ColorFromPalette(pal, idx, val);
		}
	}
	fxShow();
}

// Die ganze Lampe schlägt auf jedem Beat wie ein Herz: erst voll ("lub"), kurz danach etwas schwächer ("dub"),
// dazwischen glimmt sie ganz schwach (8). Dieselbe Kurve wie progHeartbeat auf Gitarre und Bass (heartEnvelope).
// beatsPerHeart = 2: nur auf jedem zweiten Beat (heartPhase(), SCENE_VERSE_HEART_SLOW).
void progLampHeartbeat(unsigned int durationMillis, byte nextPart, uint8_t bpm, CRGB col, uint8_t beatsPerHeart) {
	fxPartStart(durationMillis, nextPart);

	if (fxFrameDue(10)) {
		uint8_t env = heartEnvelope(heartPhase(millisCounterForProgChange, bpm, beatsPerHeart));
		CRGB c = col;
		fill_solid(leds, anz_LEDs, c.nscale8(max((uint8_t)8, env)));
	}
	fxShow();
}

static uint32_t twinkleBeat = 0;	// letzter Beat, auf dem schon Sterne gesetzt wurden

// Sternenhimmel für jedes Gerät (arbeitet nur mit der LED-Nummer, die Form des Geräts spielt keine Rolle):
// auf jedem Beat leuchten perBeat zufällige LEDs in einer Schemafarbe auf, auf der Eins ist einer davon weißlich.
// Bei jedem Bild (alle 20 ms) wird alles um fadeBy/256 dunkler (fadeToBlackBy) - bei 10 verglimmt ein Stern in etwa
// einer Sekunde, bei 6 (SCENE_VERSE_STARS seit 02.11.2026) in etwa 1,7 Sekunden. Welche LEDs es trifft, ist auf jedem
// Gerät anders (random16) - das ist gewollt; der Zeitpunkt (der Beat) ist überall derselbe.
void progTwinkleBeat(unsigned int durationMillis, byte nextPart, uint8_t bpm, uint8_t perBeat, uint8_t fadeBy) {
	if (fxPartStart(durationMillis, nextPart)) {
		twinkleBeat = 0xFFFFFFFF;	// "noch kein Beat": der erste Beat (0) setzt sofort Sterne
	}

	if (fxFrameDue(20)) {
		fadeToBlackBy(leds, anz_LEDs, fadeBy);
		uint32_t beat = fxBeats(bpm);
		if (beat != twinkleBeat) {
			twinkleBeat = beat;
			for (uint8_t k = 0; k < perBeat; k++) {
				CRGB c = colorSchemeActive() ? schemeColor(random8()) : CRGB(CHSV(random8(), 200, 255));
				if (k == 0 && beat % 4 == 0) c = blend(c, CRGB::White, 140);	// auf der Eins ein hellerer Stern
				leds[random16(anz_LEDs)] = c;
			}
		}
	}
	fxShow();
}

static uint8_t lampHeat[anz_LEDs];	// "Temperatur" jeder LED für das Feuer (0 = kalt/dunkel, 255 = weißglühend)

// Feuer an der Lampe: fire2012Step() (guitarShapeFX) rechnet je Bild einen Schritt der Feuer-Simulation
// (Funken unten, Hitze steigt auf und kühlt ab); die Temperatur wird dann in eine Flammenfarbe übersetzt.
void progLampFire(unsigned int durationMillis, byte nextPart, bool blueFire) {
	if (fxPartStart(durationMillis, nextPart)) memset(lampHeat, 0, sizeof(lampHeat));

	if (fxFrameDue(20)) {
		fire2012Step(lampHeat, anz_LEDs);
		for (int h = 0; h < anz_LEDs; h++) {
			leds[lampLed(h)] = blueFire ? ColorFromPalette(outlineBlueFire_p, lampHeat[h]) : HeatColor(lampHeat[h]);
		}
	}
	fxShow();
}

// Gemeinsamer Kern von progLampFireBurst() (ein Impuls) und progLampFireBursts() (mehrere Impulse in einem Part).
//   starts  Liste der Zeitpunkte in ms seit Part-Beginn ("const unsigned int*" = Zeiger auf das erste Element eines
//           Arrays, das hier nur gelesen wird); Einträge mit LAMP_BURST_NONE zählen nicht
//   count   Anzahl der Einträge in der Liste
// "static" vor der Funktion: sie ist nur in dieser Datei sichtbar.
static void lampFireBurstCore(unsigned int durationMillis, byte nextPart, const unsigned int* starts, uint8_t count,
                              unsigned int fadeMillis, bool blueFire) {
	static int8_t litBurst;	// Nummer des Impulses, der gerade brennt (-1 = keiner); static = bleibt zwischen den Aufrufen erhalten
	if (fxPartStart(durationMillis, nextPart)) litBurst = -1;

	if (fxFrameDue(20)) {
		unsigned long ms = millisCounterForProgChange;
		// Welcher Impuls ist dran? Der späteste, dessen Zeitpunkt schon erreicht ist. Die Reihenfolge der Liste ist
		// dadurch egal, und überlappen sich zwei Impulse, zündet der neuere die Lampe einfach neu.
		int8_t cur = -1;
		for (uint8_t i = 0; i < count; i++) {
			if (starts[i] == LAMP_BURST_NONE || starts[i] > ms) continue;
			if (cur < 0 || starts[i] > starts[cur]) cur = i;
		}
		if (cur < 0 || fadeMillis == 0 || ms - starts[cur] >= fadeMillis) {
			fill_solid(leds, anz_LEDs, CRGB::Black);	// vor, zwischen und nach den Impulsen: dunkel
		}
		else {
			if (litBurst != cur) {
				litBurst = cur;
				// Zündung: unten 255 (weiß), nach oben gleichmäßig fallend bis 150 (kräftiges Orange) - nichts bleibt dunkel
				for (int h = 0; h < anz_LEDs; h++) lampHeat[h] = 255 - (long)h * 105 / anz_LEDs;
			}
			else fire2012Step(lampHeat, anz_LEDs);	// erst ab dem zweiten Bild: das erste zeigt die volle Flamme
			uint8_t level = 255 - (ms - starts[cur]) * 255 / fadeMillis;	// Helligkeit: 255 beim Impuls, 0 am Ende
			for (int h = 0; h < anz_LEDs; h++) {
				CRGB c = blueFire ? ColorFromPalette(outlineBlueFire_p, lampHeat[h]) : HeatColor(lampHeat[h]);
				leds[lampLed(h)] = c.nscale8(level);
			}
		}
	}
	fxShow();
}

// Feuer-Impuls an der Lampe: ein einzelner Akzent mitten in einem sonst dunklen Part (Wunsch des Users zum Intro von
// "I Love It", 09.10.2026: "kurzer Farbimpuls auf Lampe 1, Vollausschlag mit dem FIRE-Muster, Fade-out innerhalb
// eines halben Taktes").
//   startMillis  Zeitpunkt des Impulses in ms seit Part-Beginn - bis dahin bleibt die Lampe dunkel
//   fadeMillis   so lange klingt er danach ab (ms); danach ist die Lampe wieder dunkel bis zum Part-Ende
// Ablauf: genau bei startMillis wird die ganze Lampe "angezündet" - die Temperatur jeder LED startet hoch (unten
// weißglühend, nach oben gelb und orange), die Flamme steht also sofort in voller Höhe ("Vollausschlag"). Ab da
// rechnet dieselbe Feuer-Simulation wie in progLampFire weiter (es flackert und kühlt von oben her ab), und
// zusätzlich wird das ganze Bild gleichmäßig bis auf Schwarz heruntergeregelt.
// Die Zeit kommt aus millisCounterForProgChange (ms seit Part-Beginn): so sitzt der Impuls auf jedem Gerät an
// derselben Stelle, egal wie schnell es seine Bilder ausgibt.
void progLampFireBurst(unsigned int durationMillis, byte nextPart, unsigned int startMillis, unsigned int fadeMillis, bool blueFire) {
	lampFireBurstCore(durationMillis, nextPart, &startMillis, 1, fadeMillis, blueFire);	// "&startMillis" = Liste mit genau einem Eintrag
}

// Mehrere Feuer-Impulse in einem Part (Wunsch des Users zum Intro von "I Love It", 10.10.2026: die Impulse springen
// über viele Takte zwischen Lampe 1 und Lampe 2 hin und her - jede Lampe bekommt ihre eigenen Zeitpunkte).
//   fadeMillis  so lange klingt jeder Impuls ab (ms) - steht hier VOR den Zeitpunkten, weil deren Anzahl wechselt
//   t1 ... t8   Zeitpunkte in ms seit Part-Beginn; nicht benötigte einfach weglassen (Vorgabe LAMP_BURST_NONE im Header)
// Zwischen den Impulsen und danach ist die Lampe dunkel.
void progLampFireBursts(unsigned int durationMillis, byte nextPart, unsigned int fadeMillis,
                        unsigned int t1, unsigned int t2, unsigned int t3, unsigned int t4,
                        unsigned int t5, unsigned int t6, unsigned int t7, unsigned int t8) {
	const unsigned int starts[] = { t1, t2, t3, t4, t5, t6, t7, t8 };
	lampFireBurstCore(durationMillis, nextPart, starts, 8, fadeMillis, false);
}

// Drei Lichtpunkte pendeln an der Lampe auf und ab (Gegenstück der Lampen zum drehenden Stern der anderen Geräte).
void progLampSpin(unsigned int durationMillis, byte nextPart, uint8_t bpm) {
	fxPartStart(durationMillis, nextPart);

	if (fxFrameDue(10)) {
		fadeToBlackBy(leds, anz_LEDs, 50);	// altes Bild etwas abdunkeln statt löschen -> die Punkte ziehen einen Schweif
		unsigned int period = 2 * 60000 / max((uint8_t)1, bpm);	// eine Schwingung pro 2 Beats
		uint8_t phase = (uint32_t)(millisCounterForProgChange % period) * 256 / period;
		uint32_t beat = fxBeats(bpm);
		uint8_t next = fxSoftBlend(bpm);	// fxSoft(): zum Ende des Beats in die nächste Farbe blenden (wie der Stern der anderen Geräte)
		for (uint8_t a = 0; a < 3; a++) {
			int h = (int)sin8(phase + a * 85) * (anz_LEDs - 2) / 255;	// Sinus-Schwingung; die drei Punkte sind um je ein Drittel (85/256) versetzt
			CRGB c = sharedColor(beat + a);
			if (next) c = blend(c, sharedColor(beat + a + 1), next);
			leds[lampLed(h)] = leds[lampLed(h + 1)] = c;
		}
	}
	fxShow();
}

// "Regen": drei Leuchtspuren (heller Kopf, 16 LEDs Schweif) fallen von oben nach unten. msPerStep = ms je LED-Schritt.
void progLampRain(unsigned int durationMillis, byte nextPart, unsigned int msPerStep, CRGB col) {
	fxPartStart(durationMillis, nextPart);

	if (fxFrameDue(10)) {
		const int tail = 16, drops = 3;
		const int span = anz_LEDs + tail;
		uint32_t step = millisCounterForProgChange / max(1u, msPerStep) + STAGE_POS * 11;	// die Lampen laufen versetzt
		fill_solid(leds, anz_LEDs, CRGB::Black);
		for (int d = 0; d < drops; d++) {
			int head = anz_LEDs - 1 - (int)((step + d * span / drops) % span);
			for (int j = 0; j < tail; j++) {
				int h = head + j;
				if (h < 0 || h >= anz_LEDs) continue;
				CRGB c = col;
				leds[lampLed(h)] = (j == 0) ? blend(col, CRGB::White, 200) : c.nscale8(255 - j * 15);
			}
		}
	}
	fxShow();
}

// Begleitung zur DNA-Helix der Matrix (SCENE_DNA / SCENE_DNA_FLIP / SCENE_DNA_FLIP_SCROLL) für Gitarre, Bass und Lampen: das ganze Gerät
// leuchtet in einer Strangfarbe und pulsiert weich. Gerechnet wird mit demselben Drehwinkel wie in progDNA
// (aus der Zeit seit Part-Beginn und turnMillis = Dauer einer Umdrehung), deshalb passt das Pulsieren genau zur Helix.
// Die Bühne ist dabei in zwei Hälften geteilt: links (Lampe 1, Bass) und rechts (Gitarre, Lampe 2).
//   DNA_ROTATE  Die linke Hälfte gehört zu Strang 1, die rechte zu Strang 2. Jede Hälfte ist so hell, wie "ihr" Strang
//               gerade vorn ist (Tiefe z am linken Rand der Matrix): die Hälften schwellen abwechselnd an und ab,
//               einmal je Umdrehung, und gehen dazwischen ganz aus.
//   DNA_FLIP    Beide Hälften pulsieren gemeinsam: voll, wenn die Helix weit offen ist, dunkel im Moment, in dem die
//               Stränge auf der Mittellinie liegen und die Seiten tauschen. Nach jedem Tausch haben auch die beiden
//               Hälften ihre Farben getauscht - zwei Pulse je Umdrehung.
//   DNA_FLIP_SCROLL  wie DNA_FLIP: der Seitentausch ist derselbe, das seitliche Wandern der Helix hat hier kein Gegenstück.
// cos8() ist der schnelle FastLED-Kosinus: Winkel 0..255 (= eine volle Umdrehung) hinein, 0..255 heraus (128 = Null).
void progDnaPulse(unsigned int durationMillis, byte nextPart, unsigned int turnMillis, uint8_t mode) {
	fxPartStart(durationMillis, nextPart);

	if (fxFrameDue(10)) {
		if (turnMillis == 0) turnMillis = 1;
		uint8_t angle = (uint32_t)(millisCounterForProgChange % turnMillis) * 256 / turnMillis;	// Drehwinkel 0..255
		uint8_t c = cos8(angle);										// 255 = Strang 1 ganz vorn, 0 = ganz hinten
		bool left = STAGE_POS < (STAGE_POSITIONS - 1) / 2;				// steht dieses Gerät links von der Matrix?

		uint8_t lin;		// Helligkeit 0..255, noch gleichmäßig
		uint8_t strand;		// welche Strangfarbe dieses Gerät jetzt zeigt (0 oder 1)
		if (mode != DNA_ROTATE) {
			int d = (int)c - 128;										// -128..127: Vorzeichen = welche Seite Strang 1 gerade hat
			lin    = (uint8_t)min(255, abs(d) * 2);						// Öffnung der Helix: 0 = Stränge auf der Mittellinie
			strand = ((d >= 0) == left) ? 0 : 1;
		} else {
			lin    = left ? c : 255 - c;								// rechts: Strang 2 liegt gegenüber
			strand = left ? 0 : 1;
		}
		// scale8(lin, lin) = lin zum Quadrat: unten lange dunkel, oben eine runde Spitze - wirkt wie ein Puls
		CRGB col = dnaStrandColor(strand);
		fill_solid(leds, anz_LEDs, col.nscale8(scale8(lin, lin)));
	}
	fxShow();
}

//==================================================================
//=========== Szenen ===============================================
//==================================================================

// Farbe dieses Geräts in SCENE_VERSE_HEART_SLOW: wie deviceColor(), aber mit jedem Takt (4 Beats) rückt jedes Gerät
// eine Schemafarbe weiter. Bei halbem Tempo schlägt das Herz auf Beat 0 und 2 eines Takts - der Wechsel fällt also
// immer genau auf einen Schlag, nie mitten in ein Ausklingen. Alle Geräte rechnen mit derselben Zeit seit Partbeginn
// und wechseln gemeinsam. Ein Schema mit nur einer Farbe (SCHEME_RED, _BLUE, _WHITE) wechselt dabei nicht.
// next = 1: die Farbe danach im Schema (die EKG-Linie der Matrix läuft im Ausschlag in diese Farbe).
static CRGB heartBarColor(uint8_t bpm, uint8_t next = 0) {
	return schemeColor(STAGE_POS + fxBeats(bpm) / 4 + next);
}

// scene(): wählt zur Szene den passenden Effekt für DIESES Gerät und ruft ihn auf.
//   sceneID         eine der SCENE_...-Nummern aus scenes.h
//   durationMillis  Länge des Parts in ms
//   nextPart        Part, der danach folgt
//   bpm             Tempo des Songs (Beats pro Minute)
// Wird wie jeder Effekt bei jedem Durchlauf des Parts aufgerufen.
void scene(uint8_t sceneID, unsigned int durationMillis, byte nextPart, uint8_t bpm) {
	if (bpm == 0) bpm = 120;			// Schutz vor Division durch 0
	unsigned int beatMs = 60000 / bpm;	// Länge eines Beats in ms
	CRGB me = deviceColor();			// die Farbe dieses Geräts aus dem Farbschema des Parts
	unsigned int waveStep = beatMs / WAVE_BEAT_DIVISOR;	// WAVE-Szenen: Verzögerung je Bühnenposition, folgt dem Tempo (scenes.h)

	//--- Szenen, die auf allen Geräten gleich funktionieren ---
	// "return" beendet scene() sofort: für diese Szenen ist damit alles erledigt.
	switch (sceneID) {
	case SCENE_WAVE_LR:
		progBeatFlash(durationMillis, nextPart, bpm, me, STAGE_POS * waveStep);
		return;
	case SCENE_WAVE_RL:
		progBeatFlash(durationMillis, nextPart, bpm, me, (STAGE_POSITIONS - 1 - STAGE_POS) * waveStep);
		return;
	case SCENE_WAVE_OUT:
		progBeatFlash(durationMillis, nextPart, bpm, me, abs(STAGE_POS - (STAGE_POSITIONS - 1) / 2) * waveStep);
		return;
	case SCENE_VERSE_STARS:
		// auf jedem Gerät derselbe Sternenhimmel, Dichte nach LED-Zahl (scenes.h, seit 02.11.2026 voller - Urteil des
		// Users: "zu dünn ... insbesondere auch die Lampen"): Matrix 33, Gitarre 10, Bass 9, Lampen 11 bzw. 9 je Beat
#if DEVICE_CLASS == CLASS_LAMP
		progTwinkleBeat(durationMillis, nextPart, bpm, max(4, anz_LEDs / STARS_LEDS_PER_STAR_LAMP), STARS_FADE);
#else
		progTwinkleBeat(durationMillis, nextPart, bpm, max(4, anz_LEDs / STARS_LEDS_PER_STAR), STARS_FADE);
#endif
		return;
	case SCENE_WAVE_LR_BAR:
		// Achtel je Bühnenposition, exakt über bpm gerechnet (60000 / bpm / 2 ohne zweimal zu runden):
		// bei 126 BPM 238 ms je Gerät, Lampe 2 kommt 2 Beats nach Lampe 1. Ein Blitz pro Takt.
		progBeatFlash(durationMillis, nextPart, bpm, me, STAGE_POS * 60000UL / ((unsigned long)bpm * WAVE_BAR_BEAT_DIVISOR),
					  WAVE_BAR_BEATS);
		return;
	case SCENE_PINGPONG:
		progPingPong(durationMillis, nextPart, bpm);
		return;
	case SCENE_CALL_RESPONSE:
		progCallResponse(durationMillis, nextPart, bpm);
		return;
	case SCENE_CALL_RESPONSE_OFFBEAT:
		progCallResponse(durationMillis, nextPart, bpm, true);
		return;
	case SCENE_SOLO_GIT:
	case SCENE_SOLO_BASS:
	case SCENE_SOLO_DRUMS: {
		uint8_t soloist = (sceneID == SCENE_SOLO_GIT) ? DEV_GIT : (sceneID == SCENE_SOLO_BASS) ? DEV_BASS : (DEV_DRUMS | DEV_GITBOARD);
		if (!isDev(soloist)) {
			progBreathe(durationMillis, nextPart, me, beatMs * 4, 40);	// Rest tritt zurück
			return;
		}
		break;	// Solist: geräteabhängig unten
	}
	case SCENE_SPARKLE:
		progFastBlingBling(durationMillis, max(3, anz_LEDs / 20), nextPart);	// Gitarre 8, Lampen 3-4, Matrix 27
		return;
	case SCENE_GLOW: {
		unsigned int period = beatMs * 8;	// Farbwechsel alle 2 Takte, mindestens 3 s
		while (period < 3000) period *= 2;
		progGlow(durationMillis, nextPart, period);
		return;
	}
	case SCENE_COLORS:
		progBeatColors(durationMillis, nextPart, bpm, 1, false);
		return;
	case SCENE_COLORS_WAVE:
		progBeatColors(durationMillis, nextPart, bpm, 1, true);
		return;
	case SCENE_PALETTE:
		progStageBand(durationMillis, nextPart, beatMs * 16);	// ein Umlauf in 4 Takten
		return;
	case SCENE_FADEOUT:
		progFadeOut(durationMillis, nextPart, me);
		return;
	case SCENE_DNA:
	case SCENE_DNA_FLIP:
	case SCENE_DNA_FLIP_SCROLL: {
		// Matrix: die Helix; alle anderen pulsieren im selben Drehwinkel dazu. Eine Umdrehung = 2 Takte (8 Beats):
		// bei SCENE_DNA wechseln sich die Bühnenhälften jeden Takt ab, bei SCENE_DNA_FLIP und SCENE_DNA_FLIP_SCROLL kommt
		// ein Puls je Takt (bei der letzten wandert die Helix zusätzlich in 4 Takten um eine Windungslänge).
		uint8_t mode = (sceneID == SCENE_DNA_FLIP) ? DNA_FLIP : (sceneID == SCENE_DNA_FLIP_SCROLL) ? DNA_FLIP_SCROLL : DNA_ROTATE;
#if DEVICE_CLASS == CLASS_MATRIX
		progDNA(durationMillis, nextPart, beatMs * 8, mode);
#else
		progDnaPulse(durationMillis, nextPart, beatMs * 8, mode);
#endif
		return;
	}
	case SCENE_LIFE:
		// Matrix: Game of Life in seinem eigenen, festen Tempo (150 ms je Generation, unabhängig vom Beat - so lässt sich
		// die Entwicklung verfolgen). Alle anderen halten den Takt: sie blitzen auf jeden Beat in ihrer Schemafarbe auf
		// und klingen ab.
#if DEVICE_CLASS == CLASS_MATRIX
		progGameOfLife(durationMillis, nextPart);
#else
		progBeatFlash(durationMillis, nextPart, bpm, me, 0);
#endif
		return;
	}

	//--- geräteabhängige Umsetzung ---
	// Von den drei folgenden Blöcken wird nur der für die Bauart dieses Geräts übersetzt (DEVICE_CLASS, definitions.h).
	// Wer wissen will, was z.B. die Lampen bei SCENE_DROP zeigen, liest die Zeile im CLASS_LAMP-Block.
#if DEVICE_CLASS == CLASS_GUITAR
	switch (sceneID) {
	case SCENE_CALM:	progBreathe(durationMillis, nextPart, me, beatMs * 4, 160);	break;
	case SCENE_VERSE:	progZoneBeat(durationMillis, nextPart, bpm);	break;
	case SCENE_BUILDUP:	progChargeBlast(durationMillis, nextPart,
							durationMillis > 2 * SCENE_BLAST_MS ? durationMillis - SCENE_BLAST_MS : durationMillis, hueOf(me));	break;
	case SCENE_DROP:	progShockwave(durationMillis, nextPart, beatMs);	break;
	case SCENE_FIRE:	progOutlineFire(durationMillis, nextPart, 20, isColdScheme());	break;
	case SCENE_STAR:	progSternNeu(durationMillis, beatMs, nextPart, 5, 26, 5, true, 3);	break;	// Werte der alten Refrains
	case SCENE_RAIN:	progMatrixHorizontal(durationMillis, nextPart, 70, true);	break;
	case SCENE_VERSE_PLASMA:	progSpatialPalette(durationMillis, nextPart, bpm, beatMs * 32UL);	break;	// eine Umdrehung in 8 Takten
	case SCENE_VERSE_WAVES:	progPlaneWipe(durationMillis, nextPart, 240000UL / bpm, WIPE_ANGLE_NECK, true);	break;	// eine Fahrt je Takt
	case SCENE_VERSE_HEART:	progHeartbeat(durationMillis, nextPart, bpm, me);	break;
	case SCENE_VERSE_HEART_SLOW:	progHeartbeat(durationMillis, nextPart, bpm, heartBarColor(bpm), 2);	break;	// jeder 2. Beat
	default:			progCometLoop(durationMillis, nextPart, 8, hueOf(me), true);	break;	// Solo
	}

#elif DEVICE_CLASS == CLASS_LAMP
	switch (sceneID) {
	case SCENE_CALM:	progBreathe(durationMillis, nextPart, me, beatMs * 4, 160);	break;
	case SCENE_VERSE:	progLampPulse(durationMillis, nextPart, bpm, me);	break;
	case SCENE_BUILDUP:	progLampFill(durationMillis, nextPart, me);	break;
	case SCENE_DROP:	progBeatFlash(durationMillis, nextPart, bpm, CRGB::Black, 0, 1, true);	break;	// jeder Beat die nächste Schemafarbe
	case SCENE_FIRE:	progLampFire(durationMillis, nextPart, isColdScheme());	break;
	case SCENE_STAR:	progLampSpin(durationMillis, nextPart, bpm);	break;
	case SCENE_RAIN:	progLampRain(durationMillis, nextPart, 35, me);	break;
	case SCENE_VERSE_PLASMA:	progLampFlow(durationMillis, nextPart, bpm, beatMs * 16UL);	break;	// einmal durch in 4 Takten
	case SCENE_VERSE_WAVES:	progLampPulse(durationMillis, nextPart, bpm, me);	break;
	case SCENE_VERSE_HEART:	progLampHeartbeat(durationMillis, nextPart, bpm, me);	break;
	case SCENE_VERSE_HEART_SLOW:	progLampHeartbeat(durationMillis, nextPart, bpm, heartBarColor(bpm), 2);	break;	// jeder 2. Beat
	default:			progLampPulse(durationMillis, nextPart, bpm, me);	break;
	}

#elif DEVICE_CLASS == CLASS_MATRIX
	switch (sceneID) {
	case SCENE_CALM:	progWaterRipple(durationMillis, nextPart, 70, me);	break;
	case SCENE_VERSE:
		// je Song ein anderer Look (VERSE_MATRIX_LOOKS in scenes.h), alle Strophen eines Songs gleich
		switch (songID % VERSE_MATRIX_LOOKS) {
		case 0:		progMatrixRainColor(durationMillis, nextPart, 80, beatMs * 64UL);	break;	// farbiger Regen, Verlauf wandert in 16 Takten einmal durchs Schema
		case 1:		progPlasmaBeat(durationMillis, nextPart, bpm);	break;
		case 2:		progWaterRipple(durationMillis, nextPart, 60);	break;	// Wasserringe, jede Welle eine Schemafarbe
		default:	progSineCosBeat(durationMillis, nextPart, bpm);	break;
		}
		break;
	case SCENE_VERSE_PLASMA:	progPlasmaBeat(durationMillis, nextPart, bpm);	break;
	case SCENE_VERSE_WAVES:	progSineCosBeat(durationMillis, nextPart, bpm);	break;
	// Herz-Szenen: EKG-Linie wie auf einem Herzmonitor (seit 02.11.2026 statt der Lissajous-Schleife, die der User nicht
	// als Herz erkannt hat), Zacken genau auf dem Schlag der anderen Geräte
	// (Grundlinie in der Farbe des Geräts, der Ausschlag läuft in die nächste Schemafarbe)
	case SCENE_VERSE_HEART:	progEcgBeat(durationMillis, nextPart, bpm, me, 1, schemeColor(STAGE_POS + 1));	break;
	case SCENE_VERSE_HEART_SLOW:	progEcgBeat(durationMillis, nextPart, bpm, heartBarColor(bpm), 2, heartBarColor(bpm, 1));	break;	// jeder 2. Beat, Farben je Takt
	case SCENE_BUILDUP:	progMatrixChargeBlast(durationMillis, nextPart, me);	break;	// Sternenfeld, am Ende Explosion wie die Lampen
	case SCENE_DROP:	progWaterRipple(durationMillis, nextPart, 30, true, true);	break;	// Schemafarben, aus der Mitte
	case SCENE_FIRE:	progFire(durationMillis, nextPart, 30, isColdScheme());	break;
	case SCENE_STAR:	progSternNeu(durationMillis, beatMs, nextPart, 5, center_x, center_y, true, 3);	break;
	case SCENE_RAIN:	progMatrixHorizontal(durationMillis, nextPart, 70, true);	break;
	default:			progWaterRipple(durationMillis, nextPart, 25, false);	break;	// Solo: schnell, Schemafarben
	}
#endif
}
