import json
import unittest
from src.facts import extract, sensor_speed
from src.validator import validate
from src.writer_template import write
from src.episodes import split_intervals, build_episodes
import test_dashboard
from unittest.mock import patch

class RulesTests(unittest.TestCase):
    def rows(self):
        return [dict(source_row_id=i, _t=1790859480000+i*1000, event_type='Brake',
                     m_speeds_values_1=20-i, m_speeds_values_2=22-i, m_speeds_values_3=250,
                     speed=300, m_speed_mode=-13, m_speed_mode_driver_fb=-5,handle='cpilot',
                     is_emergency_brake_fb=False,m_warn_level=255 if i==2 else 0) for i in range(5)]

    def test_sensors_feedback_causes_and_all_rows(self):
        rows=self.rows(); facts=extract(rows)
        self.assertEqual(sensor_speed(rows[0]),21)
        self.assertEqual(facts['meta']['processed_rows'],5)
        self.assertEqual(next(f for f in facts['facts'] if f['kind']=='system_brake')['causes'],[])
        self.assertTrue(any(f['kind']=='flag_off_is_emergency_brake_fb' for f in facts['facts']))
        rows[2].pop('is_emergency_brake_fb')
        self.assertFalse(any(f['kind']=='flag_off_is_emergency_brake_fb' for f in extract(rows)['facts']))
        self.assertTrue(validate(write(facts),facts)['ok'])

    def test_validator_rejects_unsupported_claims(self):
        facts=extract(self.rows()); base=write(facts)
        for suffix in [' Причина — пешеход.', ' Экстренный тормоз включён.', ' Команда -13.', ' Скорость 900 км/ч.']:
            report=json.loads(json.dumps(base));report['statements'][0]['text']+=suffix
            self.assertFalse(validate(report,facts)['ok'],suffix)

    def test_intervals_partition_boundaries_midnight_and_limits(self):
        start=1790888390000
        rows=[{'t':start+i*1000,'id':i,'event':'Brake'} for i in range(21602)]
        for size in [30,60,1800,10800]:
            episodes=split_intervals(rows,start,rows[-1]['t'],size)
            self.assertEqual(sum(e['records'] for e in episodes),len(rows))
            self.assertTrue(all(30000<=e['end']-e['start']<=10800000 for e in episodes))
            self.assertEqual(episodes[0]['start'],start)
            self.assertEqual(episodes[-1]['end'],rows[-1]['t'])
            self.assertTrue(all(a['end']==b['start'] for a,b in zip(episodes,episodes[1:])))
        for size in [29,10801,float('nan')]:
            with self.assertRaises(ValueError):split_intervals(rows,start,rows[-1]['t'],size)
        single=split_intervals(rows,start,start,30)
        self.assertEqual(single[0]['end'],start)
        self.assertEqual(single[0]['records'],1)
        small=split_intervals(rows,start,start+45000,30)
        self.assertEqual(sum(e['records'] for e in small),46)

    def test_brake_merge_fifteen_seconds(self):
        rows=[{'t':i,'id':n,'event':'Brake'} for n,i in enumerate([0,14000,30000])]
        self.assertEqual([e['records'] for e in build_episodes(rows)],[2,1])

class UploadTests(unittest.TestCase):
    setUp=test_dashboard.DashboardTests.setUp
    tearDown=test_dashboard.DashboardTests.tearDown
    def test_csv_upload_all_rows_and_report_interval_identity(self):
        from datetime import datetime,timedelta
        import csv,io,time
        stream=io.StringIO();writer=csv.DictWriter(stream,fieldnames=['timestamp','event_type','m_speeds_values_1','m_speeds_values_2'])
        writer.writeheader()
        for i in range(121):writer.writerow({'timestamp':(datetime.fromisoformat('2026-10-01T23:59:00+03:00')+timedelta(seconds=i)).isoformat(),'event_type':'Brake' if i==91 else 'Track','m_speeds_values_1':20,'m_speeds_values_2':22})
        with patch('src.ai_jobs.connection_status',return_value={'ready':False,'message':'test'}):
            result=self.dashboard.upload_csv(stream.getvalue().encode(),'полная.csv')
            self.assertEqual(result['analysis']['processed_rows'],121)
            params={'trip':[result['trip']],'view':['intervals'],'segment_seconds':['30']}
            episodes=self.dashboard.overview(params)['episodes'];self.assertEqual(len(episodes),4)
            self.assertEqual(sum(e['records'] for e in episodes),121)
            for e in episodes:
                report=self.dashboard.ai_result({**params,'episode':[e['id']]})['report']
                self.assertEqual(report['episode_start'],e['start']);self.assertEqual(report['episode_end'],e['end'])
                self.assertTrue(report['validation']['ok'])
            self.dashboard.ai.executor.submit(lambda:None).result(timeout=3)
        with self.assertRaises(ValueError):self.dashboard.upload_csv(b'bad,data\n1,2\n','bad.csv')
