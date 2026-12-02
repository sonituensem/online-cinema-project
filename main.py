import os
from contextlib import asynccontextmanager
from secrets import compare_digest
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from sqlalchemy import literal, select

from cinema.database import Database, database_url, make_engine
from cinema.routes import (
    accounts,
    catalog,
    commerce,
    email_pages,
    interactions,
    moderation,
    payments,
    profiles,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    engine = make_engine(database_url())
    app.state.engine = engine
    try:
        yield
    finally:
        engine.dispose()


app = FastAPI(
    title="Online Cinema API", version="1.0.0", lifespan=lifespan,
    docs_url=None, redoc_url=None, openapi_url=None,
)
app.include_router(catalog.router)
app.include_router(accounts.router)
app.include_router(email_pages.router)
app.include_router(interactions.router)
app.include_router(moderation.router)
app.include_router(commerce.router)
app.include_router(payments.router)
app.include_router(profiles.router)
basic_auth = HTTPBasic()


def require_docs_auth(credentials: Annotated[HTTPBasicCredentials, Depends(basic_auth)]):
    username = os.getenv("DOCS_USERNAME", "")
    password = os.getenv("DOCS_PASSWORD", "")
    valid_username = compare_digest(credentials.username.encode(), username.encode())
    valid_password = compare_digest(credentials.password.encode(), password.encode())
    if not (username and password and valid_username and valid_password):
        raise HTTPException(401, "Authentication required", headers={"WWW-Authenticate": "Basic"})


@app.get("/docs", include_in_schema=False, dependencies=[Depends(require_docs_auth)])
def swagger_docs(request: Request):
    return get_swagger_ui_html(
        openapi_url=request.url_for("openapi_schema").path, title="Online Cinema API",
    )


@app.get("/openapi.json", include_in_schema=False, dependencies=[Depends(require_docs_auth)])
def openapi_schema():
    return app.openapi()


@app.get("/health", include_in_schema=False)
def health(db: Database) -> dict[str, str]:
    db.scalar(select(literal(1)))
    return {"status": "ok"}
