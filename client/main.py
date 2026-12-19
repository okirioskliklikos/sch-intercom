"""Client: σύνδεση στον Director και αναπαραγωγή PCM.

Σύνδεση με mTLS (πιστοποιημένη ταυτότητα Client). Η εγγραφή γίνεται με τον κωδικό
εγκατάστασης του Manager (``--install-code`` ή η κάρτα «Επανεγγραφή» του παραθύρου) και
εγκρίνεται αυτόματα· ο κωδικός δεν αποθηκεύεται.
"""

import argparse
import os
import queue
import random
from pathlib import Path
import importlib.util
import socket
import ssl
import sys
import threading
import time
from collections.abc import Callable

from shared.audio import (BLOCK_BYTES, BLOCK_MS, BLOCK_SAMPLES, CHANNELS, DEFAULT_PORT,
                          DTYPE, SAMPLE_RATE, Frame, MESSAGE_STREAM_STOP,
                          MESSAGE_CLIENT_SETTINGS, MESSAGE_UPDATE_CHECK, MESSAGE_CHANGE_STATUS,
                          MESSAGE_NEW_IDENTITY, decode_new_identity,
                          MESSAGE_SOUNDS, decode_sounds,
                          MESSAGE_CHIME, MESSAGE_TEXT, decode_chime,
                          MESSAGE_ANNOUNCEMENT_VOLUME, decode_announcement_volume,
                          MESSAGE_SCENARIOS, MESSAGE_SCENARIO, decode_scenarios,
                          MESSAGE_CONFIRM, decode_confirm, MESSAGE_ACCOUNT, MESSAGE_CHAT,
                          decode_scenario,
                          decode_client_settings, receive_message)
from shared.jitter import DelayTracker, JitterBuffer
from shared.identity import (ManagerFull, ProtocolMismatch, load_identity, update_identity_room, receive_welcome,
                             send_hello)
from shared.enrollment import (ENROLL_PORT, SPONSOR_CLONE, SPONSOR_RESET, BusyError,
                               WrongCodeError, check_install_code, enroll_sponsored,
                               enroll_with_code, make_request, make_sponsor)
from shared import change_request as cr
from shared.client_hints import load_hints, save_hints
from shared.registry_seen import load_seen, manager_key, record_seen
from shared.device_identity import create_device_identity, replace_device_identity
from shared.transport_security import client_context, connect_tls, DEFAULT_SERVER_NAME
from shared.discovery import discover_candidates, DISCOVERY_PORT
from shared.manager_pin import load_pin, save_pin
from client.install_paths import MANAGER_CERT, Layout, data_dir, load_settings, save_settings
from client.changes import ChangeController, watch_inbox
from client.updater import AnnouncementState, BusyState, Updater, peer_host
from client.sounds import FOLDER as SOUNDS_FOLDER, SoundCache, SoundSync
from client.supervisor import RESULT_FILE, TRIAL_ENV, send_command
from shared.update_protocol import UPDATE_PORT
from client.identity_reset import (CLONED, PREVIOUS, archive_identity, check_clone,
                                   old_identity,
                                   previous_room, remember_machine)
from shared.control import heartbeat_sender
from client.windows_volume import (AnnouncementVolume, AudioPolicyWorker,
                                   create_volume_controller, recover_pending_volume)
from client.windows_apps import ApplicationAudio
from client import status as st
from client.supervisor import VERSION_ENV
from shared.version import APP_VERSION

#: Νέα προσπάθεια μετά από 5 s ±1 s: το τυχαίο jitter απλώνει τις επανασυνδέσεις
#: όταν πολλοί Clients ξεκινούν μαζί (π.χ. πρωινό άνοιγμα υπολογιστών).
RECONNECT_DELAY_SECONDS = 5
RECONNECT_JITTER_SECONDS = 1
#: 4.3C1: ο Manager έχει ήδη το μέγιστο πλήθος υπολογιστών· αραιότερες προσπάθειες.
FULL_RETRY_SECONDS = 30
# Έγκυρο PCM, KEEPALIVE ή STREAM_STOP ανανεώνει το όριο. Απώλεια όλων
# των μηνυμάτων για 3 s ενεργοποιεί τον υπάρχοντα μηχανισμό επανασύνδεσης.
RECEIVE_TIMEOUT_SECONDS = 3.0
CONNECT_TIMEOUT_SECONDS = 5
#: Στόχος καθυστέρησης της ουράς. Ήταν 250 ms ως σκληρό όριο (τα παραπάνω πετιούνταν).
#: Με την προσαρμοζόμενη ουρά (4.4, απόφαση χρήστη 26/11/2026) οι ριπές μετά από κόλλημα
#: δικτύου κρατιούνται έως DEFAULT_MAX_BUFFER_MS και η καθυστέρηση επιστρέφει σε αυτόν
#: τον στόχο (λίγο πάνω από το prefill) μέσα στις παύσεις της ομιλίας.
DEFAULT_BUFFER_MS = 160
#: Ανώτατο κράτημα ριπών. 0 = παλιά συμπεριφορά (σκληρό όριο = buffer_ms).
DEFAULT_MAX_BUFFER_MS = 1500
ANNOUNCEMENT_PREFILL_MS = 120
# Fade-in/fade-out αρχής/τέλους ανακοίνωσης και σύντομο fade-in μετά από κενό
# δικτύου, ώστε να μην ακούγεται «κλικ» στα απότομα περάσματα σιωπή ↔ φωνή.
DEFAULT_FADE_MS = 150
DEFAULT_RESUME_FADE_MS = 20
REPORT_EVERY_SECONDS = 5
AUDIO_RESTORE_GRACE_SECONDS = 1.5
# 40 ms: δοκιμάστηκε από τον χρήστη σε Windows χωρίς κροτάλισμα (το "low" έδινε 100 ms).
DEFAULT_LATENCY = 0.04


def now_us() -> int:
    return time.monotonic_ns() // 1000


def format_report(jitter: JitterBuffer, delay: DelayTracker, received: int,
                  *, mode: str = "ανακοίνωση") -> str:
    if mode == "αναμονή":
        return ("[Client] κατάσταση: αναμονή | blocks "
                f"{received} | ουρά — | πεταμένα — | κενά — | δίκτυο —")
    levels = jitter.take_level_stats()
    net = delay.take_stats()
    queue_text = "—"
    if levels:
        low, avg, high = levels
        queue_text = f"{low * BLOCK_MS}/{avg * BLOCK_MS:.0f}/{high * BLOCK_MS} ms"
    net_text = "—" if net is None else f"{net[0]:.0f}/{net[1]:.0f} ms"
    return (
        f"[Client] κατάσταση: ανακοίνωση | blocks {received} | "
        f"ουρά min/μέση/max {queue_text} | "
        f"πεταμένα {jitter.dropped} | κενά {jitter.underruns} | "
        f"παύσεις που κόντυναν {jitter.skipped * BLOCK_MS} ms | "
        f"επιπλέον καθυστέρηση δικτύου μέση/max {net_text}"
    )


def pump_frames(
    connection: socket.socket,
    jitter: JitterBuffer,
    delay: DelayTracker,
    *,
    clock_us: Callable[[], int] = now_us,
    report: Callable[[str], None] | None = None,
    report_every_s: float = REPORT_EVERY_SECONDS,
    volume: AnnouncementVolume | AudioPolicyWorker | None = None,
    settings_callback=None,
    test_report=None,
    announcement: AnnouncementState | None = None,
    update_check: Callable[[], None] | None = None,
    change_status: Callable[[dict], None] | None = None,
    new_identity: Callable[[dict], None] | None = None,
    sounds: Callable[[dict], None] | None = None,
    chimes=None,
    text: Callable[[dict], None] | None = None,
    announcement_volume: Callable[[int], None] | None = None,
    scenarios: Callable[[str], None] | None = None,
    scenario=None,
    confirm: Callable[[dict], None] | None = None,
    account: Callable[[dict], None] | None = None,
) -> None:
    """PCM/έλεγχος στην ίδια κατεύθυνση TCP, χωρίς reconnect σε αναμονή.

    test_report: μόνο στις δοκιμές 4.4 (``--test-report``)· καταγράφει λήψεις και STOP.
    announcement: 5B2, η λήψη ενημέρωσης σταματά όσο παίζει ανακοίνωση.
    update_check: 5B2, ο Manager ζήτησε CHECK ενημέρωσης τώρα («Έναρξη τώρα»).
    change_status: 5C2, απάντηση του Director για το αίτημα αλλαγής αίθουσας/ονόματος.
    new_identity: 5C3, ο Director ζήτησε νέα ταυτότητα ({room, name, token}).
    chimes: Α2, ήχοι έναρξης/λήξης (client.chimes.ClientChimes)· η ένταση ανακοίνωσης
    επανέρχεται αφού τελειώσουν.
    sounds: Α1, λίστα ήχων ανακοινώσεων του Manager ({ρόλος: {sha256, size}}).
    text: Α4, κείμενο της επόμενης ανακοίνωσης ({id, mode, text}), πριν από τον ήχο έναρξης.
    announcement_volume: ένταση ανακοινώσεων (%) από τις Ρυθμίσεις → Ήχοι του Manager.
    scenarios: Σενάρια, το rev του καταλόγου της αίθουσας (λήψη στη θύρα 50560).
    scenario: Σενάρια, shared.scenario_player.ScenarioPlayer (run/pause/duck/stop).
    confirm: επιβεβαίωση ακρόασης ({op: ask|done, id, …}, client.confirm.ConfirmState.message).
    Άγνωστα μικρά μηνύματα ελέγχου (νεότερου Manager) αγνοούνται.
    """
    from shared.announcement_text import TextAssembler
    text_parts = TextAssembler()
    received = 0
    in_announcement = False
    chime_open = False      # Α2: παίζει ο ήχος έναρξης και η φωνή δεν έχει έρθει ακόμη
    stop_received_at: float | None = None
    drained_at: float | None = None
    next_report = time.monotonic() + report_every_s
    timeout = connection.gettimeout()
    last_valid = time.monotonic()
    while True:
        # Η προθεσμία δεν παρατείνεται από μισό/άκυρο πακέτο.
        deadline = last_valid + timeout if timeout is not None and timeout > 0 else None
        message = receive_message(connection, deadline=deadline)
        last_valid = time.monotonic()
        if isinstance(message, Frame):
            if not in_announcement:
                chimed, chime_open = chime_open, False
                if volume is not None and not chimed:   # μετά τον ήχο έναρξης είναι ήδη ενεργή
                    try:
                        volume.begin()  # προετοιμασία πριν αρχίσει το prefill/η αναπαραγωγή
                    except Exception as exc:
                        print(f"[ήχος] Αδυναμία προσωρινής έντασης: {exc}", flush=True)
                jitter.begin_announcement()
                stop_received_at = None
                drained_at = None
                delay.reset()
                in_announcement = True
                if announcement is not None:
                    announcement.set(True)
            arrived_us = clock_us()
            delay.record(message.seq, message.timestamp_us, arrived_us)
            if test_report is not None:
                test_report.event("rx", t=arrived_us, seq=message.seq, ts=message.timestamp_us)
            jitter.push(message.pcm, message.seq)
            received += 1
        elif message.kind == MESSAGE_CLIENT_SETTINGS:
            if settings_callback is not None:
                try:
                    settings_callback(decode_client_settings(message.payload))
                except (OSError, ValueError) as exc:
                    print(f"[Client] Αποτυχία τοπικής αποθήκευσης στοιχείων: {exc}",
                          flush=True)
        elif message.kind == MESSAGE_UPDATE_CHECK:
            if update_check is not None:
                update_check()
        elif message.kind == MESSAGE_CHANGE_STATUS:
            if change_status is not None:
                try:
                    change_status(cr.decode_status(message.payload))
                except (OSError, ValueError) as exc:
                    print(f"[Client] Αγνοείται απάντηση αιτήματος αλλαγής: {exc}", flush=True)
        elif message.kind == MESSAGE_NEW_IDENTITY:
            if new_identity is not None:
                try:
                    data = decode_new_identity(message.payload)
                except ValueError as exc:
                    print(f"[Client] Αγνοείται εντολή νέας ταυτότητας: {exc}", flush=True)
                else:
                    new_identity(data)
        elif message.kind == MESSAGE_SOUNDS:
            if sounds is not None:
                try:
                    sounds(decode_sounds(message.payload))
                except ValueError as exc:
                    print(f"[Ήχοι] Αγνοείται λίστα ήχων: {exc}", flush=True)
        elif message.kind == MESSAGE_ANNOUNCEMENT_VOLUME:
            try:
                level = decode_announcement_volume(message.payload)
            except ValueError as exc:
                print(f"[ήχος] Αγνοείται ένταση ανακοινώσεων: {exc}", flush=True)
            else:
                if announcement_volume is not None:
                    announcement_volume(level)
        elif message.kind == MESSAGE_SCENARIOS:
            try:
                rev = decode_scenarios(message.payload)
            except ValueError as exc:
                print(f"[Σενάρια] Αγνοείται κατάλογος: {exc}", flush=True)
            else:
                if scenarios is not None:
                    scenarios(rev)
        elif message.kind == MESSAGE_SCENARIO:
            try:
                command = decode_scenario(message.payload)
            except ValueError as exc:
                print(f"[Σενάρια] Αγνοείται εντολή: {exc}", flush=True)
            else:
                if scenario is not None:
                    scenario.command(command)
        elif message.kind == MESSAGE_CHAT:
            from shared.chat import decode_message
            if account is not None:
                try:
                    account(dict(chat_frame=decode_message(message.payload)))
                except ValueError:
                    pass
        elif message.kind == MESSAGE_ACCOUNT:
            from shared.account import decode_message
            try:
                data = decode_message(message.payload)
            except ValueError:
                pass
            else:
                if account is not None:
                    account(data)
        elif message.kind == MESSAGE_CONFIRM:
            try:
                data = decode_confirm(message.payload)
            except ValueError as exc:
                print(f"[Client] Αγνοείται επιβεβαίωση ακρόασης: {exc}", flush=True)
            else:
                if test_report is not None:
                    test_report.event("confirm", op=data["op"], id=data["id"])
                if confirm is not None:
                    confirm(data)
        elif message.kind == MESSAGE_TEXT:
            # Α4: κομμάτια κειμένου πριν από τον ήχο έναρξης· ολόκληρο → text({id, mode, text}).
            try:
                complete = text_parts.feed(message.payload)
            except ValueError as exc:
                print(f"[Κείμενο] Αγνοείται κομμάτι κειμένου: {exc}", flush=True)
                complete = None
            if complete is not None and text is not None:
                text(complete)
        elif message.kind == MESSAGE_CHIME:
            try:
                chime = decode_chime(message.payload)
            except ValueError as exc:
                print(f"[Ήχοι] Αγνοείται ήχος ανακοίνωσης: {exc}", flush=True)
                chime = None
            if chime is not None and chimes is not None:
                if chime["role"] == "start" and not in_announcement:
                    if volume is not None:
                        try:
                            volume.begin()     # ο ήχος έναρξης με την ένταση ανακοίνωσης
                        except Exception as exc:  # noqa: BLE001
                            print(f"[ήχος] Αδυναμία προσωρινής έντασης: {exc}", flush=True)
                    if announcement is not None:
                        announcement.set(True)
                    chime_open = True
                    stop_received_at = drained_at = None
                    chimes.start(chime["sha256"])
                elif chime["role"] == "end":
                    chimes.end(chime["sha256"], lambda: jitter.mode == "αναμονή")
        elif message.kind == MESSAGE_STREAM_STOP:
            if test_report is not None:
                test_report.event("stop", underruns=jitter.underruns, dropped=jitter.dropped)
            if chime_open and not in_announcement:
                # Λήξη πριν αρχίσει η φωνή: ο ήχος έναρξης σβήνει απαλά, χωρίς ήχο λήξης.
                chime_open = False
                if chimes is not None:
                    chimes.cancel()
                if announcement is not None:
                    announcement.set(False)
                stop_received_at = time.monotonic()
                drained_at = None
            if in_announcement:
                jitter.finish_announcement()
                in_announcement = False
                if announcement is not None:
                    announcement.set(False)
                stop_received_at = time.monotonic()
                drained_at = None
        # Μετά το STREAM_STOP περιμένουμε να αδειάσει η ουρά από το callback.
        # Τα KEEPALIVE ανά 0,5 s δίνουν περιθώριο και για τη latency της κάρτας.
        if volume is not None and volume.active and not in_announcement and not chime_open \
                and not (scenario is not None and scenario.busy):
            if chimes is not None and chimes.busy:
                drained_at = None      # η ένταση μένει όσο παίζει ήχος έναρξης/λήξης
            elif stop_received_at is not None and jitter.mode == "αναμονή":
                if drained_at is None:
                    drained_at = time.monotonic()
                if time.monotonic() - drained_at >= AUDIO_RESTORE_GRACE_SECONDS:
                    try:
                        volume.end()
                    except Exception as exc:  # noqa: BLE001
                        print(f"[ήχος] Αποτυχία επαναφοράς ήχου: {exc}", flush=True)
        # KEEPALIVE: μόνο επιβεβαίωση ζωντανής σύνδεσης· όχι PCM/underrun.
        if report and time.monotonic() >= next_report:
            mode = "ανακοίνωση" if in_announcement or jitter.mode == "ανακοίνωση" else "αναμονή"
            report(format_report(jitter, delay, received, mode=mode))
            next_report = time.monotonic() + report_every_s


def make_jitter_buffer(buffer_ms: int = DEFAULT_BUFFER_MS, fade_ms: int = DEFAULT_FADE_MS,
                       resume_fade_ms: int = DEFAULT_RESUME_FADE_MS,
                       max_buffer_ms: int = DEFAULT_MAX_BUFFER_MS) -> JitterBuffer:
    fade_samples = max(0, fade_ms) * SAMPLE_RATE // 1000
    target = max(1, buffer_ms // BLOCK_MS)
    adaptive = max_buffer_ms > buffer_ms
    return JitterBuffer(max(target, max_buffer_ms // BLOCK_MS) if adaptive else target,
                        BLOCK_BYTES, target_blocks=target if adaptive else None,
                        prefill_blocks=max(1, ANNOUNCEMENT_PREFILL_MS // BLOCK_MS),
                        fade_in_samples=fade_samples, fade_out_samples=fade_samples,
                        resume_fade_samples=max(0, resume_fade_ms) * SAMPLE_RATE // 1000)


def play_stream(
    connection: socket.socket,
    *,
    device: int | None = None,
    buffer_ms: int = DEFAULT_BUFFER_MS,
    max_buffer_ms: int = DEFAULT_MAX_BUFFER_MS,
    latency: str | float = DEFAULT_LATENCY,
    fade_ms: int = DEFAULT_FADE_MS,
    resume_fade_ms: int = DEFAULT_RESUME_FADE_MS,
    announcement_volume: int | None = None,
    mute_others: bool = False,
    recovery_path: Path | None = None,
    settings_callback=None,
    test_report=None,
    announcement: AnnouncementState | None = None,
    update_check: Callable[[], None] | None = None,
    on_output: Callable[[object], None] | None = None,
    change_status: Callable[[dict], None] | None = None,
    new_identity: Callable[[dict], None] | None = None,
    sounds: Callable[[dict], None] | None = None,
    sound_cache=None,
    taps=None,
    presence=None,
    text: Callable[[dict], None] | None = None,
    volume_setting=None,
    volume_changed: Callable[[int], None] | None = None,
    scenarios: Callable[[str], None] | None = None,
    scenario=None,
    confirm: Callable[[dict], None] | None = None,
    account: Callable[[dict], None] | None = None,
) -> None:
    """``taps``/``presence``: Α3, ό,τι παίζει και αν παίζει ακόμη, για το παράθυρο
    ανακοίνωσης (client.popup).

    ``volume_setting``: η ένταση ανακοινώσεων του Manager (shared.announcement_volume.
    ClientVolume)· νέα τιμή από τον Manager αποθηκεύεται, ισχύει από την επόμενη ανακοίνωση
    και αναφέρεται στο ``volume_changed``. ``announcement_volume`` είναι η τιμή εκκίνησης
    (None = καμία αλλαγή έντασης, π.χ. στο Linux)."""
    import sounddevice as sd
    from client.chimes import ClientChimes
    from shared.chime import ChimePlayer

    jitter = make_jitter_buffer(buffer_ms, fade_ms, resume_fade_ms, max_buffer_ms)
    jitter.standby()
    delay = DelayTracker()
    journal = recovery_path or data_dir() / "volume-recovery.json"
    # Αν προηγούμενος Client έπεσε, ανάκαμψη και χωρίς νέα ενεργοποίηση
    # της λειτουργίας από CLI. Δεν επιχειρούμε αλλαγές σε Linux.
    # Κανένα πρόβλημα έντασης/ανάκαμψης δεν σταματά τον Client: μόνο προειδοποίηση.
    if announcement_volume is None:
        recover_pending_volume(journal, device=device)
    # Οι αλλαγές ήχου Windows (fade, pause/play) γίνονται σε δικό τους νήμα,
    # ώστε η λήψη να μη σταματά και να μη χάνονται οι πρώτες λέξεις.
    volume = None
    if announcement_volume is not None:
        volume = AudioPolicyWorker(lambda: create_volume_controller(
            announcement_volume, device=device, recovery_path=journal,
            apps=ApplicationAudio(log=lambda msg: print(msg, flush=True))
            if mute_others else None))

    def on_volume(level: int) -> None:
        if volume_setting is None or not volume_setting.set(level):
            return
        if volume is not None:
            volume.set_target(level)
        print(f"[ήχος] Ένταση ανακοινώσεων από τον Manager: {level}% "
              "(από την επόμενη ανακοίνωση)", flush=True)
        if volume_changed is not None:
            volume_changed(level)

    output_latency_us = int(DEFAULT_LATENCY * 1_000_000)

    def on_audio(outdata, frames, timestamp, status):
        if status:
            print(f"[ήχος] {status}", flush=True)
        underruns = jitter.underruns
        block = jitter.pop()
        if test_report is not None and jitter.underruns > underruns:
            test_report.event("underrun")
        if test_report is not None and jitter.skipped_tag is not None:
            test_report.event("skip", seq=jitter.skipped_tag)   # σιωπή που παραλείφθηκε
        if test_report is not None and jitter.last_tag is None and jitter.playing:
            test_report.event("silence")      # ένα block σιωπής μέσα σε ανακοίνωση
        if test_report is not None and jitter.last_tag is not None:
            # Πότε θα ακουστεί το block: τώρα + καθυστέρηση εξόδου που δίνει το PortAudio.
            try:
                ahead = timestamp.outputBufferDacTime - timestamp.currentTime
            except AttributeError:
                ahead = 0.0
            ahead_us = int(ahead * 1_000_000) if 0 < ahead < 1 else output_latency_us
            test_report.event("play", t=now_us() + ahead_us, seq=jitter.last_tag)
        if frames == BLOCK_SAMPLES:
            outdata[:] = block
            if taps is not None:
                try:
                    taps.voice.write(block)
                except Exception:  # noqa: BLE001 — το animation δεν σταματά ποτέ τον ήχο
                    pass
        else:
            outdata[:] = bytes(len(outdata))

    # Α2: οι ήχοι έναρξης/λήξης σε δική τους έξοδο 48 kHz στην ίδια συσκευή.
    chimes = ClientChimes(sound_cache,
                          ChimePlayer(device=device, tap=taps.chime if taps is not None else None),
                          report=test_report)
    if presence is not None:
        # Α3: το παράθυρο μένει όσο υπάρχει φωνή στην ουρά ή παίζει ήχος έναρξης/λήξης.
        presence.attach(lambda: chimes.busy or jitter.mode != "αναμονή")

    if scenario is not None:
        scenario.volume = volume       # Σενάρια: ίδια ένταση/σίγαση άλλων με τις ανακοινώσεις
    with sd.RawOutputStream(
        samplerate=SAMPLE_RATE,
        channels=CHANNELS,
        dtype=DTYPE,
        blocksize=BLOCK_SAMPLES,
        device=device,
        latency=latency,
        callback=on_audio,
    ) as output:
        output_latency_us = int(output.latency * 1_000_000)
        if taps is not None:
            taps.voice.delay = float(output.latency)
        if on_output is not None:
            try:
                on_output(output)   # 5C1: όνομα συσκευής για τις «Πληροφορίες»
            except Exception:  # noqa: BLE001
                pass
        print(
            f"Λήψη και αναπαραγωγή ήχου... όριο ουράς {jitter.max_blocks * BLOCK_MS} ms, "
            f"καθυστέρηση κάρτας ήχου {output.latency * 1000:.0f} ms",
            flush=True,
        )
        try:
            pump_frames(connection, jitter, delay,
                        report=lambda line: print(line, flush=True), volume=volume,
                        settings_callback=settings_callback, test_report=test_report,
                        announcement=announcement, update_check=update_check,
                        change_status=change_status, new_identity=new_identity,
                        sounds=sounds, chimes=chimes, text=text,
                        announcement_volume=on_volume, scenarios=scenarios,
                        scenario=scenario, confirm=confirm, account=account)
        finally:
            if presence is not None:
                presence.attach(None)
            if scenario is not None:
                scenario.volume = None
            chimes.close()
            if volume is not None:
                # Δίκτυο/τερματισμός: καλύτερα αποκατάσταση παρά παραμονή σε
                # αυξημένη ένταση. Το κανονικό STOP περιμένει πρώτα το drain.
                # Σφάλμα εδώ δεν πρέπει να κρύψει το αρχικό ούτε να σταματήσει
                # την επανασύνδεση· το αρχείο ανάκαμψης μένει για την επόμενη φορά.
                try:
                    volume.close()
                except Exception as exc:  # noqa: BLE001
                    print(f"[ήχος] Αποτυχία επαναφοράς έντασης: {exc}", flush=True)


def parse_latency(value: str) -> str | float:
    if value in ("low", "high"):
        return value
    return float(value)


def _retry_delay(base: float, jitter: float) -> float:
    """base ± jitter δευτερόλεπτα (ποτέ αρνητικό)."""
    if jitter <= 0:
        return base
    return max(0.0, base + random.uniform(-jitter, jitter))


def _require_tls(tls_context: ssl.SSLContext | None) -> None:
    """Χωρίς πιστοποιητικό Director δεν γίνεται σύνδεση (όχι σιωπηλό plaintext)."""
    if not isinstance(tls_context, ssl.SSLContext):
        raise ValueError("Απαιτείται TLS: ορίστε το πιστοποιητικό του Manager (--tls-ca)")


def open_connection(host: str, port: int, *,
                    receive_timeout: float = RECEIVE_TIMEOUT_SECONDS,
                    tls_context: ssl.SSLContext | None = None,
                    tls_server_name: str = DEFAULT_SERVER_NAME) -> socket.socket:
    """Συνδέεται στον Director με υποχρεωτικό TLS και όριο αναμονής για κάθε λήψη."""
    _require_tls(tls_context)
    connection = socket.create_connection((host, port), timeout=CONNECT_TIMEOUT_SECONDS)
    try:
        connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        connection = connect_tls(connection, tls_context, tls_server_name)
        connection.settimeout(receive_timeout)
    except OSError:
        connection.close()
        raise
    return connection


def _fingerprint(connection: socket.socket) -> str:
    peer = getattr(connection, "getpeercert", None)   # οι ψεύτικες συνδέσεις των tests
    return manager_key((peer(binary_form=True) if peer else None) or b"")


def _close_quietly(connection: socket.socket) -> None:
    try:
        connection.close()
    except OSError:
        pass


def _verified_connection(candidates, *, port, pin, log, **connect):
    """Δοκιμάζει τους υποψηφίους με TLS· επιστρέφει (σύνδεση, ID) ή σηκώνει σφάλμα.

    Ένας υποψήφιος: απευθείας. Πολλοί: δοκιμάζονται όλοι (έως 8)· όσοι περνούν το TLS
    είναι ο ίδιος Manager αν έχουν το ίδιο πιστοποιητικό (π.χ. δύο κάρτες δικτύου).
    Με διαφορετικά πιστοποιητικά προτιμάται ο γνωστός (pin)· αλλιώς καμία σύνδεση.
    """
    verified: list[tuple[socket.socket, str | None, str]] = []
    for host, target_port, identifier in candidates:
        log(f"Σύνδεση στον Manager {host}:{target_port}...")
        try:
            connection = open_connection(host, target_port, **connect)
        except OSError as exc:   # περιλαμβάνει ssl.SSLError (λάθος πιστοποιητικό)
            if len(candidates) > 1:
                log(f"Ο {host}:{target_port} δεν επαληθεύτηκε ως Manager: {exc}")
                continue
            raise
        verified.append((connection, identifier, f"{host}:{target_port}"))
        if len(candidates) == 1:
            break
    if not verified:
        raise ConnectionError(f"Κανένας από τους {len(candidates)} υποψήφιους Managers "
                              "δεν επαληθεύτηκε με TLS")
    prints = {_fingerprint(connection) for connection, _, _ in verified}
    chosen = verified[0]
    if len(prints) > 1:
        known = [item for item in verified
                 if pin is not None and _fingerprint(item[0]) == pin["fingerprint"]]
        if not known:
            for connection, _, _ in verified:
                _close_quietly(connection)
            raise ValueError("Δύο Managers με διαφορετικό πιστοποιητικό απαντούν έγκυρα ("
                             + ", ".join(where for _, _, where in verified)
                             + "): ορίστε χειροκίνητα --host")
        chosen = known[0]
    for item in verified:
        if item is not chosen:
            _close_quietly(item[0])
    if len(verified) > 1 or len(candidates) > 1:
        log(f"Επαληθεύτηκε ο Manager {chosen[2]} ({len(candidates)} υποψήφιοι)")
    return chosen[0], chosen[1]


#: 5C1: πώς τελείωσε μια προσπάθεια σύνδεσης (για το tray/παράθυρο, client.status).
REJECTED = "rejected"     # ο Manager απέρριψε το πιστοποιητικό του Client (TLS alert)


class NotAdmitted(ConnectionError):
    """Η σύνδεση κόπηκε πριν από το WELCOME, αμέσως μετά το TLS.

    Με TLS 1.3 ο Client τελειώνει τη χειραψία πριν ο Manager ελέγξει το πιστοποιητικό του·
    η απόρριψη φαίνεται στην πρώτη ανάγνωση ως TLS alert **ή** (ανάλογα με τον χρονισμό,
    και στα Windows) ως «connection reset»/κλείσιμο.
    """


def classify_failure(exc: BaseException) -> tuple[str, str]:
    """(είδος, λεπτομέρεια) αποτυχίας σύνδεσης.

    Μη εγκεκριμένο/ανακληθέν πιστοποιητικό Client: ο Manager στέλνει TLS alert
    (π.χ. ``TLSV1_ALERT_UNKNOWN_CA``)· λάθος πιστοποιητικό Manager: έλεγχος στον Client
    (``SSLCertVerificationError``).
    """
    from client import status as st
    if isinstance(exc, ManagerFull):
        return st.FULL, ""
    if isinstance(exc, ProtocolMismatch):
        return st.INCOMPATIBLE, str(exc)
    if isinstance(exc, ssl.SSLCertVerificationError):
        return st.ERROR, "το πιστοποιητικό του Manager δεν είναι το αναμενόμενο"
    if isinstance(exc, NotAdmitted) or (
            isinstance(exc, ssl.SSLError) and "ALERT" in str(exc).upper()):
        return REJECTED, ""
    if isinstance(exc, ValueError) and "Δύο Managers" in str(exc):
        return st.ERROR, str(exc)
    return st.CONNECTING, str(exc)


def run_with_reconnect(
    host: str | None,
    port: int,
    session: Callable[[socket.socket], None],
    *,
    receive_timeout: float = RECEIVE_TIMEOUT_SECONDS,
    reconnect_delay: float = RECONNECT_DELAY_SECONDS,
    reconnect_jitter: float = RECONNECT_JITTER_SECONDS,
    full_delay: float = FULL_RETRY_SECONDS,
    discovery_port: int = DISCOVERY_PORT,
    tls_context: ssl.SSLContext | None = None,
    tls_server_name: str = DEFAULT_SERVER_NAME,
    discovery: Callable[..., object] = discover_candidates,
    pin_file: Path | None = None,
    max_sessions: int | None = None,
    log: Callable[[str], None] = lambda line: print(line, flush=True),
    sleep: Callable[[float], None] = time.sleep,
    on_state: Callable[[str, str], None] | None = None,
    stop: threading.Event | None = None,
) -> None:
    """Τρέχει session(connection) και ξανασυνδέεται όταν η σύνδεση χαθεί.

    Η παλιά σύνδεση κλείνει πάντα πριν από τη νέα προσπάθεια.
    max_sessions υπάρχει μόνο για τα tests (None = για πάντα).
    on_state(είδος, λεπτομέρεια): 5C1, «searching»/«connecting» και το είδος της αποτυχίας
    (``classify_failure``). Μετά από απόρριψη/γεμάτο/ασύμβατο δεν ξαναστέλνεται
    «connecting» σε κάθε προσπάθεια, ώστε το tray να μην αναβοσβήνει.
    stop: 5C1, τερματισμός από το GUI (κλείνει και η τρέχουσα σύνδεση από τον καλούντα).
    """
    def report(kind: str, detail: str = "") -> None:
        if on_state is not None:
            try:
                on_state(kind, detail)
            except Exception:  # noqa: BLE001 — το GUI δεν σταματά τη σύνδεση
                pass

    from client import status as st
    sticky = False
    # Έλεγχος πριν από τον βρόχο: αλλιώς το σφάλμα θα γινόταν ατέρμονη επανασύνδεση.
    _require_tls(tls_context)
    attempts = 0
    pin = load_pin(pin_file)
    preferred_id: str | None = pin["director_id"] if pin else None
    while max_sessions is None or attempts < max_sessions:
        if stop is not None and stop.is_set():
            return
        attempts += 1
        try:
            if not sticky:
                report(st.SEARCHING if host is None else st.CONNECTING)
            if host is None:
                result = discovery(udp_port=discovery_port, preferred_id=preferred_id)
                candidates = [result] if isinstance(result, tuple) else list(result or [])
                if not candidates:
                    log("Δεν εντοπίστηκε Manager στο LAN· επανάληψη ανακάλυψης.")
                    raise ConnectionError("Ο Manager δεν είναι διαθέσιμος")
                for item in candidates:
                    log(f"Discovery: Manager {item[0]}:{item[1]} ({item[2]})")
            else:
                candidates = [(host, port, None)]
            if host is None and not sticky:
                report(st.CONNECTING)
            connection, found_id = _verified_connection(
                candidates, port=port, pin=pin, log=log, receive_timeout=receive_timeout,
                tls_context=tls_context, tls_server_name=tls_server_name)
            with connection:
                # «Κλείδωμα» στον Director μόνο αφού το TLS τον επαλήθευσε· ένα
                # ψεύτικο beacon που απάντησε πρώτο δεν κρατά τον Client μακριά
                # από τον πραγματικό Director. 4.3C1: και μόνιμα, στον δίσκο.
                if host is None and found_id is not None:
                    preferred_id = found_id
                    fingerprint = _fingerprint(connection)
                    try:
                        if save_pin(pin_file, found_id, fingerprint):
                            pin = load_pin(pin_file)
                    except OSError as exc:
                        log(f"[Client] Δεν αποθηκεύτηκε ο Manager: {exc}")
                    if pin is None or pin.get("fingerprint") != fingerprint:
                        pin = {"director_id": found_id, "fingerprint": fingerprint}
                session(connection)
        except ManagerFull as exc:
            delay = _retry_delay(full_delay, reconnect_jitter)
            log(f"Ο Manager έχει συμπληρώσει το όριο υπολογιστών· "
                f"νέα προσπάθεια σε {delay:.0f}s.")
            kind, detail = classify_failure(exc)
        except socket.timeout as exc:
            delay = _retry_delay(reconnect_delay, reconnect_jitter)
            log(f"Δεν ήρθε έγκυρο μήνυμα από τον Manager για {receive_timeout:g}s· "
                f"η σύνδεση θεωρείται χαμένη. Νέα προσπάθεια σε {delay:.1f}s.")
            kind, detail = st.CONNECTING, str(exc)
        except (OSError, EOFError, ValueError) as exc:
            delay = _retry_delay(reconnect_delay, reconnect_jitter)
            log(f"Η σύνδεση διακόπηκε: {exc}. Νέα προσπάθεια σε {delay:.1f}s.")
            kind, detail = classify_failure(exc)
        else:
            delay = _retry_delay(reconnect_delay, reconnect_jitter)
            kind, detail = st.CONNECTING, ""
        sticky = kind not in (st.CONNECTING, st.SEARCHING)
        report(kind, detail)
        if stop is not None and stop.is_set():
            return
        if max_sessions is None or attempts < max_sessions:
            if stop is not None and sleep is time.sleep:
                stop.wait(delay)
            else:
                sleep(delay)


def _first_error(errors: list[Exception]) -> Exception:
    """Από τις αποτυχίες σε κάθε υποψήφιο Manager, η πιο χρήσιμη για τον χρήστη."""
    for kind in (WrongCodeError, BusyError):
        for error in errors:
            if isinstance(error, kind):
                return error
    if not errors:
        return ConnectionError("Δεν βρέθηκε Manager για εγγραφή")
    return ConnectionError("; ".join(str(error) or type(error).__name__ for error in errors))


def build_parser() -> argparse.ArgumentParser:
    # Φάση 5A: ο φάκελος δεδομένων αλλάζει με SCH_INTERCOM_DATA (εγκαταστάτης, δοκιμές).
    data = data_dir()
    parser = argparse.ArgumentParser(description="School Intercom — Classroom Client (πρωτότυπο)")
    parser.add_argument("--host", default=None,
                        help="Προαιρετική IP Manager (παρακάμπτει το UDP discovery)")
    parser.add_argument("--discovery-port", type=int, default=DISCOVERY_PORT,
                        help="UDP θύρα Discovery (default 50556)")
    parser.add_argument("--room", default=None, help="Αίθουσα, π.χ. C2627-Γ1 (αποθηκεύεται)")
    parser.add_argument("--identity-file", type=Path,
                        default=data / "client.json",
                        help="Τοπικό αρχείο σταθερής ταυτότητας")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--tls-ca", type=Path, default=data / MANAGER_CERT,
                        help="Έμπιστο πιστοποιητικό/CA Manager (PEM)· προεπιλογή "
                             "manager-ca.pem στον φάκελο δεδομένων")
    parser.add_argument("--client-credentials-dir", type=Path,
                        default=data / "credentials",
                        help="Φάκελος κρυπτογραφημένου κλειδιού Client")
    parser.add_argument("--new-client-key", action="store_true",
                        help="Δημιουργία νέου κλειδιού για τον ίδιο UUID (μετά από ανάκληση)· "
                             "απαιτεί νέα έγκριση από τον Manager")
    parser.add_argument("--new-identity", action="store_true",
                        help="Νέα ταυτότητα (νέο UUID και κλειδί) και νέα αίτηση εγγραφής, "
                             "π.χ. μετά από αντιγραφή δίσκου· τα παλιά αρχεία μετακινούνται "
                             "σε φάκελο previous-identity-<ημερομηνία>")
    parser.add_argument("--install-code", default=None, metavar="ΚΩΔΙΚΟΣ",
                        help="Εγγραφή με τον κωδικό εγκατάστασης του Manager (π.χ. "
                             "K7QF-M2XP-9ARD) και αυτόματη έγκριση, χωρίς εκκίνηση ήχου· "
                             "ο κωδικός δεν αποθηκεύεται")
    parser.add_argument("--enrollment-port", type=int, default=ENROLL_PORT,
                        help="Ξεχωριστή θύρα εγγραφής Manager")
    parser.add_argument("--computer-name", default=None,
                        help="Προτεινόμενο όνομα υπολογιστή στην εγγραφή")
    parser.add_argument("--request-change", action="store_true",
                        help="Αίτημα αλλαγής αίθουσας/ονόματος (με --room και "
                             "--computer-name)· το στέλνει ο Client που τρέχει, χωρίς κωδικό "
                             "αν είναι ήδη εγκεκριμένος")
    parser.add_argument("--client-hints-file", type=Path,
                        default=data / "client-hints.json",
                        help="Τελευταία στοιχεία που όρισε ο Manager")
    parser.add_argument("--registry-seen-file", type=Path,
                        default=data / "registry-seen.json",
                        help="Μεγαλύτερη έκδοση μητρώου που έχει δει ο Client ανά Manager")
    parser.add_argument("--tls-server-name", default=DEFAULT_SERVER_NAME,
                        help="DNS όνομα στο SAN του πιστοποιητικού Manager")
    parser.add_argument("--device", type=int, default=None, help="Αριθμός συσκευής εξόδου PortAudio")
    parser.add_argument(
        "--buffer-ms", type=int, default=DEFAULT_BUFFER_MS,
        help=f"Στόχος καθυστέρησης ουράς σε ms (default {DEFAULT_BUFFER_MS})",
    )
    parser.add_argument(
        "--max-buffer-ms", type=int, default=DEFAULT_MAX_BUFFER_MS,
        help=("Μέγιστο κράτημα ριπών μετά από κόλλημα δικτύου· η καθυστέρηση επιστρέφει "
              f"στο --buffer-ms στις παύσεις (default {DEFAULT_MAX_BUFFER_MS}, 0 = όχι)"),
    )
    parser.add_argument(
        "--latency", type=parse_latency, default=DEFAULT_LATENCY,
        help=f"Καθυστέρηση κάρτας ήχου: low, high ή δευτερόλεπτα. Default {DEFAULT_LATENCY}",
    )
    parser.add_argument(
        "--fade-ms", type=int, default=DEFAULT_FADE_MS,
        help=f"Fade-in/fade-out στην αρχή/τέλος ανακοίνωσης σε ms, 0 = χωρίς (default {DEFAULT_FADE_MS})",
    )
    parser.add_argument(
        "--resume-fade-ms", type=int, default=DEFAULT_RESUME_FADE_MS,
        help=f"Fade-in μετά από κενό δικτύου σε ms (default {DEFAULT_RESUME_FADE_MS})",
    )
    # Η ένταση ανακοινώσεων ορίζεται ΜΟΝΟ στον Manager (Ρυθμίσεις → Ήχοι, απόφαση χρήστη
    # 07/12/2026) και οι άλλες εφαρμογές σιγούν πάντα. Μόνο για τις αυτόματες δοκιμές:
    # σταθερή ένταση που δεν αλλάζει ο Manager· με αυτήν η σίγαση μόνο με --mute-others.
    parser.add_argument("--announcement-volume", type=int, default=None,
                        help=argparse.SUPPRESS)
    parser.add_argument("--mute-others", action="store_true", help=argparse.SUPPRESS)
    # Μόνο για αυτόματες δοκιμές: αρχείο ανάκαμψης έντασης εκτός της κανονικής εγκατάστασης.
    parser.add_argument("--volume-recovery-file", type=Path, default=None,
                        help=argparse.SUPPRESS)
    # Μόνο για αυτόματες δοκιμές: «Ναι» στην επιβεβαίωση ακρόασης μετά από τόσα s, χωρίς GUI.
    parser.add_argument("--test-confirm-answer", type=float, default=None,
                        help=argparse.SUPPRESS)
    parser.add_argument("--update-port", type=int, default=UPDATE_PORT,
                        help=argparse.SUPPRESS)
    # Μόνο για τις αυτόματες δοκιμές 5B2: κλειδί υπογραφής δοκιμής αντί του ενσωματωμένου.
    parser.add_argument("--update-trusted-key", action="append", default=None,
                        help=argparse.SUPPRESS)
    parser.add_argument("--update-retry-seconds", type=float, default=None,
                        help=argparse.SUPPRESS)
    # Μόνο για τις αυτόματες δοκιμές 4.4: γεγονότα λήψης/αναπαραγωγής σε αρχείο JSONL.
    parser.add_argument("--test-report", type=Path, default=None, help=argparse.SUPPRESS)
    # #125, μόνο για τις πραγματικές δοκιμές: όριο % CPU του ελέγχου γραφικών (αντί για 25%),
    # καθυστέρηση του πρώτου ελέγχου και Client χωρίς έλεγχο γραφικών.
    parser.add_argument("--test-cpu-limit", type=float, default=None, help=argparse.SUPPRESS)
    parser.add_argument("--test-graphics-delay", type=float, default=None,
                        help=argparse.SUPPRESS)
    parser.add_argument("--test-no-graphics-check", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--test-no-gl", action="store_true", help=argparse.SUPPRESS)
    # Α3, μόνο για την πραγματική δοκιμή: ανακοίνωση χωρίς παράθυρο (βάση για την CPU).
    parser.add_argument("--test-no-popup", action="store_true", help=argparse.SUPPRESS)
    # 5C1: εικονίδιο tray και παράθυρο· χωρίς γραφικό περιβάλλον ή με --no-tray όπως πριν.
    parser.add_argument("--no-tray", action="store_true",
                        help="Χωρίς εικονίδιο tray και παράθυρο (μόνο κονσόλα)")
    # Μόνο για το live test 5C1: τι δείχνουν tray/παράθυρο, σε JSON σε κάθε αλλαγή.
    parser.add_argument("--status-dump", type=Path, default=None, help=argparse.SUPPRESS)
    parser.add_argument("--show-window", action="store_true", help=argparse.SUPPRESS)
    # Μόνο για live tests: ό,τι γραφτεί σε αυτό το αρχείο μπαίνει στα κουτιά της κάρτας
    # «Επανεγγραφή»/«Εγγραφή» σαν να το πληκτρολόγησε ο χρήστης (Δ).
    parser.add_argument("--test-code-file", type=Path, default=None, help=argparse.SUPPRESS)
    # 5C3: δευτερόλεπτα αναμονής ονόματος κλώνου πριν από την αυτόματη αποστολή (δοκιμές).
    parser.add_argument("--clone-name-seconds", type=float, default=st.CLONE_NAME_SECONDS,
                        help=argparse.SUPPRESS)
    return parser


def make_popup_parts(data_folder: Path, status: st.ClientStatus, *,
                     cpu_limit: float | None = None, no_gl: bool = False,
                     no_window: bool = False, graphics_check: bool = True,
                     graphics_delay: float | None = None) -> dict:
    """Α3: δείγματα που παίζουν, «παίζει ακόμη» και ρύθμιση animation (χωρίς Qt)."""
    try:
        from client import popup
    except ImportError as exc:    # παλιό περιβάλλον χωρίς numpy: χωρίς παράθυρο ανακοίνωσης
        print(f"[Client] Χωρίς παράθυρο ανακοίνωσης (λείπει το numpy: {exc})", flush=True)
        return {"taps": None, "presence": None, "choice": None}
    try:
        settings = load_settings(data_folder)
    except ValueError:
        settings = {}

    def save(**fields) -> None:
        save_settings(data_folder, **fields)

    choice = popup.AnimationChoice(settings, save=save)
    status.update(animation=choice.snapshot())
    parts = {"taps": popup.Taps(), "presence": popup.Presence(), "choice": choice}
    # #125: έλεγχος γραφικών σε ξεχωριστή διεργασία (πρώτη εκκίνηση και «Επανέλεγχος»).
    if graphics_check:
        from client.graphics_check import FIRST_DELAY, GraphicsCheck
        parts["graphics"] = GraphicsCheck(choice, limit=cpu_limit)
        parts["graphics_delay"] = FIRST_DELAY if graphics_delay is None else graphics_delay
    if no_gl:
        parts["gl"] = lambda: None      # μόνο δοκιμές: σαν υπολογιστής χωρίς OpenGL
    if no_window:
        parts["no_window"] = True       # μόνο δοκιμές: ο ήχος/η ανάλυση τρέχουν, χωρίς παράθυρο
    return parts


def apply_local_settings(args, settings: dict) -> None:
    """Φάση 5A: --host/--device από τις ρυθμίσεις της γραμμής εντολών, αν δεν δόθηκαν."""
    if args.host is None and settings.get("director_host"):
        args.host = settings["director_host"]
    if args.device is None and settings.get("device") is not None:
        args.device = settings["device"]


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    try:
        apply_local_settings(args, load_settings(args.identity_file.parent))
    except ValueError as exc:
        print(f"[Client] Αγνοούνται οι τοπικές ρυθμίσεις: {exc}", flush=True)
    if args.install_code is not None:
        from shared.install_code import InstallCodeError, normalize
        try:
            normalize(args.install_code)
        except InstallCodeError as exc:
            parser.error(str(exc))
    elif not args.tls_ca.exists():
        # Δ: χωρίς πιστοποιητικό ο Client περιμένει τον κωδικό εγκατάστασης (κάρτα «Εγγραφή»).
        print(f"[Client] Δεν υπάρχει ακόμη πιστοποιητικό Manager ({args.tls_ca}). Γράψτε τον "
              "κωδικό εγκατάστασης στο παράθυρο ή τρέξτε --install-code.", flush=True)
    if args.mute_others and args.announcement_volume is None:
        parser.error("--mute-others απαιτεί --announcement-volume")
    if args.announcement_volume is not None and not 0 <= args.announcement_volume <= 100:
        parser.error("--announcement-volume: επιτρέπεται τιμή 0–100")
    if args.announcement_volume is not None and args.device is not None:
        parser.error("--announcement-volume δεν συνδυάζεται ακόμη με --device")
    if args.new_identity and args.new_client_key:
        parser.error("--new-identity φτιάχνει ήδη νέο κλειδί· όχι μαζί με --new-client-key")

    # 4.3C1: κλωνοποιημένος υπολογιστής ή ρητή νέα ταυτότητα. Τα παλιά αρχεία
    # μετακινούνται (όχι διαγραφή) και ακολουθεί νέα αίτηση εγγραφής.
    pin_file = args.identity_file.with_name("manager-pin.json")
    data_folder = args.identity_file.parent
    change_file = args.identity_file.with_name(cr.CLIENT_FILE)
    reset_label, old_room = None, previous_room(args.identity_file)
    if args.new_identity:
        reset_label = PREVIOUS
    else:
        try:
            reason = check_clone(args.identity_file, args.client_credentials_dir)
        except OSError as exc:
            print(f"[Client] Δεν ελέγχθηκε αν ο υπολογιστής είναι αντίγραφος: {exc}", flush=True)
            reason = None
        if reason is not None:
            reset_label = CLONED
            print(f"[Client] Αυτός ο υπολογιστής μοιάζει αντίγραφο άλλου ({reason}). "
                  "Η ταυτότητα του άλλου υπολογιστή δεν χρησιμοποιείται.", flush=True)

    #: Η τρέχουσα ταυτότητα· 5C2: αλλάζει χωρίς επανεκκίνηση με «Αλλαγή…» μετά από ανάκληση.
    ident: dict = {}
    #: 5C3: κλώνος· η παλιά (αντιγραμμένη) ταυτότητα συστήνει μία φορά τη νέα.
    clone_sponsor = (old_identity(args.identity_file, args.client_credentials_dir,
                                  args.client_hints_file, SPONSOR_CLONE)
                     if reset_label == CLONED else None)

    def activate(label: str | None, room_override: str | None, *, new_key: bool = False,
                 extra: tuple[Path, ...] = ()) -> None:
        if label is not None:
            folder = archive_identity([args.identity_file, args.client_credentials_dir,
                                       args.client_hints_file, *extra], label)
            print("[Client] Δημιουργείται νέα ταυτότητα· χρειάζεται νέα έγκριση στον Manager."
                  + (f" Τα παλιά αρχεία: {folder}" if folder else ""), flush=True)
        client_id, room = load_identity(args.identity_file, room_override=room_override)
        if new_key:
            certfile, keyfile, password = replace_device_identity(args.client_credentials_dir,
                                                                  client_id)
            print("Δημιουργήθηκε νέο κλειδί Client· το παλιό διαγράφηκε.", flush=True)
        else:
            certfile, keyfile, password = create_device_identity(args.client_credentials_dir,
                                                                 client_id)
        try:
            remember_machine(args.client_credentials_dir)
        except OSError as exc:
            print(f"[Client] Δεν σημειώθηκε το αποτύπωμα του υπολογιστή: {exc}", flush=True)
        ident.update(client_id=client_id, room=room, certfile=certfile, keyfile=keyfile,
                     password=password)
        refresh_context()

    def refresh_context() -> None:
        """mTLS context με το πιστοποιητικό του Manager· None πριν από την πρώτη εγγραφή."""
        ident["context"] = (client_context(args.tls_ca, certfile=ident["certfile"],
                                           keyfile=ident["keyfile"], password=ident["password"])
                            if args.tls_ca.exists() else None)

    # Με --request-change η --room είναι η ζητούμενη, όχι η αίθουσα της ταυτότητας.
    room_override = None if args.request_change else args.room
    activate(reset_label, room_override or (old_room if reset_label is not None else None),
             new_key=args.new_client_key)
    client_id = ident["client_id"]

    if args.request_change:
        if not args.room or not args.computer_name:
            parser.error("--request-change χρειάζεται --room και --computer-name")
        try:
            ChangeController.write_inbox(data_folder, client_id, args.room, args.computer_name)
        except (OSError, ValueError) as exc:
            parser.exit(2, f"Το αίτημα αλλαγής δεν καταχωρήθηκε: {exc}\n")
        print(f"Αίτημα αλλαγής σε {args.room} · {args.computer_name}: το στέλνει ο Client "
              "στον Manager (αν δεν τρέχει, στην επόμενη εκκίνηση).", flush=True)
        return

    # 5C1: κατάσταση για tray/παράθυρο (υπάρχει και χωρίς GUI· κοστίζει ελάχιστα).
    hints = load_hints(args.client_hints_file)
    try:
        ui_scale = load_settings(data_folder)["ui_scale"]
    except ValueError:
        ui_scale = None
    from shared.ui.theme import default_ui_scale
    # Ένταση ανακοινώσεων από τον Manager (τελευταία γνωστή, 95% πριν μάθει κάποια)· οι άλλες
    # εφαρμογές σιγούν πάντα. Το κρυφό --announcement-volume (δοκιμές) την κρατά σταθερή.
    from shared.announcement_volume import CLIENT_FILE, ClientVolume
    volume_setting = ClientVolume(data_folder / CLIENT_FILE, fixed=args.announcement_volume)
    mute_others = args.mute_others if args.announcement_volume is not None else True
    # Αλλαγή έντασης μόνο στα Windows (ή ρητά για δοκιμή)· αλλού καμία αλλαγή.
    apply_volume = sys.platform == "win32" or args.announcement_volume is not None
    status = st.ClientStatus(
        room=hints.get("room") or ident["room"], name=hints.get("name"),
        client_id=client_id, volume=volume_setting.value if apply_volume else None,
        mute_others=mute_others and apply_volume,
        approved_before=args.registry_seen_file.exists(),
        scale=ui_scale or default_ui_scale())
    changes = ChangeController(change_file, client_id, status=status)

    def enrollment_hosts() -> list[str]:
        if args.host:
            return [args.host]
        # 4.3C1: κάθε υποψήφιος ελέγχεται με TLS (σύσταση) ή με την απόδειξη του κωδικού.
        hosts = list(dict.fromkeys(item[0] for item in discover_candidates(
            udp_port=args.discovery_port,
            preferred_id=(load_pin(pin_file) or {}).get("director_id"))))
        if not hosts:
            raise ConnectionError("Δεν βρέθηκε Manager για εγγραφή. Δώστε --host.")
        return hosts

    def keep_manager_cert(cert_pem: str) -> None:
        """Μετά από σωστό κωδικό: το πιστοποιητικό του Manager που απέδειξε ότι τον ξέρει."""
        old = args.tls_ca.read_text(encoding="ascii") if args.tls_ca.exists() else None
        if old != cert_pem:
            args.tls_ca.parent.mkdir(parents=True, exist_ok=True)
            temporary = args.tls_ca.with_name(args.tls_ca.name + ".tmp")
            temporary.write_text(cert_pem, encoding="ascii")
            os.replace(temporary, args.tls_ca)
            # Άλλος Manager από πριν: η παλιά προτίμηση discovery δεν ισχύει πια.
            pin_file.unlink(missing_ok=True)
        refresh_context()

    def enroll(proposed_room: str | None = None, computer_name: str | None = None, *,
               sponsor: dict | None = None, code: str | None = None) -> dict:
        """Εγγραφή με κωδικό εγκατάστασης ή με σύσταση (κλώνος / «Νέα ταυτότητα»).

        Και οι δύο εγκρίνονται αμέσως από τον Manager. ``WrongCodeError`` αν κανένας
        Manager δεν δέχτηκε τον κωδικό· ο κωδικός δεν γράφεται πουθενά.
        """
        hints = load_hints(args.client_hints_file)
        proposed_room = proposed_room or args.room or hints.get("room") or ident["room"]
        computer_name = (computer_name or args.computer_name or hints.get("name")
                         or socket.gethostname()[:64])
        request = make_request(ident["client_id"], proposed_room, computer_name,
                               ident["certfile"].read_bytes(), ident["keyfile"].read_bytes(),
                               ident["password"])
        if sponsor is not None:
            request = make_sponsor(request, sponsor["kind"], sponsor["origin"],
                                   sponsor.get("token", ""), sponsor["key"], sponsor["password"])
        errors: list[Exception] = []
        result = None
        for enrollment_host in enrollment_hosts():
            try:
                if sponsor is not None:
                    result = enroll_sponsored(enrollment_host, args.enrollment_port, args.tls_ca,
                                              request, server_name=args.tls_server_name)
                else:
                    result = enroll_with_code(enrollment_host, args.enrollment_port, code,
                                              request, server_name=args.tls_server_name)
                    keep_manager_cert(result["cert_pem"])
                break
            except (OSError, EOFError, ValueError) as exc:
                errors.append(exc)
        if result is None:
            raise _first_error(errors)
        save_hints(args.client_hints_file, result["room"], result["name"])
        status.update(room=result["room"], name=result["name"])
        how = {SPONSOR_CLONE: "κλώνος", SPONSOR_RESET: "νέα ταυτότητα"}.get(
            (sponsor or {}).get("kind"), "κωδικός εγκατάστασης")
        print(f"Αίθουσα: {result['room']} | Υπολογιστής: {result['name']} | "
              f"Εγκρίθηκε αυτόματα ({how})", flush=True)
        return result

    if args.install_code is not None:
        try:
            enroll(code=args.install_code)
        except WrongCodeError as exc:
            parser.exit(3, f"{exc}\n")
        except (OSError, EOFError, ValueError) as exc:
            parser.exit(2, f"Η εγγραφή δεν έγινε: {exc}\n")
        print("Ο υπολογιστής εγκρίθηκε. Ο Client συνδέεται μόνος του στην επόμενη εκκίνηση.",
              flush=True)
        return
    # 5C3: κλώνος με γραφικό περιβάλλον· πρώτα όνομα στο παράθυρο (ή αυτόματα στη λήξη).
    gui = (not args.no_tray and st.tray_supported()
           and importlib.util.find_spec("PySide6") is not None)
    # Α3: παράθυρο ανακοίνωσης μόνο με γραφικό περιβάλλον (και numpy).
    popup_parts = make_popup_parts(data_folder, status, cpu_limit=args.test_cpu_limit,
                                   no_gl=args.test_no_gl, no_window=args.test_no_popup,
                                   graphics_check=not args.test_no_graphics_check,
                                   graphics_delay=args.test_graphics_delay) \
        if gui else \
        {"taps": None, "presence": None, "choice": None}
    naming: dict = {"wait": False, "event": threading.Event(), "values": None}
    if reset_label == CLONED and clone_sponsor is not None and gui and \
            args.clone_name_seconds > 0:
        naming["wait"] = True
        default_room = args.room or clone_sponsor.get("room") or ident["room"]
        default_name = (args.computer_name or socket.gethostname())[:64]
        status.update(room=None, name=None, naming={
            "origin_room": clone_sponsor.get("room") or "",
            "origin_name": clone_sponsor.get("name") or "",
            "room": default_room, "name": default_name,
            "deadline": time.time() + args.clone_name_seconds})
        status.set_state(st.NAMING)
        print(f"[Client] Αναμονή ονόματος στο παράθυρο· αυτόματη αποστολή σε "
              f"{args.clone_name_seconds:g} s ({default_room} · {default_name}).", flush=True)
    elif reset_label == CLONED and clone_sponsor is not None:
        try:
            enroll(sponsor=clone_sponsor)
        except (OSError, EOFError, ValueError) as exc:
            print(f"[Client] Η εγγραφή του κλώνου δεν έγινε: {exc}. Χρειάζεται ο κωδικός "
                  "εγκατάστασης (παράθυρο ή --install-code).", flush=True)
    elif reset_label is not None:
        print("[Client] Νέα ταυτότητα· για την έγκριση χρειάζεται ο κωδικός εγκατάστασης "
              "(παράθυρο ή --new-identity --install-code).", flush=True)
    print(f"Client ID: {client_id} | Αίθουσα: {ident['room']}", flush=True)

    # 5B2: ενημερώσεις μόνο σε εγκατεστημένο Client (current.json του εγκαταστάτη).
    history = st.History(args.identity_file.with_name(st.HISTORY_FILE)).load()
    # Επιβεβαίωση ακρόασης: ερώτηση του Manager → παράθυρο «Ναι» → απάντηση (client.confirm).
    from client.confirm import ConfirmState
    confirm_state = ConfirmState(status, history, auto_answer=args.test_confirm_answer)
    from client.account import AccountState
    account_state = AccountState()

    #: Α4: κείμενο που ήρθε πριν από τον ήχο έναρξης· ανήκει στην επόμενη ανακοίνωση.
    pending_text: dict = {"value": None, "at": 0.0}

    def on_text(data: dict) -> None:
        pending_text.update(value=data, at=time.monotonic())
        if test_report is not None:
            test_report.event("text", id=data["id"], mode=data["mode"], chars=len(data["text"]))

    def on_announcement(active: bool) -> None:
        if popup_parts["presence"] is not None:
            popup_parts["presence"].set_active(active)
        if active:
            text = pending_text["value"]
            # Παλιό κείμενο (π.χ. ανακοίνωση που ακυρώθηκε) δεν μεταφέρεται σε επόμενη.
            if text is not None and time.monotonic() - pending_text["at"] > 30:
                text = None
            pending_text["value"] = None
            history.begin(st.KIND_LIVE, text=(text or {}).get("text", ""))
            status.update(live_since=time.time(), live_text=text)
        else:
            history.end()
            status.update(live_since=None)

    announcement = AnnouncementState(on_change=on_announcement)
    players: dict = {"scenario": None}
    # Σενάρια: όσο τρέχει σενάριο, ούτε ενημερώσεις ούτε λήψεις (όπως στις ανακοινώσεις).
    busy_state = BusyState(announcement, lambda: players["scenario"] is not None
                           and players["scenario"].busy)
    # #125: ο έλεγχος γραφικών σταματά αμέσως σε ανακοίνωση ή σενάριο.
    if popup_parts.get("graphics") is not None:
        popup_parts["graphics"].busy = lambda: busy_state.active
    layout = Layout()
    try:
        installed = layout.current_version()
    except ValueError as exc:
        installed = None
        print(f"[Ενημέρωση] Αγνοείται το {layout.current_file}: {exc}", flush=True)
    worker: dict = {"updater": None}

    def start_updater() -> None:
        if installed is None or ident["context"] is None:
            return
        worker["updater"] = Updater(layout, ident["client_id"], ident["context"],
                                    server_name=args.tls_server_name, port=args.update_port,
                                    trusted_keys=args.update_trusted_key,
                                    announcement=busy_state,
                                    on_state=status.set_update,
                                    **({} if args.update_retry_seconds is None
                                       else {"error_retry": args.update_retry_seconds})).start()

    def trigger_update(manager_host: str | None) -> None:
        if worker["updater"] is not None:
            worker["updater"].trigger(manager_host)

    if installed is not None:
        start_updater()
        print(f"[Ενημέρωση] Εγκατεστημένη έκδοση {installed}", flush=True)
    else:
        status.set_update("none")
    running = os.environ.get(VERSION_ENV)
    status.update(version=running or installed or APP_VERSION)

    trial = {"version": os.environ.get(TRIAL_ENV), "sent": False}

    def confirm_trial(manager_host: str | None) -> None:
        """5B2b: νέα έκδοση σε δοκιμή· αποδεκτό WELCOME = «ΟΚ» στον supervisor (commit).

        Μετά το commit νέος έλεγχος, ώστε ο Manager να μάθει αμέσως «installed»: ο
        έλεγχος της σύνδεσης έτρεξε παράλληλα, πριν γραφτεί το αποτέλεσμα.
        """
        if not trial["version"] or trial["sent"]:
            return
        trial["sent"] = True

        def send():
            for attempt in range(5):
                try:
                    answer = send_command(layout, "trial-ok", version=trial["version"])
                    print(f"[Ενημέρωση] Η έκδοση {trial['version']} συνδέθηκε· "
                          + ("επιβεβαιώθηκε." if answer.get("ok")
                             else f"ο supervisor: {answer.get('error')}"), flush=True)
                    if answer.get("ok") and worker["updater"] is not None:
                        result = layout.home / RESULT_FILE
                        deadline = time.monotonic() + 15
                        while not result.exists() and time.monotonic() < deadline:
                            time.sleep(0.25)
                        trigger_update(manager_host)
                    return
                except OSError as exc:
                    error = exc
                    time.sleep(1 + attempt)
            print(f"[Ενημέρωση] Δεν επιβεβαιώθηκε η δοκιμή: {error}", flush=True)
        threading.Thread(target=send, daemon=True, name="trial-ok").start()

    current: dict = {"connection": None}
    # Α1: ήχοι ανακοινώσεων από τον Manager (και χωρίς εγκατάσταση, π.χ. σε δοκιμές).
    sound_sync = SoundSync(SoundCache(args.identity_file.with_name(SOUNDS_FOLDER)),
                           lambda: ident["client_id"], lambda: ident["context"],
                           server_name=args.tls_server_name, port=args.update_port,
                           announcement=busy_state).start()
    # Σενάρια: κατάλογος της αίθουσας και αρχεία από τον Manager (θύρα 50560).
    from client.scenario_media import FOLDER as SCENARIOS_FOLDER, ScenarioCache, ScenarioSync
    scenario_sync = ScenarioSync(
        ScenarioCache(args.identity_file.with_name(SCENARIOS_FOLDER), sound_sync.cache),
        lambda: ident["client_id"], lambda: ident["context"],
        server_name=args.tls_server_name, port=args.update_port,
        busy=lambda: busy_state.active).start()
    # Σενάρια: αναπαραγωγή (ζει όσο ο Client· συνεχίζει τοπικά αν χαθεί η σύνδεση).
    from shared.scenario_player import ScenarioPlayer
    from shared.mixer import Mixer, SpectrumTap
    spectrum_tap = SpectrumTap()
    scenario_player = ScenarioPlayer(
        scenario_sync.cache, Mixer(device=args.device, tap=spectrum_tap),
        announcement=announcement, report=None,
        end_sound=lambda: sound_sync.cache.file_for_role("end"))
    players["scenario"] = scenario_player
    # Μικρότερα αντίγραφα κινούμενων εικόνων (docs/scenarios.md §3.5): στο παρασκήνιο, όχι
    # όσο παίζει ανακοίνωση ή σενάριο. Ξεκινά όταν το GUI δώσει το μέγεθος της σκηνής.
    from client.anim_derive import Deriver
    deriver = Deriver(scenario_sync.cache, busy=lambda: busy_state.active).start()
    scenario_sync.on_change = deriver.trigger

    def on_settings(info: dict) -> None:
        name = info["name"] or socket.gethostname()[:64]
        save_hints(args.client_hints_file, info["room"], name)
        if info["room"] != ident["room"]:
            try:
                update_identity_room(args.identity_file, info["room"])
                ident["room"] = info["room"]
            except (OSError, ValueError) as exc:
                print(f"[Client] Δεν αποθηκεύτηκε η αίθουσα του Manager: {exc}", flush=True)
        changes.set_current(info["room"], name)
        status.update(room=info["room"], name=name)

    def on_output(output) -> None:
        import sounddevice as sd
        status.update(device=str(sd.query_devices(output.device)["name"]))

    def on_state(kind: str, detail: str) -> None:
        if kind != REJECTED:
            status.set_state(kind, detail)
            return
        # Ο Manager απέρριψε το πιστοποιητικό: ανάκληση ή χωρίς εγγραφή (κωδικός).
        if status.snapshot()["approved_before"]:
            status.set_state(st.REVOKED)
        else:
            status.set_state(st.UNAPPROVED)

    def session(connection: socket.socket) -> None:
        # 4.2D3: αναφορά «έχω δει vN» στον Manager που πέρασε τον έλεγχο TLS.
        key = manager_key(connection.getpeercert(binary_form=True) or b"")
        seen = load_seen(args.registry_seen_file, key)
        manager_host = peer_host(connection)
        try:
            send_hello(connection, ident["client_id"], ident["room"], seen=seen,
                       host=socket.gethostname())
            welcome = receive_welcome(connection)
        except ProtocolMismatch:
            # Ασύμβατο πρωτόκολλο ήχου: η ενημέρωση είναι ο τρόπος να ξανασυνδεθεί.
            trigger_update(manager_host)
            raise
        except ManagerFull:
            raise
        except (ConnectionError, EOFError, ssl.SSLError) as exc:
            raise NotAdmitted(str(exc) or type(exc).__name__) from exc
        status.update(manager=manager_host, fingerprint=key, approved_before=True)
        status.set_state(st.CONNECTED)
        confirm_trial(manager_host)
        trigger_update(manager_host)   # σε κάθε σύνδεση και επανασύνδεση
        if welcome is not None:
            if seen is not None and (seen["rv"] > welcome["rv"] or (
                    seen["rv"] == welcome["rv"] and seen["hash"] != welcome["hash"])):
                kind = "διαφορετικό μητρώο " if seen["rv"] == welcome["rv"] else ""
                print(f"[Client] Ο Manager έχει μητρώο v{welcome['rv']}· "
                      f"έχω δει {kind}v{seen['rv']} (αναφέρθηκε στον Manager).", flush=True)
            try:
                if record_seen(args.registry_seen_file, key, welcome):
                    print(f"[Client] Μητρώο Manager v{welcome['rv']}", flush=True)
            except OSError as exc:
                print(f"[Client] Δεν αποθηκεύτηκε η έκδοση μητρώου: {exc}", flush=True)
        if test_report is not None:
            test_report.event("connected")
        current["connection"] = connection
        heartbeat_stop = threading.Event()
        # 5C2: τα αιτήματα αλλαγής φεύγουν από το ίδιο νήμα με τα heartbeat.
        outbox: queue.Queue = queue.Queue()
        changes.connected(outbox)

        def send_answer(frame: bytes) -> bool:
            outbox.put(frame)
            if test_report is not None:
                test_report.event("confirm_answer")
            return True
        confirm_state.send = send_answer
        account_state.begin_connection(lambda frame: (outbox.put(frame) or True))
        sender = threading.Thread(target=heartbeat_sender, args=(connection, heartbeat_stop),
                                  kwargs={"outbox": outbox},
                                  name="client-heartbeat", daemon=True)
        sender.start()
        try:
            play_stream(connection, device=args.device,
                        buffer_ms=args.buffer_ms, max_buffer_ms=args.max_buffer_ms,
                        latency=args.latency,
                        fade_ms=args.fade_ms, resume_fade_ms=args.resume_fade_ms,
                        announcement_volume=volume_setting.value if apply_volume else None,
                        mute_others=mute_others,
                        volume_setting=volume_setting,
                        volume_changed=lambda level: status.update(
                            volume=level if apply_volume else None),
                        recovery_path=args.volume_recovery_file,
                        settings_callback=on_settings,
                        on_output=on_output,
                        test_report=test_report, announcement=announcement,
                        update_check=lambda: trigger_update(manager_host),
                        change_status=changes.on_status,
                        new_identity=lambda data: on_new_identity(data),
                        sounds=lambda manifest: sound_sync.trigger(manager_host, manifest),
                        sound_cache=sound_sync.cache,
                        taps=popup_parts["taps"], presence=popup_parts["presence"],
                        text=on_text,
                        scenarios=lambda rev: scenario_sync.trigger(manager_host, rev),
                        scenario=scenario_player, confirm=confirm_state.message, account=account_state.message)
        finally:
            confirm_state.send = None
            account_state.disconnect()
            changes.disconnected()
            current["connection"] = None
            announcement.set(False)
            if test_report is not None:
                test_report.event("lost")
            heartbeat_stop.set()
            sender.join(timeout=1)

    test_report = None
    if args.test_report is not None:
        from shared.test_report import TestReport
        test_report = TestReport(args.test_report)
        scenario_player.report = test_report
    stop = threading.Event()
    epoch = threading.Event()        # τέλος του τρέχοντος βρόχου σύνδεσης (stop ή νέα ταυτότητα)
    reenroll: dict = {"target": None, "code": None}

    def close_connection() -> None:
        connection = current["connection"]
        if connection is not None:
            try:
                connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def new_enrollment(room_value: str, name_value: str, token: str) -> None:
        """5C3: «Νέα ταυτότητα» του Manager· η παλιά ταυτότητα συστήνει τη νέα και ο
        Manager την εγκρίνει αυτόματα."""
        sponsor = None
        snap = status.snapshot()
        try:
            sponsor = {"kind": SPONSOR_RESET, "origin": ident["client_id"],
                       "token": token, "key": ident["keyfile"].read_bytes(),
                       "password": ident["password"], "room": snap.get("room") or "",
                       "name": snap.get("name") or ""}
        except OSError as exc:
            print(f"[Client] Δεν διαβάστηκε η παλιά ταυτότητα: {exc}", flush=True)
        rotate(room_value, name_value)
        if sponsor is None:
            status.set_state(st.UNAPPROVED)
            return
        try:
            enroll(room_value, name_value, sponsor=sponsor)
            status.set_state(st.CONNECTING)
        except (OSError, EOFError, ValueError) as exc:
            print(f"[Client] Η νέα ταυτότητα δεν εγκρίθηκε: {exc}", flush=True)
            changes.fail(room_value, name_value, str(exc))
            status.set_state(st.UNAPPROVED)

    def rotate(room_value: str, name_value: str) -> None:
        """Νέα ταυτότητα (νέο UUID και κλειδί)· τα παλιά αρχεία μετακινούνται."""
        if worker["updater"] is not None:
            worker["updater"].stop()
            worker["updater"] = None
        activate(PREVIOUS, room_value, extra=(change_file,))
        changes.reset(ident["client_id"])
        status.update(client_id=ident["client_id"], room=room_value, name=name_value,
                      approved_before=False)
        start_updater()

    def code_enrollment(code: str) -> None:
        """Δ: κάρτα «Επανεγγραφή»/«Εγγραφή». Μετά από ανάκληση πρώτα έλεγχος του κωδικού
        και μετά νέα ταυτότητα, ώστε λάθος κωδικός να μην αλλάζει τίποτα."""
        snap = status.snapshot()
        revoked = snap["state"] == st.REVOKED
        # Ό,τι δείχνει το παράθυρο (μετά από ανάκληση: ίδια αίθουσα/όνομα με πριν)· αν λείπει,
        # όπως στο --install-code (--room/--computer-name, τελευταίες τιμές, όνομα Windows).
        room_value = snap.get("room") or None
        name_value = snap.get("name") or None
        status.update(reenroll={"state": "busy"})
        try:
            if revoked:
                errors: list[Exception] = []
                for enrollment_host in enrollment_hosts():
                    try:
                        check_install_code(enrollment_host, args.enrollment_port, code,
                                           server_name=args.tls_server_name)
                        break
                    except (OSError, EOFError, ValueError) as exc:
                        errors.append(exc)
                else:
                    raise _first_error(errors)
                room_value = room_value or ident["room"]
                name_value = name_value or socket.gethostname()[:64]
                rotate(room_value, name_value)
            enroll(room_value, name_value, code=code)
        except WrongCodeError:
            status.update(reenroll={"state": "wrong"})
            return
        except (OSError, EOFError, ValueError) as exc:
            print(f"[Client] Η εγγραφή με κωδικό δεν έγινε: {exc}", flush=True)
            status.update(reenroll={"state": "error", "detail": str(exc)})
            return
        status.update(reenroll={"state": "done", "revoked": revoked})
        status.set_state(st.CONNECTING)
        if worker["updater"] is None:
            start_updater()

    def finish_naming() -> None:
        """5C3: «Αποστολή» από το παράθυρο ή αυτόματα στη λήξη· μετά το αίτημα με σύσταση."""
        info = status.snapshot().get("naming") or {}
        naming["event"].wait(max(0.0, info.get("deadline", 0) - time.time()))
        if stop.is_set():
            return
        chosen = naming["values"]
        room_value, name_value = chosen or (info.get("room"), info.get("name"))
        print("[Client] Όνομα κλώνου " + ("από το παράθυρο" if chosen else
                                          "αυτόματα (λήξη αναμονής)")
              + f": {room_value} · {name_value}", flush=True)
        naming["wait"] = False
        try:
            enroll(room_value, name_value, sponsor=clone_sponsor)
            status.update(naming=None)
            status.set_state(st.CONNECTING)
        except (OSError, EOFError, ValueError) as exc:
            print(f"[Client] Η εγγραφή του κλώνου δεν έγινε: {exc}", flush=True)
            status.update(naming=None, room=room_value, name=name_value)
            changes.fail(room_value, name_value, str(exc))
            status.set_state(st.UNAPPROVED)

    def network() -> None:
        if naming["wait"]:
            finish_naming()
        while not stop.is_set():
            epoch.clear()
            if ident["context"] is None:
                # Χωρίς πιστοποιητικό Manager (πριν από την πρώτη εγγραφή): μόνο ο κωδικός.
                status.set_state(st.UNAPPROVED)
                epoch.wait()
            else:
                run_with_reconnect(args.host, args.port, session,
                                   discovery_port=args.discovery_port, pin_file=pin_file,
                                   tls_context=ident["context"],
                                   tls_server_name=args.tls_server_name,
                                   on_state=on_state, stop=epoch)
            target, reenroll["target"] = reenroll["target"], None
            code, reenroll["code"] = reenroll["code"], None
            if stop.is_set():
                return
            if target is not None:
                new_enrollment(*target)
            if code is not None:
                code_enrollment(code)

    def on_new_identity(data: dict) -> None:
        """5C3: ο Director ζήτησε νέα ταυτότητα σε αυτόν τον υπολογιστή (από το νήμα λήψης)."""
        print(f"[Client] Ο Manager ζήτησε νέα ταυτότητα: {data['room']} · {data['name']}",
              flush=True)
        reenroll["target"] = (data["room"], data["name"], data["token"])
        epoch.set()
        close_connection()

    def handle_change(room_value: str, name_value: str) -> str:
        """«Αλλαγή…» του παραθύρου και ``--request-change``: ανάλογα με την κατάσταση."""
        room_value, name_value = cr.check_room(room_value), cr.check_name(name_value)
        mode = st.change_mode(status.snapshot())
        if mode == st.MODE_NAME:
            naming["values"] = (room_value, name_value)
            naming["event"].set()
        elif mode == st.MODE_CHANGE:
            changes.request(room_value, name_value)
        return mode

    def submit_code(code: str) -> None:
        """Δ: από την κάρτα του παραθύρου· η εγγραφή τρέχει στο νήμα του δικτύου."""
        reenroll["code"] = code
        epoch.set()
        close_connection()

    def set_scale(scale: int) -> None:
        try:
            save_settings(data_folder, ui_scale=scale)
        except (OSError, ValueError) as exc:
            print(f"[Client] Δεν αποθηκεύτηκε η κλίμακα: {exc}", flush=True)
        status.update(scale=scale)

    def stop_network() -> None:
        """Από το GUI: τέλος βρόχου και κλείσιμο της τρέχουσας σύνδεσης (επαναφορά ήχου)."""
        if account_state.request("logout"):
            deadline = time.monotonic() + 0.75
            while account_state.snapshot()["pending"] and time.monotonic() < deadline:
                time.sleep(0.025)
        stop.set()
        naming["event"].set()
        epoch.set()
        close_connection()

    def watch_code_file(path: Path) -> None:
        while not stop.wait(0.3):
            try:
                text = path.read_text(encoding="utf-8").strip()
                path.unlink()
            except OSError:
                continue
            if st.code_card(status.snapshot()) is not None:
                submit_code(text)

    if args.test_code_file is not None:
        threading.Thread(target=watch_code_file, args=(args.test_code_file,),
                         name="client-test-code", daemon=True).start()
    threading.Thread(target=watch_inbox,
                     args=(data_folder, lambda: ident["client_id"], handle_change, stop),
                     name="client-change-inbox", daemon=True).start()
    # Κανονικό κλείσιμο όταν το ζητά ο supervisor (χωρίς εικονίδια-φαντάσματα στο tray).
    from client.stop_request import watch as watch_stop_request
    watch_stop_request(stop_network, stop)
    confirm_state.start_ticker(stop)
    try:
        if gui:
            try:
                from client.qt_client import run_tray
            except ImportError as exc:
                print(f"[Client] Χωρίς tray (λείπει το PySide6: {exc})", flush=True)
            else:
                run_tray(status, history, network, stop=stop_network, dump_file=args.status_dump,
                         show_window=args.show_window, on_change=handle_change,
                         on_scale=set_scale, popup=popup_parts, on_code=submit_code,
                         on_confirm=confirm_state.answer, account=account_state,
                         scenario={"player": scenario_player, "levels": spectrum_tap.levels,
                                   "stage": deriver.set_stage})
                print("Ο Client τερματίστηκε.", flush=True)
                return
        network()
    except KeyboardInterrupt:
        print("\nΟ Client τερματίστηκε.", flush=True)
    finally:
        stop.set()
        deriver.stop()                      # ακύρωση χωρίς μισό αρχείο (.part)
        if test_report is not None:
            test_report.close()


if __name__ == "__main__":
    main()
