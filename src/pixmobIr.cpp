//=====================================================================
// pixmobIr.cpp - IR-Sender für PixMob-Armbänder (Hardware-Seite)
//=====================================================================
// Beschreibung: pixmobIr.h. Hardware und Sicherheit der Platine: docs/PixMob-IR-Sender.html.
// Nur übersetzt auf Lampen mit HAS_PIXMOB_IR (definitions.h) und nicht im PC-Simulator - sonst ist die Datei leer.
//
// Ablauf eines Befehls:
//   pixmobIr_send() (Hauptschleife) legt die Bitfolge in die Warteschlange irQueue[] und schiebt qHead weiter.
//   bitTimerISR() (alle 700 µs, Interrupt) holt sich den ältesten Eintrag (qTail), gibt Bit für Bit aus und
//   gibt den Platz danach frei (qTail weiter). Nach jedem Rahmen wartet sie PIXMOB_GAP_MS, bevor der nächste kommt.
// Warteschlange mit zwei Zeigern: nur die Hauptschleife schreibt qHead, nur der Interrupt schreibt qTail - so
// kommen sich beide nicht in die Quere ("ein Schreiber, ein Leser", ohne Sperre).

#include "definitions.h"

#if defined(HAS_PIXMOB_IR) && !defined(SIMULATOR)

#include <Arduino.h>
#include "pixmobIr.h"
#include "esp_rom_gpio.h"			// esp_rom_gpio_connect_out_signal(): Pin an ein Hardware-Signal hängen (ROM, im Interrupt erlaubt)
#include "soc/gpio_sig_map.h"		// Nummern der Signale: LEDC_LS_SIG_OUT0_IDX (PWM-Kanal 0), SIG_GPIO_OUT_IDX (normaler Ausgang)

#define IR_LEDC_CHANNEL		0		// LEDC-Kanal 0..7 (FastLED benutzt LEDC nicht, also frei)
#define IR_LEDC_BITS		8		// Auflösung des Tastverhältnisses: 8 Bit = Werte 0..255
#define IR_CARRIER_HZ		38000	// Trägerfrequenz der PixMob-Empfänger
#define IR_TIMER_NUM		1		// Hardware-Timer 1 (Timer 0 = 2-ms-Takt der Show, TimerFunctions.cpp)

// Pause nach einem Rahmen in Bitzeiten (aufgerundet): so viele Timer-Takte bleibt der Pin danach mindestens Low
#define GAP_TICKS	((PIXMOB_GAP_MS * 1000 + PIXMOB_BIT_US - 1) / PIXMOB_BIT_US)

static hw_timer_t* bitTimer = nullptr;

static PixmobBits irQueue[PIXMOB_QUEUE];	// Warteschlange (Ringpuffer)
static volatile uint8_t qHead = 0;	// nächster freier Platz - schreibt nur die Hauptschleife
static volatile uint8_t qTail = 0;	// ältester belegter Platz - schreibt nur der Interrupt; qHead == qTail = leer

static volatile int16_t bitPos = -1;		// Stelle im laufenden Rahmen, -1 = kein Rahmen in Arbeit
static volatile uint16_t gapLeft = 0;		// noch so viele Takte Pause bis zum nächsten Rahmen
static volatile bool carrierOn = false;		// hängt der Träger gerade am Pin?
static volatile uint32_t switchCount = 0;	// zählt jedes Umschalten (für den Wächter in pixmobIr_loop)

static volatile uint32_t framesSent = 0;	// fertig gesendete Rahmen seit dem Start (Diagnose)
static volatile uint32_t isrTicks = 0;		// Aufrufe der Interrupt-Routine (Diagnose)

static portMUX_TYPE irMux = portMUX_INITIALIZER_UNLOCKED;	// Sperre für den Wächter (siehe pixmobIr_loop)

// Pin an den Träger hängen (true) oder auf den normalen Ausgang mit Pegel Low (false). Nur bei Änderung.
// IRAM_ATTR = die Funktion liegt im schnellen internen RAM (für Interrupt-Routinen üblich).
static void IRAM_ATTR setCarrier(bool on) {
	if (on == carrierOn) return;
	esp_rom_gpio_connect_out_signal(PIXMOB_IR_PIN, on ? (LEDC_LS_SIG_OUT0_IDX + IR_LEDC_CHANNEL) : SIG_GPIO_OUT_IDX, false, false);
	carrierOn = on;
	switchCount++;
}

// Interrupt-Routine des Bit-Timers, alle PIXMOB_BIT_US Mikrosekunden. Jeder Aufruf = Beginn einer neuen Bitzeit.
static void IRAM_ATTR bitTimerISR() {
	isrTicks = isrTicks + 1;
	if (bitPos >= 0) {							// ein Rahmen läuft
		const PixmobBits& f = irQueue[qTail];
		if (bitPos < f.count) {
			setCarrier(f.bits[bitPos] != 0);	// dieses Bit: Träger an (1) oder aus (0)
			bitPos = bitPos + 1;
			return;
		}
		setCarrier(false);						// Rahmen fertig: Träger hart aus
		framesSent = framesSent + 1;
		bitPos = -1;
		qTail = (qTail + 1) % PIXMOB_QUEUE;		// Platz freigeben
		gapLeft = GAP_TICKS;
		return;
	}
	if (gapLeft) { gapLeft = gapLeft - 1; return; }	// Pause zwischen zwei Rahmen
	if (qTail != qHead) {						// nächster Rahmen wartet: erstes Bit sofort ausgeben
		bitPos = 0;
		setCarrier(irQueue[qTail].bits[0] != 0);
		bitPos = 1;
	}
}

void pixmobIr_begin() {
	// Sicherer Ausgangszustand: Pin als normaler Ausgang auf Low (die Platine sendet dann nicht)
	pinMode(PIXMOB_IR_PIN, OUTPUT);
	digitalWrite(PIXMOB_IR_PIN, LOW);
	carrierOn = false;

	// Träger: LEDC-Kanal mit 38 kHz, Tastverhältnis PIXMOB_IR_DUTY_PERCENT (50 % = volle Leistung, Kap. 5).
	// Der Kanal läuft ab jetzt dauernd; am Pin liegt er nur, solange setCarrier(true) ihn dort anhängt.
	// Achtung: ledcSetup() stellt nur den Takt ein - den Kanal selbst richtet erst ledcAttachPin() ein (bei
	// Tastverhältnis 0, der Pin bleibt also Low). Gleich danach hängt setCarrier-Logik den Pin wieder an den normalen
	// Ausgang (Low); der Kanal läuft weiter und wird je Bit über die GPIO-Matrix angeklemmt.
	ledcSetup(IR_LEDC_CHANNEL, IR_CARRIER_HZ, IR_LEDC_BITS);
	ledcWrite(IR_LEDC_CHANNEL, 0);
	ledcAttachPin(PIXMOB_IR_PIN, IR_LEDC_CHANNEL);
	esp_rom_gpio_connect_out_signal(PIXMOB_IR_PIN, SIG_GPIO_OUT_IDX, false, false);	// Pin wieder normaler Ausgang ...
	digitalWrite(PIXMOB_IR_PIN, LOW);												// ... mit Pegel Low
	carrierOn = false;
	ledcWrite(IR_LEDC_CHANNEL, (uint32_t)PIXMOB_IR_DUTY_PERCENT * (1 << IR_LEDC_BITS) / 100);

	// Bit-Timer: Grundtakt 80 MHz / 80 = 1 MHz (zählt in Mikrosekunden), Alarm alle PIXMOB_BIT_US, Dauerlauf.
	// Er läuft immer; ohne Rahmen kehrt die Interrupt-Routine sofort zurück (rund 1400 kurze Aufrufe je Sekunde).
	bitTimer = timerBegin(IR_TIMER_NUM, 80, true);
	timerAttachInterrupt(bitTimer, &bitTimerISR, false);
	timerAlarmWrite(bitTimer, PIXMOB_BIT_US, true);
	timerAlarmEnable(bitTimer);
}

bool pixmobIr_send(const PixmobBits& bits) {
	if (bits.count == 0) return false;
	uint8_t next = (qHead + 1) % PIXMOB_QUEUE;
	if (next == qTail) return false;			// voll (ein Platz bleibt immer frei, sonst wäre voll = leer)
	irQueue[qHead] = bits;							// erst die Daten ablegen ...
	qHead = next;								// ... dann freigeben: ab hier darf der Interrupt den Platz lesen
	return true;
}

bool pixmobIr_busy() {
	return bitPos >= 0 || qTail != qHead;
}

void pixmobIr_loop() {
	#ifdef debug_pixmob
		// Diagnose über den Serial Monitor (115200): "p" = Testbefehl rot (9 Byte, 960 ms ausblenden), "s" = kurzer
		// Befehl grün (6 Byte), "r" = Do Reset, "?" = Zähler. Jeder fertig gesendete Rahmen wird gemeldet.
		static uint32_t reported = 0;
		if (framesSent != reported) {
			reported = framesSent;
			Serial.printf("PixMob: %lu Rahmen gesendet\n", (unsigned long)reported);
		}
		while (Serial.available()) {
			char ch = Serial.read();
			uint8_t bytes[PIXMOB_MAX_BYTES];
			uint8_t n = 0;
			if (ch == 'p') n = pixmobBuildColor(255, 0, 0, PIX_T0, PIX_T192, PIX_T960, PIX_C100, bytes);
			else if (ch == 's') n = pixmobBuildShort(0, 255, 0, bytes);
			else if (ch == 'r') n = pixmobBuildReset(bytes);
			if (ch == '?') Serial.printf("PixMob: Schlange %u/%u, Rahmen %lu, Traeger %s, Timer-Aufrufe %lu, Bit %d, Umschaltungen %lu, Pause %u\n", (unsigned)qHead, (unsigned)qTail,
											  (unsigned long)framesSent, carrierOn ? "an" : "aus", (unsigned long)isrTicks, (int)bitPos, (unsigned long)switchCount, (unsigned)gapLeft);
			if (n) {
				PixmobBits bits;
				pixmobToBits(bytes, n, bits);
				Serial.printf("PixMob: Testbefehl '%c' (%u Bit) %s\n", ch, bits.count, pixmobIr_send(bits) ? "in der Schlange" : "verworfen");
			}
		}
	#endif

	static bool watching = false;		// Träger beim letzten Blick an?
	static uint32_t seenCount = 0;		// switchCount, als der Träger zuletzt beim Umschalten gesehen wurde
	static uint32_t seenSince = 0;		// millis() dazu
	if (!carrierOn) { watching = false; return; }
	if (!watching || switchCount != seenCount) {	// der Träger schaltet noch -> alles normal, Uhr neu stellen
		watching = true;
		seenCount = switchCount;
		seenSince = millis();
		return;
	}
	if (millis() - seenSince < PIXMOB_CARRIER_MAX_MS) return;
	// Träger hängt seit PIXMOB_CARRIER_MAX_MS ohne Umschalten am Pin: abschalten und die Schlange leeren.
	// portENTER_CRITICAL sperrt solange den Interrupt aus, damit er nicht mittendrin weiterschaltet.
	portENTER_CRITICAL(&irMux);
	setCarrier(false);
	bitPos = -1;
	gapLeft = GAP_TICKS;
	qTail = qHead;
	portEXIT_CRITICAL(&irMux);
	watching = false;
	Serial.println("PixMob: Traeger hing - zwangsweise abgeschaltet");
}

#endif // HAS_PIXMOB_IR && !SIMULATOR
