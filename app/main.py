from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import app.handlers  # noqa: F401
from app.api.routes import router
from app.exceptions import AppError
from app.schemas import ErrorResponse

app = FastAPI(
    title="Task Management",
    version="0.1.0",
    openapi_tags=[
        {"name": "default"},
        {
            "name": "Tasks",
            "description": "Task management",
        },
        {
            "name": "Schedules",
            "description": "Schedule management",
        },
        {
            "name": "Groups",
            "description": "Group management",
        },
        {
            "name": "Runs",
            "description": "Run management",
        },
        {
            "name": "Workers",
            "description": "Worker management",
        },
    ],
)
app.include_router(router)


@app.exception_handler(AppError)
async def app_error_handler(_request: Request, exc: AppError) -> JSONResponse:
    body = ErrorResponse(code=exc.code, message=exc.message, details=exc.details)
    return JSONResponse(status_code=exc.status_code, content=body.model_dump())


@app.exception_handler(Exception)
async def unhandled_error_handler(_request: Request, exc: Exception) -> JSONResponse:
    body = ErrorResponse(code="INTERNAL_ERROR", message=str(exc), details={})
    return JSONResponse(status_code=500, content=body.model_dump())
