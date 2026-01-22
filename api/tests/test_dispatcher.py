from unittest import mock

import pytest
from kubernetes.client.exceptions import ApiException

from submit import db, dispatcher, workflows


class Crash(BaseException):
    """Stands in for the process dying: it is not caught by the dispatcher."""


def pending(conn):
    return conn.execute("SELECT * FROM submissions.outbox WHERE dispatched_at IS NULL").fetchall()


@pytest.fixture
def run(conn):
    return db.create_run(conn, "training", "k1", {"epochs": 1})[0]


def test_crash_after_create_is_retried_without_a_duplicate(conn, run):
    cluster = set()

    def create_then_crash(run_id, tenant, params):
        cluster.add(run_id)
        raise Crash

    with pytest.raises(Crash):
        dispatcher.dispatch_once(conn, create_then_crash)
    assert len(pending(conn)) == 1

    # A real retry gets 409 from the API server, which workflows.create treats as success.
    assert dispatcher.dispatch_once(conn, lambda run_id, *_: cluster.add(run_id)) == 1
    assert cluster == {run["id"]} and pending(conn) == []


def test_failed_create_backs_off(conn, run):
    def fail(*_):
        raise RuntimeError("apiserver unavailable")

    dispatcher.dispatch_once(conn, fail)
    [row] = pending(conn)
    assert (row["attempts"], row["last_error"]) == (1, "apiserver unavailable")
    assert dispatcher.dispatch_once(conn, fail) == 0, "the row must wait for its backoff"


def test_two_dispatchers_never_claim_the_same_run(conn, run):
    with db.connect() as other:
        claimed_by_other = []
        dispatcher.dispatch_once(conn, lambda *_: claimed_by_other.append(dispatcher.dispatch_once(other)))
    assert claimed_by_other == [0]


@pytest.mark.parametrize(("status", "raises"), [(409, False), (403, True)])
def test_create_treats_only_conflict_as_success(status, raises):
    api = mock.Mock()
    api.create_namespaced_custom_object.side_effect = ApiException(status=status)
    with mock.patch.object(workflows, "api", return_value=api):
        if raises:
            with pytest.raises(ApiException):
                workflows.create("id", "training", {})
        else:
            workflows.create("id", "training", {})
