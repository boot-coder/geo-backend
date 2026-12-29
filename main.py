from typing import Annotated
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import (
    APIRouter,
    Depends,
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
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from sqlalchemy.exc import IntegrityError
from sqlalchemy import or_
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from database import engine, get_db
from models import PlaceRecord, UserRecord
from security import hash_password


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    del app
    yield
    engine.dispose()


app = FastAPI(
    title="Geo Backend",
    description="Backend API for learning professional FastAPI development.",
    version="0.1.0",
    lifespan=lifespan,
)


@app.exception_handler(HTTPException)
async def http_exception_handler(
    request: Request,
    exc: HTTPException,
) -> JSONResponse:
    del request
    if isinstance(exc.detail, dict):
        code = exc.detail.get("code", "HTTP_ERROR")
        message = exc.detail.get("message", "An error occurred")
    else:
        message = exc.detail
        code = "NOT_FOUND" if exc.status_code == status.HTTP_404_NOT_FOUND else "HTTP_ERROR"
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": {
                "code": code,
                "message": message,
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
auth_router = APIRouter(prefix="/auth", tags=["authentication"])


class UserRegister(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(min_length=12, max_length=128)

    @field_validator("email", mode="after")
    @classmethod
    def normalize_email(cls, value: EmailStr) -> str:
        return str(value).casefold()


class UserPublic(BaseModel):
    id: int
    email: EmailStr


@auth_router.post(
    "/register",
    status_code=status.HTTP_201_CREATED,
    summary="Register an account",
    description="Creates an account and stores only a one-way password hash.",
    response_model=UserPublic,
    responses={
        status.HTTP_409_CONFLICT: {
            "description": "An account with this email already exists",
        },
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "description": "Request body failed validation",
        },
    },
)
async def register_user(
    user: UserRegister,
    db: Annotated[Session, Depends(get_db)],
) -> UserPublic:
    existing_user = db.query(UserRecord).filter(UserRecord.email == user.email).first()
    if existing_user is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "EMAIL_ALREADY_REGISTERED",
                "message": "An account with this email already exists",
            },
        )

    hashed_password = await run_in_threadpool(hash_password, user.password)
    record = UserRecord(email=user.email, password_hash=hashed_password)
    db.add(record)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "EMAIL_ALREADY_REGISTERED",
                "message": "An account with this email already exists",
            },
        ) from exc
    db.refresh(record)
    return UserPublic(id=record.id, email=record.email)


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
    db: Annotated[Session, Depends(get_db)],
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

    query = db.query(PlaceRecord)
    if search is not None:
        search_pattern = f"%{search}%"
        query = query.filter(
            or_(
                PlaceRecord.name.ilike(search_pattern),
                PlaceRecord.city.ilike(search_pattern),
            )
        )
    paginated_places = query.offset(skip).limit(limit).all()
    return [
        PlacePublic(id=place.id, name=place.name, city=place.city)
        for place in paginated_places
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
async def create_place(
    response: Response,
    place: PlaceCreate,
    db: Annotated[Session, Depends(get_db)],
) -> PlacePublic:
    record = PlaceRecord(name=place.name, city=place.city)
    db.add(record)
    db.commit()
    db.refresh(record)
    response.headers["Location"] = f"/places/{record.id}"
    return PlacePublic(id=record.id, name=record.name, city=record.city)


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
    db: Annotated[Session, Depends(get_db)],
) -> PlacePublic:
    place = db.query(PlaceRecord).filter(PlaceRecord.id == place_id).first()
    if place is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Place {place_id} was not found",
        )
    return PlacePublic(id=place.id, name=place.name, city=place.city)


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
    db: Annotated[Session, Depends(get_db)],
) -> PlacePublic:
    record = db.query(PlaceRecord).filter(PlaceRecord.id == place_id).first()
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Place {place_id} was not found",
        )
    record.name = place.name
    record.city = place.city
    db.commit()
    db.refresh(record)
    return PlacePublic(id=record.id, name=record.name, city=record.city)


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
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    record = db.query(PlaceRecord).filter(PlaceRecord.id == place_id).first()
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Place {place_id} was not found",
        )
    db.delete(record)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


app.include_router(places_router)
app.include_router(auth_router)
