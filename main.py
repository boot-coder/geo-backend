from fastapi import APIRouter, FastAPI, HTTPException, Response, status


app = FastAPI(
    title="Geo Backend",
    description="Backend API for learning professional FastAPI development.",
    version="0.1.0",
)

places_router = APIRouter(prefix="/places", tags=["places"])
places: dict[int, dict[str, str]] = {}
next_place_id = 1


@app.get("/")
async def read_root() -> dict[str, str]:
    return {"message": "Welcome to Geo Backend"}


@app.get("/health")
async def health_check() -> dict[str, str]:
    return {"status": "ok"}


@places_router.get("")
async def list_places() -> dict[int, dict[str, str]]:
    return places


@places_router.post("", status_code=status.HTTP_201_CREATED)
async def create_place(place: dict[str, str]) -> dict[str, str | int]:
    global next_place_id

    place_id = next_place_id
    next_place_id += 1
    places[place_id] = place
    return {"id": place_id, **place}


@places_router.get("/{place_id}")
async def get_place(place_id: int) -> dict[str, str | int]:
    place = places.get(place_id)
    if place is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Place {place_id} was not found",
        )
    return {"id": place_id, **place}


@places_router.put("/{place_id}")
async def update_place(place_id: int, place: dict[str, str]) -> dict[str, str | int]:
    if place_id not in places:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Place {place_id} was not found",
        )
    places[place_id] = place
    return {"id": place_id, **place}


@places_router.delete("/{place_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_place(place_id: int) -> Response:
    if place_id not in places:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Place {place_id} was not found",
        )
    del places[place_id]
    return Response(status_code=status.HTTP_204_NO_CONTENT)


app.include_router(places_router)
