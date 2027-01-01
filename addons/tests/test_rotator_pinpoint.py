"""Exercise the installed client Doppler/rotator workers against a real TLE."""

import os
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch


@unittest.skipUnless(os.environ.get('SATNOGS_OBSERVER_INTEGRATION'),
                     'run with the pinned image venv and patched client')
class RotorPinpointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from satnogsclient.observer import orbital, worker
        from satnogs_predict import get_doppler_adjusted_frequency
        cls.orbital, cls.worker = orbital, worker
        cls.doppler = staticmethod(get_doppler_adjusted_frequency)
        # Historical public TLE from SatNOGS Network observation 15793404.
        cls.satellite = orbital.satellite_from_dict(dict(
            tle0='0 METEOR M2-3',
            tle1='1 57166U 23091A   26365.74538003 -.00000027  00000-0  69242-5 0  9990',
            tle2='2 57166  98.5831  56.3997 0003218 329.5782  30.5210 14.24059297182634',
        ))
        # Representative fixed location, independent of the observation station.
        cls.observer = orbital.observer_from_dict(dict(lat=42.6977, lon=23.3219, elev=550))
        cls.frequency = 137900000
        cls.timestamp = datetime(2027, 1, 1, 10, 28, 51, tzinfo=timezone.utc)

    def test_default_and_explicit_enabled_match_predict_library(self):
        instant = self.orbital.Instant.from_datetime(self.timestamp)
        expected_az = self.orbital.get_altaz(self.satellite, self.observer, instant)
        expected_range = self.orbital.get_range(self.satellite, self.observer, instant)
        expected = dict(az=expected_az.azimuth_deg, alt=expected_az.altitude_deg,
                        rng=expected_range.range_m, rng_vlct=expected_range.range_rate, ok=True)
        full = self.orbital.pinpoint(self.observer, self.satellite, self.timestamp)
        self.assertEqual(full, expected)
        self.assertEqual(list(full), ['alt', 'az', 'rng', 'rng_vlct', 'ok'])
        self.assertEqual(self.orbital.pinpoint(self.observer, self.satellite, self.timestamp,
                                               include_rotation=True), expected)

    def test_range_only_matches_full_real_tle_and_never_calls_altaz(self):
        from datetime import timedelta
        for offset in (-300, -60, 0, 60, 300):
            for stamp in (self.timestamp + timedelta(seconds=offset),
                          (self.timestamp + timedelta(seconds=offset)).replace(tzinfo=None)):
                with self.subTest(timestamp=stamp):
                    full = self.orbital.pinpoint(self.observer, self.satellite, stamp)
                    with patch.object(self.orbital, 'get_altaz', side_effect=AssertionError('unexpected rotation')) as altaz, \
                         patch.object(self.orbital, 'get_range', wraps=self.orbital.get_range) as rng:
                        reduced = self.orbital.pinpoint(self.observer, self.satellite, stamp,
                                                        include_rotation=False)
                    altaz.assert_not_called()
                    rng.assert_called_once()
                    self.assertEqual(reduced, {k: full[k] for k in ('ok', 'rng', 'rng_vlct')})
                    self.assertEqual(self.doppler(reduced['rng_vlct'], self.frequency),
                                     self.doppler(full['rng_vlct'], self.frequency))

    def test_range_failure_and_rotation_failure_preserve_error_contract(self):
        with patch.object(self.orbital, 'get_range', side_effect=ValueError('range')):
            with self.assertLogs(self.orbital.LOGGER, 'ERROR'):
                self.assertEqual(self.orbital.pinpoint(self.observer, self.satellite, self.timestamp,
                                                       include_rotation=False), {'ok': False})
        with patch.object(self.orbital, 'get_altaz', side_effect=ValueError('rotation')):
            with self.assertLogs(self.orbital.LOGGER, 'ERROR'):
                self.assertEqual(self.orbital.pinpoint(self.observer, self.satellite, self.timestamp),
                                 {'ok': False})
            self.assertTrue(self.orbital.pinpoint(self.observer, self.satellite, self.timestamp,
                                                  include_rotation=False)['ok'])

    def test_frequency_worker_updates_rig_without_altaz_in_both_flag_states(self):
        full = self.orbital.pinpoint(self.observer, self.satellite, self.timestamp)
        expected = int(self.doppler(full['rng_vlct'], self.frequency))
        for enabled in (False, True):
            with self.subTest(rot_enabled=enabled):
                freq_worker = self.worker.WorkerFreq(ip='localhost', port=4532)
                freq_worker.trackobject(self.frequency, self.observer, self.satellite)
                freq_worker.is_alive = True
                def stop(_):
                    freq_worker.is_alive = False
                with patch.object(self.worker.settings, 'SATNOGS_ROT_ENABLED', enabled), \
                     patch.object(self.worker, 'Rig') as rig, \
                     patch.object(self.worker.time, 'sleep', side_effect=stop) as sleep, \
                     patch.object(self.orbital, 'get_altaz', side_effect=AssertionError('unexpected rotation')) as altaz, \
                     patch.object(self.worker, 'pinpoint', wraps=self.orbital.pinpoint) as pinpoint, \
                     patch.object(self.orbital, 'datetime', SimpleNamespace(now=lambda tz: self.timestamp)):
                    freq_worker._communicate_tracking_info()
                pinpoint.assert_called_once_with(self.observer, self.satellite, include_rotation=False)
                altaz.assert_not_called()
                rig.return_value.open.assert_called_once()
                rig.return_value.close.assert_called_once()
                self.assertEqual(rig.return_value.frequency, expected)
                sleep.assert_called_once_with(0.1)

    def test_rotator_worker_retains_pointing_when_enabled(self):
        full = self.orbital.pinpoint(self.observer, self.satellite, self.timestamp)
        rotor = self.worker.WorkerTrack(port=4533, sleep_time=3)
        with patch.object(self.worker.settings, 'SATNOGS_ROT_FLIP', False):
            rotor.trackobject(self.observer, self.satellite)
        rotor.is_alive = True
        def stop(_):
            rotor.is_alive = False
        with patch.multiple(self.worker.settings, SATNOGS_ROT_ENABLED=True, SATNOGS_ROT_THRESHOLD=0), \
             patch.object(self.worker, 'Rotator') as rotator, \
             patch.object(self.worker.time, 'sleep', side_effect=stop) as sleep, \
             patch.object(self.orbital, 'get_altaz', wraps=self.orbital.get_altaz) as altaz, \
             patch.object(self.orbital, 'datetime', SimpleNamespace(now=lambda tz: self.timestamp)):
            rotator.return_value.position = (0, 0)
            rotor._communicate_tracking_info()
        altaz.assert_called_once()
        rotator.return_value.open.assert_called_once()
        rotator.return_value.close.assert_called_once()
        self.assertEqual(rotator.return_value.position, (full['az'], full['alt']))
        sleep.assert_called_once_with(3)
