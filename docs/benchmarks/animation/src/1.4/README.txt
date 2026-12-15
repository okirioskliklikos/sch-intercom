School Intercom • Memory Benchmark 1.4 • Windows x64
Αποσυμπίεση σε νέο φάκελο και εκκίνηση με AnimationBenchmark.exe.
Η 1.4 εξετάζει τη μνήμη του αυτόνομου πρωτοτύπου. Δεν εκτελεί τον κανονικό Client.
Το τεστ διαρκεί περίπου 4 λεπτά. Θα ακουστεί μουσική. Επιλέξτε από πριν άνετη ένταση.
Το παράθυρο 1120 × 630 θα κλείσει και θα ανοίξει ξανά αυτόματα ανάμεσα στα Α και Β.
Esc διακόπτει τη δοκιμή. Δεν χρειάζεται εγκατάσταση, σύνδεση ή μικρόφωνο.
Αναφορά Benchmark-Memory-ημερομηνία-ώρα.txt δίπλα στο EXE ή στον προσωπικό ή προσωρινό φάκελο.
Το Benchmark-DLL.txt αφορά αποκλειστικά τους ελέγχους φόρτωσης.
Α • Καθαρή διεργασία χωρίς PyAV / FFmpeg. Φάσμα και μουσική για 15 s, αποδέσμευση, 30 s αναμονή.
Β • Νέα διεργασία με FFmpeg. Ίδια εκτέλεση με Α, έπειτα βίντεο 15 s και δύο συνδυασμένες
προβολές των 20 s με αναμονή 30 s μετά από καθεμία. Το πρώτο δείγμα μετά το σκέτο
βίντεο ακολουθείται από 5 s αναμονή. Τελευταία μέτρηση μετά το κλείσιμο του παραθύρου.
Το αρκουδάκι χρησιμοποιεί αποκωδικοποίηση libvpx-vp9 CPU, 5 καρέ, μετατροπή GPU BT.709.
Ο επόπτης μετρά κάθε διεργασία εξωτερικά χωρίς να προσθέτει τη δική του μνήμη.
Στήλες σε MiB. WS = φυσική μνήμη διεργασίας μαζί με κοινόχρηστες σελίδες.
Private = ιδιωτική δεσμευμένη εικονική μνήμη. USS = εκτίμηση ιδιωτικής φυσικής μνήμης.
GPU dedicated/shared = μετρητές Windows ανά διεργασία, αν παρέχονται από τον οδηγό.
Οι στήλες επικαλύπτονται. Μην τις αθροίζετε. N/A σημαίνει μη διαθέσιμη ένδειξη.
mean/max κατά την προβολή από δείγματα ανά περίπου 0,5 s. Τα άλλα σημεία είναι στιγμιότυπα.
Οι διαφορές στην ενότητα DIFFERENCES είναι διαδοχικές μεταβολές ή συγκρίσεις Β με Α.
Η αρχική Python περιλαμβάνει τα βασικά βοηθήματα της δοκιμής. Το στάδιο cache_verified
περιλαμβάνει έλεγχο και πιθανή αποσυμπίεση DLL. Δεν γίνεται βίαιη εκκαθάριση του working set.
Η μνήμη που παραμένει μπορεί να περιλαμβάνει προσωρινές αποθηκεύσεις και επαναχρησιμοποιήσιμη
μνήμη. Οι δύο κύκλοι δεν αποδεικνύουν ούτε αποκλείουν μακροχρόνια διαρροή.
Οι μετρήσεις ολοκληρώθηκαν όταν εμφανιστεί το τελικό μήνυμα. PASS αφορά την εκτέλεση
του ελέγχου, χωρίς προκαθορισμένο όριο μνήμης.
Πηγαίος κώδικας: launch.c και runtime/start.py, monitor.py, worker.py, scene.py, loader.py,
gpu.py, music.py, planes.py, client/ και shared/ui/.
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

Η έκδοση 1.4 περιλαμβάνει το FFmpeg στο runtime/ffmpeg.zip. Ο εκκινητής το αποσυμπιέζει αυτόματα στο %LOCALAPPDATA%\SchoolIntercomBenchmark και γράφει το Benchmark-DLL.txt.
