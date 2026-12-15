# Αναφορές και πηγαίος κώδικας δοκιμών

Συνοδεύουν τη [μελέτη αναπαραγωγής](../../animation-playback-study.md). Τα TXT αντιγράφηκαν αυτούσια, με τις αρχικές χρονικές σημάνσεις, τους χαρακτήρες τέλους γραμμής και τις προειδοποιήσεις τους. Τα τεστ είναι αυτόνομα εργαλεία Windows x64, εκτός του Client και του Manager.

## Πραγματικές εκτελέσεις

| Έκδοση | Αναφορά |
|---|---|
| 1.1 | [Benchmark-20261212-143855.txt](reports/Benchmark-20261212-143855.txt) |
| 1.1 | [Benchmark-20261212-150031.txt](reports/Benchmark-20261212-150031.txt) |
| 1.2 | [Benchmark-20261212-160653.txt](reports/Benchmark-20261212-160653.txt) |
| 1.3 | [Benchmark-20261212-162525.txt](reports/Benchmark-20261212-162525.txt) |
| 1.4 | [Benchmark-Memory-20261212-164825.txt](reports/Benchmark-Memory-20261212-164825.txt) |
| 1.5 | [Benchmark-Render-20261212-181540.txt](reports/Benchmark-Render-20261212-181540.txt) |
| 1.5 | [Benchmark-Render-20261212-183241.txt](reports/Benchmark-Render-20261212-183241.txt) |
| 1.6 | [Benchmark-Sync-20261212-185641.txt](reports/Benchmark-Sync-20261212-185641.txt) |
| 1.7 | [Benchmark-WebP-20261213-004226.txt](reports/Benchmark-WebP-20261213-004226.txt) |
| 1.8.1 | [Benchmark-GPU-RAM-20261213-005951.txt](reports/Benchmark-GPU-RAM-20261213-005951.txt) |
| 1.9 | [Benchmark-Cycles-20261213-011403.txt](reports/Benchmark-Cycles-20261213-011403.txt) |
| 1.8.1 | [Benchmark-GPU-RAM-20261214-125721.txt](reports/Benchmark-GPU-RAM-20261214-125721.txt) |

## Αρχεία ανά έκδοση

Κάθε ενότητα παραπέμπει στα αρχεία της αντίστοιχης διανομής. Όταν τα περιεχόμενα είναι πανομοιότυπα, ο σύνδεσμος δείχνει στην πρώτη έκδοση που τα περιέχει. Η ετικέτα δείχνει τη σχετική διαδρομή που είχε το αρχείο μέσα στο ZIP. Το ίδιο ισχύει για το [ευρετήριο SHA-256](sources.tsv).

Τα README των διανομών περιγράφουν τα αρχικά πλήρη πακέτα. Εδώ περιλαμβάνονται ο εκκινητής C, οι πηγές Python, τα συνοδευτικά αρχεία ρυθμίσεων και το HTML αναφοράς. Απουσιάζουν EXE, DLL, βιβλιοθήκες τρίτων, ενσωματωμένη Python και πολυμέσα. Δεν πρόκειται για έτοιμα πακέτα εκτέλεσης. Το [ευρετήριο δειγμάτων](assets.tsv) επιτρέπει έλεγχο των αρχείων αναφοράς από όποιον έχει τα αντίστοιχα ZIP. Η 1.0 και η 1.8 περιλαμβάνονται για ιστορικό, χωρίς ανεξάρτητη αναφορά εκτέλεσης.

### 1.0

- [README.txt](src/1.0/README.txt)
- [launch.c](src/1.0/launch.c)
- [runtime/benchmark.py](src/1.0/runtime/benchmark.py)
- [runtime/client/popup.py](src/1.0/runtime/client/popup.py)
- [runtime/client/qt_spectrum_gl.py](src/1.0/runtime/client/qt_spectrum_gl.py)
- [runtime/gpu.py](src/1.0/runtime/gpu.py)
- [runtime/shared/ui/theme.py](src/1.0/runtime/shared/ui/theme.py)
- [runtime/start.py](src/1.0/runtime/start.py)

### 1.1

- [README.txt](src/1.1/README.txt)
- [launch.c](src/1.0/launch.c)
- [runtime/benchmark.py](src/1.1/runtime/benchmark.py)
- [runtime/client/popup.py](src/1.0/runtime/client/popup.py)
- [runtime/client/qt_spectrum_gl.py](src/1.0/runtime/client/qt_spectrum_gl.py)
- [runtime/gpu.py](src/1.0/runtime/gpu.py)
- [runtime/libraries.json](src/1.1/runtime/libraries.json)
- [runtime/loader.py](src/1.1/runtime/loader.py)
- [runtime/shared/ui/theme.py](src/1.0/runtime/shared/ui/theme.py)
- [runtime/start.py](src/1.1/runtime/start.py)

### fix-1.1

- [runtime/libraries.json](src/1.1/runtime/libraries.json)
- [runtime/loader.py](src/1.1/runtime/loader.py)
- [runtime/start.py](src/1.1/runtime/start.py)

### 1.2

- [README.txt](src/1.2/README.txt)
- [launch.c](src/1.0/launch.c)
- [runtime/benchmark.py](src/1.2/runtime/benchmark.py)
- [runtime/client/popup.py](src/1.0/runtime/client/popup.py)
- [runtime/client/qt_spectrum_gl.py](src/1.0/runtime/client/qt_spectrum_gl.py)
- [runtime/gpu.py](src/1.0/runtime/gpu.py)
- [runtime/libraries.json](src/1.1/runtime/libraries.json)
- [runtime/loader.py](src/1.1/runtime/loader.py)
- [runtime/music.py](src/1.2/runtime/music.py)
- [runtime/shared/ui/theme.py](src/1.0/runtime/shared/ui/theme.py)
- [runtime/start.py](src/1.1/runtime/start.py)

### 1.3

- [README.txt](src/1.3/README.txt)
- [launch.c](src/1.0/launch.c)
- [runtime/benchmark.py](src/1.3/runtime/benchmark.py)
- [runtime/client/popup.py](src/1.0/runtime/client/popup.py)
- [runtime/client/qt_spectrum_gl.py](src/1.0/runtime/client/qt_spectrum_gl.py)
- [runtime/gpu.py](src/1.0/runtime/gpu.py)
- [runtime/libraries.json](src/1.1/runtime/libraries.json)
- [runtime/loader.py](src/1.1/runtime/loader.py)
- [runtime/music.py](src/1.2/runtime/music.py)
- [runtime/planes.py](src/1.3/runtime/planes.py)
- [runtime/shared/ui/theme.py](src/1.0/runtime/shared/ui/theme.py)
- [runtime/start.py](src/1.1/runtime/start.py)

### 1.4

- [README.txt](src/1.4/README.txt)
- [launch.c](src/1.0/launch.c)
- [runtime/client/popup.py](src/1.0/runtime/client/popup.py)
- [runtime/client/qt_spectrum_gl.py](src/1.0/runtime/client/qt_spectrum_gl.py)
- [runtime/gpu.py](src/1.0/runtime/gpu.py)
- [runtime/libraries.json](src/1.1/runtime/libraries.json)
- [runtime/loader.py](src/1.4/runtime/loader.py)
- [runtime/monitor.py](src/1.4/runtime/monitor.py)
- [runtime/music.py](src/1.2/runtime/music.py)
- [runtime/planes.py](src/1.3/runtime/planes.py)
- [runtime/scene.py](src/1.4/runtime/scene.py)
- [runtime/shared/ui/theme.py](src/1.0/runtime/shared/ui/theme.py)
- [runtime/start.py](src/1.4/runtime/start.py)
- [runtime/worker.py](src/1.4/runtime/worker.py)

### 1.5

- [README.txt](src/1.5/README.txt)
- [launch.c](src/1.0/launch.c)
- [runtime/client/popup.py](src/1.0/runtime/client/popup.py)
- [runtime/client/qt_spectrum_gl.py](src/1.5/runtime/client/qt_spectrum_gl.py)
- [runtime/gpu.py](src/1.0/runtime/gpu.py)
- [runtime/libraries.json](src/1.1/runtime/libraries.json)
- [runtime/loader.py](src/1.5/runtime/loader.py)
- [runtime/monitor.py](src/1.5/runtime/monitor.py)
- [runtime/music.py](src/1.2/runtime/music.py)
- [runtime/planes.py](src/1.5/runtime/planes.py)
- [runtime/render.py](src/1.5/runtime/render.py)
- [runtime/scene.py](src/1.4/runtime/scene.py)
- [runtime/shared/ui/theme.py](src/1.0/runtime/shared/ui/theme.py)
- [runtime/start.py](src/1.4/runtime/start.py)
- [runtime/worker.py](src/1.5/runtime/worker.py)

### 1.6

- [README.txt](src/1.6/README.txt)
- [launch.c](src/1.0/launch.c)
- [runtime/client/popup.py](src/1.0/runtime/client/popup.py)
- [runtime/client/qt_spectrum_gl.py](src/1.5/runtime/client/qt_spectrum_gl.py)
- [runtime/gpu.py](src/1.0/runtime/gpu.py)
- [runtime/libraries.json](src/1.1/runtime/libraries.json)
- [runtime/loader.py](src/1.6/runtime/loader.py)
- [runtime/monitor.py](src/1.6/runtime/monitor.py)
- [runtime/music.py](src/1.6/runtime/music.py)
- [runtime/planes.py](src/1.6/runtime/planes.py)
- [runtime/render.py](src/1.6/runtime/render.py)
- [runtime/scene.py](src/1.6/runtime/scene.py)
- [runtime/shared/ui/theme.py](src/1.0/runtime/shared/ui/theme.py)
- [runtime/start.py](src/1.4/runtime/start.py)
- [runtime/test.html](src/1.6/runtime/test.html)
- [runtime/worker.py](src/1.6/runtime/worker.py)

### 1.7

- [README.txt](src/1.7/README.txt)
- [launch.c](src/1.0/launch.c)
- [runtime/cases.py](src/1.7/runtime/cases.py)
- [runtime/client/popup.py](src/1.0/runtime/client/popup.py)
- [runtime/client/qt_spectrum_gl.py](src/1.5/runtime/client/qt_spectrum_gl.py)
- [runtime/compare.py](src/1.7/runtime/compare.py)
- [runtime/gpu.py](src/1.0/runtime/gpu.py)
- [runtime/libraries.json](src/1.1/runtime/libraries.json)
- [runtime/loader.py](src/1.7/runtime/loader.py)
- [runtime/monitor.py](src/1.7/runtime/monitor.py)
- [runtime/music.py](src/1.6/runtime/music.py)
- [runtime/planes.py](src/1.7/runtime/planes.py)
- [runtime/render.py](src/1.6/runtime/render.py)
- [runtime/scene.py](src/1.6/runtime/scene.py)
- [runtime/shared/ui/theme.py](src/1.0/runtime/shared/ui/theme.py)
- [runtime/start.py](src/1.4/runtime/start.py)
- [runtime/test.html](src/1.6/runtime/test.html)
- [runtime/times.json](src/1.7/runtime/times.json)
- [runtime/worker.py](src/1.7/runtime/worker.py)

### 1.8

- [README.txt](src/1.8/README.txt)
- [launch.c](src/1.0/launch.c)
- [runtime/client/popup.py](src/1.0/runtime/client/popup.py)
- [runtime/client/qt_spectrum_gl.py](src/1.5/runtime/client/qt_spectrum_gl.py)
- [runtime/gpu.py](src/1.0/runtime/gpu.py)
- [runtime/libraries.json](src/1.1/runtime/libraries.json)
- [runtime/loader.py](src/1.8/runtime/loader.py)
- [runtime/monitor.py](src/1.8/runtime/monitor.py)
- [runtime/music.py](src/1.6/runtime/music.py)
- [runtime/planes.py](src/1.8/runtime/planes.py)
- [runtime/render.py](src/1.8/runtime/render.py)
- [runtime/scene.py](src/1.6/runtime/scene.py)
- [runtime/shared/ui/theme.py](src/1.0/runtime/shared/ui/theme.py)
- [runtime/start.py](src/1.4/runtime/start.py)
- [runtime/test.html](src/1.6/runtime/test.html)
- [runtime/worker.py](src/1.8/runtime/worker.py)

### 1.8.1

- [README.txt](src/1.8.1/README.txt)
- [launch.c](src/1.0/launch.c)
- [runtime/client/popup.py](src/1.0/runtime/client/popup.py)
- [runtime/client/qt_spectrum_gl.py](src/1.5/runtime/client/qt_spectrum_gl.py)
- [runtime/gpu.py](src/1.0/runtime/gpu.py)
- [runtime/libraries.json](src/1.1/runtime/libraries.json)
- [runtime/loader.py](src/1.8.1/runtime/loader.py)
- [runtime/monitor.py](src/1.8.1/runtime/monitor.py)
- [runtime/music.py](src/1.6/runtime/music.py)
- [runtime/planes.py](src/1.8/runtime/planes.py)
- [runtime/render.py](src/1.8/runtime/render.py)
- [runtime/scene.py](src/1.6/runtime/scene.py)
- [runtime/shared/ui/theme.py](src/1.0/runtime/shared/ui/theme.py)
- [runtime/start.py](src/1.4/runtime/start.py)
- [runtime/test.html](src/1.6/runtime/test.html)
- [runtime/worker.py](src/1.8.1/runtime/worker.py)

### 1.9

- [README.txt](src/1.9/README.txt)
- [launch.c](src/1.0/launch.c)
- [runtime/client/popup.py](src/1.0/runtime/client/popup.py)
- [runtime/client/qt_spectrum_gl.py](src/1.5/runtime/client/qt_spectrum_gl.py)
- [runtime/gpu.py](src/1.0/runtime/gpu.py)
- [runtime/libraries.json](src/1.1/runtime/libraries.json)
- [runtime/loader.py](src/1.9/runtime/loader.py)
- [runtime/monitor.py](src/1.9/runtime/monitor.py)
- [runtime/music.py](src/1.6/runtime/music.py)
- [runtime/planes.py](src/1.8/runtime/planes.py)
- [runtime/render.py](src/1.8/runtime/render.py)
- [runtime/scene.py](src/1.6/runtime/scene.py)
- [runtime/shared/ui/theme.py](src/1.0/runtime/shared/ui/theme.py)
- [runtime/start.py](src/1.4/runtime/start.py)
- [runtime/test.html](src/1.6/runtime/test.html)
- [runtime/worker.py](src/1.9/runtime/worker.py)
