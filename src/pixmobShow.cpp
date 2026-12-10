//=====================================================================
// pixmobShow.cpp - PixMob-Armbänder des Publikums als Teil der Show
//=====================================================================
// Beschreibung: pixmobShow.h. Gehört zum Show-Teil (wird auch im PC-Simulator übersetzt). Gesendet wird nur auf
// Lampen mit HAS_PIXMOB_IR: auf dem Gerät über pixmobIr.cpp, im Simulator über den nachgebildeten Sender
// sim/simPixmob.cpp (dieselben Funktionen, nur die Zeit wird nachgebildet; showview zeigt damit das Publikum).
// Auf allen anderen Geräten sind die Funktionen hier leer.
// Automatik (pixmobCue / pixmobNextHit) und Befehle von Hand (fxPixmob) teilen sich nur den Sender: beide haben
// eigenen Zustand, beide werden bei jedem Part-Wechsel zurückgesetzt (pixmobShow_partReset).

#include <Arduino.h>
#include "definitions.h"
#include "pixmobShow.h"

#if defined(HAS_PIXMOB_IR)
	#define PIXMOB_SENDS	// dieses Gerät sendet (im PC-Simulator: an den nachgebildeten Sender sim/simPixmob.cpp)
	#include "pixmobIr.h"
#endif

#ifdef PIXMOB_SENDS

extern volatile unsigned int millisCounterForProgChange;	// Zeit seit Part-Beginn in ms (TimerFunctions.cpp)
extern byte songID;											// aktueller Song (showEngine.cpp)
extern volatile byte prog;									// aktueller Part (für die Diagnose-Ausgabe)

// Zustand je Platz: welcher Treffer als nächster dran ist. "hit" zählt die Treffer des Rasters (0 = der erste).
struct PixSlot {
	bool init;			// Rahmen schon gebaut (beim ersten Aufruf im Part)?
	bool done;			// einmaliger Befehl gesendet bzw. übersprungen
	uint16_t hit;		// nächster Treffer des Rasters
	uint16_t leadMs;	// Sendedauer des Rahmens = so viel früher beginnt das Senden
	PixmobBits bits;	// der fertige Rahmen
};
static PixSlot slots[FX_PIXMOB_SLOTS];

//--- automatische Quellen ---
static int32_t autoLast[PIXSRC_COUNT];		// zuletzt gesendeter (oder verworfener) Treffer je Quelle
static bool autoLastValid[PIXSRC_COUNT];	// autoLast[] gültig?
static bool autoOffPart = false;			// fxPixmobAuto(false) im laufenden Part
// Treffer, die schon im Part davor gesendet wurden, weil sie kurz nach dessen Ende lagen (Blinder auf die 1 des
// nächsten Parts, von songgen.py dort vorab angemeldet). carryNext sammelt sie im laufenden Part (Zeit schon auf den
// nächsten Part umgerechnet), carryNow gilt im neuen Part.
#define PIX_CARRY	4
static int32_t carryNext[PIX_CARRY], carryNow[PIX_CARRY];
static uint8_t carryNextN = 0, carryNowN = 0;

extern volatile unsigned int nextChangeMillis;	// Länge des laufenden Parts in ms (showEngine.cpp)

void pixmobShow_partReset() {
	for (PixSlot& s : slots) { s.init = false; s.done = false; s.hit = 0; }
	for (uint8_t i = 0; i < PIXSRC_COUNT; i++) autoLastValid[i] = false;
	autoOffPart = false;
	memcpy(carryNow, carryNext, sizeof(carryNow));	// was der alte Part für den neuen schon gesendet hat
	carryNowN = carryNextN;
	carryNextN = 0;
}

void fxPixmobAuto(bool on)	{ autoOffPart = !on; }

bool pixmobAutoOn() {
	#ifdef PIXMOB_AUTO
		return songID != 0 && !autoOffPart;
	#else
		return false;
	#endif
}

uint32_t pixmobNextHit(int32_t phaseMs, uint32_t num, uint32_t den, int32_t& targetMs) {
	if (num == 0) num = 1;
	// Ein Treffer bleibt "der nächste", bis seine Zeit (plus Zeitschlitz dieses Geräts und 10 ms Luft) vorbei ist -
	// bis dahin ist er sicher gesendet. Erst danach kommt der folgende an die Reihe.
	int64_t from = (int64_t)millisCounterForProgChange - PIXMOB_SLOT * PIXMOB_SLOT_MS - 10 - phaseMs;
	uint32_t k = 0;
	if (from > 0) k = (uint32_t)((from * den + num - 1) / num);	// aufrunden: erster Treffer, der nicht vor "from" liegt
	targetMs = phaseMs + (int32_t)((uint64_t)k * num / den);
	return k;
}

void pixmobBurst(CRGB col, PixmobTime sustain, PixmobTime release, PixmobChance chance) {
	if (!pixmobAutoOn() || pixmobIr_busy()) return;	// Sender noch beschäftigt: beim nächsten Durchlauf wieder
	uint8_t bytes[PIXMOB_MAX_BYTES];
	PixmobBits bits;
	pixmobToBits(bytes, pixmobBuildColor(col.r, col.g, col.b, PIX_T0, sustain, release, chance, bytes), bits);
	pixmobIr_send(bits);
}

void pixmobCue(uint8_t src, int32_t targetMs, CRGB col, PixmobTime sustain, PixmobTime release, PixmobTime attack,
			   PixmobChance chance) {
	if (src >= PIXSRC_COUNT || !pixmobAutoOn()) return;
	if (autoLastValid[src] && autoLast[src] == targetMs) return;	// diesen Treffer gab es schon
	int32_t now = (int32_t)millisCounterForProgChange;
	int32_t early = targetMs - (int32_t)pixmobTimeMs(attack) + PIXMOB_SLOT * PIXMOB_SLOT_MS;	// Sendezeit + Rahmendauer
	if (now < early - 51) return;	// sicher noch nicht fällig (51 ms = längster Rahmen); erst kurz davor rechnen
	uint8_t bytes[PIXMOB_MAX_BYTES];
	PixmobBits bits;
	pixmobToBits(bytes, pixmobBuildColor(col.r, col.g, col.b, attack, sustain, release, chance, bytes), bits);
	int32_t sendAt = early - (int32_t)pixmobDurationMs(bits);
	if (now < sendAt) return;		// noch nicht fällig
	autoLast[src] = targetMs;
	autoLastValid[src] = true;
	if (now - sendAt > PIXMOB_LATE_MS) return;	// verpasst (z. B. Sprung mitten in den Part)
	for (uint8_t i = 0; i < carryNowN; i++)		// hat der Part davor schon gesendet? (±3 ms: Rundung der Part-Längen)
		if (abs(carryNow[i] - targetMs) <= 3) return;
	bool ok = pixmobIr_send(bits);
	// Liegt der Treffer hinter dem Ende dieses Parts, merken: der nächste Part sendet ihn dann nicht noch einmal
	if (ok && targetMs >= (int32_t)nextChangeMillis && carryNextN < PIX_CARRY)
		carryNext[carryNextN++] = targetMs - (int32_t)nextChangeMillis;
	#if defined(debug_pixmob) && !defined(SIMULATOR)
		Serial.printf("PixMob auto: Song %u Part %u Quelle %u bei %ld ms (Ziel %ld) %02X%02X%02X %s\n", (unsigned)songID,
					  (unsigned)prog, (unsigned)src, (long)now, (long)targetMs, col.r, col.g, col.b, ok ? "gesendet" : "Schlange voll");
	#endif
}

// Gemeinsamer Teil von fxPixmob / fxPixmobReset: Treffer prüfen und fällige senden.
// bytes/n = der kodierte Rahmen (nur beim ersten Aufruf im Part gebraucht, danach liegt er fertig in slots[]).
static void schedule(uint8_t slot, unsigned int atMs, unsigned int everyMs, const uint8_t* bytes, uint8_t n, bool prevSent) {
	if (slot >= FX_PIXMOB_SLOTS) return;
	PixSlot& s = slots[slot];
	if (s.done) return;
	if (!s.init) {
		pixmobToBits(bytes, n, s.bits);
		s.leadMs = pixmobDurationMs(s.bits);
		s.init = true;
	}
	int32_t now = (int32_t)millisCounterForProgChange;
	// Treffer für Treffer: Sendezeit = Zielzeit - Rahmendauer + Zeitschlitz dieses Geräts.
	// "while" statt "if": nach einer Verzögerung können mehrere Treffer fällig sein - die alten fallen dann weg.
	while (true) {
		int32_t target = (int32_t)atMs + (int32_t)s.hit * (int32_t)everyMs;
		int32_t sendAt = target - (int32_t)s.leadMs + PIXMOB_SLOT * PIXMOB_SLOT_MS;
		if (sendAt > now) return;					// noch nicht fällig
		bool late = now - sendAt > PIXMOB_LATE_MS;	// verpasst (z. B. Sprung mitten in den Part)
		bool fromPrev = prevSent && s.hit == 0 && sendAt < 0;	// hat der Part davor schon gesendet
		if (!late && !fromPrev) {
			bool ok = pixmobIr_send(s.bits);
			#if defined(debug_pixmob) && !defined(SIMULATOR)
				Serial.printf("PixMob: Song %u Part %u Platz %u Treffer %u bei %ld ms (Ziel %ld) %s\n", (unsigned)songID,
							  (unsigned)prog, (unsigned)slot, (unsigned)s.hit, (long)now, (long)target, ok ? "gesendet" : "Schlange voll");
			#endif
			(void)ok;	// ohne debug_pixmob unbenutzt
		}
		if (everyMs == 0) { s.done = true; return; }
		s.hit++;
	}
}

void fxPixmob(uint8_t slot, unsigned int atMs, unsigned int everyMs, CRGB col, PixmobTime attack, PixmobTime sustain,
			  PixmobTime release, PixmobChance chance, bool prevSent) {
	uint8_t bytes[PIXMOB_MAX_BYTES];
	uint8_t n = 0;
	if (slot < FX_PIXMOB_SLOTS && !slots[slot].init)	// den Rahmen nur beim ersten Aufruf im Part bauen
		n = pixmobBuildColor(col.r, col.g, col.b, attack, sustain, release, chance, bytes);
	schedule(slot, atMs, everyMs, bytes, n, prevSent);
}

void fxPixmobReset(uint8_t slot, unsigned int atMs, bool prevSent) {
	uint8_t bytes[PIXMOB_MAX_BYTES];
	uint8_t n = 0;
	if (slot < FX_PIXMOB_SLOTS && !slots[slot].init)
		n = pixmobBuildReset(bytes);
	schedule(slot, atMs, 0, bytes, n, prevSent);
}

void pixmobShow_step() {
	static byte lastSong = 0;	// Start in Song 0: kein Reset beim Einschalten
	if (songID == lastSong) return;
	if (songID == 0) {
		uint8_t bytes[PIXMOB_MAX_BYTES];
		PixmobBits bits;
		pixmobToBits(bytes, pixmobBuildReset(bytes), bits);
		pixmobIr_send(bits);
	}
	lastSong = songID;
}

#else	// Gerät ohne IR-Sender: alles leer

void fxPixmob(uint8_t, unsigned int, unsigned int, CRGB, PixmobTime, PixmobTime, PixmobTime, PixmobChance, bool) {}
void fxPixmobReset(uint8_t, unsigned int, bool) {}
void pixmobShow_partReset() {}
void pixmobShow_step() {}
bool pixmobAutoOn() { return false; }
void pixmobCue(uint8_t, int32_t, CRGB, PixmobTime, PixmobTime, PixmobTime, PixmobChance) {}
uint32_t pixmobNextHit(int32_t phaseMs, uint32_t, uint32_t, int32_t& targetMs) { targetMs = phaseMs; return 0; }
void fxPixmobAuto(bool) {}
void pixmobBurst(CRGB, PixmobTime, PixmobTime, PixmobChance) {}

#endif
