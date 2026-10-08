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
