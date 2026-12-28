#!/usr/bin/env python3
"""Compose the power metal battle music and render it to MP3.

Every song below is original and written as data: chords, melodies in scale degrees, and rhythm patterns. The script
turns each one into MIDI, plays the MIDI with FluidSynth one instrument at a time, and mixes the parts with ffmpeg.

Needs libfluidsynth 2+, ffmpeg with libmp3lame, and a General MIDI soundfont. The published tracks were made with
FluidR3_GM.sf2 (MIT license, package fluid-soundfont-gm on Debian and Ubuntu).

    battle_music.py --check                       check the melodies against the chords, writes nothing
    battle_music.py --soundfont X.sf2 --out DIR   write DIR/*.mp3 and DIR/midi/*.mid
"""
import argparse
import ctypes
import ctypes.util
import random
import re
import struct
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from pathlib import Path

PPQ = 480
NOTE = {'C': 0, 'D': 2, 'E': 4, 'F': 5, 'G': 7, 'A': 9, 'B': 11}
MINOR = [0, 2, 3, 5, 7, 8, 10]
MAJOR = [0, 2, 4, 5, 7, 9, 11]
BASS, CHUG_L, CHUG_R, RHY_L, RHY_R = 'bass', 'chug_l', 'chug_r', 'rhythm_l', 'rhythm_r'
LEAD1, LEAD2, KEYS, STRINGS, ORGAN, DRUMS = 'lead1', 'lead2', 'keys', 'strings', 'organ', 'drums'

# stem: (channel, General MIDI program, reverb, loudness in the mix in LUFS, ffmpeg filter)
AMP = 'highpass=f=90,volume=26dB,asoftclip=type=tanh,highpass=f=80,lowpass=f=4200,equalizer=f=110:t=q:w=1:g=4,' \
      'equalizer=f=500:t=q:w=1:g=-4,equalizer=f=2400:t=q:w=1:g=3'
CRUNCH = 'highpass=f=85,equalizer=f=400:t=q:w=1:g=-3,equalizer=f=2500:t=q:w=1:g=2,lowpass=f=7000'
SOLO = 'highpass=f=180,equalizer=f=1500:t=q:w=1:g=2,lowpass=f=7500,aecho=0.9:0.7:270|405:0.18|0.09'
STEMS = {
    DRUMS: (9, 16, 25, -18.5, 'equalizer=f=65:t=q:w=1:g=3,equalizer=f=4500:t=q:w=1:g=3'),
    BASS: (0, 34, 0, -22, 'highpass=f=40,lowpass=f=3500,acompressor=threshold=0.1:ratio=4'),
    CHUG_L: (1, 28, 0, -26, AMP + ',pan=stereo|c0=c0|c1=0.12*c0'),
    CHUG_R: (1, 28, 0, -26, AMP + ',pan=stereo|c0=0.12*c0|c1=c0'),
    RHY_L: (2, 30, 8, -23.5, CRUNCH + ',pan=stereo|c0=c0|c1=0.15*c0'),
    RHY_R: (2, 29, 8, -23.5, CRUNCH + ',pan=stereo|c0=0.15*c0|c1=c0'),
    LEAD1: (3, 30, 45, -20, SOLO + ',pan=stereo|c0=c0|c1=0.7*c1'),
    LEAD2: (4, 29, 45, -22, SOLO + ',pan=stereo|c0=0.6*c0|c1=c1'),
    KEYS: (5, 6, 40, -23, 'highpass=f=200'),
    STRINGS: (6, 48, 60, -26, 'highpass=f=180'),
    ORGAN: (7, 19, 60, -26, 'highpass=f=100'),
}

# One bar each: X an open chord, x a muted chug, . let it ring, - silence. 16 steps, or 12 for a triplet feel.
RHYTHMS = {
    'gallop': 'X.xxx.xxx.xxx.xx', 'gallop2': 'X.xxX.xxX.xxX.xx', 'chug': 'XxxxxxxxXxxxxxxx', 'eighth': 'X.x.x.x.X.x.x.x.',
    'speed': 'X.xxxxxxX.xxxxxx', 'open': 'X...............', 'half': 'X.......X.......', 'push': 'X.....X.....X...',
    'drive': 'X.x.x.X.x.x.X.x.', 'shuffle': 'X.xx.xx.xx.x', 'shuffle2': 'X.xX.xX.xX.x', 'open3': 'X...........',
}
KICK, SNARE, HAT, OPEN_HAT, RIDE, BELL, CRASH, CRASH2, CHINA = 36, 38, 42, 46, 51, 53, 49, 57, 52
GROOVES = {
    'gallop': {KICK: 'x.xx..xxx.xx..xx', SNARE: '....x.......x...', HAT: 'x.x.x.x.x.x.x.x.'},
    'double': {KICK: 'xxxxxxxxxxxxxxxx', SNARE: '....x.......x...', RIDE: 'x...x...x...x...', BELL: '..x...x...x...x.'},
    'doublehat': {KICK: 'xxxxxxxxxxxxxxxx', SNARE: '....x.......x...', OPEN_HAT: 'x...x...x...x...'},
    'speed': {KICK: 'x...x.x.x...x.x.', SNARE: '..x...x...x...x.', HAT: 'x.x.x.x.x.x.x.x.'},
    'rock': {KICK: 'x.....x.x.x.....', SNARE: '....x.......x...', HAT: 'x.x.x.x.x.x.x.x.'},
    'stomp': {KICK: 'x..x..x.x..x....', SNARE: '....x.......x..x', OPEN_HAT: 'x...x...x...x...'},
    'half': {KICK: 'x.x.x.x...x.x.xx', SNARE: '........x.......', CRASH2: 'x...x...x...x...'},
    'toms': {KICK: 'x...x...x...x...', 45: 'x..x..x.x..x..x.', 41: '......x.......xx'},
    'ride': {KICK: 'x.......x.......', RIDE: 'x...x.x.x...x.x.'},
    'shuffle': {KICK: 'x.xx.xx.xx.x', SNARE: '...x.....x..', HAT: 'x..x..x..x..'},
    'shuffle2': {KICK: 'xxxxxxxxxxxx', SNARE: '...x.....x..', RIDE: 'x.xx.xx.xx.x'},
    'none': {},
}


def chord(symbol):
    """'F#m' -> (pitch class of the root, pitch classes)."""
    m = re.fullmatch(r'([A-G])([#b]?)(m?)', symbol)
    root = (NOTE[m[1]] + {'#': 1, 'b': -1, '': 0}[m[2]]) % 12
    return root, [root, (root + (3 if m[3] else 4)) % 12, (root + 7) % 12]


class Song:
    def __init__(self, title, bpm, tonic, scale, low, seed, shuffle=False):
        self.title, self.bpm, self.tonic, self.scale, self.low, self.shuffle = title, bpm, tonic, scale, low, shuffle
        self.rng = random.Random(seed)
        self.beat = Fraction(0)
        self.shift = 0
        self.notes = {s: [] for s in STEMS}  # (beat, length, pitch, velocity)
        self.wobble = {LEAD1: [], LEAD2: []}  # (beat, vibrato depth)
        self.tempos = [(Fraction(0), bpm)]
        self.programs = {}
        self.clashes = []
        self.where = ''

    # --- helpers
    def add(self, stem, at, length, pitch, velocity):
        self.notes[stem].append((at, length, pitch + (0 if stem == DRUMS else self.shift), velocity))

    def scale_for(self, tones):
        """The scale with its nearest notes bent to the chord, so 7 is raised over a major V."""
        pcs = [(self.tonic + s) % 12 for s in self.scale]
        out = list(self.scale)
        for t in tones:
            if t not in pcs:
                i = next((i for i, p in enumerate(pcs) if i and (t - p) % 12 == 1 and p not in tones), None)
                if i is not None:
                    out[i] += 1
                else:
                    i = next(i for i, p in enumerate(pcs) if (p - t) % 12 == 1)
                    out[i] -= 1
        return out

    def pitch(self, degree, tones, base=None):
        scale = self.scale_for(tones)
        octave, i = divmod(degree - 1, 7)
        return (self.tonic if base is None else base) + 12 * octave + scale[i]

    def root(self, pc):
        return self.low + (pc - self.low) % 12

    @staticmethod
    def bars(chords):
        """'Em C/D' -> per bar a list of (start beat, beats, symbol)."""
        out = []
        for bar in chords.split():
            parts = bar.split('/')
            size = Fraction(4, len(parts))
            out.append([(i * size, size, p) for i, p in enumerate(parts)])
        return out

    # --- one section of the song
    def section(self, name, chords, rhythm='gallop', groove='gallop', lead=None, harmony=None, solo=None, riff=None,
                pad=None, arp=None, bass=True, fill=True, crash=True, up=0, bpm=None, keys_lead=False, level=0):
        self.where, self.shift = f'{self.title} / {name}', up
        if bpm:
            self.tempos.append((self.beat, bpm))
        bars = self.bars(chords)
        spans = [(self.beat + 4 * b + at, size, chord(s)) for b, bar in enumerate(bars) for at, size, s in bar]
        end = self.beat + 4 * len(bars)

        if riff:
            self.play_riff(riff, end, bass)
        elif rhythm:
            self.play_rhythm(rhythm, spans, bass)
        elif bass:
            for at, size, (pc, _) in spans:
                self.add(BASS, at, size, self.root(pc) - 12, 92)
        if lead:
            self.play_melody(lead, spans, harmony, KEYS if keys_lead else LEAD1, level)
        if solo:
            self.play_solo(solo.split(), spans)
        for stem in (pad or '').split():
            self.play_pad(stem, spans)
        if arp:
            self.play_arp(arp, spans)
        self.play_drums(groove, len(bars), fill, crash)
        self.beat = end

    def play_rhythm(self, name, spans, bass):
        pattern = RHYTHMS[name]
        step = Fraction(4, len(pattern))
        for n, (at, size, (pc, _)) in enumerate(spans):
            root = self.root(pc)
            steps = int(size / step)
            if size < 4:  # a chord change inside a bar gets its own accent
                part = 'X' + pattern[1:steps]
            else:
                part = pattern
            following = self.root(spans[(n + 1) % len(spans)][2][0])
            for i, c in enumerate(part):
                if c not in 'Xx':
                    continue
                j = i + 1
                while j < steps and part[j] == '.':
                    j += 1
                self.strum(at + i * step, (j - i) * step, root, c == 'X')
                if bass:
                    low = root - 12
                    tail = steps - i
                    if name != 'open' and n % 2 and tail <= len(pattern) // 4 and i:  # run into the next chord
                        low += {0: 0, 1: 7, 2: 12}[min(2, sum(k in 'Xx' for k in part[steps - len(pattern) // 4:i]))] \
                            if following == root else (7 if tail > 2 else 0)
                    self.add(BASS, at + i * step, (j - i) * step * Fraction(9, 10), low, 104 if c == 'X' else 92)

    def strum(self, at, length, root, is_open):
        if is_open:
            for stem in (RHY_L, RHY_R):
                for k, p in enumerate((0, 7, 12)):
                    self.add(stem, at + Fraction(k, 160), length * Fraction(23, 25), root + p, 104)
            for stem in (CHUG_L, CHUG_R):
                self.add(stem, at, min(length, Fraction(1, 4)), root, 100)
        else:
            for stem in (RHY_L, RHY_R):
                self.add(stem, at, length * Fraction(1, 2), root, 74)
            for stem in (CHUG_L, CHUG_R):
                self.add(stem, at, length * Fraction(3, 4), root, 108)
                self.add(stem, at, length * Fraction(3, 4), root + 7, 84)

    def play_riff(self, riff, end, bass):
        """Tokens like 1p:.75 (power chord) and 1m:1/4 (muted), in scale degrees from the low tonic."""
        tones = [self.tonic % 12]
        base = self.root(self.tonic % 12)
        at = self.beat
        while at < end:
            for token in riff.split():
                m = re.fullmatch(r'(-?\d+)(b?)([pm]):(\S+)', token)
                length = Fraction(m[4])
                p = self.pitch(int(m[1]), tones, base) - (1 if m[2] else 0)
                self.strum(at, length, p, m[3] == 'p')
                if bass:
                    self.add(BASS, at, length * Fraction(9, 10), p - 12, 104)
                at += length
        assert at == end, f'{self.where}: the riff does not fill the section'

    def play_melody(self, text, spans, harmony, stem, level):
        at, length = self.beat, Fraction(1)
        end = spans[-1][0] + spans[-1][1]
        last = None
        for token in text.replace('|', ' ').split():
            what, _, size = token.partition(':')
            length = Fraction(size) if size else length
            if what != 'r':
                _, _, (_, tones) = next(s for s in reversed(spans) if s[0] <= at)
                degree = int(what)
                p = self.pitch(degree, tones)
                if (at - self.beat) % 2 == 0 and p % 12 not in tones:
                    self.clashes.append(f'{self.where}: bar {int((at - self.beat) / 4) + 1} beat '
                                        f'{int((at - self.beat) % 4) + 1}, degree {what} is not in the chord')
                self.sing(stem, at, length, p, 108 + level)
                if harmony:
                    shift = harmony
                    if length >= 1:  # held notes stay inside the chord
                        shift = min((h for h in (harmony, harmony - 1, harmony + 1, harmony - 2)),
                                    key=lambda h: (self.pitch(degree + h, tones) % 12 not in tones, abs(h - harmony)))
                    self.sing(LEAD2, at, length, self.pitch(degree + shift, tones), 100 + level)
                last = p
            at += length
        assert at == end, f'{self.where}: the melody is {at - self.beat} beats, the chords {end - self.beat}'
        return last

    def sing(self, stem, at, length, p, velocity):
        self.add(stem, at, length * Fraction(24, 25), p, velocity)
        if stem in self.wobble and length >= 1:
            self.wobble[stem] += [(at, 0), (at + Fraction(2, 5), 45), (at + length * Fraction(4, 5), 80),
                                  (at + length * Fraction(24, 25), 0)]

    def play_solo(self, kinds, spans):
        """One kind per chord, repeated: seq, rise, sweep, pedal or trem, in lead1, lead2 (2 at the end) or keys (k)."""
        group = 3 if self.shuffle else 4
        step = Fraction(1, group)
        for n, (at, size, (_, tones)) in enumerate(spans):
            kind = kinds[n % len(kinds)]
            stem = {'2': LEAD2, 'k': KEYS}.get(kind[-1], LEAD1)
            twin = kind[-1] == '='
            kind = kind.rstrip('2k=')
            ladder = [d for d in range(1, 24) if self.pitch(d, tones) % 12 in tones]
            count = int(size / step)
            run = []
            if kind in ('seq', 'rise'):
                beats = count // group
                tops = [d for d in ladder if 9 <= d <= 18]
                starts = [tops[-1 - b % len(tops)] for b in range(beats)]
                if kind == 'rise':
                    starts = [[d for d in ladder if d >= 5][b] for b in range(beats)]
                sign = -1 if kind == 'seq' else 1
                run = [s + sign * k for s in starts for k in range(group)]
            elif kind == 'sweep':
                tones_up = [d for d in ladder if d >= 5][:7]
                wave = tones_up + tones_up[-2:0:-1]
                run = [wave[k % len(wave)] for k in range(count)]
            elif kind == 'pedal':
                top = [d for d in ladder if d <= 16][-1]
                under = [top - 1, top - 2, top - 3, top - 4, top - 5, top - 4, top - 3, top - 2]
                run = [top if k % 2 == 0 else under[k // 2 % 8] for k in range(count)]
            elif kind == 'trem':
                peaks = [d for d in ladder if d >= 8][:4]
                run = [peaks[(k // group) % len(peaks)] for k in range(count)]
            for k, degree in enumerate(run):
                loud = 112 if k % group == 0 else 98
                self.add(stem, at + k * step, step * Fraction(9, 10), self.pitch(degree, tones), loud)
                if twin:
                    low = degree - 2
                    self.add(LEAD2, at + k * step, step * Fraction(9, 10), self.pitch(low, tones), loud - 6)

    def play_pad(self, stem, spans):
        previous = None
        for at, size, (pc, tones) in spans:
            best = None
            for low in range(55, 68):  # the voicing nearest to the last one
                if low % 12 in tones:
                    voice = [low]
                    while len(voice) < 3:
                        voice.append(next(p for p in range(voice[-1] + 1, voice[-1] + 12) if p % 12 in tones))
                    cost = sum(abs(a - b) for a, b in zip(voice, previous)) if previous else abs(low - 60)
                    if best is None or cost < best[0]:
                        best = (cost, voice)
            previous = best[1]
            for p in previous + ([self.root(pc)] if stem == ORGAN else [previous[0] + 12]):
                self.add(stem, at, size * Fraction(49, 50), p, 88)

    def play_arp(self, order, spans):
        step = Fraction(1, 3 if self.shuffle else 4)
        for at, size, (_, tones) in spans:
            ladder = [p for p in range(60, 90) if p % 12 in tones]
            for k in range(int(size / step)):
                self.add(KEYS, at + k * step, step, ladder[int(order[k % len(order)])], 96 if k % 4 == 0 else 80)

    def play_drums(self, groove, count, fill, crash):
        parts = GROOVES[groove]
        for bar in range(count):
            at = self.beat + 4 * bar
            is_fill = fill and (bar == count - 1 or (count >= 16 and bar == count // 2 - 1))
            for pitch, pattern in parts.items():
                step = Fraction(4, len(pattern))
                for i, c in enumerate(pattern):
                    if c == 'x' and not (is_fill and i * step >= 2 and pitch != KICK):
                        if crash and pitch != KICK and pitch != SNARE and i == 0 and bar % 4 == 0:
                            continue  # the crash takes its place
                        accent = 118 if pitch in (KICK, SNARE) and i * step % 1 == 0 else 100 if pitch == KICK else 86
                        self.add(DRUMS, at + i * step, Fraction(1, 8), pitch, accent)
            if crash and bar % 4 == 0:
                self.add(DRUMS, at, Fraction(1), CRASH if bar % 8 == 0 else CRASH2, 112)
            if is_fill:
                n = 6 if self.shuffle else 8
                order = [SNARE, SNARE, SNARE, 48, 48, 45, 45, 41] if n == 8 else [SNARE, SNARE, 48, 45, 45, 41]
                for i, pitch in enumerate(order):
                    self.add(DRUMS, at + 2 + Fraction(2 * i, n), Fraction(1, 8), pitch, 100 + 2 * i)

    def finish(self, symbol, degree, up=0):
        """A last chord left to ring."""
        self.where, self.shift = f'{self.title} / end', up
        pc, tones = chord(symbol)
        at = self.beat
        self.strum(at, Fraction(8), self.root(pc), True)
        self.add(BASS, at, Fraction(8), self.root(pc) - 12, 110)
        self.sing(LEAD1, at, Fraction(8), self.pitch(degree, tones), 108)
        self.play_pad(STRINGS, [(at, Fraction(8), (pc, tones))])
        for pitch in (KICK, CRASH, CRASH2):
            self.add(DRUMS, at, Fraction(4), pitch, 120)
        self.beat += 10

    # --- MIDI
    def midi(self, stems):
        """A type 1 MIDI file with the given stems."""
        rng = random.Random(self.title + ''.join(stems))
        tempo = [(int(b * PPQ), 0, b'\xff\x51\x03' + struct.pack('>I', round(60e6 / bpm))[1:]) for b, bpm in self.tempos]
        tracks = [tempo]
        for stem in stems:
            channel, program, reverb, _, _ = STEMS[stem]
            program = self.programs.get(stem, program)
            events = [(0, 0, bytes([0xC0 | channel, program])), (0, 0, bytes([0xB0 | channel, 91, reverb]))]
            loose = 0 if stem in (DRUMS, BASS) else 5
            for at, length, pitch, velocity in self.notes[stem]:
                start = max(0, int(at * PPQ) + rng.randint(-loose, loose))
                stop = max(start + 20, int((at + length) * PPQ) - 6)
                velocity = max(1, min(127, velocity + rng.randint(-5, 5)))
                events.append((start, 2, bytes([0x90 | channel, pitch, velocity])))
                events.append((stop, 1, bytes([0x80 | channel, pitch, 0])))
            for at, depth in self.wobble.get(stem, []):
                events.append((int(at * PPQ), 0, bytes([0xB0 | channel, 1, depth])))
            tracks.append(events)
        out = b'MThd' + struct.pack('>IHHH', 6, 1, len(tracks), PPQ)
        for events in tracks:
            data, now = bytearray(), 0
            for at, _, message in sorted(events, key=lambda e: (e[0], e[1])):
                data += varlen(at - now) + message
                now = at
            data += varlen(max(0, int(self.beat * PPQ) - now)) + b'\xff\x2f\x00'
            out += b'MTrk' + struct.pack('>I', len(data)) + bytes(data)
        return out


def varlen(value):
    out = [value & 0x7F]
    while value := value >> 7:
        out.append(value & 0x7F | 0x80)
    return bytes(reversed(out))


# ------------------------------------------------------------------- songs

def dragonfire_gallop():
    """Galloping bass and twin guitars in thirds."""
    s = Song('Dragonfire Gallop', 158, 64, MINOR, 40, 1)
    theme = ('5:1.5 8:.5 10:1.5 9:.5 | 8:1.5 6:.5 8:1.5 9:.5 | 9:1 11 9 7 | 8:3 5:.5 7:.5 |'
             '8:1.5 10:.5 12:1.5 11:.5 | 10:1 8 10 13 | 11:1.5 10:.5 9:1 11 | 12:2 9:1 7')
    verse = ('1:1.5 3:.5 5:2 | 5:.5 4:.5 3:1 1:2 | 2:1.5 4:.5 7:2 | 4:1 2 4:2 |'
             '6:1.5 5:.5 3:2 | 8:1 6 3:2 | 4:1.5 5:.5 7:2 | 9:1 7 9:2')
    chorus = ('12:2 10:1 12 | 11:1.5 9:.5 11:2 | 10:1 9:.5 8:.5 10:1 12 | 13:2 10:1 12 |'
              '14:2 12:1 10 | 11:1.5 12:.5 14:1 11 | 13:1.5 12:.5 10:1 8 | 9:2 11:1 9')
    s.section('intro', 'Em Em C D', groove='toms')
    s.section('theme', 'Em C D Em Em C D B', lead=theme, fill=False)
    s.section('theme twin', 'Em C D Em Em C D B', lead=theme, harmony=-2)
    s.section('verse', 'Em Em D D C C D D', lead=verse, groove='gallop', level=-12)
    s.section('rise', 'Am Am B B', 'eighth', 'rock', pad=STRINGS,
              lead='8:1 9:.5 10 11:2 | 13:1.5 11:.5 8:2 | 12:1 11 9 7 | 9:2 12')
    s.section('chorus', 'G D Em C G D C D', 'gallop2', 'double', chorus, pad=STRINGS, fill=False)
    s.section('chorus twin', 'G D Em C G D C D', 'gallop2', 'double', chorus, -2, pad=STRINGS)
    s.section('theme again', 'Em C D Em Em C D B', lead=theme, harmony=-2)
    s.section('solo', 'Em C G D Em C Am B', 'gallop', 'speed', solo='seq sweep rise pedal')
    s.section('twin solo', 'Em C G D Em C Am B', 'gallop2', 'double', solo='sweep= seq= sweep= trem=', pad=STRINGS)
    s.section('calm', 'Em G D C Em G D D', None, 'ride', pad=STRINGS, harmony=-2, level=-10,
              lead='12:3 11:.5 10 | 10:2 12 | 11:3 10:.5 9 | 8:2 10 | 12:3 14:1 | 12:2 10 | 9:3 10:1 | 11:2 9')
    s.section('last chorus', 'G D Em C G D C D', 'gallop2', 'double', chorus, -2, pad=STRINGS, up=2, fill=False)
    s.section('last chorus 2', 'G D Em C G D C D', 'gallop2', 'double', chorus, -2, pad=STRINGS, up=2, arp='0121')
    s.finish('Em', 8, up=2)
    return s


def golden_wyrm():
    """Fast, bright and in a major key, with double kick drums throughout."""
    s = Song('Wings of the Golden Wyrm', 192, 62, MAJOR, 40, 2)
    s.programs[KEYS] = 80
    theme = ('8:1 10 12:1.5 10:.5 | 9:1.5 8:.5 7:1 9 | 10:1 8 6 8 | 11:1.5 10:.5 8:2 |'
             '12:1.5 10:.5 12:1 15 | 14:1.5 13:.5 12:1 9 | 13:1 11 13 15 | 14:3 12:1')
    verse = '6:1 8 10:2 | 8:1 6 3:2 | 4:1 6 8:2 | 6:1 4 6:2 | 5:1 8 10:2 | 8:1 5 3:2 | 2:1 5 7:2 | 9:2 7'
    chorus = ('12:3 10:1 | 14:2 12 | 13:1.5 12:.5 10:2 | 12:2 10:1 9 | 11:1.5 10:.5 8:1 11 | 10:3 8:1 |'
              '9:1.5 10:.5 11:2 | 12:2 9 | 12:3 15:1 | 14:2 16 | 15:1.5 14:.5 13:2 | 14:2 12:1 10 |'
              '13:1.5 12:.5 11:1 13 | 12:1.5 11:.5 9:1 14 | 15:4 | 15:2 12:1 10')
    changes = 'D A Bm F#m G D Em A D A Bm F#m G A D D'
    s.section('intro', 'D A Bm G D A G A', 'open', 'toms', pad=STRINGS, arp='01232123')
    s.section('theme', 'D A Bm G D A G A', 'speed', 'speed', theme, fill=False)
    s.section('theme twin', 'D A Bm G D A G A', 'speed', 'double', theme, -2)
    s.section('verse', 'Bm Bm G G D D A A', 'chug', 'speed', verse, level=-12, fill=False)
    s.section('verse 2', 'Bm Bm G G D D A A', 'chug', 'speed', verse, 2, level=-8)
    s.section('rise', 'Em F#m G A', 'half', 'half', '9:1 11 13:2 | 10:1 12 14:2 | 11:1 13 15:2 | 16:2 14', pad=STRINGS)
    s.section('chorus', changes, 'speed', 'double', chorus, -2, pad=STRINGS)
    s.section('theme again', 'D A Bm G D A G A', 'speed', 'speed', theme, -2)
    s.section('solo', 'Bm G D A Bm G Em F#', 'chug', 'speed', solo='rise seq sweep pedal')
    s.section('key solo', 'Bm G D A Bm G Em F#', 'chug', 'double', solo='seqk sweepk risek seqk', pad=STRINGS)
    s.section('twin solo', 'Bm G D A Bm G Em A', 'speed', 'double', solo='seq= sweep= rise= trem=', pad=STRINGS)
    s.section('rise 2', 'Em F#m G A', 'half', 'half', '9:1 11 13:2 | 10:1 12 14:2 | 11:1 13 15:2 | 16:2 14', pad=STRINGS)
    s.section('last chorus', changes, 'speed', 'double', chorus, -2, pad=STRINGS, up=2, arp='0121')
    s.section('last theme', 'D A Bm G D A G A', 'speed', 'double', theme, -2, pad=STRINGS, up=2)
    s.finish('D', 8, up=2)
    return s


def demon_king():
    """A heavy, slow riff with church organ that breaks into a gallop near the end."""
    s = Song('Throne of the Demon King', 104, 66, MINOR, 38, 3)
    riff = ('1p:3/4 1m:1/4 1m:1/2 3p:1/2 4p:3/4 3p:1/4 1m:1/2 0p:1/2 '
            '1p:3/4 1m:1/4 1m:1/2 2bp:1/2 1p:1 0p:1/2 -1p:1/2')
    theme = ('5:1.5 6:.5 5:1 3 | 1:1 3 5:2 | 4:1.5 5:.5 7:2 | 6:1.5 5:.5 3:2 |'
             '8:1.5 9:.5 10:2 | 12:1 10 8:2 | 11:1.5 10:.5 8:2 | 9:2 7')
    chorus = ('10:2 8:1 10 | 11:1.5 10:.5 9:2 | 8:1.5 10:.5 12:2 | 12:1 11:.5 10 8:2 |'
              '13:2 10:1 12 | 11:1.5 12:.5 14:2 | 12:2 14:1 12 | 9:2 7')
    s.section('intro', 'F#m D E C#', None, 'none', pad='organ strings', bass=False, fill=True, crash=False)
    s.section('riff', 'F#m F#m F#m F#m', riff=riff, groove='stomp')
    s.section('theme', 'F#m F#m E D F#m F#m Bm C#', 'push', 'rock', theme, pad=ORGAN)
    s.section('verse', 'F#m F#m F#m F#m', riff=riff, groove='stomp', fill=False)
    s.section('verse 2', 'F#m F#m F#m F#m', riff=riff, groove='stomp', level=-8,
              lead='8:3 10:1 | 8:4 | 12:3 11:.5 10 | 8:4')
    s.section('chorus', 'D E F#m F#m D E C# C#', 'drive', 'rock', chorus, -2, pad='organ strings')
    s.section('riff again', 'F#m F#m F#m F#m', riff=riff, groove='stomp')
    s.section('solo', 'F#m D E C# F#m D Bm C#', 'push', 'rock', solo='trem seq sweep pedal', pad=ORGAN)
    s.section('charge', 'F#m F#m D E F#m F#m D C#', 'gallop', 'gallop', theme.split('|')[0] + '|' + theme.split('|')[1]
              + '| 6:1.5 5:.5 3:2 | 4:1.5 5:.5 7:2 | 8:1.5 9:.5 10:2 | 12:1 10 8:2 | 13:2 10 | 9:2 7', 2, bpm=172)
    s.section('charge solo', 'F#m D E C# F#m D Bm C#', 'gallop2', 'double', solo='sweep seq= rise seq=', pad=ORGAN)
    s.section('charge chorus', 'D E F#m F#m D E C# C#', 'gallop2', 'double', chorus, -2, pad='organ strings', fill=False)
    s.section('charge chorus 2', 'D E F#m F#m D E C# C#', 'gallop2', 'double', chorus, -2, pad='organ strings')
    s.section('fall', 'F#m F#m F#m F#m', riff=riff, groove='stomp', bpm=104, pad=ORGAN)
    s.finish('F#m', 8)
    return s


def frostbound():
    """Quick harpsichord and guitar duels over cold minor chords."""
    s = Song('Flight of the Frostbound', 184, 61, MINOR, 40, 4)
    theme = ('8:.5 10 12 10 15:1 14:.5 12 | 13:.5 12 10 12 13:1 15 | 14:.5 12 10 12 14:1 12 | 11:.5 12 11 9 7:1 9 |'
             '8:.5 10 12 10 17:1 16:.5 15 | 17:1 15 13 15 | 11:.5 13 15 13 18:1 17 | 16:1 14 12:2')
    verse = '5:2 8 | 10:1 9 8:2 | 6:2 8 | 10:1 8 6:2 | 7:2 9 | 11:1 9 7:2 | 9:2 7 | 5:2 9'
    chorus = ('10:3 8:1 | 9:1.5 8:.5 7:1 9 | 8:1.5 9:.5 10:2 | 12:3 10:1 | 13:1.5 12:.5 10:2 | 11:1.5 10:.5 9:1 11 |'
              '12:4 | 12:1 10 12 15 | 15:2 13:1 11 | 12:2 10:1 8 | 13:1.5 12:.5 10:1 8 | 9:1.5 10:.5 11:2 |'
              '13:2 11:1 13 | 15:2 13:1 10 | 12:2 14:1 12 | 16:3 14:1')
    line = 'C#m A E B C#m A F#m G#'
    changes = 'A B C#m E A B C#m C#m F#m C#m A B F#m A G# G#'
    s.section('intro', line, None, 'none', theme, keys_lead=True, pad=STRINGS, bass=False, crash=False)
    s.section('theme', line, 'speed', 'speed', theme, pad=STRINGS, fill=False)
    s.section('theme twin', line, 'speed', 'double', theme, -2, pad=STRINGS)
    s.section('verse', 'C#m C#m A A B B G# G#', 'chug', 'speed', verse, arp='0121', level=-10)
    s.section('verse 2', 'C#m C#m A A B B G# G#', 'chug', 'double', verse, 2, arp='0123', level=-8)
    s.section('chorus', changes, 'half', 'double', chorus, -2, pad=STRINGS)
    s.section('theme again', line, 'speed', 'speed', theme, -2)
    s.section('duel', 'C#m C#m A A F#m F#m G# G#', 'chug', 'speed', solo='seqk sweepk seq sweep risek pedalk rise pedal')
    s.section('duel 2', line, 'speed', 'double', solo='sweep= seq= sweep= seq=', pad=STRINGS)
    s.section('calm', 'A B C#m E A B G# G#', None, 'ride', pad=STRINGS, arp='01232123', level=-10,
              lead='10:3 8:1 | 9:2 7 | 8:3 9:1 | 10:2 12 | 13:3 12:1 | 11:2 9 | 9:4 | 7:4')
    s.section('last chorus', changes, 'speed', 'double', chorus, -2, pad=STRINGS, up=2, arp='0121')
    s.section('last theme', line, 'speed', 'double', theme, -2, pad=STRINGS, up=2)
    s.finish('C#m', 8, up=2)
    return s


def hellgate():
    """A swinging triplet gallop with a sinister half step in the verse."""
    s = Song('Siege of the Hellgate', 142, 57, MINOR, 40, 5, shuffle=True)
    s.programs[KEYS] = 19
    theme = ('8:2/3 8:1/3 8:2/3 9:1/3 10:1 8 | 10:2/3 9:1/3 8:1 6 8 | 9:2/3 8:1/3 7:1 9 11 | 10:2/3 9:1/3 8:1 5:2 |'
             '11:2/3 11:1/3 11:2/3 12:1/3 13:1 11 | 12:2/3 11:1/3 10:1 8:2 | 12:2/3 11:1/3 9:1 7 9 | 12:2 9:1 7')
    chorus = ('10:2 8:1 6 | 9:2 11 | 12:1 10 8:2 | 10:2/3 11:1/3 12:1 15:2 |'
              '13:2 10:1 12 | 11:1 12 14:2 | 16:2 14 | 12:3 r:1')
    verse = ('8:3 5:1 | 8:2/3 9:1/3 10:1 8:2 | 9:3 6:1 | 8:4 | 10:3 8:1 | 12:2/3 11:1/3 10:1 8:2 | 11:2 9 | 9:2 7')
    line = 'Am F G Am Dm Am E E'
    s.section('intro', 'Am F Dm E', None, 'none', pad='organ strings', bass=False, crash=False)
    s.section('riff', 'Am Am Bb Am', 'shuffle', 'shuffle')
    s.section('theme', line, 'shuffle', 'shuffle', theme, fill=False)
    s.section('theme twin', line, 'shuffle', 'shuffle', theme, 2)
    s.section('verse', 'Am Am Bb Am Am Am G E', 'shuffle', 'shuffle', verse, level=-8)
    s.section('chorus', 'F G Am Am F G E E', 'shuffle2', 'shuffle2', chorus, 2, pad=STRINGS, fill=False)
    s.section('chorus 2', 'F G Am Am F G E E', 'shuffle2', 'shuffle2', chorus, 2, pad='strings organ')
    s.section('theme again', line, 'shuffle', 'shuffle', theme, 2)
    s.section('solo', 'Am F G Am Dm Am E E', 'shuffle', 'shuffle', solo='sweep seq rise pedal')
    s.section('twin solo', 'Am F G Am Dm Am E E', 'shuffle2', 'shuffle2', solo='seq= sweep= seq= trem=', pad=ORGAN)
    s.section('cathedral', 'Am F Dm E Am F Dm E', None, 'none', pad='organ strings', arp='012321', crash=False, level=-8,
              lead='12:3 10:1 | 13:2 10 | 11:3 13:1 | 12:2 9 | 15:3 12:1 | 13:2 15 | 13:2 11 | 14:4')
    s.section('last chorus', 'F G Am Am F G E E', 'shuffle2', 'shuffle2', chorus, 2, pad='strings organ', fill=False)
    s.section('last chorus 2', 'F G Am Am F G E E', 'shuffle2', 'shuffle2', chorus, 2, pad='strings organ', arp='012321')
    s.section('last theme', line, 'shuffle2', 'shuffle2', theme, 2, pad=STRINGS)
    s.finish('Am', 8)
    return s


def dragonlords():
    """A marching anthem with strings and a wide half time chorus."""
    s = Song('Last Stand of the Dragonlords', 144, 62, MINOR, 38, 6)
    s.programs[KEYS] = 46
    theme = ('1:1 5 8:1.5 7:.5 | 6:1.5 5:.5 3:2 | 4:1 7 9:1.5 8:.5 | 7:1.5 5:.5 3:2 |'
             '8:1 10 12:1.5 11:.5 | 10:1.5 8:.5 6:1 8 | 11:1.5 10:.5 8:1 11 | 12:2 9:1 7')
    verse = ('5:1.5 4:.5 3:1 1 | 3:1 5 8:2 | 7:1.5 5:.5 4:1 2 | 4:1 7 9:2 |'
             '8:1.5 7:.5 6:1 3 | 6:1 8 10:2 | 9:1.5 8:.5 7:1 5 | 7:1 9 12:2')
    chorus = ('12:2 10:1 12 | 11:2 9 | 10:1 9:.5 8 12:2 | 13:3 12:1 | 12:2 14 | 16:2 14:1 11 | 13:1.5 12:.5 10:2 |'
              '11:3 9:1 | 12:2 10:1 12 | 14:2 11 | 15:1.5 14:.5 12:2 | 13:2 10 | 11:1.5 12:.5 13:2 | 15:2 13 |'
              '14:2 12 | 9:2 7')
    line = 'Dm Bb C F Dm Bb Gm A'
    changes = 'F C Dm Bb F C Bb C F C Dm Bb Gm Bb A A'
    s.section('intro', line, None, 'toms', theme, pad=STRINGS, arp='01232123', level=-10)
    s.section('theme', line, 'half', 'rock', theme, -2, pad=STRINGS)
    s.section('verse', 'Dm Dm C C Bb Bb A A', 'gallop', 'gallop', verse, level=-10, fill=False)
    s.section('verse 2', 'Dm Dm C C Bb Bb A A', 'gallop', 'gallop', verse, 2, pad=STRINGS, level=-6)
    s.section('chorus', changes, 'half', 'half', chorus, -2, pad=STRINGS)
    s.section('theme again', line, 'gallop2', 'double', theme, -2, pad=STRINGS)
    s.section('solo', 'Dm Bb F C Dm Bb Gm A', 'gallop', 'gallop', solo='trem rise sweep seq')
    s.section('twin solo', 'Dm Bb F C Dm Bb Gm A', 'gallop2', 'double', solo='sweep= seq= rise= pedal=', pad=STRINGS)
    s.section('march', 'Gm Dm C Dm Gm Dm A A', 'push', 'toms', pad='strings organ', harmony=-2,
              lead='11:2 13 | 12:2 10 | 11:2 9 | 10:2 8 | 11:2 13 | 15:2 12 | 14:2 12 | 9:2 7')
    s.section('last chorus', changes, 'gallop2', 'double', chorus, -2, pad='strings organ', up=2, arp='0121')
    s.section('last theme', line, 'gallop2', 'double', theme, -2, pad=STRINGS, up=2)
    s.finish('Dm', 8, up=2)
    return s


SONGS = [dragonfire_gallop, golden_wyrm, demon_king, frostbound, hellgate, dragonlords]


# --------------------------------------------------------------- rendering

def play_midi(soundfont, midi, wav):
    lib = ctypes.CDLL(ctypes.util.find_library('fluidsynth'))
    for name in ('new_fluid_settings', 'new_fluid_synth', 'new_fluid_player', 'new_fluid_file_renderer'):
        getattr(lib, name).restype = ctypes.c_void_p
    ptr = ctypes.c_void_p
    settings = ptr(lib.new_fluid_settings())
    for key, value in {'audio.file.name': wav, 'audio.file.type': 'wav', 'audio.file.format': 'float',
                       'player.timing-source': 'sample'}.items():
        lib.fluid_settings_setstr(settings, key.encode(), str(value).encode())
    lib.fluid_settings_setint(settings, b'synth.lock-memory', 0)
    lib.fluid_settings_setint(settings, b'synth.polyphony', 512)
    lib.fluid_settings_setnum(settings, b'synth.gain', ctypes.c_double(0.3))
    synth = ptr(lib.new_fluid_synth(settings))
    if lib.fluid_synth_sfload(synth, str(soundfont).encode(), 1) < 0:
        sys.exit(f'Could not load {soundfont}')
    player = ptr(lib.new_fluid_player(synth))
    lib.fluid_player_add(player, str(midi).encode())
    lib.fluid_player_play(player)
    renderer = ptr(lib.new_fluid_file_renderer(synth))
    if not renderer:
        sys.exit('FluidSynth cannot write audio files here')
    while lib.fluid_player_get_status(player) == 1:
        if lib.fluid_file_renderer_process_block(renderer):
            break
    lib.delete_fluid_file_renderer(renderer)


def ffmpeg(*args):
    result = subprocess.run(['ffmpeg', '-hide_banner', '-nostats', '-y', *map(str, args)], capture_output=True, text=True)
    if result.returncode:
        sys.exit(result.stderr[-2000:])
    return result.stderr


def loudness(path):
    return float(re.findall(r'I:\s+(-?[\d.]+) LUFS', ffmpeg('-i', path, '-af', 'ebur128', '-f', 'null', '-'))[-1])


def render(song, soundfont, out, target, workers):
    used = [stem for stem in STEMS if song.notes[stem]]
    (out / 'midi').mkdir(parents=True, exist_ok=True)
    (out / 'midi' / f'{song.title}.mid').write_bytes(song.midi([s for s in used if s not in (CHUG_L, CHUG_R)]))
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(workers) as pool:
        folder = Path(folder)

        def stem_audio(stem):
            midi, raw, done = (folder / f'{stem}{ext}' for ext in ('.mid', '.raw.wav', '.wav'))
            midi.write_bytes(song.midi([stem]))
            played = subprocess.run([sys.executable, __file__, '--play', soundfont, midi, raw], capture_output=True, text=True)
            if played.returncode or not raw.exists():
                raise RuntimeError(f'Could not play {stem}: {played.stderr[-2000:]}')
            ffmpeg('-i', raw, '-af', STEMS[stem][4], '-ar', 44100, '-c:a', 'pcm_f32le', done)
            return done, STEMS[stem][3] - loudness(done)

        parts = list(pool.map(stem_audio, used))
        inputs = [a for path, _ in parts for a in ('-i', path)]
        graph = ''.join(f'[{i}]volume={gain:.2f}dB[s{i}];' for i, (_, gain) in enumerate(parts))
        graph += ''.join(f'[s{i}]' for i in range(len(parts))) + f'amix=inputs={len(parts)}:normalize=0,' \
            'highpass=f=35,acompressor=threshold=0.25:ratio=2:attack=20:release=200,equalizer=f=9000:t=h:w=3000:g=2'
        mix = folder / 'mix.wav'
        ffmpeg(*inputs, '-filter_complex', graph, '-c:a', 'pcm_f32le', mix)
        gain = target - loudness(mix)
        ffmpeg('-i', mix, '-af', f'volume={gain:.2f}dB,alimiter=limit=0.8:level=0', '-c:a', 'libmp3lame', '-b:a', '128k',
               '-metadata', f'title={song.title}', '-metadata', 'album=Forge Battle Music', out / f'{song.title}.mp3')


def main():
    if sys.argv[1:2] == ['--play']:
        return play_midi(*sys.argv[2:5])
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--soundfont', type=Path)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--only', help='only songs with this text in the title')
    parser.add_argument('--loudness', type=float, default=-14.5, help='LUFS, the default is close to the other match music')
    parser.add_argument('--workers', type=int, default=4)
    args = parser.parse_args()
    songs = [make() for make in SONGS]
    clashes = [c for song in songs for c in song.clashes]
    print('\n'.join(clashes) or 'Every melody note on a strong beat is in its chord.')
    if args.check or clashes:
        return sys.exit(bool(clashes))
    if not args.soundfont or not args.out:
        parser.error('--soundfont and --out are needed')
    for song in songs:
        if not args.only or args.only.lower() in song.title.lower():
            render(song, args.soundfont, args.out, args.loudness, args.workers)
            print('Made', song.title)


if __name__ == '__main__':
    main()
