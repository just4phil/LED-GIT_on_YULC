#!/usr/bin/env python3
"""
songgen.py - erzeugt die Song-Funktion EINES Songs aus songs/<Song>/

    tools/.venv/Scripts/python tools/songgen.py                        # Songs und ihren Stand auflisten
    tools/.venv/Scripts/python tools/songgen.py <Song>                 # diesen Song generieren
    tools/.venv/Scripts/python tools/songgen.py <Song> --dry-run       # nur Timeline anzeigen, nichts schreiben
    tools/.venv/Scripts/python tools/songgen.py <Song> --versions      # gespeicherte Versionen
    tools/.venv/Scripts/python tools/songgen.py <Song> --restore <Version>
    tools/.venv/Scripts/python tools/songgen.py --assemble             # nur src/ aus den gespeicherten Songs neu bauen
    tools/.venv/Scripts/python tools/songgen.py <Song> --neu           # neuen Song-Ordner mit leerer Tabelle anlegen
    tools/.venv/Scripts/python tools/songgen.py <Song> --tabelle       # nur die Spalte "Effekt" der Tabelle nachtragen
    tools/.venv/Scripts/python tools/songgen.py --tabelle              # ... in den Tabellen ALLER Songs (kein neuer Code)
    tools/.venv/Scripts/python tools/songgen.py <Song> --markieren     # generieren; geänderte Effekte in der Tabelle gelb, alter Text daneben
    tools/.venv/Scripts/python tools/songgen.py <Song> --markierung-weg  # Gelb und Spalte "Alter Effekt (temporär)" wieder entfernen
    tools/.venv/Scripts/python tools/songgen.py <Song> --vorschlag     # vorschlag.yaml in die Spalte "Neuer Vorschlag (KI)" schreiben
    tools/.venv/Scripts/python tools/songgen.py --vorschlag            # ... für alle Songs, die eine vorschlag.yaml haben
    tools/.venv/Scripts/python tools/songgen.py <Song> --part-loeschen 95 --part-name 93=outro   # Parts der Tabelle ändern
    tools/.venv/Scripts/python tools/songgen.py <Song> --anfang-ab 1   # Song vorn verlängern: Zeilen ab Takt 1 davor einfügen
    tools/.venv/Scripts/python tools/songgen.py <Song> --json          # nur lesen: Ablauf als JSON (für tools/showview)

<Song> = Ordnername unter songs/ (Anfang genügt, Groß/Klein egal). Pro Song-Ordner:
    quelle/struktur.xlsx   gehört dem User (Excel): Tempo, StartBit, Parts mit Taktnummer, Änderungswunsch, Energie.
                           Format siehe tools/struktur.py. Das Werkzeug schreibt dort nur die Spalte "Effekt": bei jeder
                           Generierung steht darin je Part, was gerade umgesetzt ist (alles andere bleibt unberührt).
    show.yaml              technisch (von Claude aus der Tabelle abgeleitet): Szenen, Farbschemata, Overrides, Tails
    vorschlag.yaml         optional: Vorschläge von Claude je Part, wie ein alter Song umgestaltet werden könnte. Nur
                           Text für den User (--vorschlag schreibt ihn in die Tabelle), keine Wirkung auf den Code.
    generated.cpp          erzeugter Code dieses Songs
    <Song>.mid             MIDI-Datei fürs DAW, bei jeder Generierung neu: Kanal 10, CC 22 = Song-ID am StartBit und
                           CC 23 = Part-Nummer auf jedem Part-Anfang (siehe midi_bytes(); nur schreiben: --midi -
                           geht auch bei eingefrorenem Code ohne show.yaml, dann aus generated.cpp: frozen_timeline())
    versionen/<Zeit>/      Kopie von struktur.xlsx + show.yaml + generated.cpp bei jeder Generierung (+ info.yaml)
Die Struktur steht nur in der Tabelle, die Show ordnet per Partname zu. Die Gestaltung steht nur in show.yaml.

Schreibt:
    songs/<Song>/generated.cpp + versionen/   (nur für den angegebenen Song)
    songs/<Song>/quelle/struktur.xlsx         (nur die Spalte "Effekt", siehe effect_texts() und struktur.write_effects())
    songs/<Song>/quelle/struktur-raster.xlsx  (nur mit --raster: gerasterte Kopie der Tabelle, eine Zeile je Vierteltakt)
    songs/<Song>/quelle/struktur.xlsx + show.yaml  (nur mit --takt-ab N: Taktnummern verschoben, siehe cmd_shift())
    songs/<Song>/quelle/struktur.xlsx + show.yaml  (nur mit --part-loeschen / --part-name: Parts gelöscht/benannt, cmd_parts())
    songs/<Song>/quelle/struktur.xlsx         (nur mit --anfang-ab N: Zeilen vor der ersten eingefügt, cmd_extend())
    songs/<Song>/quelle/struktur.xlsx         (nur mit --vorschlag: die Spalte "Neuer Vorschlag (KI)", siehe cmd_proposal())
    src/songs_generated.cpp / .h              (zusammengesetzt aus den generated.cpp ALLER Songs, unverändert übernommen)
    src/showEngine.cpp                        (nur zwischen den Markern "GENERATED SONGS")

Zeitbasis: 0 ms = Eintreffen des Start-MIDI-Signals. Das MIDI kommt midi_offset (Notenwert, z. B. 1/8)
NACH dem Anfang der ersten Zeile (StartBit der Tabelle) -> der erste Part wird um den Offset kürzer. Alle Grenzen werden aus absoluten Zeiten
gerundet, dadurch entsteht keine kumulative Rundungsdrift.
"""
import argparse
import datetime
import difflib
import hashlib
import re
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path

import yaml

import markers as mk
import struktur as st

#==================================================================
# Wie dieses Programm arbeitet (Überblick zum Lesen des Codes)
#==================================================================
# Es ist ein "Code-Generator": ein Python-Programm, das C++-Quelltext als Text zusammenbaut. Der Weg eines Songs:
#
#   struktur.xlsx  --(struktur.py: read_table)-->  Song-Dictionary mit den Abschnitten (Name, Takte, Tempo, Energie)
#   show.yaml      --(merge_show)--------------->  dieselben Abschnitte, ergänzt um die Gestaltung (scene, scheme ...)
#        |
#        v   build_timeline():  aus Takten und Tempo werden Millisekunden; jeder Abschnitt bekommt eine
#        |                      case-Nummer, eine Startzeit und eine Dauer  -> die "Timeline" (Liste von Parts)
#        v   validate():        prüft alles (unbekannte Szenen, Tippfehler in Schlüsseln, kollidierende Song-IDs ...)
#        v   gen_function():    schreibt je Part einen "case" mit den passenden Aufrufen -> C++-Text der Song-Funktion
#        |
#   songs/<Song>/generated.cpp   ("Fragment": der Code dieses einen Songs + Kopfzeilen //@id, //@function ...)
#        |
#        v   assemble():        setzt die Fragmente ALLER Songs zu src/songs_generated.cpp/.h zusammen und trägt
#                               die Aufrufe in den switch (songID) von src/showEngine.cpp ein
#
# Begriffe:
#   Abschnitt (section)   eine Zeile der Tabelle (Intro, Verse 1 ...)
#   Part                  ein "case" im erzeugten Code. Meist 1 Abschnitt = 1 Part; ein Abschnitt mit "tail:"
#                         wird in zwei Parts geteilt (Hauptteil + Schluss)
#   Dictionary (dict)     Nachschlagetabelle Name -> Wert, z.B. sec["name"], sec.get("scene"). ".get()" liefert
#                         None statt eines Fehlers, wenn der Name fehlt.
#   f"..."                Text mit eingesetzten Werten: f"case {nr}:" wird zu "case 25:"
#   Schlüssel mit "_"     (song["_dir"], song["_notes"] ...) sind interne Notizen des Generators, sie kommen
#                         nicht aus Tabelle oder show.yaml
#   ${dur}, ${next} ...   Platzhalter in fx:-Angaben der show.yaml; fill() setzt die Werte des Parts ein
#
# WICHTIG: Der Generator liest auch C++-Quelltext als Text (Suchmuster): die Namen der Szenen und Effekte aus
# den Headern in src/, MATRIX_WIDTH aus definitions.h, den switch (songID) in showEngine.cpp und Sprünge in songs.cpp.
# Wer dort Zeilen umbaut (z.B. eine Deklaration auf mehrere Zeilen verteilt), muss hier nachsehen, ob die
# Suchmuster noch passen (matrix_widths, known_functions, enum_names, main_cases, trailer_jumps).

# --- Ordner und Dateinamen ---
ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
SONGS_DIR = ROOT / "songs"
OUT_CPP = SRC / "songs_generated.cpp"
OUT_H = SRC / "songs_generated.h"
ENGINE_CPP = SRC / "showEngine.cpp"	# hier steht der Song-Verteiler switch (songID) (bis 25.11.2026 in main.cpp)

TABLE_FILE = st.TABLE_FILE			# struktur.xlsx: gehört dem User, das Werkzeug schreibt dort nur die Spalte "Effekt"
TABLE_DIR = "quelle"
TEMPLATE = SONGS_DIR / "struktur-vorlage.xlsx"	# --neu kopiert sie (der User darf sie anpassen)
SHOW_FILE = "show.yaml"
PROPOSAL_FILE = "vorschlag.yaml"	# Vorschläge von Claude je Part (--vorschlag schreibt sie in die Tabelle), siehe cmd_proposal()
GEN_FILE = "generated.cpp"
VERSIONS_DIR = "versionen"
VERSION_FILES = (TABLE_FILE, SHOW_FILE, GEN_FILE)	# so heißen sie im Versions-Ordner (die Tabelle liegt dort flach)

MARK_BEGIN = "// >>> GENERATED SONGS (tools/songgen.py) >>>"	# dahinter kommen die cases neuer Song-IDs
TAG = "// <<< GENERATED SONGS <<<"							# hängt an jedem generierten Aufruf in showEngine.cpp
SONGS_CPP = SRC / "songs.cpp"
# Suchmuster für showEngine.cpp: eine Zeile, die nur aus einem Funktionsaufruf besteht ("\t\t\tPhysical();") bzw. ein
# solcher Aufruf auskommentiert ("//BillyJean();" - der alte Aufruf über einem generierten)
CALL_RE = re.compile(r"^(\s*)(\w+)\(\);")
OLD_CALL_RE = re.compile(r"^\s*//\s*(\w+)\(\);")

SCROLL_DEVICES = ("SCROLLMATRIX", "GITBOARD")	# zeigen am Songanfang Titel + Interpret als Lauftext
SCROLL_MAX_WAIT_MS = 4000	# so lange darf die Matrix vor dem Lauftext schwarz bleiben, damit er genau an einer Grenze endet
BLACK = "progBlack(${dur}, ${next})"	# Aufruf für "alles dunkel", mit Platzhaltern für Dauer und Folge-Part
MAX_PART_MS = 0xFFFFFFFF				# längste Dauer, die in die Zeitzähler der Firmware passt
# Hat ein Abschnitt in der show.yaml keine Szene, wird sie aus der Energie der Tabelle gewählt (0 = dunkel)
ENERGY_SCENE = {1: "SCENE_CALM", 2: "SCENE_VERSE", 3: "SCENE_BUILDUP", 4: "SCENE_DROP", 5: "SCENE_DROP"}

# text: eines Parts - die Matrix-Geräte zeigen Text (progText/progTextScroll), alle anderen spielen ihre Szene weiter
MATRIX_KEYS = ("matrix", "SCROLLMATRIX", "GITBOARD")
TEXT_PER = {"beat": 1, "half": 2}	# Beats pro Wort; "bar" = ein Takt, eine Zahl = so viele Beats
TEXT_COLORS = {"weiss": "White", "weiß": "White", "white": "White", "rot": "Red", "red": "Red", "blau": "Blue", "blue": "Blue",
			   "gruen": "Green", "grün": "Green", "green": "Green", "gelb": "Yellow", "yellow": "Yellow", "orange": "Orange",
			   "pink": "DeepPink", "lila": "Purple", "purple": "Purple", "cyan": "Cyan"}
TEXT_OVER_UNDER = 15		# Prozent: so hell bleibt die Szene unter einem Text mit over: true, wenn kein under: angegeben ist
TEXT_CUT_COLORS = ("schwarz", "black", "aus")	# ausgestanzter Text: Buchstaben dunkel, die Szene leuchtet drumherum (FX_CUT)
# text: {..., gradient: ...} - Farbverlauf in der Schrift statt einer Farbe (fxTextGradient in fxPipeline.h).
# Name -> Paletten-ID wie bei progPalette (FXprograms.h); eine Zahl in der show.yaml gilt direkt als Paletten-ID.
TEXT_GRADIENTS = {"scheme": "PALETTE_SCHEME", "schema": "PALETTE_SCHEME", "rainbow": "0", "regenbogen": "0",
				  "stripes": "1", "streifen": "1", "random": "4", "zufall": "4", "clouds": "7", "wolken": "7",
				  "party": "8", "matrix": "11"}
TEXT_GRADIENT_DIRS = {"h": "TEXT_GRAD_H", "quer": "TEXT_GRAD_H", "v": "TEXT_GRAD_V", "hoch": "TEXT_GRAD_V",
					  "diag": "TEXT_GRAD_DIAG", "schraeg": "TEXT_GRAD_DIAG", "schräg": "TEXT_GRAD_DIAG",
					  "letters": "TEXT_GRAD_LETTERS", "buchstaben": "TEXT_GRAD_LETTERS"}
TEXT_GRADIENT_PALETTE_IDS = tuple(range(12)) + (20,)	# die Paletten-IDs, die progPalette kennt

# fade: eines Parts - die Schemafarben wandern im Takt zu einem Ziel und zurück (setColorFade in colorSchemes.h)
FADE_TARGETS = {"complement": "FADE_COMPLEMENT", "komplement": "FADE_COMPLEMENT", "triad": "FADE_TRIAD",
				"analog": "FADE_ANALOG", "rainbow": "FADE_RAINBOW", "regenbogen": "FADE_RAINBOW"}

# Ausgabestufe (fxPipeline.h): Übergang in den Part und Modifikatoren auf das fertige Bild. Längen in Beats, Stärken in Prozent.
PIPELINE_KEYS = ("transition", "fade_in", "fade_out", "pulse", "gate", "dim", "tint", "only", "span", "soft", "smooth", "blinder", "blinder_under_text",
				 "pixmob", "pixmob_auto")
SOFT_EFFECTS = ("SCENE_COLORS", "SCENE_COLORS_WAVE", "progBeatColors",	# nur diese Effekte werten soft: (fxSoft) aus
				"SCENE_STAR", "progStern", "progSternNeu", "progLampSpin")
TRANSITIONS = {"cut": None, "fade": "TRANS_FADE", "black": "TRANS_BLACK", "flash": "TRANS_FLASH", "wipe": "TRANS_WIPE",
			   "wipe_back": "TRANS_WIPE_BACK", "stage_lr": "TRANS_STAGE_LR", "stage_rl": "TRANS_STAGE_RL",
			   "stage_out": "TRANS_STAGE_OUT", "dissolve": "TRANS_DISSOLVE", "tv_off": "TRANS_TV_OFF",
			   # neu am 03.12.2026 (Übergangs-Katalog nach docs/DesignStudio-Analyse.html, Beschreibung: src/fxPipeline.h)
			   "iris": "TRANS_IRIS", "clock": "TRANS_CLOCK", "push": "TRANS_PUSH", "blinds": "TRANS_BLINDS",
			   "curtain": "TRANS_CURTAIN", "checker": "TRANS_CHECKER"}
LAYER_MODES = {"add": "FX_ADD", "max": "FX_MAX", "over": "FX_OVER", "mask": "FX_MASK", "cut": "FX_CUT"}	# overlay: mode
LAYER_MOD_KEYS = ("from", "to", "windows", "fade_in", "fade_out", "pulse", "gate", "under", "outline")	# steuern nur die Ebene (fxLayer...)
LAYER_WINDOWS = 4		# so viele Zeitfenster kann eine Ebene in einem Part haben (FX_LAYER_WINDOWS in definitions.h)
OVERLAY_KEYS = ("scene", "fx", "mode", "amount", "span", "devices") + LAYER_MOD_KEYS
DEVICE_MASKS = {	# only: Schlüssel wie bei devices -> Bühnen-Maske (DEV_... in definitions.h)
	"LAMPE1": "DEV_LAMPE1", "LAMPE2": "DEV_LAMPE2", "RINASBASS": "DEV_BASS", "ANDRESGIT": "DEV_GIT",
	"SCROLLMATRIX": "DEV_DRUMS", "GITBOARD": "DEV_GITBOARD",
	"guitar": "DEV_GIT | DEV_BASS", "lamp": "DEV_LAMPE1 | DEV_LAMPE2", "matrix": "DEV_DRUMS | DEV_GITBOARD",
}

# Geräte-Overrides: Schlüssel im YAML -> Präprozessor-Bedingung. Einzelgeräte vor Klassen.
DEVICE_KEYS = {
	"LAMPE1": "defined(LAMPE1)", "LAMPE2": "defined(LAMPE2)", "RINASBASS": "defined(RINASBASS)",
	"ANDRESGIT": "defined(ANDRESGIT)", "SCROLLMATRIX": "defined(SCROLLMATRIX)", "GITBOARD": "defined(GITBOARD)",
	"guitar": "DEVICE_CLASS == CLASS_GUITAR", "lamp": "DEVICE_CLASS == CLASS_LAMP", "matrix": "DEVICE_CLASS == CLASS_MATRIX",
}


# Eigene Fehlerart: alles, was an Tabelle oder show.yaml nicht stimmt. main() fängt sie ab und zeigt nur die
# Meldung - der User soll eine verständliche Zeile sehen, keinen Programmabsturz.
class SongError(Exception):
	pass


#==================================================================
#=========== Timing (wird auch von songanalyze.py genutzt) =========
#==================================================================

def section_beats(sec, song):
	"""Anzahl Beats eines Abschnitts (bars oder beats, optional beats_per_bar-Override)."""
	bpb = sec.get("beats_per_bar", song.get("beats_per_bar", 4))
	if "bars" in sec and "beats" in sec:
		return sec["bars"] * bpb + sec["beats"]
	if "bars" in sec:
		return sec["bars"] * bpb
	if "beats" in sec:
		return sec["beats"]
	raise SongError(f"Abschnitt '{sec.get('name')}' braucht 'bars' oder 'beats'")


# Tempo eines Abschnitts: sein eigenes ("BPM pro Part"), sonst das Tempo des Songs
def section_bpm(sec, song):
	return float(sec.get("bpm", song["bpm"]))


def midi_offset_ms(song):
	"""midi_offset als Notenwert ("1/8", "3/16", "-1/16"; Viertel = 1 Beat), umgerechnet mit dem Tempo des
	ersten Abschnitts. midi_offset_ms überschreibt das, falls der Offset mal kein Notenwert ist."""
	if "midi_offset_ms" in song:
		return float(song["midi_offset_ms"])
	v = song.get("midi_offset", 0)
	if isinstance(v, str) and "/" in v:
		num, den = v.split("/")
		whole = float(num) / float(den)
	elif v == 0:
		whole = 0.0
	else:
		raise SongError(f"midi_offset '{v}' bitte als Notenwert angeben, z. B. 1/8")
	# Rechenweg: ein Beat (Viertel) dauert 60000 / bpm ms, ein ganzer Takt (4/4) viermal so lang.
	return whole * 4 * 60000.0 / section_bpm(song["sections"][0], song)


# Der Offset als Text für Kommentare und die Timeline-Ausgabe ("1/8 = 246 ms")
def offset_text(song):
	ms = midi_offset_ms(song)
	return f"{song['midi_offset']} = {ms:.0f} ms" if "midi_offset" in song and "midi_offset_ms" not in song else f"{ms:.0f} ms"


def section_times(song):
	"""Startzeiten ab Takt 1 in ms (float), plus Endzeit: Liste der Länge n+1."""
	t = 0.0
	times = [t]
	for sec in song["sections"]:
		t += section_beats(sec, song) * 60000.0 / section_bpm(sec, song)
		times.append(t)
	return times


#==================================================================
#=========== Parts bauen ==========================================
#==================================================================

def expand_parts(song):
	"""Abschnitte -> Parts (Abschnitte mit 'tail' werden in Haupt- und Schluss-Part geteilt)."""
	parts = []
	times = section_times(song)
	for i, sec in enumerate(song["sections"]):
		start, end = times[i], times[i + 1]
		bpm = section_bpm(sec, song)
		tail = sec.get("tail")
		if tail:
			tail_ms = tail["beats"] * 60000.0 / bpm
			if tail_ms >= end - start:
				raise SongError(f"tail von '{sec['name']}' ist länger als der Abschnitt")
			main = {k: v for k, v in sec.items() if k != "tail"}
			parts.append((start, main))
			tsec = dict(tail)
			tsec.setdefault("name", sec["name"] + " (tail)")
			tsec["_parent"] = sec["name"]
			tsec.setdefault("bpm", sec.get("bpm", song["bpm"]))
			tsec.setdefault("scheme", sec.get("scheme"))
			parts.append((end - tail_ms, tsec))
		else:
			parts.append((start, sec))
	return parts, times[-1]


# end_blinder (show.yaml, Song-Ebene): ein Blinder, der mit dem Schluss-Black voll hell beginnt und ins Schwarz
# ausklingt. Ein Blinder gehört sonst immer zu genau einem Part und endet mit ihm; soll er über das Ende des letzten
# Parts hinaus ausklingen (Wunsch des Users zu APT., 06.10.2026: "auf der letzten Viertel, dann 5 Sekunden ausfaden"),
# braucht es zwei Hälften: im letzten Part einen Blinder, der bis zum Part-Ende voll steht (hold), und hier die
# Fortsetzung im Schluss-Black.
#   end_blinder: 5                                   -> klingt 5 Sekunden lang aus
#   end_blinder: {seconds: 5, amount: 100, color: warm, devices: [LAMPE1, LAMPE2]}
# Rückgabe: die Angabe so, wie sie ein Part unter "blinder:" hätte (Längen in Beats) - den Rest macht pipeline_calls().
# attack 0 / hold 0 heißt: sofort voll und von da an abklingend (erst schnell, dann lange auslaufend).
def end_blinder_spec(song, end_black):
	spec = song["end_blinder"]
	spec = dict(spec) if isinstance(spec, dict) else {"seconds": spec}
	unknown = [k for k in spec if k not in ("seconds", "amount", "color", "devices")]
	if unknown:
		raise SongError(f"end_blinder kennt nur seconds, amount, color, devices - unbekannt: {', '.join(map(str, unknown))}")
	sec = spec.pop("seconds", None)
	if isinstance(sec, bool) or not isinstance(sec, (int, float)) or sec <= 0:
		raise SongError(f"end_blinder: seconds ist die Länge des Ausklingens in Sekunden (Zahl > 0), nicht '{sec}'")
	if sec * 1000 > end_black:
		raise SongError(f"end_blinder ({sec} s) ist länger als das Schluss-Black ({end_black} ms)")
	return {"at": 0, "len": sec * song["bpm"] / 60.0, "attack": 0, "hold": 0, **spec}


# Die Timeline: für jeden Part case-Nummer, Folge-case, Startzeit und Dauer in ms.
# Kern der Genauigkeit: Es werden zuerst alle Grenzen als ABSOLUTE Zeit seit Songbeginn berechnet (mit
# Nachkommastellen) und erst dann gerundet; die Dauer eines Parts ist die Differenz zweier gerundeter Grenzen.
# Würde man stattdessen jede Dauer einzeln runden, summierten sich die Rundungsfehler über den Song.
# Rückgabe: (Liste der Parts, case-Nummer des Schlusses "zurück zu Song 0").
def build_timeline(song):
	parts, song_end = expand_parts(song)
	offset = midi_offset_ms(song)

	# Zeitbasis MIDI: alle Zeiten um den Offset verschieben
	bounds = [p[0] - offset for p in parts] + [song_end - offset]
	secs = [p[1] for p in parts]

	if bounds[1] <= 0:
		raise SongError(f"midi_offset ({offset:.0f} ms) ist länger als der erste Part")
	lead = 0	# so viele ms des ersten Parts der Tabelle liegen VOR dem Start-MIDI (StartBit) und fehlen ihm deshalb
	if bounds[0] < 0:
		lead = round(-bounds[0])
		bounds[0] = 0.0	# erster Part beginnt mit dem MIDI-Signal, ist also um den Offset kürzer
	elif bounds[0] > 0:
		# MIDI kommt vor Takt 1 -> Vorlauf in Schwarz
		secs.insert(0, {"name": "vorlauf (MIDI vor Takt 1)", "fx": BLACK})
		bounds.insert(0, 0.0)

	end_black = int(song.get("end_black_ms", 10000))
	# Vorspann (next_song in show.yaml): am Ende geht es ohne Pause in den nächsten Song. Nennt die Zeile "Ende" der
	# Tabelle dann 0 Sekunden, gibt es gar kein Schluss-Black - der letzte Part der Tabelle ist der letzte Part.
	has_end = not (song.get("next_song") and end_black == 0)
	if has_end:
		end_sec = {"name": "BLACK (Ende)", "fx": BLACK, "why": "alle Geräte schwarz, dann "
				   + ("weiter in den nächsten Song" if song.get("next_song") else "Pausen-Loop")}
		if song.get("end_blinder"):
			end_sec["blinder"] = end_blinder_spec(song, end_black)
			end_sec["why"] = "Blinder klingt ins Schwarz aus, dann Pausen-Loop"
		secs.append(end_sec)
		bounds.append(bounds[-1] + end_black)
	elif song.get("end_blinder"):
		raise SongError("end_blinder braucht ein Schluss-Black - mit next_song und 0 Sekunden in der Zeile 'Ende' gibt es keins")
	song["_has_end"] = has_end

	ms = [round(b) for b in bounds]
	n = len(secs)
	# case-Nummern fortlaufend (0, 3, 4, 5 ...), Wunsch des Users vom 17.10.2026: früher in 5er-Schritten (0, 5, 10 ...),
	# damit man im handgeschriebenen Code Parts dazwischen einfügen konnte - das braucht der Generator nicht, er
	# nummeriert bei jeder Generierung neu. Fortlaufend bleiben auch lange Songs unter 127, dem größten Wert, den die
	# MIDI-Datei als Part-Nummer senden kann (CC 23). Frei gehalten werden nur die Nummern für Zusatz-cases:
	#   - case 1 und 2 hinter dem ersten Part: Lauftext der Scroll-Geräte am Songanfang (scroll_code)
	#   - zwei Nummern hinter dem Part aus trailer_entry: Lauftext nach dem Einstieg aus dem Vorspann (plan_trailer_entry)
	# prog ist in der Firmware ein Byte, mehr als 255 geht nicht.
	entry = song.get("trailer_entry")
	cases, c, entry_done = [], 0, False
	for i, sec in enumerate(secs):
		cases.append(c)
		c += 1
		if i == 0:
			c += 2		# case 1/2 für den Lauftext
		if entry and not entry_done and sec.get("name") == entry and "_parent" not in sec:
			c += 2		# case + 1 / + 2 für den Lauftext nach dem Vorspann
			entry_done = True
	cases.append(c)		# hinter dem letzten Part: clearAll() + switchToSong(0) bzw. der Sprung in den nächsten Song
	if c > 255:
		raise SongError(f"zu viele Parts ({n}) für prog (byte)")

	timeline = []
	for i, sec in enumerate(secs):
		dur = ms[i + 1] - ms[i]
		if dur <= 0:
			raise SongError(f"Part '{sec.get('name')}' hat Dauer {dur} ms")
		timeline.append({
			"case": cases[i], "next": cases[i + 1], "start": ms[i], "dur": dur, "sec": sec,
			"bpm": section_bpm(sec, song),
			"full_dur": dur,	# bleibt die ganze Länge, auch wenn eine Kopie des Parts gekürzt wird (Rest-Part der Matrix)
		})
	# Jeder Part kennt seinen Nachfolger: ein Blinder, der auf den Anfang des Folge-Parts gesetzt ist und einblendet,
	# muss schon am Ende dieses Parts beginnen (pipeline_calls)
	for part, nxt in zip(timeline, timeline[1:]):
		part["_next"] = nxt
		nxt["_prev"] = part		# ... und seinen Vorgänger: ein Blinder, der dort noch nicht ausgeklungen ist, läuft hier weiter
	# Zeitangaben im ersten Part (blinder at / bar, ${bar:...}) zählen wie in der Tabelle ab dem Anfang der ersten Zeile.
	# Der Part selbst beginnt aber erst mit dem Start-MIDI: "lead" ist das Stück, das abgezogen werden muss.
	timeline[0]["lead"] = lead
	return timeline, cases[n]


#==================================================================
#=========== Code erzeugen ========================================
#==================================================================

# Setzt in einer fx:-Angabe die Platzhalter ein: ${dur} Dauer des Parts, ${next} Folge-case, ${bpm} Tempo,
# ${beat} / ${half} / ${bar} Länge von 1 Beat / 2 Beats / 1 Takt in ms, ${beats:N} Länge von N Beats in ms,
# ${bar:N} Zeitpunkt der Taktnummer N der Tabelle in ms seit Part-Beginn. Ergebnis endet immer mit ";".
def fill(expr, part, song):
	bpm = part["bpm"]
	beat = 60000.0 / bpm
	bpb = part["sec"].get("beats_per_bar", song.get("beats_per_bar", 4))
	vals = {
		"dur": part["dur"], "next": part["next"], "bpm": round(bpm),
		"beat": round(beat), "half": round(beat * 2), "bar": round(beat * bpb),
	}
	out = expr
	for k, v in vals.items():
		out = out.replace("${" + k + "}", str(v))

	# ${bar:10.5} = ms seit Part-Beginn bis zu dieser Taktnummer der Tabelle ('von takt' einer Zwischenzeile; auch Werte
	# dazwischen wie 10.55), ${beats:2} = Länge von 2 Beats in ms. Für Effekte, die ihren Zeitpunkt selbst als Parameter
	# bekommen (z. B. progLampFireBurst). Im ersten Part wird das Stück vor dem Start-MIDI abgezogen (lead).
	def bar_ms(m):
		b, von, bis = float(m.group(1)), part["sec"].get("_von"), part["sec"].get("_bis")
		if von is None:
			raise SongError(f"'{expr}': ${{bar:...}} geht nur in einem Part der Tabelle (nicht im tail)")
		ms = round((b - von) * bpb * beat) - part.get("lead", 0)
		if not von <= b < bis or ms < 0:
			raise SongError(f"'{expr}': Takt {m.group(1)} liegt nicht in diesem Part (Takt {st.fmt(von)} bis vor {st.fmt(bis)})"
							+ (" bzw. vor dem Start-MIDI" if von <= b < bis else ""))
		return str(ms)
	out = re.sub(r"\$\{bar:(\d+(?:\.\d+)?)\}", bar_ms, out)
	out = re.sub(r"\$\{beats:(\d+(?:\.\d+)?)\}", lambda m: str(round(float(m.group(1)) * beat)), out)
	if "${" in out:
		raise SongError(f"unbekannter Platzhalter in '{expr}'")
	return out.rstrip(";") + ";"


# Der Aufruf, den ein Part auf allen Geräten ohne eigene Angabe bekommt. Rangfolge: fx: (wörtlicher Aufruf)
# vor scene: vor der Szene aus der Energie.
def default_call(part, song):
	sec = part["sec"]
	if "fx" in sec:
		return fill(sec["fx"], part, song)
	scene = sec.get("scene")
	if not scene:
		energy = sec.get("energy")
		if energy is None:
			raise SongError(f"Abschnitt '{sec.get('name')}' hat keine Gestaltung: scene/fx in {SHOW_FILE} oder energy setzen")
		if energy <= 0:
			return fill(BLACK, part, song)
		scene = ENERGY_SCENE[min(5, int(energy))]
	return f"scene({scene}, {part['dur']}, {part['next']}, {round(part['bpm'])});"


def per_beats(per, sec, song):
	"""per: beat | half | bar | <Zahl> -> Beats (None, wenn unbekannt)."""
	bpb = sec.get("beats_per_bar", song.get("beats_per_bar", 4))
	beats = bpb if per == "bar" else TEXT_PER.get(per, per)
	if isinstance(beats, bool) or not isinstance(beats, (int, float)) or beats <= 0:
		return None
	return beats


# fade: darf kurz ("fade: complement") oder ausführlich ({to: ..., per: ...}) geschrieben sein - hier vereinheitlicht
def fade_spec(sec):
	spec = sec.get("fade")
	return spec if isinstance(spec, dict) else {"to": spec}


def scheme_lines(part, song, offset=0):
	"""setColorScheme/setColorFade eines Parts (fade: complement | {to: ..., per: beat|half|bar|<Beats>, hard: true})."""
	sec = part["sec"]
	lines = []
	if sec.get("scheme"):
		lines.append(f"\t\tsetColorScheme({sec['scheme']});")
	if sec.get("fade"):
		spec = fade_spec(sec)
		to = str(spec.get("to"))
		ms = round((per_beats(spec.get("per", "bar"), sec, song) or 0) * 60000.0 / part["bpm"])	# ungültiges per meldet validate()
		lines.append(f"\t\tsetColorFade({FADE_TARGETS.get(to.lower(), to)}, {ms}" + (f", {'true' if spec.get('hard') else 'false'}, {offset}" if offset else ", true" if spec.get("hard") else "") + ");")
	return lines


def crgb(color):
	"""Farbname (rot, blau, ...) oder CRGB-Ausdruck -> C++-Ausdruck, None wenn unbekannt."""
	c = str(color).strip()
	if c.lower() in TEXT_COLORS:
		return "CRGB::" + TEXT_COLORS[c.lower()]
	return c if c.startswith("CRGB") else None


def percent(v):
	"""Prozent 0..100 -> 0..255, None wenn ungültig."""
	if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 100:
		return None
	return round(v * 255 / 100)


def blinder_slots():
	"""So viele Blinder kann ein Part haben: FX_BLINDER_SLOTS aus definitions.h (die Firmware hat genau so viele Plätze)."""
	text = (SRC / "definitions.h").read_text(encoding="utf-8", errors="ignore")
	m = re.search(r"#define\s+FX_BLINDER_SLOTS\s+(\d+)", text)
	if not m:
		raise SongError("FX_BLINDER_SLOTS in definitions.h nicht gefunden")
	return int(m.group(1))


# Blinder-Kaskade (Idee des Users, 18.10.2026: "blinder der sich von gerät zu gerät aufbaut (also schnell nacheinander)
# aber dann faden alles gleichzeitig lange aus" - und: "die reihenfolge der geräte konfigurierbar"):
#   cascade: lr                                      -> links nach rechts, eine Achtel je Gerät (Standard-step 0.5 Beats;
#                                                       eine 16tel war dem User zu schnell, 18.10.2026)
#   cascade: {dir: out, step: 0.5}                   -> lr | rl | out (Mitte zuerst) | in (außen zuerst); step in Beats
#   cascade: {order: [lamp, matrix, [ANDRESGIT, RINASBASS]], step: half}
#                                                    -> eigene Reihenfolge; ein Eintrag = eine Stufe, Klassen (lamp,
#                                                       guitar, matrix) und Listen gehen dort gemeinsam an
# at / bar des Blinders bleibt der Moment, in dem ALLE voll sind (Regel des Users, 09.10.2026); die Geräte davor gehen
# je Stufe einen step früher an. Für die Firmware (fxBlinderCascade in fxPipeline.h) zählt je Gerät nur, wie viele
# Stufen es VOR diesem Moment angeht. Geräte, die in order fehlen, gehen erst mit dem Vollpunkt an (Stufe 0).
# Bühnenplatz je Gerät (STAGE_POS in definitions.h) in der Reihenfolge der DEV_...-Bits / Argumente von FX_CASCADE:
CASCADE_DEVICES = ("LAMPE1", "RINASBASS", "SCROLLMATRIX", "ANDRESGIT", "LAMPE2", "GITBOARD")
CASCADE_STAGE_POS = (0, 1, 2, 3, 4, 2)
CASCADE_DIRS = {	# Bühnenplatz (0 = ganz links .. 4 = ganz rechts) -> Stufen vor dem Vollpunkt
	"lr": lambda p: 4 - p, "rl": lambda p: p, "out": lambda p: 2 - abs(p - 2), "in": lambda p: abs(p - 2),
}
CASCADE_CLASSES = {"guitar": ("ANDRESGIT", "RINASBASS"), "lamp": ("LAMPE1", "LAMPE2"), "matrix": ("SCROLLMATRIX", "GITBOARD")}


def cascade_spec(value, part, sec, song, what, errors):
	"""cascade: eines Blinders -> {step_ms, steps (je Gerät aus CASCADE_DEVICES), lead_ms, text} oder None (Fehler in errors)."""
	name = sec.get("name", "?")
	spec = value if isinstance(value, dict) else {"dir": value}
	unknown = [k for k in spec if k not in ("dir", "order", "step")]
	if unknown:
		errors.append(f"{name}: {what} cascade kennt nur dir, order, step - unbekannt: {', '.join(map(str, unknown))}")
		return None
	step = per_beats(spec.get("step", 0.5), sec, song)
	if step is None:
		errors.append(f"{name}: {what} cascade step ist der Abstand von Gerät zu Gerät in Beats (Zahl > 0, beat, half oder bar), nicht '{spec.get('step')}'")
		return None
	if ("dir" in spec) == ("order" in spec):
		errors.append(f"{name}: {what} cascade braucht genau eins von dir ({' | '.join(CASCADE_DIRS)}) oder order (Liste der Geräte)")
		return None
	if "dir" in spec:
		d = str(spec["dir"]).strip().lower()
		if d not in CASCADE_DIRS:
			errors.append(f"{name}: {what} cascade dir '{spec['dir']}' unbekannt - {', '.join(CASCADE_DIRS)}")
			return None
		steps = [CASCADE_DIRS[d](p) for p in CASCADE_STAGE_POS]
		text = {"lr": "von links nach rechts", "rl": "von rechts nach links", "out": "von der Mitte nach außen", "in": "von außen zur Mitte"}[d]
	else:
		order = spec["order"]
		if not isinstance(order, list) or not order or len(order) > 16:
			errors.append(f"{name}: {what} cascade order ist eine Liste von 1 bis 16 Stufen (Geräte, Klassen oder Listen davon)")
			return None
		steps, seen, groups = [0] * len(CASCADE_DEVICES), set(), []
		for k, entry in enumerate(order):
			keys = entry if isinstance(entry, list) else [entry]
			devs = []
			for key in keys:
				if key in CASCADE_CLASSES:
					devs += CASCADE_CLASSES[key]
				elif key in CASCADE_DEVICES:
					devs.append(key)
				else:
					errors.append(f"{name}: {what} cascade order kennt nur {', '.join(list(CASCADE_DEVICES) + list(CASCADE_CLASSES))} - unbekannt: {key}")
					return None
			twice = [d for d in devs if d in seen]
			if twice:
				errors.append(f"{name}: {what} cascade order nennt {', '.join(twice)} mehrmals")
				return None
			seen.update(devs)
			for d in devs:
				steps[CASCADE_DEVICES.index(d)] = len(order) - 1 - k	# erste Stufe = am weitesten vor dem Vollpunkt
			groups.append("+".join(map(str, keys)))
		text = "Reihenfolge " + " > ".join(groups)
	step_ms = round(step * 60000.0 / part["bpm"])
	return {"step_ms": step_ms, "steps": steps, "lead_ms": max(steps) * step_ms,
			"text": f"Kaskade {text}, {step_ms} ms je Stufe"}


# Die Blinder eines Parts (Schlüssel blinder: in show.yaml), geprüft und in Millisekunden umgerechnet.
# Rückgabe: (Liste, Fehler). Jeder Eintrag der Liste ist ein Blinder als Dictionary:
#   every     Raster in Beats (0 = einmalig)        at_ms    Moment der VOLLEN Helligkeit, ms ab Part-Beginn
#   len_ms    ganze Länge inkl. Einblenden          shape    None oder [attack_ms, hold_ms]
#   amount / col / mask / devs                      bar_text "Takt 32,5 = " für die Beschreibung, wenn bar: benutzt ist
#   scheme_col  True bei color: scheme (jedes Gerät in seiner Schemafarbe)
#   casc        None oder die Kaskade aus cascade_spec() (Geräte gehen nacheinander an, gemeinsamer Vollpunkt at_ms)
# at / bar nennt immer den Moment, in dem der Blinder voll hell ist (Wunsch des Users, 09.10.2026: "an dieser Stelle
# die volle Leuchtkraft"). Ohne attack springt er dort auf. Mit attack beginnt er attack Beats FRÜHER - die Firmware
# rechnet das selbst (blinderLevelOf in fxPipeline.cpp), hier bleibt at_ms der Moment der vollen Helligkeit.
# Eine eigene Funktion (statt Teil von pipeline_calls), weil pipeline_calls auch die Blinder des Folge-Parts braucht.
def blinder_specs(part, song, offset=0):
	sec = part["sec"]
	name = sec.get("name", "?")
	errors, out = [], []
	if "blinder" not in sec:
		return out, errors

	# long = True (Blinder mit carry: true): darf länger sein als der Part - was übersteht, klingt im Part danach aus;
	# ob es dort hineinpasst, prüft blinder_specs() weiter unten
	def beats_ms(key, beats, long=False):
		if isinstance(beats, bool) or not isinstance(beats, (int, float)) or beats <= 0:
			errors.append(f"{name}: {key} ist eine Länge in Beats (Zahl > 0), nicht '{beats}'")
			return None
		ms = round(beats * 60000.0 / part["bpm"])
		if not offset and not long and ms > part["dur"]:
			errors.append(f"{name}: {key} ({ms} ms) ist länger als der Part ({part['dur']} ms)")
			return None
		return ms

	def pct(key, v):
		p = percent(v)
		if p is None:
			errors.append(f"{name}: {key} ist eine Angabe in Prozent (0..100), nicht '{v}'")
		return p

	# Ein Blinder (Kurzform oder ein Dictionary) oder eine Liste mehrerer: jeder Eintrag der Liste belegt in der
	# Firmware einen eigenen Platz (fxBlinderSlot), höchstens blinder_slots() Stück je Part.
	many = isinstance(sec["blinder"], list)
	specs = list(sec["blinder"]) if many else [sec["blinder"]]
	slots = blinder_slots()
	if len(specs) > slots:
		errors.append(f"{name}: {len(specs)} Blinder in einem Part - möglich sind {slots} (FX_BLINDER_SLOTS in definitions.h); "
					  f"den Part in der Tabelle teilen oder ein Raster nehmen (every)")
		specs = specs[:slots]
	allowed = ("every", "at", "bar", "len", "amount", "color", "devices", "attack", "hold", "carry", "cascade", "title")
	for slot, one in enumerate(specs):
		what = "blinder" if len(specs) == 1 else f"blinder {slot + 1}"		# Name in Fehlermeldungen: bei mehreren mit Nummer
		spec = dict(one) if isinstance(one, dict) else {"every": one}
		unknown = [k for k in spec if k not in allowed]
		if unknown:
			errors.append(f"{name}: {what} kennt nur {', '.join(allowed)} - unbekannt: {', '.join(map(str, unknown))}")
		ok = True
		every = 0
		if "every" in spec:
			every = per_beats(spec["every"], sec, song)
			if every is None or float(every) != int(every) or not 1 <= every <= 255:
				errors.append(f"{name}: {what} every '{spec['every']}' unbekannt - beat, half, bar oder eine ganze Zahl (Beats zwischen zwei Blindern)")
				ok = False
		at = spec.get("at", 0)
		if isinstance(at, bool) or not isinstance(at, (int, float)) or at < 0:
			errors.append(f"{name}: {what} at ist der Zeitpunkt in Beats ab Part-Beginn (Zahl >= 0), nicht '{at}'")
			ok = False
		bar_text = ""
		if "bar" in spec:
			# bar: der Zeitpunkt als Taktnummer der Tabelle ('von takt' der Zwischenzeile mit dem Wunsch, z. B. 63.75) -
			# daraus werden die Beats ab Part-Beginn. Geht nur in einem Part, der selbst in der Tabelle steht.
			b, von, bis = spec["bar"], sec.get("_von"), sec.get("_bis")
			if "at" in spec:
				errors.append(f"{name}: {what} hat at UND bar - bitte nur eins (at = Beats ab Part-Beginn, bar = Taktnummer der Tabelle)")
				ok = False
			elif von is None:
				errors.append(f"{name}: {what} bar geht nur in einem Part der Tabelle (nicht in tail oder end_blinder) - dort at nehmen")
				ok = False
			elif isinstance(b, bool) or not isinstance(b, (int, float)) or not von <= b < bis:
				errors.append(f"{name}: {what} bar '{b}' liegt nicht in diesem Part (Takt {st.fmt(von).replace('.', ',')} "
							  f"bis vor {st.fmt(bis).replace('.', ',')})")
				ok = False
			else:
				at = round((b - von) * song.get("beats_per_bar", 4), 4)
				bar_text = f"Takt {st.fmt(b).replace('.', ',')} = "
		len_ms = beats_ms(f"{what} len", spec.get("len", 1), long=spec.get("carry") is True and "every" not in spec)
		amount = pct(f"{what} amount", spec.get("amount", 100))
		color = str(spec.get("color", "warm")).strip()
		# color: scheme = jedes Gerät in seiner Schemafarbe (fxBlinderSchemeColor); col bleibt dann nur als Platzhalter warm
		scheme_col = color.lower() == "scheme"
		col = "FX_BLINDER_WARM" if color.lower() in ("warm", "scheme") else crgb(color)
		if col is None:
			errors.append(f"{name}: {what}-Farbe '{color}' unbekannt - warm, scheme, {', '.join(sorted(TEXT_COLORS))} oder ein CRGB-Ausdruck")
		casc = None
		if "cascade" in spec:
			casc = cascade_spec(spec["cascade"], part, sec, song, what, errors)
			ok = ok and casc is not None
		devs = spec.get("devices")
		devs = [devs] if isinstance(devs, str) else list(devs or [])
		bad = [str(d) for d in devs if d not in DEVICE_MASKS]
		if bad:
			errors.append(f"{name}: {what} devices kennt nur {', '.join(DEVICE_MASKS)} - unbekannt: {', '.join(bad)}")
		shape = None
		if "attack" in spec or "hold" in spec:
			sh = [spec.get("attack", 0), spec.get("hold", 0)]
			if any(isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0 for v in sh):
				errors.append(f"{name}: {what} attack / hold sind Längen in Beats (Zahl >= 0)")
				ok = False
			else:
				shape = [round(v * 60000.0 / part["bpm"]) for v in sh]
				if len_ms and sum(shape) >= len_ms:
					errors.append(f"{name}: {what} attack + hold ({sum(sh)} Beats) müssen kürzer sein als len - der Rest ist das Ausblenden")
					ok = False
		# im ersten Part zählen at / bar ab dem Anfang der Tabellenzeile; der Part beginnt erst mit dem Start-MIDI (lead)
		at_ms = round(at * 60000.0 / part["bpm"]) - part.get("lead", 0) if ok else 0
		if ok and at_ms < 0:
			errors.append(f"{name}: {what} liegt vor dem Start-MIDI (StartBit der Tabelle) - dort läuft der Song noch nicht")
			ok = False
		# carry mit einem len länger als der Part (Maniac, 18.10.2026: Blinder klingt 2 Takte aus, der letzte Part ist 1 Takt
		# lang - der Rest läuft im Schluss-Black weiter): das Ausklingen darf höchstens bis zum Ende des Parts danach reichen
		if ok and len_ms and not offset and spec.get("carry") is True and not every:
			end_ms = at_ms - (shape[0] if shape else 0) + len_ms
			nxt = part.get("_next")
			room = part["full_dur"] + (nxt["dur"] if nxt else 0)
			if end_ms > room:
				errors.append(f"{name}: {what} klingt bis {end_ms} ms nach Part-Beginn - mit carry darf er höchstens bis zum Ende "
							  f"des Parts danach reichen ({room} ms)")
				ok = False
		if ok and len_ms and amount and col and not bad:
			out.append({
				"every": int(every), "at_ms": at_ms, "len_ms": len_ms, "amount": amount, "col": col,
				"mask": " | ".join(DEVICE_MASKS[d] for d in devs) if devs else "DEV_ALL", "devs": devs, "shape": shape, "bar_text": bar_text,
				"carry": spec.get("carry") is True, "scheme_col": scheme_col, "casc": casc,
				"title": spec.get("title") is True,
			})
		# title: true (Wunsch des Users 19.10.2026, Maniac "rock intro"): läuft auf den Scroll-Geräten zu dieser Zeit noch
		# der Titel-Lauftext, leuchtet der Blinder dort HINTER der Schrift (title_blinder_calls, fxBlinderBehind)
		if not isinstance(spec.get("title", False), bool) or (spec.get("title") and ("every" in spec or "cascade" in spec)):
			errors.append(f"{name}: {what} title ist true oder false und gilt nur für einen einmaligen Blinder (ohne every, ohne cascade)")
		if not isinstance(spec.get("carry", False), bool) or (spec.get("carry") and "every" in spec):
			errors.append(f"{name}: {what} carry ist true oder false und gilt nur für einen einmaligen Blinder (ohne every)")
	return out, errors


def blinder_lead(b):
	"""So viele ms vor seinem Vollpunkt (at_ms) beginnt ein Blinder: Einblenden (attack) + Vorsprung der Kaskade."""
	return (b["shape"][0] if b["shape"] else 0) + (b["casc"]["lead_ms"] if b["casc"] else 0)


def blinder_extra_calls(b):
	"""Anmeldungen, die nach fxBlinder / fxBlinderShape zum selben Platz gehören: Kaskade und Schemafarbe."""
	calls = []
	if b["casc"]:
		calls.append(f"fxBlinderCascade({b['casc']['step_ms']}, FX_CASCADE({', '.join(map(str, b['casc']['steps']))}));")
	if b["scheme_col"]:
		calls.append("fxBlinderSchemeColor();")
	return calls


# PixMob-Armbänder im Publikum (pixmobShow.h, docs/PixMob-IR-Sender.html): pixmob: im Abschnitt, ein Befehl oder eine Liste.
#   pixmob: {at: 0, color: rot, release: 960}             -> einmal, at Beats ab Part-Beginn (oder bar: Taktnummer der Tabelle)
#   pixmob: {every: beat, color: weiss, chance: 32}        -> Raster bis zum Part-Ende (beat | half | bar | <Beats>), ab at
#   pixmob: [{bar: 20, color: blau}, {bar: 24, color: aus}] -> mehrere; color: aus = "Do Reset" (alle Bänder sofort aus)
# attack / sustain / release: Hüllkurve des Bands in ms - die Bänder kennen nur PIXMOB_TIMES; chance: Prozent der Bänder,
# die mitmachen (jedes würfelt selbst) - nur PIXMOB_CHANCES. at / bar nennt den Moment, in dem die Bänder aufleuchten:
# die Firmware beginnt das Senden um die Rahmendauer (30-50 ms) früher. Liegt dieser Moment so dicht am Part-Beginn, dass
# das Senden schon im Part davor beginnen muss, meldet pipeline_calls() den Befehl dort zusätzlich an (prevSent).
PIXMOB_TIMES = {0: "PIX_T0", 32: "PIX_T32", 96: "PIX_T96", 192: "PIX_T192", 480: "PIX_T480", 960: "PIX_T960",
				2400: "PIX_T2400", 3840: "PIX_T3840"}
PIXMOB_CHANCES = {100: "PIX_C100", 88: "PIX_C88", 67: "PIX_C67", 50: "PIX_C50", 32: "PIX_C32", 16: "PIX_C16",
				  10: "PIX_C10", 4: "PIX_C4"}
PIXMOB_OFF = ("aus", "off", "reset", "schwarz", "black")	# color: aus = Do Reset
PIXMOB_LEAD_MS = 60		# so dicht am Part-Beginn muss das Senden schon im Part davor beginnen (längster Rahmen ≈ 51 ms)
PIXMOB_MIN_EVERY_MS = 150	# kürzestes Raster: ein Rahmen dauert bis 50 ms, die zweite Lampe sendet 60 ms später


def pixmob_slots():
	"""So viele PixMob-Befehle kann ein Part haben: FX_PIXMOB_SLOTS aus definitions.h."""
	text = (SRC / "definitions.h").read_text(encoding="utf-8", errors="ignore")
	m = re.search(r"#define\s+FX_PIXMOB_SLOTS\s+(\d+)", text)
	if not m:
		raise SongError("FX_PIXMOB_SLOTS in definitions.h nicht gefunden")
	return int(m.group(1))


def pixmob_specs(part, song):
	"""Die PixMob-Befehle eines Parts (Schlüssel pixmob:), geprüft -> (Liste, Fehler). Jeder Eintrag:
	at_ms (Aufleuchten, ms ab Part-Beginn), every_ms (0 = einmal), reset (Do Reset), col (C++-Farbe), attack / sustain /
	release / chance (Namen der Firmware), text (Beschreibung für die Tabelle)."""
	sec = part["sec"]
	name = sec.get("name", "?")
	errors, out = [], []
	if "pixmob" not in sec:
		return out, errors
	specs = list(sec["pixmob"]) if isinstance(sec["pixmob"], list) else [sec["pixmob"]]
	allowed = ("at", "bar", "every", "color", "attack", "sustain", "release", "chance")
	for k, one in enumerate(specs):
		what = "pixmob" if len(specs) == 1 else f"pixmob {k + 1}"
		if not isinstance(one, dict):
			errors.append(f"{name}: {what} ist ein Befehl wie {{at: 0, color: rot}}, nicht '{one}'")
			continue
		unknown = [x for x in one if x not in allowed]
		if unknown:
			errors.append(f"{name}: {what} kennt nur {', '.join(allowed)} - unbekannt: {', '.join(map(str, unknown))}")
		ok = True
		at = one.get("at", 0)
		bar_text = ""
		if "bar" in one:
			b, von, bis = one["bar"], sec.get("_von"), sec.get("_bis")
			if "at" in one:
				errors.append(f"{name}: {what} hat at UND bar - bitte nur eins")
				ok = False
			elif von is None:
				errors.append(f"{name}: {what} bar geht nur in einem Part der Tabelle - dort at nehmen")
				ok = False
			elif isinstance(b, bool) or not isinstance(b, (int, float)) or not von <= b < bis:
				errors.append(f"{name}: {what} bar '{b}' liegt nicht in diesem Part (Takt {st.fmt(von).replace('.', ',')} "
							  f"bis vor {st.fmt(bis).replace('.', ',')})")
				ok = False
			else:
				at = round((b - von) * song.get("beats_per_bar", 4), 4)
				bar_text = f"Takt {st.fmt(b).replace('.', ',')} = "
		if isinstance(at, bool) or not isinstance(at, (int, float)) or at < 0:
			errors.append(f"{name}: {what} at ist der Zeitpunkt in Beats ab Part-Beginn (Zahl >= 0), nicht '{at}'")
			ok = False
		at_ms = round(at * 60000.0 / part["bpm"]) - part.get("lead", 0) if ok else 0
		if ok and at_ms < 0:
			errors.append(f"{name}: {what} liegt vor dem Start-MIDI (StartBit der Tabelle)")
			ok = False
		if ok and at_ms >= part["full_dur"]:
			errors.append(f"{name}: {what} liegt hinter dem Part-Ende ({part['full_dur']} ms)")
			ok = False
		every_ms = 0
		if "every" in one:
			beats = per_beats(one["every"], sec, song)
			every_ms = round(beats * 60000.0 / part["bpm"]) if beats else 0
			if not beats:
				errors.append(f"{name}: {what} every '{one['every']}' unbekannt - beat, half, bar oder Beats (Zahl > 0)")
				ok = False
			elif every_ms < PIXMOB_MIN_EVERY_MS:
				errors.append(f"{name}: {what} every ergibt {every_ms} ms - mindestens {PIXMOB_MIN_EVERY_MS} ms (ein Befehl dauert bis 50 ms, "
							  f"die zweite Lampe sendet 60 ms später)")
				ok = False
		color = str(one.get("color", "weiss")).strip()
		reset = color.lower() in PIXMOB_OFF
		col = None if reset else crgb(color)
		if not reset and col is None:
			errors.append(f"{name}: {what}-Farbe '{color}' unbekannt - aus, {', '.join(sorted(TEXT_COLORS))} oder ein CRGB-Ausdruck")
			ok = False
		if reset and (every_ms or any(x in one for x in ("attack", "sustain", "release", "chance"))):
			errors.append(f"{name}: {what} color: aus (Do Reset) gilt einmal und ohne attack / sustain / release / chance")
			ok = False
		env = {}
		for key, default in (("attack", 0), ("sustain", 96), ("release", 480)):
			v = one.get(key, default)
			if v not in PIXMOB_TIMES or isinstance(v, bool):
				errors.append(f"{name}: {what} {key} ist eine Zeit in ms, die die Bänder kennen: {', '.join(map(str, PIXMOB_TIMES))} - nicht '{v}'")
				ok = False
			env[key] = v
		chance = one.get("chance", 100)
		if chance not in PIXMOB_CHANCES or isinstance(chance, bool):
			errors.append(f"{name}: {what} chance ist ein Anteil in Prozent, den die Bänder kennen: {', '.join(map(str, PIXMOB_CHANCES))} - nicht '{chance}'")
			ok = False
		if not ok:
			continue
		if reset:
			text = f"PixMob-Bänder aus bei {bar_text}{at_ms} ms"
		else:
			text = (f"PixMob {color} " + (f"alle {every_ms} ms ab {bar_text}{at_ms} ms" if every_ms else f"bei {bar_text}{at_ms} ms")
					+ (f", {chance} % der Bänder" if chance != 100 else "")
					+ (f", {env['attack']} ms ein" if env["attack"] else "") + f", {env['sustain']} ms halten, {env['release']} ms aus")
		out.append({"at_ms": at_ms, "every_ms": every_ms, "reset": reset, "col": col,
					"attack": PIXMOB_TIMES.get(env["attack"]), "sustain": PIXMOB_TIMES.get(env["sustain"]),
					"release": PIXMOB_TIMES.get(env["release"]), "chance": PIXMOB_CHANCES.get(chance), "text": text})
	return out, errors


def pixmob_call(slot, p, at_ms, every_ms, prev_sent):
	"""Ein PixMob-Befehl als C++-Aufruf (fxPixmob / fxPixmobReset in pixmobShow.h)."""
	tail = ", true" if prev_sent else ""
	if p["reset"]:
		return f"fxPixmobReset({slot}, {at_ms}{tail});"
	return (f"fxPixmob({slot}, {at_ms}, {every_ms}, {p['col']}, {p['attack']}, {p['sustain']}, {p['release']}, "
			f"{p['chance']}{tail});")


def pixmob_calls(part, song):
	"""PixMob-Aufrufe eines Parts -> (C++-Zeilen ohne Einrückung, Beschreibungen, Fehler). Dazu kommen die Befehle des
	FOLGENDEN Parts, die so dicht an dessen Beginn liegen, dass das Senden schon hier beginnen muss (atMs hinter dem
	Part-Ende; im Folge-Part tragen sie prevSent = true und werden dort nur gesendet, wenn es noch pünktlich geht)."""
	own, errors = pixmob_specs(part, song)
	nxt = part.get("_next")
	early = [p for p in pixmob_specs(nxt, song)[0] if p["at_ms"] < PIXMOB_LEAD_MS] if nxt else []
	if not own and not early:
		return [], [], errors
	slots = pixmob_slots()
	if len(own) + len(early) > slots:
		errors.append(f"{part['sec'].get('name', '?')}: {len(own)} PixMob-Befehle + {len(early)} für den Beginn des Parts danach - "
					  f"möglich sind {slots} (FX_PIXMOB_SLOTS in definitions.h)")
		return [], [], errors
	prev_covers = part.get("_prev") is not None
	calls, infos = [], []
	for slot, p in enumerate(own):
		calls.append(pixmob_call(slot, p, p["at_ms"], p["every_ms"], prev_covers and p["at_ms"] < PIXMOB_LEAD_MS))
		infos.append(p["text"])
	for slot, p in enumerate(early, len(own)):
		calls.append(pixmob_call(slot, p, part["full_dur"] + p["at_ms"], 0, False))
		infos.append(f"PixMob-Befehl von '{nxt['sec'].get('name', '?')}' wird schon am Ende dieses Parts gesendet")
	return calls, infos, errors


def pipeline_calls(part, song, offset=0):
	"""Übergang und Modifikatoren eines Parts (fxPipeline.h) -> (C++-Zeilen, Beschreibungen, Fehler).
	transition: fade | {type: wipe, beats: 2}     fade_in / fade_out: <Beats>     dim: <Prozent>
	pulse: <Prozent> | {depth: 50, per: beat|half|bar|<Beats>}     gate: <pro Beat> | {per_beat: 2, duty: 30} | {per: <Beats>, duty: 50}
	tint: rot | {color: rot, amount: 40}     only: [guitar, LAMPE1] | {devices: [...], others: 15, fade: <Beats>}     span: [0, 50]
	soft: <Prozent> (weiche Farbwechsel, nur SCENE_COLORS / SCENE_COLORS_WAVE / SCENE_STAR / progStern / progSternNeu)     smooth: <Beats> (Nachleuchten)
	blinder: bar | {every: beat|half|bar|<Beats>, at: <Beats>, len: <Beats>, amount: 100, color: warm|weiss|scheme, devices: [...],
	                cascade: lr|rl|out|in | {dir|order: [...], step: <Beats>}} (ohne every: einmal bei at)
		at / bar = der Moment der VOLLEN Helligkeit. attack: <Beats> (blendet ein statt aufzuspringen - in den Beats VOR at / bar,
		notfalls schon im Part davor), hold: <Beats> (so lange voll hell, Standard 0) - der Rest von len klingt ab
		statt at auch bar: <Taktnummer der Tabelle> (z. B. 63.75 - das 'von takt' der Zwischenzeile mit dem Wunsch)
		mehrere Blinder in einem Part: eine Liste solcher Angaben, z. B. [{bar: 20, len: 2}, {bar: 23.75, len: 1}]
		title: true - ein einmaliger Blinder, der in die Zeit des Titel-Lauftexts fällt, leuchtet auf den Scroll-Geräten
		hinter der Schrift (fxBlinderBehind im Lauftext-case); ohne title bleibt die Matrix dort wie bisher dunkel
		carry: true - ein einmaliger Blinder, der am Part-Ende noch nicht ausgeklungen ist, klingt im Part danach zu Ende
	offset > 0: Rest-Part der Matrix nach dem Lauftext - ohne Übergang, FadeIn/Pulse/Gate rechnen ab dem Part-Beginn."""
	sec = part["sec"]
	name = sec.get("name", "?")
	bpm = round(part["bpm"])
	calls, infos, errors = [], [], []

	def as_dict(key, short, allowed):
		spec = sec[key]
		spec = dict(spec) if isinstance(spec, dict) else {short: spec}
		unknown = [k for k in spec if k not in allowed]
		if unknown:
			errors.append(f"{name}: {key} kennt nur {', '.join(allowed)} - unbekannt: {', '.join(map(str, unknown))}")
		return spec

	def beats_ms(key, beats):
		if isinstance(beats, bool) or not isinstance(beats, (int, float)) or beats <= 0:
			errors.append(f"{name}: {key} ist eine Länge in Beats (Zahl > 0), nicht '{beats}'")
			return None
		ms = round(beats * 60000.0 / part["bpm"])
		if not offset and ms > part["dur"]:
			errors.append(f"{name}: {key} ({ms} ms) ist länger als der Part ({part['dur']} ms)")
			return None
		return ms

	def pct(key, v):
		p = percent(v)
		if p is None:
			errors.append(f"{name}: {key} ist eine Angabe in Prozent (0..100), nicht '{v}'")
		return p

	if "transition" in sec:
		spec = as_dict("transition", "type", ("type", "beats"))
		typ = str(spec.get("type", "")).lower()
		if typ not in TRANSITIONS:
			errors.append(f"{name}: transition '{spec.get('type')}' unbekannt - {', '.join(TRANSITIONS)}")
		elif TRANSITIONS[typ]:
			ms = beats_ms("transition beats", spec.get("beats", 1))
			if ms and not offset:
				calls.append(f"fxTransition({TRANSITIONS[typ]}, {ms});")
				infos.append(f"Übergang {typ} {ms} ms")

	timed = False	# FadeIn/Pulse/Gate hängen an der Zeit seit Part-Beginn
	if "fade_in" in sec:
		ms = beats_ms("fade_in", sec["fade_in"])
		if ms and offset < ms:
			calls.append(f"fxFadeIn({ms});")
			infos.append(f"blendet {ms} ms ein")
			timed = True
	if "fade_out" in sec:
		ms = beats_ms("fade_out", sec["fade_out"])
		if ms:
			calls.append(f"fxFadeOut({ms});")
			infos.append(f"blendet die letzten {ms} ms aus")

	if "pulse" in sec:
		spec = as_dict("pulse", "depth", ("depth", "per"))
		depth = pct("pulse depth", spec.get("depth", 50))
		beats = per_beats(spec.get("per", "beat"), sec, song)
		if beats is None or float(beats) != int(beats) or beats > 255:
			errors.append(f"{name}: pulse per '{spec.get('per')}' unbekannt - beat, half, bar oder eine ganze Zahl (Beats pro Puls)")
		elif depth:
			calls.append(f"fxPulse({bpm}, {depth}" + (f", {int(beats)}" if beats != 1 else "") + ");")
			infos.append(f"pulsiert alle {int(beats)} Beat(s), Tiefe {spec.get('depth', 50)} %")
			timed = True

	if "gate" in sec:
		spec = as_dict("gate", "per_beat", ("per_beat", "duty", "per"))
		n, duty = spec.get("per_beat", 1), spec.get("duty", 50)
		# per: <Beats> = langsamer als der Beat: ein An/Aus-Schritt dauert so viele Beats (2 = Viertel an, Viertel aus)
		per = spec.get("per", 1)
		if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= 16:
			errors.append(f"{name}: gate per_beat ist eine ganze Zahl von 1 bis 16 (Blitze pro Beat), nicht '{n}'")
		elif isinstance(per, bool) or not isinstance(per, int) or not 1 <= per <= 16:
			errors.append(f"{name}: gate per ist die Länge eines An/Aus-Schritts in ganzen Beats (1 bis 16), nicht '{per}'")
		elif per > 1 and n != 1:
			errors.append(f"{name}: gate - entweder per_beat (Blitze pro Beat) oder per (Beats pro Blitz), nicht beides")
		elif isinstance(duty, bool) or not isinstance(duty, int) or not 1 <= duty <= 99:
			errors.append(f"{name}: gate duty ist der Hell-Anteil in Prozent (1..99), nicht '{duty}'")
		else:
			calls.append(f"fxGate({bpm}, {n}" + (f", {duty}, {per}" if per > 1 else f", {duty}" if duty != 50 else "") + ");")
			infos.append(f"Tor alle {per} Beats, {duty} % hell" if per > 1 else f"Tor {n}x pro Beat, {duty} % hell")
			timed = True

	if "dim" in sec:
		v = pct("dim", sec["dim"])
		if v is not None:
			calls.append(f"fxDim({v});")
			infos.append(f"Helligkeit {sec['dim']} %")

	if "tint" in sec:
		spec = as_dict("tint", "color", ("color", "amount"))
		col = crgb(spec.get("color", ""))
		amount = pct("tint amount", spec.get("amount", 50))
		if col is None:
			errors.append(f"{name}: tint-Farbe '{spec.get('color')}' unbekannt - {', '.join(sorted(TEXT_COLORS))} oder ein CRGB-Ausdruck")
		elif amount:
			calls.append(f"fxTint({col}, {amount});")
			infos.append(f"Farbstich {spec.get('color')} {spec.get('amount', 50)} %")

	if "only" in sec:
		spec = sec["only"] if isinstance(sec["only"], dict) else {"devices": sec["only"]}
		unknown = [k for k in spec if k not in ("devices", "others", "fade")]
		devs = spec.get("devices")
		devs = [devs] if isinstance(devs, str) else list(devs or [])
		bad = [str(d) for d in devs if d not in DEVICE_MASKS]
		others = pct("only others", spec.get("others", 0))
		# fade: <Beats> - der Rest springt nicht sofort auf others, sondern blendet ab Part-Beginn so lange weich dorthin
		# (dritter Parameter von fxMaskStage; ohne fade bleibt der Aufruf genau wie bisher)
		fade = beats_ms("only fade", spec["fade"]) if "fade" in spec else 0
		if unknown or bad or not devs:
			errors.append(f"{name}: only braucht Geräte aus {', '.join(DEVICE_MASKS)} (dazu others in Prozent, fade in Beats)"
						  + (f" - unbekannt: {', '.join(map(str, unknown)) or ', '.join(bad)}" if unknown or bad else ""))
		elif others is not None and fade is not None:
			mask = ' | '.join(DEVICE_MASKS[d] for d in devs)
			args = f", {others}, {fade}" if fade else (f", {others}" if others else "")
			calls.append(f"fxMaskStage({mask}{args});")
			infos.append(f"nur {', '.join(devs)}" + (f", Rest {spec['others']} %" if others else ", Rest aus")
						 + (f", der Rest blendet {fade} ms weich dorthin" if fade else ""))

	if "span" in sec:
		span = sec["span"]
		ab = [percent(v) for v in span] if isinstance(span, (list, tuple)) and len(span) == 2 else [None]
		if None in ab or ab[0] >= ab[1]:
			errors.append(f"{name}: span ist [von, bis] in Prozent entlang des Geräts, z. B. [0, 50] - nicht '{span}'")
		else:
			calls.append(f"fxMaskSpan({ab[0]}, {ab[1]});")
			infos.append(f"nur Bereich {span[0]}-{span[1]} % des Geräts")

	if "soft" in sec:
		v = sec["soft"]
		if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 100:
			errors.append(f"{name}: soft ist der weiche Anteil eines Farbschritts in Prozent (ganze Zahl 0..100), nicht '{v}'")
		elif v:
			calls.append(f"fxSoft({v});")
			infos.append(f"Farbwechsel weich ({v} % des Schritts)")

	# Blinder: die eigenen des Parts (blinder_specs) und dazu das Einblenden von Blindern des FOLGENDEN Parts, das vor
	# dessen Beginn liegt (z. B. Blinder auf die 1 mit attack). Die Firmware kennt je Part nur dessen eigene Anmeldungen,
	# deshalb wird so ein Blinder hier ein zweites Mal angemeldet - mit einem Zeitpunkt hinter dem Part-Ende, so dass in
	# diesem Part genau der Anfang des Einblendens läuft und der Folge-Part nahtlos weitermacht.
	own, errs = blinder_specs(part, song, offset)
	errors += errs
	nxt = part.get("_next")
	carry = [b for b in blinder_specs(nxt, song)[0] if blinder_lead(b) > b["at_ms"]] if nxt else []
	slots = blinder_slots() if own or carry else 0
	if own and len(own) + len(carry) > slots:
		errors.append(f"{name}: {len(own)} eigene Blinder + {len(carry)} Einblenden für den Part danach - möglich sind {slots} "
					  f"(FX_BLINDER_SLOTS in definitions.h)")
	carry = carry[:max(0, slots - len(own))]
	# Umgekehrt: ein einmaliger Blinder des Parts DAVOR mit carry: true, der an dessen Ende noch nicht ausgeklungen ist
	# (z. B. "Blinder über 1,5 Takte ausfaden", der Part endet aber nach 1,25 Takten), klingt hier zu Ende
	# (fxBlinderCarry). Ohne carry endet ein Blinder wie bisher mit seinem Part - so bleiben alle Songs, die vor dem
	# 09.10.2026 entstanden sind, unverändert.
	prev = part.get("_prev")
	tails = []
	if prev:
		for b in blinder_specs(prev, song)[0]:
			begin = b["at_ms"] - (b["shape"][0] if b["shape"] else 0)
			if b["carry"] and not b["every"] and begin + b["len_ms"] > prev["full_dur"]:
				tails.append(b)
	if own and len(own) + len(carry) + len(tails) > slots:
		errors.append(f"{name}: {len(own)} eigene Blinder + {len(carry)} Einblenden für den Part danach + {len(tails)} Ausklingen aus dem "
					  f"Part davor - möglich sind {slots} (FX_BLINDER_SLOTS in definitions.h)")
	tails = tails[:max(0, (slots or blinder_slots()) - len(own) - len(carry))]
	# PixMob-Automatik (pixmobShow.h): ein Blinder des Folge-Parts in dessen ersten PIXMOB_LEAD_MS ms muss schon HIER an
	# die Bänder gesendet werden (ein Befehl dauert bis 50 ms). Dafür wird er hier ohne Einblenden mit einem Zeitpunkt
	# hinter dem Part-Ende angemeldet - auf den LEDs bleibt er in diesem Part unsichtbar, die Lampe sendet ihn aber
	# rechtzeitig, und der Folge-Part erkennt ihn als schon gesendet. Ist kein Platz frei, entfällt das ohne Fehler
	# (der Blinder kommt dann auf den Bändern um die Rahmendauer zu spät).
	pix_only = [b for b in blinder_specs(nxt, song)[0] if b not in carry and blinder_lead(b) <= b["at_ms"] < PIXMOB_LEAD_MS] if nxt else []
	if not offset and pix_only:
		pix_only = pix_only[:max(0, blinder_slots() - len(own) - len(carry) - len(tails))]
	else:
		pix_only = []
	many = len(own) + len(carry) + len(tails) + len(pix_only) > 1
	for slot, b in enumerate(own):
		devs = b["devs"]
		if many:
			calls.append(f"fxBlinderSlot({slot});")		# ein einzelner Blinder bleibt ohne diesen Aufruf auf Platz 0, wie bisher
		if b["every"]:
			calls.append(f"fxBlinderBeat({bpm}, {b['every']}, {b['len_ms']}, {b['amount']}, {b['col']}, {b['mask']}, {b['at_ms']});")
			infos.append(f"Blinder alle {b['every']} Beat(s), {b['len_ms']} ms" + (f", nur {', '.join(devs)}" if devs else ""))
		else:
			calls.append(f"fxBlinder({b['at_ms']}, {b['len_ms']}, {b['amount']}, {b['col']}, {b['mask']});")
			infos.append(f"Blinder {'voll ' if b['shape'] and b['shape'][0] else ''}bei {b['bar_text']}{b['at_ms']} ms, {b['len_ms']} ms lang" + (f", nur {', '.join(devs)}" if devs else ""))
		if b["shape"]:
			attack, hold = b["shape"]
			calls.append(f"fxBlinderShape({attack}, {hold});")
			# at / bar ist der Moment der vollen Helligkeit: ein Einblenden läuft DAVOR, hold und Ausklingen danach
			infos.append((f"Blinder blendet in den {attack} ms davor ein" if attack else f"Blinder blendet {attack} ms ein")
						 + f", {hold} ms voll, {b['len_ms'] - attack - hold} ms aus")
		calls += blinder_extra_calls(b)
		if b["casc"]:
			infos.append(f"{b['casc']['text']} (das erste Gerät {b['casc']['lead_ms']} ms vor dem Vollpunkt)")
		if b["scheme_col"]:
			infos.append("Blinder in der Schemafarbe jedes Geräts")
		timed = True
	for slot, b in enumerate(carry, len(own)):
		if many:
			calls.append(f"fxBlinderSlot({slot});")
		# full_dur = Länge des ganzen Parts (auch im Rest-Part der Matrix, dessen Zeit per fxTimeOffset ab Part-Beginn zählt)
		calls.append(f"fxBlinder({part.get('full_dur', part['dur']) + b['at_ms']}, {b['len_ms']}, {b['amount']}, {b['col']}, {b['mask']});")
		if b["shape"]:
			calls.append(f"fxBlinderShape({b['shape'][0]}, {b['shape'][1]});")
		calls += blinder_extra_calls(b)		# eine Kaskade beginnt schon hier: die ersten Geräte gehen noch in diesem Part an
		infos.append(f"Blinder von '{nxt['sec'].get('name', '?')}' {'baut sich' if b['casc'] else 'blendet'} in den letzten {blinder_lead(b) - b['at_ms']} ms {'auf' if b['casc'] else 'ein'}"
					 + (f", nur {', '.join(b['devs'])}" if b["devs"] else ""))
		timed = True

	for slot, b in enumerate(tails, len(own) + len(carry)):
		attack, hold = b["shape"] or (0, b["len_ms"] // 2)	# ohne eigenen Verlauf: erste Hälfte voll (wie in der Firmware)
		gone = prev["full_dur"] - b["at_ms"]				# so lange vor diesem Part war der Moment der vollen Helligkeit
		if many:
			calls.append(f"fxBlinderSlot({slot});")
		calls.append(f"fxBlinder(0, {b['len_ms']}, {b['amount']}, {b['col']}, {b['mask']});")
		calls.append(f"fxBlinderShape({attack}, {hold});")
		calls.append(f"fxBlinderCarry({gone});")
		if b["scheme_col"]:
			calls.append("fxBlinderSchemeColor();")	# eine Kaskade braucht es hier nicht mehr: nach dem Vollpunkt klingen alle gleich aus
		infos.append(f"Blinder von '{prev['sec'].get('name', '?')}' klingt noch {b['at_ms'] - attack + b['len_ms'] - prev['full_dur']} ms aus"
					 + (f", nur {', '.join(b['devs'])}" if b["devs"] else ""))
		timed = True
	for slot, b in enumerate(pix_only, len(own) + len(carry) + len(tails)):
		calls.append(f"fxBlinderSlot({slot});")
		calls.append(f"fxBlinder({part.get('full_dur', part['dur']) + b['at_ms']}, {b['len_ms']}, {b['amount']}, {b['col']}, {b['mask']});")
		if b["shape"]:
			calls.append(f"fxBlinderShape({b['shape'][0]}, {b['shape'][1]});")
		if b["scheme_col"]:
			calls.append("fxBlinderSchemeColor();")
		infos.append(f"PixMob: Blinder von '{nxt['sec'].get('name', '?')}' geht schon am Ende dieses Parts an die Bänder")

	# Text liegt IMMER über allem (Regel des Users, 10.10.2026: "der Text muss IMMER ÜBER allem anderen liegen, damit
	# es gut sichtbar ist"): hat der Part einen Text über der Szene (text: {..., over: true}) und läuft in ihm irgendein
	# Blinder (eigener, Einblenden für den Part danach oder Ausklingen aus dem Part davor), liegen die Blinder auf der
	# Matrix von selbst UNTER dem Text (fxBlinderUnderText) - als heller Hintergrund statt als Überstrahlen. Die
	# anderen Geräte haben keine Ebene: dort blendet der Blinder wie immer.
	# blinder_under_text: true (Schlüssel aus der Zeit davor) verlangt dasselbe ausdrücklich und bleibt gültig.
	text_over = isinstance(sec.get("text"), dict) and sec["text"].get("over") is True
	if sec.get("blinder_under_text") and (sec["blinder_under_text"] is not True or not own):
		errors.append(f"{name}: blinder_under_text ist true und braucht einen blinder im selben Part")
	elif sec.get("blinder_under_text") or (text_over and (own or carry or tails)):
		calls.append("fxBlinderUnderText();")
		infos.append("Blinder liegt unter dem Text")

	if "smooth" in sec:
		ms = beats_ms("smooth", sec["smooth"])
		if ms:
			calls.append(f"fxSmooth({ms});")
			infos.append(f"leuchtet {ms} ms nach")

	# PixMob-Armbänder (nur Lampen mit HAS_PIXMOB_IR senden). Nicht im Rest-Part der Matrix (offset): die sendet nie.
	# pixmob_auto: false (im Abschnitt oder für den ganzen Song) schaltet die Automatik ab: Blinder, Strobo und
	# Lampen-Blitze gehen dann nicht von selbst an die Bänder, nur die pixmob:-Befehle.
	auto = sec.get("pixmob_auto", song.get("pixmob_auto", True))
	if not isinstance(auto, bool):
		errors.append(f"{name}: pixmob_auto ist true oder false, nicht '{auto}'")
	elif not auto and not offset:
		calls.append("fxPixmobAuto(false);")
		infos.append("PixMob-Automatik aus")
	if not offset:
		pcalls, pinfos, perrs = pixmob_calls(part, song)
		calls += pcalls
		infos += pinfos
		errors += perrs

	if offset and timed:
		calls.append(f"fxTimeOffset({offset});")
	return ["\t\t" + c for c in calls], infos, errors


def effect_token(expr):
	"""Woran man einen Effekt erkennt: der Szenenname bei scene(...), sonst der Funktionsname."""
	m = re.match(r"\s*(\w+)\s*\(\s*(\w+)?", str(expr))
	if not m:
		return None
	return m.group(2) if m.group(1) == "scene" and m.group(2) else m.group(1)


def layer_mod_calls(spec, part, sec, song, name, errors, prefix="fxLayer", label="overlay"):
	"""Schlüssel in overlay:, die nur die Ebene steuern (fxLayer... in fxPipeline.h) -> (C++-Aufrufe, Beschreibungen).
	Mit prefix="fxText", label="text" dieselben Schlüssel für die Text-Ebene."""
	bpm = round(part["bpm"])
	calls, infos = [], []

	def beats_ms(key, allow_zero=False):
		beats = spec[key]
		if isinstance(beats, bool) or not isinstance(beats, (int, float)) or beats < 0 or (beats == 0 and not allow_zero):
			errors.append(f"{name}: {label} {key} ist eine Angabe in Beats (Zahl {'>= 0' if allow_zero else '> 0'}), nicht '{beats}'")
			return None
		ms = round(beats * 60000.0 / part["bpm"])
		if ms > part["dur"]:
			errors.append(f"{name}: {label} {key} ({ms} ms) liegt hinter dem Part-Ende ({part['dur']} ms)")
			return None
		return ms

	def sub(key, short, allowed):
		v = spec[key]
		v = dict(v) if isinstance(v, dict) else {short: v}
		unknown = [k for k in v if k not in allowed]
		if unknown:
			errors.append(f"{name}: {label} {key} kennt nur {', '.join(allowed)} - unbekannt: {', '.join(map(str, unknown))}")
		return v

	start, end = 0, part["dur"]
	windows = []	# (von, bis) in ms je Zeitfenster - für die Prüfung von fade_in + fade_out unten
	if "windows" in spec:
		# windows: [[von, bis], [von, bis], [von]] - mehrere Zeitfenster in einem Part (Beats ab Part-Beginn, ohne bis =
		# bis zum Part-Ende). fade_in / fade_out gelten für jedes, außer für ein Fenster als {from, to, hard: true}
		# (springt hart an und aus). "bis" darf hinter dem Part-Ende liegen: dann steht die
		# Ebene bis zum Ende voll und blendet erst im nächsten Part aus (dort ein Fenster ab 0 eintragen).
		ws = spec["windows"]
		if "from" in spec or "to" in spec:
			errors.append(f"{name}: {label} windows und from/to zugleich - bitte nur eins")
		elif not isinstance(ws, list) or not 1 <= len(ws) <= LAYER_WINDOWS:
			errors.append(f"{name}: {label} windows ist eine Liste von 1 bis {LAYER_WINDOWS} Zeitfenstern [von, bis] in Beats, nicht '{ws}'")
		else:
			for slot, w in enumerate(ws):
				hard = False
				if isinstance(w, dict):
					bad = [k for k in w if k not in ("from", "to", "hard")]
					hard = w.get("hard") is True
					w = [w.get("from")] + ([w["to"]] if "to" in w else []) if not bad else None
				w = w if isinstance(w, list) else [w]
				ok = 1 <= len(w) <= 2 and all(isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0 for v in w)
				if not ok or (len(w) == 2 and w[1] <= w[0]):
					errors.append(f"{name}: {label} windows - Fenster '{w}' ist [von, bis] in Beats (bis hinter von) oder [von]")
					continue
				a = round(w[0] * 60000.0 / part["bpm"])
				b = round(w[1] * 60000.0 / part["bpm"]) if len(w) == 2 else 0
				if a >= part["dur"]:
					errors.append(f"{name}: {label} windows - Fenster ab {w[0]} Beats beginnt hinter dem Part-Ende ({part['dur']} ms)")
					continue
				if not hard:
					windows.append((a, b or part["dur"]))
				calls.append(f"{prefix}Window({a}" + (f", {b}" if b or slot or hard else "") + (f", {slot}" if slot or hard else "") + (", false" if hard else "") + ");")
				infos.append(f"Fenster {slot + 1}: ab {a} ms" + (f" bis {b} ms" + (" (blendet im nächsten Part aus)" if b > part["dur"] else "") if b else "")
							 + (", hart an und aus" if hard else ""))
	elif "from" in spec or "to" in spec:
		a = beats_ms("from", allow_zero=True) if "from" in spec else 0
		b = beats_ms("to") if "to" in spec else 0
		if a is not None and b is not None:
			if b and b <= a:
				errors.append(f"{name}: {label} to ({spec['to']} Beats) muss hinter from ({spec.get('from', 0)} Beats) liegen")
			elif a or b:
				start, end = a, b or part["dur"]
				calls.append(f"{prefix}Window({a}" + (f", {b}" if b else "") + ");")
				infos.append(f"ab {a} ms" + (f" bis {b} ms" if b else ""))

	fades = 0
	for key, fn, text in (("fade_in", prefix + "FadeIn", "baut sich {} ms auf"), ("fade_out", prefix + "FadeOut", "klingt {} ms ab")):
		if key in spec:
			ms = beats_ms(key)
			if ms:
				fades += ms
				calls.append(f"{fn}({ms});")
				infos.append(text.format(ms))
	if fades > min([b - a for a, b in windows] or [end - start]):
		errors.append(f"{name}: {label} fade_in + fade_out ({fades} ms) sind länger als das (kürzeste) Zeitfenster der Ebene ({min([b - a for a, b in windows] or [end - start])} ms)")

	if "pulse" in spec:
		p = sub("pulse", "depth", ("depth", "per"))
		depth = percent(p.get("depth", 50))
		beats = per_beats(p.get("per", "beat"), sec, song)
		if depth is None:
			errors.append(f"{name}: {label} pulse depth ist eine Angabe in Prozent (0..100), nicht '{p.get('depth')}'")
		elif beats is None or float(beats) != int(beats) or beats > 255:
			errors.append(f"{name}: {label} pulse per '{p.get('per')}' unbekannt - beat, half, bar oder eine ganze Zahl (Beats pro Puls)")
		elif depth:
			calls.append(f"{prefix}Pulse({bpm}, {depth}" + (f", {int(beats)}" if beats != 1 else "") + ");")
			infos.append(f"pulsiert alle {int(beats)} Beat(s), Tiefe {p.get('depth', 50)} %")

	if "gate" in spec:
		g = sub("gate", "per_beat", ("per_beat", "duty"))
		n, duty = g.get("per_beat", 1), g.get("duty", 50)
		if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= 16:
			errors.append(f"{name}: {label} gate per_beat ist eine ganze Zahl von 1 bis 16 (Blitze pro Beat), nicht '{n}'")
		elif isinstance(duty, bool) or not isinstance(duty, int) or not 1 <= duty <= 99:
			errors.append(f"{name}: {label} gate duty ist der Hell-Anteil in Prozent (1..99), nicht '{duty}'")
		else:
			calls.append(f"{prefix}Gate({bpm}, {n}" + (f", {duty}" if duty != 50 else "") + ");")
			infos.append(f"Tor {n}x pro Beat, {duty} % hell")

	if "under" in spec:
		v = percent(spec["under"])
		if v is None:
			errors.append(f"{name}: {label} under ist die Helligkeit des Effekts darunter in Prozent (0..100), nicht '{spec['under']}'")
		elif v != 255:
			calls.append(f"{prefix}Under({v});")
			infos.append(f"darunter {spec['under']} %")

	# outline: true - schwarzer Rand um alles, was die Ebene zeichnet (nur auf der Matrix; fxLayerOutline / fxTextOutline).
	# Gedacht für Text über hellem Bild oder über einem Blinder: die Buchstaben bleiben lesbar.
	# outline: <Farbe> (weiss, rot ... wie bei text color, oder ein CRGB-Ausdruck) - farbiger Rand statt eines schwarzen
	# (Wunsch zu "Billie Jean", 02.11.2026: roter Text mit weißem Rand auf Schwarz).
	if "outline" in spec:
		o = spec["outline"]
		if o is True:
			calls.append(f"{prefix}Outline();")
			infos.append("schwarzer Rand um die Schrift")
		elif o is False:
			pass
		elif crgb(o) is None:
			errors.append(f"{name}: {label} outline ist true/false oder eine Farbe ({', '.join(sorted(TEXT_COLORS))} oder CRGB-Ausdruck), nicht '{o}'")
		else:
			calls.append(f"{prefix}Outline({crgb(o)});")
			infos.append(f"Rand in {o} um die Schrift")
	return calls, infos


def overlay_code(part, song):
	"""overlay: eines Parts - ein zweiter Effekt über dem Effekt des Parts (fxLayerBegin/End in fxPipeline.h)
	-> (Zeilen vor dem Effekt, Zeilen danach, Beschreibung, Fehler, Aufrufe der Ebene).
	overlay: SCENE_SPARKLE | "progStrobo(${dur}, ${next}, ${beat}, CRGB::White)"
	overlay: {scene: ... | fx: "...", mode: add|max|over|mask|cut, amount: <Prozent>, span: [von, bis],
	          devices: {guitar: SCENE_... | "...", ...}}     ohne scene/fx läuft die Ebene nur auf den Geräten aus devices
	nur für die Ebene (der Effekt darunter bleibt): from / to: <Beats> (Zeitfenster) oder windows: [[von, bis], ...]
	(bis zu 4 Zeitfenster, eins auch als {from, to, hard: true}; bis darf hinter dem Part-Ende liegen), fade_in / fade_out: <Beats>,
	pulse: <Prozent> | {depth, per}, gate: <pro Beat> | {per_beat, duty}, under: <Prozent> (Effekt darunter dunkler),
	outline: true (schwarzer Rand um alles, was die Ebene zeichnet - nur auf der Matrix, für lesbaren Text) oder eine
	Farbe (outline: weiss = farbiger Rand)"""
	sec = part["sec"]
	name = sec.get("name", "?")
	spec = sec.get("overlay")
	if not spec:
		return [], [], None, [], []
	if not isinstance(spec, dict):
		spec = {"scene": spec} if str(spec).startswith("SCENE_") else {"fx": spec}
	errors = []
	unknown = [k for k in spec if k not in OVERLAY_KEYS]
	if unknown:
		errors.append(f"{name}: overlay kennt nur {', '.join(OVERLAY_KEYS)} - unbekannt: {', '.join(map(str, unknown))}")
	if spec.get("scene") and spec.get("fx"):
		errors.append(f"{name}: overlay hat scene UND fx - bitte nur eins")

	def call(v):
		v = str(v)
		if v.startswith("SCENE_"):
			return f"scene({v}, {part['dur']}, {part['next']}, {round(part['bpm'])});"
		try:
			return fill(v, part, song)
		except SongError as e:
			errors.append(f"{name}: overlay - {e}")
			return v

	default = call(spec["scene"]) if spec.get("scene") else call(spec["fx"]) if spec.get("fx") else None
	devices = spec.get("devices") or {}
	if not isinstance(devices, dict):
		errors.append(f"{name}: overlay devices ist eine Zuordnung Gerät: Effekt, z. B. {{matrix: SCENE_SPARKLE}}")
		devices = {}
	bad = [str(k) for k in devices if k not in DEVICE_KEYS]
	if bad:
		errors.append(f"{name}: overlay devices - unbekannter Geräteschlüssel {', '.join(bad)} (erlaubt: {', '.join(DEVICE_KEYS)})")
	ordered = sorted(((k, call(v)) for k, v in devices.items() if k in DEVICE_KEYS), key=lambda kv: list(DEVICE_KEYS).index(kv[0]))
	if default is None and not ordered:
		errors.append(f"{name}: overlay braucht scene, fx oder devices")

	mode = str(spec.get("mode", "add")).lower()
	if mode not in LAYER_MODES:
		errors.append(f"{name}: overlay mode '{spec.get('mode')}' unbekannt - {', '.join(LAYER_MODES)}")
	amount = percent(spec.get("amount", 100))
	if amount is None:
		errors.append(f"{name}: overlay amount ist eine Angabe in Prozent (0..100), nicht '{spec.get('amount')}'")
	span = spec.get("span", [0, 100])
	ab = [percent(v) for v in span] if isinstance(span, (list, tuple)) and len(span) == 2 else [None]
	if None in ab or ab[0] >= ab[1]:
		errors.append(f"{name}: overlay span ist [von, bis] in Prozent entlang des Geräts, z. B. [50, 100] - nicht '{span}'")
	mod_calls, mod_infos = layer_mod_calls(spec, part, sec, song, name, errors)
	if errors:
		return [], [], None, errors, []

	args = [LAYER_MODES[mode]]
	if amount != 255 or ab != [0, 255]:
		args.append(str(amount))
	if ab != [0, 255]:
		args += [str(ab[0]), str(ab[1])]

	guard = None if default else " || ".join(f"({DEVICE_KEYS[k]})" if len(ordered) > 1 else DEVICE_KEYS[k] for k, _ in ordered)
	pre = [f"#if {guard}"] if guard else []
	pre += ["\t\t" + c for c in mod_calls]
	pre.append("\t\tfxLayerBegin();")
	if ordered and (default or len(ordered) > 1):
		for j, (key, expr) in enumerate(ordered):
			pre += [f"#{'if' if j == 0 else 'elif'} {DEVICE_KEYS[key]}", f"\t\t{expr}"]
		if default:
			pre += ["#else", f"\t\t{default}"]
		pre.append("#endif")
	else:
		pre.append(f"\t\t{default or ordered[0][1]}")
	pre.append(f"\t\tfxLayerEnd({', '.join(args)});")
	post = ["\t\tfxLayerFlush();"]
	if guard:
		pre.append("#endif")
		post = [f"#if {guard}"] + post + ["#endif"]

	calls = ([default] if default else []) + [e for _, e in ordered]
	what = ", ".join(([effect_token(default)] if default else []) + [f"{k}: {effect_token(e)}" for k, e in ordered])
	info = f"Ebene {what} ({mode}" + (f", {spec['amount']} %" if "amount" in spec else "") + (f", Bereich {span[0]}-{span[1]} %" if "span" in spec else "") + "".join(", " + t for t in mod_infos) + ")"
	return pre, post, info, [], calls


def text_layer_code(part, song):
	"""text: {..., over: true} in einem Abschnitt, der auch ein overlay hat: der Text läuft auf den Matrix-Geräten in der
	eigenen Text-Ebene über Szene und Ebene (fxTextBegin/End in fxPipeline.h) -> (Zeilen vor dem Effekt, Zeilen danach)."""
	layer = part.get("text_layer")
	if not layer:
		return [], []
	guard = DEVICE_KEYS["matrix"]
	pre = [f"#if {guard}"] + ["\t\t" + c for c in layer["calls"]]
	pre += ["\t\tfxTextBegin();", "\t\t" + fill(layer["expr"], part, song), "\t\tfxTextEnd(255, FX_CUT);" if layer["cut"] else "\t\tfxTextEnd();", "#endif"]
	return pre, [f"#if {guard}", "\t\tfxLayerFlush();", "#endif"]


# Millisekunden als Zeit im Song: 81393 -> "1:21.393"
def fmt_time(ms):
	return f"{ms // 60000}:{(ms // 1000) % 60:02d}.{ms % 1000:03d}"


# Länge eines Abschnitts als Text für den Kommentar am case: "8 T" (Takte), "8 T+2 B" (Takte + Beats)
def section_length_text(sec, song):
	if "bars" in sec:
		return f"{sec['bars']} T" + (f"+{sec['beats']} B" if "beats" in sec else "")
	if "beats" in sec:
		return f"{sec['beats']} B"
	return ""


def matrix_widths():
	"""MATRIX_WIDTH je Scroll-Gerät aus definitions.h (#ifdef SCROLLMATRIX ... #else ...)."""
	text = (SRC / "definitions.h").read_text(encoding="utf-8", errors="ignore")
	m = re.search(r"#ifdef SCROLLMATRIX\s+#define MATRIX_WIDTH\s+(\d+).*?#else\s+#define MATRIX_WIDTH\s+(\d+)", text, re.S)
	if not m:
		raise SongError("MATRIX_WIDTH für SCROLLMATRIX/GITBOARD in definitions.h nicht gefunden")
	return {"SCROLLMATRIX": int(m.group(1)), "GITBOARD": int(m.group(2))}


# Der Lauftext am Songanfang: "Titel by Interpret" (oder scroll_title aus der show.yaml)
def scroll_title(song):
	return song.get("scroll_title") or (song["name"] + (f" by {song['artist']}" if song.get("artist") else ""))


def plan_scroll(song, timeline, width, start=0):
	"""Lauftext am Songanfang für ein Scroll-Gerät planen (wie in den handgeschriebenen Songs):
	- wait: Matrix bleibt erst schwarz, damit der Text genau an einer Part-Grenze endet
	- fill: Text läuft sofort, danach der Rest des laufenden Parts verkürzt (ab einem Beat), dann Wiedereinstieg
	Dauer eines Durchlaufs wie in progScrollText(): (MATRIX_WIDTH - 2 + 6 * Zeichen) * delay (in der Firmware:
	scrollTextMillis). Die geplante Dauer ist nie kürzer als ein Durchlauf, oft aber etwas länger (bis zum nächsten
	Beat oder zur Part-Grenze): progScrollText zeigt dann genau einen Durchlauf und bleibt den Rest dunkel - der Text
	fängt nicht noch einmal an.
	start > 0: derselbe Plan für einen Lauftext, der erst mitten im Song beginnt (trailer_entry: der Vorspann springt
	in den Song, die Matrix zeigt ab dort den Titel). start = Zeit im Song in ms, an der der Text losläuft. Die Längen
	im Ergebnis (wait, scroll) zählen ab start, fill_offset = wo im Rest-Part die Matrix wieder einsteigt."""
	text = scroll_title(song)
	delay = int(song.get("scroll_delay", 90))
	S = (width - 2 + 6 * len(text)) * delay
	T = start + S			# Zeit im Song, zu der ein Durchlauf fertig ist
	inner = timeline[1:-1]	# Grenzen, an denen die Matrix wieder einsteigen kann (nicht das End-BLACK)
	if not inner:
		raise SongError("Song zu kurz für den Lauftext")
	base = {"text": text, "delay": delay, "natural": S, "start": start, "_timeline": timeline}	# start/_timeline: für title_blinder_calls

	k = next((p for p in inner if p["start"] >= T), None)
	if k is not None and k["start"] - T <= SCROLL_MAX_WAIT_MS:
		wait = k["start"] - T
		if wait < 50:	# progBlack mit ~0 ms vermeiden -> Text minimal länger laufen lassen
			return dict(base, mode="wait", wait=0, scroll=k["start"] - start, join=k)
		return dict(base, mode="wait", wait=wait, scroll=S, join=k)

	# Part, in dem der Text endet; Ende auf den nächsten Beat dieses Parts runden (Beat-Phase bleibt korrekt)
	idx = max(i for i, p in enumerate(timeline[:-1]) if p["start"] <= T)
	j = timeline[idx]
	beat = 60000.0 / j["bpm"]
	end_j = j["start"] + j["dur"]
	s2 = round(j["start"] + -(-(T - j["start"]) // beat) * beat)
	nxt = timeline[idx + 1]
	if end_j - s2 < beat:
		return dict(base, mode="wait", wait=0, scroll=end_j - start, join=nxt)
	return dict(base, mode="fill", scroll=s2 - start, fill_part=j, fill_dur=end_j - s2, fill_offset=s2 - j["start"], join=nxt)


def text_is_cut(spec):
	"""text: {..., color: schwarz} - ausgestanzter Text"""
	return isinstance(spec, dict) and str(spec.get("color", "")).strip().lower() in TEXT_CUT_COLORS


def text_gradient_call(part, song):
	"""gradient: im text: eines Parts -> (Anmeldung "fxTextGradient(...);", Beschreibung) oder (None, "") ohne gradient.
	Formen: gradient: scheme | rainbow | party | <Paletten-ID>   oder ausführlich
	{palette: scheme, dir: h|v|diag|letters, per: beat|half|bar|<Beats>} - per = so lange wandert der Verlauf einmal
	durch die Schrift; ohne per steht er still."""
	sec = part["sec"]
	name = sec.get("name", "?")
	text = sec["text"]
	if not isinstance(text, dict) or "gradient" not in text:
		return None, ""
	spec = text["gradient"]
	spec = dict(spec) if isinstance(spec, dict) else {"palette": spec}
	unknown = [k for k in spec if k not in ("palette", "dir", "per")]
	if unknown:
		raise SongError(f"{name}: text gradient kennt nur palette, dir, per - unbekannt: {', '.join(map(str, unknown))}")
	if "color" in text:
		raise SongError(f"{name}: text hat color und gradient zugleich - bitte nur eins (gradient färbt die Schrift selbst)")
	pal = spec.get("palette", "scheme")
	if isinstance(pal, int) and not isinstance(pal, bool) and pal in TEXT_GRADIENT_PALETTE_IDS:
		pal_id = str(pal)
	else:
		pal_id = TEXT_GRADIENTS.get(str(pal).strip().lower())
	if pal_id is None:
		raise SongError(f"{name}: text gradient palette '{pal}' unbekannt - {', '.join(sorted(TEXT_GRADIENTS))} "
						f"oder eine Paletten-ID von progPalette ({', '.join(map(str, TEXT_GRADIENT_PALETTE_IDS))})")
	d = str(spec.get("dir", "h")).strip().lower()
	if d not in TEXT_GRADIENT_DIRS:
		raise SongError(f"{name}: text gradient dir '{spec.get('dir')}' unbekannt - {', '.join(sorted(TEXT_GRADIENT_DIRS))}")
	ms = 0
	if "per" in spec:
		beats = per_beats(spec["per"], sec, song)
		if beats is None:
			raise SongError(f"{name}: text gradient per '{spec['per']}' unbekannt - beat, half, bar oder eine Zahl (Beats je Durchlauf)")
		ms = round(beats * 60000.0 / part["bpm"])
	info = f"Farbverlauf {pal} ({d}" + (f", wandert in {ms} ms" if ms else "") + ")"
	return f"fxTextGradient({pal_id}, {TEXT_GRADIENT_DIRS[d]}" + (f", {ms}" if ms else "") + ");", info


def text_call(part, song, widths):
	"""text: eines Parts -> (Aufruf für die Matrix-Geräte mit ${dur}/${next}, Beschreibung für die Timeline).
	Formen: "FUN" | "THEY JUST WANNA" (ein Wort pro Beat) | {words: ..., per: beat|half|bar|<Beats>, color: ...}
	(ein Wort mit "*Zahl" am Ende bleibt so viele per stehen: "THIS IS NOT ENOUGH*5"; flash: true = die Wörter
	blitzen auf und klingen ab wie die Lampen, statt hart an- und auszugehen)
	| {scroll: ..., color: ...} (Lauftext, endet genau am Part-Ende). gradient: statt color: färbt die Schrift mit einem
	Farbverlauf (text_gradient_call). over: true legt den Text über die laufende
	Szene, statt sie auf der Matrix zu ersetzen - auch zusammen mit overlay: (dann liegt der Text über beidem).
	color: schwarz (nur mit over: true) stanzt den Text aus: die Buchstaben sind dunkel, die Szene leuchtet drumherum."""
	sec = part["sec"]
	name = sec.get("name", "?")
	spec = sec["text"]
	if not isinstance(spec, dict):
		spec = {"words": spec}
	unknown = [k for k in spec if k not in ("words", "scroll", "per", "color", "gradient", "over", "flash") + (LAYER_MOD_KEYS if spec.get("over") is True else ())]
	if not isinstance(spec.get("over", False), bool):
		raise SongError(f"{name}: text over ist true oder false")
	if unknown or ("words" in spec) == ("scroll" in spec):
		raise SongError(f"{name}: text braucht genau eins von words/scroll (dazu per, color, gradient, over, flash)"
						+ (f" - unbekannt: {', '.join(unknown)}" if unknown else ""))
	scroll = "scroll" in spec
	txt = " ".join(str(spec["scroll"] if scroll else spec["words"]).split())
	bad = sorted({c for c in txt if not 32 <= ord(c) < 127})
	if not txt or bad:
		raise SongError(f"{name}: text " + (f"enthält Zeichen, die die Matrix-Schrift nicht kann: {' '.join(bad)} "
						"(nur ASCII, also ae/oe/ue statt Umlaut)" if bad else "ist leer"))
	lit = '"' + txt.replace("\\", "\\\\").replace('"', '\\"') + '"'

	color = ""
	cut = text_is_cut(spec)
	if cut:
		if spec.get("over") is not True:
			raise SongError(f"{name}: schwarzer Text (color: {spec['color']}) braucht over: true - ohne Szene darunter ist er nicht zu sehen")
		color = ", CRGB::White"	# gezeichnet wird weiß, die Ebene stanzt die Buchstaben aus (FX_CUT)
	elif spec.get("color"):
		c = crgb(spec["color"])
		if c is None:
			raise SongError(f"{name}: text-Farbe '{spec['color']}' unbekannt - {', '.join(sorted(TEXT_COLORS))}, schwarz (ausgestanzt, nur mit over) oder ein CRGB-Ausdruck")
		color = ", " + c

	# flash: true - die Wörter blitzen auf und klingen ab wie die Lampen im Beat-Blitz (letzter Parameter von progText)
	flash = spec.get("flash", False)
	if not isinstance(flash, bool):
		raise SongError(f"{name}: text flash ist true oder false")
	if scroll:
		if "per" in spec or flash:
			raise SongError(f"{name}: per und flash gelten nur für words, nicht für scroll")
		return f"progTextScroll({lit}, ${{dur}}, ${{next}}{color})", f'Lauftext "{txt}", endet am Part-Ende'

	per = spec.get("per", "beat")
	beats = per_beats(per, sec, song)
	if beats is None:
		raise SongError(f"{name}: text per '{per}' unbekannt - beat, half, bar oder eine Zahl (Beats pro Wort)")
	ms = round(beats * 60000.0 / part["bpm"])
	# Ein Wort mit "*Zahl" am Ende bleibt so viele Zeitfenster (per) stehen: "ENOUGH*5" = 5 Beats bei per: beat.
	# Die Angabe geht unverändert in den Aufruf, progText (fxText.cpp) wertet sie aus; hier wird sie nur für die
	# Breitenprüfung und die Ausgabe vom Wort getrennt.
	words, holds = [], []
	for w in txt.split():
		m = re.fullmatch(r"(.+)\*(\d+)", w)
		if m and int(m.group(2)) < 1:
			raise SongError(f"{name}: text '{w}' - die Länge hinter * ist eine ganze Zahl ab 1 (so viele per bleibt das Wort stehen)")
		words.append(m.group(1) if m else w)
		holds.append(int(m.group(2)) if m else 1)
	shown = txt.replace("_", " ")	# so steht es auf der Matrix: der Unterstrich ist ein festes Leerzeichen
	# Bis wann ist der Text überhaupt zu sehen? Bis zum Part-Ende, oder bis zum Ende seines Zeitfensters (over + to:).
	seen_ms = part["dur"]
	if spec.get("over") is True and isinstance(spec.get("to"), (int, float)) and not isinstance(spec.get("to"), bool):
		seen_ms = min(seen_ms, round(spec["to"] * 60000.0 / part["bpm"]))
	if len(words) == 1 and holds[0] == 1 and ms - ms // 4 >= seen_ms:
		# das Wort ist drei Viertel seines Zeitfensters (per) zu sehen - reicht das bis zum Ende, steht es durchgehend
		info = f'"{shown}": steht durchgehend, ohne Pulsieren'
	elif all(h == 1 for h in holds):
		info = f'"{shown}": ' + ("pulsiert" if len(words) == 1 else f"{len(words)} Wörter, eins") + f" alle {ms} ms"
	else:
		info = (f'"{" ".join(words)}": ' + ", ".join(f"{w} {h} x" for w, h in zip(words, holds))
				+ f" {ms} ms, ein Durchlauf {sum(holds) * ms} ms")
	longest = max(len(w) for w in words)
	wide = [d for d, w in widths.items() if longest * 6 - 1 > w]
	if wide:
		info += f" - ACHTUNG: '{max(words, key=len)}' passt nicht auf {', '.join(wide)}, läuft dort als Lauftext"
	if flash:
		color = (color or ", CRGB::Black") + ", true"	# die Farbe muss dann dastehen; Black = Schemafarben
		info += ", blitzt auf und klingt ab (flash)"
	return f"progText({lit}, ${{dur}}, ${{next}}, {ms}{color})", info


def apply_texts(song, timeline):
	"""text: der Parts als Override für die Matrix-Geräte eintragen (Tails haben ihr eigenes text: oder keins)."""
	widths = matrix_widths()
	for part in timeline:
		sec = part["sec"]
		if "text" not in sec:
			continue
		# Farbverlauf in der Schrift: eigene Anmelde-Zeile oben im case (gen_function), gilt für jede der drei Formen unten
		part["text_gradient"], grad_info = text_gradient_call(part, song)
		if isinstance(sec["text"], dict) and sec["text"].get("over"):
			# Text als Ebene über der Szene: die Matrix spielt ihre Szene weiter
			expr, info = text_call(part, song, widths)
			info += (", " + grad_info) if grad_info else ""
			cut = text_is_cut(sec["text"])
			layer_mods = {k: sec["text"][k] for k in LAYER_MOD_KEYS if k in sec["text"]}	# z. B. under: Szene gedimmt, Text voll hell
			if not cut:
				layer_mods.setdefault("under", TEXT_OVER_UNDER)	# über einer hellen Szene ist Text sonst nicht lesbar
			if sec.get("overlay"):
				# die Ebene ist schon belegt: der Text bekommt die eigene Text-Ebene und liegt über Szene und overlay
				errors = []
				calls, infos = layer_mod_calls(layer_mods, part, sec, song, sec.get("name", "?"), errors, prefix="fxText", label="text")
				if errors:
					raise SongError("\n".join(errors))
				part["text_layer"] = {"expr": expr, "calls": calls, "cut": cut}
				part["text_info"] = info + (" (ausgestanzt aus Szene und Ebene" if cut else " (über Szene und Ebene") + "".join(", " + t for t in infos) + ")"
				continue
			part["text_info"] = info + (" (ausgestanzt aus der Szene)" if cut else " (über der Szene)")
			part["sec"] = dict(sec, overlay=dict({"devices": {"matrix": expr}, "mode": "cut" if cut else "over"}, **layer_mods))
			continue
		devices = dict(sec.get("devices") or {})
		clash = [k for k in MATRIX_KEYS if k in devices]
		if clash:
			raise SongError(f"{sec.get('name')}: text und devices.{clash[0]} zugleich - bitte nur eins für die Matrix")
		devices["matrix"], part["text_info"] = text_call(part, song, widths)
		part["text_info"] += (", " + grad_info) if grad_info else ""
		part["sec"] = dict(sec, devices=devices)


def device_call(part, song, device):
	"""Aufruf für ein bestimmtes Gerät: Einzelgerät > Geräteklasse > Szene/fx."""
	devices = part["sec"].get("devices") or {}
	for key in (device, "matrix"):
		if key in devices:
			return fill(devices[key], part, song)
	return default_call(part, song)


def title_blinder_calls(song, device, plan, begin):
	"""Blinder mit title: true, deren Moment der vollen Helligkeit in den Titel-Lauftext dieses Scroll-Geräts fällt, als
	Anmeldungen für den case des Lauftexts (Wunsch des Users 19.10.2026, Maniac "rock intro": der Blinder kam auf der
	Matrix nicht, weil dort noch der Titel lief). begin = Zeit im Song, zu der dieser case beginnt; die Zeitpunkte
	werden darauf umgerechnet. fxBlinderBehind legt sie HINTER die Schrift (nur dunkle LEDs leuchten auf). Ohne
	title: true kommt hier nichts dazu - alle anderen Songs bleiben unverändert."""
	end = begin + plan["scroll"]
	found = []	# Paare (Zeitpunkt ab case-Beginn, Blinder)
	for p in plan["_timeline"]:
		if p["start"] >= end or p["start"] + p["dur"] <= begin:
			continue	# Part liegt nicht in der Zeit des Lauftexts
		for b in blinder_specs(p, song)[0]:
			at = p["start"] + b["at_ms"] - begin	# Moment der vollen Helligkeit, ms ab Beginn des Lauftext-case
			if b["title"] and 0 <= at < end - begin and (not b["devs"] or device in b["devs"]):
				found.append((at, b))
	calls = []
	for slot, (at, b) in enumerate(found[:blinder_slots()]):
		if len(found) > 1:
			calls.append(f"\t\tfxBlinderSlot({slot});")	# mehrere Blinder: jeder auf seinem eigenen Platz
		calls.append(f"\t\tfxBlinder({at}, {b['len_ms']}, {b['amount']}, {b['col']}, {b['mask']});\t// title: hinter dem Lauftext")
		if b["shape"]:
			calls.append(f"\t\tfxBlinderShape({b['shape'][0]}, {b['shape'][1]});")
		if b["scheme_col"]:
			calls.append("\t\tfxBlinderSchemeColor();")
	if calls:
		calls.append("\t\tfxBlinderBehind();")	# nur die dunklen LEDs: die Schrift bleibt davor stehen
	return calls


def scroll_code(song, device, plan, wait_case=1, fill_case=2):
	"""(Zeilen für case 0 dieses Geräts, Zusatz-cases 1/2). wait_case / fill_case: die Nummern der Zusatz-cases -
	am Songanfang 1 und 2, beim Einstieg aus einem Vorspann (trailer_entry_lines) freie Nummern hinter dem Part."""
	title = plan["text"].replace('"', '\\"')

	def scroll(dur, nxt):
		return (f'\t\tprogScrollText("{title}", {dur}, {plan["delay"]}, getRandomColor(), {nxt});'
				f'\t// 1 Durchlauf = {plan["natural"]} ms')

	join = plan["join"]
	head, extra = [], []
	if plan["mode"] == "wait" and plan["wait"] == 0:
		head += title_blinder_calls(song, device, plan, plan["start"])
		head.append(scroll(plan["scroll"], join["case"]) + f", Einstieg case {join['case']}")
	elif plan["mode"] == "wait":
		head.append(f"\t\tprogBlack({plan['wait']}, {wait_case});\t// Lauftext verzögern, damit er genau an case {join['case']} endet")
		extra += [f"\tcase {wait_case}:\t// Lauftext bis {fmt_time(join['start'])}, Einstieg case {join['case']}"]
		extra += title_blinder_calls(song, device, plan, plan["start"] + plan["wait"])	# der Lauftext beginnt erst nach dem Warten
		extra += [scroll(plan["scroll"], join["case"]), "\t\tbreak;"]
	else:
		fp = dict(plan["fill_part"], dur=plan["fill_dur"], next=join["case"])
		head += title_blinder_calls(song, device, plan, plan["start"])
		head.append(scroll(plan["scroll"], fill_case))
		off = plan["fill_offset"]	# so viel vom Rest-Part ist schon vorbei, wenn die Matrix einsteigt
		extra.append(f"\tcase {fill_case}:\t// Rest von '{fp['sec'].get('name')}' ab {fmt_time(plan['fill_part']['start'] + off)}, Einstieg case {join['case']}")
		extra += scheme_lines(fp, song, off)	# Farbwanderung synchron zu den anderen Geräten
		extra += pipeline_calls(fp, song, off)[0]
		extra +=["\t\t" + device_call(fp, song, device), "\t\tbreak;"]
	return head, extra


# Schreibt die C++-Funktion des Songs. Alles wird als Liste von Textzeilen gesammelt ("lines") und am Ende mit
# Zeilenumbrüchen verbunden. "\t" ist ein Tabulator (Einrückung), "{{" ergibt in einem f"..."-Text eine "{".
# Aufbau je Part: case-Zeile mit Kommentar -> Farbschema -> Ausgabestufe (fx...) -> Ebenen-Beginn ->
# Aufruf (ggf. je Gerät verschieden über #if/#elif/#else) -> Ebenen-Ende -> break.
def gen_function(song, timeline, end_case):
	fn = song["function"]
	lines = []
	bpm = song["bpm"]
	lines.append(f"//#{song['id']} {song['name']}" + (f" - {song['artist']}" if song.get("artist") else "")
				 + f"  {bpm} BPM  midi_offset {offset_text(song)}  (generiert aus songs/{song['_dir']}: {TABLE_FILE} + {song['_show'] or '-'})")
	lines.append(f"void {fn}() {{")
	lines.append("")
	if song.get("_marker_inline"):
		lines.append(f"\t// Marker einzelner Parts (markers.parts in {SHOW_FILE}), läuft nach setMarkerLEDs()")
		lines += song["_marker_inline"] + [""]
	if song.get("scheme"):
		lines.append(f"\tsetColorScheme({song['scheme']});\t// Default für alle Parts")
		lines.append("")
	lines.append("\tswitch (prog) {")
	lines.append("")

	plans = song.get("_scroll_plans") or {}

	for i, part in enumerate(timeline):
		sec = part["sec"]
		comment = f"{sec.get('name', '')}  {section_length_text(sec, song)}  {part['dur']}ms  @{fmt_time(part['start'])}"
		if sec.get("why"):
			comment += f"  -- {sec['why']}"
		lines.append(f"\tcase {part['case']}:\t// {comment}")

		lines += scheme_lines(part, song)
		lines += pipeline_calls(part, song)[0]
		if part.get("text_gradient"):	# Farbverlauf in der Schrift (wird nur von progText / progTextScroll ausgewertet)
			lines.append("		" + part["text_gradient"])

		call = default_call(part, song)
		devices = sec.get("devices") or {}
		layer_pre, layer_post = overlay_code(part, song)[:2] if i > 0 else ([], [])
		text_pre, text_post = text_layer_code(part, song) if i > 0 else ([], [])
		if layer_post == ["\t\tfxLayerFlush();"]:
			text_post = []	# die Ebene gibt schon auf allen Geräten aus
		lines += text_pre + layer_pre

		if i == 0 and plans:
			# Songanfang: Scroll-Geräte zeigen den Titel, alle anderen sind schwarz
			extras = []
			for j, (dev, plan) in enumerate(plans.items()):
				head, extra = scroll_code(song, dev, plan)
				lines.append(f"#{'if' if j == 0 else 'elif'} defined({dev})")
				lines += head
				extras.append((dev, extra))
			lines += ["#else", f"\t\t{call}", "#endif", "\t\tbreak;", ""]
			for dev, extra in extras:
				if extra:
					lines += [f"#if defined({dev})"] + extra + ["#endif", ""]
			continue

		if devices:
			ordered = sorted(devices.items(), key=lambda kv: list(DEVICE_KEYS).index(kv[0]))
			for j, (key, expr) in enumerate(ordered):
				lines.append(f"#{'if' if j == 0 else 'elif'} {DEVICE_KEYS[key]}")
				lines.append(f"\t\t{fill(expr, part, song)}")
			lines.append("#else")
			lines.append(f"\t\t{call}")
			lines.append("#endif")
		else:
			lines.append(f"\t\t{call}")
		lines += layer_post + text_post
		lines.append("\t\tbreak;")
		lines.append("")
		if song.get("_entry") and song["_entry"]["part"] is part:
			lines += trailer_entry_lines(song, song["_entry"])

	lines.append(f"\tcase {end_case}:")
	lines.append("\t\tclearAll();")
	if song.get("_next"):
		# Vorspann: ohne Pause weiter in den eigentlichen Song. Nicht über switchToSong() - das würde die Bund-Marker
		# abschalten und den Song von vorn beginnen; so geht es direkt in den Part hinter dessen Intro.
		nx = song["_next"]
		lines.append(f"\t\tsongID = {nx['id']};\t// weiter in #{nx['id']} {nx['name']} (songs/{nx['dir']}, trailer_entry)")
		lines.append(f"\t\tswitchToPart({nx['const']});\t// Konstante aus songs_generated.h: Matrix-Geräte zeigen dort erst den Titel-Lauftext")
	else:
		lines.append("\t\tswitchToSong(0);\t// SongID 0 == DEFAULT loop")
	lines.append("\t\tbreak;")
	lines.append("\t}")
	lines.append("}")
	return "\n".join(lines)


#==================================================================
#=========== Prüfen ===============================================
#==================================================================

# Alle Namen mit einem bestimmten Anfang aus einer Header-Datei sammeln, z.B. alle SCENE_... aus scenes.h.
# So kennt der Generator die gültigen Szenen und Farbschemata, ohne dass man sie hier doppelt pflegen muss.
def enum_names(path, prefix):
	return set(re.findall(r"\b(" + prefix + r"[A-Z0-9_]+)\b", path.read_text(encoding="utf-8", errors="ignore")))


# Die Namen aller in den Headern deklarierten Funktionen: damit wird geprüft, ob ein fx:-Aufruf in der
# show.yaml einen Effekt nennt, den es wirklich gibt.
def known_functions():
	names = set()
	for h in ["FXprograms.h", "fxBase.h", "guitarShapeFX.h", "scenes.h", "matrixFunctions.h", "functions.h", "colorSchemes.h"]:
		p = SRC / h
		if p.exists():
			names |= set(re.findall(r"^\s*[\w:<>]+\s*\*?\s+(\w+)\s*\(", p.read_text(encoding="utf-8", errors="ignore"), re.M))
	return names


def main_cases(lines):
	"""{Song-ID: (erste, letzte+1 Zeile)} der aktiven cases im switch (songID) von showEngine.cpp."""
	s = next((i for i, l in enumerate(lines) if "switch (songID)" in l), None)
	if s is None:
		raise SongError("switch (songID) in showEngine.cpp nicht gefunden")
	cases, cur = {}, None
	for i in range(s + 1, len(lines)):
		st = lines[i].strip()
		m = re.match(r"case (\d+):", st)
		if m or st.startswith("default:"):
			if cur is not None:
				cases[cur[0]] = (cur[1], i)
			if not m:
				break
			cur = (int(m.group(1)), i)
	return cases


# showEngine.cpp (Song-Verteiler) als Liste von Zeilen
def main_lines():
	return ENGINE_CPP.read_text(encoding="utf-8").split("\n")


def handwritten_songs(lines=None):
	"""{Song-ID: Funktionsname} der handgeschriebenen Songs im Song-Verteiler (showEngine.cpp) - egal ob noch aktiv oder schon durch
	einen generierten ersetzt (dann steht der alte Aufruf auskommentiert direkt über dem generierten)."""
	lines = lines or main_lines()
	out = {}
	for cid, (a, b) in main_cases(lines).items():
		for i in range(a + 1, b):
			m = CALL_RE.match(lines[i])
			if not m:
				continue
			if not m.group(2).startswith("gen_"):
				out[cid] = m.group(2)
			else:
				old = OLD_CALL_RE.match(lines[i - 1])
				if old:
					out[cid] = old.group(1)
			break
	return out


def bind_main(lines, frags):
	"""Generierte Songs in den switch (songID) einbinden (Zeilenliste von showEngine.cpp, wird verändert):
	- gibt es den case schon (alter, handgeschriebener Song): alten Aufruf auskommentieren, generierten darunter
	- sonst: neuer case hinter dem Marker GENERATED SONGS
	- generierte Aufrufe ohne Song-Ordner wieder entfernen (alter Aufruf wird wieder aktiv)"""
	want = {f["id"]: f["function"] for f in frags}
	changed = True
	while changed:
		changed = False
		for cid, (a, b) in main_cases(lines).items():
			for i in range(a + 1, b):
				m = CALL_RE.match(lines[i])
				if not (m and m.group(2).startswith("gen_")) or want.get(cid) == m.group(2):
					continue
				if OLD_CALL_RE.match(lines[i - 1]):
					lines[i - 1] = re.sub(r"//\s*", "", lines[i - 1], count=1)
					del lines[i]
				else:
					end = next(k for k in range(i, b) if lines[k].strip().startswith("break;"))
					del lines[a:end + 1]
				changed = True
				break
			if changed:
				break
	for cid, fn in sorted(want.items(), reverse=True):
		cases = main_cases(lines)
		new = f"\t\t\t{fn}(); {TAG}"
		if cid in cases:
			a, b = cases[cid]
			calls = [i for i in range(a + 1, b) if CALL_RE.match(lines[i])]
			gen = [i for i in calls if CALL_RE.match(lines[i]).group(2).startswith("gen_")]
			if gen:
				lines[gen[0]] = new
			elif calls:
				for i in calls:
					ind = CALL_RE.match(lines[i]).group(1)
					lines[i] = ind + "//" + lines[i][len(ind):]
				lines.insert(calls[-1] + 1, new)
			else:
				raise SongError(f"showEngine.cpp: case {cid} hat keinen Funktionsaufruf")
		else:
			k = next((i for i, l in enumerate(lines) if MARK_BEGIN in l), None)
			if k is None:
				raise SongError(f"Marker '{MARK_BEGIN}' fehlt in showEngine.cpp")
			lines[k + 1:k + 1] = [f"\t\tcase {cid}:", new, "\t\t\tbreak;"]
	return lines


def old_function_body(name):
	"""[(Zeilennummer, Zeile)] der handgeschriebenen Song-Funktion in songs.cpp."""
	lines = SONGS_CPP.read_text(encoding="utf-8", errors="ignore").split("\n")
	s = next((i for i, l in enumerate(lines) if re.match(r"\s*void\s+" + re.escape(name) + r"\s*\(\s*\)", l)), None)
	if s is None:
		return []
	depth, out, started = 0, [], False
	for i in range(s, len(lines)):
		code = lines[i].split("//")[0]
		depth += code.count("{") - code.count("}")
		started = started or "{" in code
		out.append((i + 1, lines[i]))
		if started and depth <= 0:
			break
	return out


# Der Compiler des Projekts (GCC 8.4) erlaubt in Namen nur A-Z, a-z, 0-9 und "_". Ein Umlaut beendet für ihn den
# Namen: aus "#define GEN_SONG_ÜBERGANG 40" wird die Konstante "GEN_SONG_" mit dem Inhalt "ÜBERGANG 40".
# Achtung: r"\W" hilft hier nicht - für Python sind Ü, ß, é Buchstaben und blieben stehen.
UMLAUTE = (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("Ä", "AE"), ("Ö", "OE"), ("Ü", "UE"), ("ß", "ss"))


def c_name(text):
	"""Macht aus einem Text einen gültigen C-Namen in Großbuchstaben: Umlaute ausschreiben (Ü -> UE, ß -> SS),
	Akzente weglassen (é -> E), alles andere außer A-Z/0-9 wird '_'. Kann leer sein (Text nur aus Sonderzeichen)."""
	for a, b in UMLAUTE:
		text = text.replace(a, b)
	# NFKD zerlegt "é" in "e" + Akzent-Zeichen; der Akzent ist kein ASCII und fällt im nächsten Schritt weg
	text = "".join(ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch))
	return re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_").upper()


def part_constants(song, timeline):
	"""[(Konstante, case)]: Part-Nummern für handgeschriebenen Code, der in den Song springt (Trailer).
	Der Name entsteht aus Funktions- und Partname über c_name(), z.B. "Übergang zum Chorus" in gen_allTheThingsSheSaid
	-> GEN_ALLTHETHINGSSHESAID_UEBERGANG_ZUM_CHORUS. Ein Part ohne brauchbaren Namen (leer oder nur Sonderzeichen)
	bekommt keine Konstante; von mehreren Parts mit exakt gleichem Namen bekommt nur der erste eine - in die
	anderen springt man mit der Zahl oder gibt ihnen in der Tabelle eindeutige Namen."""
	base = "GEN_" + c_name(song["function"][4:] if song["function"].startswith("gen_") else song["function"])
	out, seen = [], set()
	for p in (timeline[:-1] if song.get("_has_end", True) else timeline):
		part = c_name(str(p["sec"].get("name", "")))
		c = base + "_" + part
		if part and c not in seen:
			seen.add(c)
			out.append((c, p["case"]))
	return out


# trailer_entry (show.yaml des Songs, Song-Ebene): "in diesen Part springt ein Vorspann".
#   trailer_entry: "chorus 1"
# Der Vorspann (eigener Song-Ordner mit next_song:) zeigt keinen Titel mehr; stattdessen läuft der Titel-Lauftext auf
# den Matrix-Geräten ab dem Einstieg, während alle anderen Geräte den Part normal spielen (Wunsch des Users zu
# "I Love It", 09.10.2026). Dafür bekommen NUR die Scroll-Geräte zwei zusätzliche cases direkt hinter dem Part
# (case + 1 und case + 2, build_timeline hält sie frei) - geplant wie der Lauftext am
# Songanfang (plan_scroll): Text, danach der Rest des laufenden Parts, Wiedereinstieg an der nächsten Part-Grenze.
# Der normale Ablauf des Songs (Start ohne Vorspann) benutzt diese cases nie und bleibt unverändert.
# Wohin der Vorspann springt, sagt die Konstante GEN_<SONG>_TRAILER (songs_generated.h): auf den Scroll-Geräten
# case + 1, auf allen anderen der Part selbst.
# Rückgabe: None oder {"part": Part der Timeline, "const": Name, "plans": {Gerät: Plan}}; Fehler landen in errors.
def plan_trailer_entry(song, timeline, errors):
	name = song.get("trailer_entry")
	if not name:
		return None
	hits = [i for i, p in enumerate(timeline) if p["sec"].get("name") == name and "_parent" not in p["sec"]]
	if not hits or hits[0] == 0 or hits[0] >= len(timeline) - 2:
		errors.append(f"trailer_entry '{name}': " + ("diesen Part gibt es nicht" if not hits else
					  "der Einstieg darf nicht der erste oder letzte Part sein") + f" (Parts: {', '.join(s['name'] for s in song['sections'])})")
		return None
	part = timeline[hits[0]]
	if timeline[hits[0] + 1]["case"] - part["case"] < 3:
		errors.append(f"trailer_entry '{name}': hinter dem Part sind keine zwei case-Nummern frei")
		return None
	base = "GEN_" + c_name(song["function"][4:] if song["function"].startswith("gen_") else song["function"])
	widths = matrix_widths()
	return {"part": part, "const": base + "_TRAILER",
			"plans": {d: plan_scroll(song, timeline, widths[d], part["start"]) for d in SCROLL_DEVICES}}


def trailer_entry_lines(song, entry):
	"""Die Zusatz-cases der Scroll-Geräte für den Einstieg aus dem Vorspann (plan_trailer_entry) als C++-Zeilen."""
	part = entry["part"]
	c1, c2 = part["case"] + 1, part["case"] + 2
	lines = []
	for dev, plan in entry["plans"].items():
		head, extra = scroll_code(song, dev, plan, wait_case=c2, fill_case=c2)
		lines += [f"#if defined({dev})",
				  f"\tcase {c1}:\t// Einstieg aus dem Vorspann ({entry['const']}): Titel-Lauftext, die anderen Geräte spielen ab case {part['case']}"]
		lines += head + ["\t\tbreak;"] + extra + ["#endif", ""]
	return lines


# next_song (show.yaml eines Vorspanns, Song-Ebene): der Ordnername des Songs, in den es am Ende ohne Pause weitergeht.
#   next_song: ILoveIt_v1
# Der Ziel-Song muss generiert sein und in seiner show.yaml mit trailer_entry: sagen, in welchen Part gesprungen wird.
# Rückgabe: None oder {"id": Song-ID, "const": Konstante für switchToPart, "name": Titel}; Fehler landen in errors.
def resolve_next_song(song, others, errors):
	target = song.get("next_song")
	if not target:
		return None
	hit = [o for o in others if o["dir"].lower() == str(target).lower()] or [o for o in others if o["dir"].lower().startswith(str(target).lower())]
	if len(hit) != 1:
		errors.append(f"next_song '{target}': " + ("kein generierter Song mit diesem Ordnernamen" if not hit else "ist nicht eindeutig")
					  + f" (generiert: {', '.join(o['dir'] for o in others)})")
		return None
	if not hit[0]["entries"]:
		errors.append(f"next_song '{target}': songs/{hit[0]['dir']}/{SHOW_FILE} nennt keinen Einstieg - dort trailer_entry: \"<Partname>\" "
					  f"eintragen und den Song einmal neu generieren")
		return None
	return {"id": hit[0]["id"], "const": hit[0]["entries"][0][0], "name": hit[0]["name"], "dir": hit[0]["dir"]}


def generated_jumps(song_id, others):
	"""[(Ordner, Ziel)]: generierte Vorspanne (next_song), die mit 'songID = N; switchToPart(x);' in diesen Song springen."""
	out = []
	for o in others:
		for m in re.finditer(r"\bsongID\s*=\s*" + str(song_id) + r"\s*;\s*switchToPart\(\s*(\w+)\s*\)", o["code"]):
			out.append((o["dir"], m.group(1)))
	return out


def trailer_jumps(song_id):
	"""[(Zeilennummer, Ziel)]: Stellen in songs.cpp, die mit 'songID = N; switchToPart(x);' in diesen Song springen."""
	lines = SONGS_CPP.read_text(encoding="utf-8", errors="ignore").split("\n")
	out = []
	for i, l in enumerate(lines[:-1]):
		if l.strip().startswith("//") or not re.search(r"\bsongID\s*=\s*" + str(song_id) + r"\s*;", l.split("//")[0]):
			continue
		for k in (i, i + 1, i + 2):
			m = re.search(r"switchToPart\(\s*(\w+)\s*\)", lines[k].split("//")[0]) if k < len(lines) else None
			if m:
				out.append((k + 1, m.group(1)))
				break
	return out


# Prüft den ganzen Song und sammelt ALLE Fehler in einer Liste (statt beim ersten abzubrechen), damit der User
# alles auf einmal korrigieren kann. Eine leere Liste heißt: der Song kann generiert werden.
def validate(song, timeline):
	scenes = enum_names(SRC / "scenes.h", "SCENE_")
	schemes = enum_names(SRC / "colorSchemes.h", "SCHEME_")
	funcs = known_functions()
	errors = []

	if song.get("scheme") and song["scheme"] not in schemes:
		errors.append(f"unbekanntes Farbschema {song['scheme']}")
	for part in timeline:
		sec = part["sec"]
		name = sec.get("name", "?")
		if sec.get("scene") and sec["scene"] not in scenes:
			errors.append(f"{name}: unbekannte Szene {sec['scene']}")
		if sec.get("scheme") and sec["scheme"] not in schemes:
			errors.append(f"{name}: unbekanntes Farbschema {sec['scheme']}")
		if sec.get("fade"):
			spec = fade_spec(sec)
			to = str(spec.get("to"))
			unknown = [k for k in spec if k not in ("to", "per", "hard")]
			if unknown:
				errors.append(f"{name}: fade kennt nur to, per, hard - unbekannt: {', '.join(unknown)}")
			if to.lower() not in FADE_TARGETS and (to not in schemes or to in ("SCHEME_RANDOM", "SCHEME_COUNT")):
				errors.append(f"{name}: fade-Ziel '{to}' unbekannt - complement, triad, analog, rainbow oder ein SCHEME_...")
			if per_beats(spec.get("per", "bar"), sec, song) is None:
				errors.append(f"{name}: fade per '{spec.get('per')}' unbekannt - beat, half, bar oder eine Zahl (Beats pro Weg)")
			if not isinstance(spec.get("hard", False), bool):
				errors.append(f"{name}: fade hard ist true oder false")
			if (sec.get("scheme") or song.get("scheme") or "SCHEME_RANDOM") == "SCHEME_RANDOM":
				errors.append(f"{name}: fade braucht ein Farbschema (scheme), mit SCHEME_RANDOM gibt es nichts zu überblenden")
		errors += pipeline_calls(part, song)[2]
		for key in (sec.get("devices") or {}):
			if key not in DEVICE_KEYS:
				errors.append(f"{name}: unbekannter Geräteschlüssel '{key}' (erlaubt: {', '.join(DEVICE_KEYS)})")
		exprs = [sec.get("fx")] + list((sec.get("devices") or {}).values())
		for e in filter(None, exprs):
			fn = re.match(r"\s*(\w+)\s*\(", e)
			if not fn:
				errors.append(f"{name}: fx '{e}' ist kein Funktionsaufruf")
			elif fn.group(1) not in funcs:
				errors.append(f"{name}: Funktion {fn.group(1)} nicht in den Headern gefunden")
		layer_errors, layer_calls = overlay_code(part, song)[3:]
		errors += layer_errors
		if sec.get("soft"):
			try:
				used = {effect_token(default_call(part, song))}
			except SongError:
				used = set()	# fehlende Gestaltung meldet die Generierung selbst
			used |= {effect_token(e) for e in (sec.get("devices") or {}).values()} | {effect_token(e) for e in layer_calls}
			if used and not used & set(SOFT_EFFECTS):
				errors.append(f"{name}: soft wirkt nur auf {', '.join(SOFT_EFFECTS)} - hier läuft keiner davon")
		if layer_calls:
			try:
				below = {effect_token(default_call(part, song))} | {effect_token(e) for e in (sec.get("devices") or {}).values()}
			except SongError:
				below = set()	# fehlende Gestaltung meldet die Generierung selbst
			for e in layer_calls:
				fn = re.match(r"\s*(\w+)\s*\(", e)
				tok = effect_token(e)
				if not fn:
					errors.append(f"{name}: overlay '{e}' ist kein Funktionsaufruf und keine SCENE_...")
				elif fn.group(1) not in funcs:
					errors.append(f"{name}: overlay - Funktion {fn.group(1)} nicht in den Headern gefunden")
				elif fn.group(1) == "scene" and tok not in scenes:
					errors.append(f"{name}: overlay - unbekannte Szene {tok}")
				elif tok in below:
					errors.append(f"{name}: overlay {tok} läuft schon als Effekt des Parts - oben und unten müssen verschiedene Effekte sein")
			if part.get("text_layer") and {"progText", "progTextScroll"} & (below | {effect_token(e) for e in layer_calls}):
				errors.append(f"{name}: text mit over - progText/progTextScroll darf dann nicht zugleich im overlay oder als Effekt des Parts laufen")
		if round(part["bpm"]) > 255:
			errors.append(f"{name}: bpm > 255 passt nicht in scene()")
	return errors


#==================================================================
#=========== Dateien schreiben ====================================
#==================================================================

# Macht aus dem Songtitel einen gültigen Funktionsnamen: "Girls just wanna have fun" -> "GirlsJustWannaHaveFun"
def pascal(name):
	return "".join(w[:1].upper() + w[1:] for w in re.split(r"[^A-Za-z0-9]+", name) if w)


SONG_DESIGN_KEYS = ("function", "scheme", "scroll_text", "scroll_title", "scroll_delay", "end_black_ms", "end_blinder", "markers",
					"next_song", "trailer_entry", "pixmob_auto")
SECTION_DESIGN_KEYS = ("scene", "fx", "devices", "tail", "scheme", "fade", "text", "overlay") + PIPELINE_KEYS
STRUCTURE_KEYS = ("name", "bars", "beats", "bpm", "beats_per_bar", "energy", "wishes")


def merge_show(song, show):
	"""Technische Gestaltung (show.yaml) per Partname in die Struktur aus der Tabelle einsetzen."""
	notes = song.setdefault("_notes", [])
	for k in SONG_DESIGN_KEYS:
		if k not in show:
			continue
		if k not in song:
			song[k] = show[k]
		elif song[k] != show[k]:
			notes.append(f"{k}: {song[k]} aus {TABLE_FILE} hat Vorrang vor {SHOW_FILE}")
	design = show.get("sections") or {}
	names = [s["name"] for s in song["sections"]]
	lost = [n for n in design if n not in names]
	if lost:
		# die Tabelle wurde geändert (Part umbenannt, eingefügt, gelöscht): zeigen, was nicht mehr zusammenpasst
		free = [n for n in names[1:] if n not in design]
		lines = [f"{SHOW_FILE} passt nicht mehr zu {TABLE_FILE} - die Show an die Tabelle anpassen:"]
		for n in lost:
			near = difflib.get_close_matches(n, free, n=1, cutoff=0.5)
			lines.append(f"    Show-Eintrag '{n}': diesen Part gibt es nicht" + (f" (heißt er jetzt '{near[0]}'?)" if near else ""))
		lines += [f"    Part '{n}' hat keine Gestaltung" for n in free]
		raise SongError("\n".join(lines))
	for sec in song["sections"]:
		d = dict(design.get(sec["name"]) or {})
		clash = [k for k in d if k in STRUCTURE_KEYS]
		if clash:
			raise SongError(f"{SHOW_FILE}: '{sec['name']}' darf {', '.join(clash)} nicht setzen - Struktur gehört in {TABLE_FILE}")
		if "scene" in d and "fx" in d:
			raise SongError(f"{SHOW_FILE}: '{sec['name']}' hat scene UND fx - bitte nur eins")
		if "cues" in d:
			d["cues"] = check_cues(d["cues"], sec, song, song["sections"].index(sec))
		sec.update(d)


# cues (show.yaml, je Part): die Rückmeldung an den User zu seinen Zwischenzeilen im Viertel-Raster der Tabelle.
#   cues:
#     63.75: "Blinder, steht bis zum Part-Ende voll"
# Schlüssel = 'von takt' der Zwischenzeile (Taktnummer wie in der Tabelle), Wert = was an dieser Stelle umgesetzt ist.
# Der Text steht nach der Generierung in der Spalte "Effekt (füllt KI)" genau dieser Zeile - neben seinem Wunsch.
# cues beschreibt nur; den Effekt selbst lösen die übrigen Schlüssel des Parts aus (z. B. blinder mit bar: 63.75).
# Rückgabe: {von takt als Kommazahl: Text}. Fehler, wenn es die Zwischenzeile in der Tabelle nicht gibt.
def check_cues(cues, sec, song, index):
	name = sec["name"]
	if not isinstance(cues, dict):
		raise SongError(f"{SHOW_FILE}: '{name}' cues ist eine Liste 'von takt: Text' (z. B. 63.75: \"Blinder\")")
	subs = (song.get("_table") or {}).get("subs") or []
	known = subs[index] if index < len(subs) else {}		# die Zwischenzeilen dieses Parts: von takt -> Zeilennummer
	out, bad = {}, []
	for von, txt in cues.items():
		if isinstance(von, bool) or not isinstance(von, (int, float)):
			raise SongError(f"{SHOW_FILE}: '{name}' cues: '{von}' ist keine Taktnummer (von takt der Zwischenzeile, z. B. 63.75)")
		if float(von) not in known:
			bad.append(st.fmt(von).replace(".", ","))
		out[float(von)] = " ".join(str(txt).split())
	if bad:
		vons = [st.fmt(v).replace(".", ",") for v in sorted(known)]
		have = "keine" if not vons else ", ".join(vons) if len(vons) <= 8 else f"{len(vons)} Zeilen von {vons[0]} bis {vons[-1]}"
		raise SongError(f"{SHOW_FILE}: '{name}' cues {', '.join(bad)}: der Part hat in {TABLE_FILE} keine Zwischenzeile mit diesem "
						f"'von takt' (vorhanden: {have})")
	return out


# Im ersten Abschnitt erlaubt, wenn der Song keinen Titel-Lauftext hat (scroll_text: false, z. B. ein Vorspann): Akzente
# über dem Schwarz - Blinder, ein Effekt auf einzelnen Geräten, ein tail. Mit Lauftext geht das nicht, weil case 0 dann
# je Gerät anders aufgebaut ist (Lauftext / Warten / Schwarz).
FIRST_SECTION_ACCENTS = ("devices", "blinder", "tail")


def force_black_start(song):
	"""Mit dem Start-MIDI sind immer erst alle Geräte schwarz: der Effekt des ersten Abschnitts ist immer progBlack.
	Ohne Titel-Lauftext (scroll_text: false) bleiben Akzente darüber erhalten (FIRST_SECTION_ACCENTS)."""
	first = song["sections"][0]
	keep = FIRST_SECTION_ACCENTS if song.get("scroll_text", True) is False else ()
	design = [k for k in SECTION_DESIGN_KEYS if k in first and first[k] != BLACK and k not in keep]
	if design:
		song.setdefault("_notes", []).append(
			f"erster Abschnitt '{first['name']}' ist immer BLACK - ignoriert: {', '.join(design)}"
			+ ("" if keep else f" (Akzente {', '.join(FIRST_SECTION_ACCENTS)} gehen dort nur mit scroll_text: false)"))
	for k in SECTION_DESIGN_KEYS:
		if k != "fx" and k not in keep:
			first.pop(k, None)
	first["fx"] = BLACK
	first.setdefault("why", "Start-MIDI: alle Geräte schwarz")


#==================================================================
#=========== Song-Ordner ==========================================
#==================================================================

# Alle Song-Ordner unter songs/
def song_dirs():
	return sorted(d for d in SONGS_DIR.iterdir() if d.is_dir())


def find_song_dir(name):
	"""Song-Ordner unter songs/: exakter Name oder eindeutiger Anfang (Groß/Klein egal)."""
	key = Path(name).name.lower()
	dirs = song_dirs()
	hit = [d for d in dirs if d.name.lower() == key] or [d for d in dirs if d.name.lower().startswith(key)]
	if len(hit) != 1:
		raise SongError(f"Song '{name}' {'nicht gefunden' if not hit else 'ist nicht eindeutig'} - Ordner unter songs/: "
						+ ", ".join(d.name for d in dirs))
	return hit[0]


def table_path(song_dir):
	"""Struktur-Tabelle eines Songs: quelle/struktur.xlsx (auch direkt im Song-Ordner erlaubt)."""
	direct = song_dir / TABLE_FILE
	return direct if direct.is_file() else song_dir / TABLE_DIR / TABLE_FILE


# Tabelle lesen; Fehler der Tabelle (TableError) werden als SongError weitergereicht, mit dem Dateinamen davor
def read_table(path, label=None):
	try:
		return st.read_table(path)
	except st.TableError as e:
		raise SongError(f"{label or path.name}: {e}")


def load_song(song_dir, table=None, show_path=None):
	"""struktur.xlsx + show.yaml eines Ordners laden und zusammenführen (beide Dateien werden nur gelesen)."""
	table = table or table_path(song_dir)
	show_path = show_path or song_dir / SHOW_FILE
	label = f"{song_dir.name}/{TABLE_DIR}/{TABLE_FILE}"
	if not table.exists():
		raise SongError(f"{label} fehlt - anlegen mit: songgen.py {song_dir.name} --neu")
	song = read_table(table, label)
	song["_table_sha"] = st.content_sha(song)
	song["_dir"] = song_dir.name
	# Je Part merken, von welchem bis vor welchen Takt der Tabelle er reicht - für Angaben in Taktnummern (blinder bar:).
	# Erst NACH dem Fingerabdruck: der zählt nur, was in der Tabelle steht.
	bounds = song["_table"]["von"] + [song["_table"]["end_von"]]
	for sec, von, bis in zip(song["sections"], bounds, bounds[1:]):
		sec["_von"], sec["_bis"] = von, bis
	if (table.parent / ("~$" + table.name)).exists():
		song.setdefault("_notes", []).append(f"{TABLE_FILE} ist gerade in Excel geöffnet - gelesen wird der zuletzt gespeicherte Stand")

	song["_show"] = SHOW_FILE if show_path.exists() else None
	show = (yaml.safe_load(show_path.read_text(encoding="utf-8")) or {}) if show_path.exists() else {}
	merge_show(song, show)
	force_black_start(song)
	song.setdefault("function", "gen_" + pascal(song["name"]))
	return song


def generate(song, others):
	"""Einen geladenen Song prüfen und Code erzeugen. others: Fragmente der anderen Songs (ID-/Namenskollisionen).
	Liefert (timeline, Funktions-Code, Marker-case-Zeilen, Fehler)."""
	errors = []
	notes = song.setdefault("_notes", [])
	if not 1 <= song["id"] <= 127:
		errors.append("Song-ID muss 1..127 sein (MIDI; 0 ist der Pausen-Loop)")
	old = handwritten_songs().get(song["id"])
	if old:
		notes.append(f"ersetzt den handgeschriebenen Song {old}() in showEngine.cpp case {song['id']}: der alte Aufruf wird "
					 f"auskommentiert, der alte Code bleibt in songs.cpp")
	for o in others:
		if o["id"] == song["id"]:
			errors.append(f"Song-ID {song['id']} hat auch songs/{o['dir']}")
		if o["function"] == song["function"]:
			errors.append(f"Funktionsname {song['function']} hat auch songs/{o['dir']}")

	timeline, end_case = build_timeline(song)
	apply_texts(song, timeline)
	if song.get("scroll_text", True):
		widths = matrix_widths()
		song["_scroll_plans"] = {d: plan_scroll(song, timeline, widths[d]) for d in SCROLL_DEVICES}
	song["_entry"] = plan_trailer_entry(song, timeline, errors)		# ein Vorspann springt in diesen Song
	song["_next"] = resolve_next_song(song, others, errors)			# dieser Song ist ein Vorspann
	errors += validate(song, timeline)

	# Bund-Marker: Handarbeit in markerLEDs.cpp hat immer Vorrang. Slot-Angaben einzelner Parts
	# (markers.parts.<abschnitt>.<all|guitar|bass>: {slot: Name}) laufen zusätzlich inline in der Song-Funktion.
	marker_lines = []
	markers = song.get("markers") or {}
	hand = song["id"] in mk.handwritten_ids()
	slots = mk.slot_parts(markers)
	part_cases = {}
	for p in timeline:
		part_cases.setdefault(p["sec"].get("_parent") or p["sec"].get("name"), []).append(p["case"])
	errs = mk.validate(markers, [x["name"] for x in song["sections"]]) if markers else []
	errors += errs
	if hand:
		lists = any(k != "parts" for k in markers) or len(slots) < sum(len(s or {}) for s in (markers.get("parts") or {}).values())
		song["_marker_note"] = "Grund-Marker von Hand in markerLEDs.cpp" + (
			f" - Marker-Listen in {SHOW_FILE} werden ignoriert" if lists else "")
	elif markers:
		if not errs:
			marker_lines = mk.gen_case(song["id"], markers, part_cases)
		song["_marker_note"] = f"generiert aus markers: in {SHOW_FILE}"
	else:
		song["_marker_note"] = "keine"
	if slots and not errs:
		song["_marker_inline"] = mk.inline_code(markers, part_cases, mk.handwritten_slots(song["id"]) if hand else set(range(1, 8)))
		song["_marker_note"] += f" + {len(slots)} Part-Marker inline"
	# Der alte Code setzt Marker inline -> sie MÜSSEN in den generierten Code übernommen werden
	inline_old = [(n, l.strip()) for n, l in (old_function_body(old) if old else [])
				  if re.search(r"markerLED\d\s*=", l.split("//")[0])]
	if inline_old and not slots:
		errors.append(f"der alte Code {old}() setzt Marker-LEDs in einzelnen Parts, sie müssen übernommen werden: in {SHOW_FILE} "
					  f"unter markers.parts eintragen, z. B. 'bridge 1: {{bass: {{5: ASaite_E}}}}'. Stellen in songs.cpp:\n"
					  + "\n".join(f"        Zeile {n}: {l}" for n, l in inline_old))
	elif inline_old:
		notes.append(f"{old}() setzt Marker inline (songs.cpp Zeilen {', '.join(str(n) for n, _l in inline_old)}) - "
					 f"bitte mit markers.parts in {SHOW_FILE} vergleichen")

	# Trailer: handgeschriebener Code, der in diesen Song springt, braucht die neuen Part-Nummern
	song["_parts"] = part_constants(song, timeline)
	consts = dict(song["_parts"])
	for n, target in trailer_jumps(song["id"]):
		if target.isdigit():
			errors.append(f"songs.cpp Zeile {n} springt mit fester Part-Nummer switchToPart({target}) in diesen Song. Die "
						  f"Nummern des generierten Codes sind andere: dort eine Konstante aus der Liste 'Part-Konstanten' einsetzen")
		elif target not in consts:
			errors.append(f"songs.cpp Zeile {n}: switchToPart({target}) - diese Konstante gibt es für den Song nicht")
		else:
			notes.append(f"Trailer-Einsprung songs.cpp Zeile {n}: {target} = case {consts[target]}")
	# dasselbe für generierte Vorspanne (next_song): ihre Konstante muss es nach dieser Generierung noch geben
	entry_const = song["_entry"]["const"] if song.get("_entry") else None
	for d, target in generated_jumps(song["id"], others):
		if target not in consts and target != entry_const:
			errors.append(f"songs/{d} springt mit switchToPart({target}) in diesen Song - die Konstante gäbe es danach nicht mehr "
						  f"(trailer_entry in {SHOW_FILE} entfernt?)")
		else:
			notes.append(f"Vorspann songs/{d} springt in diesen Song: {target}")
	return timeline, gen_function(song, timeline, end_case), marker_lines, errors


#==================================================================
#=========== Fragment (generated.cpp je Song) =====================
#==================================================================

#==================================================================
#=========== Fragmente (songs/<Song>/generated.cpp) ===============
#==================================================================
# Ein Fragment ist der erzeugte Code EINES Songs, mit einigen Kopfzeilen, die mit "//@" beginnen:
#   //@id, //@function, //@name       wer der Song ist
#   //@struktur_sha, //@show_sha      Fingerabdrücke von Tabelle und show.yaml zum Zeitpunkt der Generierung -
#                                     daran erkennt "songgen.py" (Liste), ob seitdem etwas geändert wurde
#   //@part <Konstante> <case>        Part-Nummern für songs_generated.h (gültiger C-Name, siehe c_name(); beim
#                                     Einlesen wird er nochmals bereinigt - das heilt ältere Fragmente mit Umlaut)
#   //@code ... //@markers ...        der Code der Song-Funktion und die Zeilen für die Bund-Marker
# Weil jeder Song sein Fragment behält, lässt sich src/ jederzeit neu zusammensetzen, ohne die anderen Songs
# neu zu generieren - ihr Code bleibt Zeichen für Zeichen, wie er war.
FRAG_HEAD = "// AUTOMATISCH GENERIERT von tools/songgen.py - nicht von Hand ändern (Quelle: struktur.xlsx + show.yaml)"


def norm_text(path):
	"""Dateiinhalt mit einheitlichen Zeilenenden (None, wenn die Datei fehlt)."""
	return path.read_bytes().replace(b"\r\n", b"\n") if path.exists() else None


# Fingerabdruck ("Hash") einer Datei; "-" wenn sie fehlt
def sha(path):
	data = norm_text(path)
	return hashlib.sha256(data).hexdigest() if data is not None else "-"


# Textdatei schreiben, immer mit Unix-Zeilenenden (LF) - so ändert sich eine erzeugte Datei nicht je nach Rechner
def write_lf(path, text):
	with open(path, "w", encoding="utf-8", newline="\n") as f:
		f.write(text)


# Den Text eines Fragments zusammenbauen (Kopfzeilen + Code + Marker)
def fragment_text(song, code, marker_lines, song_dir):
	head = [FRAG_HEAD, f"//@id {song['id']}", f"//@function {song['function']}", f"//@name {song['name']}",
			f"//@struktur_sha {song['_table_sha']}", f"//@show_sha {sha(song_dir / SHOW_FILE)}"]
	head += [f"//@part {c} {n}" for c, n in song.get("_parts", [])]
	if song.get("_entry"):	# Einstieg eines Vorspanns: Name, case auf den Scroll-Geräten, case auf allen anderen
		e = song["_entry"]
		head.append(f"//@entry {e['const']} {e['part']['case'] + 1} {e['part']['case']}")
	head.append("//@code")
	return "\n".join(head) + "\n" + code + "\n//@markers\n" + "".join(l + "\n" for l in marker_lines)


# Ein Fragment wieder einlesen und in seine Teile zerlegen
def read_fragment(path):
	text = path.read_text(encoding="utf-8")
	m = re.match(r"(.*?)\n//@code\n(.*)\n//@markers\n(.*)\Z", text, re.S)
	if not m:
		raise SongError(f"{path.relative_to(ROOT)} ist kein gültiges Fragment - Song neu generieren")
	meta = dict(re.findall(r"^//@(\w+) (.*)$", m.group(1), re.M))
	# Part-Konstanten durch c_name() schicken: Fragmente aus der Zeit vor c_name() (auch per --restore zurückgeholte)
	# können Umlaute im Namen haben. So sind sie ohne Neu-Generieren geheilt. Das dict wirft dabei doppelte Namen
	# heraus (der erste gewinnt), denn zwei #define mit gleichem Namen wären wieder eine Compiler-Warnung.
	parts = {}
	for c, n in re.findall(r"^//@part (\w+) (\d+)$", m.group(1), re.M):
		parts.setdefault(c_name(c), n)
	return {"id": int(meta["id"]), "function": meta["function"], "name": meta["name"],
			"struktur_sha": meta.get("struktur_sha"), "show_sha": meta.get("show_sha"),
			"parts": list(parts.items()),
			"entries": [(c, int(a), int(b)) for c, a, b in re.findall(r"^//@entry (\w+) (\d+) (\d+)$", m.group(1), re.M)],
			"code": m.group(2), "markers": [l for l in m.group(3).splitlines() if l.strip()],
			"dir": path.parent.name}


# Die Fragmente aller Songs (optional ohne einen bestimmten Ordner)
def fragments(skip=None):
	return [read_fragment(d / GEN_FILE) for d in song_dirs() if d != skip and (d / GEN_FILE).exists()]


def is_current(song_dir, frag):
	"""Passt generated.cpp noch zu struktur.xlsx + show.yaml? (Fragmente aus der Zeit vor der Tabelle: nie)"""
	return frag["struktur_sha"] == st.table_sha(table_path(song_dir)) and frag["show_sha"] == sha(song_dir / SHOW_FILE)


#==================================================================
#=========== Versionen ============================================
#==================================================================

# Bei jeder Generierung wird der Stand eines Songs (Tabelle + show.yaml + Code) in einen Ordner
# versionen/<Datum_Uhrzeit>/ kopiert. --restore holt einen solchen Stand 1:1 zurück.

# Die Versions-Ordner eines Songs, älteste zuerst
def versions(song_dir):
	v = song_dir / VERSIONS_DIR
	return sorted(d for d in v.iterdir() if d.is_dir()) if v.exists() else []


# Git-Stand des Werkzeugs für info.yaml: so lässt sich später nachvollziehen, mit welcher Fassung von
# Generator und Firmware-Quellen eine Version entstanden ist
def git_state():
	try:
		run = lambda *a: subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True, timeout=10).stdout.strip()
		head = run("rev-parse", "--short", "HEAD")
		return head + (" + lokale Änderungen in tools/ oder src/" if run("status", "--porcelain", "--", "tools", "src") else "")
	except Exception:
		return "unbekannt"


def live_file(song_dir, f):
	"""Wo die Datei einer Version im Song-Ordner liegt (die Tabelle unter quelle/)."""
	return table_path(song_dir) if f == TABLE_FILE else song_dir / f


def same_as_version(song_dir, v, files=VERSION_FILES):
	"""Ist der Stand im Song-Ordner derselbe wie in der Version? Die Tabelle wird nach Inhalt verglichen."""
	return all(st.table_sha(table_path(song_dir)) == st.table_sha(v / f) if f == TABLE_FILE
			   else norm_text(song_dir / f) == norm_text(v / f) for f in files)


def save_version(song_dir, note=""):
	"""Aktuellen Stand (struktur.xlsx, show.yaml, generated.cpp) nach versionen/<Zeit>/ kopieren.
	Nichts zu tun, wenn es genau diesen Stand schon als Version gibt. Liefert den Ordner oder None."""
	if not (song_dir / GEN_FILE).exists():
		return None
	for v in versions(song_dir):
		if same_as_version(song_dir, v):
			return None
	now = datetime.datetime.now()
	stamp = now.strftime("%Y-%m-%d_%H%M")
	dst, n = song_dir / VERSIONS_DIR / stamp, 1
	while dst.exists():
		n += 1
		dst = song_dir / VERSIONS_DIR / f"{stamp}_{n}"
	dst.mkdir(parents=True)
	for f in VERSION_FILES:
		if live_file(song_dir, f).exists():
			shutil.copy2(live_file(song_dir, f), dst / f)
	info = {
		"zeit": now.strftime("%Y-%m-%d %H:%M:%S"),
		"notiz": note or "",
		"werkzeug_git": git_state(),
		"code_passt_zu_tabelle_und_show": is_current(song_dir, read_fragment(song_dir / GEN_FILE)),
		"sha256": {f: st.table_sha(table_path(song_dir)) if f == TABLE_FILE else sha(song_dir / f) for f in VERSION_FILES},
	}
	write_lf(dst / "info.yaml", yaml.safe_dump(info, allow_unicode=True, sort_keys=False))
	return dst


#==================================================================
#=========== src/ zusammensetzen ==================================
#==================================================================

CPP_HEADER = """//==================================================================
// AUTOMATISCH GENERIERT von tools/songgen.py aus songs/<Song>/generated.cpp
// NICHT von Hand ändern -> struktur.xlsx / show.yaml anpassen und den Song neu generieren
//==================================================================
#include <Arduino.h>
#include <FastLED.h>
#include "definitions.h"
#include "functions.h"
#include "FXprograms.h"
#include "guitarShapeFX.h"
#include "colorSchemes.h"
#include "scenes.h"
#include "matrixFunctions.h"
#include "pixmobShow.h"
#include "songs_generated.h"

extern volatile byte prog;
extern byte songID;	// für einen Vorspann (next_song), der am Ende in seinen Song springt
extern byte markerLED1, markerLED2, markerLED3, markerLED4, markerLED5, markerLED6, markerLED7;
"""


def gen_markers(marker_cases):
	"""setGeneratedMarkerLEDs(): wird aus setMarkerLEDs() (markerLEDs.cpp) im default-Fall aufgerufen,
	also nur für Songs ohne handgeschriebene Marker."""
	lines = ["//==================================================================",
			 "// Bund-Marker der generierten Songs (aus markers: in songs/<Song>/show.yaml)",
			 "//==================================================================",
			 "void setGeneratedMarkerLEDs(byte songID, byte partID) {",
			 "#if !defined(NOMARKER)",
			 "\tswitch (songID) {"]
	for case_lines in marker_cases:
		lines += case_lines
	lines += ["\tdefault:", "\t\tbreak;\t// keine Marker", "\t}", "#endif", "}"]
	return "\n".join(lines)


# Datei nur schreiben, wenn sich ihr Inhalt wirklich ändert - sonst würde PlatformIO sie unnötig neu übersetzen
def write_if_changed(path, text):
	if not path.exists() or path.read_text(encoding="utf-8") != text:
		path.write_text(text, encoding="utf-8")


def gen_is_generated(frags):
	"""isGeneratedSong(): bei diesen Songs nimmt showEngine.cpp die Verspätung eines Part-Wechsels in den nächsten Part mit."""
	cases = ["\tcase " + ": case ".join(str(f["id"]) for f in frags) + ":", "\t\treturn true;"] if frags else []
	return "\n".join(["//==================================================================",
					  # ACHTUNG: dieser erzeugte Text nennt noch main.cpp (der Ausgleich steht jetzt in showEngine_step()); bewusst nicht geändert, damit songs_generated.* unverändert bleibt
					  "// Generierte Songs haben eine exakte Timeline (kein von Hand verkürzter Part): main.cpp gleicht bei ihnen",
					  "// die Verspätung jedes Part-Wechsels aus, damit sich über den Song kein Versatz zum Klick aufsummiert",
					  "//==================================================================",
					  "bool isGeneratedSong(byte songID) {", "\tswitch (songID) {"] + cases + ["\t}", "\treturn false;", "}"])


def assemble():
	"""src/songs_generated.cpp/.h + Block in showEngine.cpp aus den generated.cpp aller Song-Ordner bauen.
	Der Code jedes Songs wird unverändert übernommen, hier wird nichts neu generiert."""
	frags = sorted(fragments(), key=lambda f: f["id"])
	seen = {}
	for f in frags:
		for key in (f["id"], f["function"]):
			if key in seen:
				raise SongError(f"songs/{f['dir']}: {key} ist auch in songs/{seen[key]} vergeben")
			seen[key] = f["dir"]

	write_if_changed(OUT_CPP, CPP_HEADER + "\n" + "\n\n".join(f["code"] for f in frags) + "\n\n"
					 + gen_markers([f["markers"] for f in frags if f["markers"]]) + "\n\n" + gen_is_generated(frags) + "\n")

	h = ["// AUTOMATISCH GENERIERT von tools/songgen.py - nicht von Hand ändern", "#pragma once", "",
		 "#include <Arduino.h>", "",
		 "void setGeneratedMarkerLEDs(byte songID, byte partID);\t// Marker der generierten Songs",
		 "bool isGeneratedSong(byte songID);\t// exakte Timeline -> main.cpp gleicht die Verspätung der Part-Wechsel aus", ""]
	for f in frags:
		h.append(f"void {f['function']}();\t// #{f['id']} {f['name']}")
	if any(f["parts"] for f in frags):
		h += ["", "// Part-Nummern (case) der generierten Songs - für handgeschriebenen Code, der in einen Song springt (Trailer)"]
		for f in frags:
			h += [f"#define {c} {n}" for c, n in f["parts"]]
	entries = [e for f in frags for e in f["entries"]]
	if entries:
		h += ["", "// Einstieg eines Vorspanns in seinen Song (trailer_entry in show.yaml): die Matrix-Geräte zeigen dort erst den",
			  "// Titel-Lauftext (eigene Zusatz-cases), alle anderen Geräte beginnen direkt mit dem Part"]
		for c, scroll_case, part_case in entries:
			h += ["#if " + " || ".join(f"defined({d})" for d in SCROLL_DEVICES), f"#define {c} {scroll_case}", "#else",
				  f"#define {c} {part_case}", "#endif"]
	write_if_changed(OUT_H, "\n".join(h) + "\n")

	text = ENGINE_CPP.read_text(encoding="utf-8")
	new = "\n".join(bind_main(text.split("\n"), frags))
	if new != text:
		ENGINE_CPP.write_text(new, encoding="utf-8")
	return frags


# --- Ausgaben auf der Konsole ---
def print_assembled(frags):
	print(f"\nsrc/songs_generated.cpp/.h + showEngine.cpp: {len(frags)} Song(s) - "
		  + (", ".join(f"#{f['id']} {f['name']}" for f in frags) or "keine"))


# Die Timeline als Tabelle: je Part case-Nummer, Startzeit, Dauer und Name, dazu Lauftext, Texte, Ebenen,
# Ausgabestufe, Hinweise und Marker. Das ist die Ausgabe von --dry-run.
def print_timeline(song, timeline):
	print(f"\n#{song['id']} {song['name']}  ({song['function']}, {song['bpm']} BPM, midi_offset {offset_text(song)})")
	print(f"  {'case':>4}  {'start':>9}  {'dauer':>6}  abschnitt")
	for p in timeline:
		print(f"  {p['case']:>4}  {fmt_time(p['start']):>9}  {p['dur']:>6}  {p['sec'].get('name', '')}")
	for dev, pl in (song.get("_scroll_plans") or {}).items():
		if pl["mode"] == "wait":
			how = (f"{pl['wait']} ms schwarz, dann " if pl["wait"] else "") + f"Lauftext {pl['scroll']} ms"
		else:
			how = f"Lauftext {pl['scroll']} ms, dann Rest von '{pl['fill_part']['sec'].get('name')}' ({pl['fill_dur']} ms)"
		print(f"  {dev:<12} \"{pl['text']}\": {how} -> Einstieg case {pl['join']['case']} @{fmt_time(pl['join']['start'])}")
	if song.get("_entry"):
		e = song["_entry"]
		for dev, pl in e["plans"].items():
			if pl["mode"] == "wait":
				how = (f"{pl['wait']} ms schwarz, dann " if pl["wait"] else "") + f"Lauftext {pl['scroll']} ms"
			else:
				how = f"Lauftext {pl['scroll']} ms, dann Rest von '{pl['fill_part']['sec'].get('name')}' ({pl['fill_dur']} ms)"
			print(f"  Einstieg aus dem Vorspann ({e['const']}) {dev}: ab '{e['part']['sec'].get('name')}' case {e['part']['case'] + 1} - {how} "
				  f"-> weiter case {pl['join']['case']} @{fmt_time(pl['join']['start'])}")
	if song.get("_next"):
		nx = song["_next"]
		print(f"  Schluss: ohne Pause weiter in #{nx['id']} {nx['name']} (switchToPart({nx['const']}))")
	for p in timeline:
		if p.get("text_info"):
			print(f"  Text (Matrix) case {p['case']} '{p['sec'].get('name', '')}': {p['text_info']}")
	for p in timeline[1:]:
		info = overlay_code(p, song)[2]
		if info:
			print(f"  {info} case {p['case']} '{p['sec'].get('name', '')}'")
	for p in timeline:
		infos = pipeline_calls(p, song)[1]
		if infos:
			print(f"  Ausgabe case {p['case']} '{p['sec'].get('name', '')}': {', '.join(infos)}")
	# Wünsche aus den Zwischenzeilen der Tabelle (Viertel-Raster), mit der Antwort der Show (cues:) - so fällt beim
	# --dry-run auf, welcher Wunsch noch offen ist
	for sec in song["sections"]:
		for w in sec.get("wishes", []):
			wish = " / ".join(([w["idea"]] if "idea" in w else []) + ([f"Energie {w['energy']}"] if "energy" in w else []))
			answer = (sec.get("cues") or {}).get(float(w["von"]))
			print(f"  Wunsch '{sec['name']}' Takt {st.fmt(w['von']).replace('.', ',')} (Beat {st.fmt(w['at']).replace('.', ',')}): {wish}"
				  + (f"  -> {answer}" if answer else ("  -> OFFEN (kein cues-Eintrag)" if "idea" in w else "")))
	for n in song.get("_notes", []):
		print(f"  Hinweis: {n}")
	print(f"  Marker: {song.get('_marker_note')}")
	for l in song.get("_marker_inline", []):
		print("    " + l.replace("\t", "  "))


#==================================================================
#=========== Spalte "Effekt" der Tabelle ==========================
#==================================================================

# Der User trägt seine Wünsche in die Spalte "Änderungswunsch" ein; in "Effekt" schreibt dieses Werkzeug bei jeder
# Generierung zurück, was für den Part jetzt wirklich läuft. So sieht er in Excel den Stand, ohne show.yaml zu lesen.

def effect_lines(part, song):
	"""Ein Part in Worten, wie er in der Spalte "Effekt" steht: erste Zeile der Effekt (Szene mit Farbschema oder der
	Aufruf aus fx:), danach je eine Zeile für Geräte-Overrides, Text, Ebene und Ausgabestufe."""
	sec = part["sec"]
	if "fx" in sec:
		head = fill(sec["fx"], part, song).rstrip(";")
	else:
		m = re.search(r"SCENE_\w+", default_call(part, song))
		head = (m.group(0) if m else "progBlack") + ("" if sec.get("scene") or not m else " (aus der Energie)")
	scheme = sec.get("scheme") or song.get("scheme")
	if scheme:
		head += f", Farben {scheme}"
	if sec.get("fade"):
		f = sec["fade"]
		head += ", Farbwanderung " + (", ".join(f"{k} {v}" for k, v in f.items()) if isinstance(f, dict) else str(f))
	lines = [head]
	for key, expr in (sec.get("devices") or {}).items():
		if not (sec.get("text") and key in MATRIX_KEYS):		# den Text auf der Matrix beschreibt die Zeile "Text" unten
			lines.append(f"{key}: " + fill(expr, part, song).rstrip(";"))
	text_over = isinstance(sec.get("text"), dict) and sec["text"].get("over")	# dann ist die Ebene (overlay) der Text selbst
	if part.get("text_info"):
		# der Hinweis auf das GITBOARD (Teensy, nicht mehr im Einsatz) gehört in die Timeline, nicht in die Tabelle des Users
		lines.append("Text (Matrix): " + re.sub(r" - ACHTUNG: '[^']*' passt nicht auf GITBOARD, läuft dort als Lauftext", "", part["text_info"]))
	if sec.get("overlay"):
		info = overlay_code(part, song)[2]
		if info and text_over:
			m = re.search(r"\((?:over|cut)(?:, )?(.*)\)$", info)		# vom Text nur Zeitfenster / Fade / Dimmen der Szene nennen
			if m and m.group(1):
				lines.append("   " + m.group(1))
		elif info:
			lines.append(info)
	infos = pipeline_calls(part, song)[1]
	if infos:
		lines.append("Ausgabe: " + ", ".join(infos))
	return lines


def effect_texts(song, timeline):
	"""Je Zeile der Tabelle (ohne "Ende") der Text für die Spalte "Effekt": der Part wie in effect_lines(), ein tail als
	"Schluss (N Beats): ..." und zuletzt die Beschreibung aus why: der show.yaml."""
	texts = []
	for sec in song["sections"]:
		name = sec["name"]
		main = [p for p in timeline if p["sec"].get("name") == name and "_parent" not in p["sec"]]
		lines = effect_lines(main[0], song) if main else []
		for tail in (p for p in timeline if p["sec"].get("_parent") == name):
			tl = effect_lines(tail, song)
			lines.append(f"Schluss ({st.fmt(sec['tail']['beats'])} Beats): {tl[0]}")
			lines += ["   " + l for l in tl[1:]]
		why = (main[0]["sec"].get("why") if main else None) or sec.get("why")
		if why:
			lines.append(" ".join(str(why).split()))
		texts.append("\n".join(lines))
	return texts


def cue_texts(song):
	"""Je Zwischenzeile der Tabelle (Viertel-Raster) der Text für die Spalte "Effekt": {von takt: Text} aus den cues:
	aller Parts der show.yaml. Zwischenzeilen ohne Eintrag fehlen hier - ihre Zelle bleibt leer."""
	return {von: txt for sec in song["sections"] for von, txt in (sec.get("cues") or {}).items() if txt}


def update_table(song_dir, song, timeline):
	"""Spalte "Effekt" der Tabelle schreiben (je Part, dazu je Zwischenzeile die Rückmeldung aus cues:); liefert den Text
	für die Ausgabe. Geht das nicht (Tabelle in Excel geöffnet, Kontrolle nach dem Schreiben schlägt fehl), bleibt die
	Tabelle unverändert - der Code wird trotzdem erzeugt."""
	return write_table_texts(song_dir, effect_texts(song, timeline), song)


# MARK_CHANGES: mit --markieren auf True (main()). Dann färbt write_effects() jede Effekt-Zelle gelb, deren Text sich
# ändert, und hebt den bisherigen Text in der Spalte "Alter Effekt (temporär)" auf (Wunsch des Users, 18.10.2026).
# Gilt für das Generieren und für --tabelle gleichermaßen, deshalb als Schalter für das ganze Skript.
MARK_CHANGES = False


def write_table_texts(song_dir, texts, song):
	try:
		return st.write_effects(table_path(song_dir), texts, int(song.get("end_black_ms", 10000)), cue_texts(song),
								mark=MARK_CHANGES)
	except st.TableError as e:
		return (f"ACHTUNG: Spalte 'Effekt' der Tabelle NICHT geschrieben - {e}\n"
				f"   Nachholen, sobald die Tabelle frei ist: songgen.py {song_dir.name} --tabelle")


# Suchmuster für die Kopfzeile eines Parts in einer generated.cpp:
#   "\tcase 5:\t// bass  8 T  15737ms  @0:05.656  -- nur Synth-Bass, dunkel und kühl anfangen"
# Gruppen: case-Nummer, Name, Dauer in ms, Minuten, Sekunden, Beschreibung (kann fehlen)
FROZEN_CASE_RE = re.compile(r"^\tcase (\d+):\t// (.+?)  .*?(\d+)ms  @(\d+):(\d+\.\d+)(?:  -- (.*))?$")


def frozen_texts(song_dir, song):
	"""Effekt-Texte für einen Song, dessen generierter Code "eingefroren" ist (generated.cpp ohne show.yaml, z. B.
	Dancing On My Own): der Code läuft in der Firmware, seine Parts heißen aber anders als die Zeilen der Tabelle.
	Zugeordnet wird deshalb über die Zeit: zu jeder Zeile der Tabelle die Parts des Codes, die in ihre Zeit fallen.
	Das ist nur eine Näherung, wenn die Tabelle andere Längen hat als der eingefrorene Code."""
	cases, cur = [], None
	for line in (song_dir / GEN_FILE).read_text(encoding="utf-8").splitlines():
		m = FROZEN_CASE_RE.match(line)
		if m:
			cur = {"name": m.group(2).strip(), "start": int(m.group(4)) * 60000 + round(float(m.group(5)) * 1000),
				   "dur": int(m.group(3)), "why": (m.group(6) or "").strip(), "calls": []}
			cases.append(cur)
		elif re.match(r"^\tcase \d+:", line):
			cur = None		# Hilfs-Part (Lauftext der Matrix): gehört zu keiner Zeile
		elif cur is not None:
			t = line.split("\t//")[0].strip()		# ohne den Kommentar am Zeilenende
			# Weichen je Gerät lesbar machen: "#if defined(ANDRESGIT)" -> "[ANDRESGIT]", "#else" -> "[sonst]"
			m = re.match(r"#(?:el)?if\s+(?:defined\((\w+)\)|DEVICE_CLASS == CLASS_(\w+))", t)
			if m:
				t = f"[{m.group(1) or m.group(2)}]"
			elif t == "#else":
				t = "[sonst]"
			if t and t not in ("break;", "#endif", "}") and (t.startswith("[") or t not in cur["calls"]):
				cur["calls"].append(t)
	timeline, _end = build_timeline(song)
	texts = []
	for sec in song["sections"]:
		part = next(p for p in timeline if p["sec"].get("name") == sec["name"])
		a, b = part["start"], part["start"] + part["dur"]
		lines = ["generierter Code (eingefroren, ohne show.yaml):"]
		for c in cases:
			if min(b, c["start"] + c["dur"]) - max(a, c["start"]) > 20 and not c["name"].startswith("BLACK (Ende)"):
				lines.append(f"{c['name']} (ab {fmt_time(c['start'])}): " + " ".join(c["calls"]))
				if c["why"]:
					lines.append("   " + c["why"])
		if len(lines) == 1:
			lines.append("zu dieser Zeit ist der generierte Code schon zu Ende (schwarz, dann Pausen-Loop)")
		texts.append("\n".join(lines))
	return texts


def table_texts(song_dir):
	"""Was in die Spalte "Effekt" gehört, je nachdem, was in der Firmware für diesen Song läuft -> (Song, Texte):
	  show.yaml + generated.cpp   die Gestaltung der Show (wie beim Generieren, effect_texts)
	  show.yaml ohne Code         dieselbe Gestaltung, mit dem Hinweis, dass in der Firmware noch der alte Code läuft
	  generated.cpp ohne Show     der eingefrorene generierte Code, über die Zeit zugeordnet (frozen_texts)
	  keins von beiden            der alte, handgeschriebene Code aus der Spalte "bisher (alter Code)" """
	song = load_song(song_dir)
	has_show, has_gen = (song_dir / SHOW_FILE).exists(), (song_dir / GEN_FILE).exists()
	if has_show:
		timeline, _code, _markers, errors = generate(song, fragments(skip=song_dir))
		if errors and has_gen:		# ohne Code ist die Show nur ein Plan: ihre offenen Punkte (z. B. Trailer-Sprung) stören hier nicht
			raise SongError("die Show hat Fehler - erst beheben:\n  - " + "\n  - ".join(errors))
		texts = effect_texts(song, timeline)
		if not has_gen:
			texts = ["Show gestaltet, aber noch NICHT generiert - in der Firmware läuft der alte Code. Geplant:\n" + t for t in texts]
		return song, texts
	if has_gen:
		return song, frozen_texts(song_dir, song)
	return song, [("alter Code (handgeschrieben, läuft so in der Firmware):\n" + sec["old"]) if sec.get("old") else ""
				  for sec in song["sections"]]


#==================================================================
#=========== Kommandos ============================================
#==================================================================

# Je Kommando der Befehlszeile eine Funktion. Rückgabe 0 = in Ordnung, 1 = Fehler (wird zum Rückgabewert
# des Programms).

# ohne Argument: alle Songs und ihren Stand auflisten
def cmd_list():
	print("Songs unter songs/ (generieren: songgen.py <Song>):\n")
	for d in song_dirs():
		if (d / GEN_FILE).exists():
			f = read_fragment(d / GEN_FILE)
			sid = f"#{f['id']}"
			if not table_path(d).exists():
				state = f"Code eingefroren (keine {TABLE_FILE}) - bleibt in der Firmware, wie er ist"
			elif not (d / SHOW_FILE).exists():
				state = f"Code eingefroren (keine {SHOW_FILE}) - bleibt in der Firmware, wie er ist"
			else:
				state = "aktuell" if is_current(d, f) else f"{TABLE_FILE}/{SHOW_FILE} seit der Generierung geändert"
		elif table_path(d).exists():
			state, sid = ("gestaltet, noch nicht generiert" if (d / SHOW_FILE).exists() else "noch keine Show"), ""
		else:
			state, sid = f"leer (keine {TABLE_FILE})", ""
		print(f"  {d.name:<28} {sid:>4}  {state}  ({len(versions(d))} Versionen)")
	return 0


# <Song>: laden, prüfen, Code erzeugen, Fragment + Version speichern, src/ neu zusammensetzen
def cmd_generate(song_dir, dry_run, note):
	song = load_song(song_dir)
	timeline, code, marker_lines, errors = generate(song, fragments(skip=song_dir))
	print_timeline(song, timeline)
	if trailer_jumps(song["id"]) or errors:
		print("  Part-Konstanten (songs_generated.h): " + ", ".join(f"{c}={n}" for c, n in song["_parts"]))
	if errors:
		print("\nFEHLER:", file=sys.stderr)
		for e in errors:
			print("  - " + e, file=sys.stderr)
		return 1
	if dry_run:
		print("\n(dry-run, nichts geschrieben)")
		return 0

	# Zuerst die Spalte "Effekt" der Tabelle nachtragen. Der Fingerabdruck der Tabelle (song["_table_sha"]) ändert
	# sich dadurch nicht: die Spalte zählt nicht mit, und write_effects() prüft, dass alles andere gleich geblieben ist.
	print("\nTabelle: " + update_table(song_dir, song, timeline))

	gen = song_dir / GEN_FILE
	if gen.exists():
		old = read_fragment(gen)
		if old["struktur_sha"] and old["struktur_sha"] != song["_table_sha"]:
			print(f"\n{TABLE_FILE} wurde seit der letzten Generierung geändert (von dir) - wird übernommen.")
		if old["code"] == code and old["markers"] == marker_lines:
			print("Der erzeugte Code ist identisch mit dem bisherigen.")
	write_lf(gen, fragment_text(song, code, marker_lines, song_dir))
	v = save_version(song_dir, note)
	print(f"\n-> songs/{song_dir.name}/{GEN_FILE}")
	print(f"-> Version {v.name} gespeichert" if v else "-> keine neue Version (genau dieser Stand ist schon gespeichert)")
	print(write_midi(song_dir, song, timeline))		# MIDI-Datei mit den Part-Sprüngen fürs DAW, passend zu diesem Code
	print_assembled(assemble())
	return 0


#==================================================================
#=========== MIDI-Datei mit den Part-Sprüngen =====================
#==================================================================
# Wunsch des Users (10.10.2026): zu jedem generierten Song eine kleine MIDI-Datei, die er in sein DAW (Cakewalk)
# importiert. Sie enthält genau die Befehle, die die LED-Geräte verstehen (alle auf MIDI-Kanal 10):
#   Control Change 22 = Song-ID      einmal, am StartBit (so weit hinter dem Anfang der ersten Zeile wie in der Tabelle)
#   Control Change 23 = Part-Nummer  auf der 1 jedes Parts der Tabelle (die case-Nummer im erzeugten Code)
# Damit kann er im DAW mitten im Song starten ("gezielt in einzelne Übergänge reinschauen"): sobald die Wiedergabe
# über eine Part-Grenze läuft, springen alle Geräte in diesen Part - ohne den Song von vorn zu hören.
# Die Part-Nummern hängen an der Show (ein tail verschiebt alle folgenden) - deshalb wird die Datei bei jeder
# Generierung neu geschrieben und heißt wie der Song-Ordner (songs/<Song>/<Song>.mid).
# Nicht enthalten sind:
#   - der erste Part (den startet CC 22) und die Parts, die beginnen, während auf der Matrix noch der Titel-Lauftext
#     läuft: die Matrix spielt dort eigene cases, ein Sprung würde den Lauftext abbrechen
#   - die zweite Hälfte geteilter Parts (tail): sie ist kein Part der Tabelle und läuft von selbst
#   - Part-Nummern über 127: mehr passt nicht in einen MIDI-Wert (Hinweis in der Ausgabe)
# Aufbau der Datei ("Standard MIDI File", Format 0 = eine Spur): Kopf "MThd", dann eine Spur "MTrk" aus Ereignissen.
# Vor jedem Ereignis steht der Abstand zum vorigen in Ticks (MIDI_PPQ Ticks = eine Viertel), geschrieben als Zahl
# variabler Länge (midi_vlq). Positionen werden aus den Taktnummern der Tabelle gerechnet, nicht aus Millisekunden -
# sie liegen im DAW deshalb exakt auf dem Taktstrich, auch bei einem Tempowechsel (BPM pro Part -> Tempo-Ereignis).
MIDI_PPQ = 960			# Ticks pro Viertelnote (Auflösung der Datei; so exportiert auch Cakewalk)
MIDI_CHANNEL = 10		# auf diesen Kanal hören die Geräte (midi_in.cpp)
MIDI_CC_SONG, MIDI_CC_PART = 22, 23


def midi_file_name(song_dir):
	return song_dir.name + ".mid"


# Zahl variabler Länge: je 7 Bit pro Byte, bei allen Bytes außer dem letzten ist das oberste Bit gesetzt
def midi_vlq(n):
	out = [n & 0x7F]
	n >>= 7
	while n:
		out.append((n & 0x7F) | 0x80)
		n >>= 7
	return bytes(reversed(out))


def midi_bytes(song, timeline):
	"""MIDI-Datei des Songs als Bytes + Liste von Hinweisen (was nicht enthalten ist)."""
	bpb = int(song.get("beats_per_bar", 4))
	first_bpm = timeline[0]["bpm"]
	# StartBit in Ticks. Kommt das Start-MIDI VOR Takt 1 (negativer Wert), rückt alles um diesen Vorlauf nach hinten.
	start_tick = round(midi_offset_ms(song) * first_bpm / 60000.0 * MIDI_PPQ)
	shift = max(0, -start_tick)
	# Ab wann spielt die Matrix wieder die gemeinsamen Parts? (Ende des Titel-Lauftexts; ohne Lauftext: von Anfang an)
	plans = song.get("_scroll_plans") or {}
	plan = plans.get("SCROLLMATRIX") or next(iter(plans.values()), None)
	join_ms = plan["join"]["start"] if plan else 0

	status = 0xB0 | (MIDI_CHANNEL - 1)		# 0xB0 = Control Change, untere 4 Bit = Kanal (ab 0 gezählt)
	events = [(start_tick + shift, 1, bytes([status, MIDI_CC_SONG, song["id"]]))]	# (Tick, Rang bei gleichem Tick, Bytes)
	notes, skipped, bpm = [], [], first_bpm
	first_von = song["sections"][0]["_von"]
	for i, p in enumerate(timeline):
		sec = p["sec"]
		if "_von" not in sec:			# tail, Vorlauf, Schluss-Black: keine Zeile der Tabelle
			continue
		tick = round((sec["_von"] - first_von) * bpb * MIDI_PPQ) + shift
		if p["bpm"] != bpm:				# Tempowechsel (BPM pro Part): Tempo-Ereignis vor dem Sprung
			bpm = p["bpm"]
			events.append((tick, 0, b"\xFF\x51\x03" + round(60000000 / bpm).to_bytes(3, "big")))
		if i == 0:
			continue					# den ersten Part startet CC 22
		if p["start"] < join_ms:
			skipped.append(sec["name"])
		elif p["case"] > 127:
			notes.append(f"'{sec['name']}' hat Part-Nummer {p['case']} - über 127 geht nicht als MIDI-Wert, kein Eintrag")
		else:
			events.append((tick, 1, bytes([status, MIDI_CC_PART, p["case"]])))
	if skipped:
		notes.append("ohne Eintrag, weil dort auf der Matrix noch der Titel-Lauftext läuft: " + ", ".join(skipped))

	name = (song["name"] + " LED").encode("ascii", "replace")
	track = bytearray(b"\x00\xFF\x03" + midi_vlq(len(name)) + name)						# Spurname
	track += b"\x00\xFF\x58\x04" + bytes([bpb, 2, 24, 8])									# Taktart bpb/4 (2 = 2 hoch 2 = Viertel)
	track += b"\x00\xFF\x51\x03" + round(60000000 / first_bpm).to_bytes(3, "big")			# Tempo: Mikrosekunden pro Viertel
	last = 0
	for tick, _rank, data in sorted(events):
		track += midi_vlq(tick - last) + data
		last = tick
	track += b"\x00\xFF\x2F\x00"															# Spurende
	head = b"MThd" + (6).to_bytes(4, "big") + (0).to_bytes(2, "big") + (1).to_bytes(2, "big") + MIDI_PPQ.to_bytes(2, "big")
	return head + b"MTrk" + len(track).to_bytes(4, "big") + bytes(track), notes


def write_midi(song_dir, song, timeline):
	"""songs/<Song>/<Song>.mid schreiben; Rückgabe: Text für die Ausgabe."""
	data, notes = midi_bytes(song, timeline)
	path = song_dir / midi_file_name(song_dir)
	try:
		path.write_bytes(data)
	except OSError as e:		# z. B. im DAW geöffnet und gesperrt
		return f"MIDI: {path.name} nicht geschrieben ({e})"
	count = data.count(bytes([0xB0 | (MIDI_CHANNEL - 1), MIDI_CC_PART]))
	return (f"-> songs/{song_dir.name}/{path.name}  (Kanal {MIDI_CHANNEL}: CC {MIDI_CC_SONG} = {song['id']} am StartBit, "
			f"{count} x CC {MIDI_CC_PART} = Part-Nummer auf den Part-Anfängen)" + "".join(f"\n   {n}" for n in notes))


def frozen_timeline(song_dir, song):
	"""Zeitplan für die MIDI-Datei eines Songs, dessen Code "eingefroren" ist (generated.cpp ohne show.yaml, z. B.
	Dancing On My Own). Ohne Show lässt sich der Zeitplan nicht aus der Tabelle berechnen - hier wird er deshalb aus
	den Kommentaren der case-Zeilen gelesen, die der Generator damals geschrieben hat ("// verse 1  8 T  15738ms
	@0:21.393"). So passen die Part-Nummern in der MIDI-Datei genau zu dem Code, der in der Firmware läuft.
	Rückgabe: Liste im Format von build_timeline(), soweit midi_bytes() es braucht (sec mit name und _von, bpm,
	start, case). Ausgelassen werden Tails und der Schluss-Black: sie sind keine eigene Zeile der Tabelle und werden
	beim Generieren auch nicht in die MIDI-Datei geschrieben."""
	bpb = int(song.get("beats_per_bar", 4))
	bpm = float(song["bpm"])
	bar_ms = bpb * 60000.0 / bpm			# Länge eines Takts in ms
	first_von = song["sections"][0]["_von"]
	offset = midi_offset_ms(song)			# so weit hinter Takt "first_von" kommt das Start-MIDI (= Zeit 0 des Codes)
	timeline = []
	for line in (song_dir / GEN_FILE).read_text(encoding="utf-8").splitlines():
		# Lauftext der Matrix ("case 1:	// Lauftext bis 0:21.393, ..."): bis dahin keine Part-Sprünge (wie beim Generieren)
		m = re.match(r"^	case \d+:	// Lauftext bis (\d+):(\d+\.\d+)", line)
		if m:
			join = int(m.group(1)) * 60000 + round(float(m.group(2)) * 1000)
			song["_scroll_plans"] = {"SCROLLMATRIX": {"join": {"start": join}}}
			continue
		m = FROZEN_CASE_RE.match(line)
		if not m or "(tail)" in m.group(2) or m.group(2).startswith("BLACK (Ende)"):
			continue
		start = int(m.group(4)) * 60000 + round(float(m.group(5)) * 1000)	# ms seit dem Start-MIDI
		# Zeit -> Taktnummer der Tabelle (Bruchteile erlaubt; midi_bytes rechnet daraus die Ticks)
		von = first_von + (offset + start) / bar_ms
		timeline.append({"sec": {"name": m.group(2).strip(), "_von": von}, "bpm": bpm, "start": start,
						 "dur": int(m.group(3)), "case": int(m.group(1))})
	if not timeline:
		raise SongError(f"{GEN_FILE}: keine Parts gefunden")
	return timeline


# <Song> --midi: nur die MIDI-Datei schreiben (kein neuer Code). Ohne <Song>: für alle generierten Songs.
# Gerechnet wird aus Tabelle + Show, wie sie jetzt sind - passt also nur zum Code, wenn der Song "aktuell" ist.
# Ein Song ohne show.yaml, aber mit generated.cpp (eingefroren): Zeitplan aus dem Code selbst (frozen_timeline).
def cmd_midi(song_dirs_):
	rc = 0
	for song_dir in song_dirs_:
		try:
			song = load_song(song_dir)
			if not (song_dir / SHOW_FILE).exists() and (song_dir / GEN_FILE).exists():
				print(write_midi(song_dir, song, frozen_timeline(song_dir, song)))
				continue
			timeline, _code, _markers, errors = generate(song, fragments(skip=song_dir))
			if errors:
				raise SongError("; ".join(errors))
			print(write_midi(song_dir, song, timeline))
		except SongError as e:
			print(f"{song_dir.name}: {e}", file=sys.stderr)
			rc = 1
	return rc


# <Song> --tabelle: nur die Spalte "Effekt" der Tabelle schreiben (z. B. wenn sie beim Generieren in Excel geöffnet war).
# Ohne <Song>: die Tabellen aller Songs. Code, Versionen und src/ bleiben, wie sie sind. Eine Tabelle im alten Format
# ("Effektidee") wird dabei umgestellt (struktur.ensure_effect_column).
def cmd_table(song_dirs_):
	failed = 0
	for song_dir in song_dirs_:
		if not table_path(song_dir).exists():
			print(f"{song_dir.name}: keine {TABLE_FILE}")
			continue
		try:
			song, texts = table_texts(song_dir)
			note = write_table_texts(song_dir, texts, song)
		except SongError as e:
			note = f"ACHTUNG: nicht geschrieben - {e}"
		failed += note.startswith("ACHTUNG")
		print(f"{song_dir.name}: {note}")
	return 1 if failed else 0


# <Song> --markierung-weg: das Gelb von --markieren und die Spalte "Alter Effekt (temporär)" wieder aus der Tabelle
# entfernen (struktur.clear_marks). Ohne <Song>: alle Tabellen. Code, Show und Versionen bleiben, wie sie sind.
def cmd_unmark(song_dirs_):
	failed = 0
	for song_dir in song_dirs_:
		if not table_path(song_dir).exists():
			continue
		try:
			note = st.clear_marks(table_path(song_dir))
		except st.TableError as e:
			note = f"ACHTUNG: nicht geändert - {e}"
			failed += 1
		print(f"{song_dir.name}: {note}")
	return 1 if failed else 0


# <Song> --vorschlag: die Vorschläge aus songs/<Song>/vorschlag.yaml in die Spalte "Neuer Vorschlag (KI)" der Tabelle
# schreiben (Wunsch des Users, 10.10.2026: beim Durchsehen der alten Songs sollen die Ideen für neue Szenen, Blinder und
# Farbwanderungen direkt neben dem Part stehen). Ohne <Song>: alle Songs, die eine vorschlag.yaml haben.
# Die Spalte ist nur Text zum Lesen: Code, Show, Versionen und src/ bleiben, wie sie sind. Was der User von den
# Vorschlägen haben will, trägt er selbst in "Änderungswunsch" ein - erst daraus entsteht eine Show.
# Aufbau der vorschlag.yaml:
#   parts:                    Partname (wie in der Tabelle, gleiche Namen nummeriert: "chorus 1 (2)") -> Vorschlag
#     "chorus 1": "SCENE_STAR in NEON, Blinder auf den Einsatz"
#   zeilen:                   optional, für Zwischenzeilen des Viertel-Rasters: von takt -> Vorschlag
#     32.75: "kurzer Blinder nur auf den Lampen"
# Parts ohne Eintrag bekommen eine leere Zelle (= "kann bleiben, wie es ist"). Ein Name, den es in der Tabelle nicht
# gibt, ist ein Fehler - sonst ginge ein Vorschlag nach einer Umbenennung still verloren.
def cmd_proposal(song_dirs_):
	failed = 0
	for song_dir in song_dirs_:
		src = song_dir / PROPOSAL_FILE
		try:
			if not src.exists():
				raise SongError(f"keine {PROPOSAL_FILE}")
			if not table_path(song_dir).exists():
				raise SongError(f"keine {TABLE_FILE}")
			data = yaml.safe_load(src.read_text(encoding="utf-8")) or {}
			parts, lines = data.get("parts") or {}, data.get("zeilen") or {}
			unknown = sorted(set(data) - {"parts", "zeilen"})
			if unknown or not isinstance(parts, dict) or not isinstance(lines, dict):
				raise SongError(f"{PROPOSAL_FILE}: erlaubt sind nur 'parts:' und 'zeilen:' (je Name bzw. von takt -> Text)"
								+ (f", unbekannt: {', '.join(unknown)}" if unknown else ""))
			names = [sec["name"] for sec in read_table(table_path(song_dir), song_dir.name)["sections"]]
			wrong = [str(n) for n in parts if str(n) not in names]
			if wrong:
				raise SongError(f"{PROPOSAL_FILE}: diese Parts gibt es in der Tabelle nicht: {', '.join(wrong)}\n"
								f"   Parts der Tabelle: {', '.join(names)}")
			by_name = {str(n): str(t).strip() for n, t in parts.items() if t}
			note = st.write_proposals(table_path(song_dir), [by_name.get(n) for n in names],
									  {von: str(t).strip() for von, t in lines.items() if t})
			note += f" - {len(by_name)} von {len(names)} Parts mit Vorschlag"
		except (SongError, st.TableError, yaml.YAMLError) as e:
			note = f"ACHTUNG: nicht geschrieben - {e}"
		failed += note.startswith("ACHTUNG")
		print(f"{song_dir.name}: {note}")
	return 1 if failed else 0


# <Song> --versions: die gespeicherten Versionen auflisten
def cmd_versions(song_dir):
	vs = versions(song_dir)
	if not vs:
		print(f"songs/{song_dir.name}: noch keine Versionen")
		return 0
	print(f"Versionen von songs/{song_dir.name} (zurückholen: songgen.py {song_dir.name} --restore <Version>):\n")
	for v in vs:
		info = yaml.safe_load((v / "info.yaml").read_text(encoding="utf-8")) if (v / "info.yaml").exists() else {}
		active = same_as_version(song_dir, v, (SHOW_FILE, GEN_FILE))
		fits = info.get("code_passt_zu_tabelle_und_show", info.get("code_passt_zu_yaml", True))
		print(f"  {v.name}{'  <- aktiv' if active else ''}  {info.get('notiz') or ''}"
			  + ("" if (v / TABLE_FILE).exists() else "  (ohne Tabelle: nur Show + Code)")
			  + ("" if fits else "  (Code älter als Tabelle/Show)"))
	return 0


# <Song> --restore <Version>: eine Version wieder aktiv machen. Der bisherige Stand wird vorher selbst als
# Version gesichert, es geht also nichts verloren. Hier ersetzt das Werkzeug die ganze struktur.xlsx - und zwar
# durch die eigene, früher gespeicherte Fassung des Users (sonst schreibt es dort nur die Spalte "Effekt").
def cmd_restore(song_dir, version):
	hit = [v for v in versions(song_dir) if v.name == version] or [v for v in versions(song_dir) if v.name.startswith(version)]
	if len(hit) != 1:
		raise SongError(f"Version '{version}' {'nicht gefunden' if not hit else 'ist nicht eindeutig'} - siehe --versions")
	vdir = hit[0]
	frag = read_fragment(vdir / GEN_FILE)
	table, has_table = table_path(song_dir), (vdir / TABLE_FILE).exists()
	if has_table and table.exists():
		try:
			with open(table, "r+b"):	# in Excel geöffnet -> gesperrt: abbrechen, bevor irgendetwas zurückkopiert ist
				pass
		except OSError:
			raise SongError(f"{TABLE_FILE} ist gesperrt (in Excel geöffnet?) - bitte schließen und noch einmal")

	saved = save_version(song_dir, f"automatisch vor Restore von {vdir.name}")
	if saved:
		print(f"Bisheriger Stand gesichert als Version {saved.name}")

	# zurück kommt der ganze Stand: Tabelle + show.yaml + generated.cpp (der bisherige ist oben gesichert)
	if (vdir / SHOW_FILE).exists():
		shutil.copy2(vdir / SHOW_FILE, song_dir / SHOW_FILE)
	elif (song_dir / SHOW_FILE).exists():
		(song_dir / SHOW_FILE).unlink()
	shutil.copy2(vdir / GEN_FILE, song_dir / GEN_FILE)
	if has_table:
		table.parent.mkdir(parents=True, exist_ok=True)
		shutil.copy2(vdir / TABLE_FILE, table)
		print(f"Version {vdir.name} ist wieder aktiv: {TABLE_FILE} + {SHOW_FILE} + {GEN_FILE} (Code 1:1 wie gespeichert)")
	else:
		print(f"Version {vdir.name} ist wieder aktiv: {SHOW_FILE} + {GEN_FILE} (Code 1:1 wie gespeichert)\n"
			  f"\nACHTUNG: diese Version stammt aus der Zeit vor der Tabelle und enthält keine {TABLE_FILE}. Deine heutige\n"
			  f"  Tabelle bleibt, wie sie ist - beim nächsten Generieren gilt sie, die Show muss dann zu ihr passen.")
		print_assembled(assemble())
		return 0
	try:
		song = load_song(song_dir)
		_tl, code, marker_lines, _e = generate(song, fragments(skip=song_dir))
		same = code == frag["code"] and marker_lines == frag["markers"]
	except SongError:
		same = False
	print("\nKontrolle: der heutige Generator erzeugt aus dieser Version exakt denselben Code." if same else
		  "\nHinweis: der heutige Generator würde aus dieser Version anderen Code erzeugen (Werkzeug oder Header geändert).\n"
		  "  Verwendet wird der gespeicherte Code, unverändert.")
	print_assembled(assemble())
	return 0


def cmd_new(name):
	"""Neuen Song-Ordner mit leerer Tabelle anlegen (Kopie der Vorlage). Eine vorhandene Tabelle bleibt unberührt."""
	if not re.fullmatch(r"[A-Za-z0-9_\-]+", name):
		raise SongError(f"Ordnername '{name}': nur Buchstaben, Ziffern, _ und - (z. B. Vogue_v1)")
	path = SONGS_DIR / name / TABLE_DIR / TABLE_FILE
	if path.exists():
		raise SongError(f"{path.relative_to(ROOT).as_posix()} gibt es schon - sie wird nicht überschrieben")
	if not TEMPLATE.is_file():
		raise SongError(f"Vorlage {TEMPLATE.relative_to(ROOT).as_posix()} fehlt")
	path.parent.mkdir(parents=True, exist_ok=True)
	shutil.copyfile(TEMPLATE, path)
	print(f"Tabelle angelegt: {path.relative_to(ROOT).as_posix()}\n"
		  f"In Excel ausfüllen und speichern (Titel, Midi-StartNummer, BPM, StartBit, pro Part eine Zeile, letzte Zeile 'Ende';\n"
		  f"Wünsche in die Spalte '{st.WISH_TITLE}', die Spalte '{st.EFFECT_TITLE}' füllt das Werkzeug), dann Claude die Show gestalten lassen.\n"
		  f"Zwischen den Parts stehen eingeklappte Zwischenzeilen im Viertel-Raster (Plus am linken Rand): dort kann ein Wunsch\n"
		  f"genau an seiner Stelle stehen. Stimmen die Takte nicht mit der Vorlage überein, die Zwischenzeilen löschen, die Parts\n"
		  f"eintragen und danach mit 'songgen.py {name} --raster' eine neu gerasterte Kopie anlegen lassen.")
	return 0


# <Song> --raster: neben die Tabelle eine gerasterte Kopie legen (quelle/struktur-raster.xlsx): dieselbe Tabelle mit
# einer Zeile je Vierteltakt zwischen den Parts. Die Tabelle des Users bleibt unberührt - er sieht sich die Kopie an
# und ersetzt seine struktur.xlsx selbst damit. Code, Versionen und src/ bleiben, wie sie sind.
def cmd_raster(song_dir):
	table = table_path(song_dir)
	if not table.exists():
		raise SongError(f"{song_dir.name}: keine {TABLE_FILE}")
	dst = table.parent / st.RASTER_FILE
	try:
		count = st.write_raster(table, dst)
	except st.TableError as e:
		raise SongError(f"{song_dir.name}: {e}")
	rel = dst.relative_to(ROOT).as_posix()
	# Hat die Tabelle schon alle Zeilen, entsteht die Kopie trotzdem: sie bekommt die Gliederung in drei Ebenen neu
	print(f"Gerasterte Kopie angelegt: {rel} ({count} Zwischenzeilen eingefügt, Inhalt geprüft: derselbe wie in {TABLE_FILE})\n"
		  f"Drei Ebenen, Knöpfe oben links: 1 = nur die Parts, 2 = dazu die vollen Takte, 3 = dazu die Viertel.\n"
		  f"Das Plus am linken Rand öffnet einen einzelnen Part bzw. Takt. Angelegt ist alles eingeklappt.\n"
		  f"Wenn sie passt: {TABLE_FILE} in Excel schließen und selbst durch die Kopie ersetzen (die Kopie in {TABLE_FILE}\n"
		  f"umbenennen). Deine Tabelle wurde nicht verändert; an Code und Versionen ändert der Tausch nichts.")
	return 0


# Taktnummern in einer show.yaml um delta verschieben - als Text, damit Kommentare und Schreibweise bleiben.
# delta ist eine Zahl (alle Taktnummern um denselben Betrag, --takt-ab) oder eine Funktion "alte Taktnummer -> neue"
# (--part-loeschen: nur was hinter dem gelöschten Part liegt, rückt nach vorn).
# Betroffen sind nur die zwei Stellen, an denen die Show eine Taktnummer der Tabelle nennt:
#   bar: 31.5            (Position eines Blinders = 'von takt' der Zwischenzeile)
#   cues: {31.5: "..."}  (Antwort auf den Wunsch in dieser Zwischenzeile; als Block oder in einer Zeile mit {})
# Alles andere in der Show sind Beats ab Part-Beginn und hängt nicht an der Zählung der Tabelle.
# Zur Kontrolle wird die Show vorher und nachher als YAML gelesen: der Unterschied darf nur in genau diesen Zahlen
# liegen, sonst SongError (dann wird nichts geschrieben). Taktnummern in Kommentaren und Texten bleiben stehen.
# Die drei Muster unten sind "reguläre Ausdrücke" (Suchmuster): \d+(?:\.\d+)? = eine Zahl mit oder ohne Komma-Teil.
BAR_KEY_RE = re.compile(r"(\bbar:\s*)(\d+(?:\.\d+)?)")			# "bar: 31.5"
CUE_KEY_RE = re.compile(r"^(\s*)(\d+(?:\.\d+)?)(\s*:)")			# Zeile im cues-Block: "      31.5: ..."
CUE_FLOW_RE = re.compile(r"([{,]\s*)(\d+(?:\.\d+)?)(\s*:)")		# in einer Zeile: "{31.5: ..., 32: ...}"
def shift_show_bars(text, delta):
	# "callable" = lässt sich aufrufen wie eine Funktion. Eine Zahl wird hier in die passende Funktion verpackt.
	new_bar = delta if callable(delta) else (lambda von: st.neat(von + delta))

	def moved(num):
		return st.fmt(new_bar(float(num)))
	out, cue_indent = [], None		# cue_indent: Einrückung der Zeile "cues:", solange wir in ihrem Block sind
	for line in text.split("\n"):
		comment = line.lstrip().startswith("#")
		indent = len(line) - len(line.lstrip())
		if cue_indent is not None and line.strip() and not comment:
			if indent > cue_indent:		# tiefer eingerückt als "cues:" -> eine Zeile "von takt: Text"
				out.append(CUE_KEY_RE.sub(lambda m: m.group(1) + moved(m.group(2)) + m.group(3), line, count=1))
				continue
			cue_indent = None			# Block zu Ende
		if line.strip() and not comment:
			line = BAR_KEY_RE.sub(lambda m: m.group(1) + moved(m.group(2)), line)
			m = re.match(r"\s*cues:\s*(.*)$", line)
			if m:
				rest = m.group(1).strip()
				if rest.startswith("{"):
					head, flow = line.split("{", 1)
					line = head + CUE_FLOW_RE.sub(lambda k: k.group(1) + moved(k.group(2)) + k.group(3), "{" + flow)
				elif not rest or rest.startswith("#"):
					cue_indent = indent
		out.append(line)
	new = "\n".join(out)

	def expect(node):		# so muss die gelesene Show danach aussehen
		if isinstance(node, dict):
			res = {}
			for k, v in node.items():
				if k == "cues" and isinstance(v, dict):
					res[k] = {new_bar(float(von)): t for von, t in v.items()}
				elif k == "bar" and isinstance(v, (int, float)) and not isinstance(v, bool):
					res[k] = new_bar(v)
				else:
					res[k] = expect(v)
			return res
		return [expect(x) for x in node] if isinstance(node, list) else node
	if yaml.safe_load(new) != expect(yaml.safe_load(text)):
		raise SongError(f"{SHOW_FILE}: die Taktnummern (bar:, cues:) lassen sich nicht sicher automatisch verschieben - nichts geändert")
	return new


# Der erzeugte Code eines Songs ohne Kommentare - zum Vergleich "ist der Song noch derselbe?" (in den Kommentaren
# können Taktnummern stehen, die sich beim Umnummerieren ändern dürfen).
def code_without_comments(song_dir):
	code = generate(load_song(song_dir), fragments(skip=song_dir))[1]
	return [line.split("//", 1)[0].rstrip() for line in code.split("\n")]


# <Song> --takt-ab N: die Tabelle so umnummerieren, dass ihre erste Zeile Takt N ist (N = 1: wie im DAW Cakewalk),
# und die Taktnummern in der show.yaml mitziehen. Der Song bleibt derselbe (es zählen nur die Abstände) - zur Kontrolle
# wird der erzeugte Code vorher und nachher verglichen (ohne Kommentare). Danach normal generieren: die Spalte "Effekt"
# der Zwischenzeilen und die gespeicherte Version passen dann wieder zum neuen Stand.
# Reihenfolge: erst alles berechnen und prüfen (Show), dann die Tabelle schreiben (struktur.shift_bars prüft selbst),
# zuletzt die Show. Songs ohne show.yaml: nur die Tabelle.
def cmd_shift(song_dir, start):
	table, show_path = table_path(song_dir), song_dir / SHOW_FILE
	if not table.exists():
		raise SongError(f"{song_dir.name}: keine {TABLE_FILE}")
	try:
		first = st.read_table(table)["_table"]["von"][0]
		delta = st.neat(start - first)
		if not delta:
			print(f"{song_dir.name}: die Tabelle beginnt schon bei Takt {st.fmt(start)} - nichts zu tun")
			return 0
		new_show = code_before = None
		if show_path.exists():
			raw = show_path.read_bytes().decode("utf-8")
			crlf = "\r\n" in raw		# Zeilenenden der Datei beibehalten (Windows: \r\n)
			new_show = shift_show_bars(raw.replace("\r\n", "\n"), delta)
			code_before = code_without_comments(song_dir)
		st.shift_bars(table, start)
	except st.TableError as e:
		raise SongError(f"{song_dir.name}: {e}")
	checked = ""
	if new_show is not None:
		show_path.write_bytes((new_show.replace("\n", "\r\n") if crlf else new_show).encode("utf-8"))
		if code_without_comments(song_dir) != code_before:
			raise SongError(f"{song_dir.name}: der erzeugte Code wäre nach dem Umnummerieren nicht mehr derselbe - bitte prüfen "
							f"(Tabelle und {SHOW_FILE} sind schon geändert; zurück mit --takt-ab {st.fmt(first)})")
		checked = f"; bar: und cues: in {SHOW_FILE} mitgezogen, erzeugter Code geprüft: unverändert"
	print(f"{song_dir.name}: Taktnummern um {st.fmt(delta)} verschoben, die Tabelle beginnt jetzt bei Takt {st.fmt(start)}{checked}.\n"
		  f"Jetzt neu generieren (songgen.py {song_dir.name}), damit Version und Spalte '{st.EFFECT_TITLE}' zum neuen Stand passen.")
	return 0


# <Song> --anfang-ab N: den Song vorn verlängern - vor die erste Zeile der Tabelle kommen Rasterzeilen ab Takt N
# (struktur.extend_start, mit Kontrolle; Wunsch des Users 18.10.2026 zu Enjoy The Silence). Der erste Part wird länger,
# alle Parts danach behalten Taktnummer und Länge - bar: und cues: der Show bleiben also richtig. Danach kann
# --part-name aus einer der neuen Zeilen einen eigenen Part machen.
def cmd_extend(song_dir, start):
	table = table_path(song_dir)
	if not table.exists():
		raise SongError(f"{song_dir.name}: keine {TABLE_FILE}")
	try:
		n = st.extend_start(table, start)
	except st.TableError as e:
		raise SongError(f"{song_dir.name}: {e}")
	print(f"{song_dir.name}: {n} Zeilen ab Takt {st.fmt(start)} vor die erste Zeile eingefügt (Inhalt der alten Zeilen geprüft: unverändert).\n"
		  f"Der erste Part beginnt jetzt bei Takt {st.fmt(start)}. Jetzt neu generieren (songgen.py {song_dir.name}).")
	return 0


# <Song> --part-loeschen VON / --part-name VON=NAME: die Part-Gliederung der Tabelle ändern (Wunsch des Users,
# 17.10.2026: steht in seinem Änderungswunsch "löschen" oder ein neuer Part, passt Claude die Parts selbst an - über
# dieses Werkzeug, die Tabelle selbst darf Claude nicht schreiben). Die Arbeit macht struktur.edit_parts(), mit Kontrolle.
# Rücken durch ein Löschen Parts nach vorn, wandern bar: und cues: der Show dahinter mit (shift_show_bars). Steht eine
# davon IM gelöschten Part, bricht das Kommando vorher ab - die Antwort gehört dann aus der Show entfernt.
# Partnamen in der Show (sections:) passt das Kommando nicht an: das macht Claude danach in show.yaml, songgen.py meldet
# beim Generieren, welcher Abschnitt keinen Part mehr hat.
#   deletes  Liste 'von takt' der zu löschenden Parts; names  Liste "VON=NAME" ("VON=" = kein eigener Part mehr)
def cmd_parts(song_dir, deletes, names):
	table, show_path = table_path(song_dir), song_dir / SHOW_FILE
	if not table.exists():
		raise SongError(f"{song_dir.name}: keine {TABLE_FILE}")
	named = {}
	for item in names:
		von, sep, name = item.partition("=")
		try:
			named[st.neat(float(von.replace(",", ".")))] = name
		except ValueError:
			sep = ""
		if not sep:
			raise SongError(f"--part-name {item!r}: Form VON=NAME, z. B. --part-name 93=outro")
	deletes = [st.neat(float(str(v).replace(",", "."))) for v in deletes]
	try:
		tbl = st.read_table(table)["_table"]
		bounds = tbl["von"] + [tbl["end_von"]]
		cut = [(v, next(b for b in bounds if b > v)) for v in deletes if v in tbl["von"]]	# (Beginn, Ende) je gelöschtem Part

		def new_bar(von):		# Taktnummer der Show vorher -> nachher
			inside = [c for c in cut if c[0] <= von < c[1]]
			if inside:
				raise SongError(f"{SHOW_FILE}: Takt {st.fmt(von)} (bar: oder cues:) liegt im gelöschten Part ab Takt "
								f"{st.fmt(inside[0][0])} - erst dort aus der Show entfernen")
			return st.neat(von - sum(e - b for b, e in cut if von >= e))
		new_show = None
		if show_path.exists() and cut:
			raw = show_path.read_bytes().decode("utf-8")
			crlf = "\r\n" in raw		# Zeilenenden der Datei beibehalten (Windows: \r\n)
			new_show = shift_show_bars(raw.replace("\r\n", "\n"), new_bar)
			if new_show == raw.replace("\r\n", "\n"):
				new_show = None
		report = st.edit_parts(table, deletes, named)
	except st.TableError as e:
		raise SongError(f"{song_dir.name}: {e}")
	if new_show is not None:
		show_path.write_bytes((new_show.replace("\n", "\r\n") if crlf else new_show).encode("utf-8"))
		report.append(f"bar: und cues: in {SHOW_FILE} hinter dem gelöschten Part mitgezogen")
	print(f"{song_dir.name}: Tabelle geändert (Inhalt der übrigen Zeilen geprüft: unverändert)\n   " + "\n   ".join(report) +
		  f"\nJetzt {SHOW_FILE} an die Parts anpassen und neu generieren (songgen.py {song_dir.name}).")
	return 0


#==================================================================
#=========== JSON-Export für die Ablauf-Ansicht (tools/showview) ==
#==================================================================
# --json gibt den Ablauf eines Songs als JSON aus - für das Rust-Programm tools/showview/, das ihn als Zeitstrahl
# zeichnet. Der Export rechnet genau wie das Generieren (load_song + generate), schreibt aber NICHTS: weder die
# Tabelle noch generated.cpp, show.yaml, Versionen oder src/. So zeigt die Ansicht immer dieselben Zeiten, die auch
# im erzeugten Code stehen - die Zeitrechnung (Tails, Vorlauf, Start-MIDI, Schluss-Black) gibt es nur hier.
# JSON_SCHEMA zählt hoch, wenn sich der Aufbau der Ausgabe so ändert, dass showview angepasst werden muss.
JSON_SCHEMA = 1
# Die Geräte auf der Bühne, von links nach rechts (Bühnenplatz wie CASCADE_STAGE_POS), und ihre Geräteklasse
# (Schlüssel unter devices: in show.yaml). GITBOARD (Teensy) ist nicht mehr im Einsatz und fehlt deshalb.
JSON_STAGE = (("LAMPE1", "lamp"), ("RINASBASS", "guitar"), ("SCROLLMATRIX", "matrix"), ("ANDRESGIT", "guitar"), ("LAMPE2", "lamp"))


def json_clean(value):
	"""Wert für json.dumps vorbereiten: interne Schlüssel (beginnen mit "_", z. B. _prev/_next - die zeigen im Kreis auf
	andere Parts) fallen weg, Tupel werden Listen, Schlüssel werden Text, alles Unbekannte wird zu Text."""
	if isinstance(value, dict):
		return {str(k): json_clean(v) for k, v in value.items() if not str(k).startswith("_")}
	if isinstance(value, (list, tuple)):
		return [json_clean(v) for v in value]
	if value is None or isinstance(value, (bool, int, float, str)):
		return value
	return str(value)


def json_device_calls(part, song):
	"""Je Bühnengerät der Aufruf, den es in diesem Part bekommt: Einzelgerät vor Geräteklasse vor Szene/fx
	(dieselbe Rangfolge wie die #if-Blöcke in gen_function). Ergebnis {Gerät: {"call": Text, "own": True/False}};
	own = True heißt: das Gerät hat in show.yaml eine eigene Angabe (devices:)."""
	devices = part["sec"].get("devices") or {}
	base = default_call(part, song)
	out = {}
	for dev, cls in JSON_STAGE:
		key = dev if dev in devices else (cls if cls in devices else None)
		out[dev] = {"call": fill(devices[key], part, song).rstrip(";") if key else base.rstrip(";"), "own": key is not None}
	return out


def json_scroll_plan(plan):
	"""Lauftext-Plan (plan_scroll) ohne die Verweise auf ganze Parts - nur Zeiten in ms ab Song-Beginn."""
	if not plan:
		return None
	start = plan.get("start", 0)
	out = {"text": plan["text"], "mode": plan["mode"], "start": start, "scroll": plan["scroll"],
		   "wait": plan.get("wait", 0), "join_case": plan["join"]["case"], "join_start": plan["join"]["start"]}
	if plan["mode"] == "fill":
		out.update(fill_start=start + plan["scroll"], fill_dur=plan["fill_dur"], fill_case=plan["fill_part"]["case"])
	return out


def json_part(part, song):
	"""Ein Part der Timeline als JSON-Dictionary: Zeiten in ms ab dem Start-MIDI, die Rohangaben aus show.yaml und
	Tabelle (sec), dazu was daraus berechnet ist: Aufruf je Gerät, Blinder in ms, Beschreibung wie in der Tabelle."""
	sec = part["sec"]
	blinders, berrs = blinder_specs(part, song)
	try:
		lines = effect_lines(part, song)
	except SongError as e:		# eine kaputte Angabe in einem Part soll die ganze Ansicht nicht verhindern
		lines = [f"FEHLER: {e}"]
	return {
		"case": part["case"], "next": part["next"], "name": sec.get("name", ""),
		"start": part["start"], "dur": part["dur"], "bpm": part["bpm"],
		"beats_per_bar": sec.get("beats_per_bar", song.get("beats_per_bar", 4)),
		"lead": part.get("lead", 0),							# nur im ersten Part: ms der Tabellenzeile vor dem Start-MIDI
		"bar_from": sec.get("_von"), "bar_to": sec.get("_bis"),	# Taktnummern der Tabelle (fehlen bei tail und Ende)
		"parent": sec.get("_parent"),							# gesetzt bei einem tail: Name des Abschnitts
		"devices": json_device_calls(part, song),
		"blinders": [{"at_ms": b["at_ms"], "len_ms": b["len_ms"], "every": b["every"], "amount": b["amount"],
					  "color": "scheme" if b["scheme_col"] else b["col"], "devices": b["devs"],
					  "attack_ms": b["shape"][0] if b["shape"] else 0, "hold_ms": b["shape"][1] if b["shape"] else 0,
					  "carry": b["carry"], "title": b["title"],
					  "cascade": {"step_ms": b["casc"]["step_ms"], "steps": dict(zip(CASCADE_DEVICES, b["casc"]["steps"]))} if b["casc"] else None}
					 for b in blinders],
		"text_info": part.get("text_info"),
		"lines": lines,
		"errors": berrs,
		"sec": json_clean(sec),
	}


def cmd_json(song_dir, out_path=None):
	"""--json: Ablauf EINES Songs als JSON (ohne song_dir: Liste aller Songs). Ausgabe auf stdout oder in out_path."""
	import json		# nur hier gebraucht - deshalb erst hier geladen
	if song_dir is None:
		data = {"schema": JSON_SCHEMA, "songs": []}
		for d in song_dirs():
			entry = {"dir": d.name, "table": table_path(d).exists(), "show": (d / SHOW_FILE).exists(), "generated": (d / GEN_FILE).exists()}
			if entry["generated"]:
				f = read_fragment(d / GEN_FILE)
				entry.update(id=f["id"], name=f["name"])
			data["songs"].append(entry)
	else:
		song = load_song(song_dir)
		timeline, _code, _markers, errors = generate(song, fragments(skip=song_dir))	# generate() schreibt nichts
		entry = song.get("_entry")
		data = {
			"schema": JSON_SCHEMA,
			"song": {k: song.get(k) for k in ("id", "name", "bpm", "function", "scheme", "next_song", "trailer_entry",
											  "end_black_ms", "beats_per_bar")}
					| {"dir": song_dir.name, "midi_offset": offset_text(song), "scroll_text": song.get("scroll_text", True)},
			"stage": [d for d, _c in JSON_STAGE],
			"parts": [json_part(p, song) for p in timeline],
			"scroll": {d: json_scroll_plan(p) for d, p in (song.get("_scroll_plans") or {}).items()},
			"entry_scroll": {d: json_scroll_plan(p) for d, p in entry["plans"].items()} if entry else None,
			"notes": song.get("_notes", []),
			"errors": errors,
		}
	text = json.dumps(data, ensure_ascii=False, indent=1)
	if out_path:
		Path(out_path).write_text(text, encoding="utf-8")	# nur die Datei, die der Aufrufer ausdrücklich nennt
	else:
		print(text)
	return 0


# Hauptprogramm: Befehlszeile auswerten und das passende Kommando ausführen
def main():
	ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
	ap.add_argument("song", nargs="?", help="Ordnername unter songs/ (Anfang genügt)")
	ap.add_argument("--dry-run", action="store_true", help="nur Timeline anzeigen, nichts schreiben")
	ap.add_argument("--note", default="", help="Notiz zur gespeicherten Version")
	ap.add_argument("--versions", action="store_true", help="gespeicherte Versionen des Songs auflisten")
	ap.add_argument("--restore", metavar="VERSION", help="Version wieder aktiv machen (Tabelle + show.yaml + Code)")
	ap.add_argument("--assemble", action="store_true", help="nur src/ aus den generated.cpp aller Songs neu zusammensetzen")
	ap.add_argument("--tabelle", action="store_true", help=f"nur die Spalte '{st.EFFECT_TITLE}' der Tabelle schreiben (kein neuer Code); ohne <Song>: alle Tabellen")
	ap.add_argument("--markieren", action="store_true", help=f"beim Schreiben der Spalte '{st.EFFECT_TITLE}' jede geänderte Zelle gelb färben und den alten Text in die Spalte '{st.OLD_EFFECT_TITLE}' schreiben (mit Generieren oder --tabelle)")
	ap.add_argument("--markierung-weg", action="store_true", help=f"Gelb und Spalte '{st.OLD_EFFECT_TITLE}' wieder aus der Tabelle entfernen; ohne <Song>: alle Tabellen")
	ap.add_argument("--vorschlag", action="store_true", help=f"{PROPOSAL_FILE} des Songs in die Spalte '{st.PROPOSAL_TITLE}' der Tabelle schreiben (kein neuer Code); ohne <Song>: alle Songs mit {PROPOSAL_FILE}")
	ap.add_argument("--midi", action="store_true", help="nur die MIDI-Datei mit den Part-Sprüngen schreiben (songs/<Song>/<Song>.mid, Kanal 10: CC 22 Song, CC 23 Parts; kein neuer Code); ohne <Song>: alle generierten Songs")
	ap.add_argument("--neu", action="store_true", help=f"songs/<Song>/quelle/{TABLE_FILE} aus der Vorlage anlegen (Name genau wie angegeben)")
	ap.add_argument("--raster", action="store_true", help=f"gerasterte Kopie der Tabelle anlegen (quelle/{st.RASTER_FILE}, eine Zeile je Vierteltakt); die Tabelle selbst bleibt unberührt")
	ap.add_argument("--takt-ab", type=float, metavar="N", help="Taktnummern der Tabelle verschieben, so dass ihre erste Zeile Takt N ist (1 = wie im DAW); bar:/cues: der Show wandern mit, der Song bleibt derselbe")
	ap.add_argument("--anfang-ab", type=float, metavar="N", help="den Song vorn verlängern: Rasterzeilen ab Takt N vor die erste Zeile der Tabelle einfügen (der erste Part wird länger, alles danach bleibt)")
	ap.add_argument("--part-loeschen", action="append", default=[], metavar="VON", help="Part ab Takt VON samt Zwischenzeilen aus der Tabelle löschen, alles dahinter rückt nach vorn (mehrfach möglich)")
	ap.add_argument("--part-name", action="append", default=[], metavar="VON=NAME", help="der Zeile mit Takt VON den Songpart NAME geben: Zwischenzeile -> neuer Part, Part -> umbenannt; VON= (leer) macht den Part zur Zwischenzeile (mehrfach möglich)")
	ap.add_argument("--json", action="store_true", help="nur lesen: Ablauf des Songs als JSON ausgeben (für tools/showview, schreibt nichts); ohne <Song>: Liste aller Songs")
	ap.add_argument("--json-out", metavar="DATEI", help="mit --json: JSON in diese Datei statt auf den Bildschirm")
	args = ap.parse_args()
	for stream in (sys.stdout, sys.stderr):
		stream.reconfigure(encoding="utf-8")
	global MARK_CHANGES
	MARK_CHANGES = args.markieren

	try:
		if args.json:
			return cmd_json(find_song_dir(args.song) if args.song else None, args.json_out)
		if args.assemble:
			print_assembled(assemble())
			return 0
		if args.tabelle and not args.song:
			return cmd_table(song_dirs())
		if args.markierung_weg and not args.song:
			return cmd_unmark(song_dirs())
		if args.vorschlag and not args.song:
			return cmd_proposal([d for d in song_dirs() if (d / PROPOSAL_FILE).exists()])
		if args.midi and not args.song:
			return cmd_midi([d for d in song_dirs() if (d / GEN_FILE).exists() and (d / SHOW_FILE).exists()])
		if not args.song:
			return cmd_list()
		if args.neu:
			return cmd_new(args.song)
		song_dir = find_song_dir(args.song)
		if args.versions:
			return cmd_versions(song_dir)
		if args.restore:
			return cmd_restore(song_dir, args.restore)
		if args.raster:
			return cmd_raster(song_dir)
		if args.takt_ab is not None:
			return cmd_shift(song_dir, args.takt_ab)
		if args.anfang_ab is not None:
			return cmd_extend(song_dir, args.anfang_ab)
		if args.part_loeschen or args.part_name:
			return cmd_parts(song_dir, args.part_loeschen, args.part_name)
		if args.vorschlag:
			return cmd_proposal([song_dir])
		if args.midi:
			return cmd_midi([song_dir])
		if args.tabelle:
			return cmd_table([song_dir])
		if args.markierung_weg:
			return cmd_unmark([song_dir])
		return cmd_generate(song_dir, args.dry_run, args.note)
	except SongError as e:
		print(f"FEHLER: {e}", file=sys.stderr)
		return 1


if __name__ == "__main__":
	sys.exit(main())
