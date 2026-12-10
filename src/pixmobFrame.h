#pragma once	// Include-Schutz: der Inhalt wird pro .cpp-Datei nur einmal gelesen

//=====================================================================
// pixmobFrame.h - PixMob-IR-Befehle bauen (ohne Arduino, am PC getestet)
//=====================================================================
// WORUM ES GEHT
// Das Publikum trägt PixMob-Armbänder. Die lassen sich per Infrarot (wie eine TV-Fernbedienung) steuern:
// "leuchte rot, blende in 960 ms aus, aber nur jedes zweite Band". Ein solcher Befehl ist ein "Rahmen" aus 6
// oder 9 Bytes. Diese Datei rechnet aus einem Befehl die Bits aus, die die IR-Platine senden muss - nur Rechnerei,
// kein Senden. Deshalb lässt sie sich am PC testen: pio test -e native (Tests in test/test_pixmobFrame/).
//
// Wer was macht:
//   pixmobFrame.cpp/.h  Rahmen bauen und in Bits zerlegen (diese Datei)
//   pixmobIr.cpp/.h     sendet die Bits über die IR-Platine an Kanal 2 der Lampe (Hardware-Timer + LEDC-Träger)
//   pixmobShow.cpp/.h   Anbindung an die Show: fxPixmob() in einem Part sendet zum richtigen Zeitpunkt im Beat
//
// Protokoll (Quelle: github.com/jamesw343/PixMob_IR, pixmob_ir_protocol.py; Zusammenfassung in
// docs/PixMob-IR-Sender.html, Kap. 2):
//   - Byte 0 = 0x80 (fest), Byte 1 = Prüfsumme, ab Byte 2 nur 6-Bit-Werte (0..63).
//   - Jeder 6-Bit-Wert ab Byte 2 wird über eine Tabelle auf ein 8-Bit-Muster abgebildet ("kodiert").
//   - Prüfsumme = Tabelle[ (Summe der kodierten Bytes ab Byte 2 >> 2) & 0x3F ].
//   - Gesendet wird je Byte das niederwertigste Bit zuerst. 1 = 700 µs lang 38-kHz-Träger an, 0 = 700 µs aus.
//     Nullen am Anfang und am Ende fallen weg (der Empfänger kann sie nicht von "nichts" unterscheiden).
//   - Das Band reagiert erst, wenn der ganze Rahmen da ist (6 Byte ≈ 30 ms, 9 Byte ≈ 50 ms).

#include <stdint.h>

#define PIXMOB_BIT_US		700		// Dauer eines Bits in Mikrosekunden (Wert aus dem Arduino-Sender der Quelle)
#define PIXMOB_MAX_BYTES	9		// längster Rahmen
#define PIXMOB_MAX_BITS		(PIXMOB_MAX_BYTES * 8)	// = 72 Bits

// Zeiten der Hüllkurve eines Befehls (Attack = Einblenden, Sustain = Halten, Release = Ausblenden), je 3 Bit.
// Der Name sagt die Zeit in Millisekunden. Andere Zeiten kennen die Bänder nicht.
enum PixmobTime : uint8_t {
	PIX_T0 = 0, PIX_T32 = 1, PIX_T96 = 2, PIX_T192 = 3, PIX_T480 = 4, PIX_T960 = 5, PIX_T2400 = 6, PIX_T3840 = 7
};

// Wahrscheinlichkeit, dass ein einzelnes Band den Befehl ausführt (3 Bit). Jedes Band würfelt selbst - so entsteht
// zufälliges Funkeln im Publikum. Der Name sagt die Prozent.
enum PixmobChance : uint8_t {
	PIX_C100 = 0, PIX_C88 = 1, PIX_C67 = 2, PIX_C50 = 3, PIX_C32 = 4, PIX_C16 = 5, PIX_C10 = 6, PIX_C4 = 7
};

/**
 * @brief Ein fertiger Rahmen als Bitfolge, so wie er gesendet wird
 *
 * bits[i] ist 0 oder 1 (ein ganzes Byte je Bit: verschwendet etwas Speicher, ist aber in der Sende-Interrupt-
 * Routine am einfachsten zu lesen). count = Anzahl der gültigen Einträge, höchstens PIXMOB_MAX_BITS.
 */
struct PixmobBits {
	uint8_t count;
	uint8_t bits[PIXMOB_MAX_BITS];
};

/**
 * @brief Befehl "Display Single Color" mit eigener Hüllkurve (9 Bytes) bauen
 *
 * Das Band leuchtet in der Farbe r/g/b auf (übertragen werden nur die oberen 6 Bit je Farbe, also 0..252 in
 * 4er-Schritten), blendet über attack ein, hält sustain lang und blendet über release aus. Gruppe 0 = alle Bänder.
 * Schreibt NICHTS dauerhaft ins Band (kein EEPROM) - nur solche Befehle gehören in die Show.
 *
 * @param out  9 Bytes Platz für den kodierten Rahmen
 * @return     Anzahl der Bytes (immer 9)
 */
uint8_t pixmobBuildColor(uint8_t r, uint8_t g, uint8_t b, PixmobTime attack, PixmobTime sustain, PixmobTime release,
						 PixmobChance chance, uint8_t out[PIXMOB_MAX_BYTES]);

/**
 * @brief Kurzer Befehl "Display Single Color" (6 Bytes, feste Hüllkurve der Bänder) bauen
 *
 * Nur für den Selbsttest gegen das Beispiel der Quelle: rgb(0, 252, 192) muss 80 5A 21 26 21 5A ergeben.
 * @return Anzahl der Bytes (immer 6)
 */
uint8_t pixmobBuildShort(uint8_t r, uint8_t g, uint8_t b, uint8_t out[PIXMOB_MAX_BYTES]);

/**
 * @brief Befehl "Do Reset" bauen: alle Band-LEDs aus (Einstellungen der Bänder bleiben, "nreset")
 * @return Anzahl der Bytes (immer 9)
 */
uint8_t pixmobBuildReset(uint8_t out[PIXMOB_MAX_BYTES]);

/**
 * @brief Die Bandzeit (PIX_T0 .. PIX_T3840), die am nächsten an ms liegt
 *
 * Für die automatischen PixMob-Befehle (pixmobShow.cpp): ein Blinder hält z. B. 380 ms und klingt 1100 ms aus - die Bänder
 * kennen aber nur 8 feste Zeiten. Gemessen wird der Abstand in ms; bei Gleichstand gewinnt die kürzere Zeit.
 */
PixmobTime pixmobTimeNearest(uint32_t ms);

/** @brief Die Länge einer Bandzeit in ms (PIX_T960 -> 960) */
uint16_t pixmobTimeMs(PixmobTime t);

/**
 * @brief Kodierte Bytes in die gesendete Bitfolge zerlegen
 *
 * Je Byte das niederwertigste Bit zuerst; Nullen am Anfang und am Ende werden weggelassen.
 */
void pixmobToBits(const uint8_t* bytes, uint8_t n, PixmobBits& out);

/**
 * @brief Ein gesendeter Befehl, aus seinen Bits zurückgelesen (pixmobDecode)
 *
 * Für den PC-Simulator (dort "empfangen" nachgebildete Armbänder genau die Bits, die die Lampe senden würde) und für
 * den selbstgebauten Empfänger pixmobRx.cpp (Teensy + TSOP, liest die echten Bits aus der Luft).
 * Zeiten in ms und chance in Prozent sind schon aus den 3-Bit-Codes umgerechnet.
 */
struct PixmobDecoded {
	bool valid;			// Rahmen lesbar und Prüfsumme stimmt
	bool reset;			// "Do Reset": alle Band-LEDs aus (die übrigen Felder sind dann 0)
	bool shortCmd;		// kurzer 6-Byte-Befehl (die Bänder nehmen ihre feste Hüllkurve, siehe pixmobBuildShort)
	uint8_t r, g, b;	// Farbe (nur die oberen 6 Bit kommen an: 0..252)
	uint16_t attackMs, sustainMs, releaseMs;
	uint8_t chance;		// Prozent der Bänder, die mitmachen (100, 88, 67, 50, 32, 16, 10, 4)
};

/**
 * @brief Bitfolge zurück in einen Befehl lesen (Gegenstück zu pixmobToBits + pixmobBuild...)
 *
 * Fügt die weggelassenen Nullen wieder an (Byte 0 ist immer 0x80, also fehlen vorne genau 7 Nullen), dekodiert
 * die 6-Bit-Werte über die Kodiertabelle rückwärts und prüft die Prüfsumme.
 * @return out.valid (false bei unbekanntem Muster, falscher Länge oder falscher Prüfsumme)
 */
bool pixmobDecode(const PixmobBits& bits, PixmobDecoded& out);

/**
 * @brief So lange dauert das Senden einer Bitfolge, auf ganze Millisekunden aufgerundet
 *
 * Das Band reagiert am Ende des Rahmens - um diese Zeit muss das Senden früher beginnen, damit der Befehl
 * auf den Beat fällt (pixmobShow.cpp).
 */
uint16_t pixmobDurationMs(const PixmobBits& bits);
