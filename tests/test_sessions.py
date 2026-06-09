"""Per-sender session memory — pure logic, no network."""
import time

from app.core.sessions import SeenStore, SessionStore


def test_history_is_per_sender():
    s = SessionStore()
    s.append("92300", "hi", "hello")
    s.append("92311", "salam", "walaikum")
    assert s.history("92300") == [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "hello"},
    ]
    assert len(s.history("92311")) == 2
    assert s.history("unknown") == []


def test_trims_to_max_turns():
    s = SessionStore(max_turns=4)
    for i in range(5):
        s.append("u", f"q{i}", f"a{i}")
    h = s.history("u")
    assert len(h) == 4                 # only the last 4 messages
    assert h[-1]["content"] == "a4"


def test_reset_clears_sender():
    s = SessionStore()
    s.append("u", "hi", "hello")
    s.reset("u")
    assert s.history("u") == []


def test_ttl_eviction():
    s = SessionStore(ttl_seconds=0)    # everything is immediately stale
    s.append("u", "hi", "hello")
    time.sleep(0.01)
    assert s.history("u") == []


# ── SeenStore (message-id de-dup) ────────────────────────────────────────────

def test_seen_records_then_dedupes():
    s = SeenStore()
    assert s.seen("a") is False    # first sighting → recorded
    assert s.seen("a") is True     # second → duplicate
    assert s.seen("b") is False    # unrelated id is fresh


def test_seen_empty_key_is_never_a_duplicate():
    s = SeenStore()
    assert s.seen("") is False
    assert s.seen("") is False


def test_seen_ttl_expiry():
    s = SeenStore(ttl_seconds=0)   # entries are immediately stale
    assert s.seen("a") is False
    time.sleep(0.01)
    assert s.seen("a") is False    # expired → treated as new again
