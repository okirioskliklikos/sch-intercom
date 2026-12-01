"""Οι προκαθορισμένοι ήχοι του School Intercom (Ζωντανή ανακοίνωση Α1), συνθετικοί και δικοί μας.

Παράγει τα ``shared/sounds/start.mp3`` (Ντιν-ντον), ``end.mp3`` (Ντον-ντιν) και ``alarm.mp3``
(Σειρήνα). Χρειάζεται numpy και ffmpeg με libmp3lame· τρέχει μόνο όταν αλλάζουν οι ήχοι:

    python tools/make_default_sounds.py [φάκελος]

Έναρξη: καμπανάκι (vibraphone) C4 E4 G4 C5· λήξη: C5 G4 E4 C4· συναγερμός: 853 + 960 Hz,
3 × (1 s ήχος, 0,5 s παύση) και 2 s συνεχής. Έναρξη/λήξη με περιοριστή +8 dB (≈ −9,5 LUFS),
συναγερμός χωρίς. Κορυφή −1 dBFS, MP3 128 kbps, 44,1 kHz mono.
"""
from pathlib import Path
import subprocess
import sys

import numpy as np

SR = 44100
def note(f, dur, t0, total, amp=1.0):
    t = np.arange(int(total*SR)) / SR - t0
    on = t >= 0; tt = np.where(on, t, 0)
    # καμπανάκι (vibraphone): θεμελιώδης + 4ος και 10ος περίπου αρμονικός, γρήγορη προσβολή, εκθετική απόσβεση
    env = (1 - np.exp(-tt/0.004)) * np.exp(-tt/dur)
    y = (np.sin(2*np.pi*f*tt) + 0.25*np.sin(2*np.pi*4.0*f*tt)*np.exp(-tt/(dur*0.25))
         + 0.08*np.sin(2*np.pi*10.0*f*tt)*np.exp(-tt/(dur*0.1)))
    return np.where(on, amp*env*y, 0)
def chime(notes, total):
    y = sum(note(f, d, t0, total, a) for f, t0, d, a in notes)
    fade = np.ones_like(y); n = int(0.15*SR); fade[-n:] = np.linspace(1, 0, n)
    return y * fade
C4, E4, G4, C5 = 261.63, 329.63, 392.00, 523.25
start = chime([(C4, .05, .9, 1), (E4, .40, .9, 1), (G4, .75, 1.0, 1), (C5, 1.05, 1.6, 1.1)], 3.2)
end = chime([(C5, .0, .9, 1.1), (G4, .35, .9, 1), (E4, .70, 1.0, 1), (C4, 1.05, 1.7, 1.1)], 3.4)
# συναγερμός: διπλός τόνος 853 + 960 Hz, 3 × (1.0 s ήχος, 0.5 s παύση) και 2.0 s συνεχής
def tone(d):
    t = np.arange(int(d*SR))/SR
    y = 0.5*np.sin(2*np.pi*853*t) + 0.5*np.sin(2*np.pi*960*t)
    r = int(0.01*SR); w = np.ones_like(y); w[:r] = np.linspace(0,1,r); w[-r:] = np.linspace(1,0,r)
    return y*w
gap = np.zeros(int(.5*SR))
alarm = np.concatenate([np.zeros(int(.1*SR))] + [np.concatenate([tone(1.0), gap]) for _ in range(3)] + [tone(2.0), np.zeros(int(.1*SR))])
out = sys.argv[1] if len(sys.argv) > 1 else str(Path(__file__).resolve().parents[1] / "shared" / "sounds")
def louder(y, gain_db=8.0, look=0.005, release=0.08):
    """Ενίσχυση με περιοριστή: η ουρά κάθε νότας δυναμώνει, η κυματομορφή δεν ψαλιδίζεται."""
    from numpy.lib.stride_tricks import sliding_window_view
    y = y / np.abs(y).max() * 10**(gain_db/20)
    n = int(look*SR)
    peak = sliding_window_view(np.pad(np.abs(y), (n, n)), 2*n + 1).max(axis=1)
    need = np.minimum(1.0, 1.0/np.maximum(peak, 1e-9))
    g = np.empty_like(need); cur = 1.0; r = np.exp(-1/(release*SR))
    for i, v in enumerate(need):        # άμεση μείωση, ομαλή επαναφορά
        cur = v if v < cur else v + (cur - v)*r
        g[i] = cur
    g = np.minimum(np.convolve(g, np.ones(n)/n, mode="same"), need)
    return y*g
for name, y in (("start", louder(start)), ("end", louder(end)), ("alarm", alarm)):
    y = y / np.abs(y).max() * 10**(-1/20)       # κορυφή -1 dBFS
    pcm = (y*32767).astype('<i2').tobytes()
    subprocess.run(["ffmpeg","-loglevel","error","-y","-f","s16le","-ar",str(SR),"-ac","1","-i","-",
                    "-c:a","libmp3lame","-b:a","128k", f"{out}/{name}.mp3"], input=pcm, check=True)
print("ok")
