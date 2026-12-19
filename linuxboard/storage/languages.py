from __future__ import annotations

from .common import *  # noqa: F401,F403


class LanguageMixin:
    def ensure_language(self, lang: str, name: str = "", script: str = "",
                        direction: str = "auto", continuous: int = -1) -> None:
        if not lang:
            return
        now = int(time.time())
        with self.transaction():
            self.con.execute(
                "INSERT INTO languages(lang,name,script,direction,continuous,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?) ON CONFLICT(lang) DO UPDATE SET "
                "name=CASE WHEN excluded.name!='' THEN excluded.name ELSE languages.name END, "
                "script=CASE WHEN excluded.script!='' THEN excluded.script ELSE languages.script END, "
                "direction=CASE WHEN excluded.direction!='auto' THEN excluded.direction ELSE languages.direction END, "
                "continuous=CASE WHEN excluded.continuous!=-1 THEN excluded.continuous ELSE languages.continuous END, "
                "updated_at=excluded.updated_at",
                (lang, name or "", script or "", direction or "auto", int(continuous), now, now))


    def update_language(self, lang: str, name: str | None = None, script: str | None = None,
                        direction: str | None = None, continuous: int | None = None,
                        notes: str | None = None) -> None:
        cur = self.con.execute("SELECT * FROM languages WHERE lang=?", (lang,)).fetchone()
        if cur is None:
            self.ensure_language(lang)
            cur = self.con.execute("SELECT * FROM languages WHERE lang=?", (lang,)).fetchone()
        now = int(time.time())
        with self.transaction():
            self.con.execute(
                "UPDATE languages SET name=?, script=?, direction=?, continuous=?, notes=?, updated_at=? WHERE lang=?",
                (cur["name"] if name is None else name,
                 cur["script"] if script is None else script,
                 cur["direction"] if direction is None else direction,
                 int(cur["continuous"]) if continuous is None else int(continuous),
                 cur["notes"] if notes is None else notes, now, lang))


    def language_meta(self, lang: str) -> dict:
        row = self.con.execute("SELECT * FROM languages WHERE lang=?", (lang,)).fetchone()
        if row is not None:
            return dict(row)
        return {"lang": lang, "name": "", "script": "", "direction": "auto", "continuous": -1,
                "notes": "", "created_at": 0, "updated_at": 0}


    def language_mode(self, lang: str) -> str:
        meta = self.language_meta(lang)
        if int(meta.get("continuous", -1)) == 1:
            return "continuous"
        if int(meta.get("continuous", -1)) == 0:
            return "word"
        st = self.style_counts(lang)
        chunks = st.get("chunks", 0)
        long_chunks = st.get("long_chunks", 0)
        spaces = st.get("space_chars", 0)
        letters = st.get("letter_chars", 0)
        cased = st.get("cased_chars", 0)
        if chunks >= 15 and letters >= 200:
            if long_chunks / max(1, chunks) >= 0.45 and spaces / max(1, letters) < 0.08:
                return "continuous"
            return "word"
        if letters >= 10 and cased == 0:
            if spaces == 0:
                return "continuous"
            if spaces / max(1, letters) < 0.05 and letters / max(1, chunks) >= 5.0:
                return "continuous"
        return "word"


    def is_continuous(self, lang: str) -> bool:
        return self.language_mode(lang) == "continuous"


    def language_profile(self, lang: str) -> dict:
        meta = self.language_meta(lang)
        st = self.style_counts(lang)
        meta = dict(meta)
        meta["mode"] = self.language_mode(lang)
        meta["stats"] = st
        return meta


    def list_languages(self) -> list[dict]:
        found: dict[str, dict] = {}
        for row in self.con.execute("SELECT * FROM languages"):
            found[row["lang"]] = dict(row)
        for table in ("words", "ngrams", "datasets", "events", "style", "manual_words", "blocked"):
            try:
                for row in self.con.execute(f"SELECT DISTINCT lang FROM {table} WHERE lang IS NOT NULL AND lang!=''"):
                    l = row["lang"]
                    if l not in found:
                        found[l] = {"lang": l, "name": "", "script": "", "direction": "auto",
                                    "continuous": -1, "notes": "", "created_at": 0, "updated_at": 0}
            except Exception:
                pass
        out = []
        for lang, meta in found.items():
            item = dict(meta)
            try:
                item["summary"] = self.summary(lang)
                item["datasets"] = self.con.execute(
                    "SELECT COUNT(*) FROM datasets WHERE lang=?", (lang,)).fetchone()[0]
                item["profile"] = self.language_profile(lang)
            except Exception:
                item["summary"] = {}
                item["datasets"] = 0
            out.append(item)
        out.sort(key=lambda x: (x["lang"] != "en", x["lang"]))
        return out


    def vocabulary_chars(self, lang: str, limit: int = 4000) -> list[str]:
        from ..tokenizer import graphemes, is_letter, CONNECTORS
        seen: dict[str, float] = {}
        rows = self.con.execute(
            "SELECT word, import_count+learn_count AS c FROM words WHERE lang=? "
            "AND (import_count+learn_count)>0 ORDER BY c DESC LIMIT ?", (lang, int(limit))).fetchall()
        for r in rows:
            c = float(r["c"] or 1)
            for g in graphemes(r["word"]):
                if g and (is_letter(g[0]) or g[0] in CONNECTORS):
                    seen[g] = seen.get(g, 0.0) + c
        return [g for g, _ in sorted(seen.items(), key=lambda kv: (-kv[1], kv[0]))]


    def delete_language(self, lang: str) -> dict:
        counts = {}
        with self.transaction():
            for table in ("words", "ngrams", "assoc", "corrections", "correction_rejections", "blocked", "manual_words",
                          "style", "events", "datasets"):
                counts[table] = self.con.execute(f"DELETE FROM {table} WHERE lang=?", (lang,)).rowcount
            counts["language"] = self.con.execute("DELETE FROM languages WHERE lang=?", (lang,)).rowcount
        self.invalidate_caches()
        return counts


    def summary(self, lang: str | None = None) -> dict:
        if lang:
            wc = self.con.execute("SELECT COUNT(*) FROM words WHERE lang=? AND (import_count+learn_count)>0", (lang,)).fetchone()[0]
            nc = self.con.execute("SELECT COUNT(*) FROM ngrams WHERE lang=? AND (import_count+learn_count)>0", (lang,)).fetchone()[0]
            ec = self.con.execute("SELECT COUNT(*) FROM events WHERE lang=? AND source='typing'", (lang,)).fetchone()[0]
            ic = self.con.execute("SELECT COUNT(*) FROM events WHERE lang=? AND source='import'", (lang,)).fetchone()[0]
            mc = self.con.execute("SELECT COUNT(*) FROM manual_words WHERE lang=?", (lang,)).fetchone()[0]
            bc = self.con.execute("SELECT COUNT(*) FROM blocked WHERE lang=?", (lang,)).fetchone()[0]
        else:
            wc = self.con.execute("SELECT COUNT(*) FROM words WHERE (import_count+learn_count)>0").fetchone()[0]
            nc = self.con.execute("SELECT COUNT(*) FROM ngrams WHERE (import_count+learn_count)>0").fetchone()[0]
            ec = self.con.execute("SELECT COUNT(*) FROM events WHERE source='typing'").fetchone()[0]
            ic = self.con.execute("SELECT COUNT(*) FROM events WHERE source='import'").fetchone()[0]
            mc = self.con.execute("SELECT COUNT(*) FROM manual_words").fetchone()[0]
            bc = self.con.execute("SELECT COUNT(*) FROM blocked").fetchone()[0]
        return {"words": wc, "ngrams": nc, "typing_events": ec, "import_events": ic,
                "manual_words": mc, "blocked_words": bc}


    def search_vocabulary(self, query: str = "", lang: str = "", sort: str = "recent",
                          limit: int = 200, offset: int = 0) -> list[dict]:
        limit = max(1, min(5000, int(limit)))
        offset = max(0, int(offset))
        order = {
            "recent": "last_used DESC, total DESC, word ASC",
            "frequency": "total DESC, word ASC",
            "alpha": "word ASC",
            "learned": "learn_count DESC, word ASC",
        }.get(sort, "last_used DESC, total DESC, word ASC")
        q = (query or "").strip().lower()
        params: list[Any] = []
        where = []
        if lang:
            where.append("lang=?")
            params.append(lang)
        if q:
            where.append("word LIKE ? ESCAPE '\\'")
            params.append("%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
        where_sql = ("WHERE " + " AND ".join(where)) if where else ""
        sql = f"""
        SELECT * FROM (
            SELECT w.lang AS lang, w.word AS word,
                   (w.import_count + w.learn_count) AS total,
                   w.import_count AS import_count, w.learn_count AS learn_count,
                   w.last_used AS last_used,
                   CASE WHEN m.word IS NOT NULL THEN 1 ELSE 0 END AS manual,
                   CASE WHEN b.word IS NOT NULL THEN 1 ELSE 0 END AS blocked
            FROM words w
            LEFT JOIN manual_words m ON m.lang=w.lang AND m.word=w.word
            LEFT JOIN blocked b ON b.lang=w.lang AND b.word=w.word
            UNION ALL
            SELECT m.lang AS lang, m.word AS word, 0 AS total, 0 AS import_count, 0 AS learn_count,
                   0 AS last_used, 1 AS manual,
                   CASE WHEN b.word IS NOT NULL THEN 1 ELSE 0 END AS blocked
            FROM manual_words m
            LEFT JOIN blocked b ON b.lang=m.lang AND b.word=m.word
            LEFT JOIN words w ON w.lang=m.lang AND w.word=m.word
            WHERE w.word IS NULL
            UNION ALL
            SELECT b.lang AS lang, b.word AS word, 0 AS total, 0 AS import_count, 0 AS learn_count,
                   0 AS last_used, 0 AS manual, 1 AS blocked
            FROM blocked b
            LEFT JOIN words w ON w.lang=b.lang AND w.word=b.word
            LEFT JOIN manual_words m ON m.lang=b.lang AND m.word=b.word
            WHERE w.word IS NULL AND m.word IS NULL
        ) {where_sql}
        ORDER BY {order} LIMIT ? OFFSET ?
        """
        rows = self.con.execute(sql, (*params, limit, offset)).fetchall()
        out = []
        for r in rows:
            out.append({
                "lang": r["lang"], "word": r["word"], "total": int(r["total"]),
                "import_count": int(r["import_count"]), "learn_count": int(r["learn_count"]),
                "last_used": int(r["last_used"]), "manual": bool(r["manual"]), "blocked": bool(r["blocked"]),
            })
        return out


    def vocabulary_count(self, query: str = "", lang: str = "") -> int:
        q = (query or "").strip().lower()
        params: list[Any] = []
        where = []
        if lang:
            where.append("lang=?")
            params.append(lang)
        if q:
            where.append("word LIKE ? ESCAPE '\\'")
            params.append("%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
        wsql = ("WHERE " + " AND ".join(where)) if where else ""
        a = self.con.execute(f"SELECT COUNT(*) FROM words {wsql}", params).fetchone()[0]
        extra_where = [w.replace("lang", "m.lang").replace("word", "m.word") for w in where]
        extra_sql = ("WHERE " + " AND ".join(extra_where)) if extra_where else ""
        b = self.con.execute(
            f"SELECT COUNT(*) FROM manual_words m LEFT JOIN words w ON w.lang=m.lang AND w.word=m.word "
            f"{'WHERE ' if not extra_sql else extra_sql + ' AND '} w.word IS NULL", params).fetchone()[0]
        c_where = [w.replace("lang", "b.lang").replace("word", "b.word") for w in where]
        c_sql = " AND ".join(c_where) if c_where else "1=1"
        c = self.con.execute(
            "SELECT COUNT(*) FROM blocked b "
            "LEFT JOIN words w ON w.lang=b.lang AND w.word=b.word "
            "LEFT JOIN manual_words m ON m.lang=b.lang AND m.word=b.word "
            f"WHERE w.word IS NULL AND m.word IS NULL AND {c_sql}", params).fetchone()[0]
        return int(a) + int(b) + int(c)

