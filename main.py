from typing import Annotated
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import jwt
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
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from database import engine, get_db, settings
from models import PlaceRecord, UserRecord
from security import (
    DUMMY_PASSWORD_HASH,
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)

ERROR_MESSAGE_KEYS = {
    "HTTP_ERROR": "shared.errors.generic",
    "NOT_FOUND": "shared.errors.notFound",
    "INVALID_CREDENTIALS": "geoBackend.errors.authentication.invalidCredentials",
    "EMAIL_ALREADY_REGISTERED": "geoBackend.errors.users.emailAlreadyRegistered",
    "PLACE_NOT_FOUND": "geoBackend.errors.places.notFound",
    "VALIDATION_ERROR": "geoBackend.errors.validation.failed",
}

VALIDATION_MESSAGE_KEYS = {
    "missing": "shared.validation.required",
    "value_error": "shared.validation.invalid",
    "string_too_short": "shared.validation.tooShort",
    "string_too_long": "shared.validation.tooLong",
    "greater_than_equal": "shared.validation.greaterThanOrEqual",
    "greater_than": "shared.validation.greaterThan",
    "less_than_equal": "shared.validation.lessThanOrEqual",
    "less_than": "shared.validation.lessThan",
    "int_parsing": "shared.validation.integer",
    "int_type": "shared.validation.integer",
    "string_type": "shared.validation.string",
    "extra_forbidden": "shared.validation.extraForbidden",
}


def error_message(
    code: str,
    fallback: str,
    parameters: dict[str, object] | None = None,
) -> dict[str, object]:
    return {
        "code": code,
        "message": fallback,
        "message_key": ERROR_MESSAGE_KEYS.get(code, ERROR_MESSAGE_KEYS["HTTP_ERROR"]),
        "params": parameters or {},
    }


def validation_message(error: dict[str, object]) -> dict[str, object]:
    error_type = error.get("type")
    key = VALIDATION_MESSAGE_KEYS.get(
        error_type if isinstance(error_type, str) else "",
        VALIDATION_MESSAGE_KEYS["value_error"],
    )
    parameters: dict[str, int | float] = {}
    context = error.get("ctx")
    if isinstance(context, dict):
        for context_key in ("min_length", "max_length", "ge", "gt", "le", "lt"):
            value = context.get(context_key)
            if isinstance(value, (int, float)):
                parameters["limit"] = value
                break

    fallback = error.get("msg")
    return {
        "message": fallback if isinstance(fallback, str) else "Invalid value",
        "message_key": key,
        "params": parameters,
    }


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    del app
    if settings.jwt_secret_key is None:
        raise RuntimeError(
            "JWT_SECRET_KEY is required. Add a random secret of at least 32 bytes to the environment."
        )
    if len(settings.jwt_secret_key.get_secret_value().encode("utf-8")) < 32:
        raise RuntimeError("JWT_SECRET_KEY must contain at least 32 bytes")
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
        fallback = exc.detail.get("message", "An error occurred")
        message_key = exc.detail.get(
            "message_key",
            ERROR_MESSAGE_KEYS.get(
                code if isinstance(code, str) else "HTTP_ERROR",
                ERROR_MESSAGE_KEYS["HTTP_ERROR"],
            ),
        )
        parameters = exc.detail.get("params", {})
    else:
        code = "NOT_FOUND" if exc.status_code == status.HTTP_404_NOT_FOUND else "HTTP_ERROR"
        fallback = exc.detail if isinstance(exc.detail, str) else "An error occurred"
        error = error_message(code, fallback)
        message_key = error["message_key"]
        parameters = error["params"]
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": {
                "code": code,
                "message": fallback,
                "message_key": message_key,
                "params": parameters,
            }
        },
        headers=exc.headers,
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
            **validation_message(error),
        }
        for error in exc.errors()
    ]
    error = error_message("VALIDATION_ERROR", "Request validation failed")
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content={
            "error": {
                **error,
                "details": details,
            }
        },
    )

places_router = APIRouter(prefix="/places", tags=["places"])
auth_router = APIRouter(prefix="/auth", tags=["authentication"])
bearer_scheme = HTTPBearer(auto_error=False)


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


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email", mode="after")
    @classmethod
    def normalize_email(cls, value: EmailStr) -> str:
        return str(value).casefold()


class AccessToken(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


def authentication_error() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=error_message(
            "INVALID_CREDENTIALS",
            "Authentication credentials are invalid",
        ),
        headers={"WWW-Authenticate": "Bearer"},
    )


async def get_current_user(
    credentials: Annotated[
        HTTPAuthorizationCredentials | None,
        Depends(bearer_scheme),
    ],
    db: Annotated[Session, Depends(get_db)],
) -> UserRecord:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise authentication_error()

    try:
        claims = decode_access_token(credentials.credentials)
    except jwt.InvalidTokenError:
        raise authentication_error() from None

    subject = claims.get("sub")
    if not isinstance(subject, str) or not subject.isdecimal():
        raise authentication_error()

    user = db.query(UserRecord).filter(UserRecord.id == int(subject)).first()
    if user is None:
        raise authentication_error()
    return user


@auth_router.post(
    "/login",
    response_model=AccessToken,
    summary="Log in",
    description="Verifies account credentials and returns a short-lived bearer token.",
    responses={
        status.HTTP_401_UNAUTHORIZED: {
            "description": "Email or password is invalid",
        },
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "description": "Request body failed validation",
        },
    },
)
async def login(
    credentials: LoginRequest,
    db: Annotated[Session, Depends(get_db)],
) -> AccessToken:
    user = db.query(UserRecord).filter(UserRecord.email == credentials.email).first()
    password_matches = await run_in_threadpool(
        verify_password,
        credentials.password,
        user.password_hash if user is not None else DUMMY_PASSWORD_HASH,
    )
    if user is None or not password_matches:
        raise authentication_error()

    return AccessToken(
        access_token=create_access_token(str(user.id)),
        expires_in=settings.access_token_expire_minutes * 60,
    )


@auth_router.get(
    "/me",
    response_model=UserPublic,
    summary="Get the authenticated user",
    description="Returns the account associated with the bearer access token.",
    responses={
        status.HTTP_401_UNAUTHORIZED: {
            "description": "Bearer token is missing, invalid, or expired",
        },
    },
)
async def read_current_user(
    user: Annotated[UserRecord, Depends(get_current_user)],
) -> UserPublic:
    return UserPublic(id=user.id, email=user.email)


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
            detail=error_message(
                "EMAIL_ALREADY_REGISTERED",
                "An account with this email already exists",
            ),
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
            detail=error_message(
                "EMAIL_ALREADY_REGISTERED",
                "An account with this email already exists",
            ),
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
    return {
        "message": "Welcome to Geo Backend",
        "message_key": "geoBackend.common.welcome",
    }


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
            detail=error_message(
                "PLACE_NOT_FOUND",
                f"Place {place_id} was not found",
                {"place_id": place_id},
            ),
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
            detail=error_message(
                "PLACE_NOT_FOUND",
                f"Place {place_id} was not found",
                {"place_id": place_id},
            ),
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
            detail=error_message(
                "PLACE_NOT_FOUND",
                f"Place {place_id} was not found",
                {"place_id": place_id},
            ),
        )
    db.delete(record)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


app.include_router(places_router)
app.include_router(auth_router)
