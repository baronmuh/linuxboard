from __future__ import annotations

from .common import *  # noqa: F401,F403


class LedgerMixin:
    def _apply_word_delta(self, lang: str, word: str, delta: int, source: str,
                          ts: int, first_seen: int | None = None, last_used: int | None = None) -> None:
        col = "import_count" if source == "import" else "learn_count"
        if delta == 0:
            return
        fs = first_seen if first_seen is not None else ts
        lu = last_used if last_used is not None else ts
        self.con.execute(
            f"INSERT INTO words(lang,word,import_count,learn_count,first_seen,last_used) VALUES(?,?,?,?,?,?) "
            f"ON CONFLICT(lang,word) DO UPDATE SET {col}={col}+excluded.{col}, "
            f"last_used=MAX(words.last_used, excluded.last_used), "
            f"first_seen=MIN(CASE WHEN words.first_seen=0 THEN excluded.first_seen ELSE words.first_seen END, excluded.first_seen)",
            (lang, word, delta if source == "import" else 0, delta if source != "import" else 0, fs, lu))


    def _apply_ngram_delta(self, lang: str, ord_: int, ctx: str, word: str, delta: int,
                           source: str, ts: int, last_used: int | None = None) -> None:
        col = "import_count" if source == "import" else "learn_count"
        lu = last_used if last_used is not None else ts
        self.con.execute(
            f"INSERT INTO ngrams(lang,ord,ctx,word,import_count,learn_count,last_used) VALUES(?,?,?,?,?,?,?) "
            f"ON CONFLICT(lang,ord,ctx,word) DO UPDATE SET {col}={col}+excluded.{col}, "
            f"last_used=MAX(ngrams.last_used, excluded.last_used)",
            (lang, ord_, ctx, word, delta if source == "import" else 0, delta if source != "import" else 0, lu))


    def _apply_assoc_delta(self, lang: str, a: str, b: str, delta: int, source: str, ts: int) -> None:
        col = "import_count" if source == "import" else "learn_count"
        self.con.execute(
            f"INSERT INTO assoc(lang,a,b,import_count,learn_count,last_used) VALUES(?,?,?,?,?,?) "
            f"ON CONFLICT(lang,a,b) DO UPDATE SET {col}={col}+excluded.{col}, "
            f"last_used=MAX(assoc.last_used, excluded.last_used)",
            (lang, a, b, delta if source == "import" else 0, delta if source != "import" else 0, ts))


    def _apply_payload(self, lang: str, payload: dict, source: str, ts: int) -> None:
        con = self.con
        is_import = source == "import"
        words = payload.get("w", {})
        if words:
            rows = [(lang, w, d if is_import else 0, 0 if is_import else d, ts, ts) for w, d in words.items()]
            con.executemany(
                "INSERT INTO words(lang,word,import_count,learn_count,first_seen,last_used) VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(lang,word) DO UPDATE SET import_count=words.import_count+excluded.import_count, "
                "learn_count=words.learn_count+excluded.learn_count, "
                "last_used=MAX(words.last_used, excluded.last_used), "
                "first_seen=CASE WHEN words.first_seen=0 THEN excluded.first_seen "
                "WHEN excluded.first_seen=0 THEN words.first_seen ELSE MIN(words.first_seen, excluded.first_seen) END",
                rows)
        ng = payload.get("n", [])
        if ng:
            if is_import:
                con.executemany(
                    "INSERT INTO ngrams(lang,ord,ctx,word,import_count,learn_count,last_used) VALUES(?,?,?,?,?,?,?) "
                    "ON CONFLICT(lang,ord,ctx,word) DO UPDATE SET import_count=ngrams.import_count+excluded.import_count, "
                    "learn_count=ngrams.learn_count+excluded.learn_count, "
                    "last_used=MAX(ngrams.last_used, excluded.last_used)",
                    ((lang, int(o), c, x, int(d), 0, ts) for o, c, x, d in ng))
            else:
                con.executemany(
                    "INSERT INTO ngrams(lang,ord,ctx,word,import_count,learn_count,last_used) VALUES(?,?,?,?,?,?,?) "
                    "ON CONFLICT(lang,ord,ctx,word) DO UPDATE SET import_count=ngrams.import_count+excluded.import_count, "
                    "learn_count=ngrams.learn_count+excluded.learn_count, "
                    "last_used=MAX(ngrams.last_used, excluded.last_used)",
                    ((lang, int(o), c, x, 0, int(d), ts) for o, c, x, d in ng))
        assoc = payload.get("a", [])
        if assoc:
            if is_import:
                assoc_iter = ((lang, a, b, int(d), 0, ts) for a, b, d in assoc)
            else:
                assoc_iter = ((lang, a, b, 0, int(d), ts) for a, b, d in assoc)
            con.executemany(
                "INSERT INTO assoc(lang,a,b,import_count,learn_count,last_used) VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(lang,a,b) DO UPDATE SET import_count=assoc.import_count+excluded.import_count, "
                "learn_count=assoc.learn_count+excluded.learn_count, "
                "last_used=MAX(assoc.last_used, excluded.last_used)",
                assoc_iter)
        corr = payload.get("c", [])
        if corr:
            rows = [(lang, wrong, right, int(d) if int(d) > 0 else 0, -int(d) if int(d) < 0 else 0, ts)
                    for wrong, right, d in corr]
            con.executemany(
                "INSERT INTO corrections(lang,wrong,right,accepted,rejected,updated_at) VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(lang,wrong,right) DO UPDATE SET accepted=corrections.accepted+excluded.accepted, "
                "rejected=corrections.rejected+excluded.rejected, updated_at=excluded.updated_at",
                rows)
        delib = payload.get("r", [])
        if delib:
            rows = [(lang, wrong, right, int(d), ts) for wrong, right, d in delib if int(d) > 0]
            con.executemany(
                "INSERT INTO correction_rejections(lang,wrong,right,count,updated_at) VALUES(?,?,?,?,?) "
                "ON CONFLICT(lang,wrong,right) DO UPDATE SET count=correction_rejections.count+excluded.count, "
                "updated_at=excluded.updated_at",
                rows)
        style = payload.get("s", {})
        if style:
            rows = [(lang, k, int(d)) for k, d in style.items()]
            con.executemany(
                "INSERT INTO style(lang,key,value) VALUES(?,?,?) "
                "ON CONFLICT(lang,key) DO UPDATE SET value=style.value+excluded.value",
                rows)
        case = payload.get("k")
        if case:
            if isinstance(case, dict):
                items = case.items()
            else:
                items = ((row[0], [row[1], row[2]]) for row in case)
            rows = [(lang, w, int(pair[0]), int(pair[1])) for w, pair in items]
            con.executemany(
                "INSERT INTO words(lang,word,caps_count,corpus_count) VALUES(?,?,?,?) "
                "ON CONFLICT(lang,word) DO UPDATE SET "
                "caps_count=words.caps_count+excluded.caps_count, "
                "corpus_count=words.corpus_count+excluded.corpus_count", rows)


    def _apply_correction_delta(self, lang: str, wrong: str, right: str, delta: int, ts: int) -> None:
        if delta == 0:
            return
        acc = delta if delta > 0 else 0
        rej = -delta if delta < 0 else 0
        self.con.execute(
            "INSERT INTO corrections(lang,wrong,right,accepted,rejected,updated_at) VALUES(?,?,?,?,?,?) "
            "ON CONFLICT(lang,wrong,right) DO UPDATE SET accepted=accepted+excluded.accepted, "
            "rejected=rejected+excluded.rejected, updated_at=excluded.updated_at",
            (lang, wrong, right, acc, rej, ts))


    def record_event(self, lang: str, source: str, payload: dict, ts: int | None = None,
                     dataset_id: int | None = None, session: int | None = None) -> int:
        ts = int(time.time() if ts is None else ts)
        payload = finalize_payload(payload)
        previous_total_changes = self.con.total_changes
        with self.transaction():
            if dataset_id is not None:
                dataset = self.con.execute("SELECT lang FROM datasets WHERE id=?", (dataset_id,)).fetchone()
                if dataset is None or dataset["lang"] != lang:
                    raise KeyError(f"dataset {dataset_id} is no longer available for {lang}")
            self._apply_payload(lang, payload, source, ts)
            cur = self.con.execute(
                "INSERT INTO events(ts,lang,source,session,dataset_id,payload) VALUES(?,?,?,?,?,?)",
                (ts, lang, source, session if session is not None else self.session_id, dataset_id, encode_payload(payload)))
        word_deltas = payload.get("w", {})
        self._update_lexical_models(lang, word_deltas)
        self._update_unigram_totals(lang, source, word_deltas, previous_total_changes)
        return cur.lastrowid


    def apply_typing_update(self, lang: str, payload: dict, ts: int | None = None) -> int:
        return self.record_event(lang, "typing", payload, ts=ts, session=self.session_id)


    def count_events_since(self, since_ts: int, until_ts: int | None = None) -> tuple[int, int]:
        until_ts = int(time.time() if until_ts is None else until_ts)
        row = self.con.execute(
            "SELECT COUNT(*) AS n, COALESCE(SUM(LENGTH(payload)),0) AS b FROM events "
            "WHERE source='typing' AND ts>=? AND ts<=?", (since_ts, until_ts)).fetchone()
        return int(row["n"]), int(row["b"])


    def forget_recent(self, seconds: float | None = None, since_ts: int | None = None,
                      until_ts: int | None = None, lang: str | None = None,
                      include_import: bool = True) -> dict:
        if seconds is None and since_ts is None:
            raise ValueError("either seconds or since_ts is required")
        now = int(time.time())
        until_ts = now if until_ts is None else int(until_ts)
        since_ts = int(now - float(seconds)) if since_ts is None else int(since_ts)
        if since_ts > until_ts:
            since_ts, until_ts = until_ts, since_ts

        where = ["ts>=?", "ts<=?"]
        args: list[Any] = [since_ts, until_ts]
        if not include_import:
            where.append("source='typing'")
        if lang:
            where.append("lang=?")
            args.append(lang)
        with self.transaction():
            result = self._reverse_events_locked(where, args)
        self.invalidate_caches()
        return {**result, "since": since_ts, "until": until_ts, "seconds": max(0, until_ts - since_ts)}


    def _reverse_events_locked(self, where: list[str], args: list[Any], progress=None) -> dict:
        ids: list[int] = []
        events_reverted = 0
        deltas_removed = 0
        touched_datasets: set[int] = set()
        imp_w: dict[tuple[str, str], int] = {}
        learn_w: dict[tuple[str, str], int] = {}
        imp_n: dict[tuple[str, int, str, str], int] = {}
        learn_n: dict[tuple[str, int, str, str], int] = {}
        imp_a: dict[tuple[str, str, str], int] = {}
        learn_a: dict[tuple[str, str, str], int] = {}
        case_removed: dict[tuple[str, str], list[int]] = {}
        corr_acc: dict[tuple[str, str, str], int] = {}
        corr_rej: dict[tuple[str, str, str], int] = {}
        delib_rem: dict[tuple[str, str, str], int] = {}
        style_rem: dict[tuple[str, str], int] = {}
        touched_w: set[tuple[str, str]] = set()
        touched_n: set[tuple[str, int, str, str]] = set()
        touched_a: set[tuple[str, str, str]] = set()
        touched_s: set[tuple[str, str]] = set()

        filter_sql = " AND ".join(where)
        total_events = self.con.execute("SELECT COUNT(*) FROM events WHERE " + filter_sql, args).fetchone()[0]
        rows = self.con.execute(
            "SELECT id, ts, lang, source, payload, dataset_id FROM events WHERE " + filter_sql + " ORDER BY id", args)
        for ev in rows:
            try:
                payload = decode_payload(ev["payload"])
            except Exception as error:
                raise ValueError(f"Cannot reverse corrupted learning event {ev['id']}") from error
            ids.append(ev["id"])
            events_reverted += 1
            l = ev["lang"]
            if ev["dataset_id"] is not None:
                touched_datasets.add(int(ev["dataset_id"]))
            is_import = ev["source"] == "import"
            target_w = imp_w if is_import else learn_w
            target_n = imp_n if is_import else learn_n
            target_a = imp_a if is_import else learn_a
            for w, d in payload.get("w", {}).items():
                target_w[(l, w)] = target_w.get((l, w), 0) + int(d)
                touched_w.add((l, w))
                deltas_removed += 1
            for o, c, x, d in payload.get("n", []):
                key = (l, int(o), c, x)
                target_n[key] = target_n.get(key, 0) + int(d)
                touched_n.add(key)
                deltas_removed += 1
            for a, b, d in payload.get("a", []):
                key = (l, a, b)
                target_a[key] = target_a.get(key, 0) + int(d)
                touched_a.add(key)
                deltas_removed += 1
            for wrong, right, d in payload.get("c", []):
                key = (l, wrong, right)
                d = int(d)
                if d >= 0:
                    corr_acc[key] = corr_acc.get(key, 0) + d
                else:
                    corr_rej[key] = corr_rej.get(key, 0) - d
            for wrong, right, d in payload.get("r", []):
                key = (l, wrong, right)
                delib_rem[key] = delib_rem.get(key, 0) + int(d)
            for k, d in payload.get("s", {}).items():
                key = (l, k)
                style_rem[key] = style_rem.get(key, 0) + int(d)
                touched_s.add(key)
            case = payload.get("k")
            if case:
                citems = case.items() if isinstance(case, dict) else (
                    (row[0], [row[1], row[2]]) for row in case)
                for w, pair in citems:
                    cur = case_removed.setdefault((l, w), [0, 0])
                    cur[0] += int(pair[0])
                    cur[1] += int(pair[1])
            if progress and (events_reverted % 25 == 0 or events_reverted == total_events):
                progress(events_reverted, total_events)

        self._reverse_case_deltas(case_removed)
        self._reverse_word_deltas(imp_w, learn_w)
        if case_removed:
            self.con.executemany(
                "DELETE FROM words WHERE lang=? AND word=? AND import_count=0 AND learn_count=0 "
                "AND corpus_count=0 AND NOT EXISTS (SELECT 1 FROM manual_words m WHERE m.lang=words.lang AND m.word=words.word)",
                case_removed.keys())
        self._reverse_ngram_deltas(imp_n, learn_n)
        self._reverse_assoc_deltas(imp_a, learn_a)
        self._reverse_correction_deltas(corr_acc, corr_rej)
        self._reverse_correction_rejections(delib_rem)
        self._reverse_style_deltas(style_rem)

        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            self.con.executemany("DELETE FROM events WHERE id=?", [(x,) for x in chunk])
        for did in touched_datasets:
            left = self.con.execute("SELECT COUNT(*) FROM events WHERE dataset_id=?", (did,)).fetchone()[0]
            if int(left) == 0:
                self.con.execute("DELETE FROM datasets WHERE id=?", (did,))
        self._refresh_last_used_locked(touched_w, touched_n, touched_a)
        return {
            "events": events_reverted,
            "deltas": deltas_removed,
            "words": len(touched_w),
            "ngrams": len(touched_n),
            "associations": len(touched_a),
            "corrections": len({(l, w, r) for (l, w, r) in list(corr_acc) + list(corr_rej)}),
            "style": len(touched_s),
            "datasets": len(touched_datasets),
        }


    @staticmethod
    def _chunks(items: list, size: int):
        for i in range(0, len(items), size):
            yield items[i:i + size]


    def _reverse_word_deltas(self, imp: dict, learn: dict) -> None:
        keys = set(imp) | set(learn)
        by_lang: dict[str, list[str]] = {}
        for l, w in keys:
            by_lang.setdefault(l, []).append(w)
        for l, words in by_lang.items():
            for chunk in self._chunks(words, 400):
                q = ",".join("?" * len(chunk))
                rows = {r["word"]: r for r in self.con.execute(
                    f"SELECT word, import_count, learn_count, corpus_count FROM words WHERE lang=? AND word IN ({q})",
                    (l, *chunk))}
                updates, deletes, zero = [], [], []
                for w in chunk:
                    r = rows.get(w)
                    if r is None:
                        continue
                    ni = max(0, int(r["import_count"]) - imp.get((l, w), 0))
                    nl = max(0, int(r["learn_count"]) - learn.get((l, w), 0))
                    if ni == 0 and nl == 0 and not int(r["corpus_count"]) and not self._is_manual(l, w):
                        deletes.append((l, w))
                    elif ni == 0 and nl == 0:
                        zero.append((0, 0, l, w))
                    else:
                        updates.append((ni, nl, l, w))
                if updates:
                    self.con.executemany(
                        "UPDATE words SET import_count=?, learn_count=? WHERE lang=? AND word=?", updates)
                if zero:
                    self.con.executemany(
                        "UPDATE words SET import_count=?, learn_count=? WHERE lang=? AND word=?", zero)
                if deletes:
                    self.con.executemany("DELETE FROM words WHERE lang=? AND word=?", deletes)


    def _reverse_case_deltas(self, removed: dict) -> None:
        if not removed:
            return
        updates = []
        for (l, w), (caps_d, corp_d) in removed.items():
            r = self.con.execute(
                "SELECT caps_count, corpus_count FROM words WHERE lang=? AND word=?",
                (l, w)).fetchone()
            if r is None:
                continue
            caps = max(0, int(r["caps_count"]) - int(caps_d))
            corp = max(0, int(r["corpus_count"]) - int(corp_d))
            updates.append((caps, corp, l, w))
        if updates:
            self.con.executemany(
                "UPDATE words SET caps_count=?, corpus_count=? WHERE lang=? AND word=?", updates)


    def _reverse_ngram_deltas(self, imp: dict, learn: dict) -> None:
        keys = set(imp) | set(learn)
        if not keys:
            return
        self.con.execute(
            "CREATE TEMP TABLE IF NOT EXISTS _fw_ngrams("
            "lang TEXT NOT NULL, ord INTEGER NOT NULL, ctx TEXT NOT NULL, word TEXT NOT NULL, "
            "imp INTEGER NOT NULL, learn INTEGER NOT NULL, PRIMARY KEY(lang,ord,ctx,word)) WITHOUT ROWID")
        self.con.execute("DELETE FROM temp._fw_ngrams")
        self.con.executemany(
            "INSERT INTO temp._fw_ngrams(lang,ord,ctx,word,imp,learn) VALUES(?,?,?,?,?,?)",
            [(l, o, c, x, imp.get((l, o, c, x), 0), learn.get((l, o, c, x), 0))
             for (l, o, c, x) in keys])
        updates, deletes = [], []
        for r in self.con.execute(
                "SELECT n.lang, n.ord, n.ctx, n.word, n.import_count, n.learn_count, f.imp, f.learn "
                "FROM ngrams n JOIN temp._fw_ngrams f "
                "ON f.lang=n.lang AND f.ord=n.ord AND f.ctx=n.ctx AND f.word=n.word"):
            ni = max(0, int(r[4]) - int(r[6]))
            nl = max(0, int(r[5]) - int(r[7]))
            if ni == 0 and nl == 0:
                deletes.append((r[0], int(r[1]), r[2], r[3]))
            else:
                updates.append((ni, nl, r[0], int(r[1]), r[2], r[3]))
        if updates:
            self.con.executemany(
                "UPDATE ngrams SET import_count=?, learn_count=? WHERE lang=? AND ord=? AND ctx=? AND word=?",
                updates)
        if deletes:
            self.con.executemany(
                "DELETE FROM ngrams WHERE lang=? AND ord=? AND ctx=? AND word=?", deletes)
        self.con.execute("DROP TABLE temp._fw_ngrams")


    def _reverse_assoc_deltas(self, imp: dict, learn: dict) -> None:
        keys = set(imp) | set(learn)
        if not keys:
            return
        self.con.execute(
            "CREATE TEMP TABLE IF NOT EXISTS _fw_assoc("
            "lang TEXT NOT NULL, a TEXT NOT NULL, b TEXT NOT NULL, "
            "imp INTEGER NOT NULL, learn INTEGER NOT NULL, PRIMARY KEY(lang,a,b)) WITHOUT ROWID")
        self.con.execute("DELETE FROM temp._fw_assoc")
        self.con.executemany(
            "INSERT INTO temp._fw_assoc(lang,a,b,imp,learn) VALUES(?,?,?,?,?)",
            [(l, a, b, imp.get((l, a, b), 0), learn.get((l, a, b), 0)) for (l, a, b) in keys])
        updates, deletes = [], []
        for r in self.con.execute(
                "SELECT s.lang, s.a, s.b, s.import_count, s.learn_count, f.imp, f.learn "
                "FROM assoc s JOIN temp._fw_assoc f ON f.lang=s.lang AND f.a=s.a AND f.b=s.b"):
            ni = max(0, int(r[3]) - int(r[5]))
            nl = max(0, int(r[4]) - int(r[6]))
            if ni == 0 and nl == 0:
                deletes.append((r[0], r[1], r[2]))
            else:
                updates.append((ni, nl, r[0], r[1], r[2]))
        if updates:
            self.con.executemany(
                "UPDATE assoc SET import_count=?, learn_count=? WHERE lang=? AND a=? AND b=?", updates)
        if deletes:
            self.con.executemany("DELETE FROM assoc WHERE lang=? AND a=? AND b=?", deletes)
        self.con.execute("DROP TABLE temp._fw_assoc")


    def _reverse_correction_deltas(self, acc_removed: dict, rej_removed: dict) -> None:
        keys = set(acc_removed) | set(rej_removed)
        by_lang: dict[str, list[tuple[str, str]]] = {}
        for l, wr, rt in keys:
            by_lang.setdefault(l, []).append((wr, rt))
        for l, items in by_lang.items():
            for chunk in self._chunks(items, 200):
                clauses = " OR ".join("(wrong=? AND right=?)" for _ in chunk)
                params = [l]
                for wr, rt in chunk:
                    params.extend([wr, rt])
                rows = {(r["wrong"], r["right"]): r for r in self.con.execute(
                    f"SELECT wrong, right, accepted, rejected FROM corrections WHERE lang=? AND ({clauses})",
                    params)}
                updates, deletes = [], []
                for wr, rt in chunk:
                    r = rows.get((wr, rt))
                    if r is None:
                        continue
                    key = (l, wr, rt)
                    acc = max(0, int(r["accepted"]) - acc_removed.get(key, 0))
                    rej = max(0, int(r["rejected"]) - rej_removed.get(key, 0))
                    if acc == 0 and rej == 0:
                        deletes.append((l, wr, rt))
                    else:
                        updates.append((acc, rej, l, wr, rt))
                if updates:
                    self.con.executemany(
                        "UPDATE corrections SET accepted=?, rejected=? WHERE lang=? AND wrong=? AND right=?",
                        updates)
                if deletes:
                    self.con.executemany("DELETE FROM corrections WHERE lang=? AND wrong=? AND right=?", deletes)


    def _reverse_correction_rejections(self, removed: dict) -> None:
        for (lang, wrong, right), d in removed.items():
            r = self.con.execute(
                "SELECT count FROM correction_rejections WHERE lang=? AND wrong=? AND right=?",
                (lang, wrong, right)).fetchone()
            if r is None:
                continue
            left = max(0, int(r["count"]) - int(d))
            if left == 0:
                self.con.execute(
                    "DELETE FROM correction_rejections WHERE lang=? AND wrong=? AND right=?",
                    (lang, wrong, right))
            else:
                self.con.execute(
                    "UPDATE correction_rejections SET count=? WHERE lang=? AND wrong=? AND right=?",
                    (left, lang, wrong, right))

    def _reverse_style_deltas(self, removed: dict) -> None:
        by_lang: dict[str, list[tuple[str, int]]] = {}
        for (l, k), d in removed.items():
            by_lang.setdefault(l, []).append((k, d))
        for l, items in by_lang.items():
            updates = []
            for k, d in items:
                r = self.con.execute("SELECT value FROM style WHERE lang=? AND key=?", (l, k)).fetchone()
                if r is None:
                    continue
                nv = max(0, int(r["value"]) - d)
                if nv == 0:
                    self.con.execute("DELETE FROM style WHERE lang=? AND key=?", (l, k))
                else:
                    updates.append((nv, l, k))
            if updates:
                self.con.executemany("UPDATE style SET value=? WHERE lang=? AND key=?", updates)


    def _is_manual(self, lang: str, word: str) -> bool:
        row = self.con.execute("SELECT 1 FROM manual_words WHERE lang=? AND word=?", (lang, word)).fetchone()
        return bool(row)


    def _refresh_last_used_locked(self, touched_w, touched_n, touched_a) -> None:
        if not (touched_w or touched_n or touched_a):
            return
        langs = {x[0] for x in touched_w} | {x[0] for x in touched_n} | {x[0] for x in touched_a}
        remaining_w = {k for k in touched_w}
        remaining_n = {k for k in touched_n}
        remaining_a = {k for k in touched_a}
        newest: dict[tuple, int] = {}
        for lang in langs:
            rows = self.con.execute(
                "SELECT ts, lang, payload FROM events WHERE lang=? ORDER BY ts DESC, id DESC", (lang,)).fetchall()
            wanted_w = {w for (l, w) in remaining_w if l == lang}
            wanted_n = {k for k in remaining_n if k[0] == lang}
            wanted_a = {k for k in remaining_a if k[0] == lang}
            for ev in rows:
                if not (wanted_w or wanted_n or wanted_a):
                    break
                ts = int(ev["ts"])
                try:
                    p = decode_payload(ev["payload"])
                except Exception:
                    continue
                if wanted_w:
                    for w in p.get("w", {}):
                        if w in wanted_w:
                            newest[(lang, w)] = ts
                            wanted_w.discard(w)
                if wanted_n:
                    for o, c, x, d in p.get("n", []):
                        key = (lang, int(o), c, x)
                        if key in wanted_n:
                            newest[key] = ts
                            wanted_n.discard(key)
                if wanted_a:
                    for a, b, d in p.get("a", []):
                        key = (lang, a, b)
                        if key in wanted_a:
                            newest[key] = ts
                            wanted_a.discard(key)
        for (lang, w), ts in [(k, v) for k, v in newest.items() if len(k) == 2]:
            cur = self.con.execute("SELECT last_used FROM words WHERE lang=? AND word=?", (lang, w)).fetchone()
            if cur is not None and int(cur["last_used"]) > ts:
                self.con.execute("UPDATE words SET last_used=? WHERE lang=? AND word=?", (ts, lang, w))
        for key, ts in newest.items():
            if len(key) == 4:
                _, o, c, x = key
                l = key[0]
                cur = self.con.execute("SELECT last_used FROM ngrams WHERE lang=? AND ord=? AND ctx=? AND word=?", (l, o, c, x)).fetchone()
                if cur is not None and int(cur["last_used"]) > ts:
                    self.con.execute("UPDATE ngrams SET last_used=? WHERE lang=? AND ord=? AND ctx=? AND word=?", (ts, l, o, c, x))
            elif len(key) == 3:
                l, a, b = key
                cur = self.con.execute("SELECT last_used FROM assoc WHERE lang=? AND a=? AND b=?", (l, a, b)).fetchone()
                if cur is not None and int(cur["last_used"]) > ts:
                    self.con.execute("UPDATE assoc SET last_used=? WHERE lang=? AND a=? AND b=?", (ts, l, a, b))


    def _strip_events_for_words_locked(self, lang: str, words: set[str], ngram_filter=None) -> int:
        rows = self.con.execute("SELECT id, source, payload FROM events WHERE lang=?", (lang,)).fetchall()
        removed = 0
        for ev in rows:
            try:
                p = decode_payload(ev["payload"])
            except Exception:
                continue
            changed = False
            w = p.get("w", {})
            for x in list(w):
                if x in words:
                    del w[x]
                    changed = True
            if "n" in p:
                new_n = []
                for o, c, x, d in p["n"]:
                    if x in words or (ngram_filter and ngram_filter(c)):
                        changed = True
                        continue
                    if any(tok in words for tok in c.split(" ")):
                        changed = True
                        continue
                    new_n.append([o, c, x, d])
                p["n"] = new_n
            if "a" in p:
                new_a = [row for row in p["a"] if row[0] not in words and row[1] not in words]
                if len(new_a) != len(p["a"]):
                    changed = True
                p["a"] = new_a
            if "c" in p:
                new_c = [row for row in p["c"] if row[0] not in words and row[1] not in words]
                if len(new_c) != len(p["c"]):
                    changed = True
                p["c"] = new_c
            r = p.get("r")
            if isinstance(r, list):
                new_r = [row for row in r if row[0] not in words and row[1] not in words]
                if len(new_r) != len(r):
                    changed = True
                p["r"] = new_r
            elif isinstance(r, dict):
                new_r = {k: v for k, v in r.items() if k[0] not in words and (len(k) < 2 or k[1] not in words)}
                if len(new_r) != len(r):
                    changed = True
                p["r"] = new_r
            if "k" in p:
                kd = p.get("k")
                if isinstance(kd, dict):
                    new_k = {w: v for w, v in kd.items() if w not in words}
                else:
                    new_k = [row for row in kd if row[0] not in words]
                if len(new_k) != len(kd):
                    changed = True
                p["k"] = new_k
            if changed:
                if p.get("w") or p.get("n") or p.get("a") or p.get("c") or p.get("r") or p.get("s") or p.get("k"):
                    self.con.execute("UPDATE events SET payload=? WHERE id=?", (encode_payload(finalize_payload(p)), ev["id"]))
                else:
                    self.con.execute("DELETE FROM events WHERE id=?", (ev["id"],))
                removed += 1
        return removed


    def _delete_word_rows_locked(self, lang: str, word: str) -> None:
        self.con.execute("DELETE FROM words WHERE lang=? AND word=?", (lang, word))
        esc = word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        self.con.execute(
            "DELETE FROM ngrams WHERE lang=? AND (word=? OR ctx=? OR ctx LIKE ? ESCAPE '\\' "
            "OR ctx LIKE ? ESCAPE '\\' OR ctx LIKE ? ESCAPE '\\')",
            (lang, word, word, esc + " %", "% " + esc, "% " + esc + " %"))
        self.con.execute("DELETE FROM assoc WHERE lang=? AND (a=? OR b=?)", (lang, word, word))
        self.con.execute("DELETE FROM corrections WHERE lang=? AND (wrong=? OR right=?)", (lang, word, word))
        self.con.execute("DELETE FROM correction_rejections WHERE lang=? AND (wrong=? OR right=?)", (lang, word, word))


    @staticmethod
    def _norm_word(word: str) -> str:
        return str(word).strip().lower()


    def delete_words(self, lang: str, words: Iterable[str], block: bool = False) -> dict:
        words = {self._norm_word(w) for w in words if w and self._norm_word(w)}
        if not words:
            return {"deleted": 0, "blocked": 0, "events_cleaned": 0}
        now = int(time.time())
        with self.transaction():
            ned = 0
            for w in words:
                was_manual = self._is_manual(lang, w)
                self._delete_word_rows_locked(lang, w)
                if not was_manual:
                    self.con.execute("DELETE FROM manual_words WHERE lang=? AND word=?", (lang, w))
                if block:
                    self.con.execute(
                        "INSERT INTO blocked(lang,word,added_at) VALUES(?,?,?) ON CONFLICT(lang,word) DO NOTHING",
                        (lang, w, now))
                    ned += 1
            cleaned = self._strip_events_for_words_locked(lang, words)
        self.invalidate_caches()
        return {"deleted": len(words), "blocked": ned, "events_cleaned": cleaned}


    def reset_word_statistics(self, lang: str, word: str) -> bool:
        word = self._norm_word(word)
        if not self.word_row(lang, word):
            return False
        self.delete_words(lang, [word], block=False)
        return True


    def block_word(self, lang: str, word: str) -> None:
        word = self._norm_word(word)
        if not word:
            return
        with self.transaction():
            self.con.execute(
                "INSERT INTO blocked(lang,word,added_at) VALUES(?,?,?) ON CONFLICT(lang,word) DO NOTHING",
                (lang, word, int(time.time())))
        self.invalidate_caches()


    def unblock_word(self, lang: str, word: str) -> None:
        word = self._norm_word(word)
        with self.transaction():
            self.con.execute("DELETE FROM blocked WHERE lang=? AND word=?", (lang, word))
        self.invalidate_caches()


    def add_manual_word(self, lang: str, word: str) -> None:
        word = self._norm_word(word)
        if not word:
            return
        with self.transaction():
            self.con.execute(
                "INSERT INTO manual_words(lang,word,added_at) VALUES(?,?,?) ON CONFLICT(lang,word) DO NOTHING",
                (lang, word, int(time.time())))
            self.con.execute("DELETE FROM blocked WHERE lang=? AND word=?", (lang, word))
        self.invalidate_caches()


    def remove_manual_word(self, lang: str, word: str) -> None:
        word = self._norm_word(word)
        with self.transaction():
            self.con.execute("DELETE FROM manual_words WHERE lang=? AND word=?", (lang, word))
        self.invalidate_caches()


    def reset_learning(self, keep_manual: bool = True, keep_blocked: bool = True) -> None:
        with self.transaction():
            self.con.execute("DELETE FROM words")
            self.con.execute("DELETE FROM ngrams")
            self.con.execute("DELETE FROM assoc")
            self.con.execute("DELETE FROM corrections")
            self.con.execute("DELETE FROM correction_rejections")
            self.con.execute("DELETE FROM style")
            self.con.execute("DELETE FROM events")
            self.con.execute("DELETE FROM datasets")
            if not keep_manual:
                self.con.execute("DELETE FROM manual_words")
            if not keep_blocked:
                self.con.execute("DELETE FROM blocked")
        self.invalidate_caches()


    def prune_history(self, days: int, now: int | None = None) -> int:
        if days <= 0:
            return 0
        now = int(time.time() if now is None else now)
        cutoff = now - days * 86400
        with self.transaction():
            cur = self.con.execute("DELETE FROM events WHERE source='typing' AND ts < ?", (cutoff,))
        return cur.rowcount


    def checkpoint(self) -> None:
        try:
            self.con.execute("PRAGMA wal_checkpoint(PASSIVE)")
        except Exception:
            pass

