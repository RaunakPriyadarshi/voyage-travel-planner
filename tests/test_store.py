
from types import SimpleNamespace
import uuid

import pytest

import store


# ============================================================
# MOCK SUPABASE CLIENT
# ============================================================

USER_ID = "11111111-1111-4111-8111-111111111111"
TRIP_ID = "22222222-2222-4222-8222-222222222222"
SHARE_TOKEN = "33333333-3333-4333-8333-333333333333"


class FakeAuth:
    def __init__(self, user_id=USER_ID, error=None):
        self.user_id = user_id
        self.error = error

    def get_user(self):
        if self.error:
            raise self.error

        user = (
            SimpleNamespace(id=self.user_id)
            if self.user_id
            else None
        )

        return SimpleNamespace(user=user)


class FakeResponse:
    def __init__(self, data):
        self.data = data

    def execute(self):
        return self


class FakeQuery:
    def __init__(self, data=None, error=None):
        self.data = data if data is not None else []
        self.error = error
        self.operation = None
        self.payload = None
        self.filters = []
        self.selected = None
        self.ordering = None

    def select(self, columns="*"):
        assert self.operation is None, "don't chain select() after a write"
        self.selected = columns
        return self

    def order(self, column, desc=False):
        self.ordering = (column, desc)
        return self

    def insert(self, payload):
        self.operation = "insert"
        self.payload = payload
        return self

    def update(self, payload):
        self.operation = "update"
        self.payload = payload
        return self

    def delete(self):
        self.operation = "delete"
        return self

    def eq(self, column, value):
        self.filters.append((column, value))
        return self

    def execute(self):
        if self.error:
            raise self.error

        return FakeResponse(self.data)


class FakeSupabase:
    def __init__(
        self,
        user_id=USER_ID,
        table_data=None,
        rpc_data=True,
        rpc_error=None,
        auth_error=None,
    ):
        self.auth = FakeAuth(user_id, auth_error)
        self.table_data = table_data if table_data is not None else []
        self.rpc_data = rpc_data
        self.rpc_error = rpc_error
        self.last_query = None
        self.last_rpc = None

    def table(self, name):
        self.last_query = FakeQuery(self.table_data)
        self.last_table = name
        return self.last_query

    def rpc(self, name, params=None):
        self.last_rpc = (name, params)

        if self.rpc_error:
            raise self.rpc_error

        return FakeResponse(self.rpc_data)


# ============================================================
# AUTHENTICATION TESTS
# ============================================================

def test_authenticated_user_returns_user_id():
    sb = FakeSupabase()

    assert store._require_authenticated_user(sb) == USER_ID


def test_missing_authenticated_user_is_rejected():
    sb = FakeSupabase(user_id=None)

    with pytest.raises(RuntimeError, match="signed in"):
        store._require_authenticated_user(sb)


def test_authentication_error_is_handled():
    sb = FakeSupabase(auth_error=RuntimeError("Auth failed"))

    with pytest.raises(RuntimeError, match="Authentication"):
        store._require_authenticated_user(sb)


# ============================================================
# QUOTA TESTS
# ============================================================

def test_quota_allowed():
    sb = FakeSupabase(rpc_data=True)

    assert store.use_quota(sb) is True
    assert sb.last_rpc == ("use_quota", None)


def test_quota_limit_reached():
    sb = FakeSupabase(rpc_data=False)

    assert store.use_quota(sb) is False


def test_quota_rpc_error_is_handled():
    sb = FakeSupabase(rpc_error=RuntimeError("Database unavailable"))

    with pytest.raises(RuntimeError, match="daily AI quota"):
        store.use_quota(sb)


def test_quota_rejects_unexpected_response():
    sb = FakeSupabase(rpc_data=None)

    with pytest.raises(RuntimeError, match="unexpected quota"):
        store.use_quota(sb)


# ============================================================
# TRIP RETRIEVAL TESTS
# ============================================================

def test_list_trips_returns_saved_trips():
    rows = [{"id": TRIP_ID, "title": "Goa"}]
    sb = FakeSupabase(table_data=rows)

    result = store.list_trips(sb)

    assert result == rows
    assert sb.last_table == "trips"
    assert sb.last_query.ordering == ("created_at", True)


def test_list_trips_returns_empty_list():
    sb = FakeSupabase(table_data=None)

    assert store.list_trips(sb) == []


# ============================================================
# TRIP SAVE TESTS
# ============================================================

def valid_trip():
    return {
        "title": "Goa",
        "trip": {"travelers": 2},
        "plan": {"days": []},
    }


def test_save_new_trip():
    row = valid_trip()
    saved_row = {**row, "id": TRIP_ID}

    sb = FakeSupabase(table_data=[saved_row])

    result = store.save(sb, USER_ID, row)

    assert result == saved_row
    assert sb.last_query.operation == "insert"
    assert sb.last_query.payload == row
    assert "user_id" not in sb.last_query.payload


def test_save_existing_trip():
    row = {
        **valid_trip(),
        "id": TRIP_ID,
    }

    sb = FakeSupabase(table_data=[row])

    result = store.save(sb, USER_ID, row)

    assert result == row
    assert sb.last_query.operation == "update"
    assert sb.last_query.filters == [("id", TRIP_ID)]


def test_save_rejects_different_user_id():
    sb = FakeSupabase()

    with pytest.raises(PermissionError):
        store.save(sb, "different-user", valid_trip())


def test_save_rejects_non_dictionary():
    sb = FakeSupabase()

    with pytest.raises(ValueError, match="dictionary"):
        store.save(sb, USER_ID, "invalid")


def test_save_rejects_missing_fields():
    sb = FakeSupabase()

    with pytest.raises(ValueError, match="Missing fields"):
        store.save(sb, USER_ID, {"title": "Goa"})


def test_save_rejects_empty_title():
    sb = FakeSupabase()

    row = valid_trip()
    row["title"] = " "

    with pytest.raises(ValueError, match="non-empty"):
        store.save(sb, USER_ID, row)


def test_save_handles_empty_update_response():
    row = {
        **valid_trip(),
        "id": TRIP_ID,
    }

    sb = FakeSupabase(table_data=[])

    with pytest.raises(RuntimeError, match="not updated"):
        store.save(sb, USER_ID, row)


# ============================================================
# TRIP DELETE TESTS
# ============================================================

def test_delete_trip():
    sb = FakeSupabase(table_data=[{"id": TRIP_ID}])

    result = store.delete(sb, TRIP_ID)

    assert result is None
    assert sb.last_query.operation == "delete"
    assert sb.last_query.filters == [("id", TRIP_ID)]


def test_delete_rejects_invalid_uuid():
    sb = FakeSupabase()

    with pytest.raises(ValueError, match="invalid"):
        store.delete(sb, "not-a-uuid")


def test_delete_handles_missing_trip():
    sb = FakeSupabase(table_data=[])

    with pytest.raises(RuntimeError, match="not deleted"):
        store.delete(sb, TRIP_ID)


# ============================================================
# SHARING TESTS
# ============================================================

def test_enable_sharing():
    sb = FakeSupabase(table_data=[{"id": TRIP_ID}])

    token = store.share(sb, TRIP_ID, True)

    assert token is not None
    assert str(uuid.UUID(token)) == token
    assert sb.last_query.payload == {"share_token": token}


def test_disable_sharing():
    sb = FakeSupabase(table_data=[{"id": TRIP_ID}])

    result = store.share(sb, TRIP_ID, False)

    assert result is None
    assert sb.last_query.payload == {"share_token": None}


def test_share_rejects_invalid_uuid():
    sb = FakeSupabase()

    with pytest.raises(ValueError, match="invalid"):
        store.share(sb, "invalid-id")


def test_share_rejects_invalid_setting():
    sb = FakeSupabase()

    with pytest.raises(ValueError, match="True or False"):
        store.share(sb, TRIP_ID, "yes")


def test_share_handles_missing_trip():
    sb = FakeSupabase(table_data=[])

    with pytest.raises(RuntimeError, match="sharing setting"):
        store.share(sb, TRIP_ID, True)


# ============================================================
# PUBLIC SHARED TRIP TESTS
# ============================================================

def test_shared_trip_returns_rpc_data():
    shared_data = {
        "title": "Goa",
        "plan": {"days": []},
    }

    sb = FakeSupabase(rpc_data=shared_data)

    result = store.shared(sb, SHARE_TOKEN)

    assert result == shared_data
    assert sb.last_rpc == (
        "get_shared_trip",
        {"token": SHARE_TOKEN},
    )


def test_shared_trip_rejects_invalid_token():
    sb = FakeSupabase()

    assert store.shared(sb, "invalid-token") is None
    assert sb.last_rpc is None


def test_shared_trip_rejects_empty_token():
    sb = FakeSupabase()

    assert store.shared(sb, "") is None
    assert sb.last_rpc is None
