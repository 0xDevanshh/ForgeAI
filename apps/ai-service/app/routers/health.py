from fastapi import APIRouter, Response, status

from app.services.db import check_db_connection

router = APIRouter(prefix="/health")


@router.get("/live")
def liveness() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready")
async def readiness(response: Response) -> dict[str, str]:
    # Postgres holds the code chunks and their embeddings too (pgvector), so
    # it is the only datastore this service needs to serve queries.
    db_ok = await check_db_connection()

    response.status_code = status.HTTP_200_OK if db_ok else status.HTTP_503_SERVICE_UNAVAILABLE
    return {
        "status": "ok" if db_ok else "unavailable",
        "db": "up" if db_ok else "down",
    }
