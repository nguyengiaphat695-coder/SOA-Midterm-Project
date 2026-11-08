# iBanking TDTU — Phân hệ đóng học phí

Dự án giữa kỳ CS504070, Kiến trúc hướng dịch vụ, HK1/2026–2027. Hệ thống mô phỏng dùng số dư tài khoản để thanh toán toàn bộ một khoản học phí TDTU, cho chính người nộp hoặc sinh viên khác.

## 1. Cài đặt và chạy

Cài và mở **Docker Desktop**, chờ Docker Engine sẵn sàng. Dùng Linux containers và Docker Compose v2. Mở thư mục `ibanking-tuition-system` chứa `docker-compose.yml`.

- Windows: nhấp đúp **`start-demo.bat`**.
- macOS/Linux: mở terminal tại thư mục dự án, chạy **`sh start-demo.sh`**.
- Hoặc chạy lệnh chung:

```sh
docker compose up -d --build --wait --wait-timeout 180
docker compose ps
```

Không cần tạo `.env` để chạy demo mặc định. Docker cung cấp Python, PostgreSQL và các thư viện. Lần đầu cần mạng để tải image và dependencies.

| Trang | Địa chỉ mặc định |
|---|---|
| Ứng dụng | http://localhost:8080 |
| Hộp thư email demo | http://localhost:8080/mail/ |
| Swagger User | http://localhost:8080/docs/user |
| Swagger Tuition | http://localhost:8080/docs/tuition |
| Swagger Payment | http://localhost:8080/docs/payment |

Nếu cổng bị chiếm, dừng bản dự án cũ. Hoặc sao chép `.env.example` thành `.env`, đổi `WEB_PORT` / `MAIL_UI_PORT`; script in đúng cổng web sau khi chạy. Bản này giữ project Compose `ibanking-tuition-v4` và schema của bản trước; thay tài liệu không yêu cầu reset database.

## 2. Dữ liệu mẫu

Mật khẩu cả bốn tài khoản: **123456**. Số dư là tiền mô phỏng.

| Username | Người nộp | Số dư ban đầu | Email |
|---|---|---:|---|
| nguyenvana | Nguyễn Văn A | 15.000.000 đ | user.a@demo.local |
| tranthib | Trần Thị B | 20.000.000 đ | user.b@demo.local |
| phaminhc | Phạm Minh C | 2.000.000 đ | user.c@demo.local |
| doquangd | Đỗ Quang D | 20.000.000 đ | user.d@demo.local |

| MSSV | Sinh viên | Học phí | Trạng thái ban đầu |
|---|---|---:|---|
| 523H0120 | Lê Văn C | 11.500.000 đ | Chưa thanh toán |
| 523H0121 | Phạm Minh D | 9.800.000 đ | Chưa thanh toán |
| 523H0122 | Nguyễn Thị E | 7.400.000 đ | Đã thanh toán từ trước |
| 523H0123 | Trần Văn F | 8.700.000 đ | Chưa thanh toán |

Khoản 523H0122 đã được thu trước thời điểm mô phỏng, không thuộc các giao dịch mới của bốn tài khoản seed. Người nộp và sinh viên là hai vai trò khác nhau; nhập MSSV của ai thì thanh toán cho sinh viên đó.

## 3. Sử dụng và demo

1. Đăng nhập **nguyenvana / 123456**.
2. Nhập **523H0120**. Dừng nhập khoảng 450 ms để hệ thống tự tra cứu.
3. Chọn **Thanh toán**, kiểm tra người nộp, sinh viên, học phí và số dư. Thông tin người nộp chỉ đọc, lấy từ tài khoản đăng nhập.
4. Đồng ý điều khoản rồi chọn **Gửi OTP qua email**.
5. Mở hộp thư demo `/mail/`, đọc thư mới nhất gửi đúng email người nộp và nhập OTP sáu chữ số.
6. Chọn **Xác nhận thanh toán**, chờ kết quả cuối. Trên seed mới: số dư còn **3.500.000 đ**, học phí PAID, lịch sử SUCCESS và có email biên nhận.
7. Xem chi tiết/lịch sử. Giao dịch chưa hết hạn có thể tiếp tục sau khi đóng hộp thoại hoặc tải lại trang.

OTP tối đa năm phút, gắn một giao dịch, duy nhất giữa các giao dịch còn hiệu lực và dùng thành công một lần. Chính sách triển khai giữ chỗ tối đa tám phút; nhập sai OTP năm lần kết thúc giao dịch. Khi SMTP gián đoạn, worker phục hồi trong thời hạn cũ; dùng mã ở email mới nhất.

PROCESSING nghĩa là đang xử lý/phục hồi; chưa được coi là thành công. REVIEW cần đối chiếu payment, debit ledger và học phí theo cùng transaction ID. Xem [thiết kế](docs/DESIGN_DECISIONS.md).

Phạm vi nghiệp vụ: đăng nhập bằng username/password, thông tin tài khoản, tra cứu, trả toàn bộ học phí, OTP, kết quả và lịch sử. Hệ thống không cung cấp đăng ký, nạp tiền, chuyển khoản, trả một phần hoặc hủy thanh toán công khai.

## 4. Kiểm thử

Bộ kiểm thử được giữ để kiểm tra luồng nghiệp vụ, API và hai tình huống đồng thời bắt buộc:

```sh
docker compose --profile test run --build --rm test-runner
```

Runner tạo/xóa database `ibk_test_*` riêng; không đổi dữ liệu demo. Bộ toàn hệ thống qua Nginx, ba service, PostgreSQL và SMTP/Mailpit:

```sh
docker compose --profile test run --build --rm http-tests
```

**`http-tests` cần seed mới và thực sự thay đổi số dư/học phí demo.** Chạy trước thanh toán bằng tay hoặc chủ động về seed theo mục 6. Hướng dẫn, test matrix và cách ghi nhận minh chứng: [docs/TESTING.md](docs/TESTING.md). Skipped không phải PASS.

## 5. Email

Mặc định Mailpit nhận SMTP :1025 và hiển thị hộp thư local qua `/mail/` (HTTP/API :8025 trong mạng container). Thư có đúng To của người nộp nhưng không gửi ra hộp thư Internet.

Nếu cần gửi Internet: trước lần khởi tạo đầu, tạo `.env` từ `.env.example`, cấu hình `SMTP_HOST`, `SMTP_PORT`, `SMTP_FROM`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_STARTTLS` theo provider và đặt `DEMO_EMAIL_A/B/C/D` thành bốn email khác nhau. Seed email không tự áp dụng lại cho volume đã có. Không sửa email người nộp trên màn thanh toán.

## 6. Dừng, chạy lại và xem lỗi

Dừng, giữ dữ liệu:

```sh
docker compose down
```

Chỉ khi chủ động muốn xóa dữ liệu và hộp thư demo của project hiện tại để về seed ban đầu:

```sh
docker compose down -v
docker compose up -d --build --wait --wait-timeout 180
```

`down -v` xóa volume. Thay mật khẩu database trong `.env` sau khi volume đã tạo không tự đổi mật khẩu trong PostgreSQL.

Xem lỗi:

```sh
docker compose logs --tail 100 postgres-db
docker compose logs --tail 100 user-service tuition-service payment-service gateway
```

## 7. Hồ sơ và sơ đồ draw.io

| Nội dung | Vị trí |
|---|---|
| Phân tích nghiệp vụ, UC01–UC08 | [docs/ANALYSIS.md](docs/ANALYSIS.md) |
| Kiến trúc, data ownership, transaction/concurrency | [docs/DESIGN_DECISIONS.md](docs/DESIGN_DECISIONS.md) |
| REST API: URI, method, request, response, status | [docs/REST_API_Design.md](docs/REST_API_Design.md); Swagger khi chạy |
| Kiểm thử và minh chứng | [docs/TESTING.md](docs/TESTING.md) |
| Database và seed | `database/init/` |
| Backend | `services/user-service`, `tuition-service`, `payment-service` |
| Giao diện và gateway | `frontend/`, `gateway/` |

Ba sơ đồ có nguồn draw.io chỉnh sửa được và PNG xem nhanh trong `docs/diagrams/`:

- `usecase.drawio` / `usecase.png`.
- `erd.drawio` / `erd.png`.
- `microservices.drawio` / `microservices.png`.

Mở **app.diagrams.net**, chọn **File → Open From → Device** (tiếng Việt: **Tập tin → Mở từ → Thiết bị**) rồi chọn `.drawio`. Các hình, bảng, chữ và đường nối là đối tượng native có thể sửa riêng. Sau khi sửa, lưu `.drawio` và xuất lại PNG cùng tên để ảnh và nguồn khớp nhau. Draw.io chỉ cần để chỉnh sơ đồ, không cần để chạy ứng dụng.
