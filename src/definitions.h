#pragma once
#include <FastLED_NeoMatrix.h>

/**
 * @file definitions.h
 * @brief Alle Einstellungen des Projekts an einer Stelle
 *
 * Dieselbe Firmware läuft auf allen Geräten. Diese Datei legt beim Übersetzen ("Kompilieren") fest, für
 * WELCHES Gerät gebaut wird und was dieses Gerät hat: Anschlüsse (Pins), Zahl der LEDs, Marker, Funkrolle.
 *
 * So liest man die Datei:
 *   #define NAME          legt einen Schalter um ("NAME ist gesetzt") - ohne Wert
 *   #define NAME 42       gibt einem Namen einen festen Wert; der Compiler ersetzt überall NAME durch 42
 *   //#define NAME        auskommentiert = nicht gesetzt
 *   #ifdef NAME ... #endif        der Teil dazwischen wird nur übersetzt, wenn NAME gesetzt ist
 *   #if defined(A) ... #elif defined(B) ... #else ... #endif   Auswahl aus mehreren Fällen
 * Das alles passiert VOR dem eigentlichen Übersetzen; im fertigen Programm kostet es weder Zeit noch Speicher.
 *
 * Aufbau der Datei:
 *   1. Gerät wählen (genau eines)
 *   2. je Gerät: was es kann (Features)
 *   3. je Gerät: Name, Platz auf der Bühne, Bauart
 *   4. Debug-Schalter
 *   5. Pins und Grundhelligkeit
 *   6. Größe der Matrix, Zahl der LEDs
 *   7. Bluetooth-Kennungen und -Adressen
 *   8. LED-Nummern der Bünde (Marker) je Instrument, Geometrie der Gitarre
 *   9. Einstellungen der LED-Ausgabe
 *
 * Geräte:
 *   ANDRESGIT     Gitarre: bekommt MIDI, ist der Bluetooth-Sender ("Proxy") für alle anderen
 *   RINASBASS     Bass: Bluetooth-Empfänger ("Client")
 *   LAMPE1/2      Lampen links und rechts: Bluetooth-Empfänger
 *   SCROLLMATRIX  LED-Fläche an den Drums (54 x 10): Bluetooth-Empfänger
 *   GITBOARD      altes Board mit Teensy 4.0 (wird nicht mehr gebaut)
 *
 * Features (werden vom Gerät gesetzt, nicht von Hand):
 *   HAS_MIDI_IN            MIDI-Eingang vorhanden (Funk-MIDI-Modul WIDI CORE)
 *   IS_MIDI_PROXY          gibt Song/Part per Bluetooth an die Clients weiter
 *   IS_SYNC_CLIENT         bekommt Song/Part per Funk vom Proxy (Funkweg: SYNC_VIA_ESPNOW / SYNC_VIA_BLE, siehe unten)
 *   HAS_ROTARY_ENCODER     Drehknopf zur Song-Wahl vorhanden
 *   HAS_LIPOVOLTAGE_CHECK  Akkuspannung wird überwacht
 *   NOMARKER               Gerät hat keine Bund-Marker (Lampen, Matrix)
 *   REMOTE_BRIGHTNESS      Helligkeit lässt sich vom Proxy aus ändern: Knopf an der Gitarre gedrückt halten +
 *                          drehen + loslassen (SYNC_BRIGHT, ledSync.h). Nur die Lampen - sie haben keinen eigenen Knopf.
 *   HAS_PIXMOB_IR          an Kanal 2 hängt die IR-Sendeplatine für die PixMob-Armbänder des Publikums statt eines
 *                          LED-Strips (pixmobIr.cpp, docs/PixMob-IR-Sender.html). Nur Lampen, die die Platine haben.
 */

//====== DEFINES ========================================================================
//
//--- HARDWARE ---> choose via pio menu!!
// USE_ESP32 //USE_TEENSY wird hier nicht ausgewählt, sondern ist in der ini hinterlegt!
//
//--- LED-DEVICE --- activate EXACTLY ONE of these options: -------
// Die Geräte-Envs in platformio.ini (andresgit, rinasbass, lampe1, lampe2, scrollmatrix)
// setzen das Gerät per -D Build-Flag. Nur das Env esp32-s3-devkitc-1 (und teensy40) nimmt
// die Auswahl hier:
#if !defined(ANDRESGIT) && !defined(RINASBASS) && !defined(LAMPE1) && !defined(LAMPE2) && !defined(SCROLLMATRIX) && !defined(GITBOARD)
#define ANDRESGIT		// YULC1 auf COM3 / seit 24.8.2026 COM8
//#define RINASBASS		// YULC2 auf COM9 / seit 24.8.2026 COM9
//#define LAMPE2		// YULC5 auf COM10
//#define LAMPE1		// YULC6 auf COM11
//#define SCROLLMATRIX 	// YULC4 auf COM12 - activate this for the klapp-Matrix
//#define GITBOARD 		// TEENSY auf COM8 (aber beim teensy nicht nötig)
#endif
//
//--- FEATURES => in den GERÄTEN UNTEN SETZEN!! -----------
//#define HAS_MIDI_IN			// akivieren, wenn ein WIDI CORE angeschlossen ist //wenn HAS_MIDI_IN aktiv ist, dann ist IS_SYNC_CLIENT ausgeschlossen!////
//	#define IS_MIDI_PROXY		// IS_MIDI_PROXY funktioniert nur i.V.m. HAS_MIDI_IN
//#define HAS_ROTARY_ENCODER	// aktivieren, wenn ein Rotary Encoder angeschlossen ist
//#define HAS_LIPOVOLTAGE_CHECK // auskommentieren, um lipo check abzuschalten // TODO: sollte aktiv sein!!

//---- start a special demo? --------
//#define START_WITH_FX_DEMO
//#define START_WITH_SCENE_DEMO
//#define START_WITH_PIPELINE_DEMO
//========================================================================================

//------ GERÄTE -------------
// Je Gerät: welche Features es hat. Diese Blöcke sind der Grund, warum man oben nur das Gerät wählen muss.
#ifdef RINASBASS	// Client
	#define BASS				// BASS - GIT -> dient der Umschaltung zwischen den spezifischen LED-Markern für git vs. Bass	
	#define BASSMARKER			// definiert die spezifischen LED-indizes für BASS bzw. GIT
	#define firstYulcPrototype 	// first one has different pins
	#define IS_SYNC_CLIENT		// bekommt Song/Part per Funk vom Proxy (geht nur, wenn HAS_MIDI_IN FALSE)
	#define HAS_ROTARY_ENCODER	// aktivieren, wenn ein Rotary Encoder angeschlossen ist, SONST LEUCHTEN NUR DIE MARKER!!
	#define HAS_LIPOVOLTAGE_CHECK // auskommentieren, um lipo check abzuschalten // TODO: sollte aktiv sein!!
#endif

#ifdef ANDRESGIT
	#define GIT					// BASS - GIT -> dient der Umschaltung zwischen den spezifischen LED-Markern für git vs. Bass
	#define GITMARKER_GIT1 		// definiert die spezifischen LED-indizes für BASS bzw. GIT
	#define HAS_MIDI_IN			// akivieren, wenn ein WIDI CORE angeschlossen ist //wenn HAS_MIDI_IN aktiv ist, dann ist IS_SYNC_CLIENT ausgeschlossen!////
	#define IS_MIDI_PROXY		// IS_MIDI_PROXY funktioniert nur i.V.m. HAS_MIDI_IN
	#define HAS_ROTARY_ENCODER	// aktivieren, wenn ein Rotary Encoder angeschlossen ist
	//#define HAS_LIPOVOLTAGE_CHECK // auskommentieren, um lipo check abzuschalten // TODO: sollte aktiv sein!!
#endif

#ifdef LAMPE1
	#define NOMARKER 
	#define IS_SYNC_CLIENT
	#define REMOTE_BRIGHTNESS	// Helligkeit per gedrückt gedrehtem Knopf an der Gitarre (SYNC_BRIGHT)
	// PixMob-IR: LAMPE1 hat die Platine noch nicht. Sobald sie dran ist (und beide Strips per Y-Kabel an Kanal 1
	// hängen), die nächste Zeile einschalten. Zeitschlitz 1 = sendet PIXMOB_SLOT_MS nach LAMPE2, damit sich die
	// beiden Sender in der Mitte des Publikums nicht überlagern (Kap. 4 der Anleitung).
	//#define HAS_PIXMOB_IR
	#define PIXMOB_SLOT		1
#endif

#ifdef LAMPE2
	#define NOMARKER 
	#define IS_SYNC_CLIENT
	#define REMOTE_BRIGHTNESS	// Helligkeit per gedrückt gedrehtem Knopf an der Gitarre (SYNC_BRIGHT)
	#define HAS_PIXMOB_IR		// IR-Sendeplatine an Kanal 2 (seit 10.12.2026, Inbetriebnahme mit pixmobTest.cpp bestanden)
	#define PIXMOB_SLOT		0	// Zeitschlitz 0 = sendet genau auf den Beat (LAMPE1 bekommt Schlitz 1)
#endif

#ifdef SCROLLMATRIX				// besser mit ESP32 wegen Strombedarf
	#define NOMARKER			// no LED markers on gitboard
	#define IS_SYNC_CLIENT		// bekommt Song/Part per Funk vom Proxy
	//#define HAS_MIDI_IN
	#define HAS_ROTARY_ENCODER	// aktivieren, wenn ein Rotary Encoder angeschlossen ist
	//#define HAS_LIPOVOLTAGE_CHECK // ist aber der alte check -> TODO: unterschied teensy vs. ESP32 checken
#endif

#ifdef GITBOARD				// aktuell auf dem TEENSY 4
	#define NOMARKER		// no LED markers on gitboard
	#define HAS_MIDI_IN		// with widi master
	#define HAS_LIPOVOLTAGE_CHECK // ist aber der alte check -> TODO: unterschied teensy vs. ESP32 checken
	//#define HAS_ROTARY_ENCODER
#endif
//---------------------------------------------------------------------------------------

//==== Funkweg für den LED-Sync =========================================================
// Über welchen Funk Proxy und Clients Song und Part austauschen - für ALLE Geräte gleich, denn alle müssen
// dieselbe "Sprache" sprechen (Überblick: syncTransport.h, docs/ESP-NOW-Plan.html):
//   SYNC_VIA_BLE     Bluetooth (BLE), eine Verbindung je Client (midiProxyBLEserver_nimBLE.cpp, BLE_client_nimBLE.cpp)
//   SYNC_VIA_ESPNOW  ESP-NOW-Broadcast ohne Verbindung (espNowSync.cpp)
// Standard ist ESP-NOW (Entscheidung 19.10.2026 nach der Messung in Issue #8: alle Geräte starten genauer
// gleichzeitig). BLE bleibt als Rückweg: mit dem Build-Flag -D SYNC_VIA_BLE entsteht die alte Bluetooth-Fassung
// (wird nach den ersten Auftritten mit ESP-NOW entfernt, Issue #17). Die Zeile dafür steht vorbereitet in
// platformio.ini unter [esp32_base] (";-D SYNC_VIA_BLE" einkommentieren), danach ALLE Geräte neu aufspielen -
// gemischt hören sich die Geräte nicht. Schritt für Schritt: docs/ESP-NOW-Plan.html, Abschnitt 6b.
#if !defined(SYNC_VIA_BLE) && !defined(SYNC_VIA_ESPNOW)
	#define SYNC_VIA_ESPNOW
#endif
#if defined(SYNC_VIA_BLE) && defined(SYNC_VIA_ESPNOW)
	#error "Nur EIN Funkweg: SYNC_VIA_BLE oder SYNC_VIA_ESPNOW"
#endif

// Einstellungen für ESP-NOW (espNowSync.cpp). Kanal und Wiederholungen müssen auf ALLEN Geräten gleich sein.
#define ESPNOW_CHANNEL			1		// WLAN-Kanal 1..13; bei viel fremdem WLAN am Auftrittsort z.B. 6 oder 11
#define ESPNOW_REPEAT_COUNT		3		// jede Nachricht an alle geht so oft hinaus (Original + 2 Kopien);
										// gemessen durch eine Wand: ohne Kopien ~5 % Verlust, mit 3 fast keiner
#define ESPNOW_REPEAT_MS		3		// Abstand der Kopien in ms
#define ESPNOW_HELLO_MS			1000	// so oft sendet der Proxy sein Lebenszeichen
#define ESPNOW_LINK_TIMEOUT_MS	3000	// so lange ohne Paket der Gegenseite gilt die Verbindung als weg (Warn-LEDs)
#define ESPNOW_EXPECTED_CLIENTS	4		// so viele Clients gibt es (Bass, Lampe 1, Lampe 2, Matrix) - OTA-Warten am Proxy
#define ESPNOW_REPLY_STAGGER_MS	2		// Antworten an den Proxy je Gerät so viel ms x Nummer des Geräte-Bits versetzt
#define ESPNOW_READ_TIMEOUT_MS	200		// Leseanfrage (Kurzklick am Client) ohne Antwort: nach so vielen ms einmal wiederholen
// Sicherheit: Clients nehmen NUR Pakete von dieser Funkadresse an - der WLAN-MAC der Gitarre ANDRESGIT (YULC1).
// Andere Absender gibt es nicht (Vorgabe des Users 19.10.2026); alles andere wird verworfen. Die MAC setzt die
// Funk-Hardware selbst in jedes Paket, sie steht nicht im Paketinhalt. Abgeleitet aus der Bluetooth-Adresse der
// Gitarre (48:ca:43:80:8b:95) minus 1, so wie bei Lampe 1 gemessen (WLAN 98:74, Bluetooth 98:75). Die Gitarre
// gibt ihre echte MAC beim Start auf Serial aus ("ESP-NOW: aktiv ... MAC ..."); bestätigt 19.10.2026 (alle Clients
// folgen). Bei einem Board-Tausch hier die neue MAC eintragen.
#define ESPNOW_PROXY_MAC		{0x48, 0xCA, 0x43, 0x80, 0x8B, 0x94}
//---------------------------------------------------------------------------------------

//==== Geräte-Identität für Szenen (scenes.cpp) =========================================
// Bühne von links nach rechts (Publikumssicht): Lampe1 - Bass - Drums/Matrix - Gitarre - Lampe2
// Jedes Gerät hat ein eigenes Bit (0x01 = Bit 0, 0x02 = Bit 1, 0x04 = Bit 2 ...). Dadurch lassen sich mehrere
// Geräte mit "|" zu einer "Maske" zusammenfassen: DEV_LAMPE1 | DEV_LAMPE2 heißt "beide Lampen".
// Effekte fragen dann mit isDev(maske), ob das eigene Gerät gemeint ist.
#define DEV_LAMPE1		0x01
#define DEV_BASS		0x02
#define DEV_DRUMS		0x04	// Scrollmatrix an den Drums
#define DEV_GIT			0x08
#define DEV_LAMPE2		0x10
#define DEV_GITBOARD	0x20
#define DEV_ALL			0x3F	// alle sechs Bits gesetzt = alle Geräte
#define STAGE_POSITIONS	5		// Anzahl Positionen auf der Bühne (0..4)

// Bauart des Geräts: bestimmt, wie Szenen und Übergänge auf ihm dargestellt werden
#define CLASS_GUITAR	1		// Kontur-Strip (guitarShapeFX)
#define CLASS_LAMP		2		// vertikaler Strip
#define CLASS_MATRIX	3		// 2D-Matrix

// Für das gewählte Gerät: DEVICE_NAME (Text), DEV_ME (sein Bit), STAGE_POS (Platz auf der Bühne, 0 = ganz links)
// und DEVICE_CLASS (Bauart)
#if defined(LAMPE1)
	#define DEVICE_NAME		"lampe1"	// Ordnername auf dem OTA-Server
	#define DEV_ME			DEV_LAMPE1
	#define STAGE_POS		0
	#define DEVICE_CLASS	CLASS_LAMP
#elif defined(RINASBASS)
	#define DEVICE_NAME		"rinasbass"	// Ordnername auf dem OTA-Server
	#define DEV_ME			DEV_BASS
	#define STAGE_POS		1
	#define DEVICE_CLASS	CLASS_GUITAR
#elif defined(SCROLLMATRIX)
	#define DEVICE_NAME		"scrollmatrix"	// Ordnername auf dem OTA-Server
	#define DEV_ME			DEV_DRUMS
	#define STAGE_POS		2
	#define DEVICE_CLASS	CLASS_MATRIX
#elif defined(ANDRESGIT)
	#define DEVICE_NAME		"andresgit"	// Ordnername auf dem OTA-Server
	#define DEV_ME			DEV_GIT
	#define STAGE_POS		3
	#define DEVICE_CLASS	CLASS_GUITAR
#elif defined(LAMPE2)
	#define DEVICE_NAME		"lampe2"	// Ordnername auf dem OTA-Server
	#define DEV_ME			DEV_LAMPE2
	#define STAGE_POS		4
	#define DEVICE_CLASS	CLASS_LAMP
#elif defined(GITBOARD)
	#define DEVICE_NAME		"gitboard"	// Ordnername auf dem OTA-Server
	#define DEV_ME			DEV_GITBOARD
	#define STAGE_POS		2
	#define DEVICE_CLASS	CLASS_MATRIX
#endif
// isDev(maske): wahr, wenn dieses Gerät in der Maske enthalten ist ("&" = bitweises UND: bleibt ein Bit übrig, passt es)
#define isDev(mask)		((DEV_ME & (mask)) != 0)

#define LAMP_IDX0_AT_BOTTOM	1	// 1: LED 0 der Lampen sitzt unten (ausmessen!)
//---------------------------------------------------------------------------------------

//==== debug ============
// Gesetzt = das jeweilige Modul schreibt Meldungen auf die serielle Schnittstelle (Serial Monitor, 115200 Baud)
//#define debug_ble_client
#define debug_ble_proxy
//#define debug_rotary
//#define START_WITH_FX_DEMO	// startet direkt mit Song 90 (Demo der neuen guitarShapeFX) statt SONGPAUSE
//#define START_WITH_SCENE_DEMO	// startet direkt mit Song 91 (Demo der Szenen + Farbschemata) statt SONGPAUSE
//#define START_WITH_PIPELINE_DEMO	// startet direkt mit Song 92 (Demo der Ausgabestufe: Übergänge, Modifikatoren, Ebene) statt SONGPAUSE
//-----------------------------------------------------------------------------------------

// Pins = Nummern der Anschlüsse am Mikrocontroller. DEFAULT_BRIGHTNESS = Grundhelligkeit 0..255 des Geräts.
#ifdef USE_ESP32
	#define DATA_PIN_1          1 	// yulc channel 1: Datenleitung zu den LEDs am Instrument / der Lampe / der Matrix
	#define DATA_PIN_2          2 	// yulc channel 2: Datenleitung zum Gurt
	#define LIPO_PIN            4 	// hier wird die Akkuspannung gemessen 
	#if defined(SCROLLMATRIX)
		#define DEFAULT_BRIGHTNESS	80
	#elif defined(LAMPE1)
		#define DEFAULT_BRIGHTNESS	200		
	#elif defined(LAMPE2)
		#define DEFAULT_BRIGHTNESS	200		
	#else	
		#define DEFAULT_BRIGHTNESS	48
	#endif	
#endif

#ifdef USE_TEENSY
	#undef IS_MIDI_PROXY		// TEENSY kann kein midi proxy sein, da kein BT BLE
	#undef HAS_ROTARY_ENCODER	// TEENSY hat keinen rotary encoder

	#define DATA_PIN            9 
	#define MIDI_RX_PIN         0  
	#define LED1_PIN            14
	#define LED2_PIN            15
	#define LED3_PIN            16
	#define LIPO_PIN            19 

	#if defined(GITBOARD)
		#define DEFAULT_BRIGHTNESS	32
	#elif defined(SCROLLMATRIX)
		#define DEFAULT_BRIGHTNESS	10
	#endif
#endif

// Drehknopf ("Rotary Encoder"): zwei Leitungen fürs Drehen (A/B) und eine für den Tastendruck
#ifdef firstYulcPrototype	// aktuell in RINAs gehäuse
    #define ROTARY_ENCODER_BUTTON_PIN   38 // SW
    #define ROTARY_ENCODER_B_PIN        36 // CLK
    #define ROTARY_ENCODER_A_PIN        37 // DT
#else
    #define ROTARY_ENCODER_BUTTON_PIN   4 // SW
    #define ROTARY_ENCODER_B_PIN        5 // CLK
    #define ROTARY_ENCODER_A_PIN        6 // DT
#endif
#define ROTARY_ENCODER_VCC_PIN 	-1 /* 27 put -1 of Rotary encoder Vcc is connected directly to 3,3V; else you can use declared output pin for powering rotary encoder */
#define ROTARY_ENCODER_STEPS 	4	// elektrische Schritte je fühlbarer Raste des Knopfs
// Helligkeit am Drehknopf (rotaryEncoder.cpp): wenige Stufen, die fürs Auge gleich groß wirken
// (bei 32 Stufen jede Raste rund 16 % heller), eine Raste = eine Stufe.
#define ROTARY_BRIGHTNESS_STEPS	32	// Anzahl der Stufen von "LEDs aus" (ganz zurück) bis volle Helligkeit; mehr = feiner

// Größe der Matrix in LEDs. Auch Gitarre, Bass und Lampen rechnen intern mit einer 22 x 23-Fläche (506 Plätze),
// weil viele alte Effekte über x/y zeichnen; ihre echten LEDs sind die ersten anz_LEDs Plätze davon.
#ifdef SCROLLMATRIX
	#define MATRIX_WIDTH       	54
	#define MATRIX_HEIGHT      	10
	#define center_x 			26	//byte center_x;
	#define center_y 			5	//byte center_y;
#else
	#define MATRIX_WIDTH       	22
	#define MATRIX_HEIGHT      	23
	#define center_x 			10	//byte center_x;
	#define center_y 			10	//byte center_y;
#endif
#define mw					MATRIX_WIDTH	// TODO: ausmerzen
#define mh					MATRIX_HEIGHT	// TODO: ausmerzen

#define MATRIX_TYPE         HORIZONTAL_ZIGZAG_MATRIX
#define MATRIX_SIZE         MATRIX_WIDTH * MATRIX_HEIGHT
#define NUMMATRIX			MATRIX_SIZE	// TODO: ausmerzen   (Größe der LED-Puffer leds[], leds1[], leds2[])
#define NUMPIXELS           MATRIX_SIZE // TODO: ausmerzen
#define COLOR_ORDER         RGB
#define CHIPSET             WS2812B
#define LEDMATRIX			// => auf TEENSY läuft auch alles OHNE LEDMATRIX

#define green2 				255	//byte green2;
#define SECONDSFORVOLTAGE	1
//----------------------------

// Echte Zahl der LEDs je Gerät. Weiter unten wird daraus anz_LEDs für das gewählte Gerät.
#define anz_LEDs_GIT1 			163 // war 164 bis 25.04.2026 (eine LED entfernt)
#define anz_LEDs_BASS 			155
#define anz_LEDs_GITBOARD 		278
#define anz_LEDs_SCROLLMATRIX 	540
#define anz_LEDs_LAMPE1 		94
#define anz_LEDs_LAMPE2 		78
#define anz_LEDs_STRAP 			60	// Gurt-Strip an DATA_PIN_2 (geschätzt -> ausmessen!)
#define STRAP_IDX0_AT_GUITAR	1	// 1: LED 0 des Gurts sitzt an der Gitarre, 0: an der Schulter

// TODO: ggf. mehrere server UUID definieren und clients zuordnen... bisher aber noch nicht nötig

//------ BLE SERVER 1 and his CLIENTS --------------
// Bluetooth: die beiden UUIDs sind frei gewählte Kennnummern unseres Dienstes und seines Datenwerts. Proxy und
// Clients müssen dieselben verwenden - daran erkennen sie sich. Die CLIENT_ADDRESS_...-Werte sind die festen
// Bluetooth-Adressen der einzelnen YULC-Boards; der Proxy lässt nur die Adressen aus seiner Liste zu.
#define SERVICE_UUID        	"204916ff-8db3-4368-bab9-e1f6e1ad653c"
#define CHARACTERISTIC_UUID 	"f2e030f2-8c2b-46b6-bbab-5cf9dd837962"
#define CLIENT_ADDRESS_YULC1	"48:ca:43:80:8b:95"	// Andres YULC -> ist aber SERVER
#define CLIENT_ADDRESS_YULC2	"cc:8d:a2:3f:b3:9d"	// RINAs YULC
#define CLIENT_ADDRESS_YULC3	"bb:bb:bb:bb:bb:bb"	// kaputter YULC :(
#define CLIENT_ADDRESS_YULC4	"48:ca:43:80:98:4d"	// YULC 4 vom 12.3.25
#define CLIENT_ADDRESS_YULC5	"48:ca:43:80:98:89"	// YULC 5 vom 12.3.25
#define CLIENT_ADDRESS_YULC6	"48:ca:43:80:98:75"	// YULC 6 vom 12.3.25
//==> aktuelle clients sind: YULC2, YULC4, YULC5 und YULC6 (s. midiProxyBLEServer)


//------ BLE SERVER 2 and his CLIENTS -------------- 
// #define SERVICE_UUID        	"204916ff-8db3-4368-bab9-e1f6e1ad653c"
// #define CHARACTERISTIC_UUID 	"f2e030f2-8c2b-46b6-bbab-5cf9dd837962"
// #define CLIENT_ADDRESS_YULC1 "cc:8d:a2:3f:b3:9d"	// RINAs YULC
// #define CLIENT_ADDRESS_YULC2	"aa:aa:aa:aa:aa:aa"	// TODO
// #define CLIENT_ADDRESS_YULC3	"bb:bb:bb:bb:bb:bb"	// TODO
//---------------------------

//==== LED-Nummern der Bünde (Marker) ===================================================
// Es folgen drei gleich aufgebaute Blöcke - übersetzt wird nur der des gewählten Geräts:
//   NOMARKER        Geräte ohne Marker: alle Namen gibt es trotzdem (Wert 0), damit der übrige Code übersetzbar bleibt
//   BASSMARKER      Rinas Bass
//   GITMARKER_GIT1  Andres Gitarre
// Jeder Block legt anz_LEDs fest, den Halsbereich Bund_min..Bund_max (bleibt dunkel bis auf die Marker) und für
// jeden Ton die Nummer der LED, die an seinem Bund sitzt. ESaite_x und ASaite_y mit gleicher Nummer sind derselbe
// Bund, einmal nach dem Ton auf der E-Saite und einmal nach dem Ton auf der A-Saite benannt.
// Die Zahlen in den Kommentaren hinter den Werten ("E/A: 56") sind die LED-Nummern am Bass.
#ifdef NOMARKER		//--------- NUR FÜR LEDGITBOARD und SCROLLMATRIX ---------------

	#if defined(GITBOARD)
		#define anz_LEDs		anz_LEDs_GITBOARD
	#elif defined(LAMPE1)
		#define anz_LEDs		anz_LEDs_LAMPE1
	#elif defined(LAMPE2)
		#define anz_LEDs		anz_LEDs_LAMPE2		
	#elif defined(SCROLLMATRIX)
		#define anz_LEDs		anz_LEDs_SCROLLMATRIX
	#elif defined(ANDRESGIT)							//nur zum testen!!
		#define anz_LEDs		anz_LEDs_GIT1			//nur zum testen!!
	#endif
	
	#define Bund_min	 		0
	#define Bund_max	 		0

	#define ESaite_E		 	0	// E/A: 56 (leere / tiefe Saiten)
	#define ESaite_F		 	0	// F/Bb: 55
	#define ESaite_Fis		 	0	// F#/B: 54
	#define ESaite_G	 		0	// G/C: 53
	#define ESaite_Gis		 	0	// G#/C#: 52
	#define ESaite_A	 		0	// A/D: 51
	#define ESaite_Bb		 	0	// Bb/D#: 50
	#define ESaite_B		 	0	// B/E: 49
	#define ESaite_C			0	// C/F: 48
	#define ESaite_Cis		 	0	// C#/F#: 47
	#define ESaite_D	 		0	// D/G: 46
	#define ESaite_Dis		 	0	// D#/G#: 45
	#define ESaite_E_hoch 		0	// E/A: 44 (hohe Oktave)
	#define ESaite_F_hoch 		0	// F/Bb: 43 (hohe Oktave)
	#define ESaite_Fis_hoch 	0	// F#/B: 42 (hohe Oktave)	// funktioniert am Bass nicht (out of range)!
	#define ESaite_G_hoch	 	0	// G/C: 41 (hohe Oktave)	// funktioniert am Bass nicht (out of range)!

	#define ASaite_A		 	0	// E/A: 56 (leere / tiefe Saiten)
	#define ASaite_Bb		 	0	// F/Bb: 55
	#define ASaite_B		 	0	// F#/B: 54
	#define ASaite_C	 		0	// G/C: 53
	#define ASaite_Cis		 	0	// G#/C#: 52
	#define ASaite_D	 		0	// A/D: 51
	#define ASaite_Dis		 	0	// Bb/D#: 50
	#define ASaite_E		 	0	// B/E: 49
	#define ASaite_F	 		0	// C/F: 48
	#define ASaite_Fis		 	0	// C#/F#: 47
	#define ASaite_G	 		0	// D/G: 46
	#define ASaite_Gis		 	0	// D#/G#: 45
	#define ASaite_A_hoch 		0	// E/A: 44 (hohe Oktave)
	#define ASaite_Bb_hoch 		0	// F/Bb: 43 (hohe Oktave)
	#define ASaite_B_hoch	 	0	// F#/B: 42 (hohe Oktave)	// funktioniert am Bass nicht (out of range)!
	#define ASaite_C_hoch	 	0	// G/C: 41 (hohe Oktave)	// funktioniert am Bass nicht (out of range)!	
#endif

#ifdef BASSMARKER	//--------- NUR FÜR RINAS BASS GITARRE ---------------

	#define anz_LEDs			anz_LEDs_BASS

	// Halsbereich: dunkel sind die LEDs Bund_min bis EINSCHLIESSLICH Bund_max - 1 (die Schleife zählt "i < Bund_max"),
	// am Bass also LED 43 bis 69 (vorher bis 57, erweitert am 23.10.2026)
	#define Bund_min	 		43
	#define Bund_max	 		70	// war früher: 58 aber Rina wollte weniger geblendet werden

	#define ESaite_E	 		56	// E/A: 56 (leere / tiefe Saiten)
	#define ESaite_F	 		55	// F/Bb: 55
	#define ESaite_Fis	 		54	// F#/B: 54
	#define ESaite_G 			53	// G/C: 53
	#define ESaite_Gis		 	52	// G#/C#: 52
	#define ESaite_A	 		51	// A/D: 51
	#define ESaite_Bb		 	50	// Bb/D#: 50
	#define ESaite_B		 	49	// B/E: 49
	#define ESaite_C			48	// C/F: 48
	#define ESaite_Cis		 	47	// C#/F#: 47
	#define ESaite_D	 		46	// D/G: 46
	#define ESaite_Dis		 	45	// D#/G#: 45
	#define ESaite_E_hoch 		44	// E/A: 44 (hohe Oktave)
	#define ESaite_F_hoch 		43	// F/Bb: 43 (hohe Oktave)
	#define ESaite_Fis_hoch 	42	// F#/B: 42 (hohe Oktave)	// funktioniert am Bass nicht (out of range)!
	#define ESaite_G_hoch	 	41	// G/C: 41 (hohe Oktave)	// funktioniert am Bass nicht (out of range)!

	#define ASaite_A		 	56	// E/A: 56 (leere / tiefe Saiten)
	#define ASaite_Bb		 	55	// F/Bb: 55
	#define ASaite_B		 	54	// F#/B: 54
	#define ASaite_C	 		53	// G/C: 53
	#define ASaite_Cis		 	52	// G#/C#: 52
	#define ASaite_D	 		51	// A/D: 51
	#define ASaite_Dis		 	50	// Bb/D#: 50
	#define ASaite_E		 	49	// B/E: 49
	#define ASaite_F	 		48	// C/F: 48
	#define ASaite_Fis		 	47	// C#/F#: 47
	#define ASaite_G	 		46	// D/G: 46
	#define ASaite_Gis		 	45	// D#/G#: 45
	#define ASaite_A_hoch 		44	// E/A: 44 (hohe Oktave)
	#define ASaite_Bb_hoch 		43	// F/Bb: 43 (hohe Oktave)
	#define ASaite_B_hoch	 	42	// F#/B: 42 (hohe Oktave)	// funktioniert am Bass nicht (out of range)!
	#define ASaite_C_hoch	 	41	// G/C: 41 (hohe Oktave)	// funktioniert am Bass nicht (out of range)!
#endif

#ifdef GITMARKER_GIT1	//--------- NUR FÜR ANDRES GITARRE -------------------

//neue gummi LEDs auf der neuen GIT (ab 18.02.2025):
//oktave 49
//F 63 (gegenüber 92)
// => alle werte -6

	#define anz_LEDs			anz_LEDs_GIT1

	#define Bund_min	 		45	//47
	#define Bund_max	 		67	//68

	#define ESaite_E		 	64	// E/A: 56 (leere / tiefe Saiten)
	#define ESaite_F		 	62	// F/Bb: 55
	#define ESaite_Fis		 	60	// F#/B: 54
	#define ESaite_G	 		58	// G/C: 53
	#define ESaite_Gis		 	56	// G#/C#: 52
	#define ESaite_A	 		55	// A/D: 51
	#define ESaite_Bb		 	54	// Bb/D#: 50
	#define ESaite_B		 	53	// B/E: 49
	#define ESaite_C			52	// C/F: 48
	#define ESaite_Cis		 	51	// C#/F#: 47
	#define ESaite_D	 		50	// D/G: 46
	#define ESaite_Dis		 	49	// D#/G#: 45
	#define ESaite_E_hoch 		48	// E/A: 44 (hohe Oktave)
	#define ESaite_F_hoch 		47	// F/Bb: 43 (hohe Oktave)
	#define ESaite_Fis_hoch 	46	// F#/B: 42 (hohe Oktave)
	#define ESaite_G_hoch	 	45	// G/C: 41 (hohe Oktave)

	#define ASaite_A		 	64	// E/A: 56 (leere / tiefe Saiten)
	#define ASaite_Bb		 	62	// F/Bb: 55
	#define ASaite_B		 	60	// F#/B: 54
	#define ASaite_C	 		58	// G/C: 53
	#define ASaite_Cis		 	56	// G#/C#: 52
	#define ASaite_D	 		55	// A/D: 51
	#define ASaite_Dis		 	54	// Bb/D#: 50
	#define ASaite_E		 	53	// B/E: 49
	#define ASaite_F	 		52	// C/F: 48
	#define ASaite_Fis		 	51	// C#/F#: 47
	#define ASaite_G	 		50	// D/G: 46
	#define ASaite_Gis		 	49	// D#/G#: 45
	#define ASaite_A_hoch 		48	// E/A: 44 (hohe Oktave)
	#define ASaite_Bb_hoch 		47	// F/Bb: 43 (hohe Oktave)
	#define ASaite_B_hoch	 	46	// F#/B: 42 (hohe Oktave)
	#define ASaite_C_hoch	 	45	// G/C: 41 (hohe Oktave)

	// Der LED-Streifen läuft einmal rund um die Gitarre (Form "SG"). Damit Effekte der Form folgen können
	// (z.B. vom Korpus zur Kopfplatte laufen), wird die Kontur hier in Zonen eingeteilt.
	//--- Geometrie der SG-Kontur für guitarShapeFX (geschätzt aus Foto vom 27.09.2026 -> mit der Zonen-Karte progZoneMap ausmessen: Song 90, Part 0) ---
	#define GUITAR_HEAD_TIP_IDX		77	// LED-Index an der Spitze der Kopfplatte
	#define GUITAR_LOOP_DIR			1	// +1: LED-Index steigt von der Kopfspitze Richtung Hals-UNTERkante (Diskant-Seite ohne Marker), sonst -1
	// Zonen als Position entlang der Kontur, gezählt ab Kopfspitze in GUITAR_LOOP_DIR-Richtung (0..anz_LEDs-1)
	#define ZONE_NECK_LOW_START		12	// Sattel, Hals-Unterkante
	#define ZONE_HORN_LOW_START		36	// unteres (kurzes) Horn
	#define ZONE_BODY_START			51	// Korpus-Rundung
	#define ZONE_HORN_UP_START		112	// oberes Horn (Gurtpin)
	#define ZONE_NECK_UP_START		123	// Hals-Oberkante (mit Markern)
	#define ZONE_HEAD_UP_START		151	// Sattel, Kopfplatte obere Seite
	#define GUITAR_STRAP_PIN_POS	117	// Konturposition, an der der Gurt ansetzt
#endif

//==== LED-Ausgabe (fxPipeline.cpp) ======================================================
#define LED_COLOR_CORRECTION	TypicalLEDStrip	// Farbkorrektur von FastLED für alle LED-Ausgänge (gleicht den Farbstich der LEDs aus:
										// Rot 255, Grün 176, Blau 240 von 255). showEngine.cpp stellt sie ein, markerLEDs.cpp rechnet damit
#define MARKER_CORRECTION		CRGB(LED_COLOR_CORRECTION)	// dieselbe Korrektur, zerlegt in ihre drei Farbanteile
#define MARKER_LEVEL			7		// so hell leuchten die Bund-Marker (0..255, gemessen am Ausgang), unabhängig von der Gesamthelligkeit.
										// 7 = so hell wie bisher auf der Gitarre in der Grundhelligkeit 48. Größer = heller
#define MARKER_MIN_BRIGHTNESS	16		// unter dieser Gesamthelligkeit (Knopf fast oder ganz zurück) wird sie für die Marker auf
										// diesen Wert angehoben und der Effekt dafür dunkler gerechnet (markerLEDs.cpp)
// Warn-LEDs "keine Bluetooth-Verbindung" (markerLEDs.cpp, nur in der Songpause = Song 0): einige LEDs pulsieren rot,
// solange ein Client den Proxy (die Gitarre) nicht hat bzw. solange am Proxy noch kein einziger Client hängt.
// Wo sie sitzen: Lampen die untersten LEDs, Matrix ein Quadrat unten rechts, Gitarre/Bass direkt hinter ESaite_E.
#define BLE_WARN_FADE_MS		2000	// so lange dauert das Aufblenden und ebenso das Abblenden (ein Puls = 2 x dieser Wert)
#define BLE_WARN_LEDS_LAMP		10		// Lampen: so viele LEDs am unteren Ende
#define BLE_WARN_LEDS_GUITAR	3		// Gitarre/Bass: so viele LEDs hinter dem letzten Marker (ESaite_E + 1 aufwärts)
#define BLE_WARN_MATRIX_SIZE	3		// Matrix: Kantenlänge des Quadrats unten rechts (3 = 3 x 3 = neun LEDs)
#define FX_SKIP_UNCHANGED_FRAMES	// ein unverändertes Bild wird nicht noch einmal gesendet -> der Loop bleibt frei, der nächste Frame kommt pünktlich
#define FX_KEEPALIVE_MS		100		// spätestens so oft wird trotzdem gesendet (heilt Störungen auf der Datenleitung)
#define FX_BLINDER_SLOTS	10		// so viele Blinder kann ein Part gleichzeitig angemeldet haben (Plätze 0..9, fxBlinderSlot); 10 statt 8 seit 10.12.2026: Platz für Blinder des Folge-Parts, die nur für die PixMob-Bänder vorab angemeldet werden

// PixMob-IR (nur Geräte mit HAS_PIXMOB_IR senden; pixmobIr.cpp, pixmobShow.cpp, docs/PixMob-IR-Sender.html)
#define FX_PIXMOB_SLOTS			8		// so viele PixMob-Befehle (fxPixmob) kann ein Part angemeldet haben (Plätze 0..7)
#define PIXMOB_IR_PIN			DATA_PIN_2	// Kanal 2 der YULC (GPIO 2) treibt die IR-Platine
#define PIXMOB_IR_DUTY_PERCENT	50		// Tastverhältnis des 38-kHz-Trägers = Sendeleistung: 50 = voll, 25 ≈ 84 % Reichweite,
										// 10 ≈ 56 % (Kap. 5 der Anleitung). Mehr als 50 bringt nichts.
#define PIXMOB_SLOT_MS			60		// Länge eines Zeitschlitzes: die Lampe mit PIXMOB_SLOT 1 sendet so viel später
#define PIXMOB_GAP_MS			15		// Pause nach jedem Rahmen, damit die Bänder zwei Rahmen auseinanderhalten
#define PIXMOB_LATE_MS			100		// ein Befehl, dessen Sendezeit mehr als so viel vorbei ist, fällt weg (z. B. nach einem Sprung)
#define PIXMOB_CARRIER_MAX_MS	100		// Wächter: Träger länger ohne Umschalten am Pin -> zwangsweise aus (pixmobIr_loop)
#define PIXMOB_AUTO						// Blinder, Strobo-Tor und Lampen-Blitze senden von selbst an die Bänder (pixmobShow.h);
										// auskommentieren = nur noch die pixmob:-Befehle aus show.yaml
#define PIXMOB_MIN_STEP_MS		150		// kürzester Abstand automatischer Befehle (Strobo 4/Beat -> Achtel): ein Rahmen
										// dauert bis 50 ms, dazu Pause und der Zeitschlitz der zweiten Lampe
//#define debug_pixmob					// Diagnose: meldet jeden PixMob-Befehl im Serial Monitor, Testbefehle per Taste (pixmobIr_loop)
#define FX_LAYER_WINDOWS	4		// so viele Zeitfenster kann eine Ebene (Effekt- oder Text-Ebene) in einem Part haben (Plätze 0..3, fxLayerWindow / fxTextWindow)
#define FX_OUTPUT_REAL_LENGTH		// nur anz_LEDs statt NUMMATRIX LEDs senden (show() auf Gitarre/Lampen 3-5x schneller).
									// Bei Problemen auskommentieren und neu bauen -> wieder 506 LEDs je Bild wie früher.
									// Effekte hängen seit Phase 0c nicht mehr am Bildtakt (FX_REF_FRAME_MS).
#define FX_REF_FRAME_MS		16		// kleinster Schritt bildgetakteter Effekte = Bildzeit von Gitarre/Bass/Lampen mit 506 gesendeten LEDs
									// (gemessen 06.10.2026: show() 15,6 ms -> 62 Bilder/s). Hält deren Tempo, wenn show() schneller wird.
#define FX_MAX_CATCHUP		4		// so viele versäumte Schritte holt ein Effekt in einem Bild höchstens nach, der Rest verfällt
//#define debug_fx_frametime		// alle 5 s Bilder/s und Dauer von show() auf Serial
// LEDS_OUT = so viele LEDs werden je Ausgang wirklich gesendet
#ifdef FX_OUTPUT_REAL_LENGTH
	#define LEDS_OUT	anz_LEDs
#else
	#define LEDS_OUT	NUMMATRIX
#endif
//---------------------------------------------------------------------------------------

// --- Ab hier nur noch Archiv: der frühere Marker-Block der Gitarre (alle Werte um 1 höher), auskommentiert ---
// #ifdef GITMARKER_GIT1	//--------- NUR FÜR ANDRES GITARRE -------------------

// //neue gummi LEDs auf der neuen GIT (ab 18.02.2025):
// //oktave 49
// //F 63 (gegenüber 92)
// // => alle werte -6

// 	#define anz_LEDs			anz_LEDs_GIT1

// 	#define Bund_min	 		47
// 	#define Bund_max	 		68

// 	#define ESaite_E		 	65	// E/A: 56 (leere / tiefe Saiten)
// 	#define ESaite_F		 	63	// F/Bb: 55
// 	#define ESaite_Fis		 	61	// F#/B: 54
// 	#define ESaite_G	 		59	// G/C: 53
// 	#define ESaite_Gis		 	57	// G#/C#: 52
// 	#define ESaite_A	 		56	// A/D: 51
// 	#define ESaite_Bb		 	55	// Bb/D#: 50
// 	#define ESaite_B		 	54	// B/E: 49
// 	#define ESaite_C			53	// C/F: 48
// 	#define ESaite_Cis		 	52	// C#/F#: 47
// 	#define ESaite_D	 		51	// D/G: 46
// 	#define ESaite_Dis		 	50	// D#/G#: 45
// 	#define ESaite_E_hoch 		49	// E/A: 44 (hohe Oktave)
// 	#define ESaite_F_hoch 		48	// F/Bb: 43 (hohe Oktave)
// 	#define ESaite_Fis_hoch 	47	// F#/B: 42 (hohe Oktave)
// 	#define ESaite_G_hoch	 	46	// G/C: 41 (hohe Oktave)

// 	#define ASaite_A		 	65	// E/A: 56 (leere / tiefe Saiten)
// 	#define ASaite_Bb		 	63	// F/Bb: 55
// 	#define ASaite_B		 	61	// F#/B: 54
// 	#define ASaite_C	 		59	// G/C: 53
// 	#define ASaite_Cis		 	57	// G#/C#: 52
// 	#define ASaite_D	 		56	// A/D: 51
// 	#define ASaite_Dis		 	55	// Bb/D#: 50
// 	#define ASaite_E		 	54	// B/E: 49
// 	#define ASaite_F	 		53	// C/F: 48
// 	#define ASaite_Fis		 	52	// C#/F#: 47
// 	#define ASaite_G	 		51	// D/G: 46
// 	#define ASaite_Gis		 	50	// D#/G#: 45
// 	#define ASaite_A_hoch 		49	// E/A: 44 (hohe Oktave)
// 	#define ASaite_Bb_hoch 		48	// F/Bb: 43 (hohe Oktave)
// 	#define ASaite_B_hoch	 	47	// F#/B: 42 (hohe Oktave)
// 	#define ASaite_C_hoch	 	46	// G/C: 41 (hohe Oktave)
// #endif
