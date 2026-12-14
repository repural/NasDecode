"""QQQ historical candles with exchange-calendar shortened sessions."""
import datetime as dt
import json
from collections import defaultdict
from scripts.research_nvda_wavetrend import NY, wavetrend, crossover_records

def refresh_qqq_history(document, bars, now, calendar=None):
    if document.get('symbol') != 'QQQ' or document.get('fetchErrors'):
        raise ValueError('Invalid QQQ historical archive')
    if calendar is None:
        import exchange_calendars as xcals
        calendar = xcals.get_calendar('XNYS')
    grouped = defaultdict(dict)
    for b in bars:
        t = dt.datetime.fromisoformat(b['timestampET']).astimezone(NY)
        if t.minute % 5 or t.second:
            raise ValueError('Unaligned QQQ source timestamp')
        grouped[t.date().isoformat()][t.isoformat()] = b
    if not grouped:
        raise ValueError('No QQQ historical observations')
    result = json.loads(json.dumps(document))
    incoming = {4: [], 8: []}
    sessions = calendar.sessions_in_range(min(grouped), max(grouped))
    for session in sessions:
        day = session.date()
        close = calendar.session_close(session).to_pydatetime().astimezone(NY)
        end_hour = 17 if close.hour == 13 else 20
        start = dt.datetime.combine(day, dt.time(4), NY)
        end = dt.datetime.combine(day, dt.time(end_hour), NY)
        slots = grouped.get(day.isoformat(), {})
        expected = [(start+dt.timedelta(minutes=5*i)).isoformat()
                    for i in range(int((end-start).total_seconds()/300))]
        missing = [t for t in expected if t not in slots]
        if missing:
            raise ValueError('Incomplete QQQ session '+day.isoformat()+': missing '+str(len(missing))+' intervals')
        for hours in (4, 8):
            for h in range(4, end_hour, hours):
                left = dt.datetime.combine(day, dt.time(h), NY)
                right = min(left+dt.timedelta(hours=hours), end)
                points = [slots[(left+dt.timedelta(minutes=5*i)).isoformat()]
                          for i in range(int((right-left).total_seconds()/300))]
                incoming[hours].append({'startET':left.isoformat(),'endET':right.isoformat(),
                    'open':points[0]['open'],'high':max(b['high'] for b in points),
                    'low':min(b['low'] for b in points),'close':points[-1]['close'],
                    'underlying5mBars':len(points),'shortSession':end_hour==17})
    for hours in (4,8):
        tf = str(hours)+'h'
        merged = {c['startET']:c for c in document['timeframes'][tf]['candles']}
        merged.update({c['startET']:c for c in incoming[hours]})
        rows = wavetrend([merged[k] for k in sorted(merged)])
        crosses = crossover_records(rows)
        result['timeframes'][tf].update(candles=rows,latest=rows[-1],candleCount=len(rows),
            lastEndET=rows[-1]['endET'],firstStartET=rows[0]['startET'],crosses=crosses,
            crossCount=len(crosses),recentCrosses=crosses[-20:],last20Candles=rows[-20:])
    advanced = any(result['timeframes'][tf]['lastEndET'] > document['timeframes'][tf]['lastEndET']
                   for tf in ('4h','8h'))
    result.update(generatedET=now.isoformat(),
                  historicalDataEndET=max(b['timestampET'] for b in bars))
    return result, advanced
