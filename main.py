from typing import Annotated

from fastapi import (
    APIRouter,
    FastAPI,
    Header,
    HTTPException,
    Path,
    Query,
    Request,
    Response,
    status,
)
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator


app = FastAPI(
    title="Geo Backend",
    description="Backend API for learning professional FastAPI development.",
    version="0.1.0",
)


@app.exception_handler(HTTPException)
async def http_exception_handler(
    request: Request,
    exc: HTTPException,
) -> JSONResponse:
    del request
    code = exc.detail if isinstance(exc.detail, str) else "HTTP_ERROR"
    if exc.status_code == status.HTTP_404_NOT_FOUND:
        code = "NOT_FOUND"
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": {
                "code": code,
                "message": exc.detail,
            }
        },
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request,
    exc: RequestValidationError,
) -> JSONResponse:
    del request
    details = [
        {
            "location": ".".join(str(part) for part in error["loc"]),
            "message": error["msg"],
        }
        for error in exc.errors()
    ]
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content={
            "error": {
                "code": "VALIDATION_ERROR",
                "message": "Request validation failed",
                "details": details,
            }
        },
    )

places_router = APIRouter(prefix="/places", tags=["places"])


class PlaceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=100)
    city: str = Field(min_length=1, max_length=100)

    @field_validator("name", "city")
    @classmethod
    def trim_whitespace(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not contain only whitespace")
        return value


class PlaceUpdate(PlaceCreate):
    pass


class PlacePublic(BaseModel):
    id: int
    name: str
    city: str


places: dict[int, PlaceCreate] = {}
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
    response_model=list[PlacePublic],
)
async def list_places(
    response: Response,
    skip: Annotated[int, Query(ge=0, description="Number of places to skip")] = 0,
    limit: Annotated[
        int,
        Query(ge=1, le=100, description="Maximum number of places to return"),
    ] = 10,
    search: Annotated[
        str | None,
        Query(min_length=1, max_length=100, description="Filter by place name or city"),
    ] = None,
    x_request_id: Annotated[
        str | None,
        Header(alias="X-Request-ID", min_length=1),
    ] = None,
) -> list[PlacePublic]:
    if x_request_id is not None:
        response.headers["X-Request-ID"] = x_request_id

    filtered_places = [
        (place_id, place)
        for place_id, place in places.items()
        if search is None
        or search.casefold() in place.name.casefold()
        or search.casefold() in place.city.casefold()
    ]
    paginated_places = filtered_places[skip : skip + limit]
    return [
        PlacePublic(id=place_id, **place.model_dump())
        for place_id, place in paginated_places
    ]


@places_router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    summary="Create a place",
    description="Creates a new place and returns it with its generated identifier.",
    response_model=PlacePublic,
    responses={
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "description": "Request body failed validation",
        },
    },
)
async def create_place(response: Response, place: PlaceCreate) -> PlacePublic:
    global next_place_id

    place_id = next_place_id
    next_place_id += 1
    places[place_id] = place
    response.headers["Location"] = f"/places/{place_id}"
    return PlacePublic(id=place_id, **place.model_dump())


@places_router.get(
    "/{place_id}",
    summary="Get a place",
    description="Returns one place by its numeric identifier.",
    responses={
        status.HTTP_404_NOT_FOUND: {
            "description": "Place was not found",
        },
    },
    response_model=PlacePublic,
)
async def get_place(
    place_id: Annotated[int, Path(gt=0, description="Numeric place identifier")],
) -> PlacePublic:
    place = places.get(place_id)
    if place is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Place {place_id} was not found",
        )
    return PlacePublic(id=place_id, **place.model_dump())


@places_router.put(
    "/{place_id}",
    summary="Update a place",
    description="Replaces the content of an existing place.",
    responses={
        status.HTTP_404_NOT_FOUND: {
            "description": "Place was not found",
        },
    },
    response_model=PlacePublic,
)
async def update_place(
    place_id: Annotated[int, Path(gt=0, description="Numeric place identifier")],
    place: PlaceUpdate,
) -> PlacePublic:
    if place_id not in places:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Place {place_id} was not found",
        )
    places[place_id] = place
    return PlacePublic(id=place_id, **place.model_dump())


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
async def delete_place(
    place_id: Annotated[int, Path(gt=0, description="Numeric place identifier")],
) -> Response:
    if place_id not in places:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Place {place_id} was not found",
        )
    del places[place_id]
    return Response(status_code=status.HTTP_204_NO_CONTENT)


app.include_router(places_router)
