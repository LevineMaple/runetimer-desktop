"""Janus capture, scheduling and expiry cues without a live game window."""
from collections import deque
from concurrent.futures import Future
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

_profile = tempfile.TemporaryDirectory(prefix='janus-integration-')
os.environ['RUNE_TIMER_PC_DATA'] = _profile.name
for name in ('settings.json', 'settings-low.json'):
    Path(_profile.name, name).write_text(json.dumps({'disclaimer_accepted': True,
                                                    'disclaimer_version': 1}))
import pc_app
import pc_janus


class JanusCaptureTests(unittest.TestCase):
    game = {'hwnd': 12, 'rect': (200, 400, 1200, 1000)}
    region = (8, 30, 48, 70)

    def observe(self, game, visible, *, cancelled=False, size=(1000, 600)):
        event = threading.Event()
        if cancelled:
            event.set()
        with patch.object(pc_janus.cap, 'maple_windows', return_value=[game] if game else []), \
                patch.object(pc_janus, 'visible_game_region', return_value=visible), \
                patch.object(pc_janus, 'grab_icon') as grab, \
                patch.object(pc_janus, 'observe', return_value=(True, None, (1, 1, 30, 30))):
            sample = pc_janus.sample_janus(self.region, size, event)
        return sample, grab

    def test_icon_only_and_no_pixels_if_target_invalid(self):
        sample, grab = self.observe(self.game, True)
        grab.assert_called_once_with((208, 430, 248, 470))
        self.assertTrue(sample.icon_present)
        self.assertIsNone(sample.seconds)
        for game, visible, size in ((None, False, (1000, 600)),
                                    (self.game, False, (1000, 600)),
                                    (self.game, True, (800, 500))):
            sample, grab = self.observe(game, visible, size=size)
            grab.assert_not_called()
            self.assertFalse(sample.icon_present)
        sample, grab = self.observe(self.game, True, cancelled=True)
        grab.assert_not_called()
        self.assertIsNone(sample)


class JanusIntegrationTests(unittest.TestCase):
    def setUp(self):
        app = self.app = object.__new__(pc_app.PcTimerApp)
        app.janus_enabled = app.main_app_started = True
        app.pc_selecting = app.offline_mode_enabled = app.shutting_down = False
        app.janus_region, app.janus_client_size = (8, 30, 48, 70), (1000, 600)
        app._janus_tracker = pc_app.JanusTracker()
        app._janus_after = app._janus_future = app._janus_hwnd = None
        app._janus_cancel = threading.Event()
        app._janus_next_sample = 0
        app._janus_audio = Mock()
        app._janus_executor = Mock()
        app.janus_volume = 100
        app.janus_sound_path = ""
        app.janus_grace_enabled = False
        app._janus_grace_deadline = app._janus_grace_seen = None
        app._janus_stats = deque()
        app._janus_fail_frames = deque(maxlen=6)
        app._janus_last_read_frame = None
        app._janus_preview = app._janus_last_box = None
        app._janus_icon_read_seen = None
        app.root = Mock()

    def stream(self, start, observations):
        for elapsed, (seconds, present) in enumerate(observations):
            self.app._apply_janus_sample(pc_janus.JanusSample(
                seconds, 'sample', start+elapsed, 123, present))

    def test_widget_time_follows_capture_extension_and_expiry(self):
        label = self.app._janus_widget_text
        self.assertEqual(label(0), '--:--')
        self.stream(0, [(80, True), (79, True)])
        self.assertEqual(label(1), '1:19')
        self.stream(2, [(120, True), (119, True)])
        self.assertEqual(label(3), '1:59')
        self.stream(115, [(7, True), (6, True), (None, True)])
        self.assertEqual(label(117), '0:05')
        self.assertEqual(label(122), '--:--')
        self.stream(123, [(80, True), (79, True), (None, False)])
        self.assertEqual(label(125), '--:--')

    def lose_icon(self, at):
        self.app._apply_janus_sample(pc_janus.JanusSample(None, 'lost', at, 123, False, True))

    def test_grace_off_drops_to_dashes_on_lost_icon(self):
        label = self.app._janus_widget_text
        self.stream(0, [(40, True), (39, True)])
        self.lose_icon(2)
        self.assertEqual(label(2.5), '--:--')
        self.assertFalse(self.app._janus_widget_estimated(2.5))

    def test_grace_keeps_counting_for_five_seconds_then_dashes(self):
        app = self.app
        app.janus_grace_enabled = True
        self.stream(0, [(40, True), (39, True)])           # deadline = 1 + 39 = 40
        self.assertFalse(app._janus_widget_estimated(1.2))
        for at in (2, 3, 4, 5, 6):
            self.lose_icon(at)
        self.assertEqual(app._janus_widget_text(2.5), '0:38')
        self.assertTrue(app._janus_widget_estimated(2.5))
        self.assertEqual(app._janus_widget_text(5.9), '0:35')
        self.assertEqual(app._janus_widget_text(6.1), '--:--')   # 5 s after last confirmed read
        self.assertFalse(app._janus_widget_estimated(6.1))

    def test_grace_hands_back_to_reads_after_reacquire(self):
        app = self.app
        app.janus_grace_enabled = True
        self.stream(0, [(40, True), (39, True)])
        self.lose_icon(2)
        self.lose_icon(3)
        app._apply_janus_sample(pc_janus.JanusSample(36, 'read', 4, 123, True, True))
        self.assertEqual(app._janus_widget_text(4.2), '0:36')     # candidate only: grace bridges
        self.assertTrue(app._janus_widget_estimated(4.2))
        app._apply_janus_sample(pc_janus.JanusSample(35, 'read', 5, 123, True, True))
        self.assertEqual(app._janus_widget_text(5.2), '0:35')
        self.assertFalse(app._janus_widget_estimated(5.2))
        self.lose_icon(6)
        self.assertEqual(app._janus_widget_text(9.5), '0:31')     # grace restarts from t=5

    def test_grace_forgets_forecast_when_extension_is_seen(self):
        app = self.app
        app.janus_grace_enabled = True
        self.stream(0, [(40, True), (39, True)])
        self.lose_icon(2)
        app._apply_janus_sample(pc_janus.JanusSample(95, 'read', 3, 123, True, True))
        self.assertEqual(app._janus_widget_text(3.2), '--:--')

    def test_grace_display_never_triggers_alert(self):
        app = self.app
        app.janus_grace_enabled = True
        self.stream(0, [(30, True), (29, True)])
        for at in range(2, 40):
            self.lose_icon(at)
        app._janus_audio.play_once.assert_not_called()

    def test_stats_and_failure_frames_for_report(self):
        app = self.app
        frame = object()
        samples = [(40, True, True), (None, True, True), (None, False, True), (None, False, False)]
        for at, (seconds, present, observed) in enumerate(samples):
            app._apply_janus_sample(pc_janus.JanusSample(seconds, 's', at, 123, present, observed,
                                                         frame=frame))
        self.assertEqual(app._janus_stats_summary(),
                         '최근 1분 판독 33% (1/3) · 숫자 놓침 1 · 아이콘 놓침 1 · 가려짐/창 문제 1')
        self.assertEqual([kind for _, kind, _ in app._janus_fail_frames], ['digits', 'icon'])
        self.assertIs(app._janus_last_read_frame, frame)
        app._apply_janus_sample(pc_janus.JanusSample(39, 's', 100, 123, True, True))
        self.assertEqual(app._janus_stats_summary(),
                         '최근 1분 판독 100% (1/1) · 숫자 놓침 0 · 아이콘 놓침 0 · 가려짐/창 문제 0')

    def kept(self, seconds, at):
        self.app._apply_janus_sample(pc_janus.JanusSample(
            seconds, 'kept', at, 123, True, True, frame=object(), icon_box=(1, 1, 30, 30), kept=True))

    def test_sampler_reads_last_box_only_when_icon_is_missed(self):
        box = (1, 1, 30, 30)
        with patch.object(pc_janus.cap, 'maple_windows', return_value=[JanusCaptureTests.game]),                 patch.object(pc_janus, 'visible_game_region', return_value=True),                 patch.object(pc_janus, 'grab_icon'),                 patch.object(pc_janus, 'observe', return_value=(False, None, None)),                 patch.object(pc_janus, 'read_at', return_value=33) as read_at:
            sample = pc_janus.sample_janus((8, 30, 48, 70), (1000, 600), threading.Event(), box)
            self.assertEqual((sample.seconds, sample.kept, sample.icon_box), (33, True, box))
            read_at.return_value = None
            sample = pc_janus.sample_janus((8, 30, 48, 70), (1000, 600), threading.Event(), box)
            self.assertEqual((sample.seconds, sample.kept, sample.icon_present), (None, False, False))
            read_at.reset_mock()
            pc_janus.sample_janus((8, 30, 48, 70), (1000, 600), threading.Event())
            read_at.assert_not_called()

    def test_found_icon_box_is_remembered_and_passed_to_sampler(self):
        app = self.app
        app._apply_janus_sample(pc_janus.JanusSample(40, 's', 0, 123, True, True, icon_box=(5, 2, 32, 29)))
        self.assertEqual(app._janus_last_box, (5, 2, 32, 29))
        app._janus_tick()
        self.assertEqual(app._janus_executor.submit.call_args.args[-1], (5, 2, 32, 29))
        # A different game window forgets it.
        app._apply_janus_sample(pc_janus.JanusSample(None, 's', 1, 999, False, True))
        self.assertIsNone(app._janus_last_box)

    def test_kept_position_read_continues_countdown(self):
        app = self.app
        self.stream(0, [(40, True), (39, True)])
        for at, seconds in ((2, 38), (3, 37), (4, 36)):
            self.kept(seconds, at)
            self.assertEqual(app._janus_widget_text(at + .2), f'0:{seconds}')
            self.assertFalse(app._janus_widget_estimated(at + .2))
        self.assertEqual(app._janus_stats_summary(),
                         '최근 1분 판독 100% (3/3) (이전 위치 3) · 숫자 놓침 0 · 아이콘 놓침 0 · 가려짐/창 문제 2')
        # Kept reads are saved for a report: the rim itself was not recognized.
        self.assertEqual([kind for _, kind, _ in app._janus_fail_frames], ['kept'] * 3)
        self.assertEqual(app._janus_preview[2], 'kept')
        # The remembered box is not replaced by its own fallback reads.
        self.assertIsNone(app._janus_last_box)

    def test_kept_position_alerts_like_a_normal_read(self):
        self.stream(0, [(8, True), (7, True), (6, True)])
        self.kept(5, 3)
        self.app._janus_audio.play_once.assert_called_once()

    def test_kept_reads_cannot_extend_icon_confirmation_window(self):
        self.stream(0, [(24, True), (23, True)])
        for at in range(2, 20):
            self.kept(24 - at, at)
        self.assertEqual(self.app._janus_icon_read_seen, 1)
        self.assertEqual(self.app._janus_widget_text(19.2), '--:--')
        self.app._janus_audio.play_once.assert_not_called()
        # Seeing the actual icon again restores ordinary countdown tracking.
        self.stream(20, [(12, True), (11, True)])
        self.kept(10, 22)
        self.assertEqual(self.app._janus_widget_text(22.2), '0:10')

    def test_kept_position_rejects_values_off_the_countdown(self):
        app = self.app
        # Nothing confirmed yet: the old slot may hold any buff.
        self.kept(50, 0)
        self.assertEqual(app._janus_widget_text(0.2), '--:--')
        self.stream(1, [(40, True), (39, True)])
        # Another buff's digits slid into the slot. (stream() samples count as
        # unobserved regions in the stats.)
        self.kept(12, 3)
        self.assertEqual(app._janus_stats_summary(),
                         '최근 1분 판독 0% (0/2) · 숫자 놓침 0 · 아이콘 놓침 2 · 가려짐/창 문제 2')
        self.assertEqual(app.janus_status, '야누스 아이콘 대기')
        self.assertIsNone(app._janus_preview[1])

    def test_kept_position_resumes_after_a_full_miss(self):
        app = self.app
        self.stream(0, [(40, True), (39, True)])
        self.lose_icon(2)                    # neither icon nor digits
        self.assertEqual(app._janus_widget_text(2.2), '--:--')
        self.kept(37, 3)
        self.kept(36, 4)
        self.assertEqual(app._janus_widget_text(4.2), '0:36')
        # Long after the last confirmed countdown nothing vouches for the slot.
        self.lose_icon(5)
        self.kept(15, 25)
        self.assertEqual(app._janus_widget_text(25.2), '--:--')

    def test_digitless_tail_extension_and_covered_region(self):
        # A known countdown reaches the five-second deadline with a visible,
        # digitless icon. Subsequent frames do not replay the same cue.
        self.stream(0, [(9, True), (8, True), (7, True), (6, True), (None, True),
                        (None, True)])
        self.app._janus_audio.play_once.assert_called_once()
        # Server's newly extended countdown is observed and then reaches 5.
        self.stream(6, [(10, True), (9, True), (8, True), (7, True), (6, True),
                        (5, True), (None, True)])
        self.assertEqual(self.app._janus_audio.play_once.call_count, 2)
        self.stream(13, [(10, True), (9, True), (8, True), (7, True), (6, True),
                         (None, False), (None, False), (None, True)])
        self.assertEqual(self.app._janus_audio.play_once.call_count, 2)

    def test_observed_game_region_loses_icon_near_expiry(self):
        self.stream(0, [(13, True), (12, True), (11, True)])
        for now in range(3, 16):
            self.app._apply_janus_sample(pc_janus.JanusSample(
                None, 'empty HUD slot', now, 123, False, region_observed=True))
            self.assertEqual(self.app._janus_audio.play_once.call_count, int(now >= 8))

    def test_disabled_offline_and_reselect_discard_inflight_result(self):
        for flag, value in [('janus_enabled', False), ('offline_mode_enabled', True),
                            ('pc_selecting', True), ('shutting_down', True)]:
            with self.subTest(flag=flag):
                app = self.app
                app.janus_enabled, app.offline_mode_enabled = True, False
                app.pc_selecting, app.shutting_down = False, False
                setattr(app, flag, value)
                cancel = app._janus_cancel = threading.Event()
                stale = app._janus_future = Future()
                stale.set_running_or_notify_cancel()
                app._janus_after = 'pending'
                app.root.reset_mock()
                app._janus_settings_changed()
                self.assertTrue(cancel.is_set())
                self.assertIsNone(app._janus_future)
                stale.set_result(pc_janus.JanusSample(5, 'stale', 999, 123, True))
                app._janus_tick()
                app._janus_audio.play_once.assert_not_called()
                app.root.after.assert_not_called()
                app._janus_executor.submit.assert_not_called()

    def test_wide_skill_bar_saves_and_samples_same_rectangle(self):
        app = self.app
        game = JanusCaptureTests.game
        app._save_settings = Mock()
        app._janus_settings_changed = Mock()
        selection = (230, 450, 1100, 540)
        with patch.object(app, '_choose_game', return_value=game):
            app._set_janus_region(game, selection)
        app._save_settings.assert_called_once()
        self.assertEqual(app.janus_region, (30, 50, 900, 140))
        with patch.object(pc_janus.cap, 'maple_windows', return_value=[game]), \
                patch.object(pc_janus, 'visible_game_region', return_value=True), \
                patch.object(pc_janus, 'grab_icon') as grab, \
                patch.object(pc_janus, 'observe', return_value=(True, 35, (1, 1, 30, 30))):
            sample = pc_janus.sample_janus(app.janus_region, app.janus_client_size, threading.Event())
        grab.assert_called_once_with(selection)
        self.assertEqual(sample.seconds, 35)

    def test_region_coordinates_saved_relative_and_cancel_preserves_selection(self):
        app = self.app
        game = JanusCaptureTests.game
        app._save_settings = Mock()
        app._janus_settings_changed = Mock()
        with patch.object(app, '_choose_game', return_value=game):
            app._set_janus_region(game, (230, 450, 268, 488))
        self.assertEqual(app.janus_region, (30, 50, 68, 88))
        self.assertEqual(app.janus_client_size, (1000, 600))
        app._save_settings.assert_called_once()
        with patch.object(app, '_choose_game', return_value=game), \
                patch.object(pc_app.messagebox, 'showinfo') as message:
            app._set_janus_region(game, (0, 0, 32, 32))
            message.assert_called_once()
        app._save_settings.assert_called_once()
        self.assertEqual(app.janus_region, (30, 50, 68, 88))


if __name__ == '__main__':
    unittest.main()
