// crowd.rs - das "Publikum" im Reiter Bühne: nachgebildete PixMob-Armbänder.
//
// Die Simulator-DLL einer Lampe mit IR-Sender (heute lampe2, HAS_PIXMOB_IR) liefert über sim_pixmob() die Befehle, die
// sie gesendet hätte - mit dem Zeitpunkt, in dem der Rahmen fertig ist (dann reagieren die Bänder), zurückgelesen aus den
// echten Bits (sim/simPixmob.cpp). Diese Datei spielt sie auf einer Schar von Bändern ab, so wie echte Bänder es tun:
//   - Jedes Band würfelt bei jedem Befehl selbst, ob es mitmacht (chance in Prozent) - daraus entsteht das Funkeln.
//   - Macht es mit, leuchtet es in der Farbe des Befehls mit dessen Hüllkurve: attack (linear einblenden), sustain (voll
//     halten), release (linear ausblenden). Ein neuer Befehl ersetzt den alten; ein Band, das nicht mitmacht, behält
//     seinen bisherigen Zustand.
//   - "Do Reset" schaltet alle Bänder sofort aus.
// Hier steckt nur die Rechnerei (mit Tests, `cargo test`); gezeichnet wird in stage.rs (draw_crowd).
//
// Vereinfachungen: alle Bänder empfangen jeden Befehl (Reichweite und Abschattung bleiben außen vor); die Bänder blenden
// linear (ob echte Bänder eine Kurve benutzen, ist nicht bekannt).

use crate::sim::PixCmd;

/// Ein Armband: fester Platz in der Publikumsreihe und sein aktueller Leuchtvorgang.
#[derive(Clone, Debug)]
pub struct Band {
    pub x: f32,          // Platz waagerecht, 0..1 (links .. rechts)
    pub y: f32,          // Platz senkrecht, 0..1 (hinten .. vorne)
    color: [f32; 3],     // Farbe des letzten Befehls, den das Band angenommen hat
    start_ms: f64,       // Zeitpunkt dieses Befehls (Simulator-ms)
    attack: f64,         // Hüllkurve in ms
    sustain: f64,
    release: f64,
    active: bool,        // leuchtet gerade ein Befehl (sonst aus)
}

/// Alle Bänder und die Befehle, die noch nicht dran sind.
#[derive(Default)]
pub struct Crowd {
    pub bands: Vec<Band>,
    pending: Vec<PixCmd>, // abgeholte Befehle, deren Zeitpunkt noch kommt (aufsteigend sortiert)
    rng: u64,             // Zustand des Zufallsgenerators (xorshift)
    pub received: usize,  // so viele Befehle sind seit dem Start angekommen (für die Beschriftung)
}

impl Crowd {
    /// `n` Bänder in drei versetzten Reihen mit etwas Zufall im Platz (Startwert `seed`, wie beim Einschalten).
    pub fn new(n: usize, seed: u32) -> Crowd {
        let mut c = Crowd { bands: Vec::with_capacity(n), pending: Vec::new(), rng: seed as u64 * 2654435761 + 1, received: 0 };
        let rows = 3;
        let per_row = n.div_ceil(rows).max(1); // div_ceil = aufrunden: 50 / 3 -> 17
        for i in 0..n {
            let (row, col) = (i / per_row, i % per_row);
            // versetzte Reihen (jede zweite um einen halben Platz verschoben) + Zufall: wirkt wie eine Menschenmenge
            let jx = c.rand01() as f32 - 0.5;
            let jy = c.rand01() as f32 - 0.5;
            let x = (col as f32 + 0.5 + if row % 2 == 1 { 0.5 } else { 0.0 } + jx * 0.5) / (per_row as f32 + 0.5);
            let y = (row as f32 + 0.5 + jy * 0.4) / rows as f32;
            c.bands.push(Band { x, y, color: [0.0; 3], start_ms: 0.0, attack: 0.0, sustain: 0.0, release: 0.0, active: false });
        }
        c
    }

    /// Zufallszahl 0..1 (xorshift64: schnell, für Funkeln völlig ausreichend, ohne zusätzliche Bibliothek).
    fn rand01(&mut self) -> f64 {
        let mut x = self.rng;
        x ^= x << 13;
        x ^= x >> 7;
        x ^= x << 17;
        self.rng = x;
        (x >> 11) as f64 / (1u64 << 53) as f64
    }

    /// Neu abgeholte Befehle übernehmen (sie dürfen in der Zukunft liegen: ein Rahmen, der gerade gesendet wird).
    pub fn push(&mut self, cmds: Vec<PixCmd>) {
        self.received += cmds.len();
        self.pending.extend(cmds);
        // stabil nach Zeit sortieren (mehrere Sender = mehrere DLLs liefern getrennt)
        self.pending.sort_by(|a, b| a.time_ms.total_cmp(&b.time_ms));
    }

    /// Alle Befehle bis `now_ms` (Simulator-Zeit) auf die Bänder anwenden.
    pub fn advance(&mut self, now_ms: f64) {
        let due = self.pending.iter().take_while(|c| c.time_ms <= now_ms).count();
        let cmds: Vec<PixCmd> = self.pending.drain(..due).collect();
        for cmd in cmds {
            if !cmd.valid {
                continue;
            }
            if cmd.reset {
                for b in self.bands.iter_mut() {
                    b.active = false;
                }
                continue;
            }
            for i in 0..self.bands.len() {
                // jedes Band würfelt selbst (chance 100 = immer)
                if cmd.chance < 100 && self.rand01() * 100.0 >= cmd.chance as f64 {
                    continue;
                }
                let b = &mut self.bands[i];
                b.color = [cmd.r as f32, cmd.g as f32, cmd.b as f32];
                b.start_ms = cmd.time_ms;
                b.attack = cmd.attack_ms as f64;
                b.sustain = cmd.sustain_ms as f64;
                b.release = cmd.release_ms as f64;
                b.active = true;
            }
        }
    }

    /// Helligkeit eines Bandes zum Zeitpunkt `now_ms`: 0..1 nach der Hüllkurve seines letzten Befehls.
    pub fn level(b: &Band, now_ms: f64) -> f32 {
        if !b.active {
            return 0.0;
        }
        let t = now_ms - b.start_ms;
        if t < 0.0 {
            0.0
        } else if t < b.attack {
            (t / b.attack) as f32
        } else if t < b.attack + b.sustain {
            1.0
        } else if t < b.attack + b.sustain + b.release {
            1.0 - ((t - b.attack - b.sustain) / b.release) as f32
        } else {
            0.0
        }
    }

    /// Farbe eines Bandes (0..255 je Kanal) zum Zeitpunkt `now_ms`, schon mit der Helligkeit verrechnet.
    pub fn color(b: &Band, now_ms: f64) -> [f32; 3] {
        let l = Self::level(b, now_ms);
        [b.color[0] * l, b.color[1] * l, b.color[2] * l]
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn cmd(t: f64, rgb: [i32; 3], a: i32, s: i32, r: i32, chance: i32) -> PixCmd {
        PixCmd { time_ms: t, valid: true, reset: false, r: rgb[0], g: rgb[1], b: rgb[2], attack_ms: a, sustain_ms: s, release_ms: r, chance }
    }

    /// chance 100: alle Bänder leuchten, Hüllkurve wie angegeben (einblenden, halten, ausblenden).
    #[test]
    fn envelope_and_full_chance() {
        let mut c = Crowd::new(30, 7);
        c.push(vec![cmd(1000.0, [252, 0, 0], 100, 200, 400, 100)]);
        c.advance(999.0);
        assert!(c.bands.iter().all(|b| Crowd::level(b, 999.0) == 0.0), "vor dem Zeitpunkt noch dunkel");
        c.advance(1000.0);
        let b = &c.bands[0];
        assert!((Crowd::level(b, 1050.0) - 0.5).abs() < 1e-6, "Hälfte des Einblendens");
        assert_eq!(Crowd::level(b, 1200.0), 1.0, "halten");
        assert!((Crowd::level(b, 1500.0) - 0.5).abs() < 1e-6, "Hälfte des Ausblendens");
        assert_eq!(Crowd::level(b, 1800.0), 0.0, "vorbei");
        assert!(c.bands.iter().all(|b| Crowd::level(b, 1200.0) == 1.0), "alle Bänder machen mit");
        assert_eq!(Crowd::color(b, 1200.0), [252.0, 0.0, 0.0]);
    }

    /// chance 50: ungefähr die Hälfte der Bänder (jedes würfelt selbst).
    #[test]
    fn chance_is_rolled_per_band() {
        let mut c = Crowd::new(1000, 3);
        c.push(vec![cmd(0.0, [0, 252, 0], 0, 500, 0, 50)]);
        c.advance(0.0);
        let lit = c.bands.iter().filter(|b| Crowd::level(b, 10.0) > 0.0).count();
        assert!((400..=600).contains(&lit), "{lit} von 1000 statt etwa 500");
    }

    /// Do Reset schaltet sofort alles aus; ein Band, das bei einem Befehl nicht mitmacht, behält seinen Zustand.
    #[test]
    fn reset_and_keep() {
        let mut c = Crowd::new(20, 1);
        c.push(vec![cmd(0.0, [252, 252, 252], 0, 3840, 0, 100)]);
        c.advance(0.0);
        c.push(vec![cmd(100.0, [252, 0, 0], 0, 3840, 0, 4)]); // kaum ein Band macht mit
        c.advance(100.0);
        let white = c.bands.iter().filter(|b| Crowd::color(b, 200.0) == [252.0, 252.0, 252.0]).count();
        assert!(white >= 15, "die meisten bleiben weiß ({white})");
        let mut r = cmd(300.0, [0, 0, 0], 0, 0, 0, 100);
        r.reset = true;
        c.push(vec![r]);
        c.advance(300.0);
        assert!(c.bands.iter().all(|b| Crowd::level(b, 300.0) == 0.0));
        assert_eq!(c.received, 3);
    }
}
