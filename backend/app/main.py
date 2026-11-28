import os
from fastapi import FastAPI
from fastapi.responses import JSONResponse
import psycopg
from .identity import router
from .attendance import router as attendance_router
from .tasks import router as tasks_router
from .reports import router as reports_router
from .dashboard import router as dashboard_router

app = FastAPI(title="EA & FS API", version="0.1.0", docs_url=None, redoc_url=None)
from .trusted_proxy import TrustedProxyMiddleware
app.add_middleware(TrustedProxyMiddleware)

from .employee_services import router as employee_services_router
app.include_router(employee_services_router)
from .direct_reports import router as direct_reports_router
app.include_router(direct_reports_router)
from .branches import router as branches_router
app.include_router(branches_router)
app.include_router(router)
app.include_router(dashboard_router)
app.include_router(attendance_router)
app.include_router(reports_router)
app.include_router(tasks_router)

@app.exception_handler(psycopg.OperationalError)
async def database_unavailable(request, exc):
    return JSONResponse(status_code=503, content={"detail": "Database temporarily unavailable. Please retry."}, headers={"Cache-Control":"no-store"})

@app.exception_handler(psycopg.errors.QueryCanceled)
async def query_timeout(request,exc):
    return JSONResponse(status_code=503,content={'detail':'Dashboard query timed out. Narrow the filters and retry.'})


@app.middleware("http")
async def no_store(request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response

@app.exception_handler(OSError)
async def storage_unavailable(request, exc):
    return JSONResponse(status_code=503, content={"detail": "Storage temporarily unavailable. Please retry."})

@app.get("/health/live")
def live():
    return {"status": "ok"}

@app.get("/health/ready")
def ready():
    try:
        with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=3) as conn:
            version = conn.execute("SELECT version FROM schema_migrations WHERE version = 27").fetchone()
            if not version:
                raise RuntimeError("Schema unavailable")
        return {"status": "ready"}
    except (KeyError, psycopg.Error, RuntimeError):
        return JSONResponse(status_code=503, content={"status": "not_ready"})

from .joining import router as joining_router
app.include_router(joining_router)
from .profiles import router as profiles_router
app.include_router(profiles_router)
from fastapi.exceptions import RequestValidationError
@app.exception_handler(RequestValidationError)
async def private_validation_error(request,exc):
    return JSONResponse(status_code=422,content={'detail':[{'loc':list(e['loc']),'msg':e['msg'],'type':e['type']} for e in exc.errors()]})

from .attendance_management import router as attendance_management_router
app.include_router(attendance_management_router)

from .shifts import router as shifts_router
app.include_router(shifts_router)

from .corrections import router as corrections_router
app.include_router(corrections_router)

from .expenses import router as expenses_router
app.include_router(expenses_router)
from .face import router as face_router
app.include_router(face_router)
from .settings import router as settings_router
app.include_router(settings_router)
from .transfers import router as transfers_router
app.include_router(transfers_router)
from .registers import router as registers_router
app.include_router(registers_router)
from .leave import router as leave_router
app.include_router(leave_router)

from .simple_reports import router as simple_reports_router
app.include_router(simple_reports_router)

from .payroll import router as payroll_router
app.include_router(payroll_router)

from .notifications import router as notifications_router
app.include_router(notifications_router)
from .announcements import router as announcements_router
app.include_router(announcements_router)
from .push import router as push_router
app.include_router(push_router)

from .final_reports import router as final_reports_router
app.include_router(final_reports_router)

from .documents import router as documents_router, public_router as verification_router
app.include_router(documents_router)
app.include_router(verification_router)
