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


@places_router.get(
    "",
    summary="List places",
    description="Returns all places currently stored by the service.",
)
async def list_places() -> dict[int, dict[str, str]]:
    return places


@places_router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    summary="Create a place",
    description="Creates a new place and returns it with its generated identifier.",
)
async def create_place(place: dict[str, str]) -> dict[str, str | int]:
    global next_place_id

    place_id = next_place_id
    next_place_id += 1
    places[place_id] = place
    return {"id": place_id, **place}


@places_router.get(
    "/{place_id}",
    summary="Get a place",
    description="Returns one place by its numeric identifier.",
    responses={
        status.HTTP_404_NOT_FOUND: {
            "description": "Place was not found",
        },
    },
)
async def get_place(place_id: int) -> dict[str, str | int]:
    place = places.get(place_id)
    if place is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Place {place_id} was not found",
        )
    return {"id": place_id, **place}


@places_router.put(
    "/{place_id}",
    summary="Update a place",
    description="Replaces the content of an existing place.",
    responses={
        status.HTTP_404_NOT_FOUND: {
            "description": "Place was not found",
        },
    },
)
async def update_place(place_id: int, place: dict[str, str]) -> dict[str, str | int]:
    if place_id not in places:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Place {place_id} was not found",
        )
    places[place_id] = place
    return {"id": place_id, **place}


@places_router.delete(
    "/{place_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a place",
    description="Deletes an existing place. A successful response has no body.",
    responses={
        status.HTTP_204_NO_CONTENT: {
            "description": "Place deleted successfully",
        },
        status.HTTP_404_NOT_FOUND: {
            "description": "Place was not found",
        },
    },
)
async def delete_place(place_id: int) -> Response:
    if place_id not in places:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Place {place_id} was not found",
        )
    del places[place_id]
    return Response(status_code=status.HTTP_204_NO_CONTENT)


app.include_router(places_router)
