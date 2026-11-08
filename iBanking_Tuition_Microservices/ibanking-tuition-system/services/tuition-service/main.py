"""Tuition Service: authoritative fees and exclusive, transaction-bound reservation."""
import hmac
import os
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID
import jwt
import psycopg2
from psycopg2.extras import RealDictCursor
from fastapi import Depends, FastAPI, Header, HTTPException, Path
from fastapi.responses import JSONResponse
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials, APIKeyHeader
from pydantic import BaseModel, ConfigDict, AwareDatetime

app = FastAPI(title='iBanking Tuition Service',version='4.0.0',
             docs_url='/docs/tuition',redoc_url='/redoc/tuition',openapi_url='/openapi/tuition.json')
DB_URL = os.getenv('DATABASE_URL', '')
if not DB_URL and os.getenv('DB_NAME'):
    DB_URL = psycopg2.extensions.make_dsn(
        host=os.getenv('DB_HOST', 'postgres-db'), port=os.getenv('DB_PORT', '5432'),
        dbname=os.environ['DB_NAME'], user=os.environ['DB_USER'], password=os.environ['DB_PASSWORD'])
JWT_SECRET=os.getenv('JWT_SECRET','')
INTERNAL_TOKEN=os.getenv('INTERNAL_API_TOKEN','')

@contextmanager
def db():
    conn=psycopg2.connect(DB_URL, cursor_factory=RealDictCursor, connect_timeout=5,
                            options='-c statement_timeout=15000 -c lock_timeout=5000')
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()

bearer = HTTPBearer(auto_error=False, scheme_name='BearerJWT')


def require_user(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    if credentials is None or credentials.scheme.lower() != 'bearer':
        raise HTTPException(401, 'Cần đăng nhập')
    try:
        claims = jwt.decode(credentials.credentials, JWT_SECRET, algorithms=['HS256'],
                            options={'require': ['exp', 'sub']})
        UUID(claims['sub'])
        return claims
    except (jwt.InvalidTokenError, KeyError, ValueError, TypeError):
        raise HTTPException(401, 'Phiên đăng nhập không hợp lệ hoặc đã hết hạn')


service_key = APIKeyHeader(name='X-Service-Token', auto_error=False, scheme_name='ServiceToken')


def internal(x_service_token: str | None = Depends(service_key)):
    if not INTERNAL_TOKEN or not x_service_token or not hmac.compare_digest(x_service_token, INTERNAL_TOKEN):
        raise HTTPException(403, 'Chỉ service được ủy quyền mới có quyền gọi API nội bộ')

class ReservationBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    transaction_id: UUID

class HoldBody(ReservationBody):
    expires_at: AwareDatetime


def same_uuid(db_value, requested_uuid):
    """psycopg2 may return PostgreSQL UUID as str without register_uuid().
    Normalize both sides, but never match missing identifiers.
    """
    return db_value is not None and requested_uuid is not None and str(db_value) == str(requested_uuid)


class StudentView(BaseModel):
    student_code: str
    full_name: str
    faculty: str | None
    major: str | None


class TuitionView(BaseModel):
    id: UUID
    semester: str
    amount: int
    status: Literal['UNPAID', 'PENDING_PAYMENT', 'PROCESSING', 'PAID']


class TuitionLookupView(BaseModel):
    student: StudentView
    tuitionFees: list[TuitionView]


class InternalFeeView(BaseModel):
    id: UUID
    mssv: str
    studentName: str
    semester: str
    amount: int
    status: Literal['UNPAID', 'PENDING_PAYMENT', 'PROCESSING', 'PAID']
    reservedBy: UUID | None
    reservedUntil: datetime | None
    paidBy: UUID | None


class HoldView(BaseModel):
    status: Literal['PENDING_PAYMENT', 'PROCESSING']
    reservedBy: UUID
    expiresAt: datetime | None = None


class StartView(BaseModel):
    status: Literal['PROCESSING', 'PAID']


class PaidView(BaseModel):
    status: Literal['PAID']
    transactionId: UUID


class ReleaseView(BaseModel):
    status: Literal['UNPAID', 'NO_CHANGE']


class ErrorView(BaseModel):
    detail: str | list[dict]


def error_responses(*codes):
    labels = {400: 'Yêu cầu không hợp lệ', 401: 'Cần đăng nhập', 403: 'Không có quyền',
              404: 'Không tìm thấy', 409: 'Xung đột trạng thái', 410: 'Đã hết hạn',
              422: 'Dữ liệu hoặc điều kiện nghiệp vụ không hợp lệ',
              429: 'Đã vượt số lần nhập OTP', 503: 'Dịch vụ tạm gián đoạn'}
    return {code: {'model': ErrorView, 'description': labels[code]} for code in codes}


class HealthView(BaseModel):
    status: Literal['ok']


def database_unavailable(_request, _exc):
    return JSONResponse(status_code=503, content={'detail': 'Cơ sở dữ liệu tạm gián đoạn; vui lòng thử lại'})


app.add_exception_handler(psycopg2.DatabaseError, database_unavailable)
app.router.responses.update(error_responses(503))


@app.get('/health', response_model=HealthView)
def health():
    with db() as conn:
        with conn.cursor() as cur: cur.execute('SELECT id,status FROM tuition_fees LIMIT 1')
    return {'status':'ok'}

@app.get('/api/v1/tuitions/{mssv}', dependencies=[Depends(require_user)], response_model=TuitionLookupView, responses=error_responses(401, 404, 422))
def get_tuitions(mssv: str = Path(min_length=1, max_length=20)):
    with db() as conn:
        with conn.cursor() as cur:
            # Expire only pre-processing holds. PROCESSING is deliberately never auto-released.
            cur.execute('''UPDATE tuition_fees SET status='UNPAID',reserved_by_transaction_id=NULL,
                           reservation_expires_at=NULL,updated_at=now()
                           WHERE student_code=%s AND status='PENDING_PAYMENT' AND reservation_expires_at<=now()''',(mssv,))
            cur.execute('SELECT student_code,full_name,faculty,major FROM students WHERE student_code=%s',(mssv,))
            student=cur.fetchone()
            if not student: raise HTTPException(404,'Không tìm thấy MSSV')
            cur.execute('''SELECT id,semester,amount,status FROM tuition_fees
                           WHERE student_code=%s ORDER BY semester DESC''',(mssv,))
            fees=cur.fetchall()
    return {'student':student,'tuitionFees':[{'id':str(x['id']),'semester':x['semester'],'amount':int(x['amount']),'status':x['status']} for x in fees]}

@app.get('/internal/tuitions/{tuition_id}',dependencies=[Depends(internal)], response_model=InternalFeeView, responses=error_responses(403, 404, 422))
def get_fee(tuition_id:UUID):
    with db() as conn:
        with conn.cursor() as cur:
            cur.execute('''SELECT t.*,s.full_name AS student_name FROM tuition_fees t
                           JOIN students s ON s.student_code=t.student_code WHERE t.id=%s''',(str(tuition_id),))
            x=cur.fetchone()
            if not x: raise HTTPException(404,'Khoản học phí không tồn tại')
    return {'id':str(x['id']), 'mssv':x['student_code'], 'studentName':x['student_name'], 'semester':x['semester'],'amount':int(x['amount']),'status':x['status'], 'reservedBy':str(x['reserved_by_transaction_id']) if x['reserved_by_transaction_id'] else None,'reservedUntil':x['reservation_expires_at'],'paidBy':str(x['paid_by_transaction_id']) if x['paid_by_transaction_id'] else None}

@app.post('/internal/tuitions/{tuition_id}/reserve',dependencies=[Depends(internal)], response_model=HoldView, responses=error_responses(403, 404, 409, 422), response_model_exclude_none=True)
def reserve(tuition_id:UUID,body:HoldBody):
    with db() as conn:
        with conn.cursor() as cur:
            cur.execute('SELECT * FROM tuition_fees WHERE id=%s FOR UPDATE',(str(tuition_id),))
            r=cur.fetchone()
            if not r: raise HTTPException(404,'Khoản học phí không tồn tại')
            if r['status']=='PAID': raise HTTPException(409,'Học phí đã được thanh toán')
            if body.expires_at <= datetime.now(timezone.utc):
                raise HTTPException(409,'Giao dịch giữ chỗ đã hết hạn')
            if body.expires_at > datetime.now(timezone.utc)+timedelta(minutes=9):
                raise HTTPException(422,'Thời hạn giữ chỗ không hợp lệ')
            if same_uuid(r['reserved_by_transaction_id'], body.transaction_id) and r['status'] in ('PENDING_PAYMENT','PROCESSING'):
                return {'status':r['status'],'reservedBy':str(body.transaction_id)}
            if r['status']=='PROCESSING':
                raise HTTPException(409,'Đang xử lý giao dịch khác, không thể thanh toán trùng')
            if r['status']=='PENDING_PAYMENT' and r['reservation_expires_at'] and r['reservation_expires_at']>datetime.now(timezone.utc):
                raise HTTPException(409,'Học phí đang được giữ chỗ bởi giao dịch khác')
            until=body.expires_at
            cur.execute('''UPDATE tuition_fees SET status='PENDING_PAYMENT',reserved_by_transaction_id=%s,
                           reservation_expires_at=%s,updated_at=now() WHERE id=%s''',
                        (str(body.transaction_id),until,str(tuition_id)))
    return {'status':'PENDING_PAYMENT','reservedBy':str(body.transaction_id),'expiresAt':until}

@app.post('/internal/tuitions/{tuition_id}/start',dependencies=[Depends(internal)], response_model=StartView, responses=error_responses(403, 404, 409, 422))
def start_processing(tuition_id:UUID,body:ReservationBody):
    with db() as conn:
        with conn.cursor() as cur:
            cur.execute('SELECT * FROM tuition_fees WHERE id=%s FOR UPDATE',(str(tuition_id),))
            r=cur.fetchone()
            if not r: raise HTTPException(404,'Không tìm thấy học phí')
            if not same_uuid(r['reserved_by_transaction_id'], body.transaction_id):
                raise HTTPException(409,'Giao dịch không giữ chỗ khoản học phí này')
            if r['status']=='PROCESSING': return {'status':'PROCESSING'}
            if r['status']=='PAID' and same_uuid(r['paid_by_transaction_id'], body.transaction_id): return {'status':'PAID'}
            if r['status']!='PENDING_PAYMENT' or not r['reservation_expires_at'] or r['reservation_expires_at']<=datetime.now(timezone.utc):
                raise HTTPException(409,'Hết hạn giữ chỗ, vui lòng thanh toán lại')
            # PROCESSING does not automatically expire: recovery must finish or operator resolves.
            cur.execute("UPDATE tuition_fees SET status='PROCESSING',reservation_expires_at=NULL,updated_at=now() WHERE id=%s",(str(tuition_id),))
    return {'status':'PROCESSING'}

@app.post('/internal/tuitions/{tuition_id}/mark-paid',dependencies=[Depends(internal)], response_model=PaidView, responses=error_responses(403, 404, 409, 422))
def mark_paid(tuition_id:UUID,body:ReservationBody):
    with db() as conn:
        with conn.cursor() as cur:
            cur.execute('SELECT * FROM tuition_fees WHERE id=%s FOR UPDATE',(str(tuition_id),))
            r=cur.fetchone()
            if not r: raise HTTPException(404,'Khoản học phí không tồn tại')
            if r['status']=='PAID' and same_uuid(r['paid_by_transaction_id'], body.transaction_id):
                return {'status':'PAID','transactionId':str(body.transaction_id)}
            if r['status']!='PROCESSING' or not same_uuid(r['reserved_by_transaction_id'], body.transaction_id):
                raise HTTPException(409,'Chỉ giao dịch đang xử lý và giữ chỗ mới được ghi nhận đã thanh toán')
            cur.execute('''UPDATE tuition_fees SET status='PAID',paid_by_transaction_id=%s,
                           reservation_expires_at=NULL,updated_at=now() WHERE id=%s''',
                        (str(body.transaction_id),str(tuition_id)))
    return {'status':'PAID','transactionId':str(body.transaction_id)}

@app.post('/internal/tuitions/{tuition_id}/release',dependencies=[Depends(internal)], response_model=ReleaseView, responses=error_responses(403, 404, 409, 422))
def release(tuition_id:UUID,body:ReservationBody):
    with db() as conn:
        with conn.cursor() as cur:
            cur.execute('SELECT status,reserved_by_transaction_id FROM tuition_fees WHERE id=%s FOR UPDATE',(str(tuition_id),))
            r=cur.fetchone()
            if not r: raise HTTPException(404,'Khoản học phí không tồn tại')
            if not same_uuid(r['reserved_by_transaction_id'], body.transaction_id):
                return {'status':'NO_CHANGE'}
            if r['status']=='PAID':
                raise HTTPException(409,'Không được mở lại học phí đã thanh toán')
            if same_uuid(r['reserved_by_transaction_id'], body.transaction_id):
                cur.execute('''UPDATE tuition_fees SET status='UNPAID',reserved_by_transaction_id=NULL,
                               reservation_expires_at=NULL,updated_at=now() WHERE id=%s''',(str(tuition_id),))
                return {'status':'UNPAID'}
    return {'status':'NO_CHANGE'}
