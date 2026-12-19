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
    if mode == 'messages':
        import ctypes
        import os
        import traceback
        from pc_tray import _TRAY
        root = app.root
        def fail(*args):
            traceback.print_exception(*args)
            os._exit(3)
        root.report_callback_exception = fail
        generation = app.capture_generation
        count = int(os.environ.get('TRAY_CYCLES', 4))
        def cycle(i):
            assert app._tray is None and root.winfo_viewable()
            assert generation == app.capture_generation
            app._minimize()
            tray = app._tray
            assert tray and not root.winfo_viewable()
            events = [(0x202,), (0x203,), (0x202, 0x203, 0x202), (0x205,)]
            for event in events[i % 4] if i < count else (0x205,):
                assert ctypes.windll.user32.PostMessageW(
                    ctypes.c_void_p(tray.hwnd), _TRAY, 1, event)
            def check():
                if i == count or i % 4 == 3:
                    assert tray.menu and tray.menu.winfo_viewable()
                    tray.menu.winfo_children()[int(i == count)].invoke()
                if i < count:
                    root.after(50, lambda: cycle(i + 1))
                else:
                    print('Verified restores:', count, flush=True)
            root.after(100, check)
        root.after(100, lambda: cycle(0))
        root.mainloop()
        raise AssertionError('Unexpected mainloop return')
    elif mode == 'tray':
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
        for mode, expected, stage in [('messages', 0, 'exit'), ('tray', 0, 'exit'), ('blocked', 2, 'capture')]:
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as folder:
                result = subprocess.run([sys.executable, __file__, mode, folder], timeout=120 if mode == 'messages' else 35)
                self.assertEqual(result.returncode, expected)
                self.assertTrue(Path(folder, 'shutdown.log').read_text().strip().endswith(stage))


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] in ('tray', 'blocked', 'messages'):
        probe(*sys.argv[1:])
    else:
        unittest.main()
