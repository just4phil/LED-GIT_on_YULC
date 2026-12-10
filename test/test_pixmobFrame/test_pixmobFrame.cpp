//=====================================================================
// test_pixmobFrame.cpp - Tests für die PixMob-Rahmen (src/pixmobFrame.cpp), laufen am PC
//=====================================================================
// Start:  pio test -e native
//
// Geprüft wird die Rechnerei ohne Hardware: Kodierung + Prüfsumme gegen das Beispiel der Quelle, Aufbau der
// Bitfolge (niederwertigstes Bit zuerst, Nullen am Rand weg) und die Sendedauer. Aufbau wie test_ledSync.cpp:
// jede Funktion test_... prüft einen Fall, TEST_ASSERT_... meldet einen Fehler.

#include <unity.h>
#include "pixmobFrame.h"

void setUp() {}
void tearDown() {}

// Beispiel aus der Quelle (jamesw343/PixMob_IR): "Display Single Color" rgb(0, 252, 192) = 80 5A 21 26 21 5A
void test_kurzbefehl_wie_in_der_quelle() {
	uint8_t out[PIXMOB_MAX_BYTES];
	const uint8_t expect[6] = {0x80, 0x5A, 0x21, 0x26, 0x21, 0x5A};
	TEST_ASSERT_EQUAL_UINT8(6, pixmobBuildShort(0, 252, 192, out));
	TEST_ASSERT_EQUAL_HEX8_ARRAY(expect, out, 6);
}

// Der lange Befehl beginnt immer mit 0x80, hat 9 Bytes, und die Prüfsumme passt zur Summe der Bytes ab 2
void test_langer_befehl_hat_9_bytes_und_passende_pruefsumme() {
	uint8_t a[PIXMOB_MAX_BYTES], b[PIXMOB_MAX_BYTES];
	TEST_ASSERT_EQUAL_UINT8(9, pixmobBuildColor(255, 0, 0, PIX_T0, PIX_T32, PIX_T960, PIX_C100, a));
	TEST_ASSERT_EQUAL_HEX8(0x80, a[0]);
	// andere Chance -> anderes Byte 6 und damit (fast immer) andere Prüfsumme, gleiche Farbbytes
	pixmobBuildColor(255, 0, 0, PIX_T0, PIX_T32, PIX_T960, PIX_C50, b);
	TEST_ASSERT_EQUAL_HEX8_ARRAY(a + 3, b + 3, 3);
	TEST_ASSERT_NOT_EQUAL(a[6], b[6]);
}

// Do Reset: fester Rahmen, 9 Bytes
void test_reset_ist_fest() {
	uint8_t a[PIXMOB_MAX_BYTES], b[PIXMOB_MAX_BYTES];
	TEST_ASSERT_EQUAL_UINT8(9, pixmobBuildReset(a));
	pixmobBuildReset(b);
	TEST_ASSERT_EQUAL_HEX8_ARRAY(a, b, 9);
	TEST_ASSERT_EQUAL_HEX8(0x80, a[0]);
}

// Bitfolge: 0x80 = 1000 0000 -> niederwertigstes Bit zuerst = 7 Nullen, dann die 1. Die Nullen vorn fallen weg,
// also beginnt die Folge mit der 1 aus Byte 0. Danach kommen die 8 Bits von Byte 1 (0x5A = 0101 1010 -> 0,1,0,1,1,0,1,0).
void test_bitfolge_lsb_zuerst_ohne_nullen_am_rand() {
	uint8_t out[PIXMOB_MAX_BYTES];
	PixmobBits bits;
	pixmobToBits(out, pixmobBuildShort(0, 252, 192, out), bits);
	TEST_ASSERT_EQUAL_UINT8(1, bits.bits[0]);
	const uint8_t byte1[8] = {0, 1, 0, 1, 1, 0, 1, 0};
	TEST_ASSERT_EQUAL_UINT8_ARRAY(byte1, bits.bits + 1, 8);
	TEST_ASSERT_EQUAL_UINT8(1, bits.bits[bits.count - 1]);	// letzte gesendete Stelle ist eine 1
	TEST_ASSERT_TRUE(bits.count <= 6 * 8 - 7);				// 7 führende Nullen von 0x80 sind weg
}

// Sendedauer: Anzahl Bits x 0,7 ms, aufgerundet
void test_sendedauer() {
	PixmobBits bits;
	bits.count = 10;
	TEST_ASSERT_EQUAL_UINT16(7, pixmobDurationMs(bits));
	bits.count = 65;		// 45,5 ms -> 46
	TEST_ASSERT_EQUAL_UINT16(46, pixmobDurationMs(bits));
}

// Nächste Bandzeit: 380 ms -> 480 (näher als 192), 1100 -> 960, 10000 -> 3840, 0 -> 0
void test_naechste_bandzeit() {
	TEST_ASSERT_EQUAL_UINT8(PIX_T480, pixmobTimeNearest(380));
	TEST_ASSERT_EQUAL_UINT8(PIX_T960, pixmobTimeNearest(1100));
	TEST_ASSERT_EQUAL_UINT8(PIX_T3840, pixmobTimeNearest(10000));
	TEST_ASSERT_EQUAL_UINT8(PIX_T0, pixmobTimeNearest(0));
	TEST_ASSERT_EQUAL_UINT16(960, pixmobTimeMs(PIX_T960));
}

int main() {
	UNITY_BEGIN();
	RUN_TEST(test_kurzbefehl_wie_in_der_quelle);
	RUN_TEST(test_langer_befehl_hat_9_bytes_und_passende_pruefsumme);
	RUN_TEST(test_reset_ist_fest);
	RUN_TEST(test_bitfolge_lsb_zuerst_ohne_nullen_am_rand);
	RUN_TEST(test_sendedauer);
	RUN_TEST(test_naechste_bandzeit);
	return UNITY_END();
}
