// AUTOMATISCH GENERIERT von tools/songgen.py - nicht von Hand ändern (Quelle: struktur.xlsx + show.yaml)
//@id 9
//@function gen_ILoveIt
//@name I Love It
//@struktur_sha 0aa65ba973c903384ffed19de3a4759443115131d4ddfa793b9eb468a4948f98
//@show_sha 23da47605b2aa23fc96b7db71f9c8082b30652314a4380dc6e416916f6a708af
//@part GEN_ILOVEIT_PAUSE 0
//@part GEN_ILOVEIT_SYNTH_INTRO 3
//@part GEN_ILOVEIT_VERSE_1 4
//@part GEN_ILOVEIT_CHORUS_1 5
//@part GEN_ILOVEIT_VERSE_2 8
//@part GEN_ILOVEIT_CHORUS_2 9
//@part GEN_ILOVEIT_YOURE_ON_A_DIFFERENT_ROAD 10
//@part GEN_ILOVEIT_I_LOVE_IT 11
//@part GEN_ILOVEIT_VERSE_3 12
//@part GEN_ILOVEIT_CHORUS_3 13
//@part GEN_ILOVEIT_YOURE_ON_A_DIFFERENT_ROAD_2 14
//@part GEN_ILOVEIT_STOP 15
//@part GEN_ILOVEIT_CHORUS_4 16
//@part GEN_ILOVEIT_CHORUS_5 17
//@entry GEN_ILOVEIT_TRAILER 6 5
//@code
//#9 I Love It - Icona Pop  120 BPM  midi_offset 3/8 = 750 ms  (generiert aus songs/ILoveIt_v1: struktur.xlsx + show.yaml)
void gen_ILoveIt() {

	switch (prog) {

	case 0:	// pause  3 T  5250ms  @0:00.000  -- Alles schwarz bis zum Intro (die Matrix zeigt den Titel-Lauftext).
#if defined(SCROLLMATRIX)
		progScrollText("I love it by Icona Pop", 16750, 90, getRandomColor(), 2);	// 1 Durchlauf = 16560 ms
#elif defined(GITBOARD)
		progScrollText("I love it by Icona Pop", 13750, 90, getRandomColor(), 2);	// 1 Durchlauf = 13680 ms
#else
		progBlack(5250, 3);
#endif
		break;

#if defined(SCROLLMATRIX)
	case 2:	// Rest von 'verse 1' ab 0:16.750, Einstieg case 5
		setColorScheme(SCHEME_TOXIC);
		progStarfield(12500, 5, 30);
		break;
#endif

#if defined(GITBOARD)
	case 2:	// Rest von 'verse 1' ab 0:13.750, Einstieg case 5
		setColorScheme(SCHEME_TOXIC);
		progStarfield(15500, 5, 30);
		break;
#endif

	case 3:	// synth intro  4 T  8000ms  @0:05.250  -- Alter Effekt: weiße Wellen, weich an- und abschwellend.
		progPalette(8000, 6, 4);
		break;

	case 4:	// verse 1  8 T  16000ms  @0:13.250  -- Strophe frisch in Grün/Gelb, Fahrt-Gefühl ('I crashed my car'): auf der Matrix fliegen Sterne aus der Mitte auf einen zu, auf Gitarre/Bass fährt je Takt eine Lichtebene den Hals entlang, Lampen Lichtschuss pro Beat
		setColorScheme(SCHEME_TOXIC);
		fxTransition(TRANS_CURTAIN, 1000);
#if DEVICE_CLASS == CLASS_MATRIX
		progStarfield(16000, 5, 30);
#else
		scene(SCENE_VERSE_WAVES, 16000, 5, 120);
#endif
		break;

	case 5:	// chorus 1  4 T  8000ms  @0:29.250  -- Alter Effekt: drehender Stern, fest in der Mitte, Farbwechsel alle 2 Beats. Hier steigt auch der Trailer (Song 80) ein.
		progSternNeu(8000, 1000, 8, 5, 26, 5, false, 4);
		break;

#if defined(SCROLLMATRIX)
	case 6:	// Einstieg aus dem Vorspann (GEN_ILOVEIT_TRAILER): Titel-Lauftext, die anderen Geräte spielen ab case 5
		progScrollText("I love it by Icona Pop", 17000, 90, getRandomColor(), 7);	// 1 Durchlauf = 16560 ms
		break;
	case 7:	// Rest von 'verse 2' ab 0:46.250, Einstieg case 9
		setColorScheme(SCHEME_SUNSET);
		scene(SCENE_VERSE_HEART_SLOW, 7000, 9, 120);
		break;
#endif

#if defined(GITBOARD)
	case 6:	// Einstieg aus dem Vorspann (GEN_ILOVEIT_TRAILER): Titel-Lauftext, die anderen Geräte spielen ab case 5
		progScrollText("I love it by Icona Pop", 14000, 90, getRandomColor(), 7);	// 1 Durchlauf = 13680 ms
		break;
	case 7:	// Rest von 'verse 2' ab 0:43.250, Einstieg case 9
		setColorScheme(SCHEME_SUNSET);
		scene(SCENE_VERSE_HEART_SLOW, 10000, 9, 120);
		break;
#endif

	case 8:	// verse 2  8 T  16000ms  @0:37.250  -- Alle Geräte schlagen ruhig wie ein Herz (nur auf jedem zweiten Beat) in Orange/Pink/Lila/Gelb, mit jedem Takt rückt jedes Gerät eine Farbe weiter; die Matrix zeigt eine EKG-Linie wie auf einem Herzmonitor
		setColorScheme(SCHEME_SUNSET);
		fxTransition(TRANS_PUSH, 1000);
		scene(SCENE_VERSE_HEART_SLOW, 16000, 9, 120);
		break;

	case 9:	// chorus 2  4 T  8000ms  @0:53.250  -- Alter Effekt: drehender, wandernder Stern, Farbwechsel alle 2 Beats.
		progSternNeu(8000, 1000, 10, 5, 26, 5, true, 3);
		break;

	case 10:	// youre on a different road  8 T  16000ms  @1:01.250  -- Alter Effekt: grüner Verlauf, der zu Weiß aufhellt. Im letzten Takt (Snarewirbel) blendet ein starker Blinder zwei Beats lang ein und steht dann zwei Beats bis zum Part-Ende voll.
		fxBlinder(15000, 2500, 255, FX_BLINDER_WARM, DEV_ALL);
		fxBlinderShape(1000, 1000);
		progPalette(16000, 11, 11);
		break;

	case 11:	// i love it  8 T  16000ms  @1:17.250  -- Alter Effekt: drehender Stern, fest in der Mitte, Farbwechsel pro Beat.
		progSternNeu(16000, 500, 12, 5, 26, 5, false, 4);
		break;

	case 12:	// verse 3  8 T  16000ms  @1:33.250  -- Matrix: Plasma-Wolken in Pink/Cyan, die auf jedem Beat leicht anschwellen; die anderen Geräte pulsieren einmal je Takt; Pink/Cyan wandert alle 2 Takte zur Gegenfarbe und zurück
		setColorScheme(SCHEME_NEON);
		setColorFade(FADE_COMPLEMENT, 4000);
		fxTransition(TRANS_CLOCK, 2000);
#if DEVICE_CLASS == CLASS_MATRIX
		progPlasmaBeat(16000, 13, 120);
#else
		scene(SCENE_DNA_FLIP, 16000, 13, 120);
#endif
		break;

	case 13:	// chorus 3  8 T  16000ms  @1:49.250  -- Alter Effekt: drehender, wandernder Stern, Farbwechsel pro Beat.
		progSternNeu(16000, 500, 14, 5, 26, 5, true, 3);
		break;

	case 14:	// youre on a different road (2)  7 T  14000ms  @2:05.250  -- Alter Effekt: Wasserringe an zufälligen Stellen, mit Farbverlauf.
		fxTransition(TRANS_IRIS, 2000);
		progWaterRipple(14000, 15, 50, true, false);
		break;

	case 15:	// STOP  1 T  2000ms  @2:19.250  -- Kurzer Blinder auf die Eins, der in einem Beat abklingt - danach der Rest des Takts schwarz; auf der Matrix erscheint auf Takt 71,5 rot I und auf 71,75 DONT.
		fxBlinder(0, 500, 255, FX_BLINDER_WARM, DEV_ALL);
		fxBlinderUnderText();
#if DEVICE_CLASS == CLASS_MATRIX
		fxLayerUnder(38);
		fxLayerOutline();
		fxLayerBegin();
		progText("_ _ I DONT", 2000, 16, 500, CRGB::Red);
		fxLayerEnd(FX_OVER);
#endif
		progBlack(2000, 16);
#if DEVICE_CLASS == CLASS_MATRIX
		fxLayerFlush();
#endif
		break;

	case 16:	// chorus 4  8 T  16000ms  @2:21.250  -- Blinder auf den Einsatz (klingt über 2 Beats ab), darunter der alte Effekt: drehender Stern, fest in der Mitte, Farbwechsel pro Beat. Dazu steht auf der Matrix die ersten 2 Beats rot mit schwarzem Rand CARE (I DONT CARE).
		fxBlinder(0, 1000, 255, FX_BLINDER_WARM, DEV_ALL);
		fxBlinderUnderText();
#if DEVICE_CLASS == CLASS_MATRIX
		fxLayerWindow(0, 1000);
		fxLayerUnder(38);
		fxLayerOutline();
		fxLayerBegin();
		progText("CARE", 16000, 17, 32000, CRGB::Red);
		fxLayerEnd(FX_OVER);
#endif
		progSternNeu(16000, 500, 17, 5, 26, 5, false, 4);
#if DEVICE_CLASS == CLASS_MATRIX
		fxLayerFlush();
#endif
		break;

	case 17:	// chorus 5  4 T  8000ms  @2:37.250  -- Alter Effekt: schnelle Einzelblitze zum Schluss. Auf der letzten Viertel ein starker Blinder, der voll stehen bleibt und danach 5 Sekunden lang ins Schluss-Schwarz ausklingt.
		fxBlinder(7500, 1000, 255, FX_BLINDER_WARM, DEV_ALL);
		fxBlinderShape(0, 500);
		progFastBlingBling(8000, 6, 18);
		break;

	case 18:	// BLACK (Ende)    10000ms  @2:45.250  -- Blinder klingt ins Schwarz aus, dann Pausen-Loop
		fxBlinder(0, 5000, 255, FX_BLINDER_WARM, DEV_ALL);
		fxBlinderShape(0, 0);
		progBlack(10000, 19);
		break;

	case 19:
		clearAll();
		switchToSong(0);	// SongID 0 == DEFAULT loop
		break;
	}
}
//@markers
