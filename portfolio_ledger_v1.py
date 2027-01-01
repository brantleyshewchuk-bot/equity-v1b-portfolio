
from pathlib import Path
from contextlib import closing
from decimal import Decimal
import sqlite3
import json
import hashlib
import datetime
import math


def need(ok, msg):
    if not ok:
        raise ValueError(msg)


def native(x):
    if isinstance(x, dict):
        need(
            all(isinstance(k, str) for k in x),
            "Nonstring JSON key"
        )
        return {
            k: native(v)
            for k, v in x.items()
        }

    if isinstance(x, (tuple, list)):
        return [native(y) for y in x]

    if x is None or type(x) in (str, bool, int):
        return x

    if isinstance(x, Decimal):
        need(x.is_finite(), "Nonfinite Decimal")
        return str(x)

    if isinstance(x, float):
        need(math.isfinite(x), "Nonfinite value")
        return x

    if isinstance(
        x, (datetime.date, datetime.datetime)
    ):
        return x.isoformat()

    if hasattr(x, "item"):
        return native(x.item())

    raise ValueError(
        "Unsupported ledger JSON type: "
        + type(x).__name__
    )


def enc(x):
    return json.dumps(
        native(x),
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False
    )


def clone(x):
    return json.loads(enc(x))


def digest(*x):
    return hashlib.sha256(
        enc(list(x)).encode()
    ).hexdigest()


def check_path(path):
    p = Path(path).expanduser().resolve()

    need(
        not str(p).startswith("/content/drive/")
        and p != Path("/content/drive"),
        "SQLite must use a local persistent filesystem, "
        "not mounted Drive"
    )

    return p


class PaperLedger:

    def __init__(self, path, validator, reducer):
        self.path = check_path(path)
        self.validator = validator
        self.reducer = reducer

    def connect(self, readonly=False):

        need(
            self.path.is_file(),
            "Ledger database does not exist"
        )

        c = sqlite3.connect(
            self.path.as_uri()
            + ("?mode=ro" if readonly else "?mode=rw"),
            uri=True,
            timeout=15,
            isolation_level=None
        )

        if readonly:
            c.execute("PRAGMA query_only=ON")
        else:
            c.execute("PRAGMA synchronous=FULL")

        return c

    def create(self, state):

        self.validator(state)

        need(
            state["Practical"] is None
            and state["Theoretical"] is None,
            "Genesis must be unfunded"
        )

        self.path.parent.mkdir(
            parents=True,
            exist_ok=True
        )

        # Exclusive creation: never overwrite a database.
        with self.path.open("xb"):
            pass

        with closing(self.connect()) as c:

            c.execute("BEGIN IMMEDIATE")

            try:
                c.execute("""
                    CREATE TABLE ledger(
                        revision INTEGER PRIMARY KEY,
                        event_id TEXT UNIQUE NOT NULL,
                        event TEXT NOT NULL,
                        state TEXT NOT NULL,
                        parent TEXT NOT NULL,
                        checksum TEXT NOT NULL
                    )
                """)

                body = enc(state)

                event = enc({
                    "Id": "GENESIS",
                    "Type": "GENESIS"
                })

                c.execute(
                    "INSERT INTO ledger VALUES(?,?,?,?,?,?)",
                    (
                        0,
                        "GENESIS",
                        event,
                        body,
                        "",
                        digest(
                            0, "GENESIS", event, body, ""
                        )
                    )
                )

                c.commit()

            except BaseException:
                c.rollback()
                raise

        return self.recover()

    def _scan(self, c, replay=False):

        last = None
        previous = ""
        old = None

        rows = c.execute("""
            SELECT revision, event_id, event, state,
                   parent, checksum
            FROM ledger
            ORDER BY revision
        """)

        for index, row in enumerate(rows):

            rev, eid, event, body, parent, checksum = row

            need(
                rev == index
                and parent == previous
                and checksum == digest(
                    rev, eid, event, body, parent
                ),
                "Ledger hash-chain/revision failure"
            )

            e = json.loads(event)
            s = json.loads(body)

            need(
                e.get("Id") == eid,
                "Event ID inconsistency"
            )

            self.validator(s)

            if index == 0:

                need(
                    eid == "GENESIS"
                    and s["Practical"] is None
                    and s["Theoretical"] is None,
                    "Invalid genesis"
                )

            elif replay:

                need(
                    enc(
                        self.reducer(
                            clone(old),
                            clone(e)
                        )
                    ) == body,
                    "Deterministic event replay mismatch: "
                    + eid
                )

            last = (rev, s, checksum)
            previous = checksum
            old = s

        need(last is not None, "Empty ledger")

        return last

    def recover(self, replay=False):

        with closing(self.connect(True)) as c:

            c.execute("BEGIN")

            need(
                c.execute(
                    "PRAGMA integrity_check"
                ).fetchone()[0] == "ok",
                "SQLite integrity check failed"
            )

            return self._scan(c, replay)

    def append(self, expected, event):

        e = clone(event)
        eid = e.get("Id")

        need(
            isinstance(eid, str)
            and eid.strip()
            and eid != "GENESIS",
            "Invalid event ID"
        )

        payload = enc(e)

        with closing(self.connect()) as c:

            c.execute("BEGIN IMMEDIATE")

            try:

                rev, state, parent = self._scan(c)

                old = c.execute(
                    "SELECT event FROM ledger WHERE event_id=?",
                    (eid,)
                ).fetchone()

                if old:

                    need(
                        old[0] == payload,
                        "Conflicting event ID"
                    )

                    c.rollback()

                    return (
                        rev,
                        state,
                        "IDEMPOTENT_RETRY"
                    )

                need(
                    type(expected) is int
                    and rev == expected,
                    "Stale writer revision"
                )

                updated = self.reducer(
                    clone(state),
                    e
                )

                self.validator(updated)

                body = enc(updated)
                n = rev + 1

                c.execute(
                    "INSERT INTO ledger VALUES(?,?,?,?,?,?)",
                    (
                        n,
                        eid,
                        payload,
                        body,
                        parent,
                        digest(
                            n, eid, payload, body, parent
                        )
                    )
                )

                c.commit()

                return n, updated, "COMMITTED"

            except BaseException:

                c.rollback()
                raise

    def backup(self, target):

        target = check_path(target)

        target.parent.mkdir(
            parents=True,
            exist_ok=True
        )

        with target.open("xb"):
            pass

        with closing(self.connect(True)) as source:
            with closing(
                sqlite3.connect(target)
            ) as destination:
                source.backup(destination)

        return PaperLedger(
            target,
            self.validator,
            self.reducer
        ).recover(replay=True)
