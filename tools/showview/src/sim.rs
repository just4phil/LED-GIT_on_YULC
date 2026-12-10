// sim.rs - lädt eine Simulator-DLL (sim/bin/sim_<gerät>.dll) und ruft ihre C-Funktionen auf.
//
// Die DLL enthält die ECHTEN Firmware-Quellen des Geräts (Effekte, Songs, Ausgabestufe ...), übersetzt für
// Windows (gebaut von tools/build_sim.py, Schnittstelle: sim/simApi.h). Hier steckt nur die Rust-Seite:
// DLL laden, Funktionen heraussuchen und eine "sichere Hülle" (struct Sim) darum legen, damit der Rest des
// Programms keinen `unsafe`-Code braucht.
//
// Rust-Idiome in dieser Datei:
//   unsafe              Rust prüft Zeiger und Aufrufe in fremden Bibliotheken nicht. Wer `unsafe { ... }` schreibt,
//                       verspricht dem Compiler, dass er selbst aufpasst. Hier ist es nur an den DLL-Aufrufen.
//   extern "C" fn       eine Funktion mit der C-Aufrufkonvention - die einzige Sprache, die Rust (MSVC) und die
//                       DLL (MinGW-g++) sicher gemeinsam sprechen.
//   #[repr(C)]          die Struktur im Speicher genau so anordnen wie in C (Reihenfolge und Größe der Felder),
//                       sonst würden die Bytes der DLL falsch gelesen.
//   Drop                Trait (Schnittstelle) mit der Funktion drop(), die Rust automatisch aufruft, wenn ein
//                       Wert nicht mehr gebraucht wird - hier: DLL entladen und die Kopie löschen.
//
// Schnittstellen-Version 4 (sim/simApi.h): + sim_pixmob(), die PixMob-Befehle einer Lampe mit IR-Sender (crowd.rs).

use libloading::Library;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU32, Ordering};

/// Gerätebeschreibung der DLL; genau wie `SimInfo` in sim/simApi.h (gleiche Felder in gleicher Reihenfolge).
#[repr(C)]
#[derive(Clone, Copy)]
pub struct SimInfo {
    name: [u8; 16],      // Gerätename als C-Text (Ende = Byte 0)
    pub device_class: i32, // 1 = Gitarre/Bass, 2 = Lampe, 3 = Matrix
    pub num_leds: i32,
    pub leds_out: i32, // so viele LEDs liefert sim_frame() je Ausgang
    pub matrix_w: i32,
    pub matrix_h: i32,
    pub has_markers: i32,
    pub strap_leds: i32, // LEDs des Gurts an Ausgang 2 (Gitarre/Bass 60, sonst 0)
    // ab Schnittstellen-Version 2: Lage der LED-Kette auf der Kontur (nur bei Gitarre/Bass von Bedeutung)
    pub head_tip_idx: i32,     // LED-Nummer an der Kopfplatten-Spitze
    pub loop_dir: i32,         // +1 / -1: Richtung der LED-Nummern ab der Kopfspitze
    pub strap_pin_pos: i32,    // Konturposition, an der der Gurt ansetzt
    pub zone_neck_up_start: i32, // Konturposition: Anfang der Hals-Oberkante (mit den Markern)
    pub zone_head_up_start: i32, // Konturposition: Ende der Hals-Oberkante
    pub bund_min: i32,         // erste LED des dunklen Griffbretts mit den Bund-Markern (0 = keine Marker)
    pub bund_max: i32,         // erste LED hinter dem Griffbrett
    // ab Schnittstellen-Version 3 (Lampen)
    pub lamp_idx0_at_bottom: i32, // 1 = LED 0 sitzt unten am Lampenstreifen, 0 = oben
}

/// Ein PixMob-Befehl, wie ihn die DLL liefert; genau wie `SimPixmobCmd` in sim/simApi.h (Schnittstellen-Version 4).
#[repr(C)]
#[derive(Clone, Copy, Default)]
struct RawPixmobCmd {
    time_ms: u32,
    valid: i32,
    reset: i32,
    r: i32,
    g: i32,
    b: i32,
    attack_ms: i32,
    sustain_ms: i32,
    release_ms: i32,
    chance: i32,
}

/// Ein PixMob-Befehl für das Publikum (crowd.rs): Zeitpunkt, in dem die Bänder reagieren (Simulator-ms seit dem
/// Einschalten), Farbe 0..252, Hüllkurve in ms, chance in Prozent; `reset` = alle Bänder aus.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct PixCmd {
    pub time_ms: f64,
    pub valid: bool,
    pub reset: bool,
    pub r: i32,
    pub g: i32,
    pub b: i32,
    pub attack_ms: i32,
    pub sustain_ms: i32,
    pub release_ms: i32,
    pub chance: i32,
}

impl SimInfo {
    /// Der Gerätename als normaler Rust-Text.
    pub fn name(&self) -> String {
        let end = self.name.iter().position(|&b| b == 0).unwrap_or(self.name.len());
        String::from_utf8_lossy(&self.name[..end]).into_owned()
    }
}

// Die Funktionstypen der DLL (Gegenstücke zu simApi.h). `unsafe extern "C" fn(...)` = Zeiger auf eine C-Funktion.
type FnVersion = unsafe extern "C" fn() -> i32;
type FnInfo = unsafe extern "C" fn(*mut SimInfo);
type FnReset = unsafe extern "C" fn(u32);
type FnMidi = unsafe extern "C" fn(i32, i32, i32);
type FnAdvance = unsafe extern "C" fn(u32);
type FnFrame = unsafe extern "C" fn(*mut u8, *mut u8, *mut i32) -> i32;
type FnState = unsafe extern "C" fn(*mut i32, *mut i32, *mut u32);
type FnXY = unsafe extern "C" fn(i32, i32) -> i32;
type FnPixmob = unsafe extern "C" fn(*mut RawPixmobCmd, i32) -> i32;

/// Eine geladene Simulator-DLL mit ihren Funktionen.
pub struct Sim {
    // Die Bibliothek muss leben, solange die Funktionszeiger unten benutzt werden. Option, damit drop() sie
    // vor dem Löschen der Datei gezielt entladen kann (take()).
    lib: Option<Library>,
    temp: PathBuf, // die Kopie der DLL, aus der geladen wurde (wird beim Entladen gelöscht)
    reset: FnReset,
    midi: FnMidi,
    advance: FnAdvance,
    frame: FnFrame,
    state: FnState,
    xy: FnXY,
    pixmob: FnPixmob,
    pub info: SimInfo,
}

/// Zähler für eindeutige Namen der DLL-Kopien (mehrere Starts im selben Programm).
static COPY_COUNTER: AtomicU32 = AtomicU32::new(0);

impl Sim {
    /// DLL laden. Die Datei wird zuerst in den Temp-Ordner kopiert und von dort geladen: Windows sperrt eine
    /// geladene DLL, mit der Kopie lässt sich `python tools/build_sim.py` auch bei offenem Fenster ausführen.
    /// Jedes Laden gibt der DLL außerdem ein frisches Gedächtnis (alle Variablen wie nach dem Einschalten).
    pub fn load(path: &Path) -> Result<Sim, String> {
        let n = COPY_COUNTER.fetch_add(1, Ordering::Relaxed);
        let temp = std::env::temp_dir().join(format!("showview_sim_{}_{}.dll", std::process::id(), n));
        std::fs::copy(path, &temp).map_err(|e| format!("DLL konnte nicht kopiert werden: {e}"))?;
        // unsafe: Laden einer fremden DLL führt deren Startcode aus; get() liefert die Funktion unter ihrem Namen.
        unsafe {
            let lib = Library::new(&temp).map_err(|e| format!("DLL nicht ladbar: {e}"))?;
            // Kleines Makro (Textbaustein): eine Funktion unter ihrem Namen in der DLL suchen und als einfachen
            // Funktionszeiger herausholen (der Zeiger ist kopierbar und unabhängig von der Ausleihe an `lib`)
            macro_rules! sym {
                ($name:literal, $t:ty) => {
                    *lib.get::<$t>($name).map_err(|e| format!("Funktion {} fehlt in der DLL: {e}", String::from_utf8_lossy($name)))?
                };
            }
            let version: FnVersion = sym!(b"sim_api_version", FnVersion);
            if version() != 4 {
                return Err(format!("DLL hat Schnittstellen-Version {}, erwartet 4 - neu bauen: python tools/build_sim.py", version()));
            }
            let info_fn: FnInfo = sym!(b"sim_info", FnInfo);
            let mut info = SimInfo { name: [0; 16], device_class: 0, num_leds: 0, leds_out: 0, matrix_w: 0, matrix_h: 0, has_markers: 0, strap_leds: 0, head_tip_idx: 0, loop_dir: 0, strap_pin_pos: 0, zone_neck_up_start: 0, zone_head_up_start: 0, bund_min: 0, bund_max: 0, lamp_idx0_at_bottom: 0 };
            info_fn(&mut info);
            Ok(Sim {
                reset: sym!(b"sim_reset", FnReset),
                midi: sym!(b"sim_midi", FnMidi),
                advance: sym!(b"sim_advance", FnAdvance),
                frame: sym!(b"sim_frame", FnFrame),
                state: sym!(b"sim_state", FnState),
                xy: sym!(b"sim_xy", FnXY),
                pixmob: sym!(b"sim_pixmob", FnPixmob),
                info,
                lib: Some(lib),
                temp,
            })
        }
    }

    /// Einschalt-Zustand herstellen (Uhr 0, Song 0).
    pub fn reset(&mut self, seed: u32) {
        unsafe { (self.reset)(seed) }
    }

    /// Ein MIDI-Controller-Befehl (Kanal 1-16, CC-Nummer, Wert), z. B. (10, 22, 30) = Song 30 starten.
    pub fn midi(&mut self, channel: i32, cc: i32, value: i32) {
        unsafe { (self.midi)(channel, cc, value) }
    }

    /// Simulierte Zeit um `ms` Millisekunden vorstellen (die Show rechnet dabei ihre Bilder).
    pub fn advance(&mut self, ms: u32) {
        unsafe { (self.advance)(ms) }
    }

    /// Das zuletzt gesendete Bild holen: füllt `out1` (Ausgang 1, RGB je LED, `leds_out` x 3 Byte) und, wenn
    /// angegeben, `out2` (Ausgang 2 = Gurt bei Gitarre/Bass, gleiche Länge). Liefert (Bildnummer, Helligkeit 0..255).
    /// Beide Puffer müssen mindestens `leds_out * 3` Bytes lang sein.
    pub fn frame(&self, out1: &mut [u8], out2: Option<&mut [u8]>) -> (i32, i32) {
        let need = self.info.leds_out as usize * 3;
        assert!(out1.len() >= need, "Puffer zu klein");
        let mut brightness = 255;
        // *mut u8 = veränderbarer Zeiger auf das erste Byte; null = "diesen Ausgang nicht liefern"
        let p2 = match out2 {
            Some(b) => {
                assert!(b.len() >= need, "Puffer 2 zu klein");
                b.as_mut_ptr()
            }
            None => std::ptr::null_mut(),
        };
        let n = unsafe { (self.frame)(out1.as_mut_ptr(), p2, &mut brightness) };
        (n, brightness)
    }

    /// (Song-ID, Part, Millisekunden seit Part-Beginn)
    pub fn state(&self) -> (i32, i32, u32) {
        let (mut song, mut part, mut ms) = (0, 0, 0u32);
        unsafe { (self.state)(&mut song, &mut part, &mut ms) };
        (song, part, ms)
    }

    /// LED-Nummer zur Matrix-Koordinate (x = Spalte, y = Zeile, 0/0 oben links), None außerhalb.
    pub fn xy(&self, x: i32, y: i32) -> Option<usize> {
        let i = unsafe { (self.xy)(x, y) };
        if i < 0 { None } else { Some(i as usize) }
    }
}

impl Sim {
    /// Die PixMob-Befehle, die seit dem letzten Aufruf fertig gesendet wurden (leer bei Geräten ohne IR-Sender).
    pub fn pixmob(&mut self) -> Vec<PixCmd> {
        let mut out = Vec::new();
        let mut buf = [RawPixmobCmd::default(); 64];
        loop {
            let n = unsafe { (self.pixmob)(buf.as_mut_ptr(), buf.len() as i32) }.max(0) as usize;
            out.extend(buf[..n].iter().map(|c| PixCmd {
                time_ms: c.time_ms as f64,
                valid: c.valid != 0,
                reset: c.reset != 0,
                r: c.r,
                g: c.g,
                b: c.b,
                attack_ms: c.attack_ms,
                sustain_ms: c.sustain_ms,
                release_ms: c.release_ms,
                chance: c.chance,
            }));
            if n < buf.len() {
                return out; // Puffer nicht voll geworden: alles abgeholt
            }
        }
    }
}

impl Drop for Sim {
    /// Beim Wegwerfen: DLL entladen, dann die Temp-Kopie löschen (geht erst nach dem Entladen).
    fn drop(&mut self) {
        drop(self.lib.take());
        let _ = std::fs::remove_file(&self.temp);
    }
}
