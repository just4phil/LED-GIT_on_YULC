// pixmobRx.cpp - eigenständiges Testprogramm: PixMob-Empfänger mit Teensy 4.0 + TSOP38238 + WS2812
//
// Was: Ein selbstgebautes "Armband". Es liest die IR-Befehle mit, die unsere Lampe (LAMPE2) an die PixMob-Bänder des
//      Publikums sendet, zeigt sie im Serial Monitor an und spielt sie wie ein echtes Band auf einer WS2812-LED ab:
//      würfeln (chance), einblenden (attack), halten (sustain), ausblenden (release); "Do Reset" schaltet aus.
//      So lässt sich prüfen, was wirklich in der Luft ist - ohne echte Bänder und mit Klartext statt Farbe.
//
// Warum eigene Datei: Dieses Programm hat ein eigenes setup() + loop() und ersetzt main.cpp. Es wird nur in der
//      PlatformIO-Umgebung "pixmobrx" übersetzt (platformio.ini: build_src_filter nimmt dort nur diese Datei und
//      pixmobFrame.cpp auf). In allen anderen Umgebungen ist PIXMOB_RX nicht gesetzt, dann ist diese Datei leer.
//      Auch der PC-Simulator lässt sie weg (tools/build_sim.py, SRC_EXCLUDE).
//
// Aufspielen: pio run -e pixmobrx -t upload          (Teensy 4.0 per USB; der Teensy Loader startet von selbst)
//             pio device monitor -e pixmobrx         (Tasten: r = Rohdaten, z = Zufall an/aus, ? = Zähler)
//
// Schaltung (docs/PixMob-Band.html, Kap. 7):
//   TSOP38238  VS  -> 1 kΩ -> 3,3 V des Teensy, 10 µF von VS nach GND (Filter wie im echten Band: R1/C2)
//              GND -> GND
//              OUT -> Pin 2 (RX_PIN)            ACHTUNG: TSOP nur an 3,3 V, die Teensy-Pins vertragen keine 5 V
//   WS2812     5V  -> VIN (5 V vom USB), GND -> GND, DIN -> 330 Ω -> Pin 6 (LED_PIN)
//
// Wie ein Rahmen ankommt (Protokoll: src/pixmobFrame.h):
//   Der Sender schaltet je Bit 700 µs lang den 38-kHz-Träger ein (Bit 1) oder aus (Bit 0). Der TSOP entfernt den
//   Träger und gibt den Pegel aus, aber umgedreht: Low = Träger da = Bit 1, High = nichts = Bit 0.
//   Eine Interrupt-Routine merkt sich zu jeder Flanke (Pegelwechsel) die Zeit in µs. loop() rechnet daraus die
//   Länge jedes Pulses (Low) und jeder Pause (High) und teilt sie durch 700 µs: so viele Einsen bzw. Nullen.
//   Gerundet wird auf ganze Bits, weil der TSOP jeden Puls um bis zu ±160 µs verzerrt (Datenblatt).
//   Kommt länger als FRAME_END_US nichts mehr, ist der Rahmen fertig (im Rahmen gibt es höchstens 4 Nullen am
//   Stück = 2,8 ms, zwischen zwei Rahmen lässt die Lampe 15 ms Pause, PIXMOB_GAP_MS). Dann liest pixmobDecode()
//   - dieselbe Funktion, mit der der PC-Simulator seine Bänder spielt - die Bits zurück und prüft die Prüfsumme.

#ifdef PIXMOB_RX

#include <Arduino.h>
#include <FastLED.h>
#include "pixmobFrame.h"	// PixmobBits, PixmobDecoded, pixmobDecode(), PIXMOB_BIT_US

// ---------------------------------------------------------------- Pins und Einstellungen

#define RX_PIN			2		// TSOP-Ausgang (OUT)
#define LED_PIN			6		// Datenleitung der WS2812
#define NUM_LEDS		1		// Anzahl WS2812. Mehr geht (bis ~8 am USB), aber FastLED.show() sperrt die Interrupts
								// ~30 µs je LED - Flanken in dieser Zeit bekommen eine verspätete Zeit. Deshalb wird
								// während eines Rahmens nie gezeichnet (siehe loop()).
#define LED_BRIGHTNESS	80		// globale Helligkeit 0..255 (schont den USB-Strom und die Augen)
#define STATUS_LED		13		// Board-LED des Teensy: blinkt kurz bei jedem gültigen Rahmen
#define STATUS_BLINK_MS	40		// so lange leuchtet sie

#define FRAME_END_US	5000	// so lange Ruhe (High) = Rahmen zu Ende (µs)
#define MIN_PULSE_US	250		// kürzere Pulse/Pausen sind Störungen (ein Bit ist 700 µs, der TSOP verzerrt ±160 µs)
#define MAX_RUN_BITS	8		// mehr gleiche Bits am Stück kommen in einem gültigen Rahmen nie vor -> Störung
#define EDGE_QUEUE		256		// Platz für so viele Flanken zwischen ISR und loop() (ein Rahmen hat höchstens ~72)
#define FRAME_DRAW_MS	5		// alle 5 ms die LED neu berechnen (200 Bilder/s, reicht für weiche Blenden)

// ---------------------------------------------------------------- Flanken-Warteschlange (ISR -> loop)
// Die ISR schreibt vorne (edgeHead), loop() liest hinten (edgeTail). "volatile" sagt dem Compiler, dass sich der Wert
// jederzeit durch den Interrupt ändern kann - er muss ihn jedes Mal frisch aus dem Speicher lesen.

static volatile uint32_t edgeTime[EDGE_QUEUE];	// Zeitpunkt der Flanke in µs (micros())
static volatile uint8_t edgeLevel[EDGE_QUEUE];	// Pegel NACH der Flanke: LOW = Träger beginnt, HIGH = Träger endet
static volatile uint16_t edgeHead = 0;
static uint16_t edgeTail = 0;
static volatile uint32_t edgesLost = 0;			// Flanken, die wegen voller Schlange verloren gingen

// Läuft bei jeder Flanke an RX_PIN (attachInterrupt(..., CHANGE)). So kurz wie möglich: nur Zeit + Pegel merken.
static void onEdge() {
	uint16_t next = (uint16_t)((edgeHead + 1) % EDGE_QUEUE);	// "%": Rest der Division -> nach dem Ende wieder bei 0
	if (next == edgeTail) { edgesLost++; return; }				// Schlange voll: Flanke verwerfen, zählen
	edgeTime[edgeHead] = micros();
	edgeLevel[edgeHead] = (uint8_t)digitalRead(RX_PIN);
	edgeHead = next;
}

// ---------------------------------------------------------------- Rahmen zusammensetzen

static PixmobBits frame;			// Bits des Rahmens, der gerade ankommt
static bool inFrame = false;		// true zwischen erster Flanke und Rahmenende
static bool frameBad = false;		// Störung erkannt (zu kurzer Puls, zu viele gleiche Bits, zu lang)
static uint32_t lastEdgeUs = 0;		// Zeit der letzten Flanke
static uint8_t lastLevel = HIGH;	// Pegel seit der letzten Flanke

// Rohdaten für die Ausgabe mit Taste r: Länge jedes Pulses/jeder Pause, positiv = Puls (Träger), negativ = Pause
static int32_t rawUs[2 * PIXMOB_MAX_BITS];
static uint8_t rawCount = 0;

// Zähler für Taste ?
static uint32_t framesOk = 0, framesBad = 0;

// Einstellungen per Taste
static bool showRaw = false;		// r: Rohdaten ausgeben
static bool useChance = true;		// z: Zufall würfeln wie ein echtes Band

// Eine Puls- oder Pausenlänge (µs) als n gleiche Bits anhängen. bit = 1 für Puls, 0 für Pause.
static void addRun(uint8_t bit, uint32_t us) {
	if (rawCount < sizeof(rawUs) / sizeof(rawUs[0])) rawUs[rawCount++] = bit ? (int32_t)us : -(int32_t)us;
	if (us < MIN_PULSE_US) { frameBad = true; return; }
	uint32_t n = (us + PIXMOB_BIT_US / 2) / PIXMOB_BIT_US;	// runden: "+ halbe Bitzeit" vor dem Teilen
	if (n == 0) n = 1;
	if (n > MAX_RUN_BITS) { frameBad = true; return; }
	for (uint32_t i = 0; i < n; i++) {
		if (frame.count >= PIXMOB_MAX_BITS) { frameBad = true; return; }	// länger als der längste Rahmen
		frame.bits[frame.count++] = bit;
	}
}

// Eine Flanke aus der Schlange verarbeiten.
static void handleEdge(uint32_t t, uint8_t level) {
	if (level == lastLevel) return;		// kein echter Wechsel (z. B. Prellen zwischen Interrupt und digitalRead)
	if (level == LOW) {					// Träger beginnt
		if (!inFrame) {					// erster Puls: neuer Rahmen (führende Nullen sendet die Lampe nicht)
			inFrame = true;
			frameBad = false;
			frame.count = 0;
			rawCount = 0;
		} else {
			addRun(0, t - lastEdgeUs);	// die Pause davor = Nullen
		}
	} else if (inFrame) {				// Träger endet: der Puls = Einsen
		addRun(1, t - lastEdgeUs);
	}
	lastLevel = level;
	lastEdgeUs = t;
}

// ---------------------------------------------------------------- das "Band": Farbe + Hüllkurve abspielen

static CRGB leds[NUM_LEDS];
static CRGB bandColor = CRGB::Black;	// Farbe des laufenden Befehls
static uint32_t bandStartMs = 0;		// wann er begonnen hat
static uint16_t bandAttack = 0, bandSustain = 0, bandRelease = 0;	// Hüllkurve in ms
static bool bandActive = false;
static uint32_t statusOffMs = 0;		// wann die Board-LED wieder ausgeht

// Helligkeit 0..255 der Hüllkurve zum Zeitpunkt now. Einblenden linear, halten, linear ausblenden.
static uint8_t envelope(uint32_t now) {
	uint32_t t = now - bandStartMs;		// ms seit Befehlsbeginn (vorzeichenlos: auch über den millis()-Überlauf richtig)
	if (t < bandAttack) return (uint8_t)(t * 255 / bandAttack);
	t -= bandAttack;
	if (t < bandSustain) return 255;
	t -= bandSustain;
	if (t < bandRelease) return (uint8_t)(255 - t * 255 / bandRelease);
	bandActive = false;					// Hüllkurve vorbei: Band ist wieder dunkel
	return 0;
}

// LED zeichnen. Nur außerhalb eines Rahmens aufrufen (FastLED.show() sperrt kurz die Interrupts).
static void drawBand() {
	CRGB c = CRGB::Black;
	if (bandActive) {
		c = bandColor;
		c.nscale8_video(envelope(millis()));	// Farbe mit der Hüllkurve abdunkeln ("_video": bleibt nie ganz aus, solange > 0)
	}
	fill_solid(leds, NUM_LEDS, c);
	FastLED.show();
}

// ---------------------------------------------------------------- fertigen Rahmen auswerten

static void finishFrame() {
	inFrame = false;
	if (showRaw) {
		Serial.print("roh (µs, + Puls / - Pause):");
		for (uint8_t i = 0; i < rawCount; i++) { Serial.print(' '); Serial.print(rawUs[i]); }
		Serial.println();
	}
	// Bits als Text, z. B. "1000101..." - hilft beim Vergleich mit dem Sender
	char bitText[PIXMOB_MAX_BITS + 1];
	for (uint8_t i = 0; i < frame.count; i++) bitText[i] = frame.bits[i] ? '1' : '0';
	bitText[frame.count] = 0;

	PixmobDecoded d;
	if (frameBad || !pixmobDecode(frame, d)) {
		framesBad++;
		// Einzelne Störpulse (Leuchtstoffröhre, Sonne, TV-Fernbedienung) nur zählen, nicht ausgeben - außer mit Taste r.
		// Der kürzeste echte Rahmen (6 Bytes) hat über 30 Bits.
		if (frame.count < 16 && !showRaw) return;
		Serial.printf("UNGUELTIG  %u Bits %s%s\n", (unsigned)frame.count, bitText, frameBad ? "  (Stoerung)" : "");
		return;
	}
	framesOk++;
	digitalWrite(STATUS_LED, HIGH);
	statusOffMs = millis() + STATUS_BLINK_MS;

	if (d.reset) {
		Serial.println("Do Reset  -> aus");
		bandActive = false;
		return;
	}
	// Würfeln wie ein Band: bei chance = 50 macht im Mittel jeder zweite Befehl mit. random(100) = 0..99.
	bool play = !useChance || random(100) < d.chance;
	Serial.printf("%s rgb(%3u,%3u,%3u)  attack %4u  sustain %4u  release %4u ms  chance %3u %%  -> %s\n",
				  d.shortCmd ? "kurz " : "Farbe", d.r, d.g, d.b, d.attackMs, d.sustainMs, d.releaseMs, d.chance,
				  play ? "spielt" : "gewuerfelt: nein");
	if (!play) return;
	bandColor = CRGB(d.r, d.g, d.b);
	bandAttack = d.attackMs;
	bandSustain = d.sustainMs;
	bandRelease = d.releaseMs;
	bandStartMs = millis();
	bandActive = true;
}

// ---------------------------------------------------------------- Tasten im Serial Monitor

static void printHelp() {
	Serial.println("PixMob-Empfaenger (Teensy 4.0 + TSOP38238). Tasten:");
	Serial.println("  r  Rohdaten an/aus (Puls- und Pausenlaengen in us)");
	Serial.println("  z  Zufall an/aus (aus = jeder Befehl spielt)");
	Serial.println("  ?  Zaehler und diese Hilfe");
}

static void handleKeys() {
	while (Serial.available()) {
		char ch = (char)Serial.read();
		if (ch == 'r') { showRaw = !showRaw; Serial.printf("Rohdaten %s\n", showRaw ? "an" : "aus"); }
		else if (ch == 'z') { useChance = !useChance; Serial.printf("Zufall %s\n", useChance ? "an" : "aus"); }
		else if (ch == '?') {
			printHelp();
			Serial.printf("gueltig %lu, ungueltig %lu, verlorene Flanken %lu, Rohdaten %s, Zufall %s\n",
						  (unsigned long)framesOk, (unsigned long)framesBad, (unsigned long)edgesLost,
						  showRaw ? "an" : "aus", useChance ? "an" : "aus");
		}
	}
}

// ---------------------------------------------------------------- setup / loop

void setup() {
	Serial.begin(115200);					// beim Teensy egal (USB), die Zahl stört aber nicht
	while (!Serial && millis() < 2000) {}	// bis zu 2 s auf den Serial Monitor warten, damit die Hilfe ankommt
	pinMode(STATUS_LED, OUTPUT);
	pinMode(RX_PIN, INPUT_PULLUP);			// TSOP-Ausgang hat selbst einen Pull-up; der interne schadet nicht
	FastLED.addLeds<WS2812B, LED_PIN, GRB>(leds, NUM_LEDS);
	FastLED.setBrightness(LED_BRIGHTNESS);
	drawBand();								// LED aus
	randomSeed(analogRead(A0) ^ micros());	// Zufall verschieden bei jedem Start (offener Analogeingang rauscht)
	lastLevel = (uint8_t)digitalRead(RX_PIN);
	attachInterrupt(digitalPinToInterrupt(RX_PIN), onEdge, CHANGE);	// CHANGE = steigende und fallende Flanke
	printHelp();
}

void loop() {
	// 1. Alle neuen Flanken abarbeiten. edgeHead kurz in eine lokale Variable, weil die ISR ihn jederzeit ändert.
	uint16_t head = edgeHead;
	while (edgeTail != head) {
		handleEdge(edgeTime[edgeTail], edgeLevel[edgeTail]);
		edgeTail = (uint16_t)((edgeTail + 1) % EDGE_QUEUE);
	}

	// 2. Rahmenende: Leitung ruht (High) und seit FRAME_END_US kam keine Flanke mehr.
	//    noInterrupts()/interrupts(): lastEdgeUs mit einer gerade eintreffenden Flanke nicht verwechseln.
	if (inFrame && lastLevel == HIGH) {
		noInterrupts();
		bool idle = (edgeHead == edgeTail) && (micros() - lastEdgeUs > FRAME_END_US);
		interrupts();
		if (idle) finishFrame();
	}

	// 3. LED zeichnen - aber nie während ein Rahmen ankommt (siehe NUM_LEDS) und nie, während gerade Träger da ist.
	static uint32_t lastDrawMs = 0;
	if (!inFrame && digitalRead(RX_PIN) == HIGH && millis() - lastDrawMs >= FRAME_DRAW_MS) {
		lastDrawMs = millis();
		drawBand();
	}

	// 4. Board-LED nach dem kurzen Blinken wieder aus ("(int32_t)(a - b) >= 0" vergleicht auch über den Überlauf richtig)
	if (statusOffMs && (int32_t)(millis() - statusOffMs) >= 0) { digitalWrite(STATUS_LED, LOW); statusOffMs = 0; }

	handleKeys();
}

#endif	// PIXMOB_RX
