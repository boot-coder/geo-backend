from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base, get_db
from main import app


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
client = TestClient(app)


def setup_function() -> None:
    Base.metadata.drop_all(bind=test_engine)
    Base.metadata.create_all(bind=test_engine)


def test_read_root() -> None:
    response = client.get("/")

    assert response.status_code == 200
    assert response.json() == {"message": "Welcome to Geo Backend"}


def test_health_check() -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_openapi_schema() -> None:
    response = client.get("/openapi.json")

    assert response.status_code == 200
    assert response.json()["info"]["title"] == "Geo Backend"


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
            "code": "NOT_FOUND",
            "message": "Place 999 was not found",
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
    assert invalid_response["error"]["details"]
