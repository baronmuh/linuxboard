#!/usr/bin/env python3
"""Reproduce rare-ngram explosion + rollback slowdown on high-diversity text."""
import os, sys, tempfile, time, random, resource, string, shutil
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
mb = float(sys.argv[1]) if len(sys.argv) > 1 else 2.0
tmp = tempfile.mkdtemp(prefix='gbscale-'); os.environ['GBOARD_HOME'] = tmp
try:
    from gboard_linux.store import PersonalStore
    from gboard_linux.importer import import_text_file
    rng = random.Random(42)
    vocab = list({''.join(rng.choice(string.ascii_lowercase) for _ in range(rng.randint(3, 9))) for _ in range(3000)})
    p = os.path.join(tmp, 'c.txt')
    target = int(mb * 1024 * 1024); size = 0
    with open(p, 'w') as f:
        while size < target:
            line = ' '.join(rng.choice(vocab) for _ in range(15)) + '. '
            f.write(line); size += len(line)
    st = PersonalStore(); t = time.time()
    res = import_text_file(p, 'en', st, timestamp=int(time.time()) - 30, dataset_name='rand')
    imp = time.time() - t
    summ = st.summary()
    print(f"file {os.path.getsize(p)/1e6:.1f} MB tokens {res['tokens']:,} import {imp:.2f}s "
          f"db {os.path.getsize(st.path)/1e6:.1f} MB rss {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024:.0f} MB "
          f"words {summ['words']} ngrams {summ['ngrams']}", flush=True)
    t = time.time(); r = st.forget_recent(seconds=300); fgt = time.time() - t
    print(f"forget_recent(300): {fgt:.2f}s events={r['events']} words={r['words']} ngrams={r['ngrams']} "
          f"datasets_left={len(st.list_datasets())} ngrams_left={st.summary()['ngrams']} "
          f"rss {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024:.0f} MB", flush=True)
    st.close()
finally:
    shutil.rmtree(tmp, ignore_errors=True)
