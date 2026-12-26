
"""Supabase authentication and trip storage.

Uses the Supabase anon/publishable key.

Security requirements:
- Row Level Security (RLS) enforces trip ownership.
- Never use the Supabase service_role key.
- Public trip sharing uses the restricted get_shared_trip RPC.
"""

import os
import uuid
from typing import Any


def client():
    """Create and return a Supabase client."""

    from supabase import create_client

    url = os.getenv("SUPABASE_URL", "").strip()
    key = os.getenv("SUPABASE_ANON_KEY", "").strip()

    if not url:
        raise RuntimeError(
            "SUPABASE_URL is missing from the environment."
        )

    if not key:
        raise RuntimeError(
            "SUPABASE_ANON_KEY is missing from the environment."
        )

    return create_client(url, key)


def _require_authenticated_user(sb) -> str:
    """Return the authenticated user's ID or raise an error."""

    try:
        response = sb.auth.get_user()
        user = response.user
        user_id = getattr(user, "id", None)
    except Exception as exc:
        raise RuntimeError(
            "Authentication could not be verified. Please sign in again."
        ) from exc

    if not user_id:
        raise RuntimeError(
            "You must be signed in to perform this operation."
        )

    return str(user_id)


def _normalize_uuid(value: str, field_name: str) -> str:
    """Validate and normalize a UUID."""

    if not value:
        raise ValueError(
            f"A {field_name} is required."
        )

    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError(
            f"The supplied {field_name} is invalid."
        ) from exc


def use_quota(sb) -> bool:
    """Atomically consume one daily AI-generation quota."""

    _require_authenticated_user(sb)

    try:
        result = sb.rpc("use_quota").execute()
    except Exception as exc:
        raise RuntimeError(
            "Could not verify or consume your daily AI quota. "
            "Please try again."
        ) from exc

    if result.data is True:
        return True

    if result.data is False:
        return False

    raise RuntimeError(
        "Supabase returned an unexpected quota response."
    )


def list_trips(sb) -> list[dict[str, Any]]:
    """Return trips visible to the authenticated user.

    Supabase RLS enforces ownership.
    """

    _require_authenticated_user(sb)

    try:
        result = (
            sb.table("trips")
            .select("*")
            .order("created_at", desc=True)
            .execute()
        )
    except Exception as exc:
        raise RuntimeError(
            "Could not retrieve your saved trips."
        ) from exc

    if result.data is None:
        return []

    if not isinstance(result.data, list):
        raise RuntimeError(
            "Supabase returned an unexpected trips response."
        )

    return result.data


def save(
    sb,
    user_id: str,
    row: dict[str, Any],
) -> dict[str, Any]:
    """Insert a new trip or update an existing trip.

    RLS ensures that the authenticated user owns the trip.
    """

    authenticated_user_id = _require_authenticated_user(sb)

    if not isinstance(row, dict):
        raise ValueError("Trip data must be a dictionary.")

    if user_id and str(user_id) != authenticated_user_id:
        raise PermissionError(
            "The supplied user ID does not match the authenticated user."
        )

    required_fields = ("title", "trip", "plan")

    missing = [
        field
        for field in required_fields
        if field not in row
    ]

    if missing:
        raise ValueError(
            "Cannot save trip. Missing fields: "
            + ", ".join(missing)
        )

    if not isinstance(row["title"], str) or not row["title"].strip():
        raise ValueError("Trip title must be a non-empty string.")

    data = {
        field: row[field]
        for field in required_fields
    }

    trip_id = row.get("id")

    try:
        if trip_id:
            normalized_id = _normalize_uuid(
                trip_id,
                "trip ID",
            )

            result = (
                sb.table("trips")
                .update(data)
                .eq("id", normalized_id)
                .execute()
            )

            if not result.data:
                raise RuntimeError(
                    "The trip was not updated. It may have been "
                    "deleted or you may not have permission to edit it."
                )

            return result.data[0]

        # The database default auth.uid() determines ownership.
        # Do not accept user_id from frontend data.
        result = (
            sb.table("trips")
            .insert(data)
            .execute()
        )

        if not result.data:
            raise RuntimeError(
                "Supabase did not return the newly saved trip."
            )

        return result.data[0]

    except (ValueError, PermissionError, RuntimeError):
        raise
    except Exception as exc:
        raise RuntimeError(
            "Could not save your trip to Supabase."
        ) from exc


def delete(sb, trip_id: str) -> None:
    """Delete a trip owned by the authenticated user.

    RLS prevents deletion of another user's trip.
    """

    _require_authenticated_user(sb)

    normalized_id = _normalize_uuid(
        trip_id,
        "trip ID",
    )

    try:
        result = (
            sb.table("trips")
            .delete()
            .eq("id", normalized_id)
            .execute()
        )

        if not result.data:
            raise RuntimeError(
                "The trip was not deleted. It may already be deleted "
                "or you may not have permission to delete it."
            )

    except RuntimeError:
        raise
    except Exception as exc:
        raise RuntimeError(
            "Could not delete the selected trip."
        ) from exc


def share(
    sb,
    trip_id: str,
    on: bool = True,
) -> str | None:
    """Enable or disable public sharing for a trip.

    Returns the sharing token when enabled, or None when disabled.

    RLS ensures that only the owner can change the token.
    """

    _require_authenticated_user(sb)

    normalized_id = _normalize_uuid(
        trip_id,
        "trip ID",
    )

    if not isinstance(on, bool):
        raise ValueError(
            "The sharing setting must be True or False."
        )

    token = str(uuid.uuid4()) if on else None

    try:
        result = (
            sb.table("trips")
            .update({"share_token": token})
            .eq("id", normalized_id)
            .execute()
        )

        if not result.data:
            raise RuntimeError(
                "The sharing setting could not be updated. "
                "The trip may not exist or you may not own it."
            )

        return token

    except RuntimeError:
        raise
    except Exception as exc:
        raise RuntimeError(
            "Could not update the trip's sharing settings."
        ) from exc


def shared(sb, token: str) -> dict[str, Any] | None:
    """Retrieve a publicly shared trip using its sharing token.

    This intentionally does not require authentication.
    The restricted Supabase RPC controls which trip fields are exposed.
    """

    if not token:
        return None

    try:
        normalized_token = _normalize_uuid(
            token,
            "sharing token",
        )
    except ValueError:
        return None

    try:
        result = sb.rpc(
            "get_shared_trip",
            {"token": normalized_token},
        ).execute()

    except Exception as exc:
        raise RuntimeError(
            "Could not retrieve the shared trip. Please try again."
        ) from exc

    data = getattr(result, "data", None)

    # A missing or disabled sharing token returns no trip.
    if data is None:
        return None

    if not isinstance(data, dict):
        raise RuntimeError(
            "Supabase returned an unexpected shared-trip response."
        )

    if "title" not in data or "plan" not in data:
        raise RuntimeError(
            "Supabase returned incomplete shared-trip data."
        )

    if not isinstance(data["title"], str):
        raise RuntimeError(
            "Supabase returned an invalid shared-trip title."
        )

    if not isinstance(data["plan"], dict):
        raise RuntimeError(
            "Supabase returned an invalid shared-trip plan."
        )

    return data
