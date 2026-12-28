from fastapi import FastAPI


app = FastAPI(
    title="Geo Backend",
    description="Backend API for learning professional FastAPI development.",
    version="0.1.0",
)


@app.get("/")
async def read_root() -> dict[str, str]:
    return {"message": "Welcome to Geo Backend"}


@app.get("/health")
async def health_check() -> dict[str, str]:
    return {"status": "ok"}
