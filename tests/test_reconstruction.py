import unittest
from src.reconstruction import build_reconstruction
from src.prepare import normalize_json
from app import Dashboard
import test_dashboard

class ReconstructionTests(unittest.TestCase):
    def row(self,index,**fields):
        row=normalize_json({'timestamp':f'2026-10-01T23:59:{index:02d}+03:00','event_type':'Track',**fields},{'file':'test.csv','record':index+1})
        row['id']=index
        return row

    def test_real_timestamps_coordinates_and_sensor_speed(self):
        rows=[self.row(i,latitude=59.9+i*.0001,longitude=30.4,m_speeds_values_1=20,m_speeds_values_2=22,speed=300) for i in range(2)]
        episode={'id':1,'start':rows[0]['t'],'end':rows[1]['t']}
        result=build_reconstruction(rows,episode)
        self.assertEqual(len(result['frames']),2)
        self.assertEqual(result['frames'][1]['t']-result['frames'][0]['t'],1000)
        self.assertEqual(result['frames'][0]['speed'],21)
        self.assertEqual(result['frames'][0]['gps_speed'],300)
        self.assertEqual(result['frames'][0]['position'],[0,0])
        self.assertAlmostEqual(result['frames'][1]['position'][1],11.132,places=3)

    def test_map_origin_matches_reconstruction_projection(self):
        rows = [self.row(0), self.row(1, latitude=59.926138, longitude=30.428257),
                self.row(2, latitude=59.927138, longitude=30.430257)]
        result = build_reconstruction(rows, {'id': 1, 'start': rows[0]['t'], 'end': rows[-1]['t']})
        self.assertEqual(result['map_origin'], {'lat': 59.926138, 'lon': 30.428257})
        self.assertEqual(result['frames'][1]['position'], [0, 0])
        self.assertAlmostEqual(result['frames'][2]['position'][1], 111.32, places=5)
        self.assertIsNone(result['frames'][0]['position'])

    def test_map_origin_is_absent_without_gps(self):
        row = self.row(0)
        result = build_reconstruction([row], {'id': 1, 'start': row['t'], 'end': row['t']})
        self.assertIsNone(result['map_origin'])

    def test_unknown_signals_are_not_red_or_fake_coordinates(self):
        row=self.row(0,m_danger_obj_status='ProperlyWork',m_trafficlight_status='ProperlyWork')
        frame=build_reconstruction([row],{'id':1,'start':row['t'],'end':row['t']})['frames'][0]
        self.assertIsNone(frame['lat']);self.assertIsNone(frame['position']);self.assertIsNone(frame['object'])
        self.assertIsNone(frame['braking']);self.assertIsNone(frame['warning']);self.assertIsNone(frame['speed'])
        self.assertEqual(frame['light_color'],'unknown')

    def test_geo_feedback_object_and_explicit_light(self):
        row=self.row(0,geo='59.926138,30.428257',goal_obj_type='Ped',is_emergency_brake_fb='true',m_warn_level=255,traffic_light_color='green',left_turnsignal_on='true',is_loc_converged='false')
        result=build_reconstruction([row],{'id':1,'start':row['t'],'end':row['t']});frame=result['frames'][0]
        self.assertEqual(frame['lat'],59.926138);self.assertTrue(frame['braking']);self.assertTrue(frame['warning'])
        self.assertEqual(frame['light_color'],'green');self.assertEqual(frame['object'],'пешеход')
        self.assertTrue(frame['left_turn']);self.assertFalse(frame['localization']);self.assertEqual(len(result['events']),1)
        self.assertEqual(result['events'][0]['frame'],0)

    def test_sensor_progress_and_unknown_fallback(self):
        rows=[self.row(i,latitude=59.9+i*.0001,longitude=30.4,m_speeds_values_1=v,m_speeds_values_2=v) for i,v in enumerate([0,0,36])]
        result=build_reconstruction(rows,{'id':1,'start':rows[0]['t'],'end':rows[-1]['t']})
        self.assertEqual(result['paths'][0]['motion'],'sensors')
        self.assertEqual(result['frames'][0]['s'],0)
        self.assertEqual(result['frames'][1]['s'],0)
        self.assertAlmostEqual(result['frames'][2]['s'],result['paths'][0]['length'])
        rows[1]['evidence'].pop('m_speeds_values_1');rows[1]['evidence'].pop('m_speeds_values_2')
        fallback=build_reconstruction(rows,{'id':1,'start':rows[0]['t'],'end':rows[-1]['t']})
        self.assertEqual(fallback['paths'][0]['motion'],'gps')
        self.assertIsNone(fallback['frames'][1]['speed'])

    def test_gaps_and_missing_gps_never_join_paths(self):
        rows=[self.row(0,latitude=59.9,longitude=30.4),self.row(1),self.row(20,latitude=59.91,longitude=30.4),self.row(40,latitude=59.92,longitude=30.4)]
        result=build_reconstruction(rows,{'id':1,'start':rows[0]['t'],'end':rows[-1]['t']})
        self.assertEqual(len(result['paths']),3)
        self.assertIsNone(result['frames'][1]['path_segment'])
        self.assertEqual(len(result['gaps']),2)

    def test_reactions_stable_limits_and_overspeed(self):
        rows=[self.row(i,m_speeds_values_1=21,m_speeds_values_2=21,goal_speed=15,goal_obj_type='Unknown',m_speed_limit_act='ActuationAct',m_danger_obj_act='No',m_trafficlight_act='No',m_speed_mode=-5,handle='cpilot') for i in range(3)]
        result=build_reconstruction(rows,{'id':1,'start':rows[0]['t'],'end':rows[-1]['t']})
        self.assertEqual(result['frames'][0]['reactions']['speedlimit'],2)
        self.assertEqual(result['frames'][0]['system_action'],'brake')
        self.assertEqual(result['frames'][0]['limit'],15)
        self.assertEqual(len(result['over']),1)
        single=build_reconstruction(rows[:1],{'id':1,'start':rows[0]['t'],'end':rows[0]['t']})
        self.assertIsNone(single['frames'][0]['limit'])
        rows[1]['evidence']['goal_obj_type']='Ped'
        split=build_reconstruction(rows,{'id':1,'start':rows[0]['t'],'end':rows[-1]['t']})
        self.assertFalse(split['over'])

class ReconstructionAPITests(unittest.TestCase):
    setUp=test_dashboard.DashboardTests.setUp
    tearDown=test_dashboard.DashboardTests.tearDown
    def test_selected_interval_excludes_next_boundary_record(self):
        dataset=self.dashboard.datasets[self.trip]
        start,end=dataset['times'][0],dataset['times'][-1]
        key=f'interval:{int(start)}:{int(end)}:0'
        result=self.dashboard.reconstruction({'trip':[self.trip],'episode':[key]})
        self.assertEqual(result['episode']['start'],start)
        self.assertEqual(result['episode']['end'],end)
        self.assertTrue(all(start<=f['t']<end for f in result['frames']))
        inclusive=self.dashboard.reconstruction({'trip':[self.trip],'episode':[key[:-1]+'1']})
        self.assertEqual(len(inclusive['frames']),len(dataset['rows']))

    def test_event_episode_frames_are_exact_source_rows(self):
        episode=next(e for e in self.dashboard.datasets[self.trip]['episodes'] if e['type']=='Brake')
        result=self.dashboard.reconstruction({'trip':[self.trip],'episode':[str(episode['id'])]})
        self.assertEqual(result['frames'][0]['source_row_id'],episode['firstRecord'])
        self.assertEqual(result['frames'][0]['ref']['eventIndex'],0)
        self.assertEqual(result['frames'][-1]['t'],episode['end'])
