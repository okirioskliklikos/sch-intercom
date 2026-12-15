School Intercom • Animation Benchmark 1.6 • Windows x64
Αποσυμπίεση σε νέο φάκελο και εκκίνηση με AnimationBenchmark.exe.
Διάρκεια περίπου 4 λεπτά. Επιλέξτε από πριν άνετη ένταση. Το παράθυρο 1120 × 630
πρέπει να μείνει ορατό. Ανοίγει αυτόματα τρεις φορές. Esc για διακοπή.
Δεν χρειάζεται εγκατάσταση, σύνδεση ή μικρόφωνο. Η ένταση των Windows δεν τροποποιείται.
Η αναφορά Benchmark-Sync-ημερομηνία-ώρα.txt γράφεται δίπλα στο EXE ή, αν δεν γίνεται,
στον προσωπικό ή προσωρινό φάκελο. Το Benchmark-DLL.txt αφορά μόνο τη φόρτωση.
Το αρχικό HTML βρίσκεται στο runtime/test.html για ανεξάρτητη σύγκριση εκτός δοκιμής.

D2 • QPainter σε QWidget με επεξεργασία RGBA στη CPU και Φάσμα QPainter.
E • Κοινό QOpenGLWidget.
F • Κοινό QOpenGLWindow ενσωματωμένο στο παράθυρο Qt.
Κάθε διεργασία έχει OPENBLAS_NUM_THREADS=1. Η ρύθμιση δεν αλλάζει το σύστημα.
Το βίντεο bear_v7.webm αποκωδικοποιείται με VP9 και διαφάνεια στην αρχική ανάλυση
960×528. Σε κόκκινο πλαίσιο 640×360 η εικόνα είναι 640×352 σε λογικά pixels Qt.
Η επανάληψη ακολουθεί τα timestamps και τη διάρκεια του τελευταίου καρέ (11,340 s).
Κάθε δοκιμή αρχίζει με σύντομο στατικό έλεγχο καρέ και δοκιμαστική μεταβολή του Φάσματος.
Έπειτα παίζει μόνο το βίντεο 24 s. Παρατηρήστε αν υπάρχει παύση όταν ξαναρχίζει η κίνηση.
Στη συνδυασμένη δοκιμή των 40 s το βίντεο ξεκινά από την αρχή. Στα 1, 2, 3 s
του ρολογιού ήχου αντιστοιχεί ένας χτύπος και μία φωτεινή ένδειξη. Στα 4 s αρχίζει η μουσική.
Ακούγεται ο χτύπος μαζί με την ένδειξη, νωρίτερα ή αργότερα; Το ίδιο ισχύει και στους τρεις;
Παρατηρήστε ιδιαίτερα την κίνηση της εφημερίδας και της καρέκλας, τα περιγράμματα
και τυχόν διαφορά στην ομαλότητα όταν λειτουργεί το Φάσμα. Ακολουθεί αναμονή 5 s.
Η ανάλυση FFT χρησιμοποιεί παρελθοντικά δείγματα βάσει θέσης waveOut. Οι τρεις οπτικές
κορυφές συγχρονίζονται προγραμματισμένα με τους χτύπους. Η αναφορά καταγράφει
χρόνους λογισμικού, χωρίς μέτρηση της πραγματικής ακουστικής καθυστέρησης των ηχείων.
Τα FPS μετρούν καρέ που σχεδιάστηκαν στην εφαρμογή. Το max gap είναι το μεγαλύτερο
διάστημα μεταξύ διαδοχικών διαφορετικών καρέ. Τα loop gaps μετρούν την αλλαγή κύκλου.
Ο εξωτερικός επόπτης μετρά μόνο την εκάστοτε διεργασία. WS = φυσική μνήμη μαζί με κοινές
σελίδες, Private = ιδιωτική δεσμευμένη μνήμη, USS = εκτίμηση ιδιωτικής φυσικής μνήμης.
GPU dedicated/shared = μετρητές Windows σε MiB. Οι στήλες μνήμης δεν αθροίζονται.
CPU = ποσοστό συνολικής ισχύος, GPU = πιο απασχολημένος κινητήρας της διεργασίας.
N/A = μη διαθέσιμη ένδειξη. Δείγματα ανά περίπου 0,5 s. PASS = ολοκλήρωση χωρίς προειδοποίηση.
Πηγαίος κώδικας στο launch.c και runtime/. Η απόδοση QPainter βασίζεται στο
client/qt_popup.py του School Intercom dev 603cf6b9.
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

Η έκδοση 1.6 περιλαμβάνει το FFmpeg στο runtime/ffmpeg.zip. Ο εκκινητής το αποσυμπιέζει αυτόματα στο %LOCALAPPDATA%\SchoolIntercomBenchmark και γράφει το Benchmark-DLL.txt.
