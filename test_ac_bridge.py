import json
import struct
import time
import threading
import urllib.request
from http.server import ThreadingHTTPServer
import unittest
from unittest.mock import patch

import ac_bridge
import ac_shared_memory


def narrow(value):
    encoded = value.encode('utf-8')
    return bytes((len(encoded),)) + encoded


def wide(value):
    encoded = value.encode('utf-32-le')
    return bytes((len(value),)) + encoded


def session_packet(packet_id, elapsed_ms=-5000, session_type=ac_bridge.SESSION_RACE, laps=0):
    data = bytearray((packet_id, 1, 0, 0, 1))
    data.extend(wide('Local server'))
    data.extend(narrow('track'))
    data.extend(narrow('layout'))
    data.extend(narrow('Race'))
    data.extend(struct.pack('<B3H2B', session_type, 45, laps, 15, 20, 25))
    data.extend(narrow('1_clear'))
    data.extend(struct.pack('<i', elapsed_ms))
    return bytes(data)


def connection_packet(packet_id, driver, car_id, model='car_model', skin='skin'):
    return (bytes((packet_id,)) + wide(driver) + wide('guid') + bytes((car_id,))
            + narrow(model) + narrow(skin))


def car_info_packet(car_id, connected, driver, model='car_model', team=''):
    return (bytes((54, car_id, int(connected))) + wide(model) + wide('skin') + wide(driver)
            + wide(team) + wide('guid'))


class BridgeProtocolTests(unittest.TestCase):
    def setUp(self):
        ac_bridge.CARS.clear()
        ac_bridge.SESSION.clear()
        ac_bridge.AL.clear()
        ac_bridge.C.update(T=45, N=3, stops=2, mode='auto', Smin=11, Smax=16,
                           windowMin=11, windowMax=16, pit=180, pen=15,
                           missedPen=30, tol=5, pitPen=15, pitStep=10,
                           teams='0;Team A;Driver A,Driver B')
        ac_bridge.R.update(base=0, t0=0, run=False, k=1, participants=0, started=False,
                           lastPacket=0, source='waiting', playerCarId=None, sampleAt=None,
                           localSessionStartRemaining=None, localPitLane=None, localPitAt=None,
                           localRaceStarted=False, localSignalSession=None,
                           localRosterPit={}, localRosterAt={}, localRosterAtTime=None,
                           localRosterRequests=0, localRosterUpdates=0,
                           localTimeLeftScale=None)
        ac_bridge.build()

    def test_session_packet_reports_protocol_clock_and_track(self):
        info = ac_bridge.parse_session_info(session_packet(59, elapsed_ms=-2500))
        self.assertEqual(info['track'], 'track')
        self.assertEqual(info['currentSessionIndex'], 0)
        self.assertEqual(info['type'], ac_bridge.SESSION_RACE)
        self.assertEqual(info['duration'], 45)
        self.assertEqual(info['elapsedMS'], -2500)

    def test_connection_packet_adds_real_participant_and_filters_special(self):
        ac_bridge.handle_packet(connection_packet(51, 'Driver One', 0), None, {}, {})
        ac_bridge.handle_packet(connection_packet(51, 'Race Control 2', 1, 'tv_car'), None, {}, {})
        self.assertEqual(ac_bridge.live_team_count(), 1)
        self.assertEqual(ac_bridge.T['0']['source_name'], 'Driver One')
        self.assertNotIn('1', ac_bridge.T)

    def test_special_server_team_does_not_show_configured_slot(self):
        ac_bridge.register_car(dict(id=0, name='Driver One', model='car_model',
                                    team='TV Race Control', connected=True))
        self.assertEqual(ac_bridge.live_team_count(), 0)
        self.assertNotIn('0', [team['c'] for team in ac_bridge.state()['teams']])

    def test_new_session_and_session_info_drive_clock(self):
        ac_bridge.handle_packet(session_packet(50, elapsed_ms=-3000), None, {}, {})
        self.assertFalse(ac_bridge.R['run'])
        ac_bridge.handle_packet(session_packet(59, elapsed_ms=12500), None, {}, {})
        self.assertTrue(ac_bridge.R['run'])
        self.assertTrue(ac_bridge.R['started'])
        self.assertGreaterEqual(ac_bridge.el(), 12.5)

    def test_lap_based_server_session_is_classified_and_uses_elapsed_clock(self):
        ac_bridge.handle_packet(session_packet(50, elapsed_ms=90000, laps=40), None, {}, {})
        self.assertEqual(ac_bridge.SESSION['mode'], 'laps')
        self.assertEqual(ac_bridge.SESSION['laps'], 40)
        self.assertTrue(ac_bridge.R['run'])
        self.assertGreaterEqual(ac_bridge.el(), 90)

    def test_connection_closed_updates_live_count(self):
        ac_bridge.handle_packet(connection_packet(51, 'Driver One', 0), None, {}, {})
        ac_bridge.handle_packet(connection_packet(52, 'Driver One', 0), None, {}, {})
        self.assertEqual(ac_bridge.live_team_count(), 0)

    def test_car_info_response_registers_connected_car(self):
        ac_bridge.handle_packet(car_info_packet(4, True, 'Driver Four', team='Team Four'), None, {}, {})
        self.assertEqual(ac_bridge.live_team_count(), 1)
        self.assertEqual(ac_bridge.T['4']['n'], 'Team Four')
        ac_bridge.handle_packet(car_info_packet(5, False, 'Empty Slot'), None, {}, {})
        self.assertEqual(ac_bridge.live_team_count(), 1)

    def test_pit_entry_and_exit_use_separate_calibrated_zones(self):
        ac_bridge.register_car(dict(id=0, name='Driver One', model='car_model', connected=True))
        ac_bridge.R.update(base=0, t0=time.monotonic(), run=True)
        zone = {'in': {'x': 10, 'z': 20, 'r': 4}, 'out': {'x': 50, 'z': 60, 'r': 4}}
        inside = {}
        ac_bridge.process_car_update(0, 10, 20, zone, inside)
        self.assertTrue(ac_bridge.T['0']['pit'])
        ac_bridge.R['base'] = 180
        ac_bridge.process_car_update(0, 50, 60, zone, inside)
        self.assertFalse(ac_bridge.T['0']['pit'])
        self.assertEqual(ac_bridge.T['0']['i'], 1)

    def test_car_update_rejects_truncated_packet(self):
        with self.assertRaisesRegex(ValueError, 'truncated AC car update'):
            ac_bridge.handle_packet(bytes((53, 0)), None, {}, {})

    def test_invalid_team_configuration_is_rejected(self):
        config = dict(T=45, N=3, Smin=16, Smax=11, pen=15, pit=180, tol=5, teams='')
        with self.assertRaisesRegex(ValueError, 'stint limits'):
            ac_bridge.normalize_config(config)

    def test_lap_rules_configuration_accepts_manual_stops_and_window(self):
        config = dict(T=45, N=3, stops=3, mode='laps', Smin=11, Smax=16,
                      windowMin=3, windowMax=7, pen=15, missedPen=30,
                      pit=120, tol=10, teams='0;Team A;Driver A')
        normalized = ac_bridge.normalize_config(config)
        self.assertEqual(normalized['mode'], 'laps')
        self.assertEqual(normalized['stops'], 3)
        self.assertEqual(normalized['windowMin'], 3)
        self.assertEqual(normalized['windowMax'], 7)

    def test_lap_rules_reject_fractional_lap_window(self):
        config = dict(T=45, N=3, stops=3, mode='laps', Smin=11, Smax=16,
                      windowMin=3.5, windowMax=7, pen=15, missedPen=30,
                      pit=120, tol=10, teams='')
        with self.assertRaisesRegex(ValueError, 'whole laps'):
            ac_bridge.normalize_config(config)

    def test_early_lap_stop_is_not_penalized_or_counted(self):
        ac_bridge.C.update(mode='laps', stops=2, Smin=0.1, windowMin=3, windowMax=7,
                           pit=120, tol=10, pen=15, missedPen=30)
        ac_bridge.SESSION['mode'] = 'laps'
        ac_bridge.register_car(dict(id=0, name='Driver One', model='car_model',
                                    connected=True))
        team = ac_bridge.T['0']
        team.update(lap=1, stintStartLap=0)
        ac_bridge.pit_in(team, 10)
        ac_bridge.pit_out(team, 130)
        self.assertEqual(team['completedStops'], 0)
        self.assertEqual(team['pen'], 0)

    def test_pit_flag_flapping_does_not_stack_penalties(self):
        ac_bridge.C.update(mode='timed', N=3, Smin=25, Smax=30, windowMin=3,
                           windowMax=999, pit=120, tol=10, pen=15)
        ac_bridge.SESSION['mode'] = 'timed'
        ac_bridge.register_car(dict(id=0, name='Driver One', model='car_model',
                                    connected=True))
        team = ac_bridge.T['0']
        ss = team['ss']
        for k in range(50):
            ac_bridge.pit_in(team, 600 + k)
            ac_bridge.pit_out(team, 600.5 + k)
        self.assertEqual(team['pen'], 0)
        self.assertEqual(team['ss'], ss)
        self.assertEqual(team['tot'][0], 0)
        self.assertFalse(team['pit'])

    def test_pen_clear_command_removes_penalty(self):
        ac_bridge.register_car(dict(id=0, name='Driver One', model='car_model',
                                    connected=True))
        ac_bridge.T['0']['pen'] = 45
        ac_bridge.cmd({'a': 'pen_clear', 'c': '0'})
        self.assertEqual(ac_bridge.T['0']['pen'], 0)

    def test_lap_window_miss_is_penalized_once_and_late_stop_counts(self):
        ac_bridge.C.update(mode='laps', stops=2, Smin=0.1, windowMin=3, windowMax=7,
                           pit=120, tol=10, pen=15, missedPen=30)
        ac_bridge.SESSION['mode'] = 'laps'
        ac_bridge.R.update(run=True, base=0, t0=time.monotonic())
        ac_bridge.register_car(dict(id=0, name='Driver One', model='car_model',
                                    connected=True))
        team = ac_bridge.T['0']
        team.update(lap=7, stintStartLap=0)
        with patch.object(ac_bridge, 'el', return_value=10):
            ac_bridge.state()
            ac_bridge.state()
        self.assertEqual(team['pen'], 30)
        self.assertTrue(team['stintWindowMissed'])
        ac_bridge.pit_in(team, 10)
        ac_bridge.pit_out(team, 130)
        self.assertEqual(team['completedStops'], 1)
        self.assertEqual(team['pen'], 30)

    def test_timed_window_is_relative_to_each_stint(self):
        ac_bridge.C.update(mode='timed', N=2, Smin=1, Smax=10,
                           windowMin=3, windowMax=7, pit=120, tol=10, pen=15)
        ac_bridge.SESSION['mode'] = 'timed'
        ac_bridge.register_car(dict(id=0, name='Driver One', model='car_model',
                                    connected=True))
        team = ac_bridge.T['0']
        ac_bridge.pit_in(team, 120)
        ac_bridge.pit_out(team, 240)
        self.assertEqual(team['completedStops'], 0)
        self.assertEqual(team['pen'], 0)

        ac_bridge.pit_in(team, 420)
        ac_bridge.pit_out(team, 540)
        self.assertEqual(team['completedStops'], 1)
        self.assertEqual(team['pen'], 0)

    def test_extra_stop_after_required_count_does_not_miss_another_window(self):
        ac_bridge.C.update(mode='laps', stops=1, windowMin=3, windowMax=7)
        ac_bridge.SESSION['mode'] = 'laps'
        ac_bridge.R.update(run=True, base=0, t0=time.monotonic())
        ac_bridge.register_car(dict(id=0, name='Driver One', model='car_model',
                                    connected=True))
        team = ac_bridge.T['0']
        team.update(completedStops=1, lap=20, stintStartLap=10)
        with patch.object(ac_bridge, 'el', return_value=10):
            ac_bridge.state()
        self.assertEqual(team['pen'], 0)
        self.assertFalse(team['stintWindowMissed'])

    def test_pit_lane_duration_penalty_uses_configured_target_and_tolerance(self):
        ac_bridge.C.update(mode='laps', stops=1, Smin=0.1, windowMin=3, windowMax=7,
                           pit=120, tol=10, pen=15)
        ac_bridge.SESSION['mode'] = 'laps'
        ac_bridge.register_car(dict(id=0, name='Driver One', model='car_model',
                                    connected=True))
        team = ac_bridge.T['0']
        team.update(lap=2, stintStartLap=0)
        ac_bridge.pit_in(team, 60)
        ac_bridge.pit_out(team, 160)
        self.assertEqual(team['pen'], 30)
        self.assertEqual(team['completedStops'], 1)

    def test_longer_pit_stop_is_not_penalised(self):
        ac_bridge.C.update(mode='laps', stops=1, Smin=0.1, windowMin=3, windowMax=7, pit=120, pitPen=15, pitStep=10)
        ac_bridge.SESSION['mode'] = 'laps'
        ac_bridge.register_car(dict(id=0, name='Driver One', model='m', connected=True))
        team = ac_bridge.T['0']
        team.update(lap=2, stintStartLap=0)
        ac_bridge.pit_in(team, 60)
        ac_bridge.pit_out(team, 400)
        self.assertEqual(team['pen'], 0)

    def test_entry_list_hides_unlisted_and_manual_hide(self):
        ac_bridge.C['teams'] = '0;Team A;A\n1;Team B;B'
        ac_bridge.build()
        ac_bridge.apply_local_sample(dict(status=2, session=ac_bridge.SESSION_RACE, session_time_left=0,
                                          in_pit_lane=False, active_cars=3, player_car_id=0,
                                          car_model='m', player_name='A', track='t', track_config='',
                                          number_of_laps=0, completed_laps=0, packet_id=1), {})
        roster = [dict(id=i, name=n, model='m', inPitLane=False, inPitBox=False, lap=0)
                  for i, n in ((0, 'A'), (1, 'B'), (7, 'Steward'))]
        ac_bridge.apply_local_roster(roster)
        self.assertEqual([t['c'] for t in ac_bridge.state()['teams']], ['0', '1'])
        ac_bridge.cmd(dict(a='hide', c='1'))
        self.assertEqual([t['c'] for t in ac_bridge.state()['teams']], ['0'])
        ac_bridge.cmd(dict(a='unhide', c='1'))
        self.assertEqual(len(ac_bridge.state()['teams']), 2)
        roster[0]['pos'], roster[1]['pos'] = 2, 1
        ac_bridge.apply_local_roster(roster)
        self.assertEqual([t['c'] for t in ac_bridge.state()['teams']], ['1', '0'])

    def test_calibration_requires_fresh_server_position(self):
        with self.assertRaisesRegex(RuntimeError, 'UDP_PLUGIN_ADDRESS'):
            ac_bridge.wait_for_position(9, {}, timeout=0)

    def test_calibration_rejects_stale_coordinates(self):
        stale = {9: (1.0, 2.0, time.monotonic() - 3)}
        with self.assertRaisesRegex(RuntimeError, 'UDP_PLUGIN_ADDRESS'):
            ac_bridge.wait_for_position(9, stale, timeout=0)

    def test_local_shared_memory_drives_stint_clock_roster_and_pit_lane(self):
        sample = dict(status=2, session=ac_bridge.SESSION_RACE, session_time_left=44 * 60,
                      in_pit_lane=False, active_cars=8, player_car_id=0,
                      car_model='car_model', player_name='Local Driver',
                      track='local_track', track_config='layout', number_of_laps=0,
                      completed_laps=0, packet_id=1)
        inside = {}
        ac_bridge.apply_local_sample(sample, inside)
        self.assertEqual(ac_bridge.R['source'], 'client')
        self.assertEqual(ac_bridge.participant_count(), 8)
        self.assertEqual(ac_bridge.SESSION['track'], 'local_track')
        self.assertFalse(ac_bridge.R['run'])
        self.assertLess(ac_bridge.el(), 5)
        self.assertTrue(ac_bridge.apply_local_session_state(True, False, 0))
        self.assertTrue(ac_bridge.R['run'])

        with patch.object(ac_bridge, 'el', side_effect=lambda: ac_bridge.R['base']):
            ac_bridge.R['base'] = 100.0
            sample.update(in_pit_lane=True)
            ac_bridge.apply_local_sample(sample, inside)
            self.assertTrue(ac_bridge.T['0']['pit'])
            ac_bridge.R['base'] = 280.0
            sample.update(session_time_left=41 * 60, in_pit_lane=False)
            ac_bridge.apply_local_sample(sample, inside)
        self.assertFalse(ac_bridge.T['0']['pit'])
        self.assertEqual(ac_bridge.T['0']['i'], 1)

    def test_local_pit_detection_combines_pit_lane_and_pit_box_flags(self):
        sample = dict(status=2, session=ac_bridge.SESSION_RACE, session_time_left=44 * 60,
                      in_pit_lane=False, in_pit=False, active_cars=1, player_car_id=0,
                      car_model='car_model', player_name='Local Driver',
                      track='local_track', track_config='layout', number_of_laps=0,
                      completed_laps=0, packet_id=1)
        inside = {}
        ac_bridge.apply_local_sample(sample, inside)
        self.assertTrue(ac_bridge.apply_local_session_state(True, False, 0))
        with patch.object(ac_bridge, 'el', side_effect=lambda: ac_bridge.R['base']):
            ac_bridge.R['base'] = 100.0
            sample.update(in_pit=True, packet_id=2)
            ac_bridge.apply_local_sample(sample, inside)
            self.assertTrue(ac_bridge.T['0']['pit'])
            ac_bridge.R['base'] = 200.0
            sample.update(in_pit=False, packet_id=3)
            ac_bridge.apply_local_sample(sample, inside)
        self.assertFalse(ac_bridge.T['0']['pit'])
        self.assertEqual(ac_bridge.T['0']['i'], 1)

    def test_local_pit_entry_does_not_count_starting_inside_the_pits(self):
        sample = dict(status=2, session=ac_bridge.SESSION_RACE, session_time_left=0,
                      in_pit_lane=True, in_pit=False, active_cars=1, player_car_id=0,
                      car_model='car_model', player_name='Local Driver',
                      track='local_track', track_config='layout', number_of_laps=10,
                      completed_laps=0, packet_id=1)
        inside = {}
        ac_bridge.apply_local_sample(sample, inside)
        self.assertFalse(ac_bridge.T['0']['pit'])
        self.assertTrue(ac_bridge.apply_local_session_state(True, False, 0))
        sample.update(in_pit_lane=False, packet_id=2)
        ac_bridge.apply_local_sample(sample, inside)
        self.assertFalse(ac_bridge.T['0']['pit'])
        sample.update(in_pit_lane=True, packet_id=3)
        ac_bridge.apply_local_sample(sample, inside)
        self.assertTrue(ac_bridge.T['0']['pit'])

    def test_direct_local_pit_signal_counts_one_continuous_pit_visit(self):
        sample = dict(status=2, session=ac_bridge.SESSION_RACE, session_time_left=0,
                      in_pit_lane=False, active_cars=1, player_car_id=0,
                      car_model='car_model', player_name='Local Driver',
                      track='local_track', track_config='layout', number_of_laps=10,
                      completed_laps=0, packet_id=1)
        ac_bridge.apply_local_sample(sample, {})
        self.assertTrue(ac_bridge.apply_local_session_state(True, False, 0))
        ac_bridge.SESSION['mode'] = 'laps'
        with patch.object(ac_bridge, 'el', side_effect=[100.0, 280.0]):
            self.assertTrue(ac_bridge.apply_local_pit_state(None, False))
            self.assertFalse(ac_bridge.T['0']['pit'])
            self.assertTrue(ac_bridge.apply_local_pit_state(None, True))
            self.assertTrue(ac_bridge.apply_local_pit_state(None, True))
            self.assertTrue(ac_bridge.T['0']['pit'])
            self.assertTrue(ac_bridge.apply_local_pit_state(None, False))
        team = ac_bridge.T['0']
        self.assertFalse(team['pit'])
        self.assertAlmostEqual(team['pit_total'], 180, places=3)
        self.assertEqual(team['i'], 0)

    def test_direct_local_pit_signal_ignores_another_car(self):
        ac_bridge.register_car(dict(id=0, name='Local Driver', model='car_model',
                                    connected=True, is_player=True))
        ac_bridge.R.update(source='client', playerCarId=0, run=True)
        self.assertFalse(ac_bridge.apply_local_pit_state(1, True))
        self.assertIsNone(ac_bridge.R['localPitLane'])

    def test_csp_roster_adds_all_active_cars_and_filters_control_car(self):
        ac_bridge.C['teams'] = ''
        ac_bridge.build()
        sample = dict(status=2, session=ac_bridge.SESSION_RACE, session_time_left=0,
                      in_pit_lane=False, active_cars=3, player_car_id=0,
                      car_model='car_zero', player_name='Local Driver',
                      track='local_track', track_config='layout', number_of_laps=10,
                      completed_laps=0, packet_id=1)
        ac_bridge.apply_local_sample(sample, {})
        roster = [
            dict(id=0, name='Local Driver', model='car_zero', inPitLane=False,
                 inPitBox=False, lap=1),
            dict(id=1, name='AI Driver', model='car_one', inPitLane=False,
                 inPitBox=False, lap=2),
            dict(id=2, name='Race Control', model='control_car', inPitLane=False,
                 inPitBox=False, lap=0),
        ]
        self.assertEqual(ac_bridge.apply_local_roster(roster), 3)
        state = ac_bridge.state()
        self.assertEqual(state['source'], 'client')
        self.assertEqual(state['rosterCars'], 3)
        self.assertEqual(state['participants'], 2)
        self.assertEqual([team['c'] for team in state['teams']], ['0', '1'])
        self.assertEqual(ac_bridge.T['1']['p'], ['AI Driver'])
        self.assertEqual(ac_bridge.apply_local_roster(roster[:2]), 2)
        self.assertEqual(ac_bridge.state()['participants'], 2)
        self.assertEqual(ac_bridge.state()['rosterCars'], 2)
        self.assertEqual([team['c'] for team in ac_bridge.state()['teams']], ['0', '1'])

    def test_csp_roster_rejects_impossible_lap_count(self):
        sample = dict(status=2, session=ac_bridge.SESSION_RACE, session_time_left=0,
                      in_pit_lane=False, active_cars=1, player_car_id=0,
                      car_model='car_zero', player_name='Local Driver',
                      track='local_track', track_config='layout', number_of_laps=10,
                      completed_laps=0, packet_id=1)
        ac_bridge.apply_local_sample(sample, {})
        with self.assertRaisesRegex(ValueError, 'lap must be an integer'):
            ac_bridge.apply_local_roster([
                dict(id=0, name='Local Driver', model='car_zero',
                     inPitLane=False, inPitBox=False, lap=11528)])

    def test_root_serves_v3_page_when_installed_filename_is_missing(self):
        server = ThreadingHTTPServer(('127.0.0.1', 0), ac_bridge.H)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with urllib.request.urlopen(
                    f'http://127.0.0.1:{server.server_port}/', timeout=2) as response:
                page = response.read()
            self.assertIn(b'<title>Pit Wall</title>', page)
            self.assertIn(b'function updateWindowLabels()', page)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_local_player_named_race_control_stays_visible_after_roster_sync(self):
        ac_bridge.C['teams'] = ''
        ac_bridge.build()
        sample = dict(status=2, session=ac_bridge.SESSION_RACE, session_time_left=0,
                      in_pit_lane=False, active_cars=2, player_car_id=0,
                      car_model='car_zero', player_name='Race Controll',
                      track='local_track', track_config='layout', number_of_laps=4,
                      completed_laps=0, packet_id=1)
        ac_bridge.apply_local_sample(sample, {})
        roster = [
            dict(id=0, name='Race Controll', model='car_zero', inPitLane=False,
                 inPitBox=False, lap=0),
            dict(id=1, name='AI Driver', model='car_one', inPitLane=False,
                 inPitBox=False, lap=0),
        ]
        ac_bridge.apply_local_roster(roster)
        self.assertFalse(ac_bridge.CARS['0']['special'])
        self.assertEqual(ac_bridge.T['0']['n'], 'car_zero')
        self.assertEqual([team['c'] for team in ac_bridge.state()['teams']], ['0', '1'])
        self.assertEqual(ac_bridge.participant_count(), 2)
        sample['packet_id'] += 1
        ac_bridge.apply_local_sample(sample, {})
        self.assertFalse(ac_bridge.CARS['0']['special'])
        self.assertEqual(ac_bridge.T['0']['n'], 'car_zero')
        self.assertEqual([team['c'] for team in ac_bridge.state()['teams']], ['0', '1'])
        self.assertEqual(ac_bridge.participant_count(), 2)

    def test_local_roster_post_accepts_car_list(self):
        ac_bridge.C['teams'] = ''
        ac_bridge.build()
        server = ThreadingHTTPServer(('127.0.0.1', 0), ac_bridge.H)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            payload = json.dumps({'cars': [
                dict(id=0, name='Local Driver', model='car_zero',
                     inPitLane=False, inPitBox=False, lap=0),
                dict(id=1, name='AI Driver', model='car_one',
                     inPitLane=False, inPitBox=False, lap=0),
            ]}).encode('utf-8')
            request = urllib.request.Request(
                f'http://127.0.0.1:{server.server_port}/local/roster',
                data=payload, headers={'Content-Type': 'application/json'}, method='POST')
            with urllib.request.urlopen(request, timeout=2) as response:
                result = json.loads(response.read().decode('utf-8'))
            self.assertEqual(result, {'ok': True, 'cars': 2})
            self.assertEqual(ac_bridge.R['localRosterRequests'], 1)
            self.assertEqual(ac_bridge.R['localRosterUpdates'], 1)
            self.assertEqual([team['c'] for team in ac_bridge.state()['teams']], ['0', '1'])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_csp_roster_counts_whole_pit_lane_visit_once(self):
        sample = dict(status=2, session=ac_bridge.SESSION_RACE, session_time_left=0,
                      in_pit_lane=False, active_cars=1, player_car_id=0,
                      car_model='car_zero', player_name='Local Driver',
                      track='local_track', track_config='layout', number_of_laps=10,
                      completed_laps=0, packet_id=1)
        ac_bridge.apply_local_sample(sample, {})
        ac_bridge.SESSION['mode'] = 'laps'
        ac_bridge.apply_local_roster([
            dict(id=0, name='Local Driver', model='car_zero', inPitLane=False,
                 inPitBox=False, lap=0)])
        ac_bridge.apply_local_session_state(True, False, 0)
        for elapsed, lane, box in ((10, True, False), (40, True, True),
                                   (100, False, True), (190, False, False)):
            ac_bridge.R['base'] = elapsed
            ac_bridge.apply_local_roster([
                dict(id=0, name='Local Driver', model='car_zero', inPitLane=lane,
                     inPitBox=box, lap=1)])
        team = ac_bridge.T['0']
        self.assertFalse(team['pit'])
        self.assertAlmostEqual(team['pit_total'], 180, places=3)
        self.assertEqual(team['i'], 0)

    def test_csp_roster_does_not_count_initial_grid_pit_as_a_stop(self):
        sample = dict(status=2, session=ac_bridge.SESSION_RACE, session_time_left=0,
                      in_pit_lane=True, active_cars=1, player_car_id=0,
                      car_model='car_zero', player_name='Local Driver',
                      track='local_track', track_config='layout', number_of_laps=10,
                      completed_laps=0, packet_id=1)
        ac_bridge.apply_local_sample(sample, {})
        ac_bridge.apply_local_roster([
            dict(id=0, name='Local Driver', model='car_zero', inPitLane=True,
                 inPitBox=False, lap=0)])
        ac_bridge.apply_local_session_state(True, False, 0)
        ac_bridge.apply_local_roster([
            dict(id=0, name='Local Driver', model='car_zero', inPitLane=False,
                 inPitBox=False, lap=0)])
        self.assertFalse(ac_bridge.T['0']['pit'])
        self.assertEqual(ac_bridge.T['0']['pit_total'], 0)
        self.assertEqual(ac_bridge.T['0']['i'], 0)

    def test_invalid_csp_roster_is_rejected_without_partial_updates(self):
        with self.assertRaisesRegex(ValueError, 'duplicate car id'):
            ac_bridge.apply_local_roster([
                dict(id=1, name='Driver A', model='car_a', inPitLane=False,
                     inPitBox=False, lap=0),
                dict(id=1, name='Driver B', model='car_b', inPitLane=False,
                     inPitBox=False, lap=0),
            ])
        self.assertEqual(ac_bridge.R['source'], 'waiting')
        self.assertEqual(ac_bridge.state()['teams'], [])

    def test_local_timed_session_keeps_configured_duration_and_actual_remaining_time(self):
        sample = dict(status=2, session=ac_bridge.SESSION_RACE, session_time_left=9 * 60,
                      in_pit_lane=False, active_cars=8, player_car_id=0,
                      car_model='car_model', player_name='Local Driver',
                      track='local_track', track_config='layout', number_of_laps=0,
                      completed_laps=0, packet_id=1)
        ac_bridge.apply_local_sample(sample, {})
        self.assertEqual(ac_bridge.C['T'], 45)
        self.assertEqual(ac_bridge.SESSION['timeLeft'], 9 * 60)
        self.assertFalse(ac_bridge.R['run'])
        self.assertLess(ac_bridge.el(), 5)
        sample.update(session_time_left=8 * 60, packet_id=2)
        ac_bridge.apply_local_sample(sample, {})
        self.assertEqual(ac_bridge.C['T'], 45)
        self.assertEqual(ac_bridge.SESSION['timeLeft'], 8 * 60)
        self.assertFalse(ac_bridge.R['run'])
        self.assertLess(ac_bridge.el(), 5)

    def test_local_timed_session_normalizes_millisecond_clock_and_uses_it_for_finish(self):
        ac_bridge.C.update(N=1)
        sample = dict(status=2, session=ac_bridge.SESSION_RACE, session_time_left=0,
                      in_pit_lane=False, active_cars=1, player_car_id=0,
                      car_model='car_model', player_name='Local Driver',
                      track='local_track', track_config='layout', number_of_laps=0,
                      completed_laps=0, packet_id=1)
        ac_bridge.apply_local_sample(sample, {})
        sample.update(session_time_left=691704, packet_id=2)
        ac_bridge.apply_local_sample(sample, {})
        self.assertAlmostEqual(ac_bridge.SESSION['timeLeft'], 691.704)
        self.assertEqual(ac_bridge.C['T'], 45)
        self.assertAlmostEqual(ac_bridge.state()['teams'][0]['big'], 691.704)
        sample.update(session_time_left=680000, packet_id=3)
        ac_bridge.apply_local_sample(sample, {})
        self.assertAlmostEqual(ac_bridge.SESSION['timeLeft'], 680)

    def test_invalid_local_clock_uses_configured_finish_time(self):
        ac_bridge.C.update(N=1)
        sample = dict(status=2, session=ac_bridge.SESSION_RACE, session_time_left=100_000_000,
                      in_pit_lane=False, active_cars=1, player_car_id=0,
                      car_model='car_model', player_name='Local Driver',
                      track='local_track', track_config='layout', number_of_laps=0,
                      completed_laps=0, packet_id=1)
        ac_bridge.apply_local_sample(sample, {})
        self.assertIsNone(ac_bridge.SESSION['timeLeft'])
        self.assertEqual(ac_bridge.state()['teams'][0]['big'], 45 * 60)

    def test_lap_based_local_session_displays_track_and_pit_time(self):
        sample = dict(status=2, session=ac_bridge.SESSION_RACE, session_time_left=0,
                      in_pit_lane=False, active_cars=10, player_car_id=0,
                      car_model='car_model', player_name='Race Controll',
                      track='local_track', track_config='layout', number_of_laps=4,
                      completed_laps=1, packet_id=10)
        inside = {}
        ac_bridge.apply_local_sample(sample, inside)
        self.assertEqual(ac_bridge.SESSION['mode'], 'laps')
        self.assertEqual(ac_bridge.SESSION['laps'], 4)
        self.assertEqual(ac_bridge.R['source'], 'client')
        self.assertEqual(ac_bridge.participant_count(), 10)
        self.assertEqual(len(ac_bridge.state()['teams']), 1)
        self.assertEqual(ac_bridge.state()['teams'][0]['lap'], 1)
        self.assertFalse(ac_bridge.R['run'])
        self.assertTrue(ac_bridge.apply_local_session_state(True, False, 0))
        self.assertTrue(ac_bridge.R['run'])
        self.assertLess(ac_bridge.el(), 5)

        sample.update(packet_id=11, in_pit_lane=True)
        ac_bridge.apply_local_sample(sample, inside)
        self.assertTrue(ac_bridge.T['0']['pit'])
        ac_bridge.R['base'] = 65
        sample.update(packet_id=12, in_pit_lane=False, completed_laps=2)
        ac_bridge.apply_local_sample(sample, inside)
        team = ac_bridge.state()['teams'][0]
        self.assertFalse(ac_bridge.T['0']['pit'])
        self.assertEqual(ac_bridge.T['0']['i'], 0)
        self.assertEqual(ac_bridge.T['0']['pen'], 180)
        self.assertGreaterEqual(team['pitTime'], 64)
        self.assertGreaterEqual(team['trackTime'], 0)
        self.assertEqual(team['totalLaps'], 4)

    def test_paused_lap_session_freezes_clock_without_clearing_state(self):
        sample = dict(status=2, session=ac_bridge.SESSION_RACE, session_time_left=0,
                      in_pit_lane=False, active_cars=8, player_car_id=0,
                      car_model='car_model', player_name='Local Driver',
                      track='local_track', track_config='layout', number_of_laps=4,
                      completed_laps=1, packet_id=10)
        inside = {}
        ac_bridge.apply_local_sample(sample, inside)
        ac_bridge.apply_local_session_state(True, False, 0)
        time.sleep(0.02)
        ac_bridge.apply_local_session_state(True, True, 0)
        paused_elapsed = ac_bridge.el()
        sample.update(status=1, packet_id=11)
        ac_bridge.apply_local_sample(sample, inside)
        time.sleep(0.02)
        ac_bridge.apply_local_sample(sample, inside)
        self.assertFalse(ac_bridge.R['run'])
        self.assertEqual(ac_bridge.R['source'], 'client')
        self.assertAlmostEqual(ac_bridge.el(), paused_elapsed, places=3)
        ac_bridge.apply_local_session_state(True, False, 0)
        self.assertTrue(ac_bridge.R['run'])

    def test_local_race_clock_waits_for_green_and_resets_for_next_session(self):
        sample = dict(status=2, session=ac_bridge.SESSION_RACE, session_time_left=60,
                      in_pit_lane=False, active_cars=1, player_car_id=0,
                      car_model='car_model', player_name='Local Driver',
                      track='local_track', track_config='layout', number_of_laps=0,
                      completed_laps=0, packet_id=1)
        ac_bridge.apply_local_sample(sample, {})
        self.assertFalse(ac_bridge.R['run'])
        self.assertTrue(ac_bridge.apply_local_session_state(False, False, 0))
        self.assertFalse(ac_bridge.R['run'])
        ac_bridge.apply_local_session_state(True, False, 0)
        time.sleep(0.02)
        self.assertGreater(ac_bridge.el(), 0)
        ac_bridge.apply_local_session_state(True, False, 1)
        self.assertAlmostEqual(ac_bridge.el(), 0, places=3)
        self.assertTrue(ac_bridge.R['run'])

    def test_invalid_local_participant_count_cannot_become_telemetry_count(self):
        sample = dict(status=2, session=ac_bridge.SESSION_RACE, session_time_left=60,
                      in_pit_lane=False, active_cars=1112110037, player_car_id=0,
                      car_model='car_model', player_name='Local Driver',
                      track='local_track', track_config='layout', number_of_laps=0,
                      completed_laps=0, packet_id=1)
        ac_bridge.apply_local_sample(sample, {})
        self.assertEqual(ac_bridge.participant_count(), 1)

    def test_invalid_local_car_id_is_rejected(self):
        sample = dict(status=2, session=ac_bridge.SESSION_RACE, session_time_left=60,
                      in_pit_lane=False, active_cars=10, player_car_id=1112110037,
                      car_model='car_model', player_name='Local Driver',
                      track='local_track', track_config='layout', number_of_laps=0,
                      completed_laps=0, packet_id=1)
        ac_bridge.apply_local_sample(sample, {})
        self.assertEqual(ac_bridge.R['source'], 'waiting')
        self.assertEqual(ac_bridge.state()['teams'], [])

    def test_stale_local_session_clear_removes_old_clock_and_roster(self):
        sample = dict(status=2, session=ac_bridge.SESSION_RACE, session_time_left=60,
                      in_pit_lane=False, active_cars=8, player_car_id=0,
                      car_model='car_model', player_name='Local Driver',
                      track='local_track', track_config='layout', number_of_laps=0,
                      completed_laps=0, packet_id=1)
        ac_bridge.apply_local_sample(sample, {})
        ac_bridge.clear_live_session()
        self.assertEqual(ac_bridge.R['source'], 'waiting')
        self.assertFalse(ac_bridge.R['run'])
        self.assertEqual(ac_bridge.participant_count(), 0)
        self.assertEqual(ac_bridge.state()['teams'], [])

    def test_zero_remaining_lapless_local_race_waits_for_green(self):
        sample = dict(status=2, session=ac_bridge.SESSION_RACE, session_time_left=0,
                      in_pit_lane=False, active_cars=8, player_car_id=0,
                      car_model='car_model', player_name='Local Driver',
                      track='local_track', track_config='layout', number_of_laps=0,
                      completed_laps=0, packet_id=1)
        ac_bridge.apply_local_sample(sample, {})
        self.assertFalse(ac_bridge.R['run'])
        self.assertLess(ac_bridge.el(), 5)

    def test_shared_memory_reader_rejects_corrupt_counts_and_uses_static_fallback(self):
        graphics = ac_shared_memory.Graphics()
        graphics.status = 2
        graphics.packet_id = 100
        graphics.session = ac_bridge.SESSION_RACE
        graphics.active_cars = 1112110037
        graphics.player_car_id = 1112110037
        graphics.car_id = 3
        graphics.number_of_laps = 12
        graphics.completed_laps = 2
        graphics.is_in_pit = 1
        graphics.is_in_pit_lane = 0
        static = ac_shared_memory.Static()
        static.num_cars = 10
        static.track = 'local_track'
        static.car_model = 'car_model'
        pages = {'graphics': graphics, 'static': static}
        with patch.object(ac_shared_memory, '_read_page', side_effect=lambda name, _type: pages[name]):
            sample = ac_shared_memory.read()
        self.assertEqual(sample['active_cars'], 10)
        self.assertEqual(sample['player_car_id'], 3)
        self.assertEqual(sample['number_of_laps'], 12)
        self.assertEqual(sample['completed_laps'], 2)
        self.assertTrue(sample['in_pit'])
        self.assertFalse(sample['in_pit_lane'])
        self.assertEqual(sample['packet_id'], 100)
        graphics.active_cars = 2
        graphics.completed_laps = 11528
        with patch.object(ac_shared_memory, '_read_page', side_effect=lambda name, _type: pages[name]):
            sample = ac_shared_memory.read()
        self.assertEqual(sample['active_cars'], 10)
        self.assertEqual(sample['completed_laps'], 0)

    def test_shared_memory_offsets_match_ac_sdk_prefix(self):
        self.assertEqual(ac_shared_memory.Graphics.is_in_pit.offset, 160)
        self.assertEqual(ac_shared_memory.Graphics.is_in_pit_lane.offset, 1000)
        self.assertEqual(ac_shared_memory.Graphics.player_car_id.offset, 980)
        self.assertEqual(ac_shared_memory.Static.car_model.offset, 68)
        self.assertEqual(ac_shared_memory.Static.track_configuration.offset, 524)

    def test_auto_mode_is_default_and_client_mode_is_available(self):
        self.assertEqual(ac_bridge.build_parser().parse_args([]).mode, 'auto')
        self.assertEqual(ac_bridge.build_parser().parse_args(['--mode', 'client']).mode, 'client')


if __name__ == '__main__':
    unittest.main()
