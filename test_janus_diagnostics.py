"""The capture-check window shows what the Janus sampler sees."""
import os
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import test_booster_ui as fixture
from pc_janus import JanusSample
from pc_janus_reader import observe

pc = fixture.pc_app
FIXTURES = Path(__file__).parent / 'tests' / 'fixtures'


class JanusDiagnosticsTests(unittest.TestCase):
    def setUp(self):
        with patch.object(pc.PcTimerApp, "_show_startup_splash"), \
                patch.object(pc.PcTimerApp, "_sound_loop"), \
                patch.object(pc.PcTimerApp, "_start_monitor_worker"):
            self.app = pc.PcTimerApp()
        self.addCleanup(self.close_app)

    def close_app(self):
        app = self.app
        app.shutting_down = True
        app._janus_settings_changed()
        app._booster_audio.stop()
        app._halfhour_audio.stop()
        for callback in app.root.tk.call("after", "info"):
            app.root.after_cancel(callback)
        app.root.destroy()

    def feed(self, image):
        # Same status text and clock as pc_janus.sample_janus.
        present, seconds, box = observe(image)
        status = (f'{seconds // 60}:{seconds % 60:02d}' if seconds is not None
                  else '아이콘 확인 · 숫자 대기' if present else '야누스 아이콘 대기')
        self.app._apply_janus_sample(JanusSample(seconds, status, time.monotonic(), 12,
                                                 present, True, frame=image, icon_box=box))
        return box

    def test_preview_outlines_found_icon_and_explains_missing_setup(self):
        app = self.app
        app.janus_enabled = False
        app._open_diagnostics()
        app.root.update()
        self.assertEqual(app.pc_janus_preview.cget('text'), '설정에서 야누스 알림음을 켜면 표시됩니다')

        app.janus_enabled = True
        app.janus_region, app.janus_client_size = (10, 10, 348, 158), (1920, 1080)
        with Image.open(FIXTURES / 'janus-bar-1m08.png') as bar:
            bar = bar.convert('RGB')
        box = self.feed(bar)
        app._refresh_diagnostics()
        app.root.update()
        self.assertEqual(box, (85, 2, 112, 29))
        region, zoom, kind = app._janus_preview_images()
        self.assertEqual(kind, 'read')
        self.assertLessEqual(region.width, 340)
        self.assertLessEqual(region.height, 104)
        self.assertIsNotNone(zoom)
        self.assertIn('상태 1:08', app.pc_janus_info.get())
        self.assertTrue(app.pc_janus_preview.winfo_ismapped())

        # An empty slot is outlined red without a zoomed icon.
        self.feed(Image.new('RGB', (60, 40), (30, 30, 30)))
        region, zoom, kind = app._janus_preview_images()
        self.assertEqual((kind, zoom), ('icon', None))
        self.assertEqual(region.getpixel((0, 0)), (0xeb, 0x2d, 0x2d))

        if os.environ.get('JANUS_DIAG_SHOT'):
            self.feed(bar)
            app._refresh_diagnostics()
            app.pc_diag.lift()
            app.root.update()
            from PIL import ImageGrab
            win = app.pc_diag
            x, y = win.winfo_rootx(), win.winfo_rooty()
            ImageGrab.grab((x, y, x + win.winfo_width(), y + win.winfo_height()),
                           all_screens=True).save(os.environ['JANUS_DIAG_SHOT'])

    def test_button_explains_when_janus_is_off(self):
        app = self.app
        app.janus_enabled = False
        app._open_diagnostics()
        with patch.object(pc.messagebox, 'showinfo') as info, \
                patch.object(app, '_select_janus_region') as select:
            app._select_janus_region_from_diagnostics()
        info.assert_called_once()
        select.assert_not_called()


if __name__ == '__main__':
    unittest.main()
