//=====================================================================
// pixmobFrame.cpp - PixMob-IR-Befehle bauen (ohne Arduino, am PC getestet)
//=====================================================================
// Beschreibung der Funktionen und des Protokolls: pixmobFrame.h. Tests: test/test_pixmobFrame/.
// Dieselbe Kodierung steckt (abgetippt) auch im Inbetriebnahme-Programm pixmobTest.cpp; dort hat sie sich mit
// echten Bändern bewährt (Dezember 2026).

#include "pixmobFrame.h"

// Kodiertabelle: 6-Bit-Wert (Index 0..63) -> 8-Bit-Muster, das tatsächlich gesendet wird. Wörtlich aus der Quelle.
// Die Muster sind so gewählt, dass nie zu viele gleiche Bits hintereinander kommen.
static const uint8_t ENCODE[64] = {
	0x21, 0x32, 0x54, 0x65, 0xa9, 0x9a, 0x6d, 0x29,
	0x56, 0x92, 0xa1, 0xb4, 0xb2, 0x84, 0x66, 0x2a,
	0x4c, 0x6a, 0xa6, 0x95, 0x62, 0x51, 0x42, 0x24,
	0x35, 0x46, 0x8a, 0xac, 0x8c, 0x6c, 0x2c, 0x4a,
	0x59, 0x86, 0xa4, 0xa2, 0x91, 0x64, 0x55, 0x44,
	0x22, 0x31, 0xb1, 0x52, 0x85, 0x96, 0xa5, 0x69,
	0x5a, 0x2d, 0x4d, 0x89, 0x45, 0x34, 0x61, 0x25,
	0x36, 0xad, 0x94, 0xaa, 0x8d, 0x49, 0x99, 0x26,
};

// Rohwerte raw[2..n-1] (je 6 Bit) kodieren, Magic-Byte und Prüfsumme davor setzen. Gemeinsamer Schluss aller
// pixmobBuild...-Funktionen. "uint16_t sum", weil die Summe über 255 gehen kann.
static uint8_t encode(const uint8_t* raw, uint8_t n, uint8_t* out) {
	uint16_t sum = 0;
	out[0] = 0x80;						// Magic-Byte, wird nicht kodiert
	for (uint8_t i = 2; i < n; i++) {
		out[i] = ENCODE[raw[i] & 0x3F];	// "& 0x3F" behält nur die unteren 6 Bit
		sum += out[i];
	}
	out[1] = ENCODE[(sum >> 2) & 0x3F];
	return n;
}

// Aufbau laut pixmob_ir_protocol.py:
//   Byte 2: Bit 0 = on_start, Bit 1-3 = Befehlstyp (0 = Display Single Color), Bit 4 = gst_enable - hier alles 0
//   Byte 3/4/5: Grün / Rot / Blau, jeweils die oberen 6 Bit (">> 2" = durch 4 teilen: aus 0..255 wird 0..63)
//   Byte 6: Bit 0-2 = chance, Bit 3-5 = attack      Byte 7: Bit 0-2 = sustain, Bit 3-5 = release
//   Byte 8: Bit 0-4 = Gruppe (0 = alle Bänder), Bit 5 = Wiederholen (aus)
uint8_t pixmobBuildColor(uint8_t r, uint8_t g, uint8_t b, PixmobTime attack, PixmobTime sustain, PixmobTime release,
						 PixmobChance chance, uint8_t out[PIXMOB_MAX_BYTES]) {
	uint8_t raw[9] = {0};				// "= {0}": alle 9 Bytes mit 0 vorbelegen
	raw[3] = g >> 2;
	raw[4] = r >> 2;
	raw[5] = b >> 2;
	raw[6] = (uint8_t)((chance & 7) | ((attack & 7) << 3));
	raw[7] = (uint8_t)((sustain & 7) | ((release & 7) << 3));
	raw[8] = 0;
	return encode(raw, 9, out);
}

uint8_t pixmobBuildShort(uint8_t r, uint8_t g, uint8_t b, uint8_t out[PIXMOB_MAX_BYTES]) {
	uint8_t raw[6] = {0};
	raw[3] = g >> 2;
	raw[4] = r >> 2;
	raw[5] = b >> 2;
	return encode(raw, 6, out);
}

// Do Reset: Byte 2 = 0x0F (on_start + Typ 7), Byte 6 Bit 5 = 1 ("nreset": nur LEDs aus, keine Einstellungen
// zurücksetzen), Byte 7 = 15 (Aktionsnummer "Reset"), Byte 8 = 0 (alle Bänder)
uint8_t pixmobBuildReset(uint8_t out[PIXMOB_MAX_BYTES]) {
	uint8_t raw[9] = {0};
	raw[2] = 0x0F;
	raw[6] = 1 << 5;
	raw[7] = 15;
	return encode(raw, 9, out);
}

// Länge jeder Bandzeit in ms, in der Reihenfolge der Codes PIX_T0 .. PIX_T3840
static const uint16_t TIME_MS[8] = {0, 32, 96, 192, 480, 960, 2400, 3840};

PixmobTime pixmobTimeNearest(uint32_t ms) {
	uint8_t best = 0;
	for (uint8_t i = 1; i < 8; i++) {
		// Abstand zum Kandidaten i kleiner als zum bisher besten? (vorzeichenlos rechnen: erst den größeren Wert nehmen)
		uint32_t dBest = ms > TIME_MS[best] ? ms - TIME_MS[best] : TIME_MS[best] - ms;
		uint32_t dI = ms > TIME_MS[i] ? ms - TIME_MS[i] : TIME_MS[i] - ms;
		if (dI < dBest) best = i;
	}
	return (PixmobTime)best;
}

uint16_t pixmobTimeMs(PixmobTime t) {
	return TIME_MS[t & 7];
}

// Prozent je chance-Code (PIX_C100 .. PIX_C4)
static const uint8_t CHANCE_PERCENT[8] = {100, 88, 67, 50, 32, 16, 10, 4};

bool pixmobDecode(const PixmobBits& bits, PixmobDecoded& out) {
	out = PixmobDecoded();	// "= PixmobDecoded()": alle Felder auf 0 / false
	// 1. Bytes wieder zusammensetzen: vorne fehlen die 7 Nullen von 0x80 (LSB zuerst gesendet: 0,0,0,0,0,0,0,1).
	//    Ein 9-Byte-Rahmen endet immer jenseits von Bit 48 (das letzte kodierte Byte ist nie 0), ein 6-Byte-Rahmen davor.
	uint16_t total = 7 + bits.count;
	if (bits.count == 0 || total > PIXMOB_MAX_BITS) return false;
	uint8_t n = total > 48 ? 9 : 6;
	uint8_t bytes[PIXMOB_MAX_BYTES] = {0};
	for (uint16_t i = 0; i < bits.count; i++)
		if (bits.bits[i]) bytes[(i + 7) / 8] |= (uint8_t)(1 << ((i + 7) % 8));
	if (bytes[0] != 0x80) return false;
	// 2. Kodiertabelle rückwärts: welcher 6-Bit-Wert hat dieses Muster? (64 Vergleiche je Byte; nur Simulator und Empfänger-Testprogramm)
	uint8_t raw[PIXMOB_MAX_BYTES] = {0};
	uint16_t sum = 0;
	for (uint8_t i = 2; i < n; i++) {
		int v = -1;
		for (uint8_t k = 0; k < 64; k++) if (ENCODE[k] == bytes[i]) { v = k; break; }
		if (v < 0) return false;	// kein gültiges Muster
		raw[i] = (uint8_t)v;
		sum += bytes[i];
	}
	if (bytes[1] != ENCODE[(sum >> 2) & 0x3F]) return false;	// Prüfsumme wie in encode()
	// 3. Felder lesen (Aufbau wie in pixmobBuildColor / pixmobBuildReset)
	if (n == 9 && raw[2] == 0x0F && raw[7] == 15) { out.reset = true; out.valid = true; return true; }
	out.g = (uint8_t)(raw[3] << 2);
	out.r = (uint8_t)(raw[4] << 2);
	out.b = (uint8_t)(raw[5] << 2);
	if (n == 6) {
		out.shortCmd = true;
		out.sustainMs = 384;	// feste Hüllkurve der Bänder beim kurzen Befehl (laut Quelle, Kap. 2.4 der Anleitung)
		out.chance = 100;
	} else {
		out.chance = CHANCE_PERCENT[raw[6] & 7];
		out.attackMs = TIME_MS[(raw[6] >> 3) & 7];
		out.sustainMs = TIME_MS[raw[7] & 7];
		out.releaseMs = TIME_MS[(raw[7] >> 3) & 7];
	}
	out.valid = true;
	return true;
}

void pixmobToBits(const uint8_t* bytes, uint8_t n, PixmobBits& out) {
	uint8_t count = 0;
	if (n > PIXMOB_MAX_BYTES) n = PIXMOB_MAX_BYTES;
	for (uint8_t i = 0; i < n; i++) {
		uint8_t b = bytes[i];
		for (uint8_t k = 0; k < 8; k++) {
			uint8_t bit = b & 1;		// unterstes Bit
			if (count > 0 || bit) out.bits[count++] = bit;	// führende Nullen überspringen
			b >>= 1;					// nächstes Bit nach unten schieben
		}
	}
	while (count > 0 && out.bits[count - 1] == 0) count--;	// Nullen am Ende abschneiden
	out.count = count;
}

uint16_t pixmobDurationMs(const PixmobBits& bits) {
	return (uint16_t)(((uint32_t)bits.count * PIXMOB_BIT_US + 999) / 1000);	// "+ 999" = aufrunden
}
