//=====================================================================
// sim/simPixmob.cpp - der PixMob-IR-Sender im PC-Simulator (Ersatz für src/pixmobIr.cpp)
//=====================================================================
// Auf der Lampe schickt src/pixmobIr.cpp die Bits über einen Hardware-Timer an die IR-Platine. Im Simulator gibt es
// weder Timer noch Platine - diese Datei stellt dieselben Funktionen (pixmobIr.h) bereit und bildet nur die ZEIT nach:
//   - Warteschlange wie auf dem Gerät: höchstens PIXMOB_QUEUE - 1 Rahmen gleichzeitig (der laufende mitgezählt; der
//     Ringpuffer der Firmware lässt immer einen Platz frei), ein weiterer wird verworfen (send() liefert false).
//   - Ein Rahmen dauert Bitzahl x 700 us, danach PIXMOB_GAP_MS Pause, erst dann beginnt der nächste.
//   - Am ENDE eines Rahmens reagieren die Bänder. Genau dann wird der Befehl aufgezeichnet - zurückgelesen aus den
//     Bits (pixmobDecode), also so, wie ein Band ihn verstehen würde.
// showview holt die Aufzeichnung mit sim_pixmob() ab (sim/simApi.h) und zeigt damit das "Publikum" (stage.rs).
//
// Nur die DLL eines Geräts mit HAS_PIXMOB_IR (heute lampe2) ruft diese Funktionen auf: in allen anderen ist
// pixmobShow.cpp leer, und sim_pixmob() liefert nie etwas.
// Die Zeit kommt aus der Simulator-Uhr (micros() in sim/shim/Arduino.h, 32 Bit: reicht 71 Minuten ab sim_reset()).
//=====================================================================

#include <Arduino.h>
#include <string.h>
#include "definitions.h"
#include "pixmobIr.h"
#include "simApi.h"

// Ein Rahmen, der gesendet wird oder noch wartet: Endzeitpunkt + der zurückgelesene Befehl
struct SimFrame {
	unsigned long endUs;	// Ende des Rahmens = Moment, in dem die Bänder reagieren
	PixmobDecoded cmd;
};

static SimFrame g_pending[PIXMOB_QUEUE];	// noch nicht fertig gesendete Rahmen, nach Endzeit sortiert
static int g_pendingN = 0;
static unsigned long g_freeAtUs = 0;		// ab hier darf der nächste Rahmen beginnen (Ende des letzten + Pause)

// Aufzeichnung für sim_pixmob(): Ringpuffer der fertig gesendeten Befehle (der Älteste fällt raus, wenn showview
// länger nicht abholt - z. B. im Schnelltest)
#define SIM_PIXMOB_LOG	256
static SimPixmobCmd g_log[SIM_PIXMOB_LOG];
static int g_logHead = 0, g_logN = 0;

// Fertig gesendete Rahmen (Ende <= jetzt) aus der Warteschlange in die Aufzeichnung übernehmen
static void settle() {
	unsigned long now = micros();
	int keep = 0;
	for (int i = 0; i < g_pendingN; i++) {
		SimFrame& f = g_pending[i];
		if ((long)(now - f.endUs) >= 0) {	// fertig (vorzeichenbehaftet vergleichen: übersteht den Überlauf der Uhr)
			SimPixmobCmd& c = g_log[(g_logHead + g_logN) % SIM_PIXMOB_LOG];
			if (g_logN < SIM_PIXMOB_LOG) g_logN++; else g_logHead = (g_logHead + 1) % SIM_PIXMOB_LOG;
			memset(&c, 0, sizeof c);
			c.timeMs = f.endUs / 1000UL;
			c.valid = f.cmd.valid;
			c.reset = f.cmd.reset;
			c.r = f.cmd.r; c.g = f.cmd.g; c.b = f.cmd.b;
			c.attackMs = f.cmd.attackMs; c.sustainMs = f.cmd.sustainMs; c.releaseMs = f.cmd.releaseMs;
			c.chance = f.cmd.chance;
		} else {
			g_pending[keep++] = f;			// läuft noch oder wartet
		}
	}
	g_pendingN = keep;
}

void pixmobIr_begin() { simPixmobReset(); }

bool pixmobIr_send(const PixmobBits& bits) {
	if (bits.count == 0) return false;
	settle();
	if (g_pendingN >= PIXMOB_QUEUE - 1) return false;	// voll, wie auf dem Gerät
	unsigned long now = micros();
	unsigned long start = (long)(g_freeAtUs - now) > 0 ? g_freeAtUs : now;
	SimFrame& f = g_pending[g_pendingN++];
	f.endUs = start + (unsigned long)bits.count * PIXMOB_BIT_US;
	pixmobDecode(bits, f.cmd);
	g_freeAtUs = f.endUs + (unsigned long)PIXMOB_GAP_MS * 1000UL;
	return true;
}

bool pixmobIr_busy() {
	settle();
	return g_pendingN > 0;
}

void pixmobIr_loop() {}		// der Wächter der Hardware hat im Simulator nichts zu tun

extern "C" void simPixmobReset(void) {
	g_pendingN = 0; g_freeAtUs = 0; g_logHead = 0; g_logN = 0;
}

extern "C" SIM_API int sim_pixmob(SimPixmobCmd* out, int max) {
	settle();
	int n = 0;
	while (n < max && g_logN > 0) {
		out[n++] = g_log[g_logHead];
		g_logHead = (g_logHead + 1) % SIM_PIXMOB_LOG;
		g_logN--;
	}
	return n;
}
