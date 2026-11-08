# Thiết kế REST API v4

Gateway mặc định `http://localhost:8080`; đổi WEB_PORT thì dùng cổng tương ứng. Tiền là VND nguyên; timestamp ISO 8601 có múi giờ UTC. Hợp đồng OpenAPI JSON được FastAPI sinh trực tiếp từ mã đang chạy tại `/openapi/user.json`, `/openapi/tuition.json`, `/openapi/payment.json`. Các bảng bên dưới mô tả request, response và mã lỗi của hợp đồng đó.

## 1. Authentication và quy tắc chung

- API public trừ login cần `Authorization: Bearer <accessToken>`. JWT có exp/sub; truy cập payment phải đúng payer. History chỉ lấy giao dịch của JWT hiện tại.
- API internal cần `X-Service-Token`; gateway từ chối `/internal/` và các cổng service không được công bố ra host. Swagger cho xem hợp đồng internal nhưng không thể gọi internal qua gateway.
- POST tạo payment bắt buộc `Idempotency-Key` 8–100 ký tự. Giữ nguyên key khi chưa biết kết quả request trước. Key/payer có khóa điều phối và unique tại database; đổi fee với cùng key trả 409.
- Các request sai model/UUID/header/OTP trả 422. Lỗi có dạng `{"detail":"..."}` hoặc detail là danh sách lỗi validation. Các response và HTTP status trong bảng dưới được sinh từ OpenAPI hiện tại.
- Amount và payer không phải field được phép gửi trong NewPayment. Backend lấy payer/account từ User theo JWT, amount từ Tuition. Confirm bắt buộc acceptTerms=true.

## 2. Danh mục operation

### iBanking User & Account Service

| Method và URI | Input | Response thành công | Lỗi |
|---|---|---|---|
| GET `/health` |  | 200 HealthView | 503 |
| POST `/api/v1/auth/login` | body: LoginBody | 200 LoginView | 503, 401, 409, 422 |
| GET `/api/v1/users/me` | auth: BearerJWT | 200 ProfileView | 503, 401, 404, 422 |
| GET `/internal/users/{payer_id}/account` | path payer_id (bắt buộc): uuid; auth: ServiceToken | 200 InternalAccountView | 503, 403, 404, 422 |
| POST `/internal/accounts/{account_id}/debit` | path account_id (bắt buộc): uuid; body: DebitBody; auth: ServiceToken | 200 DebitView | 503, 403, 404, 409, 422 |
| GET `/internal/accounts/{account_id}/debits/{transaction_id}` | path account_id (bắt buộc): uuid; path transaction_id (bắt buộc): uuid; auth: ServiceToken | 200 DebitLookupView | 503, 403, 422 |

### iBanking Tuition Service

| Method và URI | Input | Response thành công | Lỗi |
|---|---|---|---|
| GET `/health` |  | 200 HealthView | 503 |
| GET `/api/v1/tuitions/{mssv}` | path mssv (bắt buộc): string; min length 1; max length 20; auth: BearerJWT | 200 TuitionLookupView | 503, 401, 404, 422 |
| GET `/internal/tuitions/{tuition_id}` | path tuition_id (bắt buộc): uuid; auth: ServiceToken | 200 InternalFeeView | 503, 403, 404, 422 |
| POST `/internal/tuitions/{tuition_id}/reserve` | path tuition_id (bắt buộc): uuid; body: HoldBody; auth: ServiceToken | 200 HoldView | 503, 403, 404, 409, 422 |
| POST `/internal/tuitions/{tuition_id}/start` | path tuition_id (bắt buộc): uuid; body: ReservationBody; auth: ServiceToken | 200 StartView | 503, 403, 404, 409, 422 |
| POST `/internal/tuitions/{tuition_id}/mark-paid` | path tuition_id (bắt buộc): uuid; body: ReservationBody; auth: ServiceToken | 200 PaidView | 503, 403, 404, 409, 422 |
| POST `/internal/tuitions/{tuition_id}/release` | path tuition_id (bắt buộc): uuid; body: ReservationBody; auth: ServiceToken | 200 ReleaseView | 503, 403, 404, 409, 422 |

### iBanking Payment Service

| Method và URI | Input | Response thành công | Lỗi |
|---|---|---|---|
| GET `/health` |  | 200 HealthView | 503 |
| POST `/api/v1/payments` | header idempotency-key (bắt buộc): string; min length 8; max length 100; body: NewPayment; auth: BearerJWT | 201 PaymentView; 200 PaymentView | 503, 401, 404, 409, 410, 422 |
| POST `/api/v1/payments/{transaction_id}/confirm` | path transaction_id (bắt buộc): uuid; body: ConfirmBody; auth: BearerJWT | 200 OTPView | 503, 401, 403, 404, 409, 410, 422 |
| POST `/api/v1/payments/{transaction_id}/verify-otp` | path transaction_id (bắt buộc): uuid; body: OTPBody; auth: BearerJWT | 200 PaymentView | 503, 401, 403, 404, 409, 410, 422, 429 |
| GET `/api/v1/payments/{transaction_id}` | path transaction_id (bắt buộc): uuid; auth: BearerJWT | 200 PaymentView | 503, 401, 403, 404, 422 |
| GET `/api/v1/users/me/transactions` | query page (tùy chọn): integer; min 1; query size (tùy chọn): integer; min 1; max 50; auth: BearerJWT | 200 HistoryView | 503, 401, 422 |

## 3. Luồng gọi API

1. POST `/api/v1/auth/login` với `{"username":"nguyenvana","password":"123456"}`; lấy accessToken.
2. GET `/api/v1/users/me`; GET `/api/v1/tuitions/523H0120`; chọn ID hóa đơn chưa trả từ tuitionFees.
3. POST `/api/v1/payments` cùng Bearer, Idempotency-Key và `{"tuitionFeeId":"c0eebc99-9c0b-4ef8-bb6d-6bb9bd380c33"}`. Lần tạo mới 201, replay hợp lệ 200; chưa đủ tiền 422; fee đã trả/đang giữ 409.
4. POST `/api/v1/payments/{id}/confirm` với `{"acceptTerms":true}`. Response chỉ có metadata/deadline gửi OTP, không có mã. SMTP lỗi trả 503 nhưng OTP_SENT với otpSentAt null vẫn được worker thử lại.
5. Chờ OTP_SENT có otpSentAt và đọc email mới nhất, POST `/api/v1/payments/{id}/verify-otp` với `{"otp":"<6 chữ số>"}`. SUCCESS chỉ sau debit và PAID. PROCESSING là chưa hoàn tất, cần theo dõi; REVIEW cần kiểm tra dữ liệu.
6. GET `/api/v1/payments/{id}` hoặc GET `/api/v1/users/me/transactions?page=1&size=10` để xem kết quả. Không dùng request thanh toán mới để thay việc kiểm tra một request mất phản hồi.

Internal reserve/start/mark-paid/release gắn cùng transaction_id; debit còn kiểm payer/account/amount. GET debit không có ledger trả debited=false và amount=null. Reserve replay có thể không có expiresAt; lần giữ chỗ mới có deadline. Release chỉ dành cho cleanup sau lỗi/hết hạn và không được mở lại PAID.

## 4. Trạng thái và lỗi nghiệp vụ

| Điều kiện | Kết quả |
|---|---|
| Thiếu/sai/hết hạn JWT | 401 |
| Payment của người khác hoặc service token sai | 403 |
| Không có tài nguyên/MSSV | 404 |
| Fee đã trả/đang giữ, sai trạng thái hoặc cùng key khác fee | 409 |
| Payment hoặc OTP hết hạn | 410; không debit |
| Dữ liệu sai, thiếu điều khoản/số dư hoặc OTP sai | 422 |
| OTP sai lần thứ năm | 429; FAILED; cleanup nếu chưa debit |
| Database, mạng, SMTP hoặc khóa bận | 503; xem lại trạng thái trước khi thử lại |

Fee: UNPAID → PENDING_PAYMENT → PROCESSING → PAID. Lỗi trước debit/hết hạn có thể về UNPAID. Payment: INIT → PENDING_CONFIRM → OTP_SENT → PROCESSING → SUCCESS, hoặc FAILED/EXPIRED/REVIEW. OTP_SENT chưa chắc đã giao thư; otpSentAt null xác định tác vụ gửi đang được phục hồi. OTP phục hồi không kéo dài deadline ban đầu.

## 5. Model request và response

Các model dưới đây được sinh từ JSON Schema. “Bắt buộc” nghĩa là field phải có mặt; kiểu có null vẫn yêu cầu có field nếu được đánh dấu bắt buộc. Security header và Idempotency-Key được mô tả ở bảng operation.

### AccountBalanceView

| Field | Kiểu và ràng buộc | Bắt buộc |
|---|---|---|
| id | uuid | Có |
| accountNumber | string | Có |
| balance | integer | Có |

### AccountView

| Field | Kiểu và ràng buộc | Bắt buộc |
|---|---|---|
| id | uuid | Có |
| accountNumber | string | Có |

### DebitBody

| Field | Kiểu và ràng buộc | Bắt buộc |
|---|---|---|
| transaction_id | uuid | Có |
| payer_id | uuid | Có |
| amount | integer; max 1e+18 | Có |

### DebitLookupView

| Field | Kiểu và ràng buộc | Bắt buộc |
|---|---|---|
| debited | boolean | Có |
| amount | integer hoặc null | Có |

### DebitView

| Field | Kiểu và ràng buộc | Bắt buộc |
|---|---|---|
| status | string: DEBITED, ALREADY_DEBITED | Có |
| newBalance | integer | Có |

### ErrorView

| Field | Kiểu và ràng buộc | Bắt buộc |
|---|---|---|
| detail | string hoặc list[object] | Có |

### HealthView

| Field | Kiểu và ràng buộc | Bắt buộc |
|---|---|---|
| status | string = ok | Có |

### InternalAccountView

| Field | Kiểu và ràng buộc | Bắt buộc |
|---|---|---|
| payerId | uuid | Có |
| fullName | string | Có |
| email | string | Có |
| accountId | uuid | Có |
| balance | integer | Có |

### LoginBody

| Field | Kiểu và ràng buộc | Bắt buộc |
|---|---|---|
| username | string; min length 1; max length 50 | Có |
| password | string; min length 1; max length 200 | Có |

### LoginUserView

| Field | Kiểu và ràng buộc | Bắt buộc |
|---|---|---|
| id | uuid | Có |
| username | string | Có |
| fullName | string | Có |
| email | string | Có |
| phone | string | Có |
| account | AccountBalanceView | Có |

### LoginView

| Field | Kiểu và ràng buộc | Bắt buộc |
|---|---|---|
| accessToken | string | Có |
| expiresIn | integer | Có |
| user | LoginUserView | Có |

### ProfileView

| Field | Kiểu và ràng buộc | Bắt buộc |
|---|---|---|
| id | uuid | Có |
| username | string | Có |
| fullName | string | Có |
| email | string | Có |
| phone | string | Có |
| balance | integer | Có |
| account | AccountView | Có |

### HoldBody

| Field | Kiểu và ràng buộc | Bắt buộc |
|---|---|---|
| transaction_id | uuid | Có |
| expires_at | date-time | Có |

### HoldView

| Field | Kiểu và ràng buộc | Bắt buộc |
|---|---|---|
| status | string: PENDING_PAYMENT, PROCESSING | Có |
| reservedBy | uuid | Có |
| expiresAt | date-time hoặc null | Không |

### InternalFeeView

| Field | Kiểu và ràng buộc | Bắt buộc |
|---|---|---|
| id | uuid | Có |
| mssv | string | Có |
| studentName | string | Có |
| semester | string | Có |
| amount | integer | Có |
| status | string: UNPAID, PENDING_PAYMENT, PROCESSING, PAID | Có |
| reservedBy | uuid hoặc null | Có |
| reservedUntil | date-time hoặc null | Có |
| paidBy | uuid hoặc null | Có |

### PaidView

| Field | Kiểu và ràng buộc | Bắt buộc |
|---|---|---|
| status | string = PAID | Có |
| transactionId | uuid | Có |

### ReleaseView

| Field | Kiểu và ràng buộc | Bắt buộc |
|---|---|---|
| status | string: UNPAID, NO_CHANGE | Có |

### ReservationBody

| Field | Kiểu và ràng buộc | Bắt buộc |
|---|---|---|
| transaction_id | uuid | Có |

### StartView

| Field | Kiểu và ràng buộc | Bắt buộc |
|---|---|---|
| status | string: PROCESSING, PAID | Có |

### StudentView

| Field | Kiểu và ràng buộc | Bắt buộc |
|---|---|---|
| student_code | string | Có |
| full_name | string | Có |
| faculty | string hoặc null | Có |
| major | string hoặc null | Có |

### TuitionLookupView

| Field | Kiểu và ràng buộc | Bắt buộc |
|---|---|---|
| student | StudentView | Có |
| tuitionFees | list[TuitionView] | Có |

### TuitionView

| Field | Kiểu và ràng buộc | Bắt buộc |
|---|---|---|
| id | uuid | Có |
| semester | string | Có |
| amount | integer | Có |
| status | string: UNPAID, PENDING_PAYMENT, PROCESSING, PAID | Có |

### ConfirmBody

| Field | Kiểu và ràng buộc | Bắt buộc |
|---|---|---|
| acceptTerms | boolean | Có |

### HistoryView

| Field | Kiểu và ràng buộc | Bắt buộc |
|---|---|---|
| page | integer | Có |
| size | integer | Có |
| total | integer | Có |
| items | list[PaymentView] | Có |

### NewPayment

| Field | Kiểu và ràng buộc | Bắt buộc |
|---|---|---|
| tuitionFeeId | uuid | Có |

### OTPBody

| Field | Kiểu và ràng buộc | Bắt buộc |
|---|---|---|
| otp | string; pattern ^[0-9]{6}$ | Có |

### OTPView

| Field | Kiểu và ràng buộc | Bắt buộc |
|---|---|---|
| transactionId | uuid | Có |
| status | string = OTP_SENT | Có |
| otpExpiresAt | date-time | Có |
| otpExpiresIn | integer | Có |
| otpSentAt | date-time hoặc null | Có |

### PaymentView

| Field | Kiểu và ràng buộc | Bắt buộc |
|---|---|---|
| transactionId | uuid | Có |
| payerId | uuid | Có |
| tuitionFeeId | uuid | Có |
| mssv | string | Có |
| studentName | string | Có |
| semester | string | Có |
| amount | integer | Có |
| status | string: INIT, PENDING_CONFIRM, OTP_SENT, PROCESSING, SUCCESS, FAILED, EXPIRED, REVIEW | Có |
| failureReason | string hoặc null | Có |
| createdAt | date-time | Có |
| completedAt | date-time hoặc null | Có |
| expiresAt | date-time | Có |
| otpExpiresAt | date-time hoặc null | Có |
| otpSentAt | date-time hoặc null | Có |
| releasePending | boolean | Có |

## 6. Swagger

Đăng nhập bằng API login, bấm Authorize và nhập accessToken vào BearerJWT để thử các API public. `/docs/user`, `/docs/tuition`, `/docs/payment` và ReDoc `/redoc/...` là trang tài liệu; `/health` phục vụ healthcheck riêng trong mạng container. Nginx route history phải đi đến Payment, không đến User.

Không có API đăng ký, nạp tiền, chuyển khoản, trả một phần hoặc hủy payment. SMTP mặc định là hộp thư demo `/mail/`; muốn gửi Internet phải cấu hình provider và địa chỉ seed trước lần khởi tạo đầu.
