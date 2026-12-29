import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base, get_db, settings
from main import ERROR_MESSAGE_KEYS, VALIDATION_MESSAGE_KEYS, app
from models import UserRecord
from security import verify_password


TEST_JWT_SECRET = "test-only-secret-key-with-at-least-32-bytes"
test_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestSessionLocal = sessionmaker(bind=test_engine, autoflush=False, expire_on_commit=False)


def override_get_db():
    db = TestSessionLocal()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = override_get_db
settings.jwt_secret_key = SecretStr(TEST_JWT_SECRET)
client = TestClient(app)


def setup_function() -> None:
    Base.metadata.drop_all(bind=test_engine)
    Base.metadata.create_all(bind=test_engine)


def test_read_root() -> None:
    response = client.get("/", headers={"Accept-Language": "hi"})

    assert response.status_code == 200
    assert response.json() == {
        "message": "Welcome to Geo Backend",
        "message_key": "geoBackend.common.welcome",
    }


def test_common_resource_catalogs_have_matching_keys() -> None:
    locales_dir = Path(__file__).parent / "common-resources" / "locales"

    def load_locale(locale: str) -> dict[str, object]:
        catalog: dict[str, object] = {}
        for resource_file in sorted((locales_dir / locale).glob("*.json")):
            resource = json.loads(resource_file.read_text(encoding="utf-8"))
            assert catalog.keys().isdisjoint(resource.keys())
            catalog.update(resource)
        return catalog

    def flatten_keys(resource: dict[str, object], prefix: str = "") -> set[str]:
        keys: set[str] = set()
        for key, value in resource.items():
            path = f"{prefix}.{key}" if prefix else key
            if isinstance(value, dict):
                keys.update(flatten_keys(value, path))
            else:
                keys.add(path)
        return keys

    english_keys = flatten_keys(load_locale("en"))
    hindi_keys = flatten_keys(load_locale("hi"))
    assert english_keys == hindi_keys
    assert {
        "geoBackend.common.welcome",
        "geoBackend.errors.places.notFound",
        "geoBackend.errors.validation.failed",
        "shared.validation.lessThanOrEqual",
    }.issubset(english_keys)
    api_message_keys = (
        set(ERROR_MESSAGE_KEYS.values())
        | set(VALIDATION_MESSAGE_KEYS.values())
        | {"geoBackend.common.welcome"}
    )
    assert api_message_keys.issubset(english_keys)


def test_health_check() -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_openapi_schema() -> None:
    response = client.get("/openapi.json")

    assert response.status_code == 200
    schema = response.json()
    assert schema["info"]["title"] == "Geo Backend"
    assert "/auth/login" in schema["paths"]
    assert "/auth/me" in schema["paths"]
    assert schema["components"]["securitySchemes"]["HTTPBearer"]


def test_create_list_and_get_place() -> None:
    create_response = client.post(
        "/places",
        json={"name": "Gateway of India", "city": "Mumbai"},
    )

    assert create_response.status_code == 201
    assert create_response.headers["location"] == "/places/1"
    assert create_response.json() == {
        "id": 1,
        "name": "Gateway of India",
        "city": "Mumbai",
    }

    list_response = client.get("/places")
    assert list_response.status_code == 200
    assert list_response.json() == [
        {
            "id": 1,
            "name": "Gateway of India",
            "city": "Mumbai",
        }
    ]

    get_response = client.get("/places/1")
    assert get_response.status_code == 200
    assert get_response.json()["name"] == "Gateway of India"


def test_create_place_validates_payload() -> None:
    missing_field = client.post("/places", json={"name": "Gateway of India"})
    assert missing_field.status_code == 422

    whitespace = client.post(
        "/places",
        json={"name": "   ", "city": "Mumbai"},
    )
    assert whitespace.status_code == 422

    extra_field = client.post(
        "/places",
        json={"name": "India Gate", "city": "Delhi", "country": "India"},
    )
    assert extra_field.status_code == 422


def test_update_place() -> None:
    client.post("/places", json={"name": "Old Name", "city": "Mumbai"})

    response = client.put(
        "/places/1",
        json={"name": "New Name", "city": "Pune"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "id": 1,
        "name": "New Name",
        "city": "Pune",
    }


def test_delete_place() -> None:
    client.post("/places", json={"name": "Temporary", "city": "Delhi"})

    response = client.delete("/places/1")

    assert response.status_code == 204
    assert response.content == b""


def test_missing_place_returns_not_found() -> None:
    response = client.get("/places/999")

    assert response.status_code == 404
    assert response.json() == {
        "error": {
            "code": "PLACE_NOT_FOUND",
            "message": "Place 999 was not found",
            "message_key": "geoBackend.errors.places.notFound",
            "params": {"place_id": 999},
        }
    }


def test_list_places_supports_pagination_search_and_header() -> None:
    client.post("/places", json={"name": "Gateway of India", "city": "Mumbai"})
    client.post("/places", json={"name": "India Gate", "city": "Delhi"})

    response = client.get(
        "/places",
        params={"search": "india", "skip": 0, "limit": 1},
        headers={"X-Request-ID": "learning-step-5"},
    )

    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == "learning-step-5"
    assert len(response.json()) == 1


def test_invalid_path_and_query_parameters() -> None:
    invalid_id = client.get("/places/0")
    invalid_limit = client.get("/places", params={"limit": 101})

    assert invalid_id.status_code == 422
    assert invalid_limit.status_code == 422

    invalid_response = invalid_limit.json()
    assert invalid_response["error"]["code"] == "VALIDATION_ERROR"
    assert invalid_response["error"]["message"] == "Request validation failed"
    assert invalid_response["error"]["message_key"] == (
        "geoBackend.errors.validation.failed"
    )
    assert invalid_response["error"]["details"]
    assert invalid_response["error"]["details"][0]["message_key"] == (
        "shared.validation.lessThanOrEqual"
    )
    assert invalid_response["error"]["details"][0]["params"] == {"limit": 100}


def test_registration_hashes_password_and_does_not_return_it() -> None:
    response = client.post(
        "/auth/register",
        json={"email": "Learner@Example.com", "password": "correct horse battery"},
    )

    assert response.status_code == 201
    assert response.json() == {"id": 1, "email": "learner@example.com"}
    assert "password" not in response.json()
    assert "password_hash" not in response.json()

    db = TestSessionLocal()
    try:
        stored_user = db.query(UserRecord).one()
        assert stored_user.password_hash != "correct horse battery"
        assert verify_password("correct horse battery", stored_user.password_hash)
        assert not verify_password("incorrect password", stored_user.password_hash)
    finally:
        db.close()


def test_registration_rejects_duplicate_email_case_insensitively() -> None:
    payload = {"email": "Learner@Example.com", "password": "correct horse battery"}
    first = client.post("/auth/register", json=payload)
    duplicate = client.post(
        "/auth/register",
        json={"email": "learner@example.com", "password": "another secure password"},
    )

    assert first.status_code == 201
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "EMAIL_ALREADY_REGISTERED"
    assert duplicate.json()["error"]["message_key"] == (
        "geoBackend.errors.users.emailAlreadyRegistered"
    )


def test_registration_validates_email_and_password_length() -> None:
    invalid_email = client.post(
        "/auth/register",
        json={"email": "not-an-email", "password": "correct horse battery"},
    )
    short_password = client.post(
        "/auth/register",
        json={"email": "learner@example.com", "password": "too-short"},
    )

    assert invalid_email.status_code == 422
    assert short_password.status_code == 422


def test_login_returns_bearer_token_and_protected_me_endpoint() -> None:
    client.post(
        "/auth/register",
        json={"email": "Learner@Example.com", "password": "correct horse battery"},
    )

    login_response = client.post(
        "/auth/login",
        json={"email": "LEARNER@example.com", "password": "correct horse battery"},
    )

    assert login_response.status_code == 200
    token_data = login_response.json()
    assert token_data["token_type"] == "bearer"
    assert token_data["expires_in"] == 900
    assert token_data["access_token"]

    me_response = client.get(
        "/auth/me",
        headers={"Authorization": f"Bearer {token_data['access_token']}"},
    )
    assert me_response.status_code == 200
    assert me_response.json() == {"id": 1, "email": "learner@example.com"}


def test_login_uses_same_error_for_unknown_email_and_wrong_password() -> None:
    client.post(
        "/auth/register",
        json={"email": "learner@example.com", "password": "correct horse battery"},
    )

    wrong_password = client.post(
        "/auth/login",
        json={"email": "learner@example.com", "password": "incorrect password"},
    )
    unknown_email = client.post(
        "/auth/login",
        json={"email": "unknown@example.com", "password": "incorrect password"},
    )

    assert wrong_password.status_code == unknown_email.status_code == 401
    assert wrong_password.json() == unknown_email.json()
    assert wrong_password.json()["error"]["code"] == "INVALID_CREDENTIALS"


def test_me_rejects_missing_and_invalid_tokens() -> None:
    missing_token = client.get("/auth/me")
    invalid_token = client.get(
        "/auth/me",
        headers={"Authorization": "Bearer not-a-valid-token"},
    )

    for response in (missing_token, invalid_token):
        assert response.status_code == 401
        assert response.headers["www-authenticate"] == "Bearer"
        assert response.json()["error"]["code"] == "INVALID_CREDENTIALS"


def test_me_rejects_expired_token() -> None:
    now = datetime.now(timezone.utc)
    expired_token = jwt.encode(
        {
            "sub": "1",
            "iss": "geo-backend",
            "aud": "geo-backend-api",
            "iat": now - timedelta(hours=1),
            "exp": now - timedelta(minutes=1),
        },
        TEST_JWT_SECRET,
        algorithm="HS256",
    )

    response = client.get(
        "/auth/me",
        headers={"Authorization": f"Bearer {expired_token}"},
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_CREDENTIALS"
