import datetime as dt
import json
import tempfile
import unittest
from unittest.mock import patch, Mock
from pathlib import Path
from scripts.update_qqq_wavetrend import daily_averages, publish, refresh_daily_if_needed, expected_daily_session
from scripts.research_nvda_wavetrend import NY, wavetrend, crossover_records


class QQQTests(unittest.TestCase):
    def setUp(self):
        self.now=dt.datetime(2026,11,5,3,tzinfo=NY)
        day=dt.date(2025,1,1)
        self.daily={'ticker':'QQQ','adjusted':True,'source':'test adjusted closes',
                    'bars':[{'date':(day+dt.timedelta(days=i)).isoformat(),'close':i+1} for i in range(220)]}

    def test_daily_windows_and_unfinished_date(self):
        self.daily['bars'].append({'date':'2026-11-05','close':99999})
        m=daily_averages(self.daily,self.now)
        self.assertEqual(m['sma50'],195.5)
        self.assertEqual(m['sma200'],120.5)
        self.assertEqual(m['price'],220)
        self.assertAlmostEqual(m['distanceSMA50Pct'],100*(220/195.5-1),places=4)

    def test_bad_daily_archive(self):
        for mutation in ('short','wrong','missing','duplicate'):
            d=json.loads(json.dumps(self.daily))
            if mutation=='short':d['bars']=d['bars'][-199:]
            if mutation=='wrong':d['ticker']='NVDA'
            if mutation=='missing':d['bars'][-1]['close']=None
            if mutation=='duplicate':d['bars'][-1]['date']=d['bars'][-2]['date']
            with self.assertRaises(ValueError):daily_averages(d,self.now)

    def test_publish_isolated_symbol_and_warmed_timeframes(self):
        source={'symbol':'QQQ','schemaVersion':2,'historicalDataEndET':'2026-11-04T19:55:00-05:00',
                'fetchErrors':[],'timeframes':{}}
        for hours in (4,8):
            candles=[]
            for i in range(160):
                start=dt.datetime(2025,1,1,4,tzinfo=NY)+dt.timedelta(hours=i*hours)
                c=100+i/10
                candles.append({'startET':start.isoformat(),'endET':(start+dt.timedelta(hours=hours)).isoformat(),
                                'open':c,'high':c+1,'low':c-1,'close':c})
            rows=wavetrend(candles)
            source['timeframes'][str(hours)+'h']={'candles':rows,'latest':rows[-1],
                'candleCount':len(rows),'crosses':crossover_records(rows)}
        with tempfile.TemporaryDirectory() as tmp:
            src,dst,daily,shadow=[Path(tmp)/n for n in ('source.json','public.json','daily.json','shadow.json')]
            src.write_text(json.dumps(source));daily.write_text(json.dumps(self.daily))
            before=src.read_bytes()
            result=publish(self.now,src,dst,daily,shadow)
            self.assertEqual(result['symbol'],'QQQ')
            self.assertEqual(result['movingAverages']['sma200'],120.5)
            self.assertTrue(all(len(v['candles'])==48 for v in result['timeframes'].values()))
            self.assertEqual(src.read_bytes(),before)
            source['symbol']='NVDA';src.write_text(json.dumps(source))
            with self.assertRaises(ValueError):publish(self.now,src,dst,daily,shadow)

    def test_retry_and_stale_publication(self):
        source={'symbol':'QQQ','schemaVersion':2,'historicalDataEndET':'2026-11-04T19:55:00-05:00',
                'fetchErrors':[],'timeframes':{}}
        for hours in (4,8):
            raw=[]
            for i in range(160):
                start=dt.datetime(2026,1,1,4,tzinfo=NY)+dt.timedelta(hours=i*hours)
                raw.append({'startET':start.isoformat(),'endET':(start+dt.timedelta(hours=hours)).isoformat(),
                            'open':100+i,'high':101+i,'low':99+i,'close':100+i})
            start=dt.datetime(2026,11,4,12,tzinfo=NY)
            raw.append({'startET':start.isoformat(),'endET':(start+dt.timedelta(hours=hours)).isoformat(),
                        'open':250,'high':260,'low':245,'close':255})
            rows=wavetrend(raw)
            source['timeframes'][str(hours)+'h']={'candles':rows,'latest':rows[-1],
                'candleCount':len(rows),'crosses':crossover_records(rows)}
        self.assertEqual(expected_daily_session(source,self.now),'2026-11-04')
        with tempfile.TemporaryDirectory() as tmp:
            src,dst,daily,shadow=[Path(tmp)/n for n in ('source.json','public.json','daily.json','shadow.json')]
            src.write_text(json.dumps(source));daily.write_text(json.dumps(self.daily))
            with patch('scripts.collect_daily_bars.collect') as collect:
                refresh_daily_if_needed(source,self.now,daily)
                self.assertEqual(collect.call_args.args,('QQQ',))
            result=publish(self.now,src,dst,daily,shadow)
            self.assertEqual(result['movingAveragesStatus']['status'],'stale')
            self.daily['bars'].append({'date':'2026-11-04','close':255})
            daily.write_text(json.dumps(self.daily))
            with patch('scripts.collect_daily_bars.collect') as collect:
                refresh_daily_if_needed(source,self.now,daily)
                collect.assert_not_called()
            result=publish(self.now,src,dst,daily,shadow)
            self.assertEqual(result['movingAveragesStatus']['status'],'current')
            self.assertEqual(result['movingAverages']['throughDate'],'2026-11-04')

    def test_shortened_session_is_complete_but_missing_interval_is_not(self):
        from scripts.qqq_session_candles import refresh_qqq_history
        source={'symbol':'QQQ','fetchErrors':[],'timeframes':{}}
        for tf in ('4h','8h'):
            rows=wavetrend([{'startET':self.now.isoformat(),'endET':self.now.isoformat(),
                            'open':100,'high':101,'low':99,'close':100} for i in range(150)])
            source['timeframes'][tf]={'candles':rows,'lastEndET':'2026-11-05T20:00:00-05:00'}
        bars=[]
        start=dt.datetime(2026,11,27,4,tzinfo=NY)
        for i in range(13*12):
            t=start+dt.timedelta(minutes=5*i)
            bars.append({'timestampET':t.isoformat(),'dateET':t.date().isoformat(),'hourET':t.hour,
                         'open':100,'high':101,'low':99,'close':100})
        calendar=Mock()
        calendar.sessions_in_range.return_value=[dt.datetime(2026,11,27)]
        calendar.session_close.return_value.to_pydatetime.return_value=dt.datetime(2026,11,27,13,tzinfo=NY)
        candidate,advanced=refresh_qqq_history(source,bars,self.now,calendar=calendar)
        self.assertTrue(advanced)
        for tf,count in [('4h',12),('8h',60)]:
            last=candidate['timeframes'][tf]['candles'][-1]
            self.assertEqual(last['endET'],'2026-11-27T17:00:00-05:00')
            self.assertEqual(last['underlying5mBars'],count)
            self.assertTrue(last['shortSession'])
        with self.assertRaises(ValueError):
            refresh_qqq_history(source,bars[:40]+bars[41:],self.now,calendar=calendar)


if __name__=='__main__':unittest.main()
