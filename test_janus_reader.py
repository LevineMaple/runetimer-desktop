"""Reading real HUD samples and following the last seconds without digits."""
import unittest
from pathlib import Path

from PIL import Image

from PIL import ImageDraw, ImageEnhance
from pc_janus_reader import JanusTracker, observe, read_at, read_observation


FIXTURES = Path(__file__).parent / 'tests' / 'fixtures'
# Live 1x captures; together they cover every digit 0-9.
LIVE_CAPTURES = [('janus-live-1m04.png', 64), ('janus-live-57.png', 57), ('janus-live-52.png', 52),
                 ('janus-live-49.png', 49), ('janus-live-46.png', 46), ('janus-live-38.png', 38),
                 ('janus-live-24.png', 24), ('janus-live-15.png', 15), ('janus-live-05.png', 5),
                 ('janus-live-36-purple.png', 36)]


class JanusReaderTests(unittest.TestCase):
    def test_user_icon_with_and_without_time(self):
        for name, seconds in [('janus-3m34.png', 214), ('janus-icon.png', None)]:
            with self.subTest(name=name), Image.open(FIXTURES / name) as image:
                self.assertEqual(read_observation(image), (True, seconds))
                for scale in (1.25, 1.5, 2):
                    scaled = image.resize(tuple(round(n*scale) for n in image.size),
                                          Image.Resampling.BILINEAR)
                    self.assertEqual(read_observation(scaled), (True, seconds))

    def test_live_captures_as_rim_turns_blue(self):
        # 2026-12-05 captures: the rim drifts bluer near expiry, and the
        # 15/05 shots carry a bar edge left of the icon.
        for name, seconds in LIVE_CAPTURES:
            with self.subTest(name=name), Image.open(FIXTURES / name) as image:
                self.assertEqual(read_observation(image), (True, seconds))

    def test_live_captures_with_loose_selection(self):
        # Users drag generously around the icon: extra margin of any colour
        # (black, HUD frame, rim-like blue, a darker bar) must not matter.
        backgrounds = [(0, 0, 0), (34, 38, 52), (196, 213, 227), (80, 86, 115)]
        for name, seconds in LIVE_CAPTURES:
            with Image.open(FIXTURES / name) as icon:
                icon = icon.convert('RGB')
            for colour in backgrounds:
                for pad, (dx, dy) in ((6, (6, 6)), (24, (3, 40)), (40, (70, 10))):
                    canvas = Image.new('RGB', (icon.width + 2*pad, icon.height + 2*pad), colour)
                    canvas.paste(icon, (min(dx, 2*pad), min(dy, 2*pad)))
                    with self.subTest(name=name, colour=colour, pad=pad, offset=(dx, dy)):
                        self.assertEqual(read_observation(canvas), (True, seconds))

    def test_purple_map_behind_the_icon(self):
        # A purple background and a dimmer HUD frame line (178,189,218) once
        # passed as rim colour and hid the rim's top stroke.
        backgrounds = [(136, 119, 204), (119, 102, 204), (63, 40, 120), (63, 63, 106), (150, 60, 200)]
        for name, seconds in LIVE_CAPTURES:
            with Image.open(FIXTURES / name) as icon:
                icon = icon.convert('RGB')
            for colour in backgrounds:
                for pad in (3, 12):
                    canvas = Image.new('RGB', (icon.width + 2*pad, icon.height + 2*pad), colour)
                    canvas.paste(icon, (pad, pad))
                    with self.subTest(name=name, colour=colour, pad=pad):
                        self.assertEqual(read_observation(canvas), (True, seconds))

    def test_last_box_reads_digits_when_rim_is_hidden_or_faded(self):
        for name, seconds in LIVE_CAPTURES:
            with Image.open(FIXTURES / name) as image:
                image = image.convert('RGB')
            _, read, box = observe(image)
            self.assertEqual(read, seconds, name)
            left, top, right, bottom = box
            covered = image.copy()
            ImageDraw.Draw(covered).rectangle(((left+right)//2-6, top-2, (left+right)//2+6,
                                               top+(bottom-top)//5), fill=(240, 240, 240))
            faded = ImageEnhance.Brightness(image).enhance(.8)
            for changed in (covered, faded):
                present, _, _ = observe(changed)
                if not present:
                    self.assertEqual(read_at(changed, box), seconds, name)
            self.assertIsNone(read_at(image, (left, top, image.width+1, bottom)))
            self.assertIsNone(read_at(image, None))

    def test_real_buff_bar_ignores_other_timers(self):
        # Live 1x buff bar: Janus 1:08 sits among buffs showing 3:14, 1:47,
        # 5:14, 9 and 14. Any selection holding the whole Janus icon reads 68;
        # no selection may ever report another buff's timer.
        with Image.open(FIXTURES / 'janus-bar-1m08.png') as bar:
            bar = bar.convert('RGB')
        self.assertEqual(read_observation(bar), (True, 68))
        janus = (85, 2, 112, 29)
        for w, h in ((40, 36), (120, 60), (250, 148)):
            for x in range(0, bar.width - w + 1, 9):
                for y in range(0, bar.height - h + 1, 9):
                    result = read_observation(bar.crop((x, y, x + w, y + h)))
                    holds = (x <= janus[0]-2 and y <= janus[1]-2
                             and x + w >= janus[2]+2 and y + h >= janus[3]+2)
                    with self.subTest(crop=(x, y, w, h)):
                        self.assertIn(result[1], (68,) if holds else (68, None))

    def test_live_capture_inside_skill_bar(self):
        with Image.open(FIXTURES / 'janus-live-15.png') as icon:
            icon = icon.convert('RGB')
        for gap in (0, 3):
            bar = Image.new('RGB', (icon.width*3 + gap*2, icon.height), (20, 20, 24))
            bar.paste(icon.transpose(Image.Transpose.FLIP_TOP_BOTTOM), (0, 0))
            bar.paste(icon, (icon.width+gap, 0))
            bar.paste(icon.transpose(Image.Transpose.FLIP_TOP_BOTTOM), (icon.width*2 + gap*2, 0))
            with self.subTest(gap=gap):
                self.assertEqual(read_observation(bar), (True, 15))

    def test_unrelated_or_covered_regions(self):
        for color in ('black', 'yellow', '#663799'):
            self.assertEqual(read_observation(Image.new('RGB', (40, 40), color)), (False, None))

    def test_blank_digits_prediction_and_late_extension(self):
        tracker = JanusTracker()
        seq = [(0,8), (1,7), (2,6), (2.8,None), (3,None), (3.5,None),
               (4,74), (5,73), (70,8), (71,7), (72,6), (73,None), (74,None)]
        self.assertEqual([now for now, secs in seq if tracker.update(secs, now)], [3,73])

    def test_stale_six_after_predicted_alert_does_not_rearm(self):
        tracker = JanusTracker()
        seq = [(0,8), (1,7), (2,6), (3,None), (3.1,6), (3.5,None),
               (4,6), (4.2,6), (5,5), (6,4), (7,None)]
        self.assertEqual([t for t,v in seq if tracker.update(v,t)], [3])

    def test_extension_cancels_old_prediction(self):
        tracker = JanusTracker()
        seq = [(0,8), (1,7), (2,6), (2.6,85), (3,None), (4,84), (5,83)]
        self.assertFalse(any([tracker.update(v,t) for t,v in seq]))

    def test_frozen_six_is_not_a_tick_or_an_infinite_prediction(self):
        tracker = JanusTracker()
        seq = [(0,8), (1,7), (2,6)] + [(x,6) for x in range(3,12)] + [(12,None)]
        self.assertFalse(any([tracker.update(v,t) for t,v in seq]))

    def test_covered_icon_blocks_forecast_and_latch_survives_occlusion(self):
        tracker = JanusTracker()
        for now,secs in [(0,8), (1,7), (2,6)]:
            self.assertFalse(tracker.update(secs,now))
        self.assertFalse(tracker.update(None,2.5,icon_present=False))
        self.assertFalse(tracker.update(None,3.0))
        self.assertFalse(tracker.update(4,4))
        self.assertTrue(tracker.update(3,5))
        self.assertFalse(tracker.update(None,5.5,icon_present=False))
        self.assertFalse(tracker.update(2,6))
        self.assertFalse(tracker.update(1,7))

    def test_threshold_skip_and_noise(self):
        tracker = JanusTracker()
        seq = [(0,9), (1,8), (2,7), (2.4,3), (3,6), (5,4), (5.3,79), (6,3)]
        self.assertEqual([t for t,v in seq if tracker.update(v,t)], [5])


if __name__ == '__main__':
    unittest.main()
