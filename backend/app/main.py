from contextlib import asynccontextmanager
from app.core.auth import auth_router, validate_auth_configuration
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from app.core.config import settings
from app.db.session import Base, engine
from app.models import entities  # register ORM tables
from app.api.routes import router as api_router
from app.api.evaluation import router as evaluation_router
from sqlalchemy import inspect, text
from collections import defaultdict, deque
import ipaddress
import threading
import time

@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Schema changes are managed by Alembic before the service starts.
    validate_auth_configuration()
    yield

app=FastAPI(title=settings.app_name,version='1.0.0',description='ClaimGuard CA4 full-stack multi-model claim verification workflow',lifespan=lifespan)
origins=[x.strip() for x in settings.frontend_origins.split(',') if x.strip()]
app.add_middleware(CORSMiddleware,allow_origins=origins,allow_credentials=True,allow_methods=['*'],allow_headers=['*'])

# Per-process request throttling. Deployments with multiple workers/replicas
# should enforce the same limit at a shared gateway or distributed store.
_api_request_times: dict[str, deque[float]] = defaultdict(deque)
_api_request_lock = threading.Lock()
_API_RATE_WINDOW_SECONDS = 60

def _rate_limit_client_key(peer_ip: str, real_ip: str | None, trusted_proxy_cidrs: str) -> str:
    try:
        peer = ipaddress.ip_address(peer_ip)
    except ValueError:
        return peer_ip

    trusted_peer = False
    for cidr in trusted_proxy_cidrs.split(','):
        cidr = cidr.strip()
        if not cidr:
            continue
        try:
            if peer in ipaddress.ip_network(cidr, strict=False):
                trusted_peer = True
                break
        except ValueError:
            continue
    if trusted_peer and real_ip:
        try:
            return ipaddress.ip_address(real_ip.strip()).compressed
        except ValueError:
            pass
    return peer.compressed

@app.middleware('http')
async def api_rate_limit(request, call_next):
    path = request.url.path
    if not path.startswith('/api/') or path in {'/api/health', '/api/health/schema'}:
        return await call_next(request)

    peer_ip = request.client.host if request.client else 'unknown'
    client_ip = _rate_limit_client_key(
        peer_ip,
        request.headers.get('x-real-ip'),
        settings.trusted_proxy_cidrs,
    )
    now = time.monotonic()
    with _api_request_lock:
        if len(_api_request_times) > 10000:
            for ip, timestamps in list(_api_request_times.items()):
                while timestamps and now - timestamps[0] >= _API_RATE_WINDOW_SECONDS:
                    timestamps.popleft()
                if not timestamps:
                    _api_request_times.pop(ip, None)
        timestamps = _api_request_times[client_ip]
        while timestamps and now - timestamps[0] >= _API_RATE_WINDOW_SECONDS:
            timestamps.popleft()
        if len(timestamps) >= settings.api_rate_limit_per_minute:
            from fastapi.responses import JSONResponse
            return JSONResponse(
                status_code=429,
                content={'detail': 'API request limit reached. Wait before retrying.'},
                headers={'Retry-After': str(_API_RATE_WINDOW_SECONDS)},
            )
        timestamps.append(now)
    return await call_next(request)

@app.get('/')
def root(): return {'name':'ClaimGuard','api_docs':'/docs','health':'/api/health'}
@app.get('/api/health')
def health():
    try:
        with engine.connect() as connection:
            connection.execute(text('SELECT 1'))
        return {'status':'ok','database':'connected','environment':settings.environment}
    except Exception as exc:
        raise HTTPException(status_code=503, detail='Database unavailable') from exc

@app.get('/api/health/schema')
def schema_health():
    """Read-only diagnostic for existing installations; does not alter tables."""
    try:
        inspector = inspect(engine)
        tables = set(inspector.get_table_names())
        if 'claims' not in tables:
            return {'status':'missing_tables','claims_table':False,'claim_amount_column':False}
        columns = {column['name'] for column in inspector.get_columns('claims')}
        amount_column = 'claimed_amount' if 'claimed_amount' in columns else 'claim_amount' if 'claim_amount' in columns else None
        return {'status':'ok' if amount_column == 'claimed_amount' else 'schema_mismatch',
                'claims_table':True,'claim_amount_column':amount_column,
                'expected_legacy_column':'claimed_amount'}
    except Exception as exc:
        raise HTTPException(status_code=503, detail='Database schema unavailable') from exc
app.include_router(api_router,prefix=settings.api_prefix,tags=['Claims'])
app.include_router(evaluation_router,prefix=settings.api_prefix,tags=['Evaluation'])
app.include_router(auth_router,prefix=settings.api_prefix,tags=['Authentication'])

@app.get('/api/auth/status')
def auth_status():
    return {'enabled': settings.auth_enabled, 'mode': 'token' if settings.auth_enabled else 'local-development-only'}
