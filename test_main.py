from fastapi.testclient import TestClient

from main import app, places


client = TestClient(app)


def reset_places() -> None:
    places.clear()
    import main

    main.next_place_id = 1


def setup_function() -> None:
    reset_places()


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
    assert create_response.json() == {
        "id": 1,
        "name": "Gateway of India",
        "city": "Mumbai",
    }

    list_response = client.get("/places")
    assert list_response.status_code == 200

    get_response = client.get("/places/1")
    assert get_response.status_code == 200
    assert get_response.json()["name"] == "Gateway of India"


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
        "detail": "Place 999 was not found",
    }
