// pixmobTest.cpp - eigenständiges Testprogramm für die PixMob-IR-Sendeplatine an einer Lampe (Kanal 2 = GPIO 2)
//
// Was: Inbetriebnahme der neu gelöteten IR-Platine in kleinen, einzeln ausgelösten Schritten. Gesteuert wird
//      alles über den Serial Monitor (115200 Baud, eine Taste = ein Befehl, Liste mit "?"). Nach dem Einschalten
//      ist ALLES AUS: Kanal 2 hat keinen Strom, GPIO 2 liegt auf Low. Erst die Befehle schalten Schritt für Schritt zu:
//        1  Strom auf Kanal 2 ein (die Platine bekommt 5 V, aber noch kein Signal)       -> Ruhestrom, nichts leuchtet
//        2  DATA dauerhaft High (Sicherheitstest T2/T3 aus docs/PixMob-IR-Sender.html)   -> nichts darf leuchten
//        3  ein 300-ms-Stoß des 38-kHz-Trägers                                         -> Handykamera sieht lila
//        4  Testschleife: verschiedene PixMob-Befehle nacheinander, endlos               -> Armbänder reagieren
//        c  Zufalls-Schleife: nur die beiden "Chance"-Befehle (Magenta 50 %, Gelb 16 %)   -> Band würfelt selbst
//      Mit "0" geht jederzeit alles wieder aus.
//
// Warum eigene Datei: Dieses Programm ersetzt main.cpp komplett (eigenes setup() + loop()). Es wird nur in der
//      PlatformIO-Umgebung "pixmobtest" übersetzt (platformio.ini: build_src_filter nimmt dort nur diese Datei auf).
//      In allen anderen Umgebungen ist PIXMOB_TEST nicht gesetzt, dann ist diese Datei leer und stört nicht.
//      Es ist ein reines Testprogramm: kein Funk, kein MIDI, kein OTA. Zurück zur Show per USB
//      (pio run -e lampe2 -t upload --upload-port COM10, bzw. lampe1 / COM11).
//
// Aufspielen: pio run -e pixmobtest -t upload --upload-port COM10     (LAMPE2 = YULC5 = COM10)
//             pio device monitor -e pixmobtest --port COM10            (Befehle eintippen)
//
// Protokoll (Quelle: github.com/jamesw343/PixMob_IR, pixmob_ir_protocol.py, und der Arduino-Sender aus
// github.com/danielweidman/pixmob-ir-reverse-engineering; Zusammenfassung in docs/PixMob-IR-Sender.html, Kap. 2):
//   - Ein Befehl ist ein Rahmen aus 6 oder 9 Bytes. Byte 0 = 0x80 (fest), Byte 1 = Prüfsumme, ab Byte 2 nur 6-Bit-Werte.
//   - Jeder 6-Bit-Wert ab Byte 2 wird über eine Tabelle (ENCODE[]) auf ein 8-Bit-Muster abgebildet.
//   - Prüfsumme = ENCODE[ (Summe der kodierten Bytes ab Byte 2 >> 2) & 0x3F ].
//   - Gesendet wird Bit für Bit, je Byte das niederwertigste Bit zuerst. Eine 1 = 700 µs lang 38-kHz-Träger an,
//     eine 0 = 700 µs lang aus. Nullen am Anfang und am Ende fallen weg (der Empfänger sieht sie ohnehin nicht).
//
// Erzeugung des Signals: Der 38-kHz-Träger kommt aus der LEDC-PWM-Hardware des ESP32 (läuft von selbst, ohne CPU).
//      Für jedes Bit schaltet das Programm nur das Tastverhältnis zwischen "Träger an" (z. B. 50 %) und 0 % um.
//      Die Bitzeit von 700 µs wird hier einfach mit micros() abgewartet (blockiert ~35-50 ms je Rahmen). Das ist in
//      diesem Testprogramm erlaubt; in der Show-Firmware wird es später ein Hardware-Timer (Kap. 13 der Anleitung).
//      RMT wird nicht benutzt, weil FastLED (Strip an Kanal 1) schon das RMT-Modul verwendet.
//
// Der LED-Strip an Kanal 1 (GPIO 1) zeigt gedimmt die Farbe des gerade gesendeten Befehls. So sieht man, was die
// Armbänder gerade zeigen sollten. Mit "w" wird er stattdessen voll weiß (Last für die Spannungsmessung in T3).

#ifdef PIXMOB_TEST

#include <Arduino.h>
#include <FastLED.h>
#include "definitions.h"	// DATA_PIN_1, DATA_PIN_2, anz_LEDs, LED_COLOR_CORRECTION (wie im Show-Programm)
#include <esp_system.h>		// esp_reset_reason(): warum der Chip zuletzt neu gestartet ist (Fehlersuche)

// ---------------------------------------------------------------- Pins und Einstellungen

#define IR_PIN				DATA_PIN_2	// GPIO 2 = YULC-Kanal 2, geht über den 5-V-Pegelwandler der YULC an J1 DATA
#define CH1_POWER_PIN		47			// schaltet über einen MOSFET die 5 V von Kanal 1 (LED-Strip) ein
#define CH2_POWER_PIN		21			// schaltet über einen MOSFET die 5 V von Kanal 2 (hier: die IR-Platine) ein

#define IR_CARRIER_HZ		38000		// Trägerfrequenz der PixMob-Empfänger (38 kHz)
#define IR_LEDC_CHANNEL		0			// LEDC-Kanal 0..7 (FastLED benutzt LEDC nicht, also frei)
#define IR_LEDC_BITS		8			// Auflösung des Tastverhältnisses: 8 Bit = Werte 0..255
#define IR_BIT_US			700			// Dauer eines Bits in Mikrosekunden (Wert aus dem Arduino-Sender der Quelle)

#define BURST_MS			300			// Dauer des Prüfstoßes (Befehl "3") in Millisekunden
#define LOOP_PAUSE_MS		1500		// Abstand zwischen zwei Befehlen der Testschleife (ms); länger als die
										// längste Hüllkurve der Liste unten, damit jeder Befehl ganz zu sehen ist
#define STRIP_BRIGHTNESS	40			// Helligkeit 0..255 der Farbanzeige auf dem Strip an Kanal 1 (gedimmt)

// Wählbare Tastverhältnisse des Trägers in Prozent (Befehl "d" schaltet weiter). 50 % = volle Sendeleistung,
// weniger = geringere Reichweite (Kap. 5 der Anleitung). Mehr als 50 % bringt nichts.
static const uint8_t DUTY_STEPS[] = {50, 25, 10};

// ---------------------------------------------------------------- PixMob-Protokoll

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

// Zeiten der Hüllkurve (Attack = Einblenden, Sustain = Halten, Release = Ausblenden), je 3 Bit.
enum PixTime : uint8_t { T0 = 0, T32 = 1, T96 = 2, T192 = 3, T480 = 4, T960 = 5, T2400 = 6, T3840 = 7 };
// Wahrscheinlichkeit, dass ein einzelnes Band den Befehl ausführt (3 Bit). Ergibt zufälliges Funkeln im Publikum.
enum PixChance : uint8_t { C100 = 0, C88 = 1, C67 = 2, C50 = 3, C32 = 4, C16 = 5, C10 = 6, C4 = 7 };

// Ein Befehl der Testschleife. "ext" = false: kurzer 6-Byte-Befehl "Display Single Color" (feste Hüllkurve).
// "ext" = true: 9-Byte-Befehl mit eigener Hüllkurve und Zufallsanteil. "reset" = true: Befehl "Do Reset".
struct PixCmd {
	const char* name;		// Text für den Serial Monitor
	bool reset;				// true = "Do Reset" (alle Band-LEDs aus), Farbe/Hüllkurve werden dann ignoriert
	bool ext;				// true = 9-Byte-Befehl
	uint8_t r, g, b;		// Farbe 0..255 (übertragen werden nur die oberen 6 Bit je Kanal)
	PixTime attack, sustain, release;
	PixChance chance;
};

// Die Testschleife. Nur Befehle, die die Bänder NICHT dauerhaft verändern (kein Set Color / Group / Repeat / GST,
// die schreiben ins EEPROM der Bänder - Kap. 2.4 der Anleitung).
static const PixCmd LOOP_CMDS[] = {
	//  name                                   reset  ext    r    g    b    attack sustain release chance
	{"Rot, kurz (6 Byte)",                     false, false, 255,   0,   0, T0,    T0,     T0,     C100},
	{"Gruen, kurz (6 Byte)",                   false, false,   0, 255,   0, T0,    T0,     T0,     C100},
	{"Blau, kurz (6 Byte)",                    false, false,   0,   0, 255, T0,    T0,     T0,     C100},
	{"Weiss, kurz (6 Byte)",                   false, false, 255, 255, 255, T0,    T0,     T0,     C100},
	{"Rot, Blitz + 960 ms ausblenden",         false, true,  255,   0,   0, T0,    T32,    T960,   C100},
	{"Cyan, 480 ms ein, 192 halten, 480 aus",  false, true,    0, 255, 255, T480,  T192,   T480,   C100},
	{"Magenta, nur 50 % der Baender",          false, true,  255,   0, 255, T0,    T192,   T480,   C50},
	{"Gelb, nur 16 % der Baender (Funkeln)",   false, true,  255, 255,   0, T0,    T96,    T192,   C16},
	{"Do Reset (alles aus)",                   true,  true,    0,   0,   0, T0,    T0,     T0,     C100},
};
static const uint8_t LOOP_COUNT = sizeof(LOOP_CMDS) / sizeof(LOOP_CMDS[0]);	// Anzahl Einträge oben

// Zufalls-Schleife (Taste "c"): nur die beiden Befehle mit Chance unter 100 %, abwechselnd. Die Zahlen sind
// Positionen in LOOP_CMDS[] oben (0 = erster Eintrag): 6 = Magenta 50 %, 7 = Gelb 16 %. Jedes Band würfelt bei
// jedem Befehl selbst, ob es mitmacht - mit einem einzelnen Band sieht man Magenta also nur etwa bei jedem
// zweiten und Gelb nur bei etwa jedem sechsten Mal. Diese Schleife zeigt das schneller als die volle Liste.
static const uint8_t CHANCE_IDX[] = {6, 7};
static const uint8_t CHANCE_COUNT = sizeof(CHANCE_IDX);	// Anzahl Einträge (uint8_t = 1 Byte je Eintrag)

// Baut aus einem Befehl den fertig kodierten Rahmen. raw[] = die Rohwerte (je 6 Bit ab Byte 2), out[] = die
// gesendeten Bytes. Rückgabe: Anzahl Bytes (6 oder 9). Aufbau laut pixmob_ir_protocol.py:
//   Byte 2: Bit 0 = on_start, Bit 1-3 = Befehlstyp, Bit 4 = gst_enable (hier alles 0 außer bei Do Reset)
//   Byte 3/4/5: Grün / Rot / Blau, jeweils die oberen 6 Bit (Wert >> 2)
//   Byte 6: Bit 0-2 = chance, Bit 3-5 = attack      Byte 7: Bit 0-2 = sustain, Bit 3-5 = release
//   Byte 8: Bit 0-4 = Gruppe (0 = alle Bänder), Bit 5 = Wiederholen
//   Do Reset: Byte 2 = 0x0F (on_start + Typ 7), Byte 6 Bit 5 = 1 ("nreset": nur LEDs aus, keine Einstellungen
//   zurücksetzen), Byte 7 = 15 (Aktionsnummer "Reset"), Byte 8 = 0 (alle Bänder)
static uint8_t buildFrame(const PixCmd& c, uint8_t out[9]) {
	uint8_t raw[9] = {0};				// "= {0}": alle 9 Bytes mit 0 vorbelegen
	uint8_t n = (c.ext || c.reset) ? 9 : 6;
	if (c.reset) {
		raw[2] = 0x0F;
		raw[6] = 1 << 5;
		raw[7] = 15;
	} else {
		raw[2] = 0x00;					// Typ 0 = "Display Single Color"
		raw[3] = c.g >> 2;				// ">> 2" = durch 4 teilen: aus 0..255 wird 0..63 (die oberen 6 Bit)
		raw[4] = c.r >> 2;
		raw[5] = c.b >> 2;
		if (n == 9) {
			raw[6] = (uint8_t)c.chance | ((uint8_t)c.attack << 3);
			raw[7] = (uint8_t)c.sustain | ((uint8_t)c.release << 3);
			raw[8] = 0;					// Gruppe 0 = alle Bänder, nicht wiederholen
		}
	}
	// Kodieren + Prüfsumme. "uint16_t", weil die Summe über 255 gehen kann.
	uint16_t sum = 0;
	out[0] = 0x80;						// Magic-Byte, wird nicht kodiert
	for (uint8_t i = 2; i < n; i++) {
		out[i] = ENCODE[raw[i] & 0x3F];	// "& 0x3F" behält nur die unteren 6 Bit (Sicherheit gegen Tippfehler oben)
		sum += out[i];
	}
	out[1] = ENCODE[(sum >> 2) & 0x3F];
	return n;
}

// Zerlegt die Bytes in die Bitfolge, die gesendet wird: je Byte das niederwertigste Bit zuerst, ohne Nullen am
// Anfang und am Ende. bits[] braucht Platz für 9 * 8 = 72 Einträge. Rückgabe: Anzahl Bits.
static uint8_t frameToBits(const uint8_t* bytes, uint8_t n, uint8_t bits[72]) {
	uint8_t count = 0;
	for (uint8_t i = 0; i < n; i++) {
		uint8_t b = bytes[i];
		for (uint8_t k = 0; k < 8; k++) {
			uint8_t bit = b & 1;		// unterstes Bit
			if (count > 0 || bit) bits[count++] = bit;	// führende Nullen überspringen
			b >>= 1;					// nächstes Bit nach unten schieben
		}
	}
	while (count > 0 && bits[count - 1] == 0) count--;	// Nullen am Ende abschneiden
	return count;
}

// ---------------------------------------------------------------- Zustand

static bool ch2Power = false;			// Kanal 2 (IR-Platine) hat 5 V?
static bool loopRunning = false;		// Testschleife "4" (oder Zufalls-Schleife "c") läuft?
static bool chanceOnly = false;			// true = die laufende Schleife sendet nur CHANCE_IDX[] (Taste "c")
static uint8_t chanceIdx = 0;			// welcher Eintrag von CHANCE_IDX[] als nächster kommt
static bool stripWhite = false;			// Strip an Kanal 1 voll weiß (Befehl "w")?
static uint8_t dutyIdx = 0;				// Index in DUTY_STEPS[] -> aktuelles Tastverhältnis
static uint8_t loopIdx = 0;				// welcher Befehl der Liste als nächster kommt
static uint32_t lastSendMs = 0;			// Zeitpunkt des letzten Befehls der Testschleife (millis)
static uint32_t frameCount = 0;			// gesendete Rahmen seit dem Start (zur Kontrolle)

enum DataMode { DATA_LOW, DATA_HIGH, DATA_CARRIER };
static DataMode dataMode = DATA_LOW;	// was gerade an GPIO 2 hängt

CRGB stripLeds[anz_LEDs];				// Puffer für den Strip an Kanal 1

// Tastverhältnis in LEDC-Einheiten (0..255) für "Träger an".
static uint32_t carrierDuty() {
	return (uint32_t)DUTY_STEPS[dutyIdx] * ((1 << IR_LEDC_BITS)) / 100;
}

// Legt fest, was am IR-Pin anliegt: fest Low, fest High (normaler GPIO) oder die LEDC-PWM (Träger, zunächst aus).
// Umschalten zwischen GPIO und LEDC geht über "Pin an LEDC hängen / abhängen".
static void setDataMode(DataMode m) {
	if (m == dataMode) return;
	if (dataMode == DATA_CARRIER) {		// vorher LEDC: erst Träger aus, dann Pin von LEDC lösen
		ledcWrite(IR_LEDC_CHANNEL, 0);
		ledcDetachPin(IR_PIN);
	}
	if (m == DATA_CARRIER) {
		digitalWrite(IR_PIN, LOW);
		ledcAttachPin(IR_PIN, IR_LEDC_CHANNEL);
		ledcWrite(IR_LEDC_CHANNEL, 0);	// angehängt, aber Tastverhältnis 0 = Pin bleibt Low
	} else {
		pinMode(IR_PIN, OUTPUT);
		digitalWrite(IR_PIN, m == DATA_HIGH ? HIGH : LOW);
	}
	dataMode = m;
}

// Strip an Kanal 1: Farbe (gedimmt) oder voll weiß, wenn "w" aktiv ist.
static void showStrip(CRGB color) {
	if (stripWhite) {
		FastLED.setBrightness(255);
		fill_solid(stripLeds, anz_LEDs, CRGB::White);
	} else {
		FastLED.setBrightness(STRIP_BRIGHTNESS);
		fill_solid(stripLeds, anz_LEDs, color);
	}
	FastLED.show();
}

// Sendet einen Befehl: Rahmen bauen, Bytes + Bits ausgeben, dann Bit für Bit den Träger an/aus schalten.
// Blockiert für die Dauer des Rahmens (ca. 35-50 ms). Der Träger ist danach garantiert aus.
static void sendCmd(const PixCmd& c) {
	uint8_t bytes[9], bits[72];
	uint8_t nBytes = buildFrame(c, bytes);			// 6 oder 9 kodierte Bytes
	uint8_t n = frameToBits(bytes, nBytes, bits);	// daraus die Bitfolge

	showStrip(c.reset ? CRGB::Black : CRGB(c.r, c.g, c.b));	// erst den Strip, damit FastLED nicht ins Senden fällt

	setDataMode(DATA_CARRIER);
	uint32_t on = carrierDuty();
	uint32_t t0 = micros();
	uint8_t last = 0;
	for (uint8_t i = 0; i < n; i++) {
		if (bits[i] != last) {			// nur bei Änderung umschalten
			ledcWrite(IR_LEDC_CHANNEL, bits[i] ? on : 0);
			last = bits[i];
		}
		// Bis zum Ende dieses Bits warten. Gerechnet ab t0, damit sich kleine Verzögerungen nicht aufaddieren.
		// "micros() - t0" stimmt auch, wenn micros() zwischendurch überläuft (Rechnen mit vorzeichenlosen Zahlen).
		while ((uint32_t)(micros() - t0) < (uint32_t)(i + 1) * IR_BIT_US) { }
	}
	ledcWrite(IR_LEDC_CHANNEL, 0);		// Träger hart aus
	frameCount++;

	Serial.printf("[%lu] %s  | %u Byte:", (unsigned long)frameCount, c.name, nBytes);
	for (uint8_t i = 0; i < nBytes; i++) Serial.printf(" %02X", bytes[i]);
	Serial.printf("  | %u Bit, %.1f ms, Duty %u %%\n", n, n * IR_BIT_US / 1000.0f, DUTY_STEPS[dutyIdx]);
}

// Selbsttest beim Start: das Beispiel aus der Quelle (rgb(0, 252, 192)) muss 80 5A 21 26 21 5A ergeben.
// Stimmt das, sind Kodiertabelle und Prüfsumme richtig abgetippt.
static void selfTest() {
	PixCmd c = {"Selbsttest", false, false, 0, 252, 192, T0, T0, T0, C100};
	const uint8_t expect[6] = {0x80, 0x5A, 0x21, 0x26, 0x21, 0x5A};
	uint8_t bytes[9];
	buildFrame(c, bytes);
	bool ok = memcmp(bytes, expect, 6) == 0;	// memcmp = Speicher vergleichen, 0 = gleich
	Serial.printf("Selbsttest Kodierung: %s (%02X %02X %02X %02X %02X %02X)\n", ok ? "OK" : "FEHLER",
		bytes[0], bytes[1], bytes[2], bytes[3], bytes[4], bytes[5]);
}

// Alles in den sicheren Ruhezustand: Schleife aus, Träger aus, DATA Low, Kanal 2 stromlos, Strip aus.
static void allOff() {
	loopRunning = false;
	setDataMode(DATA_LOW);
	digitalWrite(CH2_POWER_PIN, LOW);
	ch2Power = false;
	stripWhite = false;
	showStrip(CRGB::Black);
}

static void printHelp() {
	Serial.println();
	Serial.println("==== PixMob-IR Testprogramm (Kanal 2 = GPIO 2) ====");
	Serial.println(" 0  ALLES AUS (Kanal 2 stromlos, DATA Low, Schleife stopp)");
	Serial.println(" 1  Strom Kanal 2 EIN (Platine bekommt 5 V, DATA bleibt Low)");
	Serial.println(" 2  DATA dauerhaft HIGH an/aus (Sicherheitstest: IR-LEDs duerfen NICHT leuchten)");
	Serial.println(" 3  Traeger-Stoss 300 ms (Handykamera: lila Leuchten)");
	Serial.println(" 4  Testschleife starten/stoppen (Befehle alle 1,5 s)");
	Serial.println(" c  Zufalls-Schleife starten/stoppen (nur Magenta 50 % + Gelb 16 %, abwechselnd)");
	Serial.println(" 5  einen Befehl senden (der naechste aus der Liste)");
	Serial.println(" r  Do Reset senden (Baender aus)");
	Serial.println(" d  Tastverhaeltnis weiterschalten (50 / 25 / 10 %)");
	Serial.println(" w  Strip Kanal 1 voll weiss an/aus (Last fuer Messung T3)");
	Serial.println(" ?  diese Hilfe + Zustand");
	Serial.printf("Zustand: Kanal 2 %s | DATA %s | Schleife %s | Duty %u %% | Strip %s | %lu Rahmen gesendet\n",
		ch2Power ? "EIN" : "aus",
		dataMode == DATA_HIGH ? "HIGH" : (dataMode == DATA_CARRIER ? "Traeger" : "Low"),
		loopRunning ? (chanceOnly ? "laeuft (nur Zufall)" : "laeuft") : "aus", DUTY_STEPS[dutyIdx], stripWhite ? "weiss" : "Farbanzeige",
		(unsigned long)frameCount);
	Serial.println();
}

// Befehle, die etwas senden, nur mit Strom auf Kanal 2 (sonst sieht man nichts und wundert sich).
static bool needPower() {
	if (ch2Power) return true;
	Serial.println("Kanal 2 ist stromlos - erst \"1\" druecken.");
	return false;
}

// ---------------------------------------------------------------- setup / loop

void setup() {
	// Zuerst die Pins in den sicheren Zustand: IR-Pin Low, Kanal 2 stromlos. Kanal 1 (Strip) bekommt Strom.
	pinMode(IR_PIN, OUTPUT);
	digitalWrite(IR_PIN, LOW);
	pinMode(CH2_POWER_PIN, OUTPUT);
	digitalWrite(CH2_POWER_PIN, LOW);
	pinMode(CH1_POWER_PIN, OUTPUT);
	digitalWrite(CH1_POWER_PIN, HIGH);

	// LEDC vorbereiten: Kanal mit 38 kHz und 8 Bit Auflösung. Der Pin wird erst bei Bedarf angehängt.
	ledcSetup(IR_LEDC_CHANNEL, IR_CARRIER_HZ, IR_LEDC_BITS);

	// Nur Kanal 1 an FastLED. Kanal 2 bewusst NICHT, sonst würde FastLED dort LED-Daten ausgeben.
	FastLED.addLeds<NEOPIXEL, DATA_PIN_1>(stripLeds, anz_LEDs).setCorrection(LED_COLOR_CORRECTION);
	showStrip(CRGB::Black);

	Serial.begin(115200);
	delay(1500);						// USB-Serial braucht nach dem Start einen Moment (reines Testprogramm)

	// Grund des letzten Neustarts ausgeben. Wichtig für die Fehlersuche: "BROWNOUT" heißt, die 3,3 V des
	// Chips sind eingebrochen - meist weil die IR-LEDs (bis 0,34 A in 38-kHz-Pulsen) die 5 V herunterziehen.
	// "PANIC"/"WATCHDOG" wäre ein Programmfehler, "POWERON"/"USB"/"EXT" ein normaler Start bzw. Reset-Taste.
	const char* why = "unbekannt";
	switch (esp_reset_reason()) {
	case ESP_RST_POWERON:	why = "POWERON (Einschalten)"; break;
	case ESP_RST_EXT:		why = "EXT (Reset-Pin)"; break;
	case ESP_RST_SW:		why = "SW (Software-Neustart)"; break;
	case ESP_RST_PANIC:		why = "PANIC (Absturz!)"; break;
	case ESP_RST_INT_WDT:
	case ESP_RST_TASK_WDT:
	case ESP_RST_WDT:		why = "WATCHDOG (Programm haengt!)"; break;
	case ESP_RST_BROWNOUT:	why = "BROWNOUT (Spannung eingebrochen!)"; break;
	default:				why = "sonstiger (z. B. Reset ueber USB beim Flashen)"; break;
	}
	Serial.printf("\nNeustart-Grund: %s\n", why);
	selfTest();
	printHelp();
}

void loop() {
	// Tastendruck aus dem Serial Monitor auswerten (ein Zeichen = ein Befehl; Enter/Leerzeichen werden ignoriert).
	while (Serial.available()) {
		char ch = Serial.read();
		switch (ch) {
		case '0':
			allOff();
			Serial.println("ALLES AUS.");
			break;
		case '1':
			digitalWrite(CH2_POWER_PIN, HIGH);
			ch2Power = true;
			Serial.println("Kanal 2: Strom EIN, DATA Low. IR-LEDs muessen dunkel bleiben (Handykamera).");
			break;
		case '2':
			loopRunning = false;
			if (dataMode == DATA_HIGH) {
				setDataMode(DATA_LOW);
				Serial.println("DATA wieder Low.");
			} else {
				setDataMode(DATA_HIGH);
				Serial.println("DATA dauerhaft HIGH. IR-LEDs duerfen NICHT leuchten. Jetzt DATA an J1 messen (ca. 4,9 V).");
			}
			break;
		case '3':
			if (!needPower()) break;
			loopRunning = false;
			setDataMode(DATA_CARRIER);
			ledcWrite(IR_LEDC_CHANNEL, carrierDuty());
			delay(BURST_MS);
			ledcWrite(IR_LEDC_CHANNEL, 0);
			Serial.printf("Traeger-Stoss %u ms mit %u %% gesendet.\n", BURST_MS, DUTY_STEPS[dutyIdx]);
			break;
		case '4':
			if (!needPower()) break;
			// Läuft gerade die Zufalls-Schleife, schaltet "4" auf die volle Liste um statt zu stoppen.
			loopRunning = chanceOnly ? true : !loopRunning;
			chanceOnly = false;
			lastSendMs = millis() - LOOP_PAUSE_MS;	// sofort mit dem ersten Befehl beginnen
			Serial.println(loopRunning ? "Testschleife laeuft." : "Testschleife gestoppt.");
			break;
		case 'c':
			if (!needPower()) break;
			// Wie "4", nur mit CHANCE_IDX[]. Läuft gerade die volle Liste, wird auf die Zufalls-Schleife umgeschaltet.
			loopRunning = chanceOnly ? !loopRunning : true;
			chanceOnly = loopRunning;
			lastSendMs = millis() - LOOP_PAUSE_MS;
			Serial.println(loopRunning ? "Zufalls-Schleife laeuft (Magenta 50 % / Gelb 16 %)." : "Zufalls-Schleife gestoppt.");
			break;
		case '5':
			if (!needPower()) break;
			sendCmd(LOOP_CMDS[loopIdx]);
			loopIdx = (loopIdx + 1) % LOOP_COUNT;
			break;
		case 'r':
			if (!needPower()) break;
			sendCmd(LOOP_CMDS[LOOP_COUNT - 1]);	// letzter Eintrag der Liste = Do Reset
			break;
		case 'd':
			dutyIdx = (dutyIdx + 1) % sizeof(DUTY_STEPS);
			Serial.printf("Tastverhaeltnis jetzt %u %%.\n", DUTY_STEPS[dutyIdx]);
			break;
		case 'w':
			stripWhite = !stripWhite;
			showStrip(CRGB::Black);
			Serial.println(stripWhite ? "Strip Kanal 1 voll weiss." : "Strip Kanal 1 wieder Farbanzeige.");
			break;
		case '?':
			printHelp();
			break;
		default:
			break;
		}
	}

	// Testschleife: alle LOOP_PAUSE_MS den nächsten Befehl der Liste senden.
	if (loopRunning && millis() - lastSendMs >= LOOP_PAUSE_MS) {
		lastSendMs = millis();
		if (chanceOnly) {						// Zufalls-Schleife "c": nur die Chance-Befehle
			sendCmd(LOOP_CMDS[CHANCE_IDX[chanceIdx]]);
			chanceIdx = (chanceIdx + 1) % CHANCE_COUNT;
		} else {								// Testschleife "4": die ganze Liste
			sendCmd(LOOP_CMDS[loopIdx]);
			loopIdx = (loopIdx + 1) % LOOP_COUNT;
		}
	}
}

#endif // PIXMOB_TEST
