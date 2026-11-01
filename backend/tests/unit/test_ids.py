from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from itertools import count
from re import fullmatch
from threading import Lock

from sqlalchemy import create_engine, text

from src.memory import ids


class _Result:
    def __init__(self, value):
        self.value = value

    def scalar_one(self):
        return self.value


class _SequenceConnection:
    def __init__(self, sequence, lock):
        self.sequence = sequence
        self.lock = lock

    def execute(self, statement, parameters):
        assert "nextval" in str(statement)
        # The request search_path chooses public or the isolated evaluation schema.
        assert parameters["sequence_name"] == "event_id_seq"
        with self.lock:
            value = next(self.sequence)
        return _Result(value)


class _SequenceEngine:
    class Dialect:
        name = "postgresql"

    dialect = Dialect()

    def __init__(self):
        self.lock = Lock()
        self.sequence = count(1)

    @contextmanager
    def begin(self):
        yield _SequenceConnection(self.sequence, self.lock)


def test_event_ids_use_minimum_six_digit_suffix_and_expand():
    assert ids.format_event_id(1) == "EVT000001"
    assert ids.format_event_id(1_000_000) == "EVT1000000"


def test_event_sequence_allocations_are_unique_under_concurrency():
    engine = _SequenceEngine()
    with ThreadPoolExecutor(max_workers=16) as pool:
        allocated = list(pool.map(lambda _: ids.next_event_id(engine), range(500)))

    assert len(set(allocated)) == 500
    assert all(fullmatch(r"EVT[0-9]{6,}", value) for value in allocated)


def test_sqlite_adapter_allocates_after_existing_event_ids(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'ids.sqlite3'}")
    try:
        with engine.begin() as connection:
            connection.execute(
                text("CREATE TABLE working_events (event_id TEXT PRIMARY KEY)")
            )
            connection.execute(
                text("INSERT INTO working_events(event_id) VALUES ('EVT000014')")
            )
        with engine.begin() as connection:
            assert ids.next_event_id(engine, connection) == "EVT000015"
    finally:
        engine.dispose()


def test_turn_ids_are_derived_from_session_and_turn_number():
    assert ids.format_turn_id("S000001", 1) == "S000001-T001"
    assert ids.format_turn_id("S000001", 12) == "S000001-T012"
    assert ids.is_canonical_turn_id("S000004-T003")
    assert ids.is_valid_turn_id("T0123456789abcdefghijkl")
    assert ids.is_valid_order_id(ids.new_order_id())


def test_turn_ids_follow_secure_base64url_shape():
    turn_ids = {ids.new_turn_id() for _ in range(100)}
    assert len(turn_ids) == 100
    assert all(fullmatch(r"T[A-Za-z0-9_-]{22}", turn_id) for turn_id in turn_ids)
