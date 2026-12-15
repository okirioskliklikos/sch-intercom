School Intercom • Render Benchmark 1.5 • Windows x64
Αποσυμπίεση σε νέο φάκελο και εκκίνηση με AnimationBenchmark.exe.
Διάρκεια περίπου 5 λεπτά. Ακούγεται μουσική. Επιλέξτε από πριν άνετη ένταση.
Κρατήστε το παράθυρο 1120 × 630 ορατό. Ανοίγει αυτόματα πέντε φορές, σε ξεχωριστές
διεργασίες. Esc για διακοπή. Δεν χρειάζεται εγκατάσταση, σύνδεση ή μικρόφωνο.
Η αναφορά Benchmark-Render-ημερομηνία-ώρα.txt γράφεται δίπλα στο EXE ή, αν δεν γίνεται,
στον προσωπικό ή προσωρινό φάκελο. Το Benchmark-DLL.txt αφορά μόνο τη φόρτωση.
Οι δοκιμές αφορούν το πρωτότυπο. Δεν τροποποιείται ο Client ή ο Manager.
Α • Δύο ξεχωριστά QOpenGLWidget, ένα για την αρκούδα και ένα για το Φάσμα.
Β • Ένα κοινό QOpenGLWidget με δύο περιοχές OpenGL.
C • Ένα κοινό QOpenGLWindow ενσωματωμένο στο ίδιο είδος παραθύρου Qt.
D • QPainter σε QWidget με επεξεργασία RGBA στη CPU και Φάσμα QPainter.
Ε • Ίδια υλοποίηση με Β, με OPENBLAS_NUM_THREADS=1 μόνο για αυτή τη διεργασία.
Η τιμή detected threads αφορά το OpenBLAS. Δεν περιορίζει το FFmpeg ούτε το σύνολο της CPU.
Κάθε εκτέλεση μετρά αναμονή (4 s), ανανέωση κενής επιφάνειας (6 s), στατική εικόνα (6 s),
FFT και υπολογισμό κυματομορφής χωρίς έξοδο ήχου ή νέα σχεδίαση (5 s), συνδυασμένη
αναπαραγωγή με μουσική (30 s) και αναμονή μετά την αποδέσμευση των γραφικών (5 s).
Η ανανέωση είναι κοινή στα 30 Hz, το βίντεο 960×528 στα 28,8 FPS, με αποκωδικοποίηση
libvpx-vp9 στη CPU και κυλιόμενη ουρά. Επιφάνεια 1068×464 σε λογικά pixels Qt.
Το D είναι εναλλακτικός τρόπος απόδοσης, με πιθανές μικρές χρωματικές διαφορές.
Οι συγκρίσεις γίνονται μέσα στην 1.5, λόγω αλλαγής χρονισμού σε σχέση με την 1.3.
Ο εξωτερικός επόπτης μετρά μόνο την εκάστοτε διεργασία. WS = φυσική μνήμη μαζί με
κοινές σελίδες, Private = ιδιωτική δεσμευμένη μνήμη, USS = εκτίμηση ιδιωτικής φυσικής RAM.
GPU dedicated/shared = μετρητές Windows σε MiB. Οι στήλες μνήμης δεν αθροίζονται.
CPU = ποσοστό συνολικής ισχύος, GPU = πιο απασχολημένος κινητήρας της διεργασίας.
N/A = μη διαθέσιμη ένδειξη. Δείγματα ανά περίπου 0,5 s. Το μέσο CPU μετρά όλη τη φάση.
FPS = σχεδιασμένα καρέ εφαρμογής, όχι φυσικές ανανεώσεις οθόνης.
PASS σημαίνει ολοκλήρωση χωρίς προειδοποιήσεις. WARN για χαμηλό ρυθμό (<28 βίντεο ή
<28,5 Φάσμα), απουσία κίνησης, σφάλμα στην έξοδο ήχου ή μη επιβεβαιωμένο νήμα στο Ε.
Δεν επιβάλλεται όριο κατανάλωσης. Κάθε σύγκριση είναι ενδεικτική μιας εκτέλεσης.
Κώδικας στο launch.c και runtime/ (monitor.py, worker.py, render.py, planes.py, scene.py,
music.py, gpu.py, loader.py, start.py, client/ και shared/ui/). Η απόδοση QPainter
βασίζεται στο client/qt_popup.py του School Intercom dev 603cf6b9.
SpectrumGL adapted from School Intercom dev 603cf6b9, with glUniform1fv for PySide 6.8.
Windows launcher compiled with Zig 0.13.0 from launch.c.
Python 3.12.10 embedded x64, PySide6 Essentials and shiboken6 6.8.3, PyAV 16.1.0
with FFmpeg, NumPy 2.2.6, psutil 7.2.2. Sources and third-party notices:
https://www.python.org/downloads/release/python-31210/
https://download.qt.io/archive/qt/6.8/6.8.3/
https://code.qt.io/cgit/pyside/pyside-setup.git/
https://github.com/PyAV-Org/PyAV/tree/v16.1.0
https://github.com/PyAV-Org/pyav-ffmpeg
https://ffmpeg.org/download.html
https://numpy.org/  https://github.com/giampaolo/psutil
See runtime/LICENSE.txt, runtime/*.dist-info and licenses/.

Η έκδοση 1.5 περιλαμβάνει το FFmpeg στο runtime/ffmpeg.zip. Ο εκκινητής το αποσυμπιέζει αυτόματα στο %LOCALAPPDATA%\SchoolIntercomBenchmark και γράφει το Benchmark-DLL.txt.
