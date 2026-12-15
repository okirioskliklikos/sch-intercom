School Intercom • Animation Benchmark 1.1 • Windows 11 x64
Αποσυμπίεση όλου του ZIP σε εγγράψιμο φάκελο και εκκίνηση με AnimationBenchmark.exe.
Ο φάκελος runtime παραμένει δίπλα στο EXE. Δεν χρειάζεται εγκατάσταση.
Η δοκιμή ξεκινά αυτόματα και διαρκεί περίπου 3 λεπτά και 15 δευτερόλεπτα.
Κρατήστε το παράθυρο ορατό. Το κλείσιμο διακόπτει τη δοκιμή.
Το Benchmark-*.txt αποθηκεύεται δίπλα στο EXE ή στον προσωπικό φάκελο.
Σε αποτυχία εκκίνησης ελέγξτε το benchmark-error.txt. Δεν αποστέλλονται δεδομένα.

15 s αδράνεια, 60 s αρκουδάκι, 60 s Φάσμα, 60 s μαζί.
VP9 libvpx στην CPU με μετατροπή RGBA, τέσσερα καρέ σε αναμονή και ένα τρέχον.
Σχεδίαση μέσω OpenGL. Συνθετικό σήμα για FFT και Φάσμα χωρίς ήχο και μικρόφωνο.
Σε απουσία OpenGL ή γνωστό software renderer εμφανίζεται μόνο το πρώτο καρέ.
Η αναφορά δείχνει FAIL για αδυναμία δοκιμής OpenGL και χωριστό αποτέλεσμα στατικής εικόνας.
CPU ως ποσοστό της συνολικής ισχύος, RAM διεργασίας σε MiB, GPU μέσω Windows PDH
για τον πιο απασχολημένο κινητήρα της διεργασίας, όπου διατίθεται. Ανά δευτερόλεπτο.
Οι δύο τιμές ανά μέτρηση είναι μέσος όρος και μέγιστο δείγμα.
Τα FPS μετρούν σχεδιασμένα καρέ στην εφαρμογή, όχι το σήμα εξόδου της οθόνης.
Ενδεικτικά όρια PASS για το πρωτότυπο: 98% των αναμενόμενων καρέ, Φάσμα ≥28,5 FPS.
Η αδράνεια ελέγχει τη συλλογή μετρήσεων. Δεν υπάρχει όριο CPU ή RAM.
Δεν δοκιμάζεται hardware decoding ή δικτυακή μετάδοση.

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

Η έκδοση 1.1 περιλαμβάνει το FFmpeg στο runtime/ffmpeg.zip. Ο εκκινητής το αποσυμπιέζει αυτόματα στο %LOCALAPPDATA%\SchoolIntercomBenchmark και γράφει το Benchmark-DLL.txt.
