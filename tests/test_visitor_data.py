"""What visitors leave behind: deleted after a day, and never shown to another cohort's agents."""
from datetime import UTC, datetime

from sqlalchemy import text

from understory.domain.models import EvidenceItem


def _age(c, table, ident):
    c.execute(text(f"UPDATE {table} SET created_at = now() - interval '25 hours' WHERE id = :i"), {"i": ident})


def _cohort(db, c, blob, via="visitor", old=True, **kw):
    cid = db.create_cohort(c, "x", "kodagu", "coffee", 1, **kw)
    pid = db.create_plot(c, cid, {"fields": {}, "documents": [blob]} | ({"via": via} if via else {}), "IN", "coffee")
    if old:
        _age(c, "cohorts", cid)
    return cid, pid


def test_expired_visitor_data_goes_and_everything_else_stays(db):
    with db.tx() as c:
        mine, shared, sent, evidenced, fresh = (db.put_blob(c, x, "image/png") for x in (b"1", b"2", b"3", b"4", b"5"))
        gone, _ = _cohort(db, c, mine)
        gone_too, _ = _cohort(db, c, shared)
        recent, _ = _cohort(db, c, fresh, old=False)
        demo, plot = _cohort(db, c, shared, is_demo=True)
        private, _ = _cohort(db, c, shared, via=None)
        db.add_message(c, plot, "in", "kn", "photo", blob_ids=[sent])
        db.put_evidence(c, EvidenceItem(id="ev_1", plot_id=plot, kind="photo", tool="photo", inputs_sha256="x",
                                        payload={}, blob_ids=[evidenced], created_at=datetime.now(UTC)))
        for b in (mine, shared, sent, evidenced, fresh):
            _age(c, "blobs", b)
    with db.tx() as c:
        assert db.purge_visitors(c, 24) == 2
    with db.tx() as c:
        assert not db.cohort(c, gone) and not db.cohort(c, gone_too)
        assert db.cohort(c, recent) and db.cohort(c, demo) and db.cohort(c, private)
        assert [bool(db.blob(c, b)) for b in (mine, shared, sent, evidenced, fresh)] == [False, True, True, True, True]


def test_a_recorded_run_is_never_purged(db):
    with db.tx() as c:
        cid, _ = _cohort(db, c, "none")
        c.execute(text("UPDATE cohorts SET recorded_at = now()"))
        assert db.purge_visitors(c, 24) == 0 and db.cohort(c, cid)


def test_a_file_sent_again_is_kept_for_its_new_owner(db):
    with db.tx() as c:
        b = db.put_blob(c, b"again", "image/png")
        _age(c, "blobs", b)
        assert db.put_blob(c, b"again", "image/png") == b
        db.purge_visitors(c, 24)
        assert db.blob(c, b)


def test_a_demo_review_is_a_precedent_only_inside_its_cohort(db):
    with db.tx() as c:
        a, _ = _cohort(db, c, "x")
        b, _ = _cohort(db, c, "y")
        db.add_precedent(c, "kodagu", {}, "INCONCLUSIVE", "approve", "a stranger wrote this", only_cohort=a)
        db.add_precedent(c, "kodagu", {}, "INCONCLUSIVE", "approve", "a signed-in reviewer wrote this")
        assert len(db.precedents(c, "kodagu", a)) == 2
        assert [r["justification"] for r in db.precedents(c, "kodagu", b)] == ["a signed-in reviewer wrote this"]
        db.purge_visitors(c, 24)
        assert len(db.precedents(c, "kodagu", a)) == 1
