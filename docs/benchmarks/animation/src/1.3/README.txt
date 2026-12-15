School Intercom • Animation Benchmark 1.3 • Windows x64
Αποσυμπίεση σε νέο φάκελο και εκκίνηση με AnimationBenchmark.exe.
Το παράθυρο 1120 × 630 (λογικά pixels Qt) παραμένει ορατό. Esc διακόπτει τη δοκιμή.
Διάρκεια περίπου 5 λεπτά και 45 δευτερόλεπτα. Επιλέξτε άνετη ένταση ήχου.
Η εφαρμογή δεν τροποποιεί την ένταση των Windows και δεν στέλνει δεδομένα.
Αυτόματη σειρά δοκιμών
1. Αδράνεια 15 s
2. Μόνο αποκωδικοποίηση VP9 + Alpha με ουρά 5 καρέ σε πραγματικό χρόνο 30 s, χωρίς εικόνα
3–4. Αρκουδάκι A και B από 60 s
5. Φάσμα και μουσική 60 s
6–7. Αρκουδάκι με Φάσμα και μουσική A και B από 60 s
A = μέθοδος 1.2, CPU RGBA, QImage και QPainter, χρονόμετρο 5 ms
B = ίδια αποκωδικοποίηση CPU, απευθείας αποστολή των επιπέδων YUVA στο OpenGL,
μετατροπή BT.709 πλήρους εύρους και σύνθεση στο shader, χρονόμετρο επόμενου καρέ.
Η μέθοδος B αφορά αποκλειστικά το ενσωματωμένο δείγμα. Απαιτεί desktop OpenGL 3+.
Αυτόματη σύγκριση του πρώτου καρέ με ανεξάρτητη μετατροπή BT.709. Αν αποτύχει η B,
τα δύο αντίστοιχα στάδια παραλείπονται και η αναφορά καταγράφει το σφάλμα.
Το αρχείο Benchmark-ημερομηνία-ώρα.txt αποθηκεύεται δίπλα στο EXE ή στον προσωπικό φάκελο.
Το Benchmark-DLL.txt αφορά αποκλειστικά τη φόρτωση. CPU = ποσοστό συνολικής ισχύος,
RSS = μνήμη διεργασίας, GPU = πιο απασχολημένος κινητήρας της διεργασίας όταν μετριέται.
Οι τιμές είναι μέση και μέγιστη ανά δευτερόλεπτο. ticks/s = αφυπνίσεις χρονομέτρου.
FPS = σχεδιασμένα καρέ εφαρμογής. Max gap και p99 = μέγιστο κενό και 99ο εκατοστημόριο.
Κριτήρια PASS για τα σχετικά στάδια: ≥98% καρέ, Φάσμα ≥28,5 FPS, αλλαγή εικόνας και FFT,
πρόοδος ήχου έως τα τελευταία 750 ms. Η δοκιμή χωρίς εικόνα ελέγχει >28 καρέ/s.
Η σύγκριση Α/Β αφορά το σύνολο των αλλαγών. Δεν απομονώνει την κάθε αλλαγή.
Πηγαίος κώδικας μαζί με την εφαρμογή (επίσης runtime/planes.py και runtime/music.py).
Source included: launch.c, runtime/start.py, benchmark.py, gpu.py, client/ and shared/ui/.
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

Η έκδοση 1.3 περιλαμβάνει το FFmpeg στο runtime/ffmpeg.zip. Ο εκκινητής το αποσυμπιέζει αυτόματα στο %LOCALAPPDATA%\SchoolIntercomBenchmark και γράφει το Benchmark-DLL.txt.
