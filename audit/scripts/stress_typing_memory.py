#!/usr/bin/env python3
"""Long typing session: latency percentiles, RSS stability and DB growth."""
import gc, os, random, shutil, statistics, sys, tempfile, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
tmp = tempfile.mkdtemp(prefix='gbstress-'); os.environ['GBOARD_HOME'] = tmp
def rss_mb():
    with open('/proc/self/statm') as f: return int(f.read().split()[1]) * os.sysconf('SC_PAGE_SIZE') / 1048576
try:
    from gboard_linux import config
    from gboard_linux.engine import TypingSession
    from gboard_linux.prediction import PredictionEngine
    from gboard_linux.store import PersonalStore
    s = config.load_settings(); st = PersonalStore(); st.reset_learning(False, False)
    p = PredictionEngine(st); p.base('en').prepare()
    ts = TypingSession(st, s, p)
    words = ['development','receive','language','keyboard','prediction','computer','linux','assistant','friendly','context']
    rng = random.Random(3); lat = []; rss=[]; t0=time.time(); commits=0; spaces=0
    for i in range(12000):
        w = rng.choice(words)
        for ch in w:
            t=time.perf_counter(); r=ts.handle_char(ch); lat.append((time.perf_counter()-t)*1000)
        t=time.perf_counter(); r=ts.handle_space(); sp_ms=(time.perf_counter()-t)*1000
        if r.get('commit'): spaces += 1
        if i % 2000 == 0:
            gc.collect(); sp=str(st.path)
            rss.append((i, rss_mb(), os.path.getsize(sp+'-wal')/1e6 if os.path.exists(sp+'-wal') else 0))
    dt=time.time()-t0
    lat.sort()
    pct=lambda q: lat[min(len(lat)-1, int(len(lat)*q))]
    print(f"typed 12000 words ({len(lat)} key events) in {dt:.2f}s; space commits={spaces}")
    print(f"key latency ms: mean={statistics.mean(lat):.3f} median={pct(.5):.3f} p95={pct(.95):.3f} p99={pct(.99):.3f} max={lat[-1]:.3f}")
    print(f"RSS MB over time (events, rss, wal MB): {[(i, round(r,1), round(w,2)) for i,r,w in rss]}")
    print(f"final DB MB={os.path.getsize(st.path)/1e6:.2f} summary={st.summary()}")
    growth_final = rss[-1][1] - rss[min(3,len(rss)-1)][1]
    print(f"RSS growth after warmup: {growth_final:.1f} MB")
    assert growth_final < 20, "possible memory leak or cache growth"
    st.close()
finally:
    shutil.rmtree(tmp, ignore_errors=True)
