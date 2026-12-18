"""Run shutdown in disposable processes so a timeout cannot end the test runner."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


def probe(mode, folder):
    import time
    from unittest.mock import patch
    import test_booster_ui as fixture
    pc = fixture.pc_app
    pc.DATA = Path(folder)
    with patch.object(pc.PcTimerApp, '_show_startup_splash'), \
            patch.object(pc.PcTimerApp, '_sound_loop'):
        app = pc.PcTimerApp()
    app._show_main_window()
    app.root.update()
    if mode == 'blocked':
        app._release_capture_camera = lambda: time.sleep(20)
    if mode == 'tray':
        generation = app.capture_generation
        app._minimize()
        app.root.update()
        assert app._tray and not app.root.winfo_viewable()
        assert app.capture_generation == generation and not app.pc_selecting
        app._open_from_tray()
        app.root.update()
        assert app._tray is None and app.root.winfo_viewable()
        app.widget_button.invoke()
        app.root.update()
        assert app.widget_mode_active and app.widget.winfo_viewable()
        app._restore_from_widget_mode()
        app.root.update()
        app._minimize()
        app._tray.on_exit()
    else:
        app._quit_app()


class ShutdownTests(unittest.TestCase):
    def test_exit(self):
        for mode, expected, stage in [('tray', 0, 'exit'), ('blocked', 2, 'capture')]:
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as folder:
                result = subprocess.run([sys.executable, __file__, mode, folder], timeout=35)
                self.assertEqual(result.returncode, expected)
                self.assertTrue(Path(folder, 'shutdown.log').read_text().strip().endswith(stage))


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] in ('tray', 'blocked'):
        probe(*sys.argv[1:])
    else:
        unittest.main()
