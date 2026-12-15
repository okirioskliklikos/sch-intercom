School Intercom • Animation Benchmark 1.2 • Windows 10/11 x64
Αποσυμπίεση σε νέο εγγράψιμο φάκελο και εκκίνηση με AnimationBenchmark.exe.
Το πρόγραμμα τρέχει αυτόματα σε πλήρη οθόνη. Esc για διακοπή και αποθήκευση.
15 s αδράνεια, 60 s αρκουδάκι, 60 s Φάσμα με μουσική, 60 s αρκουδάκι και Φάσμα με μουσική.
Η μουσική αρχίζει περίπου στο 1:15. Επιλέξτε άνετη ένταση πριν την έναρξη.
Η εφαρμογή δεν αλλάζει την ένταση των Windows και δεν χρησιμοποιεί μικρόφωνο.
Αναφορά Benchmark-ημερομηνία-ώρα.txt δίπλα στο EXE ή στον προσωπικό φάκελο.
Το Benchmark-DLL.txt αφορά αποκλειστικά τη φόρτωση. Δεν αποστέλλονται δεδομένα.
Η μουσική είναι πρωτότυπη, μονοφωνική PCM 48 kHz. Η FFT ακολουθεί τη θέση αναπαραγωγής waveOut.
Η εφαρμογή ελέγχει την πρόοδο της εξόδου ήχου, χωρίς να επιβεβαιώνει ακουστικά τα ηχεία.
Έλεγχος αλλαγής πραγματικών pixels του Φάσματος πριν αρχίσουν οι μετρήσεις.
Απαιτούνται επίσης μεταβολές FFT σε πάνω από 20% των διαδοχικών δειγμάτων και
χρονόμετρο ήχου που προχώρησε τουλάχιστον μέχρι τα τελευταία 750 ms του σταδίου.
Max gap και p99 σε ms μεταξύ σχεδιασμένων καρέ, χωριστά για βίντεο και Φάσμα.
Το p99 είναι το 99ο εκατοστημόριο. Καταγράφονται και τα κενά άνω των 100 ms.
VP9 libvpx στην CPU με μετατροπή RGBA, τέσσερα καρέ σε αναμονή και ένα τρέχον.
Σχεδίαση μέσω OpenGL. Χωρίς κατάλληλο OpenGL εμφανίζεται μόνο το πρώτο καρέ.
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

Η έκδοση 1.2 περιλαμβάνει το FFmpeg στο runtime/ffmpeg.zip. Ο εκκινητής το αποσυμπιέζει αυτόματα στο %LOCALAPPDATA%\SchoolIntercomBenchmark και γράφει το Benchmark-DLL.txt.
